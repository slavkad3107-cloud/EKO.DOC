"""ЭКО.DOC."""
from __future__ import annotations

import re

from ecodoc.core.nvos import is_valid as nvos_valid, normalize as nvos_normalize

from ecodoc.parsers.oktmo import HOUSE_NO_PATTERN, dash_digits, house_number


_OPF = [
    ("общество с ограниченной ответственностью", "ООО"),
    ("публичное акционерное общество", "ПАО"),
    ("непубличное акционерное общество", "НАО"),
    ("акционерное общество", "АО"),
    ("закрытое акционерное общество", "ЗАО"),
    ("открытое акционерное общество", "ОАО"),
    ("индивидуальный предприниматель", "ИП"),
    ("муниципальное унитарное предприятие", "МУП"),
    ("государственное унитарное предприятие", "ГУП"),
    ("федеральное государственное унитарное предприятие", "ФГУП"),
    ("государственное бюджетное учреждение", "ГБУ"),
    ("муниципальное бюджетное учреждение", "МБУ"),
    ("садоводческое некоммерческое товарищество", "СНТ"),
    ("товарищество собственников жилья", "ТСЖ"),
]
_WORD = re.compile(r"[а-яёa-z0-9]+", re.I)


def _stem(w: str) -> str:
    w = w.lower().replace("ё", "е")
    return w[:6] if len(w) > 6 else w


def _initials(full: str) -> str:
    """«ИВАНОВА ЕЛЕНА ПЕТРОВНА» → «Иванова Е.П.»"""
    parts = [p for p in _WORD.findall(full) if p.isalpha()]
    if not parts:
        return full.strip()
    sur = parts[0].capitalize()
    ini = "".join(p[0].upper() + "." for p in parts[1:3])
    return f"{sur} {ini}".strip()


def suggest_short_name(name: str, inn: str = "") -> str:
    """Краткое наименование из полного.

    ИП (12-значный ИНН или слово «предприниматель») → «ИП Фамилия И.О.»;
    ЮЛ с расшифрованной ОПФ → «ООО «Название»»; иначе — полное как есть."""
    full = str(name or "").strip()
    if not full:
        return ""
    low = full.lower().replace("ё", "е")
    is_ip = len(re.sub(r"\D", "", str(inn or ""))) == 12 or "предпринимател" in low
    for long, short in _OPF:
        if low.startswith(long):
            rest = full[len(long):].strip(" ,«»\"'")
            if short == "ИП":
                return f"ИП {_initials(rest)}"
            title = rest if rest.isupper() is False else rest.capitalize()
            return f"{short} «{title}»"
    if is_ip:
        return f"ИП {_initials(full)}"
    return full


_OPF_FULL = {
    "общество с ограниченной ответственностью": ("Общество с ограниченной ответственностью", "ООО"),
    "акционерное общество": ("Акционерное общество", "АО"),
    "публичное акционерное общество": ("Публичное акционерное общество", "ПАО"),
    "закрытое акционерное общество": ("Закрытое акционерное общество", "ЗАО"),
    "открытое акционерное общество": ("Открытое акционерное общество", "ОАО"),
    "индивидуальный предприниматель": ("Индивидуальный предприниматель", "ИП"),
    "муниципальное унитарное предприятие": ("Муниципальное унитарное предприятие", "МУП"),
    "государственное унитарное предприятие": ("Государственное унитарное предприятие", "ГУП"),
}


_OPF_ABBR = ("ООО", "ПАО", "НАО", "ЗАО", "ОАО", "АО", "МУП", "ГУП", "ФГУП",
             "ГБУ", "МБУ", "СНТ", "ТСЖ")
_OPF_ABBR_RX = re.compile(r"^(?P<opf>" + "|".join(_OPF_ABBR) + r")\s+(?P<rest>\S.*)$", re.I)


def normalize_org_name(name) -> str:
    """«ОБЩЕСТВО С ОГРАНИЧЕННОЙ  ОТВЕТСТВЕННОСТЬЮ "АЛЬФА"» (ЕГРЮЛ: капс,
    двойные пробелы, прямые кавычки) → «Общество с ограниченной ответственностью
    «АЛЬФА»». Собственное имя не меняется (сводка проверки на объектах, Е10).

    «ООО БЕТА» (сокращённая ОПФ + имя без кавычек, пачка 4) →
    «ООО «БЕТА»»; ИП не трогаем (фамилия в кавычки не берётся);
    «ООО «Х»» и полные формы — как есть."""
    s = re.sub(r"\s+", " ", str(name or "")).strip()
    if not s:
        return ""
    s = re.sub(r"[\"“”„]([^\"“”„«»]+)[\"“”„]", r"«\1»", s)
    low = s.lower()
    for key, (full, _abbr) in _OPF_FULL.items():
        if low.startswith(key):
            return full + s[len(key):]
    m = _OPF_ABBR_RX.match(s)
    if m and not re.search(r"[«»\"“”„]", s):
        rest = m.group("rest").strip(" ,")
        if rest:
            return f"{m.group('opf').upper()} «{rest}»"
    return s


def org_display(org) -> str:
    """Наименование для связного текста: ООО «АЛЬФА» (краткое, иначе ОПФ
    сокращается), чтобы не выходило «разработан для ОБЩЕСТВО С …»."""
    short = str(getattr(org, "short_name", "") or "").strip()
    if short:
        return normalize_org_name(short)
    full = normalize_org_name(getattr(org, "name", "") or "")
    low = full.lower()
    for key, (_full, abbr) in _OPF_FULL.items():
        if low.startswith(key):
            return abbr + full[len(key):]
    return full


def org_name_core(name) -> str:
    """Собственное имя без ОПФ (полной или сокращённой), кавычек и регистра:
    «ООО «БЕТА»» / «Общество с ограниченной ответственностью "БЕТА"» /
    «Бета» → «бета»."""
    s = normalize_org_name(name).lower().replace("ё", "е")
    for key in _OPF_FULL:
        if s.startswith(key):
            s = s[len(key):]
            break
    else:
        m = re.match(r"^(?:" + "|".join(a.lower() for a in _OPF_ABBR) + r")\b", s)
        if m:
            s = s[m.end():]
    s = re.sub(r"[^a-zа-я0-9]+", " ", s).strip()
    return s


def org_opf_abbr(name) -> str:
    """Сокращённая ОПФ наименования («ООО», «АО», …); пусто — если ОПФ нет."""
    s = normalize_org_name(name)
    low = s.lower()
    for key, (_full, abbr) in _OPF_FULL.items():
        if low.startswith(key):
            return abbr
    m = re.match(r"^(?P<opf>" + "|".join(_OPF_ABBR) + r")\b", s, re.I)
    return m.group("opf").upper() if m else ""


def is_full_org_name(name) -> bool:
    """Полная форма («Общество с ограниченной ответственностью «X»»), а не
    сокращённая («ООО «X»») и не голое имя."""
    low = normalize_org_name(name).lower()
    return any(low.startswith(k) for k in _OPF_FULL)


def same_org_name(a, b) -> bool:
    """Одна и та же организация в разном написании: «ООО «БЕТА»» ≡
    «Общество с ограниченной ответственностью "БЕТА"» ≡ «ООО БЕТА»
    (совпадает собственное имя, ОПФ не противоречат)."""
    ca, cb = org_name_core(a), org_name_core(b)
    if not ca or not cb or ca != cb:
        return False
    oa, ob = org_opf_abbr(a), org_opf_abbr(b)
    return not (oa and ob and oa != ob)


_IP_NAME_PREFIX_RX = re.compile(
    r"^\s*(?:ип|и\.\s?п\.|индивидуальн\w*\s+предпринимател\w*)\s*[«\"“]?\s*", re.I)


def person_initials(name) -> str:
    """ФИО физического лица (ИП) в виде «Фамилия И.О.»: «Индивидуальный
    предприниматель ПЕТРОВ ПЁТР ИВАНОВИЧ» / «ИП Петров П.И.» /
    «Петров П. И.» → «Петров П.И.» (префикс ИП и кавычки снимаются);
    пусто — имени нет."""
    s = re.sub(r"\s+", " ", str(name or "")).strip()
    s = _IP_NAME_PREFIX_RX.sub("", s).strip(" «»\"'“”„")
    return _initials(s) if s else ""


def same_person_name(a, b) -> bool:
    """Одно и то же физическое лицо (ИП) в разном написании: «ИП Петров П.И.»
    ≡ «Индивидуальный предприниматель Петров Пётр Иванович» ≡
    «Петров П. И.» — фамилия совпадает, инициалы не противоречат (полное имя
    сводится к инициалам; «Петров П.» ≡ «Петров П.И.»). Разные фамилии,
    без инициалов или пустое имя — False (подтвердить нечем). Для ЮЛ —
    same_org_name (волна B, зона O: карточка ИП хранит краткую форму
    short_name_with_opf «ИП Фамилия И.О.», выписка НВОС — полное имя)."""
    ia, ib = person_initials(a), person_initials(b)
    if not ia or not ib:
        return False
    sur_a, _, ini_a = ia.partition(" ")
    sur_b, _, ini_b = ib.partition(" ")
    if sur_a.lower().replace("ё", "е") != sur_b.lower().replace("ё", "е"):
        return False
    ini_a, ini_b = ini_a.replace(".", ""), ini_b.replace(".", "")
    return bool(ini_a and ini_b) and (ini_a.startswith(ini_b) or ini_b.startswith(ini_a))


def short_name_with_opf(full: str, short: str, inn: str = "") -> str:
    """Краткое наименование всегда с ОПФ (СР-ЗАЯВ З8, СР-ПЭК № 10): «Бета»
    при полном «Общество с ограниченной ответственностью «БЕТА»» →
    «ООО «БЕТА»» (имя — как в полном, если совпало по основе; иначе как
    прочитано). У ИП — «ИП Фамилия И.О.». Краткое со своей ОПФ — как есть
    (оформление normalize_org_name)."""
    s = normalize_org_name(short)
    if not s:
        return ""
    if org_opf_abbr(s):
        return s
    low = s.lower()
    is_ip = len(re.sub(r"\D", "", str(inn or ""))) == 12 or "предпринимател" in low \
        or org_opf_abbr(full) == "ИП"
    if is_ip:
        return s if low.startswith("ип ") else f"ИП {_initials(s)}"
    abbr = org_opf_abbr(full)
    if not abbr:
        return s
    core = s.strip(" «»\"'")
    if same_org_name(full, core):

        m = re.search(r"[«\"“]([^«»\"“”]+)[»\"”]", normalize_org_name(full))
        if m:
            core = m.group(1).strip()
    return f"{abbr} «{core}»"


def short_name_problem(name: str, short_name: str, inn: str = "") -> str:
    """Почему краткое наименование не годится («» — всё в порядке).

    «ООО «X»» при полном «ООО «X»» — не ошибка краткого (СР-ПЭК № 10, СР-ЗАЯВ
    З8): сокращённая форма с ОПФ и есть краткое наименование; неполно здесь
    полное, а не краткое."""
    full, short = str(name or "").strip(), str(short_name or "").strip()
    if not full:
        return ""
    if not short:
        return "краткое наименование не заполнено"
    if short.lower() == full.lower():
        if org_opf_abbr(short) and not is_full_org_name(short):
            return ""
        return "краткое наименование совпадает с полным — нужно сокращённое " \
               f"(например «{suggest_short_name(full, inn)}»)"
    stems = {_stem(w) for w in _WORD.findall(full) if len(w) > 3}
    stems_short = {_stem(w) for w in _WORD.findall(short) if len(w) > 3}

    if stems and not (stems & stems_short):
        return ("краткое наименование не похоже на полное — вероятно, взято "
                f"из чужого документа; ожидается что-то вроде "
                f"«{suggest_short_name(full, inn)}»")
    return ""



def object_problem(code: str) -> str:
    """ЭКО.DOC."""
    if not nvos_valid(nvos_normalize(code)):
        return ("код объекта не в формате НВОС «NN-NNNN-NNNNNN-Б» — "
                "кадастровые номера, шифры проектов и прочее объектами не являются")
    return ""


UNREGISTERED_OBJECT_NOTE = ("объект без кода НВОС — подлежит постановке на учёт (код появится после "
                            "постановки на учёт; удалять объект не нужно)")


def is_unregistered_object(ob) -> bool:
    """Объект до постановки на учёт: кода нет, но есть наименование или
    кадастровый номер (то же условие, что у clean_objects — такой объект не
    мусор)."""
    if ob is None or str(getattr(ob, "code", "") or "").strip():
        return False
    return bool(str(getattr(ob, "name", "") or "").strip()
                or str(getattr(ob, "cadastral", "") or "").strip())


def audit_object_problem(ob) -> str:
    """Замечание к объекту для отчёта проверки базы (sanitize.audit_context →
    карточка «Проверки данных»).

    Х-236 (передача ЗБ-1; приёмка ЗП-3, «Настоящий объект стройки без кода»):
    единственному настоящему объекту стройки без кода (объекты Б и В —
    «здание общеобразовательной школы», кадастр участка)
    карточка писала «…кадастровые номера, шифры проектов и прочее объектами
    не являются» — эколог читал это как «объект ненастоящий — удалить».
    Объект до постановки на учёт (is_unregistered_object) получает пояснение
    UNREGISTERED_OBJECT_NOTE; «…объектами не являются» — только непустому коду
    не по форме и объекту без кода, наименования и кадастра (object_problem
    для непустого кода не меняется: его зовут clean_objects и extractor)."""
    if is_unregistered_object(ob):
        return UNREGISTERED_OBJECT_NOTE
    return object_problem(str(getattr(ob, "code", "") or ""))


TOWN_ONE_SIDE_DOUBT = "пункт «{town}» назван только у одного адреса — проверьте, одна ли это площадка"


def town_named_one_side(addr_a, addr_b) -> str:
    """Название населённого пункта внутри города федерального значения,
    названного только у одного из двух адресов («» — такого нет): «Санкт-
    Петербург, г. Колпино, ул. Заводская, д. 5» и «г. Санкт-Петербург, ул.
    Заводская, д. 5» → «Колпино». Город федерального значения назван у обоих
    адресов (один и тот же), пункт внутри него — только у одного. Пункт у
    обоих («Колпино» и «г. Колпино») или ни у одного — «»; адрес без города
    федерального значения — «» (не узнать, внутри ли он города)."""
    towns_a, towns_b = _site_towns(addr_a), _site_towns(addr_b)
    if not (towns_a & towns_b & _FEDERAL_NAMES):
        return ""
    inner_a, inner_b = towns_a - _FEDERAL_NAMES, towns_b - _FEDERAL_NAMES
    if bool(inner_a) == bool(inner_b):
        return ""
    return _show_names(inner_a or inner_b)


def absorb_unregistered_objects(ctx) -> list[dict]:
    """Объект без кода (из РНС: имя, адрес, кадастр, № и даты разрешения) и
    объект с кодом НВОС (из выписки/отчёта ПЭК/инвентаризации) — это одна
    площадка: сведения без кода переносятся в объект с кодом (только в пустые
    поля), объект без кода убирается. Возвращает список слияний: {"label",
    "into", "fields"} и, когда пункт внутри города федерального значения назван
    лишь у одного адреса (town_named_one_side), «doubt» — строка-сомнение для
    отчёта (слияние при этом остаётся — умолчание вопроса REV7-Q-3).

    Проверка на объектах, объект А (пачка 4): РНС принят первым («объект (без
    кода НВОС) = Здание бытового обслуживания»), код НВОС пришёл
    из отчёта ПЭК/инвентаризации, и в базе остался объект без кадастра и без
    РНС — объект с кодом заводился рядом (extractor по коду в тексте), а не
    поверх объекта по РНС."""
    objs = list(getattr(ctx, "objects", None) or [])
    coded = [o for o in objs if (o.code or "").strip()]
    free = [o for o in objs if not (o.code or "").strip()]


    if len(coded) != 1 or not free:
        return []
    target = coded[0]
    merged = []
    keep = [target]
    org = getattr(ctx, "organization", None)
    org_name = " ".join(str(getattr(org, a, "") or "") for a in ("name", "short_name"))
    for o in free:
        why = same_site_problem(target, o, org_name)
        if why:



            keep.append(o)
            merged.append({"label": f"{o.name or o.cadastral or '—'}"[:70],
                           "into": target.code, "fields": [], "kept": True,
                           "reason": why})
            continue




        town = town_named_one_side(getattr(target, "address", ""), getattr(o, "address", ""))
        moved = []
        for attr in ("name", "address", "category", "oktmo", "cadastral", "permit_number",
                     "permit_date", "permit_valid_until", "developer"):
            val = str(getattr(o, attr, "") or "").strip()
            if val and not str(getattr(target, attr, "") or "").strip():
                setattr(target, attr, val)
                moved.append(attr)
        rec = {"label": f"{o.name or o.cadastral or '—'}"[:70], "into": target.code, "fields": moved}
        doubts = [TOWN_ONE_SIDE_DOUBT.format(town=town)] if town else []

        building = building_named_one_side(getattr(target, "address", ""), getattr(o, "address", ""))
        if building:
            doubts.append(BUILDING_ONE_SIDE_DOUBT.format(what=building))
        if doubts:
            rec["doubt"] = "; ".join(doubts)
        merged.append(rec)
        target.status = ""
    ctx.objects = keep
    return merged


_ADDR_STOP = frozenset({
    "санкт", "петербург", "москва", "город", "область", "обл", "район", "округ",
    "муниципальный", "внутригородской", "территория", "участок", "земельный", "улица",
    "проспект", "набережная", "переулок", "шоссе", "дом", "литера", "помещение", "офис",
    "здание", "строительство", "реконструкция", "объект", "площадка", "корпус", "россия",


    "имени"})


def _sig_tokens(s: str) -> set[str]:
    """Значимые слова адреса/наименования: слова от 4 букв без служебных
    («Речная», «260», «Заречное») — по ним площадки узнаются.
    Для АДРЕСА — site_address_tokens (только части уровня улицы/участка/дома)."""
    s = str(s or "").lower().replace("ё", "е")
    out = set()
    for w in re.findall(r"[а-яa-z]{4,}|\d{2,}", s):
        if w not in _ADDR_STOP:
            out.add(w)
    return out



























_AREA_CASE_LABELS = (r"массив(?:а|е|у|ом)?|промзон(?:а|ы|е|у|ой)|"
                     r"пром(?:ышленн(?:ая|ый|ой|ую|ого|ом)\s+|\.\s*)(?:зон(?:а|ы|е|у|ой)|узел|узла|узле|"
                     r"район(?:а|е)?)")
_ADDR_STREET_LABEL_RX = re.compile(
    r"(?<![а-яa-z0-9-])(?:" + _AREA_CASE_LABELS + r"|"
    r"ул|улица|пр|пр-кт|пр-т|пркт|просп|проспект|наб|набережная|пер|переулок|ш|шоссе|б-р|бульв|бульвар|"
    r"пл|площадь|проезд|пр-д|линия|аллея|тупик|туп|дорога|тракт|кв-л|квартал|мкр|мкрн|"
    r"мкр-н|микрорайон|(?<!вн\.)(?<!вн\.\s)(?<!вн\s)тер|снт|онт|днт|днп|тсн)(?![а-яa-z0-9-])\.?")



_ADDR_HOUSE_LABEL_RX = re.compile(
    r"(?<![а-яa-z0-9-])(?:(?:д|дом)\.?\s*№?\s*\d|(?:уч|участок|з/у|вл|влд|владение|стр|строение|корп|"
    r"корпус|лит|литер|литера)(?![а-яa-z0-9/-])|\d+\s*-?\s*(?:й\s+)?км(?![а-яa-z]))")


_ADDR_HIGH_PREFIX = frozenset({
    "г", "гор", "город", "д", "дер", "деревня", "п", "пос", "поселок", "пгт", "рп", "гп", "кп",
    "с", "село", "ст-ца", "станица", "ст", "х", "хутор", "аул", "респ", "республика", "округ", "мо", "о"})
_ADDR_HIGH_WORDS = _ADDR_HIGH_PREFIX | frozenset({
    "обл", "область", "области", "край", "края", "р-н", "район", "района", "ао", "округа",
    "москва", "санкт-петербург", "петербург", "спб", "севастополь"})
_ADDR_WORD_RX = re.compile(r"[а-яa-z0-9][а-яa-z0-9/-]*")


_ADDR_REGION_PART_RX = re.compile(
    r"(?<!\d)\d{6}(?!\d)"
    r"|(?<![а-яa-z])(?:обл|област[ьи]|кра[йяюе]|р-н|район(?:а|е|у|ом)?|округ(?:а|е|у|ом)?|ао|"
    r"респ|республик[аиеу])(?![а-яa-z])")



_ADDR_TYPE_STOP = frozenset({
    "массив", "квартал", "микрорайон", "строение", "сооружение", "владение", "кадастровый",
    "номер", "поселок", "село", "деревня", "линия", "проезд", "бульвар", "площадь", "аллея",
    "тупик", "дорога", "тракт", "литер", "километр", "автодороги", "автодорога", "здания",
    "земельного", "участка", "территории", "промзона", "зона", "зоне", "узел",

    "массива", "массиве", "массиву", "массивом", "промзоны", "промзоне", "промзону", "промзоной",
    "зоны", "зону", "зоной", "узла", "узле"})









_ADDR_NUM_LABEL = {"линия": "линия", "кв-л": "квартал", "квартал": "квартал", "мкр": "микрорайон",
                   "мкрн": "микрорайон", "мкр-н": "микрорайон", "микрорайон": "микрорайон"}
_ADDR_ORD_SUFFIX = r"(?:\s*-\s*(?:я|й|ая|ий|ый|ой))?"




_ADDR_NUM_LABEL_RX = re.compile(
    r"(?<![а-яa-z0-9/-])(?:(?P<pre>\d{1,4})(?P<preo>\s*-\s*(?:я|й|ая|ий|ый|ой))?\s+)?"
    r"(?P<lab>линия|кв-л|квартал|мкр-н|мкрн|мкр|микрорайон)(?![а-яa-z0-9-])\.?"
    r"(?:\s*№?\s*(?P<post>\d{1,4})(?P<posto>\s*-\s*(?:я|й|ая|ий|ый|ой))?(?![\d:./а-яa-z]))?")


_ADDR_HOUSE_BEFORE_RX = re.compile(r"(?<![а-яa-z])(?:д|дом|уч|участок|з/у|вл|владение)\.?\s*№?\s*$")
_ADDR_ORDINAL_RX = re.compile(r"\d{1,4}-(?:я|й|ая|ий|ый|ой)")
_ADDR_HOUSE_WORDS = frozenset({"дом", "уч", "участок", "з/у", "вл", "влд", "владение", "стр", "строение",
                               "корп", "корпус", "лит", "литер", "литера"})





_NOLABEL_STREET_RX = re.compile(
    r"(?P<name>[а-я][а-я-]+(?:\s+[а-я][а-я-]+)?)\s+(?P<no>\d{1,3}(?:\s?[а-я](?![а-я]))?(?:/\d{1,3})?)")
_NOLABEL_NOT_STREET = frozenset({
    "этаж", "этажа", "офис", "помещение", "пом", "комната", "комн", "кабинет", "каб", "квартира", "кв",
    "секция", "блок", "бокс", "гараж", "склад", "цех", "этап", "очередь", "корпус", "здание", "сооружение",
    "павильон", "подъезд", "вход", "въезд", "пусковой", "комплекс", "объект", "лот", "позиция", "скважина",
    "резервуар", "площадка", "место", "километр", "пикет", "литер", "литера", "строение", "участок",
    "россия", "рф",


    "котельная", "ангар", "пятно", "машиноместо", "машино-место", "нежилое", "нежилые", "жилое", "жилой",
    "блок-секция", "блок-секции", "насосная", "трансформаторная", "подстанция", "тп", "кпп", "причал",
    "пирс", "опора", "вышка", "колодец", "камера", "емкость", "навес", "сарай", "мастерская", "лаборатория",
    "столовая", "общежитие", "пост", "пункт", "установка", "стадия", "фаза", "пк", "квартал", "секции",

    "прочие", "прочих", "прочее", "прочий"})








_ADDR_CAD_WORDS_RX = re.compile(r"(?<![а-яa-z])(?:кадастр[а-я]*|кад|номер(?:а|у|ом|е)?)(?![а-яa-z])\.?")







_PR_ABBR_RX = re.compile(r"(?<![А-Яа-яЁёA-Za-z0-9-])[Пп][Рр]\.?(?![А-Яа-яЁёA-Za-z0-9-])")
_PR_ADJ_BEFORE_RX = re.compile(r"[А-Яа-яЁё-]+(?:ий|ый|ой|ая|яя|ое|ее)\s*$", re.I)
_PR_NAME_AFTER_RX = re.compile(r"(?:им\.|им\s|имени\s|\d+\s*-?\s*(?:лет|летия|й|я|го|ой|ый|ий)(?![а-я]))", re.I)


def _mask_other_pr(s: str) -> str:
    """«пр.» в значении «прочие» → слово «прочие» (не метка улицы)."""
    if not _PR_ABBR_RX.search(s):
        return s
    cased = bool(re.search(r"[а-яё]", s) and re.search(r"[А-ЯЁ]", s))

    def street(m: "re.Match") -> bool:

        after = s[m.end():].lstrip(" .«\"'“„")
        if _PR_NAME_AFTER_RX.match(after) or _PR_ADJ_BEFORE_RX.search(s[:m.start()]):
            return True


        return True if cased and after[:1].isupper() else None

    marks = [street(m) for m in _PR_ABBR_RX.finditer(s)]
    if None in marks:
        masked = _PR_ABBR_RX.sub(" прочие ", s)
        if not real_site_address(masked):
            return masked
        marks = [True if v is None else v for v in marks]
    it = iter(marks)
    return _PR_ABBR_RX.sub(lambda m: m.group(0) if next(it) else " прочие ", s)







_STANITSA_ABBR_RX = re.compile(r"(?<![А-Яа-яЁёA-Za-z0-9-])[Сс][Тт]\.\s*(?=[А-Яа-яЁё])")


def _mark_stanitsa(s: str) -> str:
    """«ст.» перед названием населённого пункта → метка «ст-ца» (одна запись
    метки для site_settlements, _town_from_part и разбора частей)."""
    if not _STANITSA_ABBR_RX.search(s):
        return s
    cased = bool(re.search(r"[а-яё]", s) and re.search(r"[А-ЯЁ]", s))

    def repl(m: "re.Match") -> str:
        if _TOWN_LABEL_BEFORE_ST_RX.search(s[:m.start()]):
            return m.group(0)
        nxt = s[m.end():m.end() + 1]
        return "ст-ца " if not cased or nxt.isupper() else m.group(0)
    return _STANITSA_ABBR_RX.sub(repl, s)






_TOWN_LABEL_BEFORE_ST_RX = re.compile(r"(?<![А-Яа-яЁёA-Za-z0-9-])(?i:г|гор|город|пос|п|с|д|дер|рп|пгт)\.\s*$")
_TOWN_ST_LABELS = frozenset({"г", "гор", "город", "пос", "п", "с", "д", "дер", "рп", "пгт"})

_OLD_TOWN_WORDS = frozenset({"ст", "старая", "старый", "старое", "старой", "старого", "старом"})


def _addr_norm(addr) -> str:
    """Адрес строчными, «ё» → «е», без пометок в скобках («(строительная
    площадка)», «(строительство школы)» — не часть адреса), без
    кадастровых номеров и слов «кадастровый/номер» (ЗП-5 OBJ-2); «пр.» в
    значении «прочие» (_mask_other_pr) — не метка улицы."""
    s = _mark_stanitsa(_mask_other_pr(str(addr or ""))).lower().replace("ё", "е")
    s = re.sub(r"\([^()]*\)", " ", s)


    s = re.sub(r"(?<![а-яa-z])кадастров[а-я]*\s+квартал[а-я]*\.?\s*№?\s*[\d:]*", " ", s)
    s = _CADASTRAL_ANY_RX.sub(" ", s)


    for rx, short in _SITE_FULL_FORMS:
        s = rx.sub(short, s)
    return _ADDR_CAD_WORDS_RX.sub(" ", s)









_SN_TAIL = r"(?:\s+собственник[а-я]*\s+недвижимост[а-я]*)?"
_SITE_FULL_FORMS = (
    (re.compile(r"(?<![а-яa-z])садоводческ[а-я]*\s+некоммерческ[а-я]*\s+товарищ[а-я]*" + _SN_TAIL), "снт"),
    (re.compile(r"(?<![а-яa-z])огородническ[а-я]*\s+некоммерческ[а-я]*\s+товарищ[а-я]*" + _SN_TAIL), "онт"),
    (re.compile(r"(?<![а-яa-z])дачн[а-я]*\s+некоммерческ[а-я]*\s+товарищ[а-я]*" + _SN_TAIL), "днт"),
    (re.compile(r"(?<![а-яa-z])дачн[а-я]*\s+некоммерческ[а-я]*\s+партнерств[а-я]*"), "днп"),
    (re.compile(r"(?<![а-яa-z])товарищ[а-я]*\s+собственник[а-я]*\s+недвижимост[а-я]*"), "тсн"),
    (re.compile(r"(?<![а-яa-z0-9-])снт\s*-?\s*сн(?![а-яa-z0-9-])\.?"), "снт"),
)


def _street_level_piece(part: str) -> str:
    """Кусок части адреса уровня улицы/массива/участка/дома («» — такой метки
    в части нет). Населённый пункт и регион, записанные в той же части без
    запятой, отрезаются: «г. мурино ул. заводская д. 1» → «ул. заводская д. 1»,
    «ленинградская обл. заводская наб.» → «заводская наб.»; «пр-кт маршала
    г. жукова» — улица целиком (метка улицы раньше «г.»)."""
    m = _ADDR_STREET_LABEL_RX.search(part)
    if not m:
        h = _ADDR_HOUSE_LABEL_RX.search(part)
        return part[h.start():] if h else ""
    before = list(_ADDR_WORD_RX.finditer(part[:m.start()]))
    words = [w.group(0) for w in before]

    def high(i: int) -> bool:
        w = words[i]
        if w == "д":
            return i + 1 < len(words) and not words[i + 1][:1].isdigit()
        return w in _ADDR_HIGH_WORDS or bool(re.fullmatch(r"\d{6}", w))
    if not any(high(i) for i in range(len(words))):
        return part
    i = len(words) - 1


    if i >= 0 and (_ADDR_ORDINAL_RX.fullmatch(words[i])
                   or (words[i].isdigit() and m.group(0).rstrip(".") in _ADDR_NUM_LABEL)) \
            and not (i >= 1 and (words[i - 1] == "д" or words[i - 1] in _ADDR_HOUSE_WORDS)):
        return part[before[i].start():]
    rest = part[m.end():].lstrip(" .«\"'")
    nxt = _ADDR_WORD_RX.match(rest)
    if nxt and nxt.group(0)[:1].isalpha() and not _ADDR_HOUSE_LABEL_RX.match(rest):
        return part[m.start():]

    if i >= 0 and not high(i) and words[i][:1].isalpha() \
            and not (i >= 1 and words[i - 1] in _ADDR_HIGH_PREFIX):
        return part[before[i].start():]
    return part[m.start():]


def site_address_parts(addr) -> list[str]:
    """Куски адреса уровня улицы, массива, промзоны, участка, дома (Х-235;
    ревью B11 ЗП-4 — белый список): часть адреса (через запятую или точку с
    запятой) идёт, только если в ней есть метка улицы/массива/промзоны/СНТ
    либо дома/участка с номером. Индекс, область, край, район, округ,
    республика, город и населённый пункт («г. Мурино», «д. Кудрово», «пос.
    Бугры», «гп. Мурино», «ст-ца Каневская», «Екатеринбург» без «г.») и
    пометки в скобках не идут; город и улица в одной части без запятой — от
    части берётся улица («г. Мурино ул. Заводская» → «ул. Заводская»).
    ЗП-5 OBJ-1: часть без метки вида «Название номер» («Екатеринбург, Ленина
    5» → «ленина 5») — если это не первая часть ниже региона (_nolabel_street_piece)."""
    return [piece for piece, _no in _site_parts(addr)]


def _addr_high_part(part: str) -> bool:
    """Часть адреса выше населённого пункта: индекс, область, край, район,
    округ, республика, страна."""
    return bool(_ADDR_REGION_PART_RX.search(part)) \
        or part.strip(" .") in ("россия", "рф", "российская федерация")


def _nolabel_street_piece(part: str) -> tuple[str, str]:
    """(«название номер», номер дома) для части без меток вида «Ленина 5»
    («», «» — не такой вид). Слово региона/города/помещения и часть без
    значимого слова названия («пом 18», «офис 1») не берутся."""
    m = _NOLABEL_STREET_RX.fullmatch(part.strip())
    if not m:
        return "", ""
    words = m.group("name").split()
    if any(w in _ADDR_HIGH_WORDS or w in _ADDR_STOP or w in _ADDR_TYPE_STOP or w in _NOLABEL_NOT_STREET
           for w in words):
        return "", ""
    if not _sig_tokens(m.group("name")) - _ADDR_TYPE_STOP:
        return "", ""

    return m.group(0), house_number(m.group("no")) or m.group("no").lstrip("0")


def _addr_first_part(parts: list[str]) -> int:
    """Номер первой части адреса ниже региона (обычно город), -1 — нет такой."""
    return next((i for i, p in enumerate(parts) if p and not _addr_high_part(p)), -1)


def _site_parts(addr) -> list[tuple[str, str]]:
    """Куски адреса уровня улицы/дома (site_address_parts) с номером дома из
    части без метки («ленина 5» → «5»; у куска с меткой — «»).

    Ревью ЗП-5 (замечание 1): запись без метки ЗАМЕНЯЕТ улицу, а не дополняет
    её — берётся, только если ни в одной части адреса нет метки улицы/массива
    или дома/участка. «г. Пермь, ул. Ленина, д. 5, Котельная 1» и «…, ул. Мира,
    д. 5, Котельная 1» давали общий признак «котельная» (кадастр и № РНС стройки
    уходили в завод), а «ул. Ленина, Ангар 2» — номер дома «2»."""
    parts = [p.strip() for p in re.split(r"[,;\n]", _addr_norm(addr))]
    first = _addr_first_part(parts)
    pieces = [_street_level_piece(part) for part in parts]
    labelled = any(piece.strip() for piece in pieces)
    out = []
    for i, part in enumerate(parts):
        piece, no = pieces[i], ""
        if not labelled and i != first:
            piece, no = _nolabel_street_piece(part)
        if piece.strip():
            out.append((piece.strip(), no))
    return out


def site_address_tokens(addr, settlements: bool = False) -> set[str]:
    """Значимые слова АДРЕСА для признака одной площадки (same_site_problem,
    other_site_evidence, code_text_site_problem; ai/analyzer._same_site_sign):
    _sig_tokens только кусков уровня улицы/массива/участка/дома
    (site_address_parts) без слов-меток («массив», «промзона»). Совпали лишь
    слова области/района/города/посёлка — признака нет («не узнан»): оба
    объекта остаются, сомнение в отчёт. Линия/квартал/микрорайон с номером
    вместо названия — составной признак «линия:13» (ЗП-5 OBJ-1). Улица — и
    с меткой «пр-т», «пр-д», «туп.», «кв-л» («пр-т Победы», «Кузнецкий
    пр-т»); «пр.» — только проспект («пр. Мира», «Невский пр.»), не «пр.
    материалы» (_mask_other_pr); короткое название СНТ/ДНТ/массива/промзоны
    («СНТ «Луч»») — тоже признак.

    settlements=True — плюс названия сёл, деревень, посёлков, хуторов с
    меткой «с./д./п./х./р.п.» (полной или сокращённой) перед словом с
    заглавной буквы («с. Ивановка, ул. Мира, 1» → «ивановка», «мира»): для
    сравнения места отбора протокола с площадкой (ai/analyzer), где у места
    бывает только населённый пункт. Для признака одной площадки
    (same_site_problem) не годится — деревня признаком площадки не служит
    (Х-235), поэтому по умолчанию выключено."""
    out = set()
    for part in site_address_parts(addr):
        out |= _addr_part_tokens(part)
    out -= _ADDR_TYPE_STOP
    if settlements:
        out |= _village_tokens(addr)
    return out





_VILLAGE_RX = re.compile(
    r"(?<![А-Яа-яЁёA-Za-z0-9-])(?:(?i:р\.\s*п|с|д|п|х|ст)\.|(?i:пгт|рп|пос|дер)\.?|"
    r"(?i:село|деревня|пос[её]лок|хутор|станица|ст-ца))\s*"
    r"(?P<name>[А-ЯЁа-яё][а-яё-]+(?:\s+[А-ЯЁ][а-яё-]+)?)")


def _village_tokens(addr) -> set[str]:
    """Слова названий сёл/деревень/посёлков адреса (site_address_tokens
    с settlements=True). Регистр решает, только если в адресе есть и строчные,
    и заглавные буквы."""
    s = str(addr or "")
    cased = bool(re.search(r"[а-яё]", s) and re.search(r"[А-ЯЁ]", s))
    out: set[str] = set()
    for m in _VILLAGE_RX.finditer(s):
        name = m.group("name")
        if cased and not name[:1].isupper():
            continue
        for w in name.lower().replace("ё", "е").split():
            if w in _ADDR_HIGH_WORDS or w in _ADDR_STOP or w in _ADDR_TYPE_STOP or w in _ADDR_HOUSE_WORDS \
                    or _ADDR_STREET_LABEL_RX.fullmatch(w):
                break
            if len(w) >= 3:
                out.add(w)
    return out


def _addr_part_tokens(part: str) -> set[str]:
    """_sig_tokens куска адреса без метки «промышленная зона/пром. зона»
    («Промышленная ул.» — улица, слово остаётся) плюс составной признак
    номерной линии/квартала/микрорайона («линия:13», «квартал:125»).

    Независимая проверка ЗП-5 (М5-10): у линии с числами до и после метки без
    порядкового окончания («13 линия 6») номер линии не угадывается — признака
    нет («не узнан»): в Петербурге это обычно 13-я линия, дом 6, а число после
    метки давало «линия:6» и одну площадку с «6-я линия, д. 13». С окончанием
    («13-я линия 6», «6 линия 13-я») или с меткой дома перед первым числом
    («д. 5 линия 12») номер ясен; у квартала/микрорайона правило прежнее
    («д. 5 квартал 12» → «квартал:12»)."""
    out = set()
    for m in _ADDR_NUM_LABEL_RX.finditer(part):
        pre, post = m.group("pre"), m.group("post")
        if pre and post and not m.group("preo") and not m.group("posto") \
                and _ADDR_NUM_LABEL[m.group("lab")] == "линия" \
                and not _ADDR_HOUSE_BEFORE_RX.search(part[:m.start()]):
            continue
        no = pre if pre and (m.group("preo") or not post) else post
        if no:
            out.add(f"{_ADDR_NUM_LABEL[m.group('lab')]}:{no.lstrip('0') or '0'}")
















    drop_words = set()
    for m in _SHORT_SITE_NAME_RX.finditer(part):
        name = m.group("name")
        tail = (m.group("tail") or m.group("tail2") or m.group("tail3") or m.group("pre") or "").lstrip("0")
        if m.group("form") and m.group("form") not in _SHORT_SITE_NAME_STOP:
            drop_words.add(m.group("form"))
        if name in _SHORT_SITE_NAME_STOP or name in _ADDR_TYPE_STOP:
            continue
        if tail:
            out.add(f"{name}-{tail}")
            drop_words.add(name)
        elif len(name) <= 3:
            out.add(name)






    drop = set()
    for m in _STREET_ORDINAL_RX.finditer(part):
        name = _ordinal_street_name(part, m)
        if not name:
            continue
        no = m.group("n") or _ORDINAL_WORD_NUM[m.group("w")]
        out.add(f"{name}#{no.lstrip('0') or '0'}")
        if m.group("w"):
            drop.add(m.group(0))
    part = re.sub(r"пром(?:ышленн(?:ая|ый|ой|ую|ого|ом)\s+|\.\s*)(?=зон|узел|узл|район)", " ", part)
    return (out | (_sig_tokens(part) - drop - drop_words)) - _SITE_CHAIN_WORDS




_ORDINAL_WORD_NUM = {"перв": "1", "втор": "2", "трет": "3", "четверт": "4", "пят": "5", "шест": "6",
                     "седьм": "7", "восьм": "8", "девят": "9", "десят": "10"}
_STREET_ORDINAL_RX = re.compile(
    r"(?<![а-яa-z0-9/-])(?:(?P<n>\d{1,2})\s*-\s*(?:я|й|ая|ий|ый|ой)"
    r"|(?P<w>перв|втор|трет|четверт|пят|шест|седьм|восьм|девят|десят)(?:ая|ый|ой|ое|ья|ий|ье))"
    r"(?![а-яa-z0-9-])")
_ORD_NEXT_WORD_RX = re.compile(r"[\s.«»\"'„“]*([а-я][а-я-]*)")
_ORD_PREV_WORD_RX = re.compile(r"([а-я][а-я-]*)[\s.«»\"'„“]*$")


def _ordinal_name_word(w: str) -> bool:
    """Слово — название улицы, к которому относится порядковый номер: от 4
    букв, не служебное, не метка улицы/дома/массива."""
    return (len(w) >= 4 and w not in _ADDR_STOP and w not in _ADDR_TYPE_STOP and w not in _ADDR_HOUSE_WORDS
            and w not in _ADDR_HIGH_WORDS and not _ADDR_STREET_LABEL_RX.fullmatch(w)
            and not _STREET_ORDINAL_RX.fullmatch(w))


def _ordinal_street_name(part: str, m: "re.Match") -> str:
    """Слово-название, к которому относится порядковый номер m («1-я садовая»,
    «садовая 1-я ул.»): следующее слово, иначе предыдущее; номер при линии,
    квартале, микрорайоне («13-я линия») — не номер названия улицы («»)."""
    nxt = _ORD_NEXT_WORD_RX.match(part, m.end())
    if nxt and nxt.group(1) in _ADDR_NUM_LABEL:
        return ""
    if nxt and _ordinal_name_word(nxt.group(1)):
        return nxt.group(1)
    prev = _ORD_PREV_WORD_RX.search(part[:m.start()])
    if prev and _ordinal_name_word(prev.group(1)):
        return prev.group(1)
    return ""




_SITE_CHAIN_WORDS = frozenset({
    "снт", "днт", "днп", "тсн", "сот", "онт", "гск", "жск", "дск", "тсж", "кп",
    "ооо", "оао", "зао", "пао", "ао", "нао", "ип", "кфх", "муп", "гуп", "фгуп", "нп", "мкп",


    "гку", "гбу", "гау", "фку", "фбу", "мбу", "мку", "мау", "ано", "спк", "тоо",

    "снтсн", "сн"})
_SITE_CHAIN_RX = "|".join(sorted(_SITE_CHAIN_WORDS, key=len, reverse=True))








_NO_SIGN = r"(?:№|n(?=\s*\d))"
_SHORT_SITE_NAME_RX = re.compile(
    r"(?<![а-яa-z0-9-])(?:снт|онт|днт|днп|тсн|массив(?:а|е|у|ом)?|промзон(?:а|ы|е|у|ой))\.?"
    rf"(?:\s*[«\"'„“]?\s*(?:{_SITE_CHAIN_RX})(?![а-яa-z0-9-])\.?)*"
    r"(?:\s*(?P<form>[а-я][а-я-]+?)\.?(?=\s*[«\"'„“]))?"
    rf"(?:\s*{_NO_SIGN}\s*(?P<pre>\d{{1,3}}))?"
    r"\s*[«\"'„“]?\s*(?P<name>[а-я]{2,})"
    r"(?:\s*-\s*(?P<tail>\d{1,3})|\s+(?P<tail2>\d{1,3})(?=\s*[»\"'“”])"
    rf"|\s*[»\"'“”]?\s*{_NO_SIGN}\s*(?P<tail3>\d{{1,3}}))?(?![а-яa-z0-9-])")
_SHORT_SITE_NAME_STOP = frozenset({"им", "тер", "уч", "дом", "лит", "кв", "пос", "дер", "ул", "пр", "пер", "наб",
                                   "мкр", "кад", "но", "на", "по", "при", "без", "для", "от", "до", "все",
                                   "вл"}) | _SITE_CHAIN_WORDS


def _site_address_wide_tokens(addr) -> set[str]:
    """Широкий набор слов адреса — только для признака ДРУГОЙ площадки в
    code_text_site_problem (ревью B11 ЗП-4, замечание 2): слова всех частей
    адреса, кроме частей уровня области/края/района/округа/республики и
    индекса (город и населённый пункт остаются), плюс site_address_tokens.
    Лишнее слово здесь ведёт лишь к заведению отдельного объекта с сомнением
    — безопасная сторона; признак ТОЙ ЖЕ площадки по нему не ставится."""
    out = set(site_address_tokens(addr))
    for part in re.split(r"[,;\n]", _addr_norm(addr)):
        if part.strip() and not _ADDR_REGION_PART_RX.search(part):
            out |= _addr_part_tokens(part)
    return out - _ADDR_TYPE_STOP













_HOUSE_NO_RX = re.compile(r"(?<![а-яa-z])(?:д|дом|уч|участок|з/у|вл|владение)\.?\s*№?\s*"
                          r"(" + HOUSE_NO_PATTERN + r")(?!\d|\.\d)", re.I)
_HOUSE_NO_AFTER_STREET_RX = re.compile(
    r"(?<![а-яa-z])(?:ул|улица|наб|набережная|пр|пр-кт|пр-т|пр-д|просп|проспект|пер|переулок|ш|шоссе|пл|площадь|"
    r"б-р|бульвар|проезд|линия|аллея|тупик|туп|дорога|тракт)\.?(?:\s+[^,\d]*?)?\s*,\s*"
    r"(" + HOUSE_NO_PATTERN + r")(?![\d/-]|\.\d)", re.I)
_CADASTRAL_ANY_RX = re.compile(r"(?<!\d)\d{2}:\d{2}:\d{6,7}:\d+(?!\d)")



_BUILDING_NO_RX = re.compile(
    r"(?<![а-яa-z])(?:(?P<k>корпус|корп|к)|(?P<s>строение|стр))\.?\s*№?\s*(?P<no>\d{1,3}[а-я]?)(?![\d/а-я])", re.I)


def site_house_no(addr, nolabel: bool = False) -> str:
    """Номер дома/участка из адреса («5», «260», «12/3», «12а», «15-17»; ведущие
    нули сняты, строчными, тире между цифрами — дефис — parsers/oktmo.
    house_number, одно правило с ОКТМО); пусто — номера в адресе нет.
    nolabel=True (ЗП-5 OBJ-1) — номера с меткой нет,
    тогда номер из части без меток «Ленина 5» (та же часть, что даёт слово
    улицы в site_address_tokens): «Екатеринбург, Ленина 5» и «г. Екатеринбург,
    ул. Ленина, д. 7» — другой дом, а не «та же улица без номера». В адресе
    с меткой улицы/дома запись без метки не берётся («г. Пермь, ул. Ленина,
    Ангар 2» — номера дома нет, ревью ЗП-5)."""
    s = dash_digits(str(addr or ""))
    m = _HOUSE_NO_RX.search(s) or _HOUSE_NO_AFTER_STREET_RX.search(s)
    if m:
        return house_number(m.group(1))
    if nolabel:
        return next((no for _piece, no in _site_parts(s) if no), "")
    return ""


def _site_buildings(addr) -> set[str]:
    """Корпуса и строения при доме адреса: «д. 12, корп. 2» → {«к2»}, «стр. 1» →
    {«с1»}; пусто — не названы."""
    out = set()
    for m in _BUILDING_NO_RX.finditer(str(addr or "")):
        out.add(("к" if m.group("k") else "с") + m.group("no").lower().lstrip("0"))
    return out


BUILDING_ONE_SIDE_DOUBT = ("{what} назван только у одного адреса — проверьте, одна ли это площадка "
                           "(разделить можно вручную, вкладка ОБЪЕКТ)")


def building_named_one_side(addr_a, addr_b) -> str:
    """Корпус/строение при доме, названный только у одного из двух адресов
    («» — такого нет): «д. 12» и «д. 12, корп. 2» → «корпус 2» (CR9-1: слияние
    таких площадок — не молча, а с сомнением)."""
    b_a, b_b = _site_buildings(addr_a), _site_buildings(addr_b)
    if bool(b_a) == bool(b_b):
        return ""
    return ", ".join(("корпус " if b[0] == "к" else "строение ") + b[1:] for b in sorted(b_a or b_b))


def _site_cadastrals(ob) -> set[str]:
    """Кадастровые номера площадки объекта (ЗП-5 OBJ-2): поле cadastral
    (номера в формате; иное непустое значение — как есть) и номера в адресе
    («земельный участок с кадастровым номером 47:07:1039001:211»)."""
    field = str(getattr(ob, "cadastral", "") or "").strip()
    out = set(_CADASTRAL_ANY_RX.findall(field)) or ({field} if field else set())
    return out | set(_CADASTRAL_ANY_RX.findall(str(getattr(ob, "address", "") or "")))











_ADDR_TOWN_LABEL_RX = re.compile(
    r"(?<![а-яa-z0-9-])(?<!тер\.)(?<!тер\.\s)(?:г\.\s*п|р\.\s*п|п\.\s*г\.\s*т|г|гор|город|гп|пгт|рп|п|пос|"
    r"поселок|д|дер|деревня|с|село|ст-ца|станица|х|хутор)(?![а-яa-z0-9/-])\.?\s*")
_ADDR_TOWN_NAME_WORD_RX = re.compile(r"[а-я][а-я-]*[а-я]|[а-я]")
_FEDERAL_CITIES = frozenset({"москва", "санкт-петербург", "санкт петербург", "петербург", "севастополь",
                             "спб"})
_TOWN_NAME_STOP_PREFIX = ("муниципальн", "внутригородск", "федеральн", "городск", "сельск", "поселени")





_ADDR_REGION_WORDS = frozenset({
    "обл", "область", "области", "край", "края", "р-н", "р-на", "м.р-н", "м.р-на", "район", "района",
    "округ", "округа", "ао", "мо", "респ", "республика", "республики"})
_ADDR_REGION_ADJ_RX = re.compile(r"[а-я-]{2,}(?:ого|его|ой|ей|ий|ый|ая|яя)")
_TOWN_WORD_STRIP = ".«»\"'"



_TOWN_IM_RX = re.compile(r"(?<![а-яa-z])им\.\s*(?=[а-я])")


def _town_part(part: str) -> str:
    """Часть адреса для поиска населённого пункта: «им.» → «имени»."""
    return _TOWN_IM_RX.sub("имени ", part)


def site_settlements(addr) -> set[str]:
    """Названия населённых пунктов адреса с меткой («мурино», «кировск»;
    ё → е, строчными); город федерального значения и пункт без метки
    («Екатеринбург», «Муринское городское поселение») не входят. Район,
    область, край за названием без запятой («г. Мурино Всеволожского
    района») и название улицы перед меткой («г. Мурино Заводская ул.») в
    название не входят (ревью ЗП-5). «им.» читается как «имени» («г.п. им.
    Свердлова» = «гп. имени Свердлова»); название короче 3 букв пунктом не
    считается (перекрёстная проверка ЗП-5)."""
    out = set()
    for part in re.split(r"[,;\n]", _addr_norm(addr)):
        part = _town_part(part)
        for m in _ADDR_TOWN_LABEL_RX.finditer(part):
            before = part[:m.start()]
            if before.strip() and not (_ADDR_REGION_PART_RX.search(before)
                                       and not _ADDR_STREET_LABEL_RX.search(before)
                                       and not _ADDR_HOUSE_LABEL_RX.search(before)):
                continue
            toks = list(re.finditer(r"\S+", part[m.end():]))
            words, stop = [], None
            old_ok = m.group(0).strip(" .") in _TOWN_ST_LABELS
            for k, w in enumerate(toks):
                word = w.group(0).strip(_TOWN_WORD_STRIP)
                if k == 0 and old_ok and word == "ст" and w.group(0).endswith(".") and len(toks) > 1:
                    words.append(word)
                    continue
                if not _ADDR_TOWN_NAME_WORD_RX.fullmatch(word) or word in _ADDR_HIGH_WORDS \
                        or word in _ADDR_REGION_WORDS or _ADDR_STREET_LABEL_RX.fullmatch(word) \
                        or word in _ADDR_HOUSE_WORDS:
                    stop = k
                    break
                words.append(word)
                if w.group(0).endswith("."):
                    break
            stop_word = toks[stop].group(0).strip(_TOWN_WORD_STRIP) if stop is not None else ""
            if stop_word in _ADDR_REGION_WORDS:
                while len(words) > 1 and _ADDR_REGION_ADJ_RX.fullmatch(words[-1]):
                    words.pop()
            elif stop is not None and len(words) > 1 and _ADDR_STREET_LABEL_RX.fullmatch(stop_word):
                nxt = toks[stop + 1].group(0).strip(_TOWN_WORD_STRIP) if stop + 1 < len(toks) else ""
                if not (_ADDR_TOWN_NAME_WORD_RX.fullmatch(nxt) and nxt not in _ADDR_HIGH_WORDS
                        and nxt not in _ADDR_HOUSE_WORDS):
                    words.pop()
            name = " ".join(words[:3])
            if len(name) < 3 or name in _FEDERAL_CITIES or "петербург" in name \
                    or name.startswith(_TOWN_NAME_STOP_PREFIX):
                continue
            out.add(name)
    return out


def _towns_meet(a: set[str], b: set[str]) -> bool:
    """Есть ли у двух наборов названий населённых пунктов общий пункт: то же
    название либо слова одного — начало слов другого («мурино» и «мурино
    всеволожского» — один пункт; «нижний новгород» и «нижний тагил» — нет).
    «имени» в начале названия не сравнивается («пос. Тельмана» и «пос. им.
    Тельмана» — один пункт).

    Город федерального значения общим пунктом не служит, если у ОБЕИХ сторон
    назван пункт внутри него, и эти пункты не сходятся: {колпино,
    санкт-петербург} и {петергоф, санкт-петербург} — разные пункты; пункт
    внутри города есть лишь у одной стороны — правило прежнее (OBJUI6-3)."""
    inner_a, inner_b = set(a) - _FEDERAL_NAMES, set(b) - _FEDERAL_NAMES
    if inner_a and inner_b:
        a, b = inner_a, inner_b
    for x in a:
        for y in b:
            xs, ys = x.split(), y.split()
            if len(xs) > 1 and xs[0] == "имени":
                xs = xs[1:]
            if len(ys) > 1 and ys[0] == "имени":
                ys = ys[1:]


            if len(xs) > 1 and xs[0] in _OLD_TOWN_WORDS:
                xs = ["стар"] + xs[1:]
            if len(ys) > 1 and ys[0] in _OLD_TOWN_WORDS:
                ys = ["стар"] + ys[1:]
            n = min(len(xs), len(ys))
            if n and xs[:n] == ys[:n]:
                return True
    return False


_FEDERAL_CANON = {"москва": "москва", "санкт-петербург": "санкт-петербург", "санкт петербург": "санкт-петербург",
                  "петербург": "санкт-петербург", "спб": "санкт-петербург", "севастополь": "севастополь"}
_FEDERAL_NAMES = frozenset(_FEDERAL_CANON.values())
_FEDERAL_PART_RX = re.compile(
    r"\s*(?:(?:г|гор|город)(?![а-я-])\.?\s*)?(санкт[\s-]петербург|петербург|спб|москва|севастополь)(?![а-я-])")


def _federal_towns(addr) -> set[str]:
    """Город федерального значения в начале части адреса («Москва», «г.
    Санкт-Петербург 13-я линия»): только для сравнения с городом записи без
    метки (_nolabel_towns)."""
    out = set()
    for part in re.split(r"[,;\n]", _addr_norm(addr)):
        m = _FEDERAL_PART_RX.match(part)
        if m:
            out.add(_FEDERAL_CANON[re.sub(r"\s+", " ", m.group(1))])
    return out



_SUBJECT_PART_RX = re.compile(r"(?<![а-яa-z])(?:обл|област[ьи]|кра[йяюе]|респ|республик[аиеу])(?![а-яa-z])")


def _town_runs(addr) -> tuple[list[str], str, list[str]]:
    """(span, fed, pre) для _town_span: pre — части-кандидаты ПЕРЕД последней
    частью уровня региона (последняя непустая группа частей между частями
    уровня региона): «Тольятти, Самарская обл., ул. …» → pre [«тольятти»],
    «423600, Елабуга, Республика Татарстан, …» → [«елабуга»]."""
    span: list[str] = []
    pre: list[str] = []
    fed = ""
    for part in (p.strip() for p in re.split(r"[,;\n]", _addr_norm(addr))):
        if not part:
            continue
        if _street_level_piece(part).strip() or _nolabel_street_piece(part)[0]:
            break
        if _addr_high_part(part):
            if span:
                pre = span



            keep = fed and not _SUBJECT_PART_RX.search(part) \
                and part.strip(" .") not in ("россия", "рф", "российская федерация")
            span, fed = [], (fed if keep else "")
            continue
        fm = _FEDERAL_PART_RX.match(part)
        if fm and not part[fm.end():].strip(" ."):
            if span:
                pre = span
            span, fed = [], _FEDERAL_CANON[re.sub(r"\s+", " ", fm.group(1))]
            continue
        span.append(part)
    return span, fed, pre


def _town_span(addr) -> tuple[list[str], str]:
    """Части адреса, где может стоять населённый пункт без метки: после
    ПОСЛЕДНЕЙ части уровня региона (индекс, область, край, район, округ,
    республика, страна, город федерального значения) и до первой части уровня
    улицы/дома (с меткой или без: «Ленина 5»); плюс город федерального
    значения, если он — последняя часть уровня региона перед ними.

    Независимая проверка ЗП-6 (OBJUI6-2): часть ДО субъекта РФ — описание
    объекта («Производственная база, Самарская обл., Тольятти, …»), не город;
    OBJUI6-3: «Санкт-Петербург, Колпино, Заводская 5» — Колпино внутри города
    федерального значения. Город ДО субъекта при пустом span («Тольятти,
    Самарская обл., …») — _town_name_parts (ревью ЗП-7)."""
    span, fed, _pre = _town_runs(addr)
    return span, fed





_SITE_DESC_WORD_RX = re.compile(
    r"баз[аыеу]|[а-я]*завод(?:а|у|ом|е|ы|ов)?|[а-я]*комбинат[а-я]*|[а-я]*фабрик[а-я]*|предприяти[а-я]*|"
    r"производств[а-я]*|цех[а-я]*|склад[а-я]*|площадк[а-я]*|комплекс[а-я]*|объект[а-я]*|станци[а-я]*|"
    r"котельн[а-я]*|полигон[а-я]*|карьер[а-я]*|терминал[а-я]*|депо|ферм[аыеу]?|хозяйств[а-я]*|"
    r"мастерск[а-я]*|здани[а-я]*|сооружени[а-я]*|строительств[а-я]*|реконструкци[а-я]*|территори[а-я]*|"
    r"участ[а-я]*|месторождени[а-я]*|элеватор[а-я]*|магазин[а-я]*|офис[а-я]*|гараж[а-я]*|"
    r"ооо|оао|зао|пао|ао|нао|ип|муп|гуп|фгуп|мкп|мбу|гбу|фгбу|кфх|тсж|снт|днт|тсн")


def _town_name_part(part: str) -> str:
    """Название населённого пункта из части без метки (_town_from_part), но
    не описание площадки и не наименование (_SITE_DESC_WORD_RX, кавычки)."""
    if re.search(r"[«»\"“”„]", part):
        return ""
    if any(_SITE_DESC_WORD_RX.fullmatch(w.strip(_TOWN_WORD_STRIP)) for w in part.split()):
        return ""
    return _town_from_part(part)


def _town_name_parts(addr) -> tuple[str, set[str]]:
    """(город без метки, кандидаты) по частям _town_runs:
    * span из одной части — город из неё, как раньше (но не описание
      площадки: «Тверская обл., Производственная база, ул. …» — города нет);
    * span пуст, а перед субъектом РФ одна часть-название («Тольятти,
      Самарская обл., ул. …», «423600, Елабуга, Республика Татарстан, …») —
      город (ревью ЗП-7: без него пары разных городов с той же улицей и домом
      сливались; на 6d8e203 — «другой населённый пункт»);
    * частей больше одной — города нет, кандидаты — части-названия
      (_town_name_part): пункт назван, но не узнан («Молочный комбинат, Ржев,
      ул. …» → {ржев}; «Ромашка, Елабуга, Республика Татарстан, …» →
      {ромашка, елабуга}). Город федерального значения в кандидаты не идёт."""
    span, _fed, pre = _town_runs(addr)
    if len(span) == 1:
        return _town_name_part(span[0]), set()
    if span:
        return "", {n for n in map(_town_name_part, span) if n} - _FEDERAL_NAMES
    if len(pre) == 1:
        return _town_name_part(pre[0]), set()
    return "", {n for n in map(_town_name_part, pre) if n} - _FEDERAL_NAMES


def _nolabel_towns(addr) -> set[str]:
    """Город адреса, у которого улица записана без метки (ревью ЗП-5, к
    OBJ-1): часть ниже региона из 1–3 слов-названий перед улицей
    («Екатеринбург, Ленина 5» → «екатеринбург»; «Москва, Тверская 5» →
    «москва»). Без такой записи — пусто: общий случай не меняется. Нужен,
    чтобы «Пермь, Ленина 5» и «Екатеринбург, Ленина 5» не стали одной
    площадкой по «ленина» и дому 5.

    Независимая проверка ЗП-6: часть-описание до субъекта РФ городом не
    считается, частей-названий перед улицей больше одной — пункт не угадывается
    (_town_span, OBJUI6-2); у города федерального значения следующая часть —
    пункт внутри него: «Санкт-Петербург, Колпино, Заводская 5» → {колпино,
    санкт-петербург} (OBJUI6-3: прежде — только санкт-петербург, и запись
    сходилась с любым пунктом города)."""
    if not any(no for _piece, no in _site_parts(addr)):
        return set()
    _span, fed = _town_span(addr)
    out = {fed} if fed else set()
    name, _unsure = _town_name_parts(addr)
    if name:
        out.add(name)
    return out




_MUNI_PART_WORDS = frozenset({"мо", "мр", "го", "сп", "м.о", "г.о", "с/п", "г/п", "с.п", "г.п", "вн.тер.г"})


def _town_from_part(part: str) -> str:
    """Название населённого пункта из части адреса без распознанной метки
    пункта: 1–3 слова-названия («пермь», «тольятти» из «Тольятти г.», «нижний
    новгород»; город федерального значения — каноническим именем). Часть с
    номером, муниципальное образование, слово помещения/сооружения/метки —
    «» (не угадываем)."""
    raw = [w.strip(_TOWN_WORD_STRIP) for w in _town_part(part).split()]
    if any(w in _MUNI_PART_WORDS or w.startswith(_TOWN_NAME_STOP_PREFIX) for w in raw):
        return ""
    words = [w for w in raw if w and w not in _ADDR_HIGH_PREFIX]
    if not 1 <= len(words) <= 3 or not all(_ADDR_TOWN_NAME_WORD_RX.fullmatch(w) for w in words):
        return ""
    name = " ".join(words)
    if name in _FEDERAL_CANON:
        return _FEDERAL_CANON[name]
    if len(name) < 3 or any(w != "имени" and (w in _ADDR_STOP or w in _ADDR_TYPE_STOP or w in _NOLABEL_NOT_STREET)
                            for w in words):
        return ""
    return name


def _first_town(addr) -> set[str]:
    """Город адреса, у которого населённый пункт без метки, а улица — с меткой
    (независимая проверка ЗП-5, OBJUI-1): первая часть ниже региона и города
    федерального значения из 1–3 слов-названий («Пермский край, Пермь, ул.
    Ленина» → «пермь»; «Самарская обл., Тольятти г., …» → «тольятти»). Первой
    идёт улица/дом или муниципальное образование — пусто. Только для признака
    ДРУГОЙ площадки и для проверки города записи без метки.

    Независимая проверка ЗП-6 (OBJUI6-2): кандидат — только часть между
    последней частью уровня региона (в том числе город федерального значения)
    и первой частью уровня улицы (_town_span); часть-описание ДО субъекта РФ
    («Производственная база, Самарская обл., Тольятти, …») городом не
    считается. Частей между регионом и улицей не ровно одна («Молочный
    комбинат, Ржев, ул. Речная», «Тверская обл., Производственная база, Ржев,
    …», «Склад, Пермь, ул. Ленина») — пункт не угадывается (кандидаты —
    _unsure_towns).

    Ревью ЗП-7: частей между регионом и улицей нет, а перед субъектом РФ одна
    часть-название — она город («Тольятти, Самарская обл., ул. Заводская» →
    {тольятти}; «423600, Елабуга, Республика Татарстан, …» → {елабуга}).
    Описание площадки и наименование (_town_name_part) городом не служат."""
    name, _unsure = _town_name_parts(addr)
    return {name} if name and name not in _FEDERAL_NAMES else set()


def _unsure_towns(addr) -> set[str]:
    """Пункт назван, но не узнан (ревью ЗП-7): кандидаты-названия из
    нескольких частей без метки перед улицей («Молочный комбинат, Ржев, ул.
    Речная» → {ржев}; «Ромашка, Елабуга, Республика Татарстан, …» → {ромашка,
    елабуга}). Только для same_site_problem: ни один кандидат не сходится с
    пунктом другой стороны — «не узнан» (общая улица и дом не признак)."""
    return _town_name_parts(addr)[1]


def _site_towns(addr) -> set[str]:
    """Населённые пункты адреса для сравнения площадок: с меткой
    (site_settlements) и город записи без метки, не нашлось — первая
    часть-город без метки (_first_town); плюс город федерального значения
    («Санкт-Петербург, Колпино, ул. …» → {колпино, санкт-петербург})."""
    return (site_settlements(addr) | _nolabel_towns(addr) or _first_town(addr)) | _federal_towns(addr)






_REGION_SUBJECT_LABELS = frozenset({"обл", "область", "области", "край", "края", "крае",
                                    "респ", "республика", "республики", "республике"})
_REGION_STEM_RX = re.compile(r"(?:ск(?:ая|ой|ий|ого|ое|ую|ом)|цк(?:ая|ой|ий|ого|ое)|ая|ой|ий|ый|ого|его|ей|яя|"
                             r"ия|ии|ию)$")
_FEDERAL_SHOW = {"москва": "Москва", "санкт-петербург": "Санкт-Петербург", "севастополь": "Севастополь"}


def _site_regions(addr) -> dict[str, str]:
    """Субъекты РФ адреса: {ключ: как назван в адресе}. «Ленинградская обл.»,
    «Ленинградской области» → «ленинград»; «Пермский край», «Пермского края» →
    «перм»; «Республика Татарстан» → «татарстан»; город федерального значения —
    «=санкт-петербург». Метка без названия рядом — не субъект.

    Независимая проверка ЗП-6 (OBJUI6-5): метка субъекта в названии улицы —
    после метки улицы («ул. Советской Республики», «проспект Башкирской
    Республики», «ул. Московской области») или сразу перед меткой, которая
    закрывает название («Уральской области ул.»), — не субъект; регион и улица
    в одной части без запятой («Тюменская обл. г. Тюмень ул. Республики») —
    регион остаётся."""
    out = {f"={fed}": _FEDERAL_SHOW.get(fed, fed) for fed in _federal_towns(addr)}
    for part in re.split(r"[,;\n]", _addr_norm(addr)):
        wms = list(re.finditer(r"[а-я][а-я-]*[а-я]", part))
        words = [w.group(0) for w in wms]
        streets = list(_ADDR_STREET_LABEL_RX.finditer(part))
        for i, lab in enumerate(words):
            if lab not in _REGION_SUBJECT_LABELS:
                continue
            if _region_word_in_street(part, wms[i], streets):
                continue
            prev = words[i - 1] if i else ""
            nxt = words[i + 1] if i + 1 < len(words) else ""
            dot = "." if lab in ("обл", "респ") else ""
            if prev and prev not in _REGION_SUBJECT_LABELS and _ADDR_REGION_ADJ_RX.fullmatch(prev):
                name, show = prev, f"{prev.capitalize()} {lab}{dot}"
            elif nxt and nxt not in _REGION_SUBJECT_LABELS \
                    and (lab.startswith("респ") or _ADDR_REGION_ADJ_RX.fullmatch(nxt)):
                name, show = nxt, f"{lab.capitalize()}{dot} {nxt.capitalize()}"
            else:
                continue
            key = _REGION_STEM_RX.sub("", name)
            if len(key) >= 3:
                out.setdefault(key, show)
    return out


def _region_word_in_street(part: str, w: "re.Match", streets: list) -> bool:
    """Метка субъекта w стоит в названии улицы (_site_regions, OBJUI6-5):
    после метки улицы в той же части («ул. Советской Республики») либо сразу
    перед меткой улицы, за которой названия нет («Уральской области ул.», «…
    области ул. 5»)."""
    if any(s.end() <= w.start() for s in streets):
        return True
    nxt = next((s for s in streets if s.start() >= w.end()), None)
    if nxt is None or part[w.end():nxt.start()].strip(" .«»\"'"):
        return False
    after = part[nxt.end():].lstrip(" .«»\"'")
    return not re.match(r"[а-я]", after)


def _town_named_in_street(towns: set[str], addr) -> bool:
    """Название пункта одного адреса — среди слов уровня улицы/микрорайона
    другого («г. Сходня» и «г. Химки, мкр. Сходня»): не признак другого пункта
    (перекрёстная проверка ЗП-5)."""
    toks = site_address_tokens(addr)
    return any((sig := _sig_tokens(t)) and sig <= toks for t in towns)











_REAL_ADDR_RX = re.compile(
    r"(?<![а-яa-z])(?:ул\.|улиц|просп|наб\.|набережн|шоссе|пер\.|переул|бульв|г\.|пос\.|д\.|"
    r"обл\.|област|кра[йяю](?![а-яa-z])|р-н|[а-я]+(?:ск|цк)(?:ий|ого|ом|ой)\s+(?:муниципальн\w+\s+)?"
    r"(?:район|округ)|(?:с|п)\.\s*(?-i:[А-ЯЁ])|село(?![а-яa-z])|дер\.|деревн|посел|пгт|массив|уч\.|"
    r"мкр|тер\.|снт(?![а-яa-z])|км\s*\d)|\d\s*-?\s*(?:й\s+)?км(?![а-яa-z])", re.I)







_REAL_ADDR_FIAS_RX = re.compile(
    r"(?<![а-яa-z-])(?:г|ул|наб|пер|ш|пл|пос|дер|д|п|х|рп|туп|(?<![Ии]\s)пр|просп|пр-кт|б-р|мкр|тер|стр|зд|"
    r"корп|влд|лит)\s+(?-i:[А-Я])"
    r"|(?<![а-яa-z-])(?:корп|влд|стр|зд|соор|владени[ея]|строени[ея])\.?\s*№?\s*\d"
    r"|(?<![а-яa-z-])(?:обл|респ|республик[а-я]*|пр-кт|б-р|кв-л|ст-ца|станиц[а-я]*|хутор|аул)(?![а-яa-z])"
    r"|(?<![а-яa-z])г\.\s*о\."
    r"|(?<![а-яa-z-])(?:ул|наб|пер|ш|пл|туп)(?=\s*(?:,|$))"
    r"|(?:^|,)\s*(?:г\.?\s*)?(?:москва|санкт-петербург|санкт петербург|севастополь)\s*(?:,|$)"
    r"|(?:^|,)\s*\d{6}\s*(?:,|$)", re.I)



_STREET_HOUSE_RX = re.compile(
    r"(?:^|,)\s*(?-i:[А-Я])[а-я-]+(?:\s+[а-я-]+)?(?:\s*,\s*|\s+)\d{1,3}(?!\d)"
    r"(?:\s?(?-i:[а-яА-Я])(?![а-я]))?(?:/\d{1,3})?\s*(?:[,;)]|$)", re.I)


def real_site_address(addr) -> bool:
    """Адрес — настоящий адрес площадки (номер дома/участка, улица, населённый
    пункт или район), а не описание места («В водоохранной зоне реки Невы»).

    Одно правило для приёма РНС/ИИ-пересказа (ai/analyzer._real_site_address
    зовёт эту функцию) и признака объекта-фантома (project_phantom_objects):
    адрес с точками («ул. Ленина, д. 7»), адрес ФНС/ФИАС без точек
    («г Екатеринбург, ул Ленина»), сельский адрес и адрес другого региона
    («Пермский р-н, с. Лобаново», «Республика Татарстан, г Казань»), город
    федерального значения, почтовый индекс или «улица, номер» отдельной частью
    адреса. Город без улицы и метки («Новосибирск», «Пермь, промзона») не
    узнаётся — словаря населённых пунктов нет."""
    s = str(addr or "").strip()
    if not s:
        return False
    if site_house_no(s):
        return True
    t = s.replace("ё", "е").replace("Ё", "Е")
    return bool(_REAL_ADDR_RX.search(t) or _REAL_ADDR_FIAS_RX.search(t) or _has_prospect(t)
                or ("," in t and _STREET_HOUSE_RX.search(t)))


_PR_DOT_RX = re.compile(r"(?<![а-яa-z])(?<![Ии]\s)(?<![Ии]\s\s)пр\.", re.I)


def _has_prospect(t: str) -> bool:
    """В записи есть проспект с «пр.» (real_site_address; независимая
    проверка ЗП-9, T9-26): за «пр.» — имя с заглавной буквы, номер или «им.»
    («пр. Мира», «пр. 60-летия Октября», «пр. им. Ленина»), либо перед ним
    прилагательное без запятой («Невский пр.», «Московский пр., д. 10»).
    «пр.» перед строчным словом («Склады пр. назначения») и хвостовое «, пр.»
    («Мастерские, пр.») — «прочее», не проспект; «и пр.» — тоже (H-10). В
    записи без регистра (все буквы строчные или заглавные) имя после «пр.» не
    отличить — проспект, как раньше (кроме хвостового «, пр.»)."""
    cased = bool(re.search(r"[а-я]", t) and re.search(r"[А-Я]", t))
    for m in _PR_DOT_RX.finditer(t):
        if _PR_ADJ_BEFORE_RX.search(t[:m.start()]):
            return True
        after = t[m.end():].lstrip(" «\"'“„")
        if not after or after[:1] in ",;)":
            continue
        if after[:1].isdigit() or _PR_NAME_AFTER_RX.match(after):
            return True
        if not cased or after[:1].isupper():
            return True
    return False


PHANTOM_OBJECT_REASON = ("объект без кода, без кадастра, РНС и адреса с улицей рядом с объектом {code} — "
                         "похоже, заведён из пересказа проектного документа; удалите его или перенесите "
                         "сведения в объект {code} вручную")


def project_phantom_objects(ctx) -> list[dict]:
    """Объекты-фантомы из пересказа проектного документа в УЖЕ сохранённой
    базе (ЗП3-10) — для карточки «Проверки данных» (intake/insight, зона B9) и
    кнопки окна (зона B17). Ничего не меняет: база правится только решением
    пользователя; absorb_unregistered_objects и ОЧИСТКА такие объекты не
    трогают (сравнить им нечем).

    Объект А, ЭКОДОК-15 (регрессия ПЛ-206, ЗП3-2): ИИ-пересказ раздела ООС
    (листы 49–52) завёл рядом с объектом с кодом НВОС объект «Проектируемое
    здание», адрес «В водоохранной зоне реки Невы», затем в него легли
    застройщик проектной стадии и дата 29.06.2023 — второй блок площадки в
    программе ПЭК, заявка НВОС «требуется». Новый приём его больше не заводит,
    но в живой базе он уже есть.

    Признак — только по данным: у объекта пусты код, кадастровый номер и №
    РНС; адрес (и наименование) — без номера дома/участка и без улицы,
    населённого пункта, района (real_site_address); в базе ровно один объект с
    кодом, и код — в формате НВОС; наименование или адрес объекта завёл
    ИИ-пересказ документа (происхождение поля «ai» с названием документа,
    workspace.object_field_origin — запись привязана к значению поля). Объект,
    наименование или адрес которого ввёл пользователь (происхождение «user»,
    вкладка ОБЪЕКТ), фантомом не считается. Стройка без кода с РНС, кадастром
    или адресом с улицей рядом с заводом (Х-72), единственный объект стройки
    без кода (объекты Б и В) — не фантомы.

    Ревью зоны B11 (р1): без положительного признака «завёл ИИ» фантомом
    назывался объект, введённый вручную, — происхождение всех объектов без
    кода хранится под одним ключом «» (workspace._object_key), и второй
    объект, заведённый во вкладке ОБЪЕКТ («Склад ГСМ»), переписывал запись
    первого («Котельная» оставалась без пометки «user»); то же — объект
    другого региона с адресом, которого правило не узнаёт. Происхождение не
    записано (базы до 28.10.2026) или записано для другого значения —
    признака нет: удалить по ошибке настоящий объект хуже, чем оставить
    фантом на проверку человеком.

    → [{"index": номер в ctx.objects, "name", "address", "near_code", "reason",
        "src": документ, из пересказа которого взяты наименование/адрес}]"""
    objs = list(getattr(ctx, "objects", None) or [])
    coded = [o for o in objs if str(getattr(o, "code", "") or "").strip()]
    if len(coded) != 1:
        return []
    code = nvos_normalize(str(coded[0].code or "").strip())
    if not nvos_valid(code):
        return []
    try:
        from ecodoc.core.workspace import object_field_origin
    except Exception:
        return []
    out = []
    for i, o in enumerate(objs):
        if o is None or str(getattr(o, "code", "") or "").strip():
            continue
        if any(str(getattr(o, a, "") or "").strip() for a in ("cadastral", "permit_number")):
            continue
        name = str(getattr(o, "name", "") or "").strip()
        address = str(getattr(o, "address", "") or "").strip()
        if real_site_address(address) or real_site_address(name):
            continue
        try:
            origin = [object_field_origin(ctx, o, a) or {} for a in ("name", "address")]
        except Exception:
            continue
        if any(str(r.get("by") or "") == "user" for r in origin):
            continue
        src = next((str(r.get("src") or "").strip() for r in origin
                    if str(r.get("by") or "") == "ai" and str(r.get("src") or "").strip()), "")
        if not src:
            continue
        out.append({"index": i, "name": name, "address": address, "near_code": code,
                    "reason": PHANTOM_OBJECT_REASON.format(code=code), "src": src})
    return out


def same_site_problem(coded, free, org_name: str = "") -> str:
    """Почему объект без кода нельзя влить в объект с кодом («» — можно).

    Сливаем только при положительном признаке одной площадки: тот же
    кадастровый номер, либо общие значимые слова адреса, либо наименования.
    Разные кадастровые номера — точно разные участки. Нет ни одного
    совпадения (у объекта с кодом нет ни кадастра, ни адреса, ни похожего
    имени) — не угадываем: оба объекта остаются.

    Общее слово улицы — признак лишь при согласном номере дома/участка
    (ЗБ-96, правило analyzer._same_site_sign из ЗА-3): завод «…Речная
    набережная, д. 5» и стройка по РНС на «земельном участке 260» той же
    набережной — другой дом, не та же площадка (сценарий сверки
    ZAKR2\\ЗА-3\\probe2.py R2: «общего слова» хватало, кадастр и № РНС стройки
    молча уходили в объект завода, объект стройки удалялся). Адрес без
    номера («…(строительная площадка)») и «уч. 260» в ином написании —
    та же площадка; общие только числа («д. 260» на другой улице) — не
    признак. Другой номер дома на той же улице не перекрывается и похожим
    наименованием: объединить можно вручную.

    ЗП-5 OBJ-2: кадастровые номера — из поля и из адреса («земельный участок
    с кадастровым номером N», _site_cadastrals); общий номер — та же площадка.

    Независимая проверка ЗП-5 (признак адреса той же площадки сужен — «не
    узнан», как на cb5e228):
    * общие слова адреса — только составные «линия:N / квартал:N /
      микрорайон:N», а названия улиц, СНТ, массивов, промзон у адресов разные
      («5 квартал, ул. Мира» и «5 квартал, ул. Ленина»; «СНТ Луч, линия 5» и
      «СНТ Рассвет, линия 5») — не признак; название лишь у одного адреса
      («13-я линия В.О.» и «13 линия Васильевского острова») — не расхождение;
    * улица хотя бы одного адреса записана без метки («Екатеринбург, Ленина
      5») — признак, только если населённые пункты обоих адресов известны и
      совпадают (_site_towns, _towns_meet): у завода «Московская обл., г.о.
      Подольск, ул. Ленина, д. 5» пункт не определён — стройка в Екатеринбурге
      в завод не уходит.

    Ревью ЗП-6: населённые пункты обоих адресов известны (_site_towns, в том
    числе город федерального значения) и не сходятся, а признака другого
    пункта нет — общая улица и дом не признак, «не узнан»: «пос. Южный» и «г.
    Пермь, мкр. Южный» (название пункта — микрорайон другого адреса снимает
    лишь вывод «другой населённый пункт»); «г. Тула» и «г. Москва» (город
    федерального значения может включать пункт с меткой — «г. Колпино», —
    поэтому не «другой пункт», а «не узнан»)."""
    if _site_cadastrals(coded) & _site_cadastrals(free):
        return ""
    other = other_site_evidence(coded, free)
    if other:
        return other
    addr_c, addr_f = str(getattr(coded, "address", "") or ""), str(getattr(free, "address", "") or "")

    tok_c, tok_f = site_address_tokens(addr_c), site_address_tokens(addr_f)
    common = {t for t in tok_c & tok_f if not t.isdigit()}
    addr = bool(common)
    if addr and site_words_differ(addr_c, addr_f, tok_c, tok_f):



        addr = False
    if addr:
        towns_c, towns_f = _site_towns(addr_c), _site_towns(addr_f)
        if _has_nolabel_street(addr_c) or _has_nolabel_street(addr_f):
            if not (towns_c and towns_f and _towns_meet(towns_c, towns_f)):
                addr = False
        elif towns_c and towns_f and not _towns_meet(towns_c, towns_f):




            addr = False
        if addr and not (towns_c and towns_f):





            mu_c = towns_c or _muni_towns(addr_c)
            mu_f = towns_f or _muni_towns(addr_f)
            if mu_c and mu_f and not _muni_meet(mu_c, mu_f):
                addr = False
        if addr and not (towns_c and towns_f):




            un_c = towns_c or _unsure_towns(addr_c)
            un_f = towns_f or _unsure_towns(addr_f)
            if un_c and un_f and not _towns_meet(un_c, un_f):
                addr = False

    name = (_sig_tokens(getattr(coded, "name", "")) & _sig_tokens(getattr(free, "name", ""))
            - _sig_tokens(org_name))
    if addr or name:
        return ""
    return (f"объект без кода НВОС не узнан как площадка объекта {coded.code} (не совпали "
            "ни кадастр, ни адрес, ни наименование) — поставьте его на учёт отдельно "
            "или объедините вручную (вкладка ОБЪЕКТ)")




_MUNI_TOWN_RX = re.compile(
    r"(?<![а-яa-z0-9-])(?:г\.\s*о(?:\.|(?![а-яё]))|го(?![а-яa-z])|г/о|городск(?:ой|ого)\s+округ(?:а)?(?![а-я]))\s*"
    r"(?:(?:город|гор|г)(?![а-я])\.?\s*)?"
    r"(?P<a>[а-я][а-я-]*[а-я])"
    r"|(?<![а-яa-z0-9-])(?P<b>[а-я][а-я-]*[а-я])\s+городск(?:ой|ого)\s+округ")
_MUNI_STEM_RX = re.compile(r"(?:ский|цкий|ского|ской|ском|ий|ый|ой|ая|ое|о|а|ь|ы|и|е)$")


def _muni_towns(addr) -> set[str]:
    """Название города городского округа (только для сравнения пунктов в
    same_site_problem, OBJUI6-4; населённым пунктом округ не считается —
    site_settlements и _town_from_part его не берут)."""
    out = set()
    for m in _MUNI_TOWN_RX.finditer(_addr_norm(addr)):
        name = m.group("a") or m.group("b")
        if name and name not in _ADDR_HIGH_WORDS and name not in _ADDR_REGION_WORDS \
                and not name.startswith(_TOWN_NAME_STOP_PREFIX) and len(name) >= 3:
            out.add(name)
    return out


def _muni_meet(a: set[str], b: set[str]) -> bool:
    """Город городского округа сходится с пунктом другой стороны: основы
    первого слова названия совпадают началом («подольск» и «подольск»,
    «пермский» и «пермь», «одинцовский» и «одинцово»)."""
    def stems(names):
        out = set()
        for n in names:
            ws = n.split()
            w = ws[1] if len(ws) > 1 and ws[0] == "имени" else ws[0]
            out.add(_MUNI_STEM_RX.sub("", w))
        return out
    return any(len(x) >= 3 and len(y) >= 3 and (x.startswith(y) or y.startswith(x))
               for x in stems(a) for y in stems(b))


def _named_tokens(tokens: set[str]) -> set[str]:
    """Признаки-названия адреса: не число и не составной «линия:N»."""
    return {t for t in tokens if not t.isdigit() and ":" not in t}




_AREA_LABEL_RX = re.compile(
    r"(?<![а-яa-z0-9-])(?:снт|онт|днт|днп|тсн|" + _AREA_CASE_LABELS + r")(?![а-яa-z0-9-])\.?")


def _area_tokens(addr) -> set[str]:
    """Признаки-названия массивов, промзон, СНТ/ДНТ адреса: слова куска от
    метки до следующей метки улицы, линии или дома/участка («промзона юг ул.
    заводская» → {юг}; цепочка меток «ТСН СНТ «Ива»» → {ива})."""
    out: set[str] = set()
    for piece in site_address_parts(addr):
        for m in _AREA_LABEL_RX.finditer(piece):
            end = len(piece)
            for rx in (_ADDR_STREET_LABEL_RX, _ADDR_HOUSE_LABEL_RX, _ADDR_NUM_LABEL_RX):
                for n in rx.finditer(piece, m.end()):
                    if rx is _ADDR_STREET_LABEL_RX and _AREA_LABEL_RX.fullmatch(n.group(0).strip()):
                        continue
                    if not n.group(0).strip():
                        continue
                    end = min(end, n.start())
                    break
            out |= _addr_part_tokens(piece[m.start():end])
    return _named_tokens(out - _ADDR_TYPE_STOP)


def _area_names_differ(addr_c, addr_f, tok_c: set[str], tok_f: set[str], common: set[str]) -> bool:
    """Расхождение площадок внутри общего массива/промзоны/СНТ (независимая
    проверка ЗП-7): общий признак — название массива, промзоны или СНТ, а
    остальные признаки-названия уровня улицы/СНТ есть у ОБОИХ адресов и
    разные («массив «Мга», СНТ «Ива»» и «массив «Мга», СНТ «Дуб»»; «промзона
    «Юг», ул. Заводская» и «…, ул. Складская»), либо номера линии/квартала
    разные («ДНТ «Ель», линия 2» и «…, линия 4»); общая улица у разных СНТ и
    промзон («СНТ «Ива», ул. Центральная» и «СНТ «Дуб», ул. Центральная») —
    тоже. Название лишь у одного адреса — не расхождение. Длина слова не
    важна: «массив «Заречье»» — то же правило."""
    area_c, area_f = _area_tokens(addr_c) & tok_c, _area_tokens(addr_f) & tok_f
    common_area = _named_tokens(common) & (area_c | area_f)
    rest_c, rest_f = _named_tokens(tok_c) - common, _named_tokens(tok_f) - common
    if rest_c and rest_f and (common_area or (rest_c & area_c and rest_f & area_f)):
        return True
    if common_area:
        labs_c = {t.split(":")[0] for t in tok_c - common if ":" in t}
        labs_f = {t.split(":")[0] for t in tok_f - common if ":" in t}
        if labs_c & labs_f:
            return True
    return False





_STREET_KIND = {"ул": "ул", "улица": "ул", "пр": "пр", "пр-кт": "пр", "пр-т": "пр", "пркт": "пр", "просп": "пр",
                "проспект": "пр", "наб": "наб", "набережная": "наб", "пер": "пер", "переулок": "пер", "ш": "ш",
                "шоссе": "ш", "б-р": "б-р", "бульв": "б-р", "бульвар": "б-р", "пл": "пл", "площадь": "пл",
                "проезд": "проезд", "пр-д": "проезд", "аллея": "аллея", "тупик": "тупик", "туп": "тупик",
                "дорога": "дорога", "тракт": "тракт"}


def _street_segments(addr) -> list[tuple[str, str]]:
    """(вид улицы, кусок с названием) для каждой улицы адреса (метка вида —
    _STREET_KIND): кусок части адреса уровня улицы до метки дома/участка после
    метки улицы («ул. заводская д. 1» → «ул. заводская»)."""
    out = []
    for piece in site_address_parts(addr):
        for m in _ADDR_STREET_LABEL_RX.finditer(piece):
            kind = _STREET_KIND.get(m.group(0).strip(" .").rstrip("."))
            if not kind:
                continue
            end = len(piece)
            house = _ADDR_HOUSE_LABEL_RX.search(piece, m.end())
            if house:
                end = house.start()
            out.append((kind, piece[:end]))
    return out


def _street_names_differ(addr_c, addr_f) -> bool:
    """Улицы двух адресов — заведомо разные при общем слове (независимая
    проверка ЗП-9, INT9-2): у обоих в куске улицы есть признаки-названия и у
    каждого есть слово, которого нет у другого («Маршала Жукова» / «Маршала
    Конева», «Большая Садовая» / «Малая Садовая», «1-я Садовая» / «2-я
    Садовая»), либо названы улицы разного вида («ул. Садовая» / «пер.
    Садовая», E:intake:1). Название шире лишь у одной стороны («ул. Маршала
    Жукова» / «ул. Жукова») — не расхождение. Названия массивов, СНТ, промзон
    сравнивает _area_names_differ."""
    seg_c, seg_f = _street_segments(addr_c), _street_segments(addr_f)
    if not (seg_c and seg_f):
        return False
    kinds_c, kinds_f = {k for k, _s in seg_c}, {k for k, _s in seg_f}
    if not kinds_c & kinds_f:
        return True
    area = _area_tokens(addr_c) | _area_tokens(addr_f)

    def names(segs) -> set[str]:
        out: set[str] = set()
        for _k, s in segs:
            out |= _addr_part_tokens(s)
        return _named_tokens(out - _ADDR_TYPE_STOP) - area
    n_c, n_f = names(seg_c), names(seg_f)
    return bool(n_c - n_f and n_f - n_c)


def site_words_differ(addr_a, addr_b, tok_a: set[str] | None = None, tok_b: set[str] | None = None) -> bool:
    """Общие слова двух адресов уровня улицы есть, но площадки заведомо разные
    (False — общих слов нет либо расхождения нет; решает вызывающий). Одно
    правило для слияния площадок (same_site_problem) и замены адреса объекта
    с кодом адресом РНС (ai/analyzer._merge_unregistered_object, _same_site_sign;
    ревью ЗП-10 — там признаком было любое общее слово, и «ул. 1-я Садовая» /
    «ул. 2-я Садовая» давали «ту же площадку»):

    * номер линии/квартала/микрорайона общий, а названия рядом у обоих разные
      (название лишь у одного — «13-я линия В.О.» / «13 линия Васильевского
      острова» — не расхождение);
    * общее название массива/промзоны/СНТ при разных СНТ, улицах или номерах
      линии внутри него, общая улица разных СНТ/промзон (_area_names_differ,
      независимая проверка ЗП-7);
    * общее слово названия улицы при разных других словах («Маршала Жукова» /
      «Маршала Конева»), разных порядковых номерах («1-я Садовая» / «2-я
      Садовая») или разном виде улицы («ул. Садовая» / «пер. Садовая») —
      _street_names_differ (INT9-2);
    * корпуса/строения при доме у обоих адресов разные («д. 12 корп. 2» / «д.
      12 корп. 3», CR9-1); корпус лишь у одного — не расхождение (сомнение —
      building_named_one_side)."""
    tok_a = site_address_tokens(addr_a) if tok_a is None else tok_a
    tok_b = site_address_tokens(addr_b) if tok_b is None else tok_b
    common = {t for t in tok_a & tok_b if not t.isdigit()}
    if not common:
        return False
    if all(":" in t for t in common) and _named_tokens(tok_a) != _named_tokens(tok_b) \
            and _site_named(addr_a, tok_a) and _site_named(addr_b, tok_b):
        return True
    if _area_names_differ(addr_a, addr_b, tok_a, tok_b, common):
        return True
    if _street_names_differ(addr_a, addr_b):
        return True
    b_a, b_b = _site_buildings(addr_a), _site_buildings(addr_b)
    return bool(b_a and b_b and b_a != b_b)


def _site_named(addr, tokens: set[str]) -> bool:
    """У адреса есть название уровня улицы, кроме номера линии/квартала/
    микрорайона: признак-название (_named_tokens) либо элемент с меткой улицы,
    СНТ, массива, промзоны («СНТ Луч» — название короче 4 букв в признаки не
    идёт). «13-я линия В.О., д. 6» — названия нет."""
    if _named_tokens(tokens):
        return True
    for piece in site_address_parts(addr):
        for m in _ADDR_STREET_LABEL_RX.finditer(piece):
            if m.group(0).rstrip(". ") not in _ADDR_NUM_LABEL:
                return True
    return False


def _has_nolabel_street(addr) -> bool:
    """Улица адреса записана без метки («Екатеринбург, Ленина 5»)."""
    return any(no for _piece, no in _site_parts(addr))


def _show_names(names) -> str:
    return ", ".join(re.sub(r"(^|[\s-])([а-я])", lambda m: m.group(1) + m.group(2).upper(),
                            re.sub(r"^ст\s", "ст. ", n))
                     for n in sorted(names))


def other_site_evidence(coded, free) -> str:
    """Положительный признак ДРУГОЙ площадки («» — такого признака нет): разные
    кадастровые номера либо общее слово улицы при разных номерах дома/участка.
    «Нечем сравнить» и «ничего общего» сюда не относятся — это не признак
    (их называет same_site_problem: «не узнан»). Тот же кадастровый номер
    главнее адреса.

    ЗП-5 (независимая проверка ЗП-4): кадастровые номера — из поля и из
    адреса (OBJ-2: «земельный участок с кадастровым номером N» у обоих, номера
    разные — другой участок); у обоих адресов назван населённый пункт с
    меткой, и названия разные — другой населённый пункт, в том числе при той
    же улице и том же номере дома (OBJ-3: «г. Мурино, ул. Заводская» и «г.
    Кировск, ул. Заводская»; «мурино» и «мурино всеволожского» — один пункт,
    _towns_meet); номер дома записи без метки («Ленина 5») тоже сравнивается
    (OBJ-1), а её город без метки — с городом другого адреса (_nolabel_towns:
    «Пермь, Ленина 5» и «Екатеринбург, Ленина 5» — другой населённый пункт).

    Независимая проверка ЗП-5 (OBJUI-1, F:INT-4): разные субъекты РФ
    (область/край/республика с названием, город федерального значения —
    _site_regions) — другой регион; населённый пункт без метки («Пермский край,
    Пермь, ул. Ленина», «Тольятти г.») — первой частью ниже региона
    (_first_town), только для этого признака. Название пункта одного адреса
    среди слов улицы/микрорайона другого («г. Сходня» и «г. Химки, мкр.
    Сходня») признаком другого пункта не служит."""
    cads_c, cads_f = _site_cadastrals(coded), _site_cadastrals(free)
    code = str(getattr(coded, "code", "") or "").strip()
    if cads_c and cads_f:
        if cads_c & cads_f:
            return ""
        return (f"объект без кода НВОС — другой участок (кадастр {', '.join(sorted(cads_f))}, у объекта "
                f"{code} — {', '.join(sorted(cads_c))}); поставьте его на учёт отдельно или объедините вручную")
    addr_c, addr_f = str(getattr(coded, "address", "") or ""), str(getattr(free, "address", "") or "")
    towns_c, towns_f = site_settlements(addr_c), site_settlements(addr_f)


    nl_c, nl_f = _nolabel_towns(addr_c), _nolabel_towns(addr_f)
    if nl_c or nl_f:
        towns_c = towns_c | nl_c | _federal_towns(addr_c)
        towns_f = towns_f | nl_f | _federal_towns(addr_f)

    def other_town(tc: set[str], tf: set[str]) -> str:
        if not (tc and tf) or _towns_meet(tc, tf) \
                or _town_named_in_street(tc, addr_f) or _town_named_in_street(tf, addr_c):
            return ""
        if tc - _FEDERAL_NAMES and tf - _FEDERAL_NAMES:

            tc, tf = tc - _FEDERAL_NAMES, tf - _FEDERAL_NAMES
        return (f"объект без кода НВОС — другой населённый пункт ({_show_names(tf)}, у объекта {code} — "
                f"{_show_names(tc)}); поставьте его на учёт отдельно или объедините вручную (вкладка ОБЪЕКТ)")
    why = other_town(towns_c, towns_f)
    if why:
        return why
    reg_c, reg_f = _site_regions(addr_c), _site_regions(addr_f)
    if reg_c and reg_f and not set(reg_c) & set(reg_f):
        return (f"объект без кода НВОС — другой регион ({', '.join(reg_f[k] for k in sorted(reg_f))}, у объекта "
                f"{code} — {', '.join(reg_c[k] for k in sorted(reg_c))}); поставьте его на учёт отдельно или "
                "объедините вручную (вкладка ОБЪЕКТ)")
    first_c = towns_c or _first_town(addr_c)
    first_f = towns_f or _first_town(addr_f)
    if (first_c, first_f) != (towns_c, towns_f):
        why = other_town(first_c, first_f)
        if why:
            return why
    if any(not t.isdigit() for t in site_address_tokens(addr_c) & site_address_tokens(addr_f)):
        no_c, no_f = site_house_no(addr_c, nolabel=True), site_house_no(addr_f, nolabel=True)
        if no_c and no_f and no_c != no_f:
            return (f"объект без кода НВОС — другой дом/участок (в адресе № {no_f}, у объекта "
                    f"{code} — № {no_c}); поставьте его на учёт отдельно или объедините "
                    "вручную (вкладка ОБЪЕКТ)")
    return ""


def unregistered_record_target(objects, name: str = "", address: str = "", cadastral: str = "",
                               permit_number: str = "", org_name: str = "") -> tuple:
    """В какой объект базы идёт запись об объекте БЕЗ кода НВОС (РНС, его
    ИИ-пересказ, свидетельство, проект): (объект, «») либо (None, причина) —
    завести объект без кода; причина непуста, когда рядом объект с кодом
    другой площадки (сомнение в отчёт приёма).

    ЗБ-96, второй заход (ревью 13.11.2026): analyzer._merge_unregistered_object
    брал «первый объект с кодом» — и ИИ-пересказ РНС, и сам парсер РНС при
    повторном приёме клали кадастр, № РНС, даты и застройщика стройки в объект
    завода, хотя рядом уже стоял объект без кода с тем же кадастром; слияние
    затем видело «тот же кадастр» и удаляло объект стройки. Порядок выбора:

    1) свой объект записи — тот же кадастровый номер или № РНС; сначала среди
       объектов без кода;
    2) объект без кода уже есть — запись о площадке до учёта идёт в него
       (второго объекта без кода не заводим: замки и происхождение полей ведутся
       на один такой объект); в объект с кодом — лишь когда запись заведомо не
       об объекте без кода (other_site_evidence) и узнаётся как площадка
       объекта с кодом (проект реконструкции завода рядом со стройкой);
    3) объектов без кода нет — первый объект с кодом, как раньше (объект А:
       код из письма + заглушка адреса, затем РНС; завод с РНС на
       реконструкцию), но не при положительном признаке ДРУГОЙ площадки
       (завод «…Речная набережная, д. 5» и РНС на участок 260): тогда
       объект с кодом той же площадки среди остальных, иначе — новый объект
       без кода и причина. «Не узнан» (другая улица, сравнить нечем) признаком
       другой площадки не считается — как раньше: пустые поля объекта с кодом
       дополняются, расхождение адреса видно."""
    from types import SimpleNamespace
    objs = list(objects or [])
    free = [o for o in objs if not str(getattr(o, "code", "") or "").strip()]
    coded = [o for o in objs if str(getattr(o, "code", "") or "").strip()]
    cad = str(cadastral or "").strip()
    cad = cad if _CADASTRAL_ANY_RX.fullmatch(cad) else ""
    permit = str(permit_number or "").strip()

    rec_cads = ({cad} if cad else set()) | set(_CADASTRAL_ANY_RX.findall(str(address or "")))
    for o in free + coded:
        if (rec_cads and rec_cads & _site_cadastrals(o)) \
                or (permit and str(getattr(o, "permit_number", "") or "").strip() == permit):
            return o, ""
    probe = SimpleNamespace(code="", name=str(name or "").strip(), address=str(address or "").strip(),
                            cadastral=cad)
    if free:
        if coded and other_site_evidence(free[0], probe):
            for o in coded:
                if not same_site_problem(o, probe, org_name):
                    return o, ""
        return free[0], ""
    if not coded:
        return None, ""
    why = other_site_evidence(coded[0], probe)
    if not why:
        return coded[0], ""
    for o in coded[1:]:
        if not same_site_problem(o, probe, org_name):
            return o, ""
    return None, why


def code_site_problem(free, code: str, name: str = "", address: str = "",
                      cadastral: str = "", org_name: str = "") -> str:
    """Почему код НВОС из записи документа (ИИ-пересказ отчёта ПЭК, выписка)
    нельзя отдать объекту без кода, заведённому по РНС («» — можно).

    ЗБ-96 (сценарий сверки ZAKR2\\ЗА-3\\probe2.py R1): сначала РНС (объект без
    кода: участок 260, кадастр, № РНС), затем запись с кодом завода и адресом
    «…Речная набережная, д. 5» — объект РНС получал код завода без
    проверки (analyzer._merge_objects). Правило — то же, что у выписки
    (nvos_extract._guard_unregistered) и у слияния (same_site_problem):
    сравнимые сведения есть у обеих сторон (адреса либо кадастровые номера)
    и положительного признака одной площадки нет — код заводится отдельным
    объектом, объект РНС остаётся, сомнение видно. Сравнить нечем (запись —
    один код, либо у объекта без кода нет ни адреса, ни кадастра) — как
    раньше: объект РНС получает код (объект А: код из выписки/отчёта)."""
    cad = str(cadastral or "").strip()
    cad = cad if _CADASTRAL_ANY_RX.fullmatch(cad) else ""
    addr = str(address or "").strip()
    free_addr = str(getattr(free, "address", "") or "").strip()
    from types import SimpleNamespace
    probe = SimpleNamespace(code=code, name=str(name or "").strip(), address=addr, cadastral=cad)

    if not ((addr and free_addr) or (_site_cadastrals(probe) and _site_cadastrals(free))):
        return ""
    return same_site_problem(probe, free, org_name)


def code_text_site_problem(free, code: str, text: str, window: int = 600) -> str:
    """Почему код НВОС, найденный в ТЕКСТЕ документа (parsers/extractor — код
    регулярным выражением, без записи об объекте), нельзя отдать объекту без
    кода, заведённому по РНС («» — можно).

    Смотрим только текст рядом с кодом (±window знаков): там документ
    называет участок объекта. Признак ТОЙ ЖЕ площадки — кадастровый номер
    объекта без кода либо его улица с тем же номером дома/участка
    (объект А, «передача документации.jpg»: «…Речная наб., земельный
    участок 260, кадастровый номер: <кадастр участка> … <код НВОС>»).
    Признак ДРУГОЙ площадки — рядом с кодом иной кадастровый номер или та же
    улица с другим номером дома («Речная набережная, д. 5» у завода при
    стройке на участке 260): тогда код заводится отдельным объектом, объект
    РНС остаётся (ЗБ-96: в приёме код из текста отчёта завода ложился на
    объект РНС раньше любой проверки). Нет ни того, ни другого (в документе
    один код) — сравнить нечем, как раньше: объект РНС получает код.
    Улица ищется по слову адреса как есть (именительный падеж адресной
    строки); косвенные падежи связного текста признаком не считаются.

    Ревью B11 (ЗП-4, замечание 2): здесь «нечем сравнить» = «код уходит
    объекту РНС», поэтому признак ДРУГОЙ площадки ищется по широкому набору
    слов адреса (_site_address_wide_tokens: улица, город, посёлок — без
    области/района), а признак ТОЙ ЖЕ — только по словам уровня улицы
    (site_address_tokens, Х-235): «Пермский край, г. Пермь ул. Ленина, з/у 7»
    при «…г. Пермь, ул. Ленина, д. 5» рядом с кодом — другой дом, как на
    e202d6a."""
    code = str(code or "").strip()
    raw = str(text or "")
    if not code or code not in raw:
        return ""
    free_addr = str(getattr(free, "address", "") or "")

    free_cads = set(_CADASTRAL_ANY_RX.findall(str(getattr(free, "cadastral", "") or ""))) \
        | set(_CADASTRAL_ANY_RX.findall(free_addr))
    free_no = site_house_no(free_addr, nolabel=True)
    streets = {t for t in site_address_tokens(free_addr) if not t.isdigit()}
    wide = streets | {t for t in _site_address_wide_tokens(free_addr) if not t.isdigit()}
    other_cad = other_no = ""
    start = 0
    while True:
        i = raw.find(code, start)
        if i < 0:
            break
        start = i + len(code)
        chunk = re.sub(r"\s+", " ", raw[max(0, i - window):i + len(code) + window])
        cads = set(_CADASTRAL_ANY_RX.findall(chunk))
        if free_cads and cads:
            if free_cads & cads:
                return ""
            other_cad = other_cad or sorted(cads)[0]
        if not (free_no and wide):
            continue
        low = chunk.lower().replace("ё", "е")
        for m in re.finditer(r"[а-яa-z]{4,}", low):
            if m.group(0) not in wide:
                continue
            no = site_house_no(low[m.end():m.end() + 80])
            if no == free_no:
                if m.group(0) in streets:
                    return ""
                continue
            if no:
                other_no = other_no or no
    label = str(getattr(free, "name", "") or getattr(free, "cadastral", "") or "—")[:70]
    if other_cad:
        return (f"рядом с кодом {code} в документе кадастровый номер {other_cad}, у объекта без кода "
                f"«{label}» — {', '.join(sorted(free_cads))}: другой участок — объект {code} заведён "
                "отдельно; объедините вручную (вкладка ОБЪЕКТ), если это одна площадка")
    if other_no:
        return (f"рядом с кодом {code} в документе адрес с домом/участком № {other_no}, у объекта "
                f"без кода «{label}» — № {free_no}: другой дом — объект {code} заведён отдельно; "
                "объедините вручную (вкладка ОБЪЕКТ), если это одна площадка")
    return ""


def clean_objects(ctx) -> list[dict]:
    """Убрать из объектов всё, что не код НВОС. Возвращает удалённые.
    Объект без кода (по РНС) при наличии объекта с кодом сливается в него."""
    removed = []
    keep = []
    for ob in ctx.objects:
        if is_unregistered_object(ob):
            keep.append(ob)
            continue
        prob = object_problem(ob.code)
        if prob:
            removed.append({"label": f"{ob.code} {ob.name or ''}"[:70], "reason": prob})
            continue
        ob.code = nvos_normalize(ob.code)
        keep.append(ob)
    ctx.objects = keep

    for m in absorb_unregistered_objects(ctx):
        if m.get("kept"):
            continue
        rec = {"label": m["label"], "merged_into": m["into"],
               "reason": f"сведения перенесены в объект {m['into']}"
               + (f" ({', '.join(m['fields'])})" if m["fields"] else " (дубль)")
               + (f"; {m['doubt']}" if m.get("doubt") else "")}
        if m.get("doubt"):
            rec["doubt"] = m["doubt"]
        removed.append(rec)
    return removed





_RE_LIC = re.compile(
    r"(л\s?\d{3}|\(\d{2}\)|№\s?\d|\d{2,3}[-\s]\d{4,}|стоу|сто\b|от\s+\d{2}\.\d{2}\.\d{4}|"
    r"\d{3}\s?\d{5}|/\d{5,})", re.I)


def license_problem(text: str) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return f"«{s}» — просто число, не реквизит лицензии (похоже на " \
               f"значение из соседней графы таблицы)"
    if s.lower() in ("не указано", "нет", "-", "—"):
        return ""
    if not _RE_LIC.search(s) and not re.search(r"\d{4,}", s):
        return f"«{s[:30]}» не похоже на номер лицензии (нет номера/даты) — " \
               f"возможно, это наименование контрагента"
    return ""


def act_plausibility_problem(act) -> str:
    """Сходятся ли масса и объём акта.

    В базе ИП (заказчик проверки на объектах): 0,002 т при 2 м³ (плотность 0,001 т/м³) и 6 602 т при
    352 224 м³ — так не бывает ни у одного отхода: при распознавании таблицы
    перепутаны графы «т» и «м³» либо единицы. Диапазон 0,05–8 т/м³ покрывает
    всё от плёнки до металла."""
    try:
        m, v = float(act.mass or 0), float(act.volume_m3 or 0)
    except (TypeError, ValueError):
        return ""
    if m > 0 and v > 0:
        rho = m / v
        if rho < 0.05 or rho > 8:
            return (f"масса и объём не сходятся (плотность {rho:.3f} т/м³) — "
                    f"проверьте по документу, не перепутаны ли т и м³")
    if m > 5000:

        from ecodoc.core import num
        return (f"масса {num.sig(m, 6, comma=False)} т за один акт неправдоподобна — "
                f"проверьте единицы (кг? м³?)")
    return ""


def clean_act_licenses(ctx) -> list[dict]:
    """Очистить заведомо мусорные графы лицензий (число, имя). Возвращает правки."""
    fixed = []
    for i, a in enumerate(ctx.waste_acts):
        for attr in ("license", "carrier_license"):
            val = getattr(a, attr, "")
            prob = license_problem(val)
            if prob and (re.fullmatch(r"\d+(\.\d+)?", str(val).strip())
                         or str(val).strip().lower() == str(a.carrier or "").strip().lower()):
                fixed.append({"index": i, "field": attr, "was": val, "reason": prob})
                setattr(a, attr, "")
    return fixed






_PASSPORT_SRC = re.compile(
    r"паспорт|п\.?\s?о\.?\s?о\.?|протокол|прот\.|кха|биотест|био_|оос|пноолр|"
    r"инвентаризац|состав отход|класс опасности", re.I)
_NOT_PASSPORT_SRC = re.compile(
    r"расч[её]т.{0,20}плат|деклараци|жалоб|1028|журнал|отч[её]т 1028|"
    r"справк|акт|договор|счет|счёт|платеж|2-тп|2тп", re.I)


def passport_source_ok(src: str) -> bool:
    """Годится ли документ-источник для паспорта (по имени файла)."""
    s = str(src or "")
    if _NOT_PASSPORT_SRC.search(s) and not _PASSPORT_SRC.search(s):
        return False
    if _PASSPORT_SRC.search(s):
        return True

    return bool(re.search(r"\.(jpe?g|png|tiff?)\b", s, re.I))


def check_passports(ctx) -> list[dict]:
    """Сверка паспортов: источник, каталог ФККО, наименование/класс, акты."""
    from ecodoc.core import fkko
    from ecodoc.core.waste_agg import norm_fkko
    act_codes = {norm_fkko(a.fkko_code) for a in ctx.waste_acts}
    flow_codes = {norm_fkko(w.fkko_code) for w in ctx.wastes}
    out = []
    seen: dict = {}
    for i, p in enumerate((ctx.extra or {}).get("waste_passports") or []):
        if not isinstance(p, dict):
            continue
        code = norm_fkko(p.get("fkko"))
        src = str(p.get("_src") or "")
        chk = fkko.check(code, str(p.get("name") or "")) if code else None
        comps = [c for c in (p.get("components") or []) if isinstance(c, dict)]
        problems = []
        src_ok = passport_source_ok(src)
        if not src_ok:
            problems.append("источник не паспорт/протокол/ООС/ПНООЛР — данные "
                            "могли попасть из чужого документа")
        if not code:
            problems.append("нет кода ФККО")
        elif chk and not chk.ok:
            problems.append(chk.problem)
        if chk and chk.ok and chk.verified:
            if chk.name_mismatch:
                problems.append(f"наименование расходится с каталогом: «{chk.name[:50]}»")
            try:
                ours = int(p.get("hazard_class") or 0)
            except (TypeError, ValueError):
                ours = 0
            if ours and chk.hazard and ours != chk.hazard:
                problems.append(f"класс {ours}, а по каталогу {chk.hazard}")
        if not comps:
            problems.append("нет компонентного состава")
        if code and code in seen:
            problems.append(f"дубль паспорта по ФККО (строка {seen[code] + 1})")
        else:
            seen[code] = i
        in_acts = code in act_codes or code in flow_codes
        out.append({"index": i, "fkko": code, "fkko_fmt": fkko.fmt(code) if code else "",
                    "name": p.get("name") or "", "hazard_class": p.get("hazard_class") or "",
                    "components": len(comps), "src": src, "src_ok": src_ok,
                    "in_catalog": bool(chk and chk.verified),
                    "catalog_name": (chk.name if chk else "") or "",
                    "name_ok": not (chk and chk.name_mismatch),
                    "class_ok": not any("класс" in x and "каталогу" in x for x in problems),
                    "in_acts": in_acts, "problems": problems})
    return out


def clean_passports(ctx, drop_bad_source: bool = True, drop_dupes: bool = True) -> list[dict]:
    """Убрать паспорта из чужих документов и дубли. Возвращает удалённые."""
    from ecodoc.core.waste_agg import norm_fkko
    items = [p for p in ((ctx.extra or {}).get("waste_passports") or []) if isinstance(p, dict)]
    removed, keep, by_code = [], [], {}
    for p in items:
        src = str(p.get("_src") or "")
        code = norm_fkko(p.get("fkko"))
        comps = [c for c in (p.get("components") or []) if isinstance(c, dict)]
        if drop_bad_source and not passport_source_ok(src):
            removed.append({"label": f"{code} {p.get('name') or ''}"[:60],
                            "reason": f"источник «{src[:40]}» — не паспорт/протокол/ООС/ПНООЛР"})
            continue
        if drop_dupes and code and code in by_code:
            prev = by_code[code]
            if len(comps) > len(prev.get("components") or []):
                keep[keep.index(prev)] = p
                by_code[code] = p
                removed.append({"label": f"{code} {prev.get('name') or ''}"[:60],
                                "reason": "дубль паспорта (оставлен с составом)"})
            else:
                removed.append({"label": f"{code} {p.get('name') or ''}"[:60],
                                "reason": "дубль паспорта по ФККО"})
            continue
        keep.append(p)
        if code:
            by_code[code] = p
    ctx.extra["waste_passports"] = keep
    return removed







_ADDR_TAIL_RX = re.compile(
    r"[\s,;]*(?:(?<![а-яa-z])(?:e-?mail|е-?та[йи]|е-?mail|e-?та[йи]|email|эл\.?\s*почт\w*|"
    r"тел\.?(?![а-яё])|телефон\w*|факс|инн|кпп|огрн(?:ип)?|окпо|октмо|оквэд|бик|"
    r"р/с|p/c|р/сч\w*|к/с|к/сч\w*|расч\.?\s*/?\s*сч\w*|www\.|https?://)|[\w.\-]+@[\w.\-]+)"
    r"(?:\W.*|$)", re.I | re.S)
_LAT2CYR = str.maketrans({"A": "А", "B": "В", "C": "С", "E": "Е", "H": "Н", "K": "К",
                          "M": "М", "O": "О", "P": "Р", "T": "Т", "X": "Х", "Y": "У",
                          "a": "а", "c": "с", "e": "е", "o": "о", "p": "р", "x": "х",
                          "y": "у", "k": "к", "m": "м", "t": "т", "h": "н"})


def cut_address_tail(address) -> str:
    """ЭКО.DOC."""
    s = re.sub(r"\s+", " ", str(address or "")).strip()
    if not s:
        return ""
    m = _ADDR_TAIL_RX.search(s)
    if m and m.start() > 0:
        s = s[:m.start()]
    return s.strip(" ,;:—-")


def fix_address_latin(address) -> str:
    """Латинские двойники в литерах/помещениях/корпусах адреса → кириллица:
    «литера A», «помещ. 18-H», «корп. B» → «литера А», «помещ. 18-Н», «корп. В».
    Слова целиком на латинице (названия улиц на латинице не бывают в
    реквизитах РФ, но имя ящика в e-mail — уже отрезано) не трогаются, если в
    них больше трёх букв."""
    s = str(address or "")
    if not s or not re.search(r"[A-Za-z]", s):
        return s

    def repl(m):
        tok = m.group(0)


        if _ROMAN_RX.fullmatch(tok) and (len(tok) >= 2 or tok in "IVX"):
            return tok
        if _ROOM_BEFORE_RX.search(s[:m.start()]):
            return tok
        return tok.translate(_LAT2CYR) if len(re.sub(r"[^A-Za-z]", "", tok)) <= 3 else tok

    s = re.sub(r"(?<![A-Za-z@./])[A-Za-z]{1,3}(?![A-Za-z@./])", repl, s)
    return s


_ROMAN_RX = re.compile(r"[IVXLC]+")

_ROOM_BEFORE_RX = re.compile(r"(?:пом|помещ|помещение|ком|комн|комната|эт|этаж)\.?\s*$", re.I)


def clean_org_address(address) -> str:
    return fix_address_latin(cut_address_tail(address))






_OKPO_RX = re.compile(r"ОКПО\W{0,6}(\d{8}|\d{10})(?!\d)", re.I)




_INN_LABEL = (r"(?:(?:ИНН|HHH|AHH|ИHH)(?:\s*/\s*КПП)?"
              r"(?:\s+(?:покупателя|продавца|заказчика|исполнителя|подрядчика|поставщика|"
              r"плательщика|получателя|организации|предприятия|налогоплательщика|юр\.?\s*лица|"
              r"юридического\s+лица))?|идентификационный\s+номер\s+налогоплательщика)")



_INN_RX = re.compile(_INN_LABEL + r"\W{0,6}(\d(?:[\d \xa0]{8,14})\d)(?!\d)", re.I)


def _inn_digits(s: str) -> str:
    d = re.sub(r"\D", "", str(s or ""))
    return d if len(d) in (10, 12) else ""


OKPO_WINDOW = 400


def column_streams(text: str) -> list[str]:
    """ЭКО.DOC."""
    t = str(text or "")
    if "\t" not in t:
        return [t]
    cols: dict[int, list[str]] = {}
    loose: list[str] = []

    def flush(block: list[str]) -> None:
        anchors = [i for i, line in enumerate(block) if "\t" in line]
        if not anchors:
            cols.setdefault(0, []).extend(block)
            return
        cols.setdefault(0, []).extend(block[:anchors[0]])
        for n, i in enumerate(anchors):
            parts = block[i].split("\t")
            for j, part in enumerate(parts):
                cols.setdefault(j, []).append(part)
            last = n + 1 == len(anchors)
            tail = block[i + 1:anchors[n + 1]] if not last else block[i + 1:]
            if last:
                k = max((j for j, part in enumerate(parts) if part.strip()), default=0)
                cols.setdefault(k, []).extend(tail)
            else:
                loose.extend(tail)

    block: list[str] = []
    for line in t.split("\n"):
        line = line.rstrip("\r")
        if not line.strip():
            if block:
                flush(block)
            block = []
            continue
        block.append(line)
    if block:
        flush(block)
    streams = ["\n".join(cols[k]) for k in sorted(cols)]
    if loose:
        streams.append("\n".join(loose))
    return streams


def _flat_text(text: str) -> str:
    """Сплошной текст без табуляций (запасной вариант, когда по потокам
    колонок реквизит остался без ИНН рядом): ячейки — построчно."""
    return str(text or "").replace("\t", "\n")


def _okpo_in_stream(t: str, own: str, window: int) -> list[tuple[str, int, str]]:
    """Для каждого ОКПО потока: (код, расстояние до нашего ИНН или -1,
    ближайший чужой ИНН, если он ближе нашего)."""
    out = []
    own_pos = _own_inn_positions(t, own)
    others = [(m.start(), _inn_digits(m.group(1))) for m in _INN_RX.finditer(t)
              if _inn_digits(m.group(1)) and _inn_digits(m.group(1)) != own]
    for m in _OKPO_RX.finditer(t):
        d_own = min((abs(m.start() - p) for p in own_pos), default=-1)
        near_other = ""
        for p, other in others:
            d = abs(m.start() - p)
            if d <= window and (d_own < 0 or d < d_own):
                near_other = other
                break
        out.append((m.group(1), d_own, near_other))
    return out


def okpo_near_inn(text: str, inn: str, window: int = OKPO_WINDOW) -> str:
    """ОКПО из текста документа, стоящий в пределах ±window знаков от НАШЕГО
    ИНН (inn) в той же колонке/блоке стороны и не ближе к чужому ИНН; пусто —
    если такого нет (ОКПО в документе есть, но рядом чужой ИНН или ИНН вовсе
    нет — не берём)."""
    own = re.sub(r"\D", "", str(inn or ""))
    if not text or not own:
        return ""
    for stream in column_streams(text):
        for code, d_own, near_other in _okpo_in_stream(stream, own, window):
            if not _okpo_fits_inn(code, own):
                continue
            if 0 <= d_own <= window and not near_other:
                return code
    return ""


def _okpo_fits_inn(okpo: str, inn: str) -> bool:
    """ОКПО юрлица — 8 знаков (ИНН 10), ОКПО ИП — 10 знаков (ИНН 12):
    восьмизначный 12345678 не может быть ОКПО ИП (ИНН из 12 цифр)."""
    code, own = re.sub(r"\D", "", str(okpo or "")), re.sub(r"\D", "", str(inn or ""))
    if len(own) == 12:
        return len(code) == 10
    if len(own) == 10:
        return len(code) == 8
    return len(code) in (8, 10)


def _own_inn_positions(t: str, own: str) -> list[int]:
    """ЭКО.DOC."""
    pos = [m.start() for m in re.finditer(re.escape(own), t)]
    pos += [m.start() for m in _INN_RX.finditer(t) if _inn_digits(m.group(1)) == own]
    return sorted(set(pos))


def okpo_problem(text: str, okpo: str, inn: str, window: int = OKPO_WINDOW) -> str:
    """Почему ОКПО из этого документа нельзя принять («» — можно): в той же
    колонке/блоке стороны (±window знаков) должен стоять наш ИНН, и никакой
    чужой ИНН не ближе; если ближайший ИНН — чужой, так и сказано."""
    code = re.sub(r"\D", "", str(okpo or ""))
    if not code:
        return ""
    own = re.sub(r"\D", "", str(inn or ""))
    if not own:
        return "ОКПО принимается только из документа, где рядом ИНН организации, а ИНН ещё не задан"
    if not _okpo_fits_inn(code, own):
        return (f"ОКПО {code} ({len(code)} знаков) не той длины для "
                f"{'ИП (10 знаков)' if len(own) == 12 else 'юридического лица (8 знаков)'}")
    found = [(d_own, near_other) for stream in column_streams(text)
             for c, d_own, near_other in _okpo_in_stream(stream, own, window) if c == code]
    if not found:
        return ""
    if any(0 <= d_own <= window and not near_other for d_own, near_other in found):
        return ""
    near = next((o for _d, o in found if o), "")
    if near:
        return (f"ОКПО {code} стоит рядом с чужим ИНН {near}, а не с ИНН организации "
                f"{own} — реквизит другой стороны (контрагента)")
    return (f"ОКПО {code} в документе не рядом с ИНН организации {own} — не принят "
            f"(поле остаётся пустым до выписки ЕГРЮЛ/карточки)")


def okpo_codes(text: str) -> list[str]:
    """Все ОКПО, упомянутые в тексте (для кандидатов-сомнений)."""
    return list(dict.fromkeys(m.group(1) for m in _OKPO_RX.finditer(str(text or ""))))


def stale_okpo_reason(org, text: str, src: str = "") -> str:
    """Уже записанный в карточку ОКПО взят из этого документа и по нынешнему
    правилу (рядом со своим ИНН) из него не берётся — причина, по которой
    поле надо очистить; «» — ОКПО не из этого документа или правило
    выполняется. Миграция живых баз, где чужой ОКПО записан до правила
    (объект А: ОКПО заказчика «Альфа» из договора № N в карточке исполнителя
    «Бета», ревью C1 № 11): при повторном приёме документа-источника поле чистится."""
    code = re.sub(r"\D", "", str(getattr(org, "okpo", "") or ""))
    if not code or code not in okpo_codes(text):
        return ""
    prob = okpo_problem(text, code, getattr(org, "inn", ""))
    if not prob:
        return ""
    where = f" ({src})" if src else ""
    return f"ОКПО {code} убран из карточки: в документе-источнике{where} {prob[len(f'ОКПО {code} '):]}"












REQUISITE_ATTRS = ("kpp", "ogrn", "email", "phone")
_REQ_LABEL = {"inn": "ИНН", "kpp": "КПП", "ogrn": "ОГРН", "email": "e-mail", "phone": "телефон"}



_INN_STRICT_RX = re.compile(
    _INN_LABEL + r"[\s:№]{0,6}?(\d{12}(?!\d)|\d{10}(?!\d)|"
    r"\d{3}[ \xa0]\d{3}[ \xa0]\d{3}[ \xa0]\d{3}(?!\d)|\d{3}[ \xa0]\d{3}[ \xa0]\d{4}(?!\d))", re.I)
_REQ_RX = {
    "inn": _INN_STRICT_RX,


    "kpp": re.compile(r"КПП(?:\s+(?:покупателя|продавца|заказчика|исполнителя|подрядчика|поставщика|"
                      r"плательщика|получателя|организации|предприятия))?"
                      r"\W{0,6}(?:\d{10}\s*/\s*)?(\d{9})(?!\d)", re.I),




    "ogrn": re.compile(r"ОГРН(?:ИП)?\W{0,6}(\d{15}(?!\d)|\d{13}(?!\d)|"
                       r"\d{3}[ \xa0]\d{3}[ \xa0]\d{3}[ \xa0]\d{3}[ \xa0]\d{3}(?!\d)|"
                       r"\d{3}[ \xa0]\d{3}[ \xa0]\d{3}[ \xa0]\d{4}(?!\d)|"
                       r"\d(?:[\d \xa0]{11,18})\d)(?!\d)", re.I),
    "email": re.compile(r"([\w.+-]+@[\w-]+\.[\w.-]*\w)"),





    "phone": re.compile(r"(?<![а-яёa-z])(?:тел|телефон|факс|моб)[а-яё]{0,4}\.?\s*[:/]?\s*"
                        r"(?:факс[а-яё]{0,2}\.?\s*[:/]?\s*)?"
                        r"((?:\+7|8)?[ \xa0(]*\d{3}[ \xa0)]*\d[\d \xa0-]{5,9}\d)(?!\d)", re.I),
}





_ROLE_WORDS = (r"заказчик|исполнитель|подрядчик|субподрядчик|генподрядчик|генеральный[ \xa0]подрядчик|"
               r"поставщик|покупатель|продавец|арендодатель|арендатор|принципал|агент|клиент|перевозчик|"
               r"грузоотправитель|грузополучатель|потребитель|региональный[ \xa0]оператор|абонент|"
               r"лицензиат|застройщик|сторона[ \xa0-]?[12]")
_PARTY_MARK_RX = re.compile(r"^[ \t]*(?:" + _ROLE_WORDS + r")(?![а-яё])", re.I | re.M)
_CONTACT_ATTRS = ("email", "phone")


def _req_norm(attr: str, value) -> str:
    """ЭКО.DOC."""
    v = str(value or "").strip()
    if attr in ("inn", "kpp", "ogrn"):
        return re.sub(r"\D", "", v)
    if attr == "phone":
        d = re.sub(r"\D", "", v)
        return d[-10:] if len(d) >= 10 else d
    return v.lower()


def _req_valid(attr: str, raw: str) -> bool:
    d = re.sub(r"\D", "", str(raw or ""))
    if attr == "inn":
        return len(d) in (10, 12)
    if attr == "kpp":
        return len(d) == 9
    if attr == "ogrn":
        return len(d) in (13, 15)
    if attr == "phone":
        return len(d) >= 10
    return "@" in str(raw or "")


def _text_ids(text: str) -> set[str]:
    """Цифры всех ИНН/КПП/ОГРН/ОКПО текста: число с ними совпадающее —
    не телефон, даже если стоит после слова «тел…» (ревью C2 № 1)."""
    t = str(text or "")
    ids = {re.sub(r"\D", "", m.group(1)) for a in ("inn", "kpp", "ogrn") for m in _REQ_RX[a].finditer(t)}
    ids |= {m.group(1) for m in _OKPO_RX.finditer(t)}
    return ids - {""}


def _req_match_ok(attr: str, m: "re.Match", ids: set[str] | None = None) -> bool:
    """Годно ли вхождение регэкспа: длина; 15 цифр ОГРН — только после метки
    «ОГРНИП»; телефон — не ИНН/КПП/ОГРН/ОКПО того же текста."""
    raw = m.group(1).strip()
    if not _req_valid(attr, raw):
        return False
    d = re.sub(r"\D", "", raw)
    if attr == "ogrn" and len(d) == 15 and not m.group(0)[:6].upper().startswith("ОГРНИП"):
        return False
    if attr == "phone" and ids and d in ids:
        return False
    return True


def _req_iter(text: str, attr: str):
    """Годные вхождения реквизита в тексте: (match, значение как в тексте)."""
    t = str(text or "")
    ids = _text_ids(t) if attr == "phone" else None
    for m in _REQ_RX[attr].finditer(t):
        if _req_match_ok(attr, m, ids):
            yield m, m.group(1).strip()


def requisite_values(text: str, attr: str) -> list[str]:
    """Все значения реквизита в тексте в порядке появления, без повторов
    (ИНН/КПП/ОГРН — цифры без пробелов; e-mail и телефон — как написаны,
    повтор узнаётся по нормализованному виду)."""
    out: list[str] = []
    seen: set[str] = set()
    for _m, raw in _req_iter(text, attr):
        val = re.sub(r"\D", "", raw) if attr in ("inn", "kpp", "ogrn") else raw
        norm = _req_norm(attr, val)
        if norm in seen:
            continue
        seen.add(norm)
        out.append(val)
    return out


def foreign_inns(text: str, inn: str) -> list[str]:
    """ИНН других организаций в тексте (все ИНН, кроме нашего)."""
    own = re.sub(r"\D", "", str(inn or ""))
    return [d for d in requisite_values(text, "inn") if d != own]





OWN, FOREIGN, NONE, UNSURE = "own", "foreign", "none", "unsure"


def _req_in_stream(t: str, own: str, attr: str, window: int) -> list[tuple[str, str, str]]:
    """Для каждого вхождения реквизита в потоке колонки: (значение, вердикт,
    чужой ИНН при вердикте foreign/unsure). ИНН в счёт идут только в ±window
    знаков и не за заголовком стороны («Заказчик», «Исполнитель:» в начале
    строки между реквизитом и ИНН). КПП/ОГРН — ближайший ИНН решает (наш при
    равенстве); e-mail/телефон стоят в конце блока стороны, поэтому владелец —
    ближайший ПРЕДШЕСТВУЮЩИЙ ИНН (без предшествующих — ближайший следующий);
    если и наш, и чужой рядом, а ближайший предшествующий — чужой, это
    сомнение (unsure), а не «реквизит другой стороны» (ревью C2 № 5)."""
    out = []
    marks = [(p, own) for p in _own_inn_positions(t, own)] if own else []
    marks += [(m.start(), _inn_digits(m.group(1))) for m in _INN_STRICT_RX.finditer(t)
              if _inn_digits(m.group(1)) and _inn_digits(m.group(1)) != own]
    marks.sort()
    heads = [m.start() for m in _PARTY_MARK_RX.finditer(t)]
    for m, raw in _req_iter(t, attr):
        v = m.start()
        cands = []
        for p, inn in marks:
            d = abs(p - v)
            if d > window:
                continue
            lo, hi = min(v, p), max(v, p)
            if any(lo < h <= hi for h in heads):
                continue
            cands.append((d, p, inn))
        if not cands:
            out.append((raw, NONE, ""))
            continue
        cands.sort()
        ours = [c for c in cands if c[2] == own]
        theirs = [c for c in cands if c[2] != own]
        if not ours:
            out.append((raw, FOREIGN, theirs[0][2]))
            continue
        if not theirs:
            out.append((raw, OWN, ""))
            continue
        if attr not in _CONTACT_ATTRS:
            out.append((raw, OWN, "") if ours[0][0] <= theirs[0][0] else (raw, FOREIGN, theirs[0][2]))
            continue
        before = [c for c in cands if c[1] < v]
        nearest = min(before, key=lambda c: v - c[1]) if before else cands[0]
        out.append((raw, OWN, "") if nearest[2] == own else (raw, UNSURE, nearest[2]))
    return out


def _req_verdicts(text: str, own: str, attr: str, window: int) -> list[tuple[str, str, str]]:
    """Вердикты по всем вхождениям реквизита во всех потоках колонок; значение,
    у которого ни в одном потоке нет ИНН рядом (none), проверяется запасным
    способом — в сплошном тексте без табуляций (ревью C2 № 2): «не рядом»
    выносится только после этого."""
    t = str(text or "")
    streams = column_streams(t)
    out = []
    for s in streams:
        out += _req_in_stream(s, own, attr, window)
    if len(streams) > 1:
        orphan = {_req_norm(attr, raw) for raw, verdict, _o in out if verdict == NONE}
        orphan -= {_req_norm(attr, raw) for raw, verdict, _o in out if verdict != NONE}
        if orphan:
            flat = [x for x in _req_in_stream(_flat_text(t), own, attr, window)
                    if _req_norm(attr, x[0]) in orphan]
            out = [x for x in out if _req_norm(attr, x[0]) not in orphan] + flat
    return out


def requisite_near_inn(text: str, inn: str, attr: str, window: int = OKPO_WINDOW) -> str:
    """Значение реквизита (kpp/ogrn/email/phone) из блока НАШЕГО ИНН: та же
    колонка, ±window знаков, не за заголовком другой стороны и не ближе к
    чужому ИНН (контакты — наш ИНН ближайший предшествующий); пусто — такого
    нет."""
    own = re.sub(r"\D", "", str(inn or ""))
    if not text or not own or attr not in _REQ_RX:
        return ""
    for raw, verdict, _other in _req_verdicts(text, own, attr, window):
        if verdict == OWN:
            return re.sub(r"\D", "", raw) if attr in ("kpp", "ogrn") else raw
    return ""


def requisite_problem(text: str, value, inn: str, attr: str, window: int = OKPO_WINDOW) -> str:
    """Почему значение реквизита из этого документа нельзя принять («» —
    можно или сомнение «на выбор»): в блоке нашего ИНН оно принимается; рядом
    с чужим ИНН — реквизит другой стороны; не рядом ни с каким — не принят."""
    norm = _req_norm(attr, value)
    if not norm or attr not in _REQ_RX:
        return ""
    label = _REQ_LABEL[attr]
    own = re.sub(r"\D", "", str(inn or ""))
    if not own:
        return (f"{label} принимается только из документа, где рядом ИНН организации, "
                f"а ИНН ещё не задан")
    found = [(verdict, other) for raw, verdict, other in _req_verdicts(text, own, attr, window)
             if _req_norm(attr, raw) == norm]
    if not found or any(v in (OWN, UNSURE) for v, _o in found):
        return ""
    near = next((o for v, o in found if v == FOREIGN), "")
    if near:
        return (f"{label} {value} стоит рядом с чужим ИНН {near}, а не с ИНН организации "
                f"{own} — реквизит другой стороны (контрагента)")
    return (f"{label} {value} в документе не рядом с ИНН организации {own} — не принят "
            f"(проверьте и впишите вручную, вкладка ОРГАНИЗАЦИЯ)")


def pick_requisite(text: str, inn: str, attr: str,
                   window: int = OKPO_WINDOW) -> tuple[str, list[tuple[str, str]], list[str]]:
    """Что из документа принять в поле attr и что отклонить:
    (значение, [(отклонённое значение, причина), …], [значения на выбор]).
    Документ одной организации (чужих ИНН нет) — первое значение, отклонённых
    нет. Несколько организаций — значение из блока нашего ИНН; значения из
    чужих блоков и вне блоков — с причиной; второй e-mail/телефон нашего
    блока и сомнительные (наш и чужой ИНН рядом, ближайший предшествующий —
    чужой) — в третьем списке (на выбор, без причины)."""
    values = requisite_values(text, attr)
    if not values:
        return "", [], []
    own = re.sub(r"\D", "", str(inn or ""))
    if not foreign_inns(text, own):
        return values[0], [], []
    chosen = requisite_near_inn(text, own, attr, window) if own else ""
    chosen_norm = _req_norm(attr, chosen)
    rejected, others = [], []
    for v in values:
        if chosen_norm and _req_norm(attr, v) == chosen_norm:
            continue
        why = requisite_problem(text, v, own, attr, window)
        if why:
            rejected.append((v, why))
        else:
            others.append(v)
    return chosen, rejected, others


def stale_requisite_reason(org, text: str, attr: str, src: str = "") -> str:
    """Уже записанный в карточку КПП/ОГРН/e-mail/телефон взят из этого
    документа и по нынешнему правилу (рядом со своим ИНН) из него не берётся —
    причина, по которой поле надо очистить; «» — не из этого документа,
    документ одной организации или правило выполняется. Миграция живых баз
    (объект А: КПП и e-mail заказчика «Альфа» из договора № N в карточке
    исполнителя «Бета») — по образцу stale_okpo_reason."""
    cur = str(getattr(org, attr, "") or "").strip()
    norm = _req_norm(attr, cur)
    if not norm or attr not in _REQ_RX:
        return ""
    if norm not in {_req_norm(attr, v) for v in requisite_values(text, attr)}:
        return ""
    inn = re.sub(r"\D", "", str(getattr(org, "inn", "") or ""))
    if not inn or not foreign_inns(text, inn):
        return ""
    prob = requisite_problem(text, cur, inn, attr)
    if not prob:
        return ""
    label = _REQ_LABEL[attr]
    where = f" ({src})" if src else ""
    head = f"{label} {cur} "
    tail = prob[len(head):] if prob.startswith(head) else prob
    return f"{label} {cur} убран из карточки: в документе-источнике{where} {tail}"

























_ADDR_QUAL = r"(?:\s+(?:организации|предприятия|компании|общества|юридического\s+лица|юл|ип|предпринимателя))?"

_ADDR_NOT = (r"объект|склад|производств|площадк|стройплощадк|строительн|строительств|офис|доставк|отгрузк|"
             r"работ|выполнени|оказани|проведени|размещени|сайт|магазин|филиал|подразделени|обособленн|"
             r"участк|цех|полигон|лаборатори|хранени|эксплуатаци|установк|сервер|веб|www|интернет|в\s+сети|"
             r"нахождения\s+объект|местонахождения\s+объект")



_ADDR_START = (r"(?:\d|(?-i:[А-ЯЁ])|россия|рф|российская|спб|мск|"
               r"(?:г\.?\s*о|г|гор|город|ул|улица|пр|пр-т|пр-кт|просп|проспект|наб|набережная|пер|переулок|"
               r"пос|поселок|посёлок|пгт|рп|д|дер|деревня|с|село|ст|станица|х|хутор|аул|п|обл|область|респ|"
               r"республика|край|р-н|район|тер|территория|мкр|микрорайон|ш|шоссе|б-р|бульвар|пл|площадь|"
               r"кв-л|квартал|пр-д|проезд|линия|аллея|тупик|вн\.?\s*тер)\.?(?:\s|,|$))")
_ADDR_START_RX = re.compile(_ADDR_START, re.I)
_CARD_FIELDS: list[tuple[str, str]] = [
    ("name", r"полное\s+(?:фирменное\s+)?наименование(?:\s+(?:организации|юридического\s+лица|"
             r"предприятия|компании|на\s+русском\s+языке))?"),
    ("short_name", r"(?:сокращ[её]нное|краткое)\s+(?:фирменное\s+)?наименование(?:\s+(?:организации|"
                   r"юридического\s+лица|предприятия|компании|на\s+русском\s+языке))?"),
    ("inn", r"ИНН(?:\s*/\s*КПП)?"), ("kpp", r"КПП"), ("ogrn", r"ОГРН(?:ИП)?"), ("okpo", r"ОКПО"),
    ("oktmo", r"ОКТМО"), ("okved", r"(?:основной\s+)?(?:код\s+)?ОКВЭД(?:\s*2)?"), ("okato", r"ОКАТО"),
    ("okogu", r"ОКОГУ"), ("okfs", r"ОКФС"), ("okopf", r"ОКОПФ"),
    ("address", r"(?:юридический\s+адрес|юр\.?\s*адрес|адрес\s+(?:места\s+нахождения|местонахождения|"
                r"юридического\s+лица|регистрации|\(\s*(?:место\s+нахождения|юридический|юр\.?)\s*\))|"
                r"место\s+нахождения|местонахождение)" + _ADDR_QUAL + r"|"





                r"адрес(?!\s*(?:эл|электрон|для|факт|почт|" + _ADDR_NOT + r"))" + _ADDR_QUAL +
                r"(?=\s*[:：]|\s*$|\s+[-–—]\s|\s+" + _ADDR_START + r")"),
    ("post_address", r"(?:почтовый\s+адрес|фактический\s+адрес|факт\.?\s*адрес|адрес\s+(?:почтовый|фактический|"
                     r"для\s+(?:корреспонденции|почты|писем)|фактического\s+(?:места\s+)?нахождения|"
                     r"осуществления\s+деятельности))" + _ADDR_QUAL),
    ("position", r"должность(?:\s+руководителя)?"),
    ("director", r"генеральный\s+директор|исполнительный\s+директор|директор|"
                 r"руководитель(?:\s+(?:организации|предприятия|юридического\s+лица))?|"
                 r"председатель(?:\s+правления)?|управляющий|глава(?:\s+кфх)?|заведующ\w+|начальник|"
                 r"президент|ф\.?\s?и\.?\s?о\.?\s+руководителя|руководитель\s*\(ф\.?\s?и\.?\s?о\.?\)|"
                 r"индивидуальный\s+предприниматель"),
    ("phone", r"контактный\s+телефон|телефон\w*(?:\s*/\s*факс\w*)?|тел\.?(?:\s*/\s*факс\.?)?"),
    ("email", r"e-?mail|электронная\s+почта|эл\.?\s*почта|адрес\s+электронной\s+почты"),
    ("tax", r"(?:система\s+|применяемая\s+система\s+)?налогообложени[ея]"),
    ("bank", r"банк(?:овские\s+реквизиты)?|наименование\s+банка|расч[её]тный\s+сч[её]т|р/с|р/сч\w*|"
             r"номер\s+сч[её]та|сч[её]т|к/с|к/сч\w*|корр\.?\s*сч[её]т|корреспондентский\s+сч[её]т|бик"),
    ("other", r"действует\s+на\s+основании|основание\s+полномочий|вид\s+деятельности|"
              r"уставн\w+\s+капитал|дата(?:\s+\w+){0,2}|орган\s+регистрации|снилс|паспорт\w*|"
              r"гражданство|окпд|тип\s+организации|организационно-правовая\s+форма|"


              r"адрес\s+[а-яё][а-яё\-]*"),
]


_BARE_ADDR_LABEL_RX = re.compile(r"^\s*адрес" + _ADDR_QUAL + r"\s*[:：]?\s*$", re.I)


_CARD_PHONE_RX = re.compile(r"((?:\+7|8)?[ \xa0(]*\d{3}[ \xa0)]*\d[\d \xa0-]{5,9}\d)(?!\d)")


def _addr_value(value: str) -> str:
    """Значение адреса под меткой: должно начинаться как адрес (индекс, «г.»,
    субъект, «Россия» — _ADDR_START); хвост метки перед двоеточием
    («организации: 197110, …») отбрасывается; иначе пусто — это не адрес."""
    v = str(value or "").strip(" .;")
    if _ADDR_START_RX.match(v):
        return v
    head, sep, tail = v.partition(":")
    tail = tail.strip(" .;")
    if sep and tail and len(head) <= 40 and _ADDR_START_RX.match(tail):
        return tail
    return ""
_CARD_LABEL_ONLY_RX = re.compile(
    r"^\s*(?P<label>" + "|".join(f"(?P<{k}>{rx})" for k, rx in _CARD_FIELDS) + r")\s*[:：]?\s*$",
    re.I)
_CARD_LABEL_VALUE_RX = re.compile(
    r"^\s*(?P<label>" + "|".join(f"(?P<{k}>{rx})" for k, rx in _CARD_FIELDS) + r")"
    r"\s*(?:[:：]|\s[-–—]\s|\s)\s*(?P<value>\S.*?)\s*$", re.I)


_FIO_WORD = r"[А-ЯЁ][А-ЯЁа-яё]+(?:-[А-ЯЁа-яё]+)?"
_FIO_RX = re.compile(
    r"^(?:" + _FIO_WORD + r"(?:\s+" + _FIO_WORD + r"){1,2}"
    r"|" + _FIO_WORD + r"\s+[А-ЯЁ]\.\s?(?:[А-ЯЁ]\.)?"
    r"|[А-ЯЁ]\.\s?(?:[А-ЯЁ]\.\s?)?" + _FIO_WORD + r")$")
_CARD_FIELD_KEYS = [k for k, _rx in _CARD_FIELDS]


def _card_label(line: str):
    """(ключ поля, значение в той же строке | «», текст метки) для строки
    карточки, если она начинается с метки; None — строка значения."""
    m = _CARD_LABEL_ONLY_RX.match(line)
    if m:
        return next(k for k in _CARD_FIELD_KEYS if m.group(k)), "", m.group("label")
    m = _CARD_LABEL_VALUE_RX.match(line)
    if m:
        return next(k for k in _CARD_FIELD_KEYS if m.group(k)), m.group("value").strip(), m.group("label")
    return None


def _card_position(label: str) -> str:
    """Должность из метки карточки: «Генеральный директор» → «Генеральный
    директор», «ГЕНЕРАЛЬНЫЙ ДИРЕКТОР» → то же; метки без должности
    («Руководитель», «ФИО руководителя», «Индивидуальный предприниматель») —
    пусто."""
    s = re.sub(r"\s+", " ", str(label or "")).strip(" :：")
    low = s.lower().replace("ё", "е")
    if not s or low.startswith("руководител") or "ф.и.о" in low or "фио" in low \
            or low.startswith("индивидуальн"):
        return ""
    return s[0].upper() + s[1:].lower()


def card_fields(text: str) -> dict:
    """ЭКО.DOC."""
    t = str(text or "").replace("\xa0", " ").replace("\r", "")
    out: dict = {}
    lines = t.split("\n")
    i, n = 0, len(lines)
    is_ip = False
    addr_explicit = False
    phone_plain = False
    while i < n:
        parsed = _card_label(lines[i])
        if parsed is None:
            i += 1
            continue
        key, value, label = parsed
        i += 1
        if not value:




            limit = 3 if key in ("address", "post_address", "name", "short_name", "bank") else 1
            taken = []
            while i < n and len(taken) < limit:
                nxt = lines[i]
                if not nxt.strip() or _card_label(nxt) is not None:
                    break
                taken.append(nxt.strip())
                i += 1
            value = " ".join(taken).strip()
        value = re.sub(r"\s+", " ", value).strip(" ;")
        if not value:
            continue
        if key in ("inn", "kpp", "ogrn", "okpo", "oktmo", "okved"):
            if key == "inn" and "/" in label.replace(" ", "") and "/" in value:
                a, _s, b = value.partition("/")
                if _req_valid("inn", a) and _req_valid("kpp", b) and not out.get("kpp"):
                    out["kpp"] = re.sub(r"\D", "", b)
                value = a
            digits = re.sub(r"\D", "", value) if key != "okved" else value
            if key == "okved":
                m = re.search(r"\d{2}\.\d{1,2}(?:\.\d{1,2})?", value)
                if m and not out.get("okved"):
                    out["okved"] = m.group(0)
                continue
            ok = (_req_valid(key, digits) if key in ("inn", "kpp", "ogrn")
                  else len(digits) in ((8, 10) if key == "okpo" else (8, 11)))
            if ok and not out.get(key):
                out[key] = digits
                if key == "inn" and len(digits) == 12:
                    is_ip = True
            continue
        if key in ("name", "short_name"):
            if not out.get(key):
                out[key] = value.strip(" .")
                if "предпринимател" in value.lower():
                    is_ip = True
            continue
        if key in ("address", "post_address"):
            addr = _addr_value(value)
            if not addr or not re.search(r"\d", addr):
                continue
            explicit = key == "post_address" or not _BARE_ADDR_LABEL_RX.match(label)
            if not out.get(key) or (key == "address" and explicit and not addr_explicit):
                out[key] = addr
                if key == "address":
                    addr_explicit = explicit
            continue
        if key == "director":
            fio = value.strip(" .")
            if _FIO_RX.match(fio):
                if not out.get("director_name"):
                    out["director_name"] = fio
                pos = _card_position(label)
                if pos and not out.get("director_position"):
                    out["director_position"] = pos
                if label.lower().replace("ё", "е").startswith("индивидуальн"):


                    is_ip = True
                    if not out.get("name"):
                        out["name"] = f"Индивидуальный предприниматель {fio}"
                    if not out.get("short_name"):
                        out["short_name"] = suggest_short_name(out["name"], "0" * 12)
            continue
        if key == "position":
            if not out.get("director_position") and not re.search(r"\d", value):
                out["director_position"] = value[0].upper() + value[1:]
            continue
        if key == "phone":


            m = _CARD_PHONE_RX.search(value)
            num = m.group(1).strip() if m else ""
            if num and _req_valid("phone", num) and not _req_valid("inn", num):
                plain = m.start(1) == 0
                if not out.get("phone") or (plain and not phone_plain):
                    out["phone"] = num
                    phone_plain = plain
            continue
        if key == "email":
            m = _REQ_RX["email"].search(value)
            if m and not out.get("email"):
                out["email"] = m.group(1)
            continue
    if is_ip or len(out.get("inn", "")) == 12 or org_opf_abbr(out.get("name", "")) == "ИП":


        if (out.get("director_position") or "").lower() == "генеральный директор":
            out.pop("director_position", None)
    return out




















_PREAMBLE_ROLE_RX = re.compile(
    r"(?:именуем\w*\s+(?:в\s+дальнейшем|далее)|в\s+дальнейшем\s+именуем\w*|(?:далее|в\s+дальнейшем)\s*[-–—]+)"
    r"\s*[-–—:]?\s*[«\"“”„']?\s*(?P<role>" + _ROLE_WORDS + r")(?![а-яё])", re.I)
_ROLE_LINE_RX = re.compile(r"^[^\w\n]{0,4}(?P<role>" + _ROLE_WORDS + r")\s*[:：]\s*(?P<rest>[^\n]*)$",
                           re.I | re.M)
_REQ_SECTION_RX = re.compile(
    r"адреса,?\s+(?:банковские\s+)?реквизиты|реквизиты\s+и\s+(?:подписи|адреса)|реквизиты\s+сторон|"
    r"подписи\s+и\s+реквизиты|банковские\s+реквизиты\s+сторон|адреса\s+и\s+(?:банковские\s+)?реквизиты",
    re.I)
_PAIR_TOKEN_RX = {
    "inn": re.compile(r"(?<!\d)(?:\d{10}|\d{12})(?!\d)"),
    "kpp": re.compile(r"(?<!\d)\d{9}(?!\d)"),
    "ogrn": re.compile(r"(?<!\d)(?:\d{13}|\d{15})(?!\d)"),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]*\w"),

    "phone": re.compile(r"(?<![\d\-+])(?:\+7|8)[\s(\-]?\d{3}[\s)\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?![\d\-])"),
}
_PAIR_SEP_RX = re.compile(r"^[\s|│¦—–\-_.,;:()\[\]'`*«»\"]*$")
_PAIR_NEAR_LINES = 4
PARTY_OWN, PARTY_FOREIGN, PARTY_UNSURE = "own", "foreign", "unsure"


def _norm_role(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("\xa0", " ")).strip(" :：«»\"'").lower().replace("ё", "е")


def _norm_blob(s: str) -> str:
    """Текст для поиска наименования: без регистра, ё→е, кавычек, тире;
    пробелы схлопнуты."""
    s = str(s or "").lower().replace("ё", "е")
    s = re.sub(r"[«»\"“”„'`]", " ", s)
    s = re.sub(r"[—–\-]+", " ", s)
    return re.sub(r"\s+", " ", s)


def _name_in(segment: str, names) -> bool:
    """Наше наименование в отрывке: у ЮЛ — собственное имя без ОПФ
    (org_name_core, от 4 знаков), у ИП — фамилия целым словом."""
    blob = _norm_blob(segment)
    if not blob.strip():
        return False
    for name in names or ():
        s = str(name or "").strip()
        if not s:
            continue
        low = s.lower().replace("ё", "е")
        if org_opf_abbr(s) == "ИП" or "предпринимател" in low:
            ini = person_initials(s)
            sur = ini.split(" ")[0].lower().replace("ё", "е") if ini else ""
            if len(sur) >= 3 and re.search(r"(?<![а-яa-z])" + re.escape(sur) + r"(?![а-яa-z])", blob):
                return True
            continue
        core = org_name_core(s)
        if len(core) >= 4 and re.search(r"(?<![а-яa-z0-9])" + re.escape(core) + r"(?![а-яa-z0-9])", blob):
            return True
    return False



_PARTY_SEG_CUT_RX = re.compile(r"\n[ \t\r]*\n|сторон[ыа],?\s+(?:и|а)\b", re.I)


def _party_segment(text: str, start: int, prev_end: int) -> str:
    """Описание стороны перед «именуемое в дальнейшем»: от конца предыдущей
    роли, но не дальше 600 знаков и не раньше последней пустой строки / «с
    одной стороны, и» (подпись под приложением на прошлой странице — не
    эта сторона: в договоре ТКО перед преамбулой соглашения об ЭДО стоит
    «Генеральный директор ООО "БЕТА"» из приложения № 2)."""
    seg = text[max(prev_end, start - 600):start]
    cuts = [m.end() for m in _PARTY_SEG_CUT_RX.finditer(seg)]
    return seg[cuts[-1]:] if cuts else seg


def contract_parties(text: str, inn: str = "", names=()) -> dict:
    """Стороны договора: {roles: {роль: {role, inn, by_inn, by_name}},
    own_role, own_inn_found, columns, own_col, inn_lines, section_start}.
    Роли — по преамбуле («именуемое в дальнейшем «Заказчик»»; наш ИНН или
    наименование в отрывке перед ней) и по блоку «реквизиты сторон» (роль в
    начале строки → первый ИНН под ней в той же колонке). Колонки — строки
    блока реквизитов из двух и более ИНН голыми числами (OCR без меток);
    own_col — колонка нашего ИНН (-1 — нет). Своя роль: ровно одна роль с
    нашим ИНН; без ИНН — ровно одна роль с нашим наименованием (тогда это
    только догадка: own_inn_found False)."""
    t = str(text or "")
    own = re.sub(r"\D", "", str(inn or ""))
    roles: dict[str, dict] = {}
    prev_end = 0
    for m in _PREAMBLE_ROLE_RX.finditer(t):
        role = _norm_role(m.group("role"))
        seg = _party_segment(t, m.start(), prev_end)
        prev_end = m.end()
        rec = roles.setdefault(role, {"role": re.sub(r"\s+", " ", m.group("role")).strip(),
                                      "inn": "", "by_inn": 0, "by_name": 0, "mentions": 0})
        rec["mentions"] += 1
        seg_inns = requisite_values(seg, "inn")
        if len(seg_inns) == 1 and not rec["inn"]:
            rec["inn"] = seg_inns[0]
        if own and (own in seg_inns or _own_inn_positions(seg, own)):
            rec["by_inn"] += 1
        if _name_in(seg, names):
            rec["by_name"] += 1
    sec = _REQ_SECTION_RX.search(t)
    section_start = sec.start() if sec else 0
    region = t[section_start:] if sec else t

    for stream in column_streams(region):
        marks = [(m.start(), _norm_role(m.group(0))) for m in _PARTY_MARK_RX.finditer(stream)]
        for k, (pos, role) in enumerate(marks):
            end = marks[k + 1][0] if k + 1 < len(marks) else len(stream)
            chunk = stream[pos:min(end, pos + 700)]
            found = requisite_values(chunk, "inn")
            if not found:
                continue
            rec = roles.setdefault(role, {"role": role.capitalize(), "inn": "", "by_inn": 0,
                                          "by_name": 0, "mentions": 0})
            if not rec["inn"]:
                rec["inn"] = found[0]
            if own and found[0] == own:
                rec["by_inn"] += 1

    lines = region.split("\n")
    columns: list[str] = []
    inn_lines: list[int] = []
    consistent = True
    for j, line in enumerate(lines):
        toks = [m.group(0) for m in _PAIR_TOKEN_RX["inn"].finditer(line)]
        if len(toks) < 2 or not _PAIR_SEP_RX.match(_PAIR_TOKEN_RX["inn"].sub(" ", line)):
            continue
        if not columns:
            columns = toks
        elif toks != columns:
            consistent = False
        inn_lines.append(j)
    if not consistent:
        columns, inn_lines = [], []
    own_col = columns.index(own) if own and own in columns else -1
    own_inn_found = bool(own) and (own_col >= 0 or bool(_own_inn_positions(t, own)))
    by_inn = [r for r, rec in roles.items() if rec["by_inn"] or (own and rec["inn"] == own)]
    own_role = by_inn[0] if len(by_inn) == 1 else ""
    if not own_role and not by_inn:
        by_name = [r for r, rec in roles.items() if rec["by_name"] and rec["inn"] in ("", own)]
        own_role = by_name[0] if len(by_name) == 1 else ""
    return {"roles": roles, "own_role": own_role, "own_inn_found": own_inn_found,
            "columns": columns, "own_col": own_col, "inn_lines": inn_lines,
            "section_start": section_start, "own": own}


def _pair_values(info: dict, text: str, attr: str) -> list[tuple[str, int]]:
    """Значения реквизита из строк блока реквизитов «по колонкам»: столько
    же голых значений в строке, сколько колонок ИНН, и ничего, кроме
    разделителей; (значение, номер колонки). КПП/ОГРН — только в
    ±_PAIR_NEAR_LINES строк от строки ИНН (БИК тоже 9 цифр) и не БИК текста."""
    cols = info.get("columns") or []
    if len(cols) < 2:
        return []
    t = str(text or "")
    region = t[info.get("section_start", 0):]
    lines = region.split("\n")
    biks = set(re.findall(r"БИК\W{0,6}(\d{9})(?!\d)", t, re.I))
    rx = _PAIR_TOKEN_RX[attr]
    out: list[tuple[str, int]] = []
    for j, line in enumerate(lines):
        toks = [m.group(0) for m in rx.finditer(line)]
        if len(toks) != len(cols) or not _PAIR_SEP_RX.match(rx.sub(" ", line)):
            continue
        if attr in ("kpp", "ogrn"):
            if not any(abs(j - k) <= _PAIR_NEAR_LINES for k in info.get("inn_lines") or []):
                continue
            if attr == "kpp" and any(x in biks for x in toks):
                continue
        for col, tok in enumerate(toks):
            out.append((tok.strip(), col))
    return out


def _role_line_values(text: str, attr: str) -> list[tuple[str, str]]:
    """ЭКО.DOC."""
    out: list[tuple[str, str]] = []
    for m in _ROLE_LINE_RX.finditer(str(text or "")):
        rest = m.group("rest")
        if not rest.strip():
            continue
        role = _norm_role(m.group("role"))
        if attr == "phone":
            vals = requisite_values(rest, "phone") or [x.group(0) for x in _PAIR_TOKEN_RX["phone"].finditer(rest)]
        elif attr == "email":
            vals = [x.group(0) for x in _PAIR_TOKEN_RX["email"].finditer(rest)]
        else:
            vals = requisite_values(rest, attr)
        out += [(v, role) for v in vals]
    return out


def _parties_note(info: dict, text: str) -> str:
    """ЭКО.DOC."""
    own = info.get("own", "")
    parts = []
    seen = set()
    for role, rec in (info.get("roles") or {}).items():
        if rec.get("inn") == own and own:
            continue
        parts.append(rec["role"] + (f" — ИНН {rec['inn']}" if rec.get("inn") else ""))
        if rec.get("inn"):
            seen.add(rec["inn"])
    for d in foreign_inns(text, own):
        if d not in seen:
            parts.append(f"ИНН {d}")
    return ", ".join(parts)


def _role_title(info: dict, role: str) -> str:
    rec = (info.get("roles") or {}).get(role)
    return rec["role"] if rec else role.capitalize()


def _col_title(info: dict, col: int) -> str:
    cols = info.get("columns") or []
    d = cols[col] if 0 <= col < len(cols) else ""
    role = next((rec["role"] for rec in (info.get("roles") or {}).values() if rec.get("inn") == d), "")
    return f"ИНН {d}" + (f" ({role})" if role else "")


def party_requisites(text: str, inn: str = "", names=(), window: int = OKPO_WINDOW) -> dict:
    """Реквизиты сторон договора для НАШЕЙ организации: {"info": …
    (contract_parties), "values": {attr: [(значение, вердикт, причина), …]}},
    вердикт — own (своя сторона: принимать), foreign (другая сторона: отказ
    с причиной), unsure (сторона не определена: не принимать, причина в
    отчёте). Значение считается по всем вхождениям: своё ИНН рядом / колонка
    / роль → own; чужой ИНН рядом / чужая колонка / чужая роль → foreign;
    и то и другое → unsure. Без ИНН организации в документе своё по одной
    роли (наименованию) — unsure: договор без ИНН сторон ничего не даёт."""
    t = str(text or "")
    info = contract_parties(t, inn, names)
    own = info["own"]
    out: dict = {"info": info, "values": {}}
    own_role = info["own_role"]
    other_roles = {r for r in info["roles"] if r != own_role}
    others_present = bool(foreign_inns(t, own)) or bool(other_roles)
    not_party = bool(own) and not info["own_inn_found"] and not own_role and others_present
    who = _parties_note(info, t)



    labelled = bool(requisite_values(t, "inn"))
    for attr in REQUISITE_ATTRS:
        label = _REQ_LABEL[attr]
        votes: dict[str, dict] = {}

        def rec(raw: str) -> dict:
            norm = _req_norm(attr, raw)
            shown = re.sub(r"\D", "", raw) if attr in ("kpp", "ogrn") else raw
            return votes.setdefault(norm, {"value": shown, "own": [], "foreign": [], "unsure": []})


        if own and labelled:
            for raw, verdict, other in _req_verdicts(t, own, attr, window):
                r = rec(raw)
                if verdict == OWN:
                    r["own"].append("в блоке своего ИНН")
                elif verdict == FOREIGN:
                    r["foreign"].append(requisite_problem(t, raw, own, attr, window)
                                        or f"{label} {raw} стоит рядом с чужим ИНН {other} — "
                                           f"реквизит другой стороны (контрагента)")
                elif verdict == UNSURE:
                    r["unsure"].append(f"{label} {raw}: рядом и свой, и чужой ИНН {other} — "
                                       "сторона не определена, проверьте")
        else:
            for raw in requisite_values(t, attr):
                rec(raw)

        for raw, col in _pair_values(info, t, attr):
            r = rec(raw)
            if info["own_col"] < 0:
                r["unsure"].append(f"{label} {raw} в колонке стороны с {_col_title(info, col)} — "
                                   f"колонки организации (ИНН {own or '—'}) в таблице нет")
            elif col == info["own_col"]:
                r["own"].append("колонка своего ИНН в реквизитах сторон")
            else:
                r["foreign"].append(f"{label} {raw} — реквизит другой стороны договора: колонка стороны "
                                    f"с {_col_title(info, col)}, а не организации (ИНН {own})")

        for raw, role in _role_line_values(t, attr):
            r = rec(raw)
            if own_role and role == own_role:
                r["own"].append(f"роль «{_role_title(info, role)}» своей стороны")
            elif own_role and role in other_roles:
                r["foreign"].append(f"{label} {raw} — реквизит другой стороны договора "
                                    f"(«{_role_title(info, role)}»), а не организации "
                                    f"(«{_role_title(info, own_role)}»{f', ИНН {own}' if own else ''})")
            elif own_role:
                r["unsure"].append(f"{label} {raw} у стороны «{_role_title(info, role)}», которой нет среди "
                                   "сторон договора — проверьте")
            else:
                r["unsure"].append(f"{label} {raw} у стороны «{_role_title(info, role)}», а роль "
                                   f"организации в договоре не определена — проверьте")
        decided: list[tuple[str, str, str]] = []
        for norm, r in votes.items():
            raw = r["value"]
            if r["own"] and r["foreign"] and own and not labelled:


                pass
            if r["own"] and r["foreign"]:
                decided.append((raw, PARTY_UNSURE, f"{label} {raw} стоит и у своей стороны, и у другой "
                                                   f"({r['foreign'][0]}) — проверьте"))
            elif r["own"]:
                if info["own_inn_found"]:
                    decided.append((raw, PARTY_OWN, r["own"][0]))
                else:
                    decided.append((raw, PARTY_UNSURE, f"{label} {raw} — {r['own'][0]} (по наименованию), "
                                                       f"но ИНН организации {own} в договоре не найден — "
                                                       "не принят, проверьте и впишите вручную"))
            elif r["foreign"]:
                decided.append((raw, PARTY_FOREIGN, r["foreign"][0]))
            elif not own:
                decided.append((raw, PARTY_UNSURE, f"{label} {raw}: ИНН организации ещё не задан — "
                                                   "сторона договора не определена, не принят"))
            elif r["unsure"]:
                decided.append((raw, PARTY_UNSURE, r["unsure"][0]))
            elif not_party:
                decided.append((raw, PARTY_FOREIGN, f"{label} {raw} — в договоре нет стороны с ИНН организации "
                                                    f"{own} (стороны: {who or '—'}) — реквизиты контрагентов "
                                                    "не принимаются"))
            else:
                decided.append((raw, PARTY_UNSURE, f"{label} {raw} — в договоре не определено, какой стороне "
                                                   "принадлежит (не рядом с ИНН, вне колонки и роли своей "
                                                   "стороны) — не принят, проверьте и впишите вручную"))
        out["values"][attr] = decided
    return out


def two_party_signs(text: str) -> str:
    """ЭКО.DOC."""
    t = str(text or "")
    info = contract_parties(t)
    cols = list(dict.fromkeys(info.get("columns") or []))
    if len(cols) >= 2:
        return "в блоке реквизитов колонки двух сторон: ИНН " + " и ".join(cols[:3])
    lined: dict[str, str] = {}
    for attr in ("email", "phone", "kpp", "ogrn"):
        for _value, role in _role_line_values(t, attr):
            lined.setdefault(role, _role_title(info, role))
    if len(lined) >= 2:
        return "реквизиты записаны по сторонам: " + ", ".join(f"«{v}»" for v in list(lined.values())[:3])
    named = [rec["role"] for rec in (info.get("roles") or {}).values() if rec.get("mentions")]
    if len(named) >= 2:
        return "в тексте названы стороны договора: " + ", ".join(f"«{v}»" for v in named[:3])
    return ""


def pick_party_requisite(text: str, inn: str, attr: str, names=()) -> tuple[list[str], list[tuple[str, str]],
                                                                            list[tuple[str, str]]]:
    """Удобная форма party_requisites для одного реквизита: (свои значения,
    [(чужое, причина)], [(неопределённое, причина)])."""
    vals = party_requisites(text, inn, names)["values"].get(attr, [])
    own = [v for v, s, _w in vals if s == PARTY_OWN]
    foreign = [(v, w) for v, s, w in vals if s == PARTY_FOREIGN]
    unsure = [(v, w) for v, s, w in vals if s == PARTY_UNSURE]
    return own, foreign, unsure


def party_verdict(party: dict, attr: str, value) -> tuple[str, str]:
    """(вердикт, причина) разбора договора по сторонам (party_requisites) для
    значения реквизита; («», «») — значения в договоре нет."""
    norm = _req_norm(attr, value)
    if not norm:
        return "", ""
    for raw, verdict, why in (party.get("values") or {}).get(attr, []):
        if _req_norm(attr, raw) == norm:
            return verdict, why
    return "", ""


def party_problem(party: dict, attr: str, value) -> str:
    """Почему значение из договора нельзя принять по разбору сторон («» —
    своя сторона или значения в договоре нет): реквизит другой стороны или
    сторона не определена — аналог requisite_problem для договоров."""
    verdict, why = party_verdict(party, attr, value)
    return "" if verdict in ("", PARTY_OWN) else why


def party_stale_reason(org, party: dict, attr: str, src: str = "") -> str:
    """Уже записанный в карточку КПП/ОГРН/e-mail/телефон взят из этого договора
    и по разбору сторон принадлежит другой стороне — причина очистки поля
    (по образцу stale_requisite_reason); «» — своё, не из этого договора или
    сторона не определена (сомнение поле не чистит, как UNSURE у
    requisite_problem). Повторный приём договора ТКО № N на живой базе
    (волна B, зона C23)."""
    cur = str(getattr(org, attr, "") or "").strip()
    if not cur or attr not in REQUISITE_ATTRS:
        return ""
    verdict, why = party_verdict(party, attr, cur)
    if verdict != PARTY_FOREIGN:
        return ""
    label = _REQ_LABEL[attr]
    where = f" ({src})" if src else ""
    m = re.match(re.escape(label) + r"\s+\S+\s+", why)
    tail = why[m.end():] if m else why
    return f"{label} {cur} убран из карточки: в документе-источнике{where} {tail}"






_PLACEHOLDER_TEXT = re.compile(
    r"^\s*(не\s*указан[оаы]?|нет\s*данных|отсутству[ею]т|неизвестн[оаы]?|н/д|n/a|none|null|"
    r"-+|—+|\.+|xxx+|x{2}-x{4}.*|указать.*|заполнить.*|<.*>|‹.*›|\[.*\])\s*$", re.I)
_PLACEHOLDER_PHONE = re.compile(r"123[\s\-]?45[\s\-]?67|\(?xxx\)?", re.I)
_PLACEHOLDER_MAIL = re.compile(r"@(example|test|mail\.example|domain)\.|^(info|mail|email)@(company|firma|organization)\.", re.I)
_PLACEHOLDER_DIGITS = re.compile(r"^(\d)\1+$|^1234567890?\d{0,2}$")


def placeholder_problem(attr: str, value, ids=None) -> str:
    """Почему значение реквизита — заглушка, а не данные («» — всё в порядке).

    ids — номера организации (ИНН/ОГРН/КПП/ОКПО): проверка на объектах, объект А —
    ИИ записал в телефон ИНН из шапки протокола, и он ушёл во
    все 46 документов и в XML 2-ТП."""
    v = str(value or "").strip()
    if not v:
        return ""
    if attr == "phone":
        digits = re.sub(r"\D", "", v)
        known = {re.sub(r"\D", "", str(x or "")) for x in (ids or ())} - {""}
        if digits and digits in known:
            return "совпадает с ИНН/ОГРН/КПП/ОКПО организации — это не телефон"
        if digits and not (5 <= len(digits) <= 15):


            parts = [re.sub(r"\D", "", p) for p in re.split(r"[,;/]", v)]
            parts = [p for p in parts if p]
            if not (2 <= len(parts) <= 3 and all(5 <= len(p) <= 15 for p in parts)
                    and not (known & set(parts))):
                return "не похоже на номер телефона"
    if _PLACEHOLDER_TEXT.match(v):
        return "заглушка вместо значения («не указано», прочерк)"
    if attr == "phone" and _PLACEHOLDER_PHONE.search(v):
        return "образец телефона (123-45-67), а не номер из документа"
    if attr == "email" and ("@" not in v or _PLACEHOLDER_MAIL.search(v)):
        return "не адрес электронной почты"
    if attr in ("inn", "kpp", "ogrn", "okpo") and _PLACEHOLDER_DIGITS.match(re.sub(r"\D", "", v) or "x"):
        return "образец номера (повтор одной цифры/1234567890)"
    return ""


def clean_org_placeholders(org) -> list[dict]:
    """Очистить заглушки в карточке организации; вернуть, что убрано."""
    out = []
    for attr in ("name", "short_name"):
        val = getattr(org, attr, "")
        fixed = normalize_org_name(val)
        full = normalize_org_name(getattr(org, "name", ""))
        if attr == "short_name" and fixed and fixed.lower() != full.lower():




            fixed = short_name_with_opf(getattr(org, "name", ""), fixed, getattr(org, "inn", ""))
        if val and fixed != val:
            setattr(org, attr, fixed)
    addr = getattr(org, "address", "")
    fixed_addr = clean_org_address(addr)
    if addr and fixed_addr != addr:
        setattr(org, "address", fixed_addr)
        out.append({"field": "address", "value": addr, "fixed": fixed_addr,
                    "reason": "адрес обрезан по метке реквизита (e-mail/тел./ИНН) "
                              "и/или латиница в литерах заменена на кириллицу"})
    ids = [getattr(org, a, "") for a in ("inn", "ogrn", "kpp", "okpo")]
    for attr in ("phone", "email", "address", "director_name", "okved", "okpo", "kpp", "ogrn", "oktmo"):
        val = getattr(org, attr, "")
        prob = placeholder_problem(attr, val, ids)
        if prob:
            out.append({"field": attr, "value": val, "reason": prob})
            setattr(org, attr, "")
    return out

