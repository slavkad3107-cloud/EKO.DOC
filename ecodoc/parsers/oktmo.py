"""Определение кода ОКТМО по адресу — БЕСПЛАТНО, без обязательного токена.

ОКТМО — обязательный реквизит места внесения платы за НВОС; чаще всего именно
его не хватает. Готового бесплатного API «ОКТМО по адресу» без ключа нет
(сервис ФНС — JS-страница, DaData — по токену), поэтому основной путь здесь —
ОФФЛАЙН: полный классификатор ОКТМО (ОК 033-2013, data/oktmo_full.json.gz,
173 тыс. муниципальных образований и населённых пунктов) плюс маленький
пользовательский справочник «ключевое слово адреса → ОКТМО»
(data/oktmo_ref.json, правится экологом, имеет приоритет). Порядок источников:

  1. пользовательский справочник по ключевым словам (data/oktmo_ref.json);
  2. полный классификатор: адрес → регион → район/округ → поселение /
     населённый пункт по совпадению названий (resolve()). Регион (субъект
     РФ) определяется ПЕРВЫМ и по рангу признака (_region_rank: «Тверская
     область», «г. Москва», «ЛО» сильнее голого «Москва», то — сильнее
     одного прилагательного; «д. Москва», «муниципальный округ Тверской»,
     «Ленинградский пр.» регионом не считаются), искать МО/НП — только
     внутри него; субъекта в адресе нет — регион берётся по названию
     района/города, если оно единственное по стране (уверенность не выше
     0,9, в результате region_guessed=True и причина в note — приём и GUI
     должны показать её, а не общее «подобран по адресу»; режим
     ECODOC_OKTMO_GUESSED_REGION=candidates и голое название без типа и
     улицы — только кандидаты, level_code region_guess; region_confidence —
     уверенность совпадения до этого среза, по ней applicability берёт регион
     адреса лишь при ≥ 0,9, ЗА-35), а если таких
     регионов несколько — КАНДИДАТЫ по одному на КАЖДЫЙ регион (≤ 0,55,
     level_code region_pick, перечень в note совпадает со списком
     кандидатов; уровень записи классификатора сверяется со словом-типом
     адреса: «Ленинский район» — только районы и округа, ЗА-34), код не
     выбирается; название с тёзками другого уровня или с одноимённым
     административным районом Санкт-Петербурга единственным не считается
     («Пушкинский район» без субъекта — кандидаты Московской и Оренбургской
     областей и все МО Пушкинского района СПб, ЗБ-130; район СПб — тёзка,
     пока адрес ему не противоречит: «Выборгский район, пос. Рощино» —
     посёлок района Ленинградской области, которого в районе СПб нет, код
     0,9, как прежде); «вн.тер.г.» без
     города — только среди
     городов федерального значения (В11, 29.10.2026; ревью второго захода
     29.10 — region_guessed и полный перечень регионов); адрес в
     Санкт-Петербурге с административным районом
     без округа («Невский район») даёт КАНДИДАТОВ — все МО района по
     data/spb_districts.json (пачка 6-H), код не выдумывается;
  2а. документы площадки (resolve_by_documents()): «муниципальный округ
     Народный» рядом с улицей/кадастром адреса в РНС/ООС/выписке — код
     округа с пометкой источника (приём, intake.autopick_oktmo);
  3. если оффлайн не уверен (в СПб/Москве адрес часто без округа: «СПб,
     Промышленная ул., 10») — бесплатный геокодер OSM Nominatim даёт округ /
     район, и снова ищем в классификаторе (resolve_online()). В сеть
     by_address ходит ТОЛЬКО по явному запросу (кнопка «Определить по
     адресу», online=True по умолчанию) либо по флагу ECODOC_OKTMO_ONLINE=1
     при приёме; ECODOC_OFFLINE=1 выключает везде; ошибка сети — честная
     строка в note/сообщении, не пустая. Этап 8 (зона O, 18.10.2026, по
     реальным ответам Nominatim): дом/участок найден (house_number) — код
     уверенный; найдена ТОЛЬКО улица (addresstype=road) — улица может
     лежать в нескольких МО (длинная набережная — Невский округ, Народный,
     № 54), поэтому это лишь кандидаты (≤ 0,6, без автозаписи) с числом
     участков улицы в каждом МО; «земельный участок 260» для геокодера
     превращается в «260» (иначе 0 результатов); при «Невский район» без
     округа кандидаты OSM сверяются со списком МО района;
  4. DaData — только если задан токен DADATA_TOKEN;
  5. иначе — OktmoError с коротким текстом и кандидатами в e.candidates
     (GUI даёт выбрать вручную).
"""
from __future__ import annotations

import contextlib
import functools
import gzip
import json
import os
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path

from ecodoc.core.refdata import DATA_DIR, oktmo_ref


class OktmoError(RuntimeError):
    pass






_ONLINE_OVERRIDE = threading.local()


@contextlib.contextmanager
def online_allowed(flag: bool):
    """Внутри блока by_address без явного online= ходит в сеть только при
    flag=True (thread-local; сервер многопоточный)."""
    prev = getattr(_ONLINE_OVERRIDE, "value", None)
    _ONLINE_OVERRIDE.value = bool(flag)
    try:
        yield
    finally:
        _ONLINE_OVERRIDE.value = prev


def _online_enabled(explicit: bool | None) -> bool:
    if os.environ.get("ECODOC_OFFLINE"):
        return False
    if explicit is not None:
        return bool(explicit)
    override = getattr(_ONLINE_OVERRIDE, "value", None)
    if override is not None:
        return bool(override)
    return True












REGIONS: list[tuple[str, str, str, list[str]]] = [
    ("01", "22", "Алтайский край", [r"алтайск"]),
    ("02", "23", "Федеральная территория «Сириус»", [r"\bсириус\b"]),
    ("03", "23", "Краснодарский край", [r"краснодарск"]),
    ("04", "24", "Красноярский край", [r"красноярск"]),
    ("05", "25", "Приморский край", [r"приморск"]),
    ("07", "26", "Ставропольский край", [r"ставропольск"]),
    ("08", "27", "Хабаровский край", [r"хабаровск"]),
    ("10", "28", "Амурская область", [r"амурск"]),
    ("11", "29", "Архангельская область", [r"архангельск"]),
    ("12", "30", "Астраханская область", [r"астраханск"]),
    ("14", "31", "Белгородская область", [r"белгородск"]),
    ("15", "32", "Брянская область", [r"брянск"]),
    ("17", "33", "Владимирская область", [r"владимирск"]),
    ("18", "34", "Волгоградская область", [r"волгоградск"]),
    ("19", "35", "Вологодская область", [r"вологодск"]),
    ("20", "36", "Воронежская область", [r"воронежск"]),
    ("21", "93", "Донецкая Народная Республика", [r"донецк", r"\bднр\b"]),
    ("22", "52", "Нижегородская область", [r"нижегородск"]),
    ("23", "95", "Запорожская область", [r"запорожск"]),
    ("24", "37", "Ивановская область", [r"ивановск"]),
    ("25", "38", "Иркутская область", [r"иркутск"]),
    ("26", "06", "Республика Ингушетия", [r"ингушети", r"ингушск"]),
    ("27", "39", "Калининградская область", [r"калининградск"]),
    ("28", "69", "Тверская область", [r"тверск"]),
    ("29", "40", "Калужская область", [r"калужск"]),
    ("30", "41", "Камчатский край", [r"камчатск"]),
    ("32", "42", "Кемеровская область — Кузбасс", [r"кемеровск", r"кузбасс"]),



    ("33", "43", "Кировская область", [r"кировск"]),
    ("34", "44", "Костромская область", [r"костромск"]),
    ("35", "91", "Республика Крым", [r"\bкрым"]),
    ("36", "63", "Самарская область", [r"самарск"]),
    ("37", "45", "Курганская область", [r"курганск"]),
    ("38", "46", "Курская область", [r"курск"]),
    ("40", "78", "Санкт-Петербург", [r"санкт[\s\-]*петербург", r"с\.?[\s\-]*петербург",
                                     r"\bспб\b", r"\bпетербург"]),
    ("41", "47", "Ленинградская область", [r"ленинградск", r"\bло\b", r"ленобл", r"лен\.?\s*обл"]),
    ("42", "48", "Липецкая область", [r"липецк"]),
    ("43", "94", "Луганская Народная Республика", [r"луганск", r"\bлнр\b"]),
    ("44", "49", "Магаданская область", [r"магаданск"]),
    ("45", "77", "Москва", [r"\bмосква\b", r"\bг\.?\s*москв[аы]\b"]),
    ("46", "50", "Московская область", [r"московск", r"подмосков"]),
    ("47", "51", "Мурманская область", [r"мурманск"]),
    ("49", "53", "Новгородская область", [r"(?<!нижегород)новгородск", r"\bвеликий новгород"]),
    ("50", "54", "Новосибирская область", [r"новосибирск"]),
    ("52", "55", "Омская область", [r"\bомск"]),
    ("53", "56", "Оренбургская область", [r"оренбургск"]),
    ("54", "57", "Орловская область", [r"орловск"]),
    ("56", "58", "Пензенская область", [r"пензенск"]),
    ("57", "59", "Пермский край", [r"пермск"]),
    ("58", "60", "Псковская область", [r"псковск"]),
    ("60", "61", "Ростовская область", [r"ростовск"]),
    ("61", "62", "Рязанская область", [r"рязанск"]),
    ("63", "64", "Саратовская область", [r"саратовск"]),
    ("64", "65", "Сахалинская область", [r"сахалинск"]),
    ("65", "66", "Свердловская область", [r"свердловск"]),
    ("66", "67", "Смоленская область", [r"смоленск"]),
    ("67", "92", "Севастополь", [r"севастополь"]),
    ("68", "68", "Тамбовская область", [r"тамбовск"]),
    ("69", "70", "Томская область", [r"томск"]),
    ("70", "71", "Тульская область", [r"тульск"]),
    ("71", "72", "Тюменская область", [r"тюменск"]),
    ("73", "73", "Ульяновская область", [r"ульяновск"]),
    ("74", "96", "Херсонская область", [r"херсонск"]),
    ("75", "74", "Челябинская область", [r"челябинск"]),
    ("76", "75", "Забайкальский край", [r"забайкальск"]),
    ("77", "87", "Чукотский автономный округ", [r"чукот"]),
    ("78", "76", "Ярославская область", [r"ярославск"]),
    ("79", "01", "Республика Адыгея", [r"адыге"]),
    ("80", "02", "Республика Башкортостан", [r"башкортостан", r"башкир"]),
    ("81", "03", "Республика Бурятия", [r"буряти"]),
    ("82", "05", "Республика Дагестан", [r"дагестан"]),
    ("83", "07", "Кабардино-Балкарская Республика", [r"кабардино", r"\bкбр\b"]),
    ("84", "04", "Республика Алтай", [r"респ\w*\.?\s+алтай\b", r"\bалтай\b"]),
    ("85", "08", "Республика Калмыкия", [r"калмыки"]),
    ("86", "10", "Республика Карелия", [r"карели"]),
    ("87", "11", "Республика Коми", [r"\bкоми\b"]),
    ("88", "12", "Республика Марий Эл", [r"марий\s*эл"]),
    ("89", "13", "Республика Мордовия", [r"мордови"]),
    ("90", "15", "Республика Северная Осетия — Алания", [r"осети", r"алани"]),
    ("91", "09", "Карачаево-Черкесская Республика", [r"карачаево", r"\bкчр\b"]),
    ("92", "16", "Республика Татарстан", [r"татарстан"]),
    ("93", "17", "Республика Тыва", [r"\bтыва\b", r"\bтува\b"]),
    ("94", "18", "Удмуртская Республика", [r"удмурт"]),
    ("95", "19", "Республика Хакасия", [r"хакаси"]),
    ("96", "20", "Чеченская Республика", [r"чеченск", r"\bчечня\b"]),
    ("97", "21", "Чувашская Республика", [r"чуваш"]),
    ("98", "14", "Республика Саха (Якутия)", [r"якути", r"\bсаха\b"]),
    ("99", "79", "Еврейская автономная область", [r"еврейск"]),

    ("118", "83", "Ненецкий автономный округ", [r"(?<!ямало-)(?<!ямало )ненецк"]),
    ("718", "86", "Ханты-Мансийский автономный округ — Югра", [r"ханты", r"\bюгр[аы]\b"]),
    ("719", "89", "Ямало-Ненецкий автономный округ", [r"ямал"]),
]

OKTMO_PREFIX_TO_SUBJECT: dict[str, str] = {p: s for p, s, _n, _r in REGIONS}
SUBJECT_TO_OKTMO_PREFIX: dict[str, str] = {}
for _p, _s, _n, _r in reversed(REGIONS):
    SUBJECT_TO_OKTMO_PREFIX[_s] = _p
REGION_NAME_BY_PREFIX: dict[str, str] = {p: n for p, s, n, _r in REGIONS}
REGION_NAME_BY_SUBJECT: dict[str, str] = {s: n for p, s, n, _r in REGIONS}
_REGION_WORD = re.compile(r"\b(обл\.?|область|области|край|края|респ\.?|республик\w*|"
                          r"а\.?о\.?|автономн\w*|округ\w*)\b|обл")
_REGION_RX = [(p, [re.compile(x) for x in rx]) for p, s, n, rx in REGIONS]

_ABBR_RX = {r"\bло\b", r"ленобл", r"лен\.?\s*обл", r"\bспб\b"}

_STANDALONE = {"40", "45", "67", "02", "21", "43", "35", "26", "83", "84", "85", "86",
               "87", "88", "89", "90", "91", "92", "93", "94", "95", "96", "97", "98",
               "80", "81", "82", "79", "118", "718", "719", "77", "32"}


def subject_of_prefix(prefix: str) -> str:
    """Код субъекта РФ по префиксу ОКТМО/кода объекта НВОС («40» → «78»)."""
    p = str(prefix or "").strip()
    return OKTMO_PREFIX_TO_SUBJECT.get(p[:3]) or OKTMO_PREFIX_TO_SUBJECT.get(p[:2], "")


def _code_digits(value: str) -> str:
    """Коды каталога уже состоят из цифр. Пользовательский ввод может содержать пробелы."""
    text = str(value or "")
    return text if text.isdecimal() else re.sub(r"\D", "", text)


def prefix_of_oktmo(oktmo: str) -> str:
    """Префикс региона из ОКТМО с учётом автономных округов (118/718/719)."""
    s = _code_digits(oktmo)
    if len(s) < 2:
        return ""
    if s[:3] in ("118", "718", "719"):
        return s[:3]
    return s[:2]



_FULL: dict = {"mtime": None, "data": None, "by_region": None, "names": {}}
_CATALOG_LOCK = threading.RLock()


def _file_key(path: Path):
    """У замены из соседнего файла может сохраниться дата прежнего справочника."""
    try:
        info = path.stat()
    except OSError:
        return None
    return path, info.st_mtime_ns, info.st_size, info.st_ino, info.st_ctime_ns


def full_path() -> Path:
    return DATA_DIR / "oktmo_full.json.gz"


def full_catalog() -> dict:
    """{'items': [[код, название, центр?], …], 'latest_change': …} или {}."""
    with _CATALOG_LOCK:
        path = full_path()
        version = _file_key(path)
        if _FULL["mtime"] != version:
            data = {}
            if version is not None:
                with gzip.open(path, "rt", encoding="utf-8") as f:
                    data = json.load(f)
            by_region: dict[str, list] = {}
            for it in data.get("items", []):
                by_region.setdefault(prefix_of_oktmo(it[0]), []).append(it)

                if it[0][:3] in ("118", "718", "719"):
                    by_region.setdefault(it[0][:2], []).append(it)

            _FULL.update(data=data, mtime=version, by_region=by_region, names={})
            _catalog_core.cache_clear()
        return _FULL["data"] or {}


def _items_of_region(prefix: str) -> list:
    with _CATALOG_LOCK:
        full_catalog()
        return (_FULL["by_region"] or {}).get(prefix, [])


def level_of(code: str) -> str:
    s = _code_digits(code)
    if len(s) == 11:
        return "locality"
    if len(s) != 8:
        return ""
    if s[2:] == "000000" or s in ("11800000", "71800000", "71900000"):
        return "region"
    if s[5:] == "000":
        return "district"
    if s[6:] == "00":


        return "group"
    return "settlement"


LEVEL_RU = {"region": "субъект РФ", "district": "район / округ",
            "settlement": "поселение", "locality": "населённый пункт"}







_SPB: dict = {"mtime": None, "data": {}}


def spb_districts_path() -> Path:
    return DATA_DIR / "spb_districts.json"


def spb_districts() -> dict[str, list[list]]:
    """Названия округов зависят и от классификатора, и от списка районов."""
    with _CATALOG_LOCK:
        path = spb_districts_path()
        source = _file_key(path)
        if source is None:
            _SPB.update(mtime=None, data={})
            return {}
        full_catalog()
        version = source, _FULL["mtime"]
        if _SPB["mtime"] == version:
            return _SPB["data"]
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig")).get("districts") or {}
        except (OSError, ValueError):
            raw = {}
        known = {it[0]: it[1] for it in _items_of_region("40") if len(it[0]) == 8}
        data: dict[str, list[list]] = {}
        for district, codes in raw.items():
            items = [[c, known[c]] for c in codes if c in known]
            if items:
                data[str(district)] = items
        _SPB.update(data=data, mtime=version)
        return data


def spb_district_of(code: str) -> str:
    """Район СПб по ОКТМО муниципального образования («40382000» → «Невский»)."""
    code = re.sub(r"\D", "", str(code or ""))[:8]
    for district, items in spb_districts().items():
        if any(it[0] == code for it in items):
            return district
    return ""


def _spb_district_candidates(part: str) -> tuple[str, list[dict]]:
    """Часть адреса «Невский район» / «Кировский р-н» → (имя района,
    кандидаты — все МО района, по классификатору). Не найден — («», [])."""
    core = _core(part)
    if not core:
        return "", []
    for district, items in spb_districts().items():
        dc = _core(district)
        if core == dc or (len(core) >= 5 and (core.startswith(dc) or dc.startswith(core))
                          and abs(len(core) - len(dc)) <= 3):
            cands = [{"oktmo": c, "value": f"Санкт-Петербург, {district} район, {n}",
                      "level": "муниципальный / городской округ",
                      "level_code": "district_final", "confidence": 0.5,
                      "oktmo11": "", "matched": n} for c, n in items]
            return district, cands
    return "", []






_TYPE_WORDS = {
    "муниципальный", "муниципальное", "муниципальные", "округ", "округа",
    "городской", "городское", "городские", "сельский", "сельское", "сельсовет",
    "поселение", "поселения", "образование", "район", "районы", "р-н", "рн",
    "внутригородская", "внутригородской", "внутригородское", "территория",
    "тер", "город", "г", "гор", "поселок", "посёлок", "пос", "п", "пгт", "рп",
    "гп", "сп", "мо", "дер", "деревня", "д", "село", "с", "станица", "ст-ца",
    "хутор", "х", "аул", "слобода", "сл", "местечко", "м", "жд", "ж/д",
    "станции", "станция", "ст", "разъезд", "рзд", "кп", "снт", "тер.", "нп",
    "городского", "типа", "федерального", "значения", "области", "край",
    "республики", "автономного", "автономный", "территории", "промзона",
    "промышленная", "зона", "квартал",
}

_STREET_RX = re.compile(
    r"\b(ул|улица|пр-кт|пр-т|просп|проспект|пер|переулок|наб|набережная|ш|шоссе|"
    r"б-р|бульвар|пл|площадь|проезд|пр-д|туп|тупик|линия|аллея|дом|д|стр|строение|"
    r"корп|к|лит|литера|оф|офис|кв|пом|помещение|участок|уч|зу|владение|вл|"
    r"кад|кадастровый|км|этаж)\b\.?\s*\d|"
    r"\b(ул|улица|пр-кт|пр-т|просп|проспект|пер|переулок|наб|набережная|шоссе|"
    r"б-р|бульвар|площадь|проезд|пр-д|тупик|линия|аллея|участок|владение|"
    r"кадастровый|земельный)\b|"

    r"\b(ш|пл|пр|туп|наб|пер|б-р)\.?\s*$|^\s*(ш|пл|пр|туп|наб|пер|б-р)\.?\s", re.I)


def _norm(s: str) -> str:
    s = str(s or "").lower().replace("ё", "е")
    s = re.sub(r"[«»\"'`]", " ", s)
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"[^\w\s\-/]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _core(name: str) -> str:
    """«муниципальный округ Новоизмайловское» → «новоизмайловское»,
    «г. Петергоф» → «петергоф», «Всеволожский р-н» → «всеволожский»."""
    toks = [t.strip(".") for t in _norm(name).replace(".", ". ").split()]
    keep = [t for t in toks if t and t not in _TYPE_WORDS]
    return " ".join(keep)



_catalog_core = functools.lru_cache(maxsize=16384)(_core)








_INNER_CITY_RX = re.compile(
    r"(?i)\b(?:вн\.?\s*тер\.?\s*г\.?|внутригородск\w+\s+(?:территори\w+|муниципальн\w+\s+образовани\w+)"
    r"(?:\s+города\s+федерального\s+значения(?:\s+[а-яё\-]+){1,2})?)\s*")


_MO_HEAD_RX = re.compile(
    r"(?i)(?<=[^,;\s])\s+(?=(?:муниципальн\w+\s+округ|городск\w+\s+округ|мо)\s+[а-яё])")












_RN_WORD = r"(?<![\w-])рн(?![\w-])"









_DASHES = "-" + "".join(chr(c) for c in (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2015, 0x2212))
_RN_HYPHEN = r"р\s*[" + _DASHES + r"]\s*о?н"
_ADMIN_DISTRICT_RX = re.compile(r"(?i)\bрайон\w*\b|\b" + _RN_HYPHEN + r"\b|" + _RN_WORD)


_OSM_DISTRICT_RX = re.compile(r"(?i)\bрайон\b|\bр\s*[" + _DASHES + r"]\s*н\b|" + _RN_WORD)

_DISTRICT_TYPE_WORDS = frozenset({"район", "районы", "р-н", "рн"})


def _has_district_word(part: str) -> bool:
    """В части адреса есть слово района: по выражению (сырой текст — падежи,
    «р-он», тире) или среди слов, на которые часть разбирает _core (то же
    приведение _norm — что _core отбросит как слово района, то район и здесь)."""
    if _ADMIN_DISTRICT_RX.search(part):
        return True
    return any(t.strip(".") in _DISTRICT_TYPE_WORDS for t in _norm(part).replace(".", ". ").split())


def _spb_phrase_rx() -> re.Pattern | None:
    """Словосочетание района Санкт-Петербурга в части адреса: название из
    справочника (data/spb_districts.json) и слово района рядом, в любом
    порядке — «Колпинский рн», «район Невский», «Невский (р-н)»; между ними
    бывает и дефис/тире: «Невский - район», «Невский-рн» (такую часть _norm
    склеивает в одно слово, и «невский-рн» совпадал с МО «Невский округ» как
    «почти то же название» — 0,85, выше порога автозаписи)."""
    names = tuple(spb_districts())
    if _SPB.get("rx_names") != names:
        alt = "|".join("".join("[её]" if ch in "её" else re.escape(ch) for ch in n)
                       for n in sorted(names, key=len, reverse=True))
        word = r"(?:район\w*|" + _RN_HYPHEN + r"|рн)"
        dash = r"\s*[" + _DASHES + r"]\s*"
        _SPB["rx"] = re.compile(
            r"(?i)(?<![\w-])(?:(?P<a>" + alt + r")(?:\s+|\s*\(\s*|" + dash + r")" + word + r"\.?"
            r"|" + word + r"(?:\.\s*|\s+|" + dash + r")(?P<b>" + alt + r"))(?![\w-])") if names else None
        _SPB["rx_names"] = names
    return _SPB["rx"]


def _tidy_part(s: str) -> str:
    """Остаток части адреса после вырезанного словосочетания: без пустых и
    непарных скобок, лишних пробелов и знаков по краям."""
    s = re.sub(r"\(\s*\)", " ", s)
    if s.count("(") != s.count(")"):
        s = s.replace("(", " ").replace(")", " ")
    return re.sub(r"\s+", " ", s).strip(" ." + _DASHES)


def _spb_admin_split(part: str) -> tuple[list[tuple[str, str]], str]:
    """Часть адреса Санкт-Петербурга → ([(словосочетание района, район по
    справочнику или «»), …], остаток части — он ищется среди МО).

    Слова района в части нет — ([], часть как есть). Район и названное МО
    бывают в ОДНОЙ части, без запятой между ними: «Колпинский рн г. Колпино»,
    «Пушкинский район пос. Шушары», «г. Колпино Колпинский р-н», «пос.
    Металлострой (Колпинский рн)». Из части вырезается только словосочетание
    района (название из справочника рядом со словом района), остаток остаётся
    в поиске — иначе названный город/посёлок выпадал вместе с районом, и адрес
    давал один регион 0,3 без кандидатов с запиской «укажите округ» (второй
    заход Х-32; при «район»/«р-н» так было и раньше, при «рн» код до Х-32
    находился — 40342000 0,8). Слово района без названия из справочника
    («Всеволожский р-н», «Невского района») — как прежде, часть целиком район:
    без справочника не сказать, какие слова части — его название."""
    rx = _spb_phrase_rx()
    if not _has_district_word(part) and not (rx is not None and rx.search(part)):
        return [], part
    canon = {_norm(d): d for d in spb_districts()}
    found: list[tuple[str, str]] = []
    rest = part
    while rx is not None:
        m = rx.search(rest)
        if not m:
            break
        phrase = re.sub(r"[()\s]+", " ", m.group(0)).strip(" .")
        found.append((phrase, canon.get(_norm(m.group("a") or m.group("b")), "")))
        rest = _tidy_part(rest[:m.start()] + " " + rest[m.end():])
    if not found:
        return [(part, "")], ""
    if _has_district_word(rest):

        return found + [(rest, "")], ""
    if not _core(rest):

        return ([(part, found[0][1])] if len(found) == 1 else found), ""
    return found, rest



_NUMBERED_MO_RX = re.compile(r"(?i)^\s*(?:муниципальн\w+\s+)?(?:округ|мо)\s*№\s*\d+\s*$")





_NUMBERED_MO_INLINE_RX = re.compile(r"(?i)(?<![\w№])((?:муниципальн\w+\s+округ|мо)\s*№\s*\d+)(?!\w)")



_HEAD_TYPE_RX = re.compile(
    r"(?i)^\s*(?:муниципальн\w+\s+округ\w*|городск\w+\s+округ\w*|мо|г|гор|город|д|дер|деревня|"
    r"с|село|п|пос|посёлок|поселок|пгт|рп|гп|сп|х|хутор|ст-ца|станица|аул)(?:\.\s*|\s+)(?=[а-яё])")
_STREET_CUT_RX = re.compile(
    r"(?i)\s+(?:ул|улица|пр-кт|пр-т|просп|проспект|пер|переулок|наб|набережная|ш|шоссе|"
    r"б-р|бульвар|пл|площадь|проезд|пр-д|туп|тупик|линия|аллея|участок|дом|д|стр|корп|лит|оф|кв)\b")


def _head_of_part(p: str) -> str:
    """«муниципальный округ Тверской ул Тверская д 1» → «муниципальный округ
    Тверской», «д Москва ул Центральная д 1» → «д Москва»; «» — головы нет."""
    m = _HEAD_TYPE_RX.match(p)
    if not m:
        return ""
    cut = _STREET_CUT_RX.search(p, m.end())
    head = (p[:cut.start()] if cut else p).strip(" .")
    if not head or (re.search(r"\d", head) and not re.search(r"(?i)[а-я]{3,}-\d", head)):
        return ""
    return head


def _split_address(address: str) -> list[str]:
    """Части адреса без индекса, улиц и домов: то, что может быть регионом,
    районом, поселением или населённым пунктом."""
    text = re.sub(r"\b\d{6}\b", " ", str(address or ""))
    text = re.sub(r"(?i)\b(россия|российская федерация|рф)\b", " ", text)
    text = re.sub(r"(?i)^.*?по адресу\s*:?", " ", text)
    text = _INNER_CITY_RX.sub(", ", text)
    text = _MO_HEAD_RX.sub(", ", text)
    parts = []
    for raw in re.split(r"[,;]", text):
        p = raw.strip(" .")
        if not p:
            continue





        if _STREET_RX.search(p) or (re.search(r"\d", p) and not re.search(r"(?i)[а-я]{3,}-\d", p)
                                    and not _NUMBERED_MO_RX.match(p)):
            p = _head_of_part(p)
            if not p:
                continue
        parts.append(p)
    if not parts and "," not in text and ";" not in text:



        cut = re.split(r"(?i)\b(ул|улица|пр-кт|пр-т|просп|проспект|пер|переулок|наб|"
                       r"шоссе|ш|б-р|бульвар|пл|площадь|проезд|туп|тупик|линия|аллея|"
                       r"участок|дом|стр|корп|лит|оф|кв)\b", text)[0]
        cut = re.sub(r"\d+", " ", cut).strip(" .")
        if cut:
            parts.append(cut)
    return parts
















_FEDERAL_CITIES = ("40", "45", "67")
_CITY_TYPE_TAIL_RX = re.compile(r"(?:^|\s)(?:г|гор|город|города)\s*$")
_LOCALITY_TYPE_TAIL_RX = re.compile(
    r"(?:^|\s)(?:д|дер|деревня|с|село|п|пос|поселок|х|хутор|ст-ца|станица|аул|сл|"
    r"слобода|м|местечко|нп|снт|кп|рп|пгт)\s*$")




_SUBJECT_WORD_RX = re.compile(r"\b(обл\.?|область|области|край|края|респ\.?|республик\w*|"
                              r"а\.?о\.?|автономн\w*)\b|обл")
_FILLER_WORDS = {"россия", "российская", "федерация", "рф"}


_STREET_TYPE_WORDS = {"ул", "улица", "пр", "пр-кт", "пр-т", "просп", "проспект", "пер",
                      "переулок", "наб", "набережная", "ш", "шоссе", "б-р", "бульвар", "пл",
                      "площадь", "проезд", "пр-д", "туп", "тупик", "линия", "аллея", "тракт",
                      "дор", "дорога"}
_ADJ_END_RX = re.compile(r"(?:ск(?:ий|ая|ое|ого|ой|ом|ие|их)|н(?:ый|ая|ое|ого|ой|ом))$")


def _subject_word_near(part: str, start: int, end: int) -> bool:
    """Слово субъекта РФ рядом с совпадением part[start:end]: в трёх словах
    ПОСЛЕ него («Тверская область», «Кемеровская область — Кузбасс»,
    «Ханты-Мансийский автономный округ») или одно слово ПЕРЕД ним в начале
    части (формат ГАР: «обл Тверская», «Респ Татарстан», «край Приморский»).
    Не по всей части: «Московская область Ленинградский пр 10» без запятых
    давало и Ленинградскую область. Считаются целые слова после слова, в
    котором совпадение начинается: регэксп «кировск.{0,3}обл» (Кировская
    область) кончается внутри «область», и остаток «асть» — не слово субъекта."""
    if any(_SUBJECT_WORD_RX.search(t) for t in part[start:].split()[1:4]):
        return True
    before = part[:start].split()
    return bool(before) and bool(_SUBJECT_WORD_RX.search(before[-1])) \
        and all(t in _FILLER_WORDS for t in before[:-1])


def _street_adjective(part: str, start: int, end: int) -> bool:
    """Совпадение — прилагательное при типе улицы («ленинградск|ий пр»,
    «санкт-петербург|ское шоссе», «ш москов|ское»): улица, не регион."""
    word_end = end + re.match(r"\S*", part[end:]).end()
    word = part[part.rfind(" ", 0, start) + 1:word_end]
    if not _ADJ_END_RX.search(word):
        return False
    after = part[word_end:].split()[:1]
    before = part[:start].split()[-1:]
    return bool(after and after[0] in _STREET_TYPE_WORDS) or \
        bool(before and before[0] in _STREET_TYPE_WORDS)


def _region_rank(prefix: str, rx: re.Pattern, part: str) -> int:
    """Ранг признака региона в одной (нормализованной) части адреса; 0 — нет."""
    best = 0
    for m in rx.finditer(part):
        before = part[:m.start()]
        if before and not before.endswith((" ", "-")):
            continue
        if before.endswith("-") and prefix in _FEDERAL_CITIES:
            continue
        if rx.pattern in _ABBR_RX:
            return 3
        if _subject_word_near(part, m.start(), m.end()):
            return 3
        if prefix in _FEDERAL_CITIES and _CITY_TYPE_TAIL_RX.search(before):
            return 3
        if _LOCALITY_TYPE_TAIL_RX.search(before) or _street_adjective(part, m.start(), m.end()):
            continue
        if prefix in _STANDALONE:
            best = max(best, 2)
            continue
        core = _core(part)
        if len(core.split()) == 1 and core.endswith("ая"):
            best = max(best, 1)
    return best


def _region_of(address: str) -> list[str]:
    """Префиксы регионов, найденные в адресе (обычно один), сильнейший признак
    первым (см. _region_rank; при равном ранге — порядок таблицы REGIONS).
    Два названных субъекта («Ленинградская область, Санкт-Петербург, …») —
    оба (ранг ≥ 2): resolve берёт первый, applicability считает адрес
    противоречивым; одно прилагательное (ранг 1) — только если сильнее нет."""
    parts = [p for p in (_norm(x) for x in re.split(r"[,;]", str(address or ""))) if p]
    ranked: dict[str, int] = {}
    for prefix, rxs in _REGION_RX:
        rank = max((_region_rank(prefix, rx, p) for rx in rxs for p in parts), default=0)
        if rank:
            ranked[prefix] = rank
    if not ranked:
        return []
    floor = 2 if max(ranked.values()) >= 2 else 1
    out = sorted((p for p, r in ranked.items() if r >= floor),
                 key=lambda p: (-ranked[p], list(ranked).index(p)))


    low = _norm(address)
    if "45" in out and "46" in out and not re.search(r"\bг\.?\s*москва\b", low):
        out.remove("45")
    if "45" in out and "46" in out:
        out.remove("46")
    return out


_PART_DISTRICT_RX = re.compile(r"(?:^|\s)(?:район\w*|р-о?н|рн|(?:муниципальн\w+|городск\w+)\s+округ\w*|мо)(?:\s|$)")
_PART_CITY_RX = re.compile(r"(?:^|\s)(?:г|гор|город|города)(?:\s|$)")
_CITY_ITEM_RX = re.compile(r"(?i)^(г|город)\s")


def _part_kind(part: str) -> str:
    """ЭКО.DOC."""
    low = _norm(part)
    if _PART_DISTRICT_RX.search(low):
        return "район"
    if _PART_CITY_RX.search(low):
        return "город"
    return ""


def _guess_matches(parts: list[str], federal_only: bool = False) -> list[tuple[str, str, str]]:
    """Региона в адресе нет — ищем район/город по названию по всей стране:
    [(префикс региона, уровень записи классификатора, часть адреса)].

    Уровень записи сверяется со словом-типом части адреса (ЗА-34): «Ленинский
    район» ищется только среди районов и округов (8-значные МО без поселений
    в коде, не «город …»), «г. Кировск» — среди городов и МО, голое «Ленинский»
    — на любом уровне, кроме деревень-тёзок (их по стране много). Раньше
    «Ленинский район» находился и там, где есть лишь Ленинский сельсовет или
    посёлок Ленинский (12 субъектов вместо 5), а записка говорила «район/город
    встречается в 12 субъектах». federal_only: в адресе есть «вн.тер.г.» /
    «внутригородская территория» — такие бывают только в городах федерального
    значения (40/45/67). Записи, отсеянные по слову-типу, — в _guess_scan (ЗБ-130)."""
    return _guess_scan(parts, federal_only)[0]


def _name_index(federal_only: bool) -> dict:
    """Обратный индекс района/города. Порядок исходных записей важен для тёзок."""
    with _CATALOG_LOCK:
        items = full_catalog().get("items", [])
        indexes = _FULL["names"]
        scope = "federal" if federal_only else "all"
        if "all" in indexes:
            return indexes["all"]
        if scope in indexes:
            return indexes[scope]
        names = {}
        for pos, it in enumerate(items):
            if federal_only and it[0][:2] not in _FEDERAL_CITIES:
                continue
            lvl = level_of(it[0])
            if lvl in ("region", "group", ""):
                continue
            city = bool(_CITY_ITEM_RX.match(it[1]))


            if lvl == "locality" and not city:
                continue
            names.setdefault(_core(it[1]), []).append((pos, it, lvl, city))
        indexes[scope] = names
        return names


def _guess_scan(parts: list[str], federal_only: bool = False) -> tuple[list, list]:
    """Один проход по классификатору: (совпадения _guess_matches, тёзки другого
    уровня — записи с тем же названием, которые фильтр уровней ЗА-34 отсеял по
    слову-типу части: [(префикс, уровень, часть адреса, наименование записи)]).
    «Пушкинский район»: совпадение — городской округ «Пушкинский» Московской
    области (46758000), тёзка — «Пушкинский сельсовет» Оренбургской (53623434);
    на 5082f49 (до фильтра) он тоже был совпадением. Деревни не считаются ни там,
    ни там. Тёзки нужны resolve: фильтр сужает перечень субъектов, но не делает
    название единственным по стране (_guess_namesakes)."""
    kinds: dict[str, tuple[str, str]] = {}
    for p in parts:
        c = _core(p)
        if c and c not in kinds:
            kinds[c] = (_part_kind(p), p)
    if not kinds:
        return [], []
    out: list[tuple[str, str, str]] = []
    other: list[tuple[str, str, str, str]] = []
    index = _name_index(federal_only)
    found = [(pos, it, lvl, city, hit) for core, hit in kinds.items()
             for pos, it, lvl, city in index.get(core, ())]
    for _, it, lvl, city_item, hit in sorted(found):
        if federal_only and it[0][:2] not in _FEDERAL_CITIES:
            continue
        if hit[0] == "район" and (lvl != "district" or city_item):
            other.append((prefix_of_oktmo(it[0]), lvl, hit[1], it[1]))
            continue
        out.append((prefix_of_oktmo(it[0]), lvl, hit[1]))
    return out, other


def _guess_region_by_name(parts: list[str], federal_only: bool = False) -> list[str]:
    """Регионы (префиксы ОКТМО), где есть район/город с названием из адреса —
    подробности и уровень совпадения в _guess_matches."""
    return sorted({p for p, _lvl, _part in _guess_matches(parts, federal_only)})




_NOT_SPB_ADMIN_RX = re.compile(r"муниципальн|городск|округ|(?:^|\s)мо(?:\s|$)")


def _guess_namesakes(address: str, parts: list[str], matches: list, other: list,
                     regions: list[str]) -> tuple[dict[str, str], tuple]:
    """Тёзки названия, по которому угадан регион адреса без субъекта РФ
    (ЗБ-130): фильтр уровней ЗА-34 сужает перечень субъектов, когда районов-
    тёзок несколько, но не делает название единственным по стране.

    Возвращает (тёзки другого уровня {префикс: наименование записи} — только
    когда по слову-типу нашёлся один субъект: «Пушкинский район» — городской
    округ в Московской области, а в Оренбургской — «Пушкинский сельсовет»
    (53623434), на 5082f49 это были кандидаты, а с фильтром код 0,8 писался
    без подтверждения; (часть, район, все МО района) — административный район
    Санкт-Петербурга с тем же названием («Пушкинский», «Выборгский район» —
    тёзки района Московской/Ленинградской области): в классификаторе он не
    район (ОКТМО — у МО внутри него, data/spb_districts.json), но объект без
    «Санкт-Петербург» в адресе может стоять в нём; район СПб считается и при
    нескольких субъектах, сам по себе регион не задаёт (иначе «Московский
    район» без субъекта стал бы петербургским — в других городах тоже есть
    Московские районы).

    Тёзка считается, только если остальные найденные части адреса в его
    субъекте тоже есть: «Пушкинский район, г. Пушкино» — Московская область
    без тёзок, город Пушкино есть только там. Район СПб — по точному
    совпадению названия и только у части «… район»/«… р-н»/«… рн» или без
    типа: «г. Пушкин», «муниципальный округ …», «… городской округ» — не он;
    и только пока адрес ему не противоречит (_spb_namesake_refuted: посёлок,
    которого в районе СПб нет, — «Выборгский район, пос. Рощино»). Тёзка
    другого уровня посёлком не снимается: «Пушкинский район, пос. Софрино» —
    кандидаты Московской и Оренбургской областей, ровно как на 5082f49 (там
    эти записи были совпадениями; район СПб — новый тёзка, поэтому он не
    должен гасить адрес, который и 5082f49, и HEAD определяли однозначно)."""
    by_part: dict[str, set[str]] = {}
    for p, _lvl, part in matches:
        by_part.setdefault(part, set()).add(p)
    for p, _lvl, part, _name in other:
        by_part.setdefault(part, set()).add(p)

    def fits(prefix: str, part: str) -> bool:
        return all(prefix in regs for q, regs in by_part.items() if q != part)

    others: dict[str, str] = {}
    if len(regions) == 1:
        for p, _lvl, part, name in other:
            if p not in regions and fits(p, part):
                others.setdefault(p, name)
    spb: tuple = ()
    if regions and "40" not in regions:
        for part in parts:


            if _part_kind(part) == "город" or _NOT_SPB_ADMIN_RX.search(_norm(part)):
                continue
            core = _core(part)
            district = next((d for d in spb_districts() if core and _core(d) == core), "")
            if not district or not fits("40", part):
                continue
            name, cands = _spb_district_candidates(part)
            if name == district and cands \
                    and not _spb_namesake_refuted(address, parts, part, cands, regions):
                spb = (part, district, [dict(c, region="40") for c in cands])
                break
    return others, spb


def _spb_namesake_refuted(address: str, parts: list[str], part: str, mos: list[dict],
                          regions: list[str]) -> bool:
    """ЭКО.DOC."""
    rest = [c for c in (_core(p) for p in parts if p != part) if c]
    if not rest:
        return False
    words = {w for c in rest for w in c.split() if len(w) >= 4}

    def named(name: str) -> bool:
        return _match_score(_core(name), rest, words) > 0

    if any(named(c.get("matched", "")) for c in mos):
        return False
    district_core = _core(part)
    for prefix in regions:
        region_name = REGION_NAME_BY_PREFIX.get(prefix, "")

        if not region_name or _region_of(region_name)[:1] != [prefix]:
            continue
        r = resolve(f"{region_name}, {address}", limit=1)
        top = next(iter(r.get("candidates") or []), None)
        if not top or r.get("region") != prefix or top.get("level_code") != "settlement" \
                or float(top.get("confidence") or 0) < 0.9:
            continue
        it = _find_item(top.get("oktmo11") or top["oktmo"])
        inside = _find_item(top["oktmo"][:5] + "000")
        if it and inside and _core(inside[1]) == district_core \
                and (named(it[1]) or (len(it) > 2 and named(it[2]))):
            return True
    return False


_ADJ_END = re.compile(r"(ский|ская|ское|ского|ской|ском|ских|инский|инская|ый|ий|ая|"
                      r"ое|ого|ой|ом|ых|их|ск|ин|ина|ино|а|я|о|е|ы|и|ь|й)$")


def _stem(s: str) -> str:
    """«истринский» → «истр», «истра» → «истр», «всеволожск» → «всеволож»."""
    prev = None
    while prev != s and len(s) > 4:
        prev = s
        s = _ADJ_END.sub("", s)
    return s


def _match_score(item_core: str, part_cores: list[str], words: set[str],
                 stems: bool = False) -> float:
    """Насколько название из классификатора совпало с частями адреса."""
    if not item_core:
        return 0.0
    best = 0.0
    for pc in part_cores:
        if not pc:
            continue
        if pc == item_core:
            return 1.0

        a, b = pc, item_core
        if len(a) >= 5 and len(b) >= 5 and (a.startswith(b) or b.startswith(a)):
            best = max(best, 0.85 if abs(len(a) - len(b)) <= 3 else 0.7)
        elif stems and " " not in a and " " not in b:
            sa, sb = _stem(a), _stem(b)
            if len(sa) >= 4 and len(sb) >= 4 and (sa == sb or sa.startswith(sb)
                                                  or sb.startswith(sa)):
                best = max(best, 0.7)
    if best == 0.0 and item_core in words and len(item_core) >= 4:
        best = 0.8
    if best == 0.0 and " " in item_core:
        toks = [t for t in item_core.split() if len(t) >= 4]
        if toks and all(t in words for t in toks):
            best = 0.75
    return best












GUESSED_REGION_ENV = "ECODOC_OKTMO_GUESSED_REGION"


def guessed_region_mode() -> str:
    """«code» (умолчание) — код 0,9 с пометкой; «candidates» — только кандидаты."""
    v = os.environ.get(GUESSED_REGION_ENV, "").strip().lower()
    return "candidates" if v in ("candidates", "candidate", "кандидаты") else "code"


def _bare_name(address: str, parts: list[str]) -> bool:
    """Адрес — одно голое название: без слова-типа (г./район/округ/д.), без
    улицы и без цифр («Тверской», «Народный», «Колпино»)."""
    if len(parts) != 1 or _part_kind(parts[0]) or re.search(r"\d", address):
        return False
    if _STREET_RX.search(address) or _HEAD_TYPE_RX.match(address.strip()):
        return False
    return _norm(parts[0]) == _norm(address)


def _result(prefix: str, **kw) -> dict:


    out = {"oktmo": "", "value": "", "level": "", "level_code": "", "confidence": 0.0,
           "candidates": [], "region": prefix,
           "region_name": REGION_NAME_BY_PREFIX.get(prefix, ""),
           "subject": OKTMO_PREFIX_TO_SUBJECT.get(prefix, ""),
           "source": "oktmo_full", "note": "", "oktmo11": "", "region_guessed": False}
    out.update(kw)
    return out


def _candidates_across_regions(address: str, regions: list[str]) -> list[dict]:
    """ЭКО.DOC."""
    out: list[dict] = []
    for prefix in regions:
        name = REGION_NAME_BY_PREFIX.get(prefix, "")



        if not name or _region_of(name)[:1] != [prefix]:
            continue
        r = resolve(f"{name}, {address}", limit=1)
        top = next(iter(r.get("candidates") or []), None)
        if not top or r.get("region") != prefix or r.get("level_code") == "region":
            continue
        c = dict(top)
        c["confidence"] = min(float(c.get("confidence") or 0), 0.55)
        c["region"] = prefix
        out.append(c)
    return sorted(out, key=lambda c: (-c["confidence"], c["oktmo"]))


def resolve(address: str, limit: int = 5) -> dict:
    """Адрес → {oktmo, value, level, confidence, candidates[:limit], region…}.

    Никогда не бросает исключений: если ничего не нашли — oktmo пустой,
    confidence 0 и пояснение в 'note'. Уверенность: ≥0.9 — единственное точное
    совпадение поселения/НП внутри найденного района; ≥0.8 — точное совпадение
    без района; ≤0.6 — только район (у которого есть поселения) или регион."""
    address = str(address or "").strip()
    if not address:
        return _result("", note="адрес пустой")
    if not full_catalog():
        return _result("", note="полный классификатор ОКТМО (data/oktmo_full.json.gz) не найден")
    parts = _split_address(address)
    regions = _region_of(address)
    note = ""
    guessed = ""
    if not regions:
        matches, other = _guess_scan(parts, federal_only=bool(_INNER_CITY_RX.search(address)))
        regions = sorted({p for p, _lvl, _part in matches})






        others, spb = _guess_namesakes(address, parts, matches, other, regions)
        if len(regions) == 1 and not others and not spb:


            guessed = ("субъект РФ в адресе не указан — регион определён по названию "
                       f"({REGION_NAME_BY_PREFIX.get(regions[0], regions[0])}, единственное "
                       "совпадение по стране), подтвердите")
        if len(regions) > 1 or others or spb:









            pool = regions + sorted(others)
            cands = _candidates_across_regions(address, pool)
            if spb:
                cands = sorted(cands + spb[2], key=lambda c: (-c["confidence"], c["oktmo"]))
            without = [r for r in pool if all(c.get("region") != r for c in cands)]
            names = ", ".join(REGION_NAME_BY_PREFIX.get(r, r)
                              + (f" (тёзка другого уровня: «{others[r]}»)" if r in others else "")
                              for r in pool)
            if spb:
                names += (f", {REGION_NAME_BY_PREFIX.get('40', 'Санкт-Петербург')} "
                          f"(административный район «{spb[1]}» — не муниципальное образование, "
                          f"ОКТМО у {len(spb[2])} МО внутри него, в списке все)")
            found_parts = list(dict.fromkeys(part for _p, _lvl, part in matches))
            kind = {"район": "район/округ", "город": "город"}.get(
                _part_kind(found_parts[0]) if found_parts else "",
                "тип не указан: район, округ, город, сельсовет или посёлок")
            what = "/".join(f"«{p}»" for p in found_parts) or "название"
            total = len(pool) + (1 if spb else 0)
            note = (f"регион в адресе не указан, а {what} ({kind}) встречается в "
                    f"нескольких субъектах ({total}): {names}")
            per = "по одному МО на субъект" + (
                f", для Санкт-Петербурга — все МО района «{spb[1]}»" if spb else "")
            if cands and not without:
                note += f" — выберите из списка ({per}) или допишите субъект РФ"
            elif cands:
                note += (f" — выберите из списка (кандидаты есть для {total - len(without)} из "
                         f"{total}; для {', '.join(REGION_NAME_BY_PREFIX.get(r, r) for r in without)} "
                         "муниципальное образование по классификатору не подобрано) "
                         "или допишите субъект РФ")
            else:
                note += " — допишите субъект РФ"
            return _result("", level_code="region_pick" if cands else "",
                           confidence=0.5 if cands else 0.0, candidates=cands, note=note)
    if not regions:
        return _result("", note="регион (субъект РФ) в адресе не распознан — "
                                "допишите область/республику/город")
    prefix = regions[0]
    region_name = REGION_NAME_BY_PREFIX.get(prefix, "")




    admin: list[str] = []
    admin_named: list[str] = []
    if prefix == "40":
        if _NUMBERED_MO_INLINE_RX.search(address):

            parts = _split_address(_NUMBERED_MO_INLINE_RX.sub(r", \1, ", address))
        kept: list[str] = []
        for p in parts:
            found, rest = _spb_admin_split(p)
            admin += [phrase for phrase, _d in found]
            admin_named += [d for _phrase, d in found]
            if rest:
                kept.append(rest)
        parts = kept


    rxs = dict(_REGION_RX)[prefix]
    rcore = _core(region_name)
    part_cores = []
    for p in parts:
        c = _core(p)
        if not c or c == rcore:
            continue
        low = _norm(p)
        if any(rx.search(low) for rx in rxs) and (
                _REGION_WORD.search(low) or prefix in _STANDALONE
                or (len(c.split()) == 1 and c.endswith("ая"))):
            continue
        part_cores.append(c)
    words = {w for c in part_cores for w in c.split() if len(w) >= 4}

    items = _items_of_region(prefix)
    federal_city = prefix in ("40", "45", "67")

    dscore: dict[str, float] = {}
    has_children: set[str] = set()
    for it in items:
        lvl = level_of(it[0])
        if lvl == "settlement":
            has_children.add(it[0][:5])
        if lvl != "district" or federal_city:
            continue
        sc = _match_score(_catalog_core(it[1]), part_cores, words, stems=True)
        if len(it) > 2:
            sc = max(sc, _match_score(_catalog_core(it[2]), part_cores, words) * 0.9)
        if sc > 0:
            dscore[it[0][:5]] = max(dscore.get(it[0][:5], 0), sc)
    hard = [d for d, s in dscore.items() if s >= 0.85]

    if len(hard) == 1:
        d_item = _find_item(hard[0] + "000")
        consumed = {_core(d_item[1])} if d_item else set()
        part_cores = [c for c in part_cores if c not in consumed]


    scored: list[tuple[float, list]] = []
    for it in items:
        lvl = level_of(it[0])
        if lvl in ("region", "group", ""):
            continue
        if lvl == "district" and not federal_city and it[0][:5] in has_children:

            sc = dscore.get(it[0][:5], 0)
            if sc > 0:
                scored.append((sc * 0.6, it))
            continue
        sc = _match_score(_catalog_core(it[1]), part_cores, words)
        if sc <= 0 and len(it) > 2:
            sc = _match_score(_catalog_core(it[2]), part_cores, words) * 0.9
        if sc > 0:
            scored.append((sc, it))
    if not scored:
        code = prefix + "000000" if len(prefix) == 2 else prefix + "00000"
        note = ("в адресе распознан только регион — район/поселение "
                "не найдены, уточните адрес или выберите ОКТМО вручную")
        if admin:


            district, cands = _spb_district_candidates(admin_named[0] or admin[0])
            if cands:
                note = (f"ОКТМО не определён однозначно: {district} район — "
                        f"{len(cands)} МО, выберите (административный район "
                        f"Санкт-Петербурга «{admin[0]}» — не муниципальное образование, "
                        f"ОКТМО присваивается муниципальному округу внутри него)")
                return _result(prefix, oktmo="", value=f"Санкт-Петербург, {district} район",
                               level=LEVEL_RU["district"], level_code="district_pick",
                               confidence=0.5, candidates=cands,
                               district=district, note=note)
            note = (f"в адресе административный район Санкт-Петербурга («{admin[0]}»), "
                    f"а ОКТМО присваивается муниципальному округу внутри него — укажите "
                    f"округ (например, «муниципальный округ …») или уточните адрес")
        return _result(prefix, oktmo=code, value=region_name, level=LEVEL_RU["region"],
                       level_code="region", confidence=0.3, region_guessed=bool(guessed),
                       note="; ".join(x for x in (note, guessed) if x))



    if len(hard) == 1:
        inside = [(s, it) for s, it in scored if it[0][:5] == hard[0]]
        if any(level_of(it[0]) != "district" for _s, it in inside):
            scored = inside
    soft = {d for d, s in dscore.items() if s >= 0.6}
    if soft and any(it[0][:5] in soft for _s, it in scored) \
            and any(it[0][:5] not in soft for _s, it in scored):
        scored = [(s, it) for s, it in scored if it[0][:5] in soft]


    best: dict[str, dict] = {}
    for sc, it in scored:
        lvl = level_of(it[0])
        code8 = it[0][:8]
        score = sc
        if lvl != "district" and (it[0][:5] in soft or it[0][:5] in hard):
            score = min(1.0, score + 0.1)
        cand = best.get(code8)
        if not cand or score > cand["confidence"]:
            lvl_out = "settlement" if lvl == "locality" else lvl
            if lvl == "district" and (federal_city or code8[:5] not in has_children):
                lvl_out = "district_final"
            best[code8] = {"oktmo": code8, "value": _label_for(prefix, it, code8),
                           "level": {"district_final": "муниципальный / городской округ",
                                     "district": LEVEL_RU["district"],
                                     "settlement": LEVEL_RU["settlement"]}[lvl_out],
                           "level_code": lvl_out, "confidence": round(score, 2),
                           "oktmo11": it[0] if lvl == "locality" else "",
                           "matched": it[1]}
    cands = sorted(best.values(), key=lambda c: (-c["confidence"], c["oktmo"]))
    top = cands[0]
    conf = top["confidence"]
    note = ""
    if len(cands) > 1 and cands[1]["confidence"] >= conf - 0.05:
        conf = min(conf, 0.55)
        note = "несколько подходящих муниципальных образований — выберите из списка"
    if top["level_code"] == "district":
        conf = min(conf, 0.6)
        note = ("найден только район — поселение или населённый пункт в адресе "
                "не распознаны; ОКТМО района для платы обычно не используется")
    flagged: dict = {}
    if guessed:





















        conf = min(conf, 0.9)
        flagged = {"region_guessed": True, "region_confidence": round(conf, 2)}
        note = "; ".join(x for x in (note, guessed) if x)
        for c in cands:
            c["confidence"] = min(c["confidence"], 0.9)
        bare = _bare_name(address, parts)
        if bare or guessed_region_mode() == "candidates":
            why = ("в адресе одно название без типа (город/район/округ), улицы и дома"
                   if bare else "код без субъекта РФ не записывается (режим «только кандидаты»)")
            for c in cands:
                c["confidence"] = min(c["confidence"], 0.55)
            return _result(prefix, oktmo="", level_code="region_guess", confidence=0.5,
                           candidates=cands[:limit],
                           note=f"{note}; {why} — выберите из списка или допишите субъект РФ и адрес",
                           **flagged)
    return _result(prefix, oktmo=top["oktmo"], value=top["value"], level=top["level"],
                   level_code=top["level_code"], confidence=round(conf, 2),
                   candidates=cands[:limit], oktmo11=top.get("oktmo11", ""), note=note,
                   **flagged)


def _label_for(prefix: str, it: list, code8: str) -> str:
    """Подпись кандидата: регион, район, поселение/НП."""
    names = [REGION_NAME_BY_PREFIX.get(prefix, "")]
    lvl = level_of(it[0])
    if lvl in ("settlement", "locality"):
        d = _find_item(it[0][:5] + "000")
        if d and d[1] and d[0] != code8:
            names.append(d[1])
        if lvl == "locality":
            s = _find_item(code8)
            if s and s[1] and s[1] != it[1]:
                names.append(s[1])
    names.append(it[1])
    return ", ".join(n for n in names if n)


def _find_item(code: str) -> list | None:
    for it in _items_of_region(prefix_of_oktmo(code)):
        if it[0] == code:
            return it
    return None







_OSM_URL = "https://nominatim.openstreetmap.org/search"
_OSM_UA = {"User-Agent": "EKO.DOC (ecology reporting; github.com/slavkad3107-cloud)"}


_OSM_STATE = threading.local()


def _describe_error(e: BaseException) -> str:
    """Короткое честное описание исключения: тип + текст (у TimeoutError и
    RemoteDisconnected текст бывает пустым — тогда хотя бы тип)."""
    text = re.sub(r"\s+", " ", str(e) or "").strip()
    name = type(e).__name__
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if not text:
        return {"TimeoutError": "timed out", "timeout": "timed out"}.get(name, name)
    return text if name in ("URLError", "OSError") else f"{name}: {text}"[:160]


def osm_last_error() -> str:
    return getattr(_OSM_STATE, "error", "") or ""


def _osm_query(address: str, timeout: float) -> list[dict]:
    """Сырые ответы Nominatim (список), [] при любой ошибке сети; причина
    ошибки — в osm_last_error()."""
    _OSM_STATE.error = ""
    if os.environ.get("ECODOC_OFFLINE"):
        _OSM_STATE.error = "сеть отключена (ECODOC_OFFLINE=1)"
        return []
    import urllib.parse



    q = urllib.parse.urlencode({"q": address, "format": "jsonv2", "addressdetails": 1,
                                "limit": 8, "accept-language": "ru", "countrycodes": "ru"})
    req = urllib.request.Request(f"{_OSM_URL}?{q}", headers=_OSM_UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as e:
        _OSM_STATE.error = _describe_error(e)
        return []
    except Exception as e:
        _OSM_STATE.error = _describe_error(e)
        return []
    return data if isinstance(data, list) else []


_OSM_ABBR = [(r"\bпр-кт\b\.?|\bпр-т\b\.?|\bпросп\b\.?|\bпр\b\.", "проспект"),
             (r"\bул\b\.?", "улица"), (r"\bпер\b\.?", "переулок"), (r"\bнаб\b\.?", "набережная"),
             (r"\bш\b\.", "шоссе"), (r"\bб-р\b\.?", "бульвар"), (r"\bпл\b\.", "площадь"),
             (r"\bпр-д\b\.?", "проезд"), (r"\bд\b\.\s*(?=\d)", ""), (r"\bлит\b\.?\s*[а-яa-z]\b", ""),
             (r"\bоф\b\.?\s*\d+", ""), (r"\bпом\b\.?\s*\w+", ""), (r"\bкорп\b\.?\s*\d+", "к\\g<0>"),



             (r"\b(?:земельный\s+)?участок\b\.?\s*(?=\d)", ""), (r"\bз/у\s*(?=\d)", ""),
             (r"\bуч\b\.?\s*(?=\d)", "")]


def _for_osm(address: str) -> str:
    """Адрес в виде, который лучше понимает Nominatim: без индекса и офиса,
    с раскрытыми «пр.», «ул.», «ш.» (он не знает наших сокращений)."""
    s = re.sub(r"\b\d{6}\b", " ", str(address or ""))
    s = re.sub(r"(?i)^.*?по адресу\s*:?", " ", s)
    for rx, rep in _OSM_ABBR:
        s = re.sub(rx, rep, s, flags=re.I)
    s = re.sub(r"\bк\s*корп\b\.?", "к", s, flags=re.I)
    s = re.sub(r"\s*,\s*", ", ", s)
    return re.sub(r"\s+", " ", s).strip(" ,")


def _osm_hits(address: str, timeout: float) -> list[dict]:
    """Сырые ответы геокодера на адрес: как есть → без «… район» (районы
    внутри города Nominatim не знает: «Невский район» даёт 0 результатов,
    проверено 18.10.2026) → исходная строка без подготовки. Часть «… рн»
    (без дефиса) — тот же район, что «… р-н» (Х-32, волна ЗБ): если запрос
    как есть ничего не дал, повтор идёт и без неё; так же «р- н», «р - н»,
    «р–н». Район Санкт-Петербурга и город/посёлок/улица в одной части
    («Колпинский рн г. Колпино») — из повтора уходит только словосочетание
    района, остальное остаётся (_spb_admin_split, второй заход Х-32)."""
    prepared = _for_osm(address)
    hits = _osm_query(prepared, timeout)
    if not hits:
        kept: list[str] = []
        for p in prepared.split(", "):
            found, rest = _spb_admin_split(p)
            if any(d for _phrase, d in found):
                if rest:
                    kept.append(rest)
            elif not _OSM_DISTRICT_RX.search(p):
                kept.append(p)
        shorter = ", ".join(kept)
        if shorter and shorter != prepared:
            hits = _osm_query(shorter, timeout)
    if not hits and prepared != address.strip():
        hits = _osm_query(address, timeout)
    return hits


def _osm_is_road(hit: dict) -> bool:
    """Ответ уровня улицы (jsonv2: addresstype=road, category=highway), без
    дома. В тестовых заглушках без этих полей — не улица (как раньше)."""
    return (str(hit.get("addresstype") or "") == "road"
            or str(hit.get("category") or hit.get("class") or "") == "highway")


def _osm_variants(address: str, timeout: float = 6) -> list[dict]:
    """Адрес → [{variant: «регион, район, поселение/НП» (без улицы и дома),
    road: уровень улицы, house: дом найден и совпал с номером из адреса,
    postcode: индекс совпал с индексом из адреса}] в порядке выдачи
    геокодера; один и тот же вариант не повторяется, но у него копятся
    segments (сколько участков улицы в этом МО нашлось)."""
    out: list[dict] = []
    hits = _osm_hits(address, timeout)
    prepared = _for_osm(address)
    numbers = set(re.findall(r"(?<![\d:])\d{1,4}(?:[а-яa-z]\b)?", prepared.lower()))
    index = (re.search(r"\b\d{6}\b", str(address or "")) or [None])[0] if address else None
    for hit in hits:
        a = hit.get("address") or {}
        parts = []
        for key in ("state", "county", "municipality", "city", "town", "city_district",
                    "suburb", "village", "hamlet"):
            v = str(a.get(key) or "").strip()
            if v and v not in parts and not re.search(r"федеральный округ", v, re.I):
                parts.append(v)
        s = ", ".join(parts)
        if not s:
            continue
        hn = str(a.get("house_number") or "").strip().lower().replace(" ", "")
        rec = {"variant": s, "road": _osm_is_road(hit),
               "house": bool(hn) and (hn in numbers or re.sub(r"\D", "", hn) in numbers),
               "postcode": bool(index) and str(a.get("postcode") or "") == index,
               "segments": 1}
        same = next((x for x in out if x["variant"] == s), None)
        if same is None:
            out.append(rec)
        else:
            same["segments"] += 1
            same["road"] = same["road"] and rec["road"]
            same["house"] = same["house"] or rec["house"]
            same["postcode"] = same["postcode"] or rec["postcode"]
    return out


def _osm_addresses(address: str, timeout: float = 6) -> list[str]:
    """Варианты адреса по OSM без улицы и дома (строки, без дублей)."""
    return [v["variant"] for v in _osm_variants(address, timeout)]


def resolve_online(address: str, timeout: float = 6) -> dict:
    """Уточнить адрес через OSM и найти ОКТМО в классификаторе. Как resolve():
    не бросает исключений; source = 'osm+oktmo_full'.

    Дом найден (house_number совпал) — уверенный код (как и раньше; ответы
    без признаков уровня — тоже). Геокодер нашёл ТОЛЬКО улицу — код не
    выдумывается: все МО, по которым она проходит, становятся кандидатами с
    числом участков (≤ 0,6 для единственного МО, 0,55 при нескольких),
    osm_street_only=True и честная записка. Совпавший почтовый индекс
    участок улицы «домом» НЕ делает: один индекс у длинной набережной стоит
    и у участка одного округа, и у участка соседнего (живой
    ответ Nominatim 22.10.2026) — МО он не различает, поэтому лишь
    поднимает такого кандидата на 0,05 (не выше 0,65 — ниже порога
    автозаписи 0,8; ревью зоны O, замечание 1)."""
    variants = _osm_variants(address, timeout)
    if not variants:
        err = osm_last_error()
        return _result("", source="osm", note=(f"геокодер OSM недоступен: {err}" if err
                                               else "геокодер OSM не нашёл адрес"))
    firm = [v for v in variants if not v["road"] or v["house"]]
    streets = [v for v in variants if v["road"] and not v["house"]]
    best: dict = {}
    cands: list[dict] = []


    street_mo: dict[str, dict] = {}
    for v in streets:
        r = resolve(v["variant"])
        if not r.get("oktmo") or r.get("level_code") == "region":
            continue
        m = street_mo.setdefault(r["oktmo"], {"r": r, "segments": 0, "variant": v["variant"],
                                              "postcode": False})
        m["segments"] += v["segments"]
        m["postcode"] = m["postcode"] or bool(v.get("postcode"))
    for i, v in enumerate(firm):
        r = resolve(v["variant"])
        if not r.get("oktmo") or r.get("level_code") == "region":
            continue



        penalty = round(0.1 * i, 2)
        r["confidence"] = round(max(0.0, r["confidence"] - penalty), 2)
        for c in r.get("candidates") or []:
            c = dict(c)
            c["confidence"] = round(max(0.0, c["confidence"] - penalty), 2)
            if all(c["oktmo"] != x["oktmo"] for x in cands):
                cands.append(c)
        if not best or r["confidence"] > best["confidence"]:
            best = r
            best["osm_address"] = v["variant"]
    if street_mo:
        base = 0.6 if len(street_mo) == 1 else 0.55
        for m in street_mo.values():
            m["conf"] = round(base + (0.05 if m["postcode"] else 0.0), 2)
        ranked = sorted(street_mo.items(),
                        key=lambda kv: (-kv[1]["conf"], -kv[1]["segments"], kv[0]))
        for code, m in ranked:
            r = m["r"]
            c = {"oktmo": code,
                 "value": f"{r['value']} (OSM: улица проходит по этому МО, участков — {m['segments']}"
                          + (", индекс совпал" if m["postcode"] else "") + ")",
                 "level": r["level"], "level_code": r["level_code"], "confidence": m["conf"],
                 "oktmo11": "", "matched": r["value"], "osm_segments": m["segments"],
                 "osm_street_only": True}
            prev = next((x for x in cands if x["oktmo"] == code), None)
            if prev is None:
                cands.append(c)
            elif prev["confidence"] < m["conf"]:
                prev.update(c)
        if not best:
            code, m = ranked[0]
            best = dict(m["r"])
            best["osm_address"] = m["variant"]
            best["confidence"] = m["conf"]
            best["osm_street_only"] = True
            what = ", ".join(f"{m2['r']['value'].split(', ')[-1]} — {m2['segments']}"
                             + (" (индекс совпал)" if m2["postcode"] else "")
                             for _c, m2 in ranked)
            best["note"] = ("по OSM найдена только улица (дом/участок не найден), "
                            + (f"она проходит по нескольким МО (участков: {what}) — выберите"
                               if len(ranked) > 1 else
                               f"она лежит в одном МО ({what}) — подтвердите"))
    if not best:
        return _result("", source="osm", note="по данным OSM муниципальное образование "
                                             "в классификаторе не найдено",
                       candidates=cands[:5])
    best["source"] = "osm+oktmo_full"
    best["candidates"] = sorted(cands, key=lambda c: -c["confidence"])[:5]
    if (not best.get("osm_street_only") and len(best["candidates"]) > 1
            and best["candidates"][1]["confidence"] >= best["confidence"] - 0.05):
        best["confidence"] = min(best["confidence"], 0.55)
        best["note"] = "геокодер нашёл несколько мест по этому адресу — выберите из списка"
    return best


def describe(code: str) -> dict:
    """Код ОКТМО → {oktmo (цифры), value (название по классификатору), level,
    known (есть в классификаторе), region_name, format_ok (8 или 11 цифр)}.
    Для ручного ввода/подтверждения в GUI: формат проверяется, незнакомый
    код не отвергается, а помечается."""
    digits = re.sub(r"\D", "", str(code or ""))
    out = {"oktmo": digits, "value": "", "level": "", "known": False,
           "region_name": REGION_NAME_BY_PREFIX.get(prefix_of_oktmo(digits), ""),
           "format_ok": len(digits) in (8, 11)}
    if not out["format_ok"]:
        return out
    it = _find_item(digits)
    if it is None and len(digits) == 11:
        it = _find_item(digits[:8])
    if it is not None:
        out["known"] = _find_item(digits) is not None
        out["value"] = _label_for(prefix_of_oktmo(digits), it, it[0][:8])
        out["level"] = LEVEL_RU.get(level_of(it[0]), "")
    return out


def _as_hit(res: dict) -> dict:
    return {"oktmo": res["oktmo"], "okato": "", "fias": "", "value": res["value"],
            "source": res.get("source", "oktmo_full"), "level": res["level"],
            "confidence": res["confidence"], "candidates": res.get("candidates", []),
            "note": res.get("note", ""), "region_guessed": bool(res.get("region_guessed"))}


def by_address(address: str, timeout: int = 15, online: bool | None = None) -> dict:
    """Вернуть {'oktmo', 'okato', 'fias', 'value', 'source', 'level',
    'confidence', 'candidates'} по адресу.

    Порядок: пользовательский справочник ключевых слов → полный классификатор
    → (если не уверен и разрешена сеть) геокодер OSM + классификатор → DaData
    при токене. Иначе — OktmoError с коротким честным текстом (причина
    оффлайн-отказа и, если ходили, причина отказа сети); кандидаты — в
    e.candidates (все МО района СПб при «Невский район» без округа).

    online: True — в сеть можно (кнопка «Определить по адресу»); False — только
    оффлайн (приём); None — по online_allowed()/ECODOC_OFFLINE (см. шапку).
    Любое непредвиденное исключение становится OktmoError с типом и текстом —
    пустых сообщений об ошибке не бывает."""
    try:
        return _by_address(address, timeout, online)
    except OktmoError:
        raise
    except Exception as e:
        err = OktmoError(f"ОКТМО по адресу не определён: сбой подбора — {_describe_error(e)}")
        err.candidates = []
        raise err from e


def _by_address(address: str, timeout: int, online: bool | None) -> dict:
    hit = _lookup_offline(address)
    if hit:
        return hit
    res = resolve(address)
    if res.get("oktmo") and res.get("confidence", 0) >= 0.8:
        return _as_hit(res)
    online_note = ""
    online_res: dict = {}
    if _online_enabled(online):
        online_res = resolve_online(address, timeout=min(timeout, 8))
        if online_res.get("oktmo") and online_res.get("confidence", 0) >= 0.8:
            return _as_hit(online_res)
        online_note = str(online_res.get("note") or "")




    cands = list(res.get("candidates") or [])
    allowed = ({c["oktmo"] for c in cands} if res.get("level_code") == "district_pick" else None)
    dropped: list[str] = []
    for c in online_res.get("candidates") or []:
        if allowed is not None and c["oktmo"] not in allowed:
            dropped.append(str(c.get("value") or c["oktmo"]))
            continue
        prev = next((x for x in cands if x["oktmo"] == c["oktmo"]), None)
        if prev is None:
            cands.append(dict(c))
        elif c.get("confidence", 0) > prev.get("confidence", 0):
            prev.update(c)
    if dropped:
        online_note = "; ".join(x for x in (online_note, "вне района из адреса: "
                                            + "; ".join(dropped)[:200]) if x)
    cands.sort(key=lambda c: -c.get("confidence", 0))


    keep = len(cands) if res.get("level_code") in ("district_pick", "region_pick", "region_guess") else 5
    token = os.environ.get("DADATA_TOKEN", "")
    if token and _online_enabled(online):
        try:
            d = _dadata(address, token, timeout)
            d["candidates"] = cands[:keep]
            return d
        except OktmoError as e:
            if not cands:
                raise
            online_note = "; ".join(x for x in (online_note, str(e)) if x)
    if cands:
        generic = "ОКТМО по адресу определён неоднозначно — выберите из списка"
        note = str(res.get("note") or "")
        if res.get("level_code") in ("district_pick", "region_pick", "region_guess"):
            msg = note or generic
        elif note and (res.get("region_guessed") or not online_note):




            msg = (f"ОКТМО по адресу определён неоднозначно: {note}"
                   if "выберите из списка" in note else f"{generic}; {note}")
        else:
            msg = generic
        err = OktmoError(msg + (f" (сеть: {online_note})" if online_note else ""))
        err.candidates = cands[:keep]
        raise err
    msg = "ОКТМО по адресу не найден: " + (res.get("note") or "нет совпадений в классификаторе")
    if online_note:
        msg += f"; {online_note}"
    err = OktmoError(msg)
    err.candidates = []
    raise err










_DOC_WINDOW = 260
_MO_MENTION_RX = re.compile(r"(?i)муниципальн\w*\s+округ\w*\s*[«\"']?\s*")
_CADASTRE_RX = re.compile(r"\d{2}:\d{2}:\d{6,7}:\d+")

_ADDR_STOP = {"строительн", "площадк", "объект", "участок", "участк", "земельн",
              "здани", "дом", "литер", "помещ", "офис", "кадастров", "номер",
              "строител", "стройк", "территори", "адрес", "санкт", "петербург",
              "москв", "севастопол", "город", "район", "округ", "муниципальн",
              "внутригородск", "образовани", "федеральн", "значени", "набережн",
              "улиц", "проспект", "переул", "шоссе", "бульвар", "площад", "проезд",
              "аллея", "линия", "тупик", "корпус", "строени", "владени", "квартал"}






_MONTH_STEMS = ("январ", "феврал", "март", "апрел", "июн", "июл", "август",
                "сентябр", "октябр", "ноябр", "декабр")

_STREET_TYPE_RX = re.compile(
    r"(?<![а-яё])(?:наб|набережн\w*|ул|улиц\w*|пр-кт|пр-т|пр-д|пркт|пр|просп\w*|пер|переул\w*|ш|шоссе|"
    r"лини\w+|бульвар\w*|б-р|пл|площад\w*|проезд\w*|алле\w+|тупик\w*|дор|дорог\w*|"
    r"д|дом\w*|уч|участ\w*|з/у|зу|кв-л|квартал\w*|корп\w*|лит\w*|стр\w*)(?![а-яё])")


def _month_like(key: str) -> bool:
    return any(key.startswith(ms) or ms.startswith(key) for ms in _MONTH_STEMS)


def _key_pos(window: str, key: str) -> int:
    """Позиция основы улицы адреса в окне (-1 — нет; правила — _key_near).
    Короткая основа (3–4 знака, ключ улицы с меткой — _street_keys, X9-3) —
    только у метки улицы вплотную («ул. мира», «лесная ул.») и в слове не
    длиннее основы с окончанием («мир» не находится в «мировой», «лен» — в
    «ленинградская»)."""
    for m in re.finditer(r"(?<![а-яё])" + re.escape(key), window):
        if len(key) < 5:
            word = re.match(r"[а-яё-]*", window[m.start():]).group(0)
            if len(word) <= len(key) + 3 and _short_key_labelled(window, m.start(), m.start() + len(word)):
                return m.start()
            continue
        if not _month_like(key):
            return m.start()
        if _STREET_TYPE_RX.search(window[max(0, m.start() - 40):m.end() + 40]):
            return m.start()
    return -1


def _short_key_labelled(text: str, start: int, end: int) -> bool:
    """Слово text[start:end] стоит вплотную к метке улицы — после неё («ул.
    мира», «ул. 2-я тихая») или перед ней («лесная ул.»)."""
    return bool(_LABEL_BEFORE_WORD_RX.search(text[max(0, start - 30):start])
                or _LABEL_AFTER_WORD_RX.match(text, end))


def _key_near(window: str, key: str) -> bool:
    """Основа улицы адреса есть в окне — как НАЧАЛО слова («москов» не
    находится внутри «Московская застава» — имени самого округа, а оно из
    окна вырезано); месяцеподобная основа — только при типе адресного
    элемента в ±40 знаках."""
    return _key_pos(window, key) >= 0


def _first_key_pos(window: str, keys) -> int:
    """Первая позиция любой основы улицы адреса в окне (-1 — нет)."""
    found = [p for p in (_key_pos(window, k) for k in keys or ()) if p >= 0]
    return min(found) if found else -1


def _street_keys(address: str) -> tuple[list[str], list[str]]:
    """(основы слов улицы/местности адреса, кадастровые номера) — по чему
    проверяется, что округ в документе стоит рядом с ЭТИМ адресом.

    Независимая проверка ЗП-9 (X9-3): слово сразу после метки улицы («ул.»,
    «пер.», «пр-кт», «наб.», «ш.», «б-р» …) или перед ней («Лесная ул.») —
    ключ при основе от 3 знаков («мира», «лесн», «нов», «тих»; было — только
    от 5, и для «ул. Мира», «Лесная ул.» подбор округа по документам не
    работал вовсе: «в адресе нет улицы»); слова без метки улицы короче 5 букв
    — не ключи, как раньше; служебные (_ADDR_STOP) — не ключи."""
    text = _norm(address)
    cad = _CADASTRE_RX.findall(str(address or ""))
    keys: list[str] = []
    for w in re.findall(r"[а-яё]{5,}", text):
        stem = _stem(w)
        if len(stem) < 5 or any(stem.startswith(s) or s.startswith(stem) for s in _ADDR_STOP):
            continue
        if stem not in keys:
            keys.append(stem)
    for w in _labelled_street_words(address):
        stem = _stem(w)
        if len(stem) < 3 or w in _SHORT_NOT_NAME or _STREET_TYPE_RX.fullmatch(w) \
                or any(stem.startswith(s) or s.startswith(stem) for s in _ADDR_STOP):
            continue
        if stem not in keys and not any(k.startswith(stem) or stem.startswith(k) for k in keys):
            keys.append(stem)
    return keys, cad


def _labelled_street_words(address: str) -> list[str]:
    """Слова-названия улиц адреса вплотную к метке улицы: после метки («ул.
    мира» → «мира», «ул. 2-я тихая» → «тихая»), а если за меткой названия нет
    — перед ней («лесная ул., д. 3» → «лесная»); в пределах одной части адреса
    (до запятой)."""
    out: list[str] = []
    s = str(address or "").lower().replace("ё", "е")
    for part in re.split(r"[,;\n]", s):
        for m in _STREET_LABEL_ONLY_RX.finditer(part):
            nxt = _WORD_AFTER_LABEL_RX.match(part, m.end())
            if nxt and not _STREET_TYPE_RX.fullmatch(nxt.group(1)):
                out.append(nxt.group(1))
                continue
            prev = _WORD_BEFORE_LABEL_RX.search(part[:m.start()])
            if prev and not _STREET_TYPE_RX.fullmatch(prev.group(1)):
                out.append(prev.group(1))
    return out







_FOREIGN_TAIL = 80
_FOREIGN_HEAD = 100
_PARTY_WORD_SPAN = 40



_OWN_TAIL = 200
_PARTY_HEAD = 200

_ADDR_ITEM_CUT_RX = re.compile(r"(?<![\d.])\d{1,2}(?:\.\d{1,2}){0,3}\.\s|;")
_PARTY_WORDS = (r"заказчик|исполнител|подрядчик|лаборатори|организаци|юридическ\w+\s+лиц|"
                r"заявител|арендатор")
_PARTY_ADDR_LABEL_RX = re.compile(
    r"адрес\s*\(\s*место\s+нахождения\s*\)|место\s+нахождения|юридическ\w*\s+адрес|почтов\w*\s+адрес|"
    r"фактическ\w*\s+адрес|"

    r"(?<![а-яё])адрес(?=\s+(?:" + _PARTY_WORDS + r"))")
_PARTY_WORD_RX = re.compile(_PARTY_WORDS)


_PARTY_COLON_LABEL_RX = re.compile(
    r"(?<![а-яё])(?:заказчик|исполнител|подрядчик|генподрядчик|заявител|арендатор|лаборатори)[а-яё]*\s*:")
_OBJECT_WORD_RX = re.compile(r"объект|площадк|строительств|реконструкц")


_PARTY_INNER_COLON_RX = re.compile(
    r"(?:(?<![а-яё])(?:инн|кпп|огрн\w*)|(?<!по\s)(?<![а-яё])(?:юридическ\w*\s+|почтов\w*\s+|фактическ\w*\s+)?"
    r"адрес(?:\s*\([^)]*\))?)\s*:")



_NEXT_FIELD_RX = re.compile(r"мест\w*\s+(?:отбор|проведени|выполнени|производств|расположени)|местоположени|"
                            r"адрес\w*\s+(?:объект|площадк|участк)")

_FIELD_COLON_RX = re.compile(r"(?<!\d):|:(?!\d)")

_HOUSE_LABEL = r"(?:д|дом|уч|участок|участка|з/у|зу|влд|вл|владение|владения)"














HOUSE_NO_PATTERN = r"\d{1,4}(?:\s*[/-]\s*\d{1,4})?(?:[а-яё](?![а-яё])|\s[а-яё](?=\s*(?:[,;)]|$)))?"
_HOUSE_NO = r"(" + HOUSE_NO_PATTERN + r")"
_HOUSE_NO_RX = re.compile(r"(?<![а-яё])" + _HOUSE_LABEL + r"\.?\s*№?\s*" + _HOUSE_NO + r"(?!\d|\.\d)")
_DIGIT_DASH_RX = re.compile(r"(?<=\d)(\s*)[‒–—−](\s*)(?=\d)")
_HOUSE_NO_AT_START_RX = re.compile(r"\s*№?\s*(" + HOUSE_NO_PATTERN + r")(?!\d|\.\d)", re.I)


def dash_digits(text: str) -> str:
    """Длинное тире, «—», «−» между цифрами → дефис той же длины записи
    (пробелы вокруг остаются — позиции в тексте не сдвигаются): «15–17» →
    «15-17», «21 — 23» → «21 - 23»."""
    return _DIGIT_DASH_RX.sub(r"\1-\2", str(text or ""))


def _norm_house_no(no: str) -> str:
    """Номер дома для сравнения: без пробелов и ведущих нулей частей,
    строчными, «ё» → «е», тире между цифрами — дефис («07 / 1» → «7/1»,
    «12-14», «012» → «12», «12 А» → «12а», «15–17» → «15-17»)."""
    s = re.sub(r"\s+", "", dash_digits(str(no or "")).lower().replace("ё", "е"))
    return re.sub(r"(?<!\d)0+(?=\d)", "", s)


def house_number(text) -> str:
    """Номер дома/участка в начале text (после пробелов и «№») по общему
    правилу (HOUSE_NO_PATTERN), приведённый к виду для сравнения
    (_norm_house_no): «12/3», «12а», «15-17»; «» — номера нет. Одно правило для
    ОКТМО (_house_numbers) и для признака одной площадки
    (sanitize_records.site_house_no): «д. 12/3» и «д. 12/5», «д. 12» и «д.
    12а», «15–17» и «15–19» — разные номера; «12А» и «12 а», «15–17» и
    «15-17» — один."""
    s = dash_digits(str(text or "")).lower().replace("ё", "е")
    m = _HOUSE_NO_AT_START_RX.match(s)
    return _norm_house_no(m.group(1)) if m else ""





_STREET_NO_TYPES = (r"ул|улиц\w*|наб|набережн\w*|пр|пр-кт|пр-т|пр-д|пркт|просп|проспект\w*|пер|переул\w*|ш|"
                    r"шоссе|пл|площадь|б-р|бульвар\w*|проезд\w*|лини[яи]|алле[яи]|тупик\w*|туп|дорог[аи]|тракт\w*")


_STREET_LABEL_ONLY_RX = re.compile(r"(?<![а-яё])(?:" + _STREET_NO_TYPES + r")(?![а-яё-])\.?")
_WORD_AFTER_LABEL_RX = re.compile(r"[\s.«»\"'„“]*(?:\d{1,2}-?[а-яё]{1,3}\s+)?([а-яё][а-яё-]*[а-яё])")
_WORD_BEFORE_LABEL_RX = re.compile(r"([а-яё][а-яё-]*[а-яё])[\s.«»\"'„“]*$")
_LABEL_BEFORE_WORD_RX = re.compile(r"(?<![а-яё])(?:" + _STREET_NO_TYPES + r")(?![а-яё-])\.?"
                                   r"[\s«»\"'„“]*(?:\d{1,2}-?[а-яё]{1,3}\s+)?$")
_LABEL_AFTER_WORD_RX = re.compile(r"[\s.«»\"'„“]*(?:" + _STREET_NO_TYPES + r")(?![а-яё-])")
_STREET_NO_RX = re.compile(
    r"(?<![а-яё])(?:" + _STREET_NO_TYPES + r")(?![а-яё-])\.?"
    r"(?:\s*,\s*|\s+[^,\d;:.]*?[а-яё»\"]\s*,?\s*)" + _HOUSE_NO + r"(?![\d/-]|\.\d)")



_NO_AFTER_NAME_RX = re.compile(
    r"[а-яё-]*(?:\s+[а-яё][а-яё-]*){0,2}?\.?(?:\s+(?:" + _STREET_NO_TYPES + r")(?![а-яё-])\.?)?"
    r"(?:\s*,\s*|\s+)(?:" + _HOUSE_LABEL + r"(?![а-яё])\.?\s*№?\s*)?" + _HOUSE_NO + r"(?![\d/-]|\.\d)")

_LEAD_HOUSE_RX = re.compile(r"[\s,.«»\"']*" + _HOUSE_LABEL + r"(?![а-яё])\.?\s*№?\s*" + _HOUSE_NO + r"(?![\d/-])")

_SHORT_NOT_NAME = {"без", "под", "над", "для", "при", "про", "вне", "или", "что", "это", "его",
                   "пом", "кв", "офис", "этаж", "мкр", "тер", "снт", "днт", "ооо", "зао", "оао",
                   "пао", "инн", "кпп", "огрн", "тел", "факс", "сайт", "лит", "корп", "стр",
                   "литер", "дер", "пос", "село", "пгт", "рп", "гор", "обл", "край", "респ"}
_ORDINAL_RX = re.compile(r"\d{1,2}-?[а-яё]{1,3}")


def _field_head(s: str) -> str:
    """Часть строки до первого двоеточия поля (кадастровый номер не режется)."""
    return _FIELD_COLON_RX.split(s, 1)[0]


def _house_numbers(text: str) -> set[str]:
    """Номера домов/участков в записи адреса: «ул. Садовая, д. 12, лит. А» →
    {«12»}; номер сразу за улицей без метки дома тоже (ревью ЗП-7): «ул.
    Садовая, 12», «Садовая ул., 12», «улица Садовая 12» → {«12»}. Кадастровый
    номер номером дома не считается. Номер — целиком по общему правилу
    (house_number): «д. 12/3» → «12/3», «д. 12а» → «12а», «д. 15–17» → «15-17»."""
    s = _CADASTRE_RX.sub(" ", dash_digits(str(text or "")).lower().replace("ё", "е"))
    return {_norm_house_no(n) for n in _HOUSE_NO_RX.findall(s) + _STREET_NO_RX.findall(s)}


def _street_house_no(s: str, pos: int) -> str | None:
    """Номер дома улицы, слово-название которой начинается в s с позиции pos:
    сразу за названием («садовая, 12», «садовой ул., д. 12») или первый номер
    с меткой дома/участка до следующей улицы с названием («садовая, лит. а,
    д. 90»); None — номера нет."""
    m = _NO_AFTER_NAME_RX.match(s, pos)
    if m:
        return _norm_house_no(m.group(1))
    seg = s[pos:]
    end, off = len(seg), 0
    for i, chunk in enumerate(seg.split(",")):
        if i and _STREET_TYPE_RX.search(chunk) and _street_words(chunk):
            end = off
            break
        off += len(chunk) + 1
    h = _HOUSE_NO_RX.search(seg[:end])
    return _norm_house_no(h.group(1)) if h else None


def _foreign_address_before(prefix: str, keys) -> bool:
    """Перед улицей объекта в хвосте за округом — полный адрес ДРУГОЙ улицы
    (название и номер дома): «…округ X, Тверская ул., 1, проба с площадки по
    Садовой ул., д. 12» — округ адреса на Тверской, улица объекта дальше —
    другое предложение. Ориентир без номера («…округ X, проспект Обуховской
    Обороны, северо-восточнее пересечения … с улицей Садовой») — не адрес."""
    off = 0
    for chunk in prefix.split(","):
        if _STREET_TYPE_RX.search(chunk):
            words = _street_words(chunk)
            if words and not any(_key_near(chunk, k) for k in keys or ()):
                w = re.search(r"(?<![а-яё])" + re.escape(words[0]), chunk)
                if w and _street_house_no(prefix, off + w.start()) is not None:
                    return True
        off += len(chunk) + 1
    return False


def _own_address_head(body: str, after: str, keys, nos) -> bool:
    """Запись стороны ДО упоминания округа (body — от метки стороны до
    упоминания): последняя улица с названием — улица объекта с тем же номером
    дома (номер — за названием или в начале адреса за округом, after). Такое
    упоминание — свой округ: «Исполнитель: ООО …, работы по ул. Садовая, д.
    12, Санкт-Петербург, округ X»; «Заказчик: ООО …, склад на Садовой улице,
    Санкт-Петербург, округ X, дом 12». Номер не сверить (у объекта или в
    записи его нет) — не своё: решают правила (б)/(в)."""
    if not keys or not nos:
        return False
    last, off = None, 0
    for chunk in body.split(","):
        if _STREET_TYPE_RX.search(chunk) and _street_words(chunk):
            last = (off, chunk)
        off += len(chunk) + 1
    if last is None:
        return False
    start, chunk = last
    pos = _first_key_pos(chunk, keys)
    if pos < 0:
        return False
    no = _street_house_no(body, start + pos)
    if no is None:
        m = _LEAD_HOUSE_RX.match(after or "")
        no = _norm_house_no(m.group(1)) if m else None
    return no is not None and no in set(nos)


def _item_tail(text: str, start: int, span: int) -> tuple[str, str]:
    """(хвост после имени округа до конца пункта адреса — номера пункта, «;»,
    метки следующего поля; тот же хвост вместе с числом, на котором оборван:
    «…ул. Садовая, д. 90. 5. Дата…» — «90. » похоже на номер пункта, но это
    номер дома)."""
    seg = text[start:start + span]
    end = nos_end = len(seg)
    cut = _ADDR_ITEM_CUT_RX.search(seg)
    if cut:
        end, nos_end = cut.start(), cut.end()
    nxt = _NEXT_FIELD_RX.search(seg, 0, end)
    if nxt:
        end = nos_end = nxt.start()
    return seg[:end], seg[:nos_end]


def _street_words(chunk: str) -> list[str]:
    """Слова-названия улицы в элементе адреса: от 3 букв, вплотную к типу
    элемента (_STREET_TYPE_RX) с любой стороны, не служебные (_ADDR_STOP,
    _SHORT_NOT_NAME); порядковый номер и слово из 1–2 букв перед словом-
    названием его не обрывают: «заводская наб.» → [«заводская»], «ул.
    малая садовая» → [«малая», «садовая»], «ул. мира», «мира ул.» →
    [«мира»], «ул. зои космодемьянской» → [«зои», «космодемьянской»], «ул.
    2-я тихая» → [«тихая»], «пр-т тихий» → [«тихий»]; «участок 51», «д.4»,
    «лит. а» → []."""
    toks = re.findall(r"[а-яё][а-яё-]*|\d+\S*|\S", chunk)
    is_type = [bool(_STREET_TYPE_RX.fullmatch(t)) for t in toks]

    def name_word(t: str) -> bool:
        if not re.fullmatch(r"[а-яё][а-яё-]{2,}", t) or _STREET_TYPE_RX.fullmatch(t):
            return False
        if len(t) < 5:
            return t not in _SHORT_NOT_NAME
        stem = _stem(t)
        return not any(stem.startswith(s) or s.startswith(stem) for s in _ADDR_STOP)

    def skip_dots(j: int, step: int) -> int:
        while 0 <= j < len(toks) and toks[j] == ".":
            j += step
        return j

    def bridge(t: str) -> bool:
        """Не обрывает название, если за ним слово-название: «2-я», «им»."""
        return bool(_ORDINAL_RX.fullmatch(t)) or (
            bool(re.fullmatch(r"[а-яё]{1,2}", t)) and not _STREET_TYPE_RX.fullmatch(t))
    out: list[str] = []
    for i, typ in enumerate(is_type):
        if not typ:
            continue
        for step in (-1, 1):
            j = skip_dots(i + step, step)
            run = []
            while 0 <= j < len(toks):
                if name_word(toks[j]):
                    run.append(toks[j])
                    j += step
                    continue
                nxt = skip_dots(j + step, step)
                if bridge(toks[j]) and 0 <= nxt < len(toks) and name_word(toks[nxt]):
                    j = nxt
                    continue
                break
            out += run if step > 0 else run[::-1]
    return out


def _own_address_tail(text: str, m_end_after_name: int, keys, cad, nos) -> bool:
    """За именем округа до конца пункта адреса (≈200 знаков) — адрес САМОГО
    объекта: его кадастровый номер или основа его улицы, и номер дома/участка
    не расходится с номером в адресе объекта (nos). Такое упоминание — свой
    округ, чья бы метка ни стояла перед ним (ЕГРЮЛ «Место нахождения
    юридического лица …», «Юридический адрес организации: …» у объекта по
    юридическому адресу). «…округ Y, ул. Садовая, д. 90» при объекте
    «Садовая, дом 12» — сторона на той же улице в другом округе: не свой.

    Ревью ЗП-7: сверяется номер дома, ближайший к улице объекта
    (_street_house_no), а не все номера хвоста; номер без метки дома («ул.
    Садовая, 12») — тоже номер (_house_numbers). Своим не считается:
    * перед улицей объекта в хвосте — полный адрес другой улицы («…округ X,
      Тверская ул., 1, проба с площадки по Садовой ул., д. 12»);
    * у объекта номера нет, а у улицы в хвосте есть («Речная
      набережная (строительная площадка)» и «…округ X, Речная наб., д.
      90»), или наоборот — номер не сверить.
    Тогда решают правила (а)/(б)/(в) _mention_belongs_elsewhere: без метки
    стороны упоминание по-прежнему засчитывается."""
    if not keys and not cad:
        return False
    tail, tail_nos = _item_tail(text, m_end_after_name, _OWN_TAIL)
    if any(c in tail for c in cad or ()):
        return True
    head = _field_head(tail)
    pos = _first_key_pos(head, keys)
    if pos < 0:
        return False
    head_nos = _field_head(tail_nos)
    if _foreign_address_before(head_nos[:pos], keys):
        return False
    if nos is None:
        return True
    no = _street_house_no(head_nos, pos)
    nos = set(nos)
    if no is None:
        return not nos
    return no in nos


def _mention_belongs_elsewhere(text: str, m_end_after_name: int, m_start: int, keys, cad,
                               nos=None) -> bool:
    """Упоминание «муниципальный округ X» принадлежит ЧУЖОМУ адресу (Х-310).

    text — лист строчными (ё → е); m_end_after_name — конец имени округа;
    m_start — начало упоминания; keys, cad — основы улиц и кадастровые номера
    адреса объекта (_street_keys); nos — номера дома/участка адреса объекта
    (_house_numbers; None — не сверяются).
    Сначала: за округом до конца пункта адреса — улица (с тем же номером
    дома) или кадастровый номер объекта → упоминание своё (_own_address_tail).
    (а) Первый адресный элемент после имени округа (≈80 знаков, до точки с
        номером пункта или «;») — улица, ни одна основа слов которой не
        совпадает с основами улиц адреса объекта, и в этом же хвосте нет ни
        его кадастрового номера, ни основы его улицы («…округ X, пр.
        Большевиков, на пересечении с улицей Цветочной» — адрес объекта на
        «улице Цветочной»; «…округ Московская застава, ул. Малая
        Садовая, д. 4» при объекте на «улице Цветочной»). Элемент без
        названия («участок 51», «д.4») не решает; при пустых keys (адрес —
        один кадастровый номер) правило не применяется.
    (б) В ≈100 знаках перед упоминанием — метка адреса СТОРОНЫ («адрес
        (место нахождения)», «место нахождения», «юридический/почтовый/
        фактический адрес», «адрес заказчика»), за которой в ≈40 знаках
        слово стороны (заказчик, исполнитель, подрядчик, лаборатория,
        организация, юридическое лицо, заявитель, арендатор), между меткой
        и упоминанием нет слова «объект», и упоминание — в том же пункте
        адреса, что и метка (после «:» стороны нет конца пункта — номера
        пункта или «;», — второго «:» и метки следующего поля «место отбора
        проб», «адрес объекта»: «…заказчика: г. Москва, ул. Тверская, 1. 5.
        Место отбора проб: муниципальный округ …» — округ места отбора).
        Голая метка («Почтовый адрес:», «Место нахождения объекта:») — не
        признак.
    (в) В ≈200 знаках перед упоминанием — поле стороны с двоеточием
        («Заказчик: ООО «Ромашка», 190000, …»), перед ним нет слова
        «объект», и упоминание в том же пункте (те же условия, что в (б);
        «ИНН:», «адрес:» внутри записи стороны пункт не обрывают).
    В (б) и (в) упоминание всё же своё, если в записи стороны перед ним
    последняя улица с названием — улица объекта с тем же номером дома
    (_own_address_head, ревью ЗП-7: «Исполнитель: ООО …, работы по ул.
    Садовая, д. 12, Санкт-Петербург, округ X»)."""
    if _own_address_tail(text, m_end_after_name, keys, cad, nos):
        return False
    after = text[m_end_after_name:m_end_after_name + 40]
    if keys:
        tail = text[m_end_after_name:m_end_after_name + _FOREIGN_TAIL]
        cut = _ADDR_ITEM_CUT_RX.search(tail)
        if cut:
            tail = tail[:cut.start()]
        nxt = _NEXT_FIELD_RX.search(tail)
        if nxt:
            tail = tail[:nxt.start()]
        tail = _field_head(tail)



        if not any(c in tail for c in cad or ()) and not any(_key_near(tail, k) for k in keys):
            for chunk in tail.split(","):
                if not _STREET_TYPE_RX.search(chunk):
                    continue


                if _street_words(chunk) and not any(_key_near(chunk, k) for k in keys):
                    return True
                break
    head = text[max(0, m_start - _FOREIGN_HEAD):m_start]
    labels = list(_PARTY_ADDR_LABEL_RX.finditer(head))
    if labels:
        lab = labels[-1]
        between = head[lab.end():]
        party = _PARTY_WORD_RX.search(between[:_PARTY_WORD_SPAN])
        if "объект" not in between and party:



            rest = between[party.end():]
            colon = rest.find(":")
            body = rest[colon + 1:] if colon >= 0 else rest
            if not (_ADDR_ITEM_CUT_RX.search(body) or ":" in body or _NEXT_FIELD_RX.search(body)):


                return not _own_address_head(body, after, keys, nos)

    head = text[max(0, m_start - _PARTY_HEAD):m_start]
    labels = list(_PARTY_COLON_LABEL_RX.finditer(head))
    if labels:
        lab = labels[-1]
        body = _PARTY_INNER_COLON_RX.sub(" ", head[lab.end():])
        before = head[max(0, lab.start() - 25):lab.start()]

        if (not _OBJECT_WORD_RX.search(body) and not _OBJECT_WORD_RX.search(before)
                and not (_ADDR_ITEM_CUT_RX.search(body) or ":" in body or _NEXT_FIELD_RX.search(body))):
            return not _own_address_head(body, after, keys, nos)
    return False


def _mo_items(prefix: str) -> list[tuple[str, str, str]]:
    """[(ядро названия, код, название)] МО региона — длинные ядра первыми
    («московская застава» раньше «московская»)."""
    items = []
    for it in _items_of_region(prefix):
        if len(it[0]) != 8 or level_of(it[0]) not in ("district", "settlement"):
            continue
        core = _core(it[1])
        if core:
            items.append((core, it[0], it[1]))
    items.sort(key=lambda x: -len(x[0]))
    return items


def resolve_by_documents(address: str, docs, limit: int = 5) -> dict:
    """ОКТМО муниципального округа по текстам документов площадки.

    docs — итерируемое (метка документа, [текст листа, …]). В каждом листе
    ищется «муниципальный округ <Имя>», имя сверяется с МО региона адреса по
    классификатору, и совпадение засчитывается, только если в окне ±260
    знаков (без самого упоминания округа) есть основа улицы/местности адреса
    («октябр») как начало слова — месяцеподобная основа лишь рядом с «наб.»,
    «ул.», «д.» и т. п., не в дате — или кадастровый номер. Упоминание
    чужого адреса (за округом другая улица; перед ним «адрес (место
    нахождения) заказчика», «юридический адрес исполнителя» и т. п.) не
    засчитывается (_mention_belongs_elsewhere, Х-310). Один округ по
    всем документам → oktmo, confidence 0.9, source
    «document», evidence [(метка, лист, округ)]; несколько — кандидаты с
    числом упоминаний (confidence 0.5); ничего — пусто с пояснением.
    Никогда не бросает исключений."""
    address = str(address or "").strip()
    regions = _region_of(address)
    if not regions:
        return _result("", source="document",
                       note="регион адреса не распознан — по документам округ не ищется")
    prefix = regions[0]
    keys, cad = _street_keys(address)
    if not keys and not cad:
        return _result(prefix, source="document",
                       note="в адресе нет улицы/местности или кадастрового номера — "
                            "по документам округ не привязать")
    nos = _house_numbers(address)
    mo_items = _mo_items(prefix)
    hits: dict[str, dict] = {}
    for label, pages in docs or []:
        for pno, raw in enumerate(pages or [], 1):
            text = re.sub(r"\s+", " ", str(raw or ""))
            if not text:
                continue

            low = dash_digits(text.lower().replace("ё", "е"))
            for m in _MO_MENTION_RX.finditer(text):
                tail = _norm(text[m.end():m.end() + 60])
                tail = re.sub(r"^(?:округ\s+)", "", tail)
                found = next(((code, name) for core, code, name in mo_items
                              if tail.startswith(core) and (len(tail) == len(core)
                                                            or not tail[len(core)].isalnum())),
                             None)
                if found is None:
                    continue
                lo, hi = max(0, m.start() - _DOC_WINDOW), min(len(low), m.end() + _DOC_WINDOW)
                core = next(c for c, code, _n in mo_items if code == found[0])


                after = re.sub(r"^[\s«»\"'`]+", "", low[m.end():hi])[len(core):]
                window = low[lo:m.start()] + " " + after
                near = any(_key_near(window, k) for k in keys) or any(c in text[lo:hi] for c in cad)
                if not near:
                    continue

                lead = re.match(r"[\s«»\"'`]*(?:округ\s+)?", low[m.end():]).end()
                if _mention_belongs_elsewhere(low, m.end() + lead + len(core), m.start(), keys, cad, nos):
                    continue
                code, name = found
                h = hits.setdefault(code, {"name": name, "count": 0, "evidence": []})
                h["count"] += 1
                if len(h["evidence"]) < 6:
                    h["evidence"].append((str(label), pno, name))
    if not hits:
        return _result(prefix, source="document",
                       note="в документах площадки «муниципальный округ …» рядом с адресом "
                            "не найден")
    ranked = sorted(hits.items(), key=lambda kv: (-kv[1]["count"], kv[0]))
    cands = [{"oktmo": code, "value": f"{REGION_NAME_BY_PREFIX.get(prefix, '')}, {h['name']}",
              "level": "муниципальный / городской округ", "level_code": "district_final",
              "confidence": 0.9 if len(ranked) == 1 else 0.5, "oktmo11": "",
              "matched": h["name"], "mentions": h["count"],
              "evidence": list(h["evidence"])} for code, h in ranked]
    if len(ranked) == 1:
        code, h = ranked[0]
        ev = h["evidence"][0]
        return _result(prefix, oktmo=code, value=cands[0]["value"],
                       level=cands[0]["level"], level_code="district_final",
                       confidence=0.9, candidates=cands, source="document",
                       evidence=list(h["evidence"]),
                       note=(f"по документу «{ev[0]}» (лист {ev[1]}): «{h['name']}» "
                             f"рядом с адресом объекта; упоминаний — {h['count']}"))
    what = "; ".join(f"{h['name']} — {h['count']} (напр. «{h['evidence'][0][0]}», "
                     f"лист {h['evidence'][0][1]})" for _c, h in ranked[:limit])
    return _result(prefix, candidates=cands[:limit], source="document", confidence=0.5,
                   evidence=[e for _c, h in ranked for e in h["evidence"]],
                   note=f"в документах рядом с адресом разные муниципальные округа: {what}")


def _lookup_offline(address: str) -> dict | None:
    """Найти ОКТМО по вхождению ключевого слова пользовательского справочника."""
    if not address:
        return None
    text = address.lower()
    ref = oktmo_ref()

    for key in sorted(ref, key=len, reverse=True):
        if key.lower() in text:
            e = ref[key]
            return {"oktmo": e.get("oktmo", ""), "okato": e.get("okato", ""),
                    "fias": "", "value": e.get("value", address),
                    "source": "offline", "level": level_of(e.get("oktmo", "")),
                    "confidence": 1.0, "candidates": []}
    return None


def _dadata(address: str, token: str, timeout: int) -> dict:
    req = urllib.request.Request(
        "https://suggestions.dadata.ru/suggestions/api/4_1/rs/suggest/address",
        data=json.dumps({"query": address, "count": 1}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "Authorization": f"Token {token}"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise OktmoError("DaData отклонил токен (проверьте DADATA_TOKEN "
                             "или суточный лимит).")
        raise OktmoError(f"DaData: HTTP {e.code}")
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        raise OktmoError(f"DaData недоступен: {e}")
    suggestions = out.get("suggestions") or []
    if not suggestions:
        raise OktmoError(f"адрес не распознан: {address}")
    d = suggestions[0].get("data") or {}
    if not d.get("oktmo"):
        raise OktmoError("ОКТМО для этого адреса не определён — уточните адрес.")
    return {"oktmo": d.get("oktmo", ""), "okato": d.get("okato", ""),
            "fias": d.get("fias_id", ""), "value": suggestions[0].get("value", ""),
            "source": "dadata", "level": level_of(d.get("oktmo", "")),
            "confidence": 1.0, "candidates": []}
