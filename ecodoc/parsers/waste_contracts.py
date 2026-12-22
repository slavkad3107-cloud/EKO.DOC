"""Договоры с перевозчиком/приёмщиком отходов — детерминированно (этап 1, П16).

Пример (объект А, СР-ЗАЯВ З10): в исходниках договор подрядчика с
перевозчиком (транспортирование отходов IV–V класса, лицензия перевозчика),
договор приёма отходов на полигон (номер ГРОРО; заказчик по нему —
перевозчик, а не наша организация) и договор на ТКО с региональным
оператором. ИИ клал договор перевозчика в lab_results; классификатор по имени
видит в нём «акт».

Правило: документ — договор на обращение с отходами, если в его начале
стоит заголовок «ДОГОВОР …», а в ПРЕДМЕТЕ договора (заголовок + пункт
«Предмет договора», без него — первые 1500 знаков) обращение с отходами
названо услугой: «обязуется оказать … услуг по обращению с отходами»,
«на оказание услуг по приему отходов», «обязуется принимать ТКО». Упоминание
попутно («выполнить работы по устройству фундаментов, включая вывоз
отходов») — не предмет: договор подряда, где наша организация сама
подрядчик, перевозчиком не становится. Договор возмездного оказания услуг
с экологом (разработка документации, паспортов отходов, экологическое
сопровождение, «ИП Д.») — НЕ договор на отходы, даже если в приложении
упомянуты паспорта и утилизация отходов. УПД, счета, акты и протоколы (без
заголовка договора) — тоже нет.

Реквизиты — только из текста: номер и дата из заголовка, стороны из
преамбулы («…, именуемое в дальнейшем «ПОДРЯДЧИК»»), ИНН — из блока
реквизитов рядом с именем стороны, лицензия — из преамбулы/реквизитов
контрагента, ГРОРО — по номеру в тексте. Чего нет — пусто.
"""
from __future__ import annotations

import re

_TITLE_RX = re.compile(r"договор\w*(?:\s+[а-яё/-]+){0,4}?\s*(?:№|N[eо°]|Ne|No|#)\s*(?P<no>[A-ZА-ЯЁ0-9][\w/.-]{0,30})",
                       re.I)
_TITLE_PLAIN = re.compile(r"^\s*договор\b", re.I | re.M)
_MONTHS = {"января": "01", "февраля": "02", "марта": "03", "апреля": "04", "мая": "05",
           "июня": "06", "июля": "07", "августа": "08", "сентября": "09", "октября": "10",
           "ноября": "11", "декабря": "12"}
_DATE_RX = re.compile(r"[«\"]?(?P<d>\d{1,2})[»\"]?\s+(?P<m>января|февраля|марта|апреля|мая|июня|июля|"
                      r"августа|сентября|октября|ноября|декабря)\s+(?P<y>\d{4})|"
                      r"(?P<dd>\d{2})\.(?P<mm>\d{2})\.(?P<yy>\d{4})", re.I)
_OPF = (r"Общество\s+с\s+ограниченной\s+ответственностью|Закрытое\s+акционерное\s+общество|"
        r"Открытое\s+акционерное\s+общество|Публичное\s+акционерное\s+общество|"
        r"Акционерное\s+общество|Индивидуальный\s+предприниматель|ОБЩЕСТВО\s+C?\s*ОГРАНИЧЕННОЙ\s*[—-]?\s*"
        r"ОТВЕТСТВЕННОСТЬЮ|"
        # М8-48: унитарные предприятия — федеральный оператор по обращению с
        # отходами I–II классов, региональные операторы и полигоны бывают ФГУП,
        # ГУП и МУП; без них контрагент не находился, роль — пусто
        r"Федеральное\s+государственное\s+унитарное\s+предприятие|"
        r"Государственное\s+унитарное\s+предприятие|Муниципальное\s+унитарное\s+предприятие|"
        r"(?<![а-яё])(?:ФГУП|ГУП|МУП)(?![а-яё])|ООО|ЗАО|ОАО|ПАО|АО|ИП|000|OOO")
_OPF_SHORT = {"общество с ограниченной ответственностью": "ООО", "закрытое акционерное общество": "ЗАО",
              "открытое акционерное общество": "ОАО", "публичное акционерное общество": "ПАО",
              "акционерное общество": "АО", "индивидуальный предприниматель": "ИП",
              "федеральное государственное унитарное предприятие": "ФГУП",
              "государственное унитарное предприятие": "ГУП",
              "муниципальное унитарное предприятие": "МУП",
              "000": "ООО", "ooo": "ООО"}
_NAME_PART = (r"(?:[«\"“]\s*(?P<q>[^»\"”\n]{2,80}?)\s*[»\"”]|"
              r"(?P<u>[А-ЯЁA-Z][^,«\"“\n(;]{1,60}?))")
_PARTY_RX = re.compile(
    r"(?P<opf>" + _OPF + r")\s*[—-]?\s*" + _NAME_PART + r"\s*"
    r"(?:\([^)]{0,120}\))?\s*,?[^;]{0,200}?именуем\w+\s+в\s+дальнейшем\s*[«\"“]?\s*"
    r"(?P<role>[А-Яа-яЁё ]{3,40}?)\s*[»\"”]",
    re.I | re.S)
_ORG_RX = re.compile(r"(?:" + _OPF + r")\s*[—-]?\s*" + _NAME_PART, re.I)
_ROLE_OURS = ("заказчик", "потребитель", "клиент")
_ROLE_PARTNER = ("подрядчик", "исполнитель", "региональный оператор", "перевозчик", "оператор")
_INN_RX = re.compile(r"(?:ИНН|ИHH|HHH|AHH)\s*[:/№]?\s*(?:/\s*КПП\s*)?(?P<inn>\d{10}|\d{12})", re.I)
_LIC_RX = re.compile(r"лиценз\w*\s*(?:серия\s*)?(?:№\s*)+?\s*(?P<no>[А-ЯA-Z]?\d[\w/-]*(?:\s*№\s*\d+)?)"
                     r"(?:\s*(?:от|выдан\w*)\s*(?P<date>\d{1,2}[\s.]+(?:\d{1,2}|[а-я]+)[\s.]+\d{2,4}))?", re.I)
_GRORO_RX = re.compile(r"(?P<no>\d{2}-\d{5}-[ЗЗ3]-\d{5}-\d{6})")
_SUBJECT_HEAD = re.compile(r"(?:\d\.\s*)?предмет\s+договора\s*\.?\s*(?:1\.1\.?\s*)?", re.I)
_WASTE_SUBJECT = re.compile(
    r"обращени\w+\s+с\s+(?:твердыми\s+коммунальными\s+)?отходами|при[её]м\w*\s+отходов|"
    r"транспортировани\w+\s+отходов|вывоз\w*\s+(?:тко|отходов|мусора)|сбор\w*\s+отходов|"
    r"размещени\w+\s+отходов|утилизаци\w+\s+отходов|обезвреживани\w+\s+отходов|"
    r"твердых\s+коммунальных\s+отходов|услуг\w*\s+по\s+(?:приему|приёму)\s+отходов|"
    # сокращения как слово-предмет («услуг по обращению с ТКО», «вывоз ТБО»):
    # только заглавными и отдельным словом — «товар марки ТКО-5» не предмет
    # (ЗП-10, PROT9-9)
    r"(?-i:(?<!\w)(?:ТКО|ТБО|КГО|ЖБО)(?![А-ЯЁA-Z0-9-]))", re.I)
_ECOLOGIST = re.compile(r"экологическ\w+\s+сопровожден|разработк\w+\s+(?:проект|паспорт|документац|программ|"
                        r"раздел|экологическ)|природоохранн\w+\s+документац|инженерно-экологическ|экологическ\w+\s+"
                        r"(?:консалтинг|услуг|документац)", re.I)
# упоминание отходов — услуга по договору: перед ним «услуг по …», «на
# оказание …» или «обязуется оказать/принимать/осуществлять/обеспечивать…»
_SERVICE_BEFORE = re.compile(
    r"(?:услуг\w*\s+(?:по\s+|в\s+области\s+|в\s+сфере\s+)(?:[\w-]+\s+){0,3}|оказани\w*\s+(?:[\w-]+\s+){0,2}|"
    r"(?:обязуется|обязан\w*|обязуются|принимает\s+на\s+себя\s+обязательств\w*|вправе)\s+(?:[\w-]+\s+){0,6}?"
    r"(?:оказ\w+|приним\w+|принять|осуществл\w+|обеспеч\w+|транспортир\w+|вывоз\w*|собир\w+|производ\w+)"
    r"\s+(?:[\w-]+\s+){0,4})$", re.I)
# упоминание попутное: «…, включая вывоз отходов», «в т.ч. по утилизации отходов»
_INCIDENTAL_BEFORE = re.compile(r"(?:включа\w*|в\s+том\s+числе|в\s+т\.\s*ч\.|т\.\s*ч\.|а\s+также)\s*[:,]?\s*"
                                r"(?:[\w-]+\s+){0,3}$", re.I)
_TITLE_SPAN = 300
# заголовок следующего раздела после «1. Предмет договора»: «2. Стоимость
# работ», «2. Обязанности сторон» — пункт предмета на этом кончается
_NEXT_SECTION = re.compile(r"\n\s*(?:[2-9]|1\d)\s*\.\s*[А-ЯЁ][а-яё]+", re.M)
# предмет отсылает к приложению → смотрим и его начало
_REF_APPENDIX = re.compile(r"приложени\w*\s*№?\s*\d|протокол\w*\s+согласования", re.I)
_APPENDIX_HEAD = re.compile(r"^\s*приложение\s*№?\s*\d|^\s*протокол\s+согласования\s+договорн\w+\s+цен",
                            re.I | re.M)
_APPENDIX_SPAN = 2500
_NOT_CONTRACT_KINDS = frozenset({
    "oos", "pnoolr", "pos", "permit", "ndv", "expertise", "hearings", "protocol_kha", "biotest",
    "passport", "journal", "license", "egrul", "nvos_cert", "declaration", "pek_report",
    "pek_program", "inventory_waste", "inventory_air", "recultivation", "noise", "payment",
    # H-6 (волна ЗП-6): отчёт ИЭИ — изыскания, не договор
    "survey"})
_HEAD_SPAN = 4500
_TRANSPORT = re.compile(r"транспортировани|перевозк|вывоз|сбор\w*\s+отходов", re.I)
_RECEIVE = re.compile(r"при[её]м\w*\s+отходов|на\s+полигон|объект\w*\s+размещения|захоронен|"
                      r"утилизаци\w+\s+отходов|обезвреживани\w+\s+отходов", re.I)
# М8-48: оператор — роль СТОРОНЫ договора. По роли стороны («именуемое …
# «Региональный оператор»») и наименованию контрагента («… экологический
# оператор», ФЭО) — в любом написании; по предмету — только именительный и
# родительный падеж («услуги регионального оператора»): «для передачи
# федеральному оператору», «до объекта, указанного региональным оператором»,
# «по договору с региональным оператором» — адресат или третье лицо, у
# перевозчика роль по ним не меняется
_REGOP_SIDE = re.compile(r"региональн\w+\s+(?:экологическ\w+\s+)?оператор", re.I)
_FEDOP_SIDE = re.compile(r"федеральн\w+\s+(?:экологическ\w+\s+)?оператор|[«\"“]\s*ФЭО\s*[»\"”]",
                         re.I)
_REGOP_SUBJ = re.compile(r"региональн\w+\s+оператор(?:а|ов)?(?![а-яё])", re.I)
_FEDOP_SUBJ = re.compile(r"федеральн\w+\s+оператор(?:а|ов)?(?![а-яё])", re.I)


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _short_opf(opf: str) -> str:
    key = _flat(opf).lower().replace("c", "с")       # латинская C в OCR-«ОБЩЕСТВО C ОГРАНИЧЕННОЙ»
    for k, v in _OPF_SHORT.items():
        if key.startswith(k) or key == k:
            return v
    if re.search(r"обществ\w*\s*с?\s*[—-]?\s*ограниченн", key):
        return "ООО"
    if "закрыт" in key:
        return "ЗАО"
    if "публичн" in key:
        return "ПАО"
    if "открыт" in key:
        return "ОАО"
    if "акционерн" in key:
        return "АО"
    if "индивидуальн" in key:
        return "ИП"
    return _flat(opf).upper()


def _org(opf: str, name: str) -> str:
    name = _flat(name).strip("«»\"“” ")
    if _short_opf(opf) == "ИП":
        return f"ИП {name}"
    return f"{_short_opf(opf)} «{name}»"


def _norm(s: str) -> str:
    return re.sub(r"[^а-яёa-z0-9]+", "", (s or "").lower().replace("ё", "е"))


def _title_pos(head: str) -> int:
    m = _TITLE_RX.search(head) or _TITLE_PLAIN.search(head)
    return m.start() if m else -1


def is_waste_contract(doc) -> tuple[bool, str]:
    """(это договор на обращение с отходами, причина отказа)."""
    text = getattr(doc, "text", "") or ""
    head = text[:_HEAD_SPAN]
    try:
        from ecodoc.intake import classify
        name_kind = classify.classify_name(getattr(getattr(doc, "path", None), "name", "")).kind
    except Exception:
        name_kind = ""
    if name_kind in _NOT_CONTRACT_KINDS:
        return False, f"по имени файла это {name_kind}, не договор"
    pos = _title_pos(head[:1200])
    if pos < 0:
        return False, "нет заголовка «Договор …» в начале документа"
    if re.search(r"протокол\s+исследован|универсальн\w+\s+передаточн|счет-фактур", head[:1200], re.I):
        return False, "это протокол/УПД, не договор"
    zone = _subject_zone(head[pos:], text)
    mentions = list(_WASTE_SUBJECT.finditer(zone))
    service = [m for m in mentions if _mention_is_service(zone, m)]
    if service:
        return True, ""
    # услуга не названа — признаки эколога ищутся и в приложении (ИП Д.:
    # «Протокол согласования договорных цен» — «услуг по разработке
    # экологической документации», «Разработка Паспортов опасных отходов»)
    if _ECOLOGIST.search(zone) or _ECOLOGIST.search(head[pos:]):
        return False, "договор с экологом (разработка документации), не на обращение с отходами"
    if mentions:
        return False, ("обращение с отходами в предмете упомянуто попутно "
                       "(«включая…», «в том числе…»), предмет договора — другие работы")
    return False, "в предмете договора нет обращения с отходами"


def _subject_zone(subject: str, text: str = "") -> str:
    """Где ищется предмет: строки заголовка (первые _TITLE_SPAN знаков —
    «на оказание услуг по приему отходов») + пункт «Предмет договора»
    (900 знаков), без него — первые 1500 знаков после заголовка. Если
    предмет отсылает к приложению («услуги, указанные в Протоколе
    согласования договорных цен (Приложение № 1)»), к зоне добавляется
    начало этого приложения из полного текста (_APPENDIX_SPAN знаков)."""
    sm = _SUBJECT_HEAD.search(subject)
    predmet = subject[sm.end():sm.end() + 900] if sm else subject[:1500]
    if sm:
        nm = _NEXT_SECTION.search(predmet)      # «2. Стоимость работ» — предмет кончился
        if nm:
            predmet = predmet[:nm.start()]
    zone = subject[:_TITLE_SPAN] + "\n" + predmet
    if text and _REF_APPENDIX.search(predmet):
        at = text.find(predmet[:60])
        am = _APPENDIX_HEAD.search(text, at + len(predmet) if at >= 0 else 0)
        if am:
            zone += "\n" + text[am.start():am.start() + _APPENDIX_SPAN]
    return zone


# заголовок договора «на <вид обращения> …»: «ДОГОВОР № 12 на вывоз ТБО»,
# «на транспортирование ТКО» — предмет назван в самом заголовке (ЗП-10,
# PROT9-9); только вид обращения с отходами, не «на поставку …»
_TITLE_SERVICE = (r"(?:вывоз\w*|транспортир\w*|перевоз\w*|сбор\w*|при[её]м\w*|размещени\w*|"
                  r"утилизаци\w*|обезвреживани\w*|захоронени\w*|обращени\w*\s+с)")
_TITLE_ON_BEFORE = re.compile(r"(?:^|\s)на\s+(?:" + _TITLE_SERVICE + r"(?:\s+[\w-]+){0,3}\s+)?$",
                              re.I)
_TITLE_SERVICE_START = re.compile(_TITLE_SERVICE, re.I)
# где кончается заголовок договора: пустая строка, строка города («г. …»),
# дата, преамбула со сторонами («ООО …», «именуем…»), пункт «Предмет
# договора». Правило «на <вид обращения>» действует только в заголовке:
# «Арендатор возмещает расходы на вывоз ТКО» в коротком договоре аренды —
# попутная обязанность, не предмет (ЗП-10, замечание ревьюера к PROT9-9)
_TITLE_END = re.compile(
    r"\n[ \t]*\n|(?:^|\n|\s)(?:г\.|город\s)|\d{1,2}\s*\.\s*\d{1,2}\s*\.\s*\d{2,4}|[«\"“]\s*\d{1,2}\s*[»\"”]|"
    r"именуем|\n[ \t]*(?:ООО|ЗАО|ОАО|ПАО|АО|ИП|ФГУП|ГУП|МУП|Обществ\w*|Акционерн\w*|"
    r"Индивидуальн\w*|Федеральн\w*|Государственн\w*|Муниципальн\w*)\b|"
    r"(?:\d\.\s*)?предмет\s+договора", re.I)


def _title_end(zone: str) -> int:
    """Конец заголовка договора в зоне предмета (зона начинается с
    заголовка «ДОГОВОР № …»), не дальше _TITLE_SPAN знаков."""
    m = _TITLE_END.search(zone, 0, _TITLE_SPAN)
    return m.start() if m else min(len(zone), _TITLE_SPAN)


def _mention_is_service(zone: str, m: re.Match) -> bool:
    """Упоминание отходов — предмет услуги, а не попутная обязанность. В
    заголовке договора «на вывоз ТКО», «на транспортирование ТКО», «на вывоз
    ТБО» — тоже предмет (вид обращения сразу после «на»)."""
    before = _flat(zone[max(0, m.start() - 160):m.start()])
    cut = max(before.rfind(". "), before.rfind("; "))
    if cut >= 0:
        before = before[cut + 2:]
    if before and not before.endswith(" "):
        before += " "
    if _INCIDENTAL_BEFORE.search(before):
        return False
    if m.start() < _title_end(zone):
        tm = _TITLE_ON_BEFORE.search(before)
        if tm and (tm.group(0).strip().lower() != "на"
                   or _TITLE_SERVICE_START.match(m.group(0))):
            return True
    return bool(_SERVICE_BEFORE.search(before))


def _name_of(m: re.Match) -> str:
    return _flat(m.group("q") or m.group("u") or "")


def _key(org: str) -> str:
    """Ключ сравнения организации: имя без ОПФ и кавычек."""
    s = org.split("«", 1)[-1].rstrip("»") if "«" in org else \
        re.sub(r"^(ООО|ЗАО|ОАО|ПАО|АО|ИП|ФГУП|ГУП|МУП)\s+", "", org)
    return _norm(s)


def _parties(head: str) -> list[dict]:
    out: list[dict] = []
    for m in _PARTY_RX.finditer(head):
        role = _flat(m.group("role")).lower()
        name = _name_of(m)
        if not re.search(r"[а-яёa-z]", name, re.I):
            continue
        rec = {"org": _org(m.group("opf"), name), "role": role, "pos": m.start()}
        if _key(rec["org"]) not in [_key(x["org"]) for x in out]:
            out.append(rec)
    return out


def _inn_by_org(text: str) -> dict[str, str]:
    """ИНН → ближайшая выше по тексту организация (блок реквизитов): «ООО
    «Перевозчик» … ИНН NNNNNNNNNN». Ключ — нормализованное имя без ОПФ."""
    out: dict[str, str] = {}
    for m in _INN_RX.finditer(text):
        back = text[max(0, m.start() - 450):m.start()]
        names = list(_ORG_RX.finditer(back))
        if not names:
            continue
        key = _norm(_name_of(names[-1]))
        out.setdefault(key, m.group("inn"))
    return out


def _license_near(text: str, org_key: str) -> str:
    """Лицензия, упомянутая в пределах 400 знаков после имени контрагента."""
    for m in _ORG_RX.finditer(text):
        if _norm(_name_of(m)) != org_key:
            continue
        chunk = re.sub(r"(\w-)\s+(\d)", r"\1\2", text[m.end():m.end() + 450])
        lm = _LIC_RX.search(chunk)
        if lm:
            no = lm.group("no").strip(" .,;)")
            date = _flat(lm.group("date") or "").strip(" .")
            if re.fullmatch(r"\d{1,2}", no) and not date:
                continue
            return f"{no} от {date}" if date else no
    return ""


def _date(head: str) -> str:
    m = _DATE_RX.search(head)
    if not m:
        return ""
    if m.group("d"):
        return f"{int(m.group('d')):02d}.{_MONTHS[m.group('m').lower()]}.{m.group('y')}"
    return f"{m.group('dd')}.{m.group('mm')}.{m.group('yy')}"


def _subject(head: str) -> str:
    sm = _SUBJECT_HEAD.search(head)
    if not sm:
        wm = _WASTE_SUBJECT.search(head)
        if not wm:
            return ""
        a = max(0, head.rfind("\n", 0, wm.start()) + 1)
        return _flat(head[a:a + 300])[:300]
    tail = head[sm.end():sm.end() + 700]
    tail = re.sub(r"^\s*(?:1\.1\.?|1\.)\s*", "", tail)
    sent = re.split(r"(?<=[а-яё])\.\s+(?=[А-ЯЁ\d])|\n\s*\n", tail, 1)[0]
    return _flat(sent)[:300]


_TERM_HEAD = re.compile(r"срок\w*\s+действия", re.I)
_TERM_RX = re.compile(
    r"действу\w*\s+(?:до|по)\s+[«\"]?(?P<to>\d{1,2}\.\d{2}\.\d{4})|"
    r"сроком\s+на\s+(?P<n>\d+)\s*(?:\([^)]{0,30}\))?\s*(?P<u>год\w*|лет|месяц\w*)", re.I)


def _term(text: str) -> str:
    """Срок действия: «действует до 31.12.2026» → «до 31.12.2026»; «сроком на
    1 (один) год» → «1 год» (+ «с пролонгацией», если она в том же разделе).
    Ищется в разделе «Срок действия…», иначе по всему тексту; нет — «»."""
    hm = _TERM_HEAD.search(text)
    zone = text[hm.start():hm.start() + 1500] if hm else text
    m = _TERM_RX.search(zone) or (_TERM_RX.search(text) if hm else None)
    if not m:
        return ""
    if m.group("to"):
        out = f"до {m.group('to')}"
    else:
        out = f"{m.group('n')} {m.group('u')}"
    if re.search(r"пролонг", zone, re.I):
        out += ", с пролонгацией"
    return out


def _role(subject: str, partner_role: str, counterparty: str = "") -> str:
    """Роль контрагента: региональный / федеральный оператор — по роли
    стороны, наименованию контрагента или предмету в именительном и
    родительном падеже (адресат «… оператору» / «… оператором» — не роль);
    иначе перевозчик / приёмщик по предмету."""
    side = f"{partner_role or ''} {counterparty or ''}"
    low = (subject + " " + (partner_role or "")).lower()
    if _REGOP_SIDE.search(side) or _REGOP_SUBJ.search(subject or ""):
        return "региональный оператор"
    # федеральный оператор по обращению с отходами I–II классов (ст. 14.1
    # ФЗ-89) — признак исключения п. 16 3), 18 3) № 228 для отходов I–II
    # классов (pnoolr._operator_exempt)
    if _FEDOP_SIDE.search(side) or _FEDOP_SUBJ.search(subject or ""):
        return "федеральный оператор"
    has_t, has_r = bool(_TRANSPORT.search(low)), bool(_RECEIVE.search(low))
    if has_t and not re.search(r"услуг\w*\s+по\s+при[её]му", low):
        return "перевозчик"
    if has_r:
        return "приёмщик"
    return "перевозчик" if has_t else ""


def extract(doc) -> list[dict]:
    """Договор из текста → [{number, date, counterparty, inn, customer,
    customer_inn, subject, license, groro, role, _page}] (один документ —
    один договор; пусто, если это не договор на обращение с отходами)."""
    ok, _why = is_waste_contract(doc)
    if not ok:
        return []
    text = getattr(doc, "text", "") or ""
    head = text[:_HEAD_SPAN]
    pos = max(0, _title_pos(head[:1200]))
    tm = _TITLE_RX.search(head[pos:pos + 200])
    number = _flat(tm.group("no")) if tm else ""
    number = number.rstrip(".,;")
    parties = _parties(head[pos:pos + 3500])
    partner = next((p for p in parties if any(r in p["role"] for r in _ROLE_PARTNER)), None)
    customer = next((p for p in parties if any(r in p["role"] for r in _ROLE_OURS)), None)
    if partner is None and parties:
        partner = next((p for p in parties if p is not customer), None)
    inns = _inn_by_org(text)
    subject = _subject(head[pos:])
    rec = {"number": number, "date": _date(head[pos:pos + 600]),
           "counterparty": partner["org"] if partner else "",
           "inn": inns.get(_key(partner["org"]), "") if partner else "",
           "customer": customer["org"] if customer else "",
           "customer_inn": inns.get(_key(customer["org"]), "") if customer else "",
           "subject": re.sub(r"^[\s,.;:—-]+", "", subject), "license": "", "groro": "",
           "role": _role(subject, partner["role"] if partner else "",
                         partner["org"] if partner else ""),
           "term": _term(text), "_page": 1}
    if partner:
        rec["license"] = _license_near(text, _key(partner["org"]))
    gm = _GRORO_RX.search(text)
    if gm:
        rec["groro"] = gm.group("no")
    if not rec["number"] and not rec["counterparty"]:
        return []
    return [rec]


def render_lines(recs: list[dict], src_name: str) -> list[str]:
    out = []
    for r in recs:
        out.append(f"  ▸ {src_name}: договор № {r.get('number') or '—'} от {r.get('date') or '—'} — "
                   f"{r.get('counterparty') or '—'}"
                   + (f" (ИНН {r['inn']})" if r.get("inn") else "")
                   + (f", {r['role']}" if r.get("role") else "")
                   + (f", лицензия {r['license']}" if r.get("license") else "")
                   + (f", ГРОРО {r['groro']}" if r.get("groro") else "")
                   + (f", срок {r['term']}" if r.get("term") else ""))
    return out


# ── договор на экологическое сопровождение (волна B, зона D1; К3, В-006 п. 9) ──
# Тот же договор, который is_waste_contract НЕ считает договором на отходы
# («договор с экологом»): организация П ↔ ИП Д. (договор № N) — исполнитель
# по нему становится ответственным за ПЭК (extra.pek.responsible, умолчание
# В-006 п. 9). Должность в договоре не названа — «инженер-эколог» по эталону
# ПЭК (В-006 п. 9), с пометкой основания. Заказчик по договору не наша
# организация (первая редакция на другое юрлицо) — отказ. Исполнитель-организация (не ИП) —
# ответственное лицо из договора не выводится.
_ECO_SUBJECT = re.compile(
    r"экологическ\w+\s+сопровожден|производственн\w+\s+экологическ\w+\s+контрол|\bпэк\b|"
    r"разработк\w+\s+экологическ\w+\s+документац|природоохранн\w+\s+документац|"
    r"экологическ\w+\s+(?:консалтинг|услуг|документац)|паспорт\w*\s+(?:опасн\w+\s+)?отход|"
    r"инвентаризац\w+\s+(?:источников\s+)?выброс|проект\w*\s+(?:ндв|пдв|нормативов\s+допустимых)", re.I)
# признак СОПРОВОЖДЕНИЯ / ПЭК — только он делает исполнителя-ИП ответственным
# за ПЭК (умолчание В-006 п. 9 — «исполнитель по договору (ИП Д.)»,
# договор экосопровождения); разовый разработчик паспортов / инвентаризации /
# НДВ — лишь кандидат, не записывается (ревью волны B). «Мониторинг» —
# услуга лаборатории, не ПЭК
_SUPPORT_RX = re.compile(r"экологическ\w+\s+сопровожден|производственн\w+\s+экологическ\w+\s+контрол|\bпэк\b", re.I)
_INN_LOOSE_RX = re.compile(r"ИНН\s*[:№]?\s*((?:\d\s?){10,12})(?!\d)", re.I)
_OGRNIP_RX = re.compile(r"ОГРНИП\s*[:№]?\s*((?:\d\s?){15})(?!\d)", re.I)
_PERSON_FIO_RX = re.compile(r"^[А-ЯЁ][а-яё-]+\s+[А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ][а-яё]+)?$")
# ИП назван инициалами («ИП Иванов И.И.») — для читателей (должность + «Фамилия И.О.») этого хватает
_PERSON_INITIALS_RX = re.compile(r"^[А-ЯЁ][а-яё-]+\s+[А-ЯЁ]\.\s?[А-ЯЁ]\.$")
# полное ФИО ИП в преамбуле: «Индивидуальный предприниматель Иванов Иван
# Иванович, именуемое…» — _PARTY_RX (ленивая группа без кавычек) отдаёт
# обрезанное имя («Ив»), поэтому ФИО добирается отдельно по тексту
_IP_FIO_RX = re.compile(r"(?:Индивидуальн\w+\s+предпринимател\w*|(?<![А-ЯЁа-яё])ИП)\s+"
                        r"([А-ЯЁ][а-яё-]+\s+(?:[А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ][а-яё]+)?|[А-ЯЁ]\.\s?[А-ЯЁ]\.))")
DEFAULT_ECOLOGIST_POSITION = "инженер-эколог"
ECOLOGIST_POSITION_BASIS = ("должность в договоре не названа — «инженер-эколог» по умолчанию "
                            "(как в эталоне программы ПЭК); исправьте при необходимости")


def _party_inn(text: str, org: str) -> str:
    """ИНН стороны по блоку реквизитов (ближайшая организация выше по тексту;
    цифры ИНН могут быть разбиты пробелами: «782 516 666 609»)."""
    want = _key(org)
    for m in _INN_LOOSE_RX.finditer(text):
        back = text[max(0, m.start() - 450):m.start()]
        names = list(_ORG_RX.finditer(back))
        if names and _norm(_name_of(names[-1])) == want:
            digits = re.sub(r"\D", "", m.group(1))
            if len(digits) in (10, 12):
                return digits
    return ""


def _party_ogrnip(text: str, org: str) -> str:
    want = _key(org)
    for m in _OGRNIP_RX.finditer(text):
        back = text[max(0, m.start() - 450):m.start()]
        names = list(_ORG_RX.finditer(back))
        if names and _norm(_name_of(names[-1])) == want:
            return re.sub(r"\D", "", m.group(1))
    return ""


def ecology_contract(doc) -> dict | None:
    """Договор на экологическое сопровождение / разработку экологической
    документации → {number, date, customer, customer_inn, contractor,
    contractor_inn, contractor_ogrnip, contractor_is_person, contractor_fio,
    contractor_initials, subject, eco_services [строки приложения], support
    (= pek_service: в предмете/приложении сопровождение / ПЭК), responsible
    {position, position_basis, name, full_name} — только у исполнителя-ИП по
    договору с сопровождением / ПЭК; у договора на одни паспорта /
    инвентаризацию / НДВ — None (кандидат)}; None — не такой договор (в т. ч.
    договор на отходы — его берёт extract())."""
    text = getattr(doc, "text", "") or ""
    head = text[:_HEAD_SPAN]
    try:
        from ecodoc.intake import classify
        name_kind = classify.classify_name(getattr(getattr(doc, "path", None), "name", "")).kind
    except Exception:
        name_kind = ""
    if name_kind in _NOT_CONTRACT_KINDS:
        return None
    pos = _title_pos(head[:1200])
    if pos < 0:
        return None
    if re.search(r"протокол\s+исследован|универсальн\w+\s+передаточн|счет-фактур", head[:1200], re.I):
        return None
    if is_waste_contract(doc)[0]:
        return None
    zone = _subject_zone(head[pos:], text)
    hits = [m.group(0) for m in _ECO_SUBJECT.finditer(zone)]
    if not hits:
        return None
    parties = _parties(head[pos:pos + 3500])
    customer = next((p for p in parties if any(r in p["role"] for r in _ROLE_OURS)), None)
    contractor = next((p for p in parties if any(r in p["role"] for r in _ROLE_PARTNER)), None)
    if contractor is None and parties:
        contractor = next((p for p in parties if p is not customer), None)
    if contractor is None:
        return None
    tm = _TITLE_RX.search(head[pos:pos + 200])
    number = (_flat(tm.group("no")) if tm else "").rstrip(".,;")
    c_org = contractor["org"]
    is_person = c_org.startswith("ИП ")
    # реквизиты — по тому же (возможно, усечённому) ключу имени, что и в блоке реквизитов
    c_inn = _party_inn(text, c_org)
    c_ogrnip = _party_ogrnip(text, c_org) if is_person else ""
    fio = c_org[3:].strip() if is_person else ""
    if is_person:
        fm = next((m for m in _IP_FIO_RX.finditer(head[pos:pos + 3500])
                   if _flat(m.group(1)).lower().startswith(fio.lower()[:2])), None)
        if fm:
            fio = _flat(fm.group(1))
            c_org = f"ИП {fio}"
    try:
        from ecodoc.core.sanitize_records import person_initials
        initials = person_initials(fio) if fio else ""
    except Exception:
        initials = fio
    support = bool(_SUPPORT_RX.search(zone))
    rec = {"number": number, "date": _date(head[pos:pos + 600]),
           "customer": customer["org"] if customer else "",
           "customer_inn": _party_inn(text, customer["org"]) if customer else "",
           "contractor": c_org, "contractor_inn": c_inn, "contractor_ogrnip": c_ogrnip,
           "contractor_is_person": is_person, "contractor_fio": fio, "contractor_initials": initials,
           "subject": re.sub(r"^[\s,.;:—-]+", "", _subject(head[pos:])),
           "eco_services": list(dict.fromkeys(_flat(h) for h in hits)),
           "support": support, "pek_service": support, "_page": 1, "responsible": None}
    full = bool(_PERSON_FIO_RX.match(fio or ""))
    if is_person and support and initials and (full or _PERSON_INITIALS_RX.match(fio or "")):
        rec["responsible"] = {"position": DEFAULT_ECOLOGIST_POSITION,
                              "position_basis": ECOLOGIST_POSITION_BASIS,
                              "name": initials, "full_name": fio if full else ""}
    return rec


__all__ = ["is_waste_contract", "extract", "render_lines", "ecology_contract"]
