"""Реквизиты юрлица/ИП по ИНН из открытого сервиса ФНС (egrul.nalog.ru).

Без ключей и регистрации: POST запрос → токен → JSON с найденными
записями. Используется при создании организации: эколог вводит только
ИНН, остальные реквизиты подтягиваются автоматически (и остаются
редактируемыми — источник открытый, сверка за человеком).
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request

_BASE = "https://egrul.nalog.ru"
_UA = {"User-Agent": "Mozilla/5.0 (compatible; EcoDoc)",
       "Accept": "application/json"}


class EgrulError(RuntimeError):
    pass


def _post_query(inn: str, timeout: int) -> str:
    data = urllib.parse.urlencode({
        "vyp3CaptchaToken": "", "page": "", "query": inn, "region": "",
        "PreventChromeAutocomplete": "",
    }).encode()
    req = urllib.request.Request(_BASE + "/", data=data, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read().decode("utf-8"))
    if out.get("captchaRequired"):
        raise EgrulError("ФНС просит капчу — попробуйте позже "
                         "или заполните реквизиты вручную")
    token = out.get("t")
    if not token:
        raise EgrulError(f"неожиданный ответ ФНС: {out}")
    return token


def _get_rows(token: str, timeout: int) -> list[dict]:
    ms = int(time.time() * 1000)
    url = f"{_BASE}/search-result/{token}?r={ms}&_={ms}"
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read().decode("utf-8"))
    return out.get("rows") or []


def _cache_path():
    from ecodoc.ai.config import config_dir
    return config_dir() / "egrul_cache.json"


def _cache_get(inn: str) -> dict | None:
    p = _cache_path()
    if not p.exists():
        return None
    try:
        row = json.loads(p.read_text(encoding="utf-8")).get(inn)
    except (json.JSONDecodeError, OSError):
        return None
    if row and time.time() - row.get("_ts", 0) < 30 * 86400:  # 30 дней
        return {k: v for k, v in row.items() if not k.startswith("_")}
    return None


def _cache_put(inn: str, data: dict) -> None:
    p = _cache_path()
    try:
        cache = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (json.JSONDecodeError, OSError):
        cache = {}
    cache[inn] = {**data, "_ts": time.time()}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cache, ensure_ascii=False, indent=1),
                 encoding="utf-8")


def lookup(inn: str, timeout: int = 20) -> dict:
    """Вернуть реквизиты по ИНН: name, short_name, inn, kpp, ogrn,
    director_name, director_position, registration_date (дата присвоения
    ОГРН / ОГРНИП) с источником registration_date_src «поиск egrul.nalog.ru»,
    termination_date (дата прекращения деятельности), invalidation_date (дата
    признания регистрации недействительной) — что нашлось; address — только
    если сервис его отдал (в ответе поиска 2026 г. поля адреса нет).
    EgrulError — если не нашли/сервис недоступен. Ответы кэшируются на 30 дней
    (~/.ecodoc/egrul_cache.json) — сервис ФНС нестабилен, а реквизиты меняются
    редко.
    """
    inn = "".join(ch for ch in str(inn) if ch.isdigit())
    if len(inn) not in (10, 12):
        raise EgrulError("ИНН должен содержать 10 (юрлицо) или 12 (ИП) цифр")
    cached = _cache_get(inn)
    if cached:
        return cached
    try:
        rows = _get_rows(_post_query(inn, timeout), timeout)
        # результат бывает не мгновенным — одна повторная попытка
        if not rows:
            time.sleep(1.2)
            rows = _get_rows(_post_query(inn, timeout), timeout)
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        raise EgrulError(f"сервис ФНС недоступен: {e}")
    row = next((r for r in rows if r.get("i") == inn), rows[0] if rows else None)
    if not row:
        raise EgrulError(f"ИНН {inn} не найден в ЕГРЮЛ/ЕГРИП")
    # поля ответа ФНС: n — полное имя, c — краткое, i — ИНН, p — КПП,
    # o — ОГРН, g — «Должность: ФИО» руководителя, r — «Дата присвоения ОГРН»
    # (у ИП — «Дата присвоения ОГРНИП»), e — «Дата прекращения деятельности»,
    # v — «Дата признания регистрации недействительной» (подписи полей — сам
    # сайт ФНС, https://egrul.nalog.ru/js/index.js, сверено 26.11.2026); a —
    # адрес: в ответе поиска 2026 г. его нет, берётся, только если пришёл
    director, position = "", ""
    g = row.get("g") or ""
    if ":" in g:
        position, director = (s.strip() for s in g.split(":", 1))
    reg = str(row.get("r") or "").strip()
    result = {k: v for k, v in {
        "name": row.get("n", ""),
        "short_name": row.get("c", ""),
        "inn": row.get("i", inn),
        "kpp": row.get("p", ""),
        "ogrn": row.get("o", ""),
        "address": row.get("a", ""),
        "director_name": director,
        "director_position": position,
        "registration_date": reg,
        "registration_date_src": "поиск egrul.nalog.ru" if reg else "",
        "termination_date": str(row.get("e") or "").strip(),
        "invalidation_date": str(row.get("v") or "").strip(),
    }.items() if v}
    _cache_put(inn, result)
    return result


# ──────────────── выписка из ЕГРЮЛ/ЕГРИП (текст PDF) — детерминированно ────────────────
#
# Этап 1 обучения ЭКО.DOC (П6, СР-ЗАЯВ З5/З8): ОКВЭД, даты регистрации и
# постановки на учёт, руководитель — только из выписки ЕГРЮЛ/ЕГРИП (или
# карточки реквизитов), не из договоров.
#
# Раскладка выписки ЕГРЮЛ сверена с настоящими выписками ФНС (текстовый слой
# PDF, fitz.get_text): открытая выписка ЮЭ9965-25-159157649 от 21.10.2025
# https://sfr.gov.ru/files/rehabilitation_centers/riuc/Prilojenie_4-_Vyipiska_EGRYUL.pdf
# и выписки 2019, 2021 и 2024 гг. из документов пользователя. Таблица
# «№ п/п | Наименование показателя | Значение показателя» печатается так:
# номер строки — отдельной строкой, ниже метка показателя (с переносом на
# 2–4 строки), ниже значение (тоже по строкам: адрес — по элементу на строку,
# наименование — с переносами); над группой строк — заголовок раздела
# («Наименование», «Сведения о …» / «Сведения об …», «Место нахождения и адрес
# юридического лица», «Адрес (место нахождения)», «Адрес электронной почты»);
# внизу листа — колонтитул «Страница N из / Выписка из ЕГРЮЛ / ДД.ММ.ГГГГ
# ЧЧ:ММ(:СС) / ОГРН <13 цифр> / <число листов>». Номер строки — одиночное
# число, РАВНОЕ ПРЕДЫДУЩЕМУ НОМЕРУ + 1: одиночными числами печатаются и число
# листов колонтитула, счётчики подпунктов (доп. ОКВЭД, участники, записи) и
# значения («Номер документа», «Размер доли (в процентах)», «Дом»). Три вида:
# - 2019 г.: «ИНН», «КПП», «Дата постановки на учет» (раздел «Сведения об учете
#   в налоговом органе»), «Полное наименование», адрес по строкам-элементам
#   («Почтовый индекс / 190000», «Субъект Российской Федерации / ГОРОД …»,
#   «Улица (проспект, переулок и т.д.) / …»), ФИО — по строке на метку
#   («Фамилия / ПЕТРОВ», «Имя / …», «Отчество / …»);
# - 2021 г.: «ИНН юридического лица», «КПП юридического лица», «Полное
#   наименование на русском языке», строка «Адрес юридического лица» со
#   значением по элементу на строке («101000, / ГОРОД МОСКВА, / …»), над ней
#   строка «Место нахождения юридического лица / ГОРОД МОСКВА» — это НЕ адрес;
#   ФИО — метки «Фамилия / Имя / Отчество» подряд и три значения следом;
# - 2024–2025 гг.: как 2021 г.; у созданных до 01.07.2002 — «Дата присвоения
#   ОГРН» и отдельный раздел «Дата регистрации до 1 июля 2002 года».
# В разделе о руководителе стоит его ЛИЧНЫЙ ИНН (12 цифр) — раньше ИНН
# организации, в разделе участников — ИНН участников (в т. ч. 10-значный ИНН
# юрлица, которое выступает от имени участника): ИНН организации — только
# строка «ИНН юридического лица» или «ИНН» в разделе «Сведения об учете в
# налоговом органе»; нет их — ключа inn нет. ФИО руководителя — только из
# раздела «Сведения о лице, имеющем право без доверенности…» (дальше идут
# «Фамилия» участников). Прежний разбор «в одну строку» («15 ИНН 7800000010»,
# номера строк не подряд) остался запасным путём для текста без такой таблицы.
# ЕГРИП разбирается прежним путём: настоящей выписки ЕГРИП для сверки нет.
#
# Старая распечатка с сайта ФНС («ЕДИНЫЙ ГОСУДАРСТВЕННЫЙ РЕЕСТР ЮРИДИЧЕСКИХ
# ЛИЦ / Сведения о юридическом лице / <наименование> / ОГРН … / ИНН/КПП …») —
# тоже выписка: наименование, ОГРН, ИНН и КПП — из её шапки.
import re as _re

_EXTRACT_HEAD = _re.compile(
    r"выписк\w*\s+из\s+единого\s+государственного\s+реестра\s+"
    r"(?P<kind>юридических\s+лиц|индивидуальных\s+предпринимателей)", _re.I)
_DATE = r"\d{2}\.\d{2}\.\d{4}"
_NUM_LINE = r"(?:^|\n)\s*(?:\d{1,3}\s+)?"          # «15 ИНН 7800000010» — номер строки выписки


# структурные метки выписки ФНС в начале строк (с номером строки или без):
# договор с «Приложение 3. Выписка из ЕГРЮЛ исполнителя» их не содержит
_STRUCT_LABELS = (
    r"Полное\s+наименование", r"Сокращ[её]нное\s+наименование",
    r"Сведения\s+об\s+уч[её]те\s+в\s+налоговом\s+органе", r"ГРН\s+и\s+дата\s+внесения",
    r"Дата\s+постановки\s+на\s+уч[её]т", r"Сведения\s+о\s+лице,?\s+имеющ",
    r"Сведения\s+об?\s+основном\s+виде\s+деятельности", r"Адрес\s+юридического\s+лица",
    r"Адрес\s+\(место\s+нахождения\)", r"Адрес\s+места\s+жительства",
)
_STRUCT_RXS = tuple(_re.compile(r"(?:^|\n)\s*(?:\d{1,3}\s+)?" + lab, _re.I)
                    for lab in _STRUCT_LABELS)


# старая распечатка с сайта ФНС: «ЕДИНЫЙ ГОСУДАРСТВЕННЫЙ РЕЕСТР ЮРИДИЧЕСКИХ
# ЛИЦ» и «Сведения о юридическом лице» — первыми строками текста (не упоминание
# реестра в договоре); в шапке — наименование, «ОГРН …», «ИНН/КПП …/…»
_OLD_PRINT_REG = _re.compile(r"Единый\s+государственный\s+реестр\s+юридических\s+лиц", _re.I)
_OLD_PRINT_SUBJ = _re.compile(r"Сведения\s+о\s+юридическом\s+лице", _re.I)
_OLD_PRINT_INN = _re.compile(r"ИНН\s*/\s*КПП\W{0,6}(?P<inn>\d{10})(?!\d)(?:[\s/\\|]{1,6}(?P<kpp>\d{9})(?!\d))?")


def _old_print_head(text: str) -> bool:
    """Шапка старой распечатки: строка «ЕДИНЫЙ ГОСУДАРСТВЕННЫЙ РЕЕСТР
    ЮРИДИЧЕСКИХ ЛИЦ» целиком и следом строка «Сведения о юридическом лице» —
    в начале текста (до них не больше трёх строк: дата и адрес страницы при
    печати из браузера). Упоминание реестра внутри строки договора — нет."""
    t = str(text or "").replace("\xa0", " ").replace("\r", "")
    lines = [ln.strip() for ln in t.split("\n") if ln.strip()][:5]
    return any(_OLD_PRINT_REG.fullmatch(lines[i]) and _OLD_PRINT_SUBJ.fullmatch(lines[i + 1])
               for i in range(min(4, len(lines) - 1)))


def _old_print_fields(text: str) -> dict:
    """Наименование, ОГРН, ИНН, КПП из шапки старой распечатки (до первых
    25 строк): наименование — строки между «Сведения о юридическом лице» и
    «ОГРН …»."""
    lines = [ln.strip() for ln in str(text or "").replace("\xa0", " ").replace("\r", "").split("\n")
             if ln.strip()][:25]
    out: dict = {}
    start = next((i for i, s in enumerate(lines) if _re.fullmatch(r"Сведения\s+о\s+юридическом\s+лице", s, _re.I)),
                 None)
    if start is None:
        return out
    name: list[str] = []
    for s in lines[start + 1:]:
        if _re.match(r"ОГРН\b|ИНН\b", s):
            break
        name.append(s)
    if name and len(name) <= 4:
        out["name"] = _join_value(name)
    zone = "\n".join(lines[start + 1:])
    m = _re.search(r"ОГРН\W{0,6}(\d{13})(?!\d)", zone)
    if m:
        out["ogrn"] = m.group(1)
    m = _OLD_PRINT_INN.search(zone)
    if m:
        out["inn"] = m.group("inn")
        if m.group("kpp"):
            out["kpp"] = m.group("kpp")
    return out


def looks_like_extract(text: str) -> bool:
    """Текст похож на выписку ЕГРЮЛ/ЕГРИП: шапка ФНС, ОГРН(ИП) и не меньше
    двух структурных меток в начале строк («Полное наименование», «ИНН»+«КПП»,
    «Сведения об учете в налоговом органе», «ГРН и дата внесения»). Договор,
    где выписка лишь упомянута в перечне приложений, — нет (ревью C1 № 6).
    Старая распечатка с сайта ФНС («ЕДИНЫЙ ГОСУДАРСТВЕННЫЙ РЕЕСТР ЮРИДИЧЕСКИХ
    ЛИЦ / Сведения о юридическом лице» первыми строками, в шапке ОГРН и
    «ИНН/КПП») — тоже выписка."""
    t = str(text or "")
    if _old_print_head(t) and _re.search(r"ОГРН\W{0,6}\d{13}(?!\d)", t) and _OLD_PRINT_INN.search(t):
        return True
    if not _EXTRACT_HEAD.search(t) or not _re.search(r"(?:ОГРН(?:ИП)?)\W{0,6}\d{13,15}", t):
        return False
    labels = sum(1 for rx in _STRUCT_RXS if rx.search(t))
    if _re.search(r"(?:^|\n)\s*(?:\d{1,3}\s+)?ИНН\W{0,6}\d{10,12}", t) and \
            _re.search(r"(?:^|\n)\s*(?:\d{1,3}\s+)?КПП\W{0,6}\d{9}", t):
        labels += 1
    return labels >= 2


def _field(text: str, label: str, value_rx: str, flags=_re.I) -> str:
    """Значение поля выписки: метка (с номером строки или без) и значение на
    той же либо следующей строке."""
    m = _re.search(_NUM_LINE + label + r"\W{0,6}[\s]*(?P<v>" + value_rx + ")", text, flags)
    if not m:
        return ""
    v = _re.sub(r"\s+", " ", m.group("v")).strip()
    # заголовок раздела («Адрес юридического лица») стоит над строкой поля
    # с тем же названием («5 Адрес юридического лица 190000, …») — метка
    # в значении отрезается
    v2 = _re.sub(r"^\d{1,3}\s+" + label + r"\W{0,6}", "", v, flags=flags)
    return v2.strip() if v2 else v


# заголовок следующего раздела выписки «в одну строку» (с номером строки или без)
_SECTION_NEXT = _re.compile(r"\n[ \t]*(?:\d{1,3}[ \t]+)?Сведения\s+(?:о|об)\s", _re.I)


_FIO_LABEL_WORDS = ("фамилия", "имя", "отчество")
_FIO_ONE = r"[А-ЯЁа-яё][А-ЯЁа-яё\-]{1,39}"


def _ip_fio(text: str) -> list[str]:
    """Фамилия, имя, отчество из выписки ЕГРИП: строка «Фамилия Имя Отчество»
    и значения следом (раскладка PDF ФНС — как строка лица без доверенности в
    ЕГРЮЛ) или строки «Фамилия» / «Имя» / «Отчество» по одной. Заголовок
    раздела «Фамилия, имя и (если имеется) отчество» — не метка, слово-метка
    («Имя», «Отчество») — не значение: такая ФИО не берётся (раньше — «имя
    ИВАН ИВАНОВИЧ» в наименовании ИП). Нет значения — пустая строка."""
    w, label = _FIO_ONE, _NUM_LINE + r"Фамилия\s+Имя\s+Отчество"
    # значения — по строке на каждое (раскладка PDF) или все в строке метки
    # (текст «в одну строку»); строка, где кроме слова есть ещё что-то
    # («Сведения о регистрации …»), значением не считается
    m = _re.search(label + r"[ \t]*\n[ \t]*(?P<f>" + w + r")[ \t]*\n[ \t]*(?P<i>" + w + r")[ \t]*"
                   r"(?:\n[ \t]*(?P<o>" + w + r")[ \t]*)?(?=\n|$)", text) or \
        _re.search(label + r"[ \t]+(?P<f>" + w + r")[ \t]+(?P<i>" + w + r")(?:[ \t]+(?P<o>" + w + r"))?"
                   r"[ \t]*(?=\n|$)", text)
    if m:
        fio = [m.group("f"), m.group("i"), m.group("o") or ""]
    else:
        fio = [_field(text, lab, _FIO_ONE) for lab in (r"Фамилия(?!\s*,)", r"Имя(?!\s*,)", r"Отчество")]
    if any(x.lower() in _FIO_LABEL_WORDS for x in fio if x):
        return ["", "", ""]
    return fio


def _section_text(text: str, head_rx: str, size: int = 1500) -> str:
    """Текст раздела выписки «в одну строку»: от заголовка head_rx до
    следующего заголовка «Сведения о/об …» (не дальше size знаков); «» —
    раздела нет. Поле раздела (ИНН организации — раздел учёта в налоговом
    органе, ФИО руководителя — раздел о лице без доверенности) из соседнего
    раздела (участника, руководителя) не берётся."""
    m = _re.search(head_rx, text, _re.I)
    if not m:
        return ""
    block = text[m.end():m.end() + size]
    e = _SECTION_NEXT.search(block)
    return block[:e.start()] if e else block


# адрес в выписке ФНС разложен по строкам (с 2021 г. — по элементам ГАР;
# в старой форме «Адрес (место нахождения)» — «Почтовый индекс», «Улица
# (проспект, переулок и т.д.)», «Дом (владение и т.п.)», «Корпус (строение и
# т.п.)», «Офис (квартира и т.п.)»): собирается через «, » (ревью C1 № 5).
# Скобочное уточнение подписи бланка ФНС («Район (улус и т.п.)», «Населенный
# пункт (село и т.п.)», «Город (волость и т.п.)») допускается после ЛЮБОЙ метки
# элемента — одно правило (ревью ЗП-8: у «Район» и «Населенный пункт» его не
# было, и у организации вне города федерального значения район и населённый
# пункт молча выпадали из адреса, а в разборе «в одну строку» в адрес шёл
# обрывок «улус и т.п.) РАЙОН …»)
_ADDR_LABEL_NOTE = r"(?:\s+\([^)\n]*\))?"
_ADDR_PARTS = tuple(r"(?:" + lab + r")" + _ADDR_LABEL_NOTE for lab in (
    r"(?:Почтовый\s+)?Индекс",
    r"Субъект\s+Российской\s+Федерации",
    r"Муниципальн\w+\s+(?:образовани\w+|район|округ)|Городской\s+округ|Городское\s+поселение|"
    r"Сельское\s+поселение|Район",
    r"Насел[её]нный\s+пункт|Город",
    r"(?:Тип\s+и\s+наименование\s+)?элемента?\s+планировочной\s+структуры",
    r"(?:Тип\s+и\s+наименование\s+)?элемента?\s+улично-дорожной\s+сети|Улица",
    r"(?:Тип\s+и\s+наименование\s+)?здани[ея]/сооружени[ея]|Здание|Дом",
    r"Корпус|Строение",
    r"(?:Тип\s+и\s+наименование\s+)?помещени[ея](?:\s+в\s+пределах\s+(?:здания,?\s+сооружения|"
    r"квартиры))?|Квартира|Офис",
))
_ADDR_END = _re.compile(r"\n\s*(?:\d{1,3}\s+)?(?:ГРН\s+и\s+дата|Сведения\s+о\b|Сведения\s+об\b)", _re.I)


def _address(text: str, head_rx: str) -> str:
    """Адрес из блока выписки под заголовком head_rx: по строкам-элементам
    (индекс, субъект, МО, населённый пункт, улица, здание, помещение) через
    «, »; однострочное значение после метки — только если похоже на адрес
    («190000, Г.САНКТ-ПЕТЕРБУРГ…»), а не «5 Индекс 190000»."""
    hm = _re.search(_NUM_LINE + head_rx, text, _re.I)
    if not hm:
        return ""
    block = text[hm.end():hm.end() + 1500]
    em = _ADDR_END.search(block)
    if em:
        block = block[:em.start()]
    parts: list[str] = []
    for lab in _ADDR_PARTS:
        m = _re.search(_NUM_LINE + r"(?:" + lab + r")\W{0,6}[ \t]*(?P<v>[^\n]{1,120})", block, _re.I)
        if not m:
            continue
        v = _re.sub(r"\s+", " ", m.group("v")).strip(" ,;")
        if v and not _re.fullmatch(r"[\-—_.]+", v):
            parts.append(v)
    if parts:
        return ", ".join(parts)
    m = _re.search(r"^\W{0,6}[ \t]*(?P<v>\d{6}\W[^\n]{6,300})", block)
    if m:
        return _re.sub(r"\s+", " ", m.group("v")).strip()
    # заголовок раздела над строкой поля с тем же названием
    m = _re.search(_NUM_LINE + head_rx + r"\W{0,6}[ \t]*(?P<v>\d{6}\W[^\n]{6,300})", block, _re.I)
    return _re.sub(r"\s+", " ", m.group("v")).strip() if m else ""


def _first_date_after(text: str, label_rx: str) -> str:
    m = _re.search(label_rx + r"[^\n\d]{0,80}(?P<d>" + _DATE + ")", text, _re.I | _re.S)
    return m.group("d") if m else ""


# ──── таблица выписки в раскладке настоящего PDF ФНС (см. комментарий выше) ────

_FOOT_PAGE = _re.compile(r"Страница\s+\d+\s+из(?:\s+\d+)?")
_FOOT_REST = (_re.compile(r"Выписка\s+из\s+ЕГР(?:ЮЛ|ИП)"),
              _re.compile(_DATE + r"\s+\d{1,2}:\d{2}(?::\d{2})?"),
              _re.compile(r"ОГРН(?:ИП)?\s*\d{13}(?:\d{2})?"))
_SIGN_START = _re.compile(r"Сертификат:\s*\d")
_SIGN_END = _re.compile(r"ЭЛЕКТРОННОЙ\s+ПОДПИСЬЮ", _re.I)
_SERVICE_START = _re.compile(r"Выписка\s+сформирована\s+с\s+использованием\s+сервиса", _re.I)
# заголовок раздела таблицы (не метка строки: метка стоит сразу под номером)
_TABLE_HEAD = _re.compile(
    r"Сведения\s+(?:о|об)\s|Сведения\s+заявительного\s+типа|Наименование$|"
    r"Место\s+нахождения\s+и\s+адрес\s|Адрес\s+\(место\s+нахождения\)$|Адрес\s+электронной\s+почты$")
_LETTER = _re.compile(r"[А-ЯЁа-яёA-Za-z]")
_FIO_WORD = r"[А-ЯЁа-яё][А-ЯЁа-яё\-]*"
_FIO_VALUE = _re.compile(_FIO_WORD + r"(?:\s+" + _FIO_WORD + r")*")


def _clean_lines(text: str) -> list[str]:
    """Непустые строки выписки без колонтитулов листа («Страница N из / Выписка
    из ЕГРЮЛ / дата время / ОГРН … / число листов») и без штампа электронной
    подписи и строки о сервисе ФНС на последнем листе."""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    out: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        s = lines[i]
        if _FOOT_PAGE.fullmatch(s):
            j, ogrn_seen = i + 1, False
            while j < n and any(rx.fullmatch(lines[j]) for rx in _FOOT_REST):
                ogrn_seen = ogrn_seen or lines[j].startswith("ОГРН")
                j += 1
            # число листов («из 7») — отдельной строкой после ОГРН колонтитула,
            # только если его нет в строке «Страница N из M»: иначе следующее
            # число — номер строки таблицы, и цепочка номеров рвётся
            if (ogrn_seen and j < n and _re.fullmatch(r"\d{1,4}", lines[j])
                    and not _re.fullmatch(r"Страница\s+\d+\s+из\s+\d+", s)):
                j += 1
            i = j
            continue
        if _SIGN_START.match(s) or _SERVICE_START.match(s):
            end = _SIGN_END if _SIGN_START.match(s) else _re.compile(r"egrul\.nalog\.ru", _re.I)
            j = next((k for k in range(i, min(n, i + 12)) if end.search(lines[k])), None)
            if j is not None:
                i = j + 1
                continue
        out.append(s)
        i += 1
    return out


def _is_row_no(lines: list[str], i: int, expect: int) -> bool:
    """lines[i] — номер строки таблицы: одиночное число, равное предыдущему
    номеру + 1, а под ним метка (буквы). Не номер: «1 / 2 / 3» шапки таблицы,
    значение-число перед номером следующей строки («Дом / 8 / 8 / Корпус…»),
    значение-число в конце раздела перед заголовком («Размер доли / 35 /
    Сведения об учете… / 35 / ИНН…» — тот же номер ниже заголовка)."""
    s = lines[i]
    if not (s.isdigit() and len(s) <= 3 and int(s) == expect):
        return False
    if i + 1 >= len(lines) or not _LETTER.search(lines[i + 1]):
        return False
    if _TABLE_HEAD.match(lines[i + 1]):
        if any(lines[k] == s for k in range(i + 2, min(len(lines), i + 9))):
            return False
    return True


def _table_rows(lines: list[str], start: int = 0) -> list[dict]:
    """Строки таблицы выписки: [{no, section (заголовок раздела в нижнем
    регистре), body (метка и значение по строкам), at (индекс строки номера в
    lines)}]. Значение строки кончается на номере следующей строки или
    заголовке раздела. Счётчики подпунктов раздела (участник, лицо без
    доверенности, доп. ОКВЭД: «1» под заголовком, «2», «3» … перед номером
    строки следующего подпункта) в значение не идут. start — номер строки
    перед первой (продолжение цепочки после обрыва, _chain_break)."""
    rows: list[dict] = []
    prev, section, zone, cur, counter = start, "", None, None, 0
    for i, s in enumerate(lines):
        if _is_row_no(lines, i, prev + 1):
            prev += 1
            if zone is not None:
                section = _re.sub(r"\s+", " ", " ".join(zone)).strip().lower()
                zone = None
            cur = {"no": prev, "section": section, "body": [], "at": i}
            rows.append(cur)
            continue
        if zone is not None:
            if s.isdigit():                             # счётчик подпункта — не заголовок
                counter = 1 if s == "1" else counter
            else:
                zone.append(s)
            continue
        if (cur is None or cur["body"]) and _TABLE_HEAD.match(s):
            zone, cur, counter = [s], None, 0
            continue
        if (counter and s == str(counter + 1) and cur is not None and len(cur["body"]) >= 2
                and i + 1 < len(lines) and _is_row_no(lines, i + 1, prev + 1)):
            counter += 1                                # «2» — следующий подпункт раздела
            continue
        if cur is not None:
            cur["body"].append(s)
    return rows


# обрыв цепочки номеров строк: номер следующей строки потерян текстовым слоем
# или слит с меткой («12 ГРН и дата…» одной строкой) — ниже последней
# прочитанной строки цепочка продолжается номером больше предыдущего + 1
_CHAIN_GAP = 3

# шапка таблицы выписки «№ п/п / Наименование показателя / Значение показателя»
# (в текстовом слое PDF ФНС каждая подпись графы — своей строкой, под ними
# номера граф «1 / 2 / 3») — признак табличной раскладки и при обрыве
# нумерации на первых строках таблицы
_LAYOUT_NAME = _re.compile(r"Наименование\s+показателя", _re.I)
_LAYOUT_VALUE = _re.compile(r"Значение\s+показателя", _re.I)


def _layout_start(lines: list[str]) -> int | None:
    """Индекс в lines первой строки под шапкой таблицы выписки (подписи граф
    «Наименование показателя» и «Значение показателя» — отдельными строками
    подряд; номера граф «1 / 2 / 3» под ними пропускаются); None — такой шапки
    нет (текст «в одну строку», распознанный скан с шапкой одной строкой)."""
    for i in range(len(lines) - 1):
        if _LAYOUT_NAME.fullmatch(lines[i]) and _LAYOUT_VALUE.fullmatch(lines[i + 1]):
            j = i + 2
            for col in ("1", "2", "3"):
                if j < len(lines) and lines[j] == col:
                    j += 1
            return j
    return None


def _chain_break(lines: list[str], rows: list[dict], after: int | None = None) -> int | None:
    """Индекс в lines номера строки, которым продолжается таблица после обрыва
    цепочки (одиночное число от последнего номера + 2 до + _CHAIN_GAP + 1 с
    меткой под ним, и за ним цепочка идёт дальше — ещё хотя бы одна строка);
    None — обрыва нет (таблица кончилась). rows пуст (номер первой строки
    потерян или слит с меткой) — поиск от after (первая строка под шапкой
    таблицы, _layout_start) с последним номером 0; after нет — None."""
    if rows:
        last, begin = rows[-1]["no"], rows[-1]["at"] + 2
    elif after is not None:
        last, begin = 0, after
    else:
        return None
    for j in range(begin, len(lines)):
        s = lines[j]
        if not (s.isdigit() and len(s) <= 3 and last + 2 <= int(s) <= last + 1 + _CHAIN_GAP):
            continue
        n = int(s)
        if _is_row_no(lines, j, n) and len(_table_rows(lines[j:], start=n - 1)) >= 2:
            return j
    return None


_TAX_HEAD = _re.compile(r"Сведения\s+об\s+уч[её]те\s+в\s+налоговом\s+органе", _re.I)
_TAX_LABEL = _re.compile(r"(?:\d{1,3}\s+)?(?P<lab>ИНН|КПП)(?:\s+юридического\s+лица)?")


def _tax_section_values(lines: list[str], inside: bool = False) -> dict:
    """ИНН и КПП организации из раздела «Сведения об учете в налоговом органе»
    по строкам (метка — строкой, с номером строки или без, значение — следующей
    строкой, ровно 10 / 9 цифр): строгий запасной разбор остатка текста после
    обрыва цепочки номеров таблицы. Только этот раздел (до заголовка следующего
    раздела): ИНН руководителя и участников стоят в своих разделах — поиска
    «ИНН» по всему тексту нет. inside — lines начинаются внутри раздела."""
    out: dict = {}
    i = 0
    if not inside:
        i = next((k + 1 for k, s in enumerate(lines) if _TAX_HEAD.fullmatch(s)), len(lines))
    while i < len(lines) - 1:
        s = lines[i]
        if _TABLE_HEAD.match(s):
            break                                       # следующий раздел
        m = _TAX_LABEL.fullmatch(s)
        if m:
            key, size = ("inn", 10) if m.group("lab") == "ИНН" else ("kpp", 9)
            v = _re.sub(r"\s", "", lines[i + 1])
            if _re.fullmatch(r"\d{%d}" % size, v):
                out.setdefault(key, v)
        i += 1
    return out


def _row_value(row: dict, label_rx: str) -> list[str] | None:
    """Строки значения, если строка таблицы начинается меткой label_rx (метка
    занимает 1–4 строки и кончается концом строки; берётся самая длинная);
    None — метка другая."""
    body = row["body"]
    for k in range(min(len(body), 4), 0, -1):
        head = _re.sub(r"\s+", " ", " ".join(body[:k])).strip()
        if _re.fullmatch(label_rx, head, _re.I):
            return body[k:]
    return None


def _fio_case(v: str) -> str:
    """«ПЕТРОВ» → «Петров», «ИВАНОВ-ПЕТРОВ» → «Иванов-Петров»; написанное не
    прописными — как есть."""
    if not v.isupper():
        return v
    return " ".join("-".join(p.capitalize() for p in w.split("-")) for w in v.split())


def _cap_upper(v: str) -> str:
    return v.capitalize() if v.isupper() else v


def _parse_table_ul(lines: list[str]) -> dict:
    """Реквизиты ЕГРЮЛ из таблицы в раскладке настоящего PDF ФНС; {} — таблицы
    нет (меньше пяти строк с номерами подряд — текст «в одну строку» или не
    выписка). Нет поля — нет ключа.

    Обрыв цепочки номеров строк (номер потерян текстовым слоем или слит с
    меткой, а ниже таблица продолжается — _chain_break) не молчит: оговорка
    «таблица выписки прочитана до строки N, дальше номера строк не распознаны —
    проверьте реквизиты»; значение последней прочитанной строки — до обрыва;
    ИНН и КПП, которых нет в прочитанной части, — строгим разбором раздела
    «Сведения об учете в налоговом органе» остатка текста (_tax_section_values;
    ревью ЗП-8: всё ниже обрыва терялось, и приём писал «ИНН организации в ней
    не найден», хотя строка ИНН в тексте есть).

    Обрыв на первых строках (прочитано меньше пяти строк подряд) — тоже
    таблица, если над ней шапка граф «Наименование показателя / Значение
    показателя» (_layout_start) и есть цепочка с 1 или её продолжение после
    обрыва: читается прочитанная часть с той же оговоркой (ревью ЗП-9: такой
    текст уходил в разбор «в одну строку», а он на раскладке таблицы обрезал
    наименование, брал адресом строку «САНКТ-ПЕТЕРБУРГ», руководителем — «Имя
    Отчество Петров», и молча). Без шапки и без цепочки — {} (разбор «в одну
    строку» для текста без таблицы, распознанного скана).

    Граница значения последней прочитанной строки — номер следующей, слитый с
    меткой («6 ГРН и дата…» одной строкой). Номер потерян — где кончается
    значение, неизвестно (в нём могут стоять метка и значение потерянной
    строки): из этой строки берутся только значения, проверяемые по виду
    (ИНН, КПП, ОГРН — цифры, даты), наименование, адрес, руководитель и ОКВЭД —
    нет."""
    rows = _table_rows(lines)
    start = _layout_start(lines) if len(rows) < 5 else None
    brk = _chain_break(lines, rows, after=start)
    if len(rows) < 5 and (start is None or (not rows and brk is None)):
        return {}
    out: dict = {}
    rest: list[str] = []
    rest_inside = False
    broken = brk is not None or len(rows) < 5
    if broken:
        last = rows[-1] if rows else None
        end = brk if brk is not None else len(lines)
        # остаток текста — от последней прочитанной строки (нет её — от шапки)
        rest = lines[last["at"]:] if last else lines[start:]
        rest_inside = bool(last and _TAX_HEAD.search(last["section"]))
        limit, bounded = end, False
        if last:
            nxt = _re.compile(rf"{last['no'] + 1}[ \t]+[А-ЯЁA-Zа-яё].*")
            k = next((k for k in range(last["at"] + 1, end) if nxt.fullmatch(lines[k])), None)
            if k is not None:
                limit, bounded = k, True
        rows = _table_rows(lines[:limit])               # значение последней строки — до обрыва
        if rows and not bounded:
            rows[-1]["unbounded"] = True
        out["notes"] = [f"таблица выписки прочитана до строки {last['no']}, дальше номера строк не "
                        "распознаны — проверьте реквизиты" if last else
                        "таблица выписки не прочитана: номера первых строк не распознаны — "
                        "проверьте реквизиты"]

    def first(label_rx: str, where=None, text: bool = False):
        """Значение первой строки с меткой; text — значение-текст (не берётся
        из строки без границы значения перед обрывом)."""
        for r in rows:
            if where is not None and not where(r["section"]):
                continue
            if text and r.get("unbounded"):
                continue
            v = _row_value(r, label_rx)
            if v is not None:
                return v
        return None

    def digits(v, size):
        d = _re.sub(r"\s", "", v[0]) if v else ""
        return d if _re.fullmatch(r"\d{%d}" % size, d) else ""

    def date(v):
        return v[0] if v and _re.fullmatch(_DATE, v[0]) else ""

    def tax(sec):
        return "учете в налоговом органе" in sec or "учёте в налоговом органе" in sec

    def naming(sec):
        return sec in ("", "наименование")

    def reg(sec):
        return sec.startswith("сведения о регистрации") and "страховател" not in sec

    def head(sec):                                      # раздел о лице без доверенности
        return "без доверенности" in sec

    def addr_sec(sec):
        return "адрес (место нахождения)" in sec or "место нахождения и адрес" in sec

    def addr_elem(r) -> bool:                          # строка-элемент адреса (не ГРН записи)
        return addr_sec(r["section"]) and not _re.match(r"ГРН\b", _join_value(r["body"][:1]))

    def ended(no: int, same) -> bool:
        """Значение, разложенное по нескольким строкам таблицы (адрес 2019 г. —
        по строке на элемент, ФИО — по строке на часть), прочитано целиком:
        таблица цела или за его последней строкой no прочитана строка другого
        показателя (same(r) — нет). Обрыв сразу за ним — где кончалось
        значение, неизвестно (ревью ЗП-9: адрес без улицы и дома, ФИО без
        отчества)."""
        if not broken:
            return True
        nxt = next((r for r in rows if r["no"] > no), None)
        return nxt is not None and not same(nxt)

    name = first(r"Полное\s+наименование(?:\s+на\s+русском\s+языке)?", naming, text=True)
    if name:
        out["name"] = _join_value(name)
    short = first(r"Сокращ[её]нное\s+наименование(?:\s+на\s+русском\s+языке)?", naming, text=True)
    if short:
        out["short_name"] = _join_value(short)
    addr = first(r"Адрес\s+юридического\s+лица", text=True)
    if addr:
        out["address"] = _join_value(addr)
    else:
        # 2019 г.: «Адрес (место нахождения)» — по строке на элемент адреса
        parts, unknown, seen = [], [], 0
        for r in rows:
            if not addr_sec(r["section"]) or r.get("unbounded"):
                continue
            if addr_elem(r):
                seen = r["no"]
            for lab in _ADDR_PARTS:
                v = _row_value(r, r"(?:" + lab + r")")
                if v is not None:
                    val = _join_value(v)
                    if val and not _re.fullmatch(r"[\-—_.]+", val):
                        parts.append(val)
                    break
            else:
                # строка раздела «Адрес (место нахождения)», не опознанная ни
                # одним элементом адреса (кроме ГРН записи), — не молчаливый
                # пропуск: оговорка для отчёта приёма
                label = _join_value(r["body"][:1])
                if ("адрес (место нахождения)" in r["section"] and r["body"]
                        and not _re.match(r"ГРН\b", label)):
                    unknown.append(label)
        if parts and ended(seen, addr_elem):
            out["address"] = ", ".join(parts)
        for label in unknown:
            out.setdefault("notes", []).append(
                f"элемент адреса «{label}» в выписке не распознан — проверьте адрес")
    inn = digits(first(r"ИНН\s+юридического\s+лица"), 10) or digits(first(r"ИНН", tax), 10)
    if inn:
        out["inn"] = inn
    kpp = digits(first(r"КПП\s+юридического\s+лица"), 9) or digits(first(r"КПП", tax), 9)
    if kpp:
        out["kpp"] = kpp
    if rest and ("inn" not in out or "kpp" not in out):
        # обрыв цепочки до раздела учёта: ИНН / КПП — строго из этого раздела остатка
        for key, v in _tax_section_values(rest, inside=rest_inside).items():
            out.setdefault(key, v)
    ogrn = digits(first(r"ОГРН", reg), 13)
    if ogrn:
        out["ogrn"] = ogrn
    d = date(first(r"Дата\s+(?:регистрации|присвоения\s+ОГРН)", reg))
    if d:
        out["registration_date"] = d
    d = date(first(r"Дата\s+регистрации\s+до\s+1\s+июля\s+2002\s+года"))
    if d:
        out["registration_date_before_2002"] = d
    d = date(first(r"Дата\s+постановки\s+на\s+уч[её]т(?:\s+в\s+налоговом\s+органе)?", tax))
    if d:
        out["tax_registration_date"] = d
    # руководитель: только раздел «Сведения о лице, имеющем право без доверенности…»
    persons: list[dict] = []
    for r in rows:
        if not head(r["section"]) or r.get("unbounded"):
            continue
        v = _row_value(r, r"Фамилия\s+Имя\s+Отчество") or _row_value(r, r"Фамилия\s+Имя")
        if v is not None:
            n = 3 if _row_value(r, r"Фамилия\s+Имя\s+Отчество") is not None else 2
            persons.append({"fio": v[:n], "pos": None})
            continue
        for k, lab in enumerate(("Фамилия", "Имя", "Отчество")):
            v = _row_value(r, lab)
            if v is None:
                continue
            if k == 0:
                persons.append({"fio": v[:1], "pos": None, "fio_row": r["no"]})
            elif persons and len(persons[-1]["fio"]) == k:
                persons[-1]["fio"].append(v[0] if v else "")
                persons[-1]["fio_row"] = r["no"]
            break
        else:
            v = _row_value(r, r"Должность")
            if v is not None and persons and persons[-1]["pos"] is None:
                persons[-1]["pos"] = _join_value(v)

    def fio_part(r) -> bool:
        return any(_row_value(r, lab) is not None for lab in ("Фамилия", "Имя", "Отчество"))

    # ФИО по строке на часть (2019 г.) и обрыв сразу за ней: отчество могло
    # остаться за обрывом — такое лицо не берётся
    if (persons and "fio_row" in persons[-1] and len(persons[-1]["fio"]) < 3
            and not ended(persons[-1]["fio_row"], fio_part)):
        persons.pop()
    found = []
    for p in persons:
        fio = [x for x in p["fio"] if x and x.lower() != "отсутствует"]
        if len(fio) >= 2 and all(_FIO_VALUE.fullmatch(x) and len(x) <= 60 for x in fio):
            found.append((" ".join(_fio_case(x) for x in fio), _cap_upper(p["pos"] or "")))
    if found:
        out["director_name"] = found[0][0]
        if found[0][1]:
            out["director_position"] = found[0][1]
        if len(found) > 1:
            who = "; ".join(", ".join(x for x in f if x) for f in found)
            out.setdefault("notes", []).append(
                f"в выписке несколько лиц, имеющих право без доверенности действовать от имени "
                f"юридического лица ({len(found)}: {who}) — руководителем взято первое "
                f"({found[0][0]}); проверьте руководителя в карточке")
    # ОКВЭД: «Код и наименование вида деятельности»; основной — в разделе об основном виде
    codes, main = [], None
    for r in rows:
        v = None if r.get("unbounded") else _row_value(r, r"Код\s+и\s+наименование\s+вида\s+деятельности")
        if not v:
            continue
        m = _re.match(r"(\d{2}\.\d{1,2}(?:\.\d{1,2})?)(?![\d.])\s*(.*)", _join_value(v))
        if not m:
            continue
        codes.append(m.group(1))
        if main is None and "основном виде деятельности" in r["section"]:
            main = m
    if main is not None:
        out["okved"] = main.group(1)
        nm = main.group(2).strip(" .;:-—")
        if nm and _re.search(r"[А-Яа-я]{3,}", nm):
            out["okved_name"] = nm
    elif codes:
        out["okved"] = codes[0]
    if codes:
        out["okved_all"] = list(dict.fromkeys(codes))
    return out


def _preface_name(lines: list[str]) -> str:
    """Полное наименование из шапки выписки: строки между «Настоящая выписка
    содержит сведения о юридическом лице» и подписью «полное наименование
    юридического лица» (подпись наименованием не считается)."""
    start = next((i for i, s in enumerate(lines[:40])
                  if _re.fullmatch(r"Настоящая\s+выписка\s+содержит\s+сведения\s+о\s+юридическом\s+лице", s, _re.I)),
                 None)
    if start is None:
        return ""
    for j in range(start + 1, min(len(lines), start + 7)):
        if _re.fullmatch(r"полное\s+наименование\s+юридического\s+лица", lines[j], _re.I):
            return _join_value(lines[start + 1:j]) if j > start + 1 else ""
    return ""


def _preface_ogrn(lines: list[str]) -> str:
    """ОГРН из шапки выписки — «ОГРН 1 2 3 7 8 0 0 1 1 3 6 7 1» (по цифре через пробел)."""
    for s in lines[:40]:
        m = _re.fullmatch(r"ОГРН\s*((?:\d\s*){13})", s)
        if m:
            return _re.sub(r"\s", "", m.group(1))
    return ""


def parse_extract(text: str) -> dict:
    """Реквизиты из текста выписки ЕГРЮЛ/ЕГРИП: kind («ЕГРЮЛ»/«ЕГРИП»),
    extract_date, extract_no, name, short_name, inn, kpp, ogrn,
    registration_date (дата регистрации / присвоения ОГРН),
    registration_date_before_2002 («Дата регистрации до 1 июля 2002 года»),
    tax_registration_date (постановка на учёт в налоговом органе), address,
    director_name, director_position, okved (основной), okved_name, okved_all
    (список кодов), notes (оговорки разбора для отчёта приёма: несколько лиц,
    имеющих право без доверенности, — взято первое). Пустой словарь — если
    текст не выписка. Ничего не додумывается: нет поля в тексте — нет ключа.

    Выписка ЕГРЮЛ в раскладке настоящего PDF ФНС (строки таблицы с номерами
    подряд, см. комментарий выше) разбирается по строкам таблицы; текст без
    такой таблицы («15 ИНН 7800000010» в одну строку) — прежним разбором.
    notes — также оговорки об обрыве нумерации строк таблицы («таблица
    выписки прочитана до строки N…», «… номера первых строк не распознаны…»;
    обрыв на первых строках таблицы под шапкой граф — тоже таблица, не разбор
    «в одну строку») и о нераспознанном элементе адреса старой формы
    («элемент адреса … не распознан — проверьте адрес»)."""
    t = str(text or "").replace("\xa0", " ").replace("\r", "")
    head = _EXTRACT_HEAD.search(t)
    old_print = None if head else _old_print_head(t)
    if not head and not old_print:
        return {}
    ip = bool(head) and "индивидуальн" in head.group("kind").lower()
    out: dict = {"kind": "ЕГРИП" if ip else "ЕГРЮЛ"}
    # дата и номер выписки: «15.10.2026 / № / ЮЭ9965-26- / 123456789» — номер
    # переносится после дефиса
    m = _re.search(_DATE + r"\s*№\s*(?P<no>[А-ЯA-Z0-9][А-ЯA-Z0-9/\-]*"
                           r"(?:(?<=-)[ \t]*\n[ \t]*[А-ЯA-Z0-9][А-ЯA-Z0-9/\-]*)*)",
                   t[head.end():head.end() + 200] if head else "")
    if m:
        out["extract_date"] = m.group(0)[:10]
        out["extract_no"] = _re.sub(r"\s+", "", m.group("no"))
    if not ip:
        # раскладка настоящего PDF ФНС: строки таблицы по номерам подряд
        lines = _clean_lines(t)
        table = _parse_table_ul(lines)
        if table:
            if "name" not in table:
                name = _preface_name(lines)
                if name:
                    table["name"] = name
            if "ogrn" not in table:
                ogrn = _preface_ogrn(lines)
                if ogrn:
                    table["ogrn"] = ogrn
            out.update(table)
            if old_print:
                out.update(_old_print_fields(t))
            return out
    # прежний разбор «в одну строку» («15 ИНН 7800000010», номера строк не подряд)
    # ОГРН — только из строки поля выписки (запасной поиск первого ОГРН по
    # тексту брал ОГРН контрагента из перечня приложений — ревью C1 № 6)
    ogrn = _field(t, r"ОГРНИП" if ip else r"ОГРН(?!ИП)", r"\d{15}" if ip else r"\d{13}(?!\d)")
    inn = _field(t, r"ИНН", r"\d{12}") if ip else ""
    if not ip:
        # ИНН и КПП организации — как в разборе таблицы: строка «ИНН/КПП
        # юридического лица» или «ИНН»/«КПП» в разделе «Сведения об учете в
        # налоговом органе»; иначе ключа нет. Поиска «ИНН» по всему тексту нет:
        # первым стоит личный 12-значный ИНН руководителя или 10-значный ИНН
        # участника-юрлица (их разделы — раньше раздела учёта)
        tax = _section_text(t, r"Сведения\s+об\s+уч[её]те\s+в\s+налоговом\s+органе")
        inn = _field(t, r"ИНН\s+юридического\s+лица", r"\d{10}(?!\d)") or \
            (_field(tax, r"ИНН", r"\d{10}(?!\d)") if tax else "")
        kpp = _field(t, r"КПП\s+юридического\s+лица", r"\d{9}(?!\d)") or \
            (_field(tax, r"КПП", r"\d{9}(?!\d)") if tax else "")
        if kpp:
            out["kpp"] = kpp
        # подпись шапки «полное наименование юридического лица» — не метка
        name = _field(t, r"Полное\s+наименование(?!\s+юридического\s+лица)(?:\s+на\s+русском\s+языке)?",
                      r"[^\n]{3,200}")
        short = _field(t, r"Сокращ[её]нное\s+наименование(?:\s+на\s+русском\s+языке)?", r"[^\n]{2,120}")
        if name:
            out["name"] = name
        if short:
            out["short_name"] = short
        addr = _address(t, r"Адрес\s+юридического\s+лица(?:\s+в\s+пределах\s+места\s+нахождения\s+юридического\s+лица)?") \
            or _address(t, r"(?:Адрес\s+\(место\s+нахождения\)|Место\s+нахождения)")
        if addr:
            out["address"] = addr
        # руководитель: только раздел «Сведения о лице, имеющем право без
        # доверенности…» (до следующего раздела — ФИО участника не берётся)
        b = _section_text(t, r"Сведения\s+о\s+лиц[ае],?\s+имеющ\w+\s+право\s+без\s+доверенности")
        if b:
            fio = [_field(b, lab, r"[А-ЯЁа-яё\-]{2,40}") for lab in ("Фамилия", "Имя", "Отчество")]
            if fio[0] and fio[1]:
                out["director_name"] = " ".join(x.capitalize() if x.isupper() else x
                                                for x in fio if x)
            pos = _field(b, r"Должность", r"[^\n]{3,80}")
            if pos:
                out["director_position"] = pos.capitalize() if pos.isupper() else pos
    else:
        fio = _ip_fio(t)
        if fio[0] and fio[1]:
            full = " ".join(x for x in fio if x)
            out["name"] = f"Индивидуальный предприниматель {full.title() if full.isupper() else full}"
            from ecodoc.core.sanitize_records import suggest_short_name
            out["short_name"] = suggest_short_name(out["name"], inn or "0" * 12)
        addr = _address(t, r"Адрес\s+места\s+жительства")
        if addr:
            out["address"] = addr
    if ogrn:
        out["ogrn"] = ogrn
    if inn:
        out["inn"] = inn
    reg = _first_date_after(t, r"Дата\s+(?:регистрации|присвоения\s+ОГРН(?:ИП)?|внесения\s+записи\s+о\s+создании)")
    if reg:
        out["registration_date"] = reg
    tax = _first_date_after(t, r"Дата\s+постановки\s+на\s+уч[её]т(?:\s+в\s+налоговом\s+органе)?")
    if tax:
        out["tax_registration_date"] = tax
    # ОКВЭД: основной вид — в блоке «Сведения об основном виде деятельности»
    codes = [c for c in _re.findall(r"(?<![\d.])(\d{2}\.\d{1,2}(?:\.\d{1,2})?)(?![\d.])",
                                    t[_re.search(r"ОКВЭД", t).start():] if _re.search(r"ОКВЭД", t) else "")]
    main = _re.search(r"основн\w+\s+вид\w*\s+деятельности.{0,200}?(?<![\d.])(?P<code>\d{2}\.\d{1,2}(?:\.\d{1,2})?)"
                      r"(?![\d.])\s*(?P<name>[^\n]{0,160})", t, _re.I | _re.S)
    if main:
        out["okved"] = main.group("code")
        nm = _re.sub(r"\s+", " ", main.group("name")).strip(" .;:-—")
        nm = _re.split(r"\s+\d{1,3}\s+ГРН\b|\s+ГРН\b", nm)[0].strip()
        if nm and _re.search(r"[А-Яа-я]{3,}", nm):
            out["okved_name"] = nm
    elif codes:
        out["okved"] = codes[0]
    if codes:
        out["okved_all"] = list(dict.fromkeys(codes))
    if old_print:
        out.update(_old_print_fields(t))            # шапка старой распечатки — о самом юрлице
    return out


# ──────────────── лист записи ЕГРЮЛ/ЕГРИП (форма № Р50007) — детерминированно ────────────────
#
# ПЛ-14 (сверка P1-8, волна ЗП-1, зона B11). Лист записи — не выписка: в нём нет
# ИНН/КПП организации, только ОГРН, ГРН и дата записи и таблица «Наименование
# показателя | Значение показателя» с ИЗМЕНЁННЫМИ сведениями. Настоящие образцы
# (текстовый слой, по 2 листа; fitz.get_text) — два листа записи из документов
# пользователя («VypZapEGRUL_….pdf» с сайта ФНС: смена адреса юридического
# лица, записи 2023 и 2025 гг.). Особенности печати: ОГРН и ГРН — по одной
# цифре в строке; дата — «24 / 2025 / октября / года» (число, год, месяц
# прописью); значение адреса — по строке на элемент («190000,», «Г.САНКТ-
# ПЕТЕРБУРГ,» …, «Д. 1 ЛИТЕРА А  ,»), перенос внутри слова — «ВЕРХНЕ-» /
# «ЯМСКАЯ,». Блок «Сведения о заявителях» (ФИО и ИНН заявителя — физического
# лица) и «Сведения о документах» в реквизиты организации не идут. Ничего не
# додумывается: нет показателя в листе — нет ключа в changes.

_RS_HEAD = _re.compile(
    r"лист\s+записи\s+единого\s+государственного\s+реестра\s+"
    r"(?P<kind>юридических\s+лиц|индивидуальных\s+предпринимателей)", _re.I)
_RS_GRN_HEAD = _re.compile(r"за\s+государственным\s+регистрационным\s+номером\s*\(?\s*ГРН\s*\)?", _re.I)
_MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "мая": 5, "май": 5, "июн": 6, "июл": 7,
           "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12}
# разделы таблицы листа записи: заголовок раздела начинается со «Сведения о…»
_RS_SECTION = _re.compile(r"(?m)^[ \t]*Сведения\s+(?:о|об)\s+\S")
_RS_ROW_NO = _re.compile(r"^\d{1,3}$")
# раздел о лице, имеющем право без доверенности, который НЕ называет действующего
# руководителя: прекращение полномочий, исключение сведений, сведения о
# недостоверности, аннулирование (в заголовке раздела или в строке «Причина
# внесения сведений»). Образца листа записи со сменой руководителя в материалах
# нет — признаки взяты по смыслу записи, а не по образцу (замечание ревью ЗП-1)
_RS_NOT_ACTING = _re.compile(r"прекращ|исключ|недостоверн|аннулир|признан\w*\s+недействит", _re.I)
# наименование не на русском языке («…на английском языке», «на языках народов»)
_RS_FOREIGN_NAME = _re.compile(r"иностран|английск|язык(?:ах|е)\s+народ|на\s+(?!русском)\w+\s+языке", _re.I)


def looks_like_record_sheet(text: str) -> bool:
    """Текст — лист записи ЕГРЮЛ/ЕГРИП (форма № Р5000x): шапка «Лист записи
    Единого государственного реестра юридических лиц (индивидуальных
    предпринимателей)» с начала строки в первых пяти непустых строках (над ней
    обычно «Форма № Р50007») и строка «за государственным регистрационным
    номером (ГРН)» в начале листа. Выписка ЕГРЮЛ, договор с листом записи в
    перечне приложений — нет."""
    t = str(text or "").replace("\xa0", " ")
    # шапка — с начала строки в первых 5 непустых строках, а не «Приложения: 1.
    # Лист записи …» в тексте договора; номер ГРН записи — в начале листа
    lines = [ln.strip() for ln in t.split("\n") if ln.strip()][:5]
    head = "\n".join(lines)
    m = _RS_HEAD.search(head)
    if not m or not (m.start() == 0 or head[m.start() - 1] == "\n"):
        return False
    return bool(_RS_GRN_HEAD.search(t[:2500]))


def _digits_after(text: str, start: int, sizes: tuple[int, ...]) -> str:
    """Номер, напечатанный после позиции start по одной цифре в строке (или
    целиком в одной строке): цифры подряд идущих строк из одних цифр; годен,
    только если длина — одна из sizes."""
    digits = ""
    for line in text[start:start + 400].split("\n"):
        s = line.strip()
        if not s:
            if digits:
                break
            continue
        if not s.isdigit():
            if digits:
                break
            if _re.fullmatch(r"\(?[А-ЯЁA-Z]{2,6}\)?", s):          # «(ГРН)» отдельной строкой
                continue
            break
        digits += s
        if len(digits) >= max(sizes):
            break
    return digits if len(digits) in sizes else ""


def _record_date(block: str) -> str:
    """Дата записи из шапки листа: число (1–2 цифры), год (4 цифры) и месяц
    прописью в любом порядке строк («24 / 2025 / октября / года») → ДД.ММ.ГГГГ."""
    day = year = month = ""
    for line in block.split("\n"):
        s = line.strip().lower().strip(".,«»\"")
        if not s:
            continue
        if not day and _re.fullmatch(r"\d{1,2}", s) and 1 <= int(s) <= 31:
            day = s
        elif not year and _re.fullmatch(r"(?:19|20)\d{2}", s):
            year = s
        elif not month and _re.fullmatch(r"[а-яё]{3,9}", s):
            num = next((n for stem, n in _MONTHS.items() if s.startswith(stem)), 0)
            if num:
                month = f"{num:02d}"
    if day and year and month:
        return f"{int(day):02d}.{month}.{year}"
    return ""


def _join_value(lines: list[str]) -> str:
    """Значение показателя из нескольких строк: строки — через пробел, перенос
    внутри слова («ВЕРХНЕ-» / «ЯМСКАЯ») — без пробела, лишние пробелы перед
    запятыми и двойные пробелы убраны."""
    out = ""
    for ln in lines:
        s = _re.sub(r"\s+", " ", ln).strip()
        if not s:
            continue
        if out.endswith("-") and _re.search(r"[А-ЯЁA-Zа-яёa-z]-$", out):
            out += s
        else:
            out = f"{out} {s}" if out else s
    out = _re.sub(r"\s+,", ",", out)
    return _re.sub(r"\s{2,}", " ", out).strip(" ,;")


def _row_values(section: str) -> list[tuple[str, list[str]]]:
    """Строки таблицы раздела листа записи: [(метка, [строки значения]), …].
    Строка таблицы начинается с её номера отдельной строкой («1»), за ним метка
    показателя, затем значение до следующего номера строки или раздела."""
    lines = section.split("\n")[1:]                # первая строка — заголовок раздела
    rows: list[tuple[str, list[str]]] = []
    cur: list[str] | None = None
    for ln in lines:
        s = ln.strip()
        if _RS_ROW_NO.fullmatch(s):
            cur = []
            rows.append(("", cur))
            continue
        if cur is None or not s:
            continue
        cur.append(s)
    out = []
    for _label, body in rows:
        if body:
            out.append((body[0], body[1:]))
    return out


def _section_title(section: str) -> str:
    """Заголовок раздела листа записи — строки до номера первой строки
    таблицы (длинный заголовок печатается в две строки: «…реестр юридических»
    / «лиц»; не больше трёх строк), в нижнем регистре, пробелы схлопнуты."""
    parts: list[str] = []
    for ln in section.split("\n")[:3]:
        s = ln.strip()
        if _RS_ROW_NO.fullmatch(s):
            break
        parts.append(s)
    return _re.sub(r"\s+", " ", " ".join(parts)).strip().lower()


def _rs_director(rows: list[tuple[str, list[str]]]) -> tuple[str, str]:
    """ФИО и должность из раздела «Сведения о лице, имеющем право без
    доверенности…»: «Фамилия / Имя / Отчество» метками подряд и значения следом
    (так в листе напечатан заявитель) или по строке на метку; ИНН лица
    (физического) не берётся. → («Петров Петр Петрович», «Генеральный директор»),
    пусто — не прочитано."""
    by = {label.lower(): body for label, body in rows}
    fio: list[str] = []
    if by.get("фамилия") and by.get("имя") and len(by["фамилия"]) == 1:
        fio = [by["фамилия"][0], by["имя"][0]] + (by.get("отчество") or [])[:1]
    else:
        for label, body in rows:
            seq = [label.lower()] + [b.lower() for b in body]
            if seq[:3] == ["фамилия", "имя", "отчество"]:
                fio = body[2:5]
                break
    name = ""
    if len(fio) >= 2 and all(_re.fullmatch(r"[А-ЯЁа-яё\-]{2,40}", v) for v in fio):
        name = " ".join(v.capitalize() if v.isupper() else v for v in fio)
    pos_body = by.get("должность")
    p = _join_value(pos_body) if pos_body else ""
    return name, (p.capitalize() if p.isupper() else p)


def parse_record_sheet(text: str) -> dict:
    """Лист записи ЕГРЮЛ/ЕГРИП (форма № Р50007) → {kind («ЕГРЮЛ»/«ЕГРИП»), ogrn,
    grn, record_date (ДД.ММ.ГГГГ), name (полное наименование в листе),
    record (что внесено: «изменение сведений» …), changes: {address, name,
    short_name, director_name, director_position — что изменено и напечатано в
    таблице листа}, director_ended: [{name, position}] — лица, чьи полномочия
    по листу прекращены (исключены, недостоверны), notes: [что в листе есть, но
    в changes не вошло и почему]}. Пустой словарь — если это не лист записи. ИНН
    заявителя (физического лица) и сведения о документах не берутся; нет
    показателя — нет ключа.

    Руководитель (director_name / director_position) — только если в листе
    ровно ОДИН раздел о лице, имеющем право без доверенности, и он не о
    прекращении полномочий (исключении, недостоверности сведений); ФИО и
    должность — из этого же раздела. Разделов о действующих лицах два и больше
    — руководителя нет, причина в notes (замечание ревью ЗП-1: раздел о
    прекращении полномочий прежнего руководителя брался как новый)."""
    t = str(text or "").replace("\xa0", " ").replace("\r", "")
    if not looks_like_record_sheet(t):
        return {}
    head = _RS_HEAD.search(t)
    ip = "индивидуальн" in head.group("kind").lower()
    out: dict = {"kind": "ЕГРИП" if ip else "ЕГРЮЛ"}
    rec = _re.search(r"внесена\s+запись\s+(?P<what>[^\n]{3,120})", t, _re.I)
    if rec:
        what = _re.sub(r"\s+", " ", rec.group("what")).strip(" ,.")
        out["record"] = _re.sub(r"\s+о\s+(?:юридическом\s+лице|индивидуальном\s+предпринимателе)$", "", what)
    grn_m = _RS_GRN_HEAD.search(t)
    if grn_m:
        date = _record_date(t[rec.end() if rec else head.end():grn_m.start()])
        if date:
            out["record_date"] = date
        grn = _digits_after(t, grn_m.end(), (13, 15))
        if grn:
            out["grn"] = grn
    who = _re.search(r"в\s+отношении\s+(?:юридического\s+лица|индивидуального\s+предпринимателя)", t, _re.I)
    if who:
        ogrn = _digits_after(t, who.end(), (15,) if ip else (13,))
        if ogrn:
            out["ogrn"] = ogrn
    nm = _re.search(r"\n(?P<name>[^\n]{3,300})\n\s*полное\s+наименование\s+юридического\s+лица", t, _re.I)
    if nm and not ip:
        out["name"] = _re.sub(r"\s+", " ", nm.group("name")).strip()
    changes: dict = {}
    acting: list[tuple[str, str]] = []              # разделы о действующем лице без доверенности
    ended: list[dict] = []                          # разделы о прекращении полномочий
    notes: list[str] = []
    starts = [m.start() for m in _RS_SECTION.finditer(t)]
    for k, pos in enumerate(starts):
        section = t[pos:starts[k + 1] if k + 1 < len(starts) else len(t)]
        title = _section_title(section)
        if "заявител" in title or "документ" in title or "налоговом органе" in title:
            continue                                # ФИО и ИНН заявителя — не реквизиты организации
        rows = _row_values(section)
        if title.startswith(("сведения об адресе", "сведения о месте нахождения", "сведения о месте жительства")):
            for label, body in rows:
                if _re.match(r"адрес\b", label, _re.I) and body:
                    addr = _join_value(body)
                    if addr:
                        changes.setdefault("address", addr)
        elif title.startswith("сведения о наименовании"):
            for label, body in rows:
                low = label.lower()
                if _RS_FOREIGN_NAME.search(title) or _RS_FOREIGN_NAME.search(low):
                    continue                        # наименование на ином языке — не наименование карточки
                if low.startswith("полное наименование") and body:
                    changes.setdefault("name", _join_value(body))
                elif low.startswith("сокращ") and body:
                    changes.setdefault("short_name", _join_value(body))
        elif "без доверенности" in title and not ip:
            name, position = _rs_director(rows)
            flat = " ".join([title] + [" ".join([lb] + bd) for lb, bd in rows])
            if _RS_NOT_ACTING.search(flat):
                # прекращение полномочий (исключение сведений, недостоверность) —
                # это НЕ новый руководитель
                ended.append({"name": name, "position": position})
                continue
            acting.append((name, position))
    if len(acting) == 1:
        name, position = acting[0]
        if name:
            changes["director_name"] = name
        if position:
            changes["director_position"] = position
    elif len(acting) > 1:
        who = "; ".join(", ".join(x for x in a if x) or "ФИО не прочитано" for a in acting)
        notes.append(f"разделов о лице, имеющем право без доверенности действовать от имени юридического "
                     f"лица, — {len(acting)} ({who}): какой из них руководитель, по листу не определено — "
                     "руководитель не взят")
    for e in ended:
        who = ", ".join(x for x in (e["name"], e["position"]) if x) or "ФИО не прочитано"
        notes.append(f"прекращение полномочий (исключение сведений) лица, имеющего право без доверенности "
                     f"действовать от имени юридического лица: {who} — руководителем не взят")
    if changes:
        out["changes"] = changes
    if ended:
        out["director_ended"] = ended
    if notes:
        out["notes"] = notes
    return out
