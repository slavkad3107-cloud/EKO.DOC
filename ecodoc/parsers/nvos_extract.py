"""Детерминированный разбор выписки из государственного реестра объектов НВОС
(без ИИ). Этап 1 обучения по эталонам, П1.

Приёмочная проверка, объект А: «Выписка НВОС.pdf» — электронный
документ РПН с текстовым слоем (№ N от 04.09.2026). До сих пор
классификатор относил его к «не распознано», regex-парсер брал из него
только код объекта, а наименование/адрес объекта, категория, ЕРУЛ, дата
внесения, критерий, ОКВЭД и орган выдачи в базу не попадали (СР-ЗАЯВ §7 п. 1,
З3; ИНВ-Э §3 п. 6). Форма выписки (приказ Минприроды о ведении реестра):

  <орган, выдавший выписку>
  (Полное наименование органа, выдавшего выписку …)
  Выписка из государственного реестра объектов, оказывающих негативное
  воздействие на окружающую среду № N  по состоянию на ЧЧ:ММ:СС ДД.ММ.ГГГГ
  1. Сведения о включении объекта в государственный реестр: Сведения внесены
  2. Код объекта в государственном реестре, категория негативного воздействия:
     NN-NNNN-NNNNNN-Б , III категория   Номер в ЕРУЛ: …
  3. Дата внесения сведений в государственный реестр: ДД.ММ.ГГГГ
  4. Полное и сокращённое наименование … юридического лица, адрес, ОГРН
  6. ФИО индивидуального предпринимателя, адрес, ОГРНИП
  7. Идентификационный номер налогоплательщика: ИНН
  8. Наименование и адрес места нахождения объекта: <имя>, <адрес>
  9. Вид деятельности на объекте, дата ввода объекта в эксплуатацию: ОКВЭД …
  10. Абзац (при наличии), подпункт, пункт Критериев …: III. 6. 3) …

Что берём и откуда (ничего не выдумываем — чего нет в тексте, то пусто):
  * объект(ы): код, категория, ЕРУЛ, дата внесения, наименование, адрес,
    ОКВЭД, дата ввода, критерий; в выписке завода с несколькими кодами
    поля читаются из куска текста после каждого кода;
  * организация: наименование (полное/сокращённое), адрес, ОГРН/ОГРНИП, ИНН —
    это документ самой организации (не проект), реквизиты — наши;
  * реквизиты выписки: номер, дата, статус сведений, орган выдачи и его адрес.

Слияние — через analyzer._merge_objects (тот же путь, что у ИИ: код →
объект, объект без кода по РНС получает код, второй не плодится), после
чего наименование/адрес/категория объекта берутся из выписки — она главнее
РНС и ИИ-пересказа (план 1.1: «после выписки — из выписки»).
"""
from __future__ import annotations

import re

_TITLE_RX = re.compile(r"выписк\w*\s+из\s+государственного\s+реестра\s+объектов", re.I)
_CODE_HEAD_RX = re.compile(r"код\s+объекта\s+в\s+государственном\s+реестре", re.I)
# свидетельство о постановке на учёт (форма до 2022 г.): «Свидетельство о
# постановке … на государственный учёт», код объекта в тексте
_CERT_RX = re.compile(r"свидетельств\w*\s+о\s+постановке[^\n]{0,120}"
                      r"(?:государственн\w+\s+уч[её]т|нвос)", re.I)
_HEAD_SPAN = 4000

_NUMBER_RX = re.compile(
    r"№\s*(?P<no>\d{3,})\s*по\s+состоянию\s+на\s*(?:\d{1,2}:\d{2}(?::\d{2})?\s*)?"
    r"(?P<date>\d{2}\.\d{2}\.\d{4})", re.I)
_STATUS_RX = re.compile(r"Сведения\s+о\s+включении\s+объекта\s+в\s+государственный\s+реестр:\s*"
                        r"Сведения\s+(?P<st>внесены|актуализированы|исключены)", re.I)
_AUTHORITY_RX = re.compile(r"^(?P<a>.{10,300}?)\s*\(\s*Полное\s+наименование\s+органа,\s+выдавшего\s+выписку",
                           re.I | re.S)
_AUTHORITY_ADDR_RX = re.compile(r"реестра\s+объектов\s+НВОС\s*\)\s*(?P<a>.{3,200}?)\s*\(\s*Адрес\s+места\s+нахождения",
                                re.I | re.S)
_ORG_BLOCK_RX = re.compile(r"о\s+создании\s+юридического\s+лица:\s*(?P<b>.*?)\s*\(\s*заполняется\s+в\s+случае",
                           re.I | re.S)
_IP_BLOCK_RX = re.compile(r"регистрации\s+индивидуального\s+предпринимателя:\s*(?P<b>.*?)\s*\(\s*заполняется\s+в\s+случае",
                          re.I | re.S)
# ИНН: сначала 12 знаков (ИП), потом 10, и ни цифры следом — иначе у ИП
# брались первые 10 цифр (ревью второго захода, A1-2)
_INN_RX = re.compile(r"Идентификационный\s+номер\s+налогоплательщика:\s*(?P<inn>\d{12}|\d{10})(?!\d)", re.I)
_CATEGORY_RX = re.compile(r",?\s*(?P<cat>IV|I{1,3}|[1-4])\s*категори", re.I)
_ERUL_RX = re.compile(r"Номер\s+в\s+ЕРУЛ:?\s*(?P<e>[A-ZА-Я]?\d{3}-\d{5}-\d{2}/\d{6,9}|\S{8,40})", re.I)
_REG_DATE_RX = re.compile(r"Дата\s+внесения\s+сведений\s+в\s+государственный\s+реестр:\s*(?P<d>\d{2}\.\d{2}\.\d{4})",
                          re.I)
# заголовок графы п. 2 — граница блока следующего объекта в выписке завода
# (ревью четвёртого захода, R3: кусок объекта N резался по позиции кода N+1
# и захватывал этот заголовок в адрес/критерий объекта N)
_CODE_HEAD_FULL = r"\d{1,2}\.\s*Код\s+объекта\s+в\s+государственном\s+реестре"
_CODE_HEAD_FULL_RX = re.compile(_CODE_HEAD_FULL, re.I)
_OBJECT_RX = re.compile(r"Наименование\s+и\s+адрес\s+места\s+нахождения\s+объекта:\s*(?P<b>.*?)\s*"
                        r"(?=\d{1,2}\.\s*Вид\s+деятельности|" + _CODE_HEAD_FULL + r"|$)", re.I | re.S)
_OKVED_RX = re.compile(r"дата\s+ввода\s+объекта\s+в\s+эксплуатацию:\s*(?P<okved>\d{2}(?:\.\d{1,2}){0,2})\s*"
                       r"(?P<name>[^\d]*?)\s*(?P<start>\d{2}\.\d{2}\.\d{4})?\s*"
                       r"(?=\d{1,2}\.\s*Абзац|" + _CODE_HEAD_FULL + r"|$)", re.I | re.S)
_CRITERIA_RX = re.compile(r"к\s+соответствующей\s+категории\s+негативного\s+воздействия:\s*"
                          r"(?P<c>(?:IV|I{1,3})\.\s*\d+\.(?:\s*\d+\))?)\s*(?P<t>.*?)\s*"
                          r"(?=Выписка\s+носит|ДОКУМЕНТ\s+ПОДПИСАН|" + _CODE_HEAD_FULL + r"|$)", re.I | re.S)
# начало адреса внутри «<наименование объекта>, <адрес>»: страна, индекс,
# регион («Свердловская обл.», «Республика Карелия», «Респ. Коми», «край»),
# район («Тосненский р-н»), населённый пункт (г., пос., пгт, с., дер.),
# города федерального значения; без них — улица/проспект/шоссе. Регион в
# имени объекта — общий случай выписки другого субъекта (ревью A1-6)
_ADDR_START_RX = re.compile(
    r",\s*(?=(?:Российская\s+Федерация\b|РФ\b|\d{6}\b|"
    r"г\.?\s|гор\.\s|город\s|пос\.\s|посёлок\s|поселок\s|пгт\.?\s|с\.\s|село\s|дер\.\s|деревня\s|"
    r"Санкт-Петербург|Москва|Севастополь|Республик\w|Респ\.|"
    r"[А-ЯЁ][а-яё-]+\s+(?:область|обл\.|край|район|р-н|АО|автономн)|Ленинградск|Московск|"
    r"ул\.?\s|улица\s|пр-кт|просп\.|проспект\s|наб\.?\s|набережная\s|ш\.\s|шоссе\s|пер\.?\s|переулок\s|"
    r"пл\.\s|площадь\s|б-р|бульвар\s|проезд\s|тер\.?\s|территория\s|промзона|пром\.?\s?зона))", re.I)
_ROMAN = {"1": "I", "2": "II", "3": "III", "4": "IV"}
# переносы внутри слов из PDF («феде-рального», «ок-руг») — склеиваем только
# известные слова адреса; «Санкт-Петербург», «северо-западный» не трогаем
_DEHYPH_WORDS = frozenset({
    "федерального", "округ", "округа", "муниципальный", "муниципальное", "муниципального",
    "внутригородское", "внутригородского", "образование", "образования", "значения",
    "территория", "набережная", "земельный", "участок", "улица", "проспект", "переулок",
    "городского", "городское", "поселение", "поселения", "район", "района", "область",
    "области", "города", "город", "сельское", "строительство", "строительства", "объекта",
    "обслуживания", "производственная", "площадка"})
_HYPH_RX = re.compile(r"([а-яё]+)-\s?([а-яё]+)")


def _flat(text: str) -> str:
    s = str(text or "").replace("\r", "").replace(" ", " ")
    s = re.sub(r"[ \t]*\n[ \t]*", " ", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def _dehyph(s: str) -> str:
    def _join(m: re.Match) -> str:
        joined = m.group(1) + m.group(2)
        return joined if joined.lower() in _DEHYPH_WORDS else m.group(0)
    return _HYPH_RX.sub(_join, s)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip(" ,;:")


def is_nvos_cert_doc(doc) -> bool:
    """Выписка из реестра объектов НВОС (или свидетельство о постановке на
    учёт): заголовок в начале текста и графа «Код объекта в государственном
    реестре» / код объекта в тексте."""
    text = getattr(doc, "text", "") or ""
    if not text.strip():
        return False
    head = _flat(text[:_HEAD_SPAN])
    if _TITLE_RX.search(head) and _CODE_HEAD_RX.search(_flat(text)):
        return True
    if _CERT_RX.search(head):
        from ecodoc.core import nvos
        return bool(nvos.find_all(text))
    return False


def _split_object(block: str) -> tuple[str, str]:
    """«Строительство объекта бытового обслуживания, г. Санкт-Петербург, …»
    → (наименование, адрес). Адрес начинается с первого элемента-региона
    (город, индекс, область); без него — всё наименование, адрес пуст."""
    b = _clean(block)
    m = _ADDR_START_RX.search(b)
    if not m:
        return b, ""
    return _clean(b[:m.start()]), _clean(b[m.end():])


def _object_starts(flat: str, codes: list[str]) -> list[int]:
    """Начала блоков объектов выписки завода: заголовок графы «N. Код объекта
    в государственном реестре…», стоящий перед кодом (после предыдущего
    кода); без заголовка — позиция самого кода."""
    pos: list[int] = []
    for c in codes:
        m = re.search(re.escape(c), flat)
        pos.append(m.start() if m else len(flat))
    heads = [m.start() for m in _CODE_HEAD_FULL_RX.finditer(flat)]
    starts: list[int] = []
    for i, p in enumerate(pos):
        prev = pos[i - 1] if i else -1
        before = [h for h in heads if prev < h < p]
        starts.append(before[-1] if before else p)
    return starts


def _org_from_block(block: str, individual: bool = False) -> dict:
    """Реквизиты заявителя из п. 4 (ЮЛ) или п. 6 (ИП) выписки: наименование
    (полное и сокращённое), адрес, ОГРН/ОГРНИП — последние 13/15 цифр блока."""
    b = _clean(block)
    out: dict = {}
    if not b or b in ("-", "—", "–"):
        return out
    m = re.search(r",?\s*(?P<ogrn>\d{15}|\d{13})\s*$", b)
    if m:
        out["ogrn"] = m.group("ogrn")
        b = _clean(b[:m.start()])
    if individual:
        # как в parsers/egrul для ЕГРИП: «Индивидуальный предприниматель <ФИО>»,
        # краткое «ИП Фамилия И.О.»; is_individual у Organization — по ИНН
        parts = [p.strip() for p in b.split(",", 1)]
        fio = re.sub(r"^(?:ИП|Индивидуальный\s+предприниматель)\s+", "", parts[0], flags=re.I).strip()
        out["name"] = f"Индивидуальный предприниматель {fio}" if fio else ""
        out["individual"] = True
        if len(parts) > 1:
            out["address"] = _clean(parts[1])
        return out
    # наименования — в кавычках: «ОБЩЕСТВО … "РОМАШКА", ООО "РОМАШКА", адрес»
    m = re.match(r'^(?P<full>.+?["«“][^"«»“”]+["»”])\s*,\s*(?P<short>[^,]*?["«“][^"«»“”]+["»”])'
                 r'\s*,?\s*(?P<rest>.*)$', b)
    if m:
        out["name"] = _clean(m.group("full"))
        out["short_name"] = _clean(m.group("short"))
        out["address"] = _clean(m.group("rest"))
    else:
        parts = [p.strip() for p in b.split(",", 1)]
        out["name"] = parts[0]
        if len(parts) > 1:
            out["address"] = _clean(parts[1])
    return out


def extract(doc) -> dict | None:
    """Выписка → {number, date, status, authority, authority_address,
    organization{name, short_name, address, ogrn, inn}, objects[{code,
    category, erul, registry_date, name, address, okved, okved_name,
    start_date, criteria, criteria_text}], _src}. None — не выписка."""
    if doc is None or not is_nvos_cert_doc(doc):
        return None
    pages = list(getattr(doc, "pages", None) or [getattr(doc, "text", "") or ""])
    flat = _dehyph(_flat("\n".join(p or "" for p in pages)))
    from ecodoc.core import nvos
    codes = nvos.find_all(flat)
    rec: dict = {"number": "", "date": "", "status": "", "authority": "",
                 "authority_address": "", "organization": {}, "objects": [],
                 "_src": getattr(getattr(doc, "path", None), "name", "") or ""}
    m = _NUMBER_RX.search(flat)
    if m:
        rec["number"], rec["date"] = m.group("no"), m.group("date")
    m = _STATUS_RX.search(flat)
    if m:
        rec["status"] = m.group("st").lower()
    m = _AUTHORITY_RX.search(flat)
    if m:
        rec["authority"] = _clean(m.group("a"))
    m = _AUTHORITY_ADDR_RX.search(flat)
    if m:
        rec["authority_address"] = _clean(m.group("a"))
    org: dict = {}
    m = _ORG_BLOCK_RX.search(flat)
    if m:
        org.update(_org_from_block(m.group("b")))
    if not org.get("name"):
        m = _IP_BLOCK_RX.search(flat)
        if m:
            org.update(_org_from_block(m.group("b"), individual=True))
    m = _INN_RX.search(flat)
    if m:
        org["inn"] = m.group("inn")
    if org.get("individual") and org.get("name"):
        from ecodoc.core.sanitize_records import suggest_short_name
        org["short_name"] = suggest_short_name(org["name"], org.get("inn") or "0" * 12)
    rec["organization"] = org
    # куски текста по кодам: у выписки на один объект — весь текст; у завода
    # блок объекта начинается с заголовка графы «N. Код объекта в
    # государственном реестре…» перед его кодом (нет заголовка — с кода)
    spans: list[tuple[str, str]] = []
    if len(codes) <= 1:
        spans = [(codes[0] if codes else "", flat)]
    else:
        starts = _object_starts(flat, codes)
        for i, c in enumerate(codes):
            end = starts[i + 1] if i + 1 < len(starts) else len(flat)
            spans.append((c, flat[starts[i]:end]))
    for code, seg in spans:
        if not code:
            continue
        o: dict = {"code": code, "category": "", "erul": "", "registry_date": "",
                   "name": "", "address": "", "okved": "", "okved_name": "",
                   "start_date": "", "criteria": "", "criteria_text": ""}
        after = seg[seg.find(code) + len(code):][:200] if code in seg else seg[:200]
        m = _CATEGORY_RX.match(after) or _CATEGORY_RX.search(after)
        if m:
            cat = m.group("cat").upper()
            o["category"] = _ROMAN.get(cat, cat)
        m = _ERUL_RX.search(seg)
        if m:
            o["erul"] = m.group("e").strip(" .,;")
        m = _REG_DATE_RX.search(seg)
        if m:
            o["registry_date"] = m.group("d")
        m = _OBJECT_RX.search(seg)
        if m:
            o["name"], o["address"] = _split_object(m.group("b"))
        m = _OKVED_RX.search(seg)
        if m:
            o["okved"] = m.group("okved")
            o["okved_name"] = _clean(m.group("name"))
            o["start_date"] = m.group("start") or ""
        m = _CRITERIA_RX.search(seg)
        if m:
            o["criteria"] = _clean(m.group("c"))
            o["criteria_text"] = _clean(m.group("t"))
        rec["objects"].append(o)
    return rec


def _label(o) -> str:
    return (getattr(o, "code", "") or getattr(o, "name", "") or getattr(o, "address", "") or "объект")[:80]


def _foreign_doubt(rec: dict, inn_doc: str, inn_own: str, src: str, rep) -> None:
    """Выписка выдана другому лицу: объект не заводится, сомнение с кодом и
    именем объекта — экологу видно, что пришло и почему не взято."""
    from ecodoc.ai.analyzer import Rejected
    org = rec.get("organization") or {}
    who = org.get("short_name") or org.get("name") or "—"
    for o in rec.get("objects") or []:
        if not o.get("code"):
            continue
        rep.doubts.append(Rejected(
            f"объект {o['code']} (выписка № {rec.get('number') or '—'})",
            f"{o.get('name') or '—'}"[:120],
            f"выписка выдана другому лицу ({who}, ИНН {inn_doc}; ИНН базы {inn_own}) — "
            f"объект {o['code']} не заведён, реквизиты и ОКВЭД не взяты; проверьте, та ли это площадка",
            src))


def _dkey(s: str) -> tuple[int, int, int]:
    """«04.09.2026» → (2026, 9, 4); пусто/мусор → (0, 0, 0)."""
    m = re.match(r"^\s*(\d{2})\.(\d{2})\.(\d{4})\s*$", str(s or ""))
    return (int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else (0, 0, 0)


def _version(ctx, code: str, rec: dict) -> str:
    """Что эта выписка для объекта с кодом относительно уже хранящейся в
    extra.nvos_extracts[код]: «first» — первая, «same_doc» — тот же номер
    (повторная загрузка), «newer» — «по состоянию на» позже, «older» — не
    позже (та же дата или раньше: вторая выписка не главнее первой)."""
    by_code = ctx.extra.get("nvos_extracts") if isinstance(ctx.extra.get("nvos_extracts"), dict) else {}
    prev = by_code.get(code) if isinstance(by_code.get(code), dict) else None
    if not prev:
        return "first"
    if prev.get("number") and prev.get("number") == rec.get("number"):
        return "same_doc"
    return "newer" if _dkey(rec.get("date")) > _dkey(prev.get("date")) else "older"


def _store_extract(ctx, rec: dict, src: str, winners: set[str] | None = None) -> None:
    """extra.nvos_extracts = {код: {number, date, status, authority, …,
    criterion, start_date, okved, src}} — по выписке на каждый объект
    (завод; ревью A1-4). Запись по коду меняется только той выпиской, что
    пошла в поля объекта (winners: первая, повтор той же, более поздняя
    «по состоянию на»; ревью четвёртого захода, R6 — хранилища расходились).
    extra.nvos_extract — совместимая сводка: выписка первого кода из
    nvos_extracts (та же, что по коду) с объединённым списком codes."""
    head = {k: rec.get(k, "") for k in ("number", "date", "status", "authority", "authority_address")}
    # адрес заявителя — справочно (в organization не пишется, см. merge_into)
    org_rec = rec.get("organization") or {}
    head["organization_address"] = str(org_rec.get("address") or "")
    # реквизиты заявителя по выписке — справочно, для сверки карточки организации
    # с документом самой организации (core/org_guard.requisites_problems: ОГРН
    # 1147847124006 Техностроя из чужого договора при выписке № 14671345 с
    # 1237800113671 — ревизия 28.10.2026 волна 2, К1; волна B, зона O)
    for k in ("inn", "ogrn", "name", "short_name"):
        head[f"organization_{k}"] = str(org_rec.get(k) or "")
    by_code = ctx.extra.get("nvos_extracts") if isinstance(ctx.extra.get("nvos_extracts"), dict) else {}
    for o in rec.get("objects") or []:
        code = o.get("code") or ""
        if not code:
            continue
        if winners is not None and code not in winners and isinstance(by_code.get(code), dict):
            continue                             # старая выписка — хранится более новая
        by_code[code] = dict(head, criterion=o.get("criteria", ""), criterion_text=o.get("criteria_text", ""),
                             start_date=o.get("start_date", ""), okved=o.get("okved", ""),
                             okved_name=o.get("okved_name", ""), erul=o.get("erul", ""),
                             registry_date=o.get("registry_date", ""), src=src)
    ctx.extra["nvos_extracts"] = by_code
    codes = [x.get("code") for x in (rec.get("objects") or []) if x.get("code")]
    info = ctx.extra.get("nvos_extract") if isinstance(ctx.extra.get("nvos_extract"), dict) else None
    all_codes = list(dict.fromkeys(list((info or {}).get("codes") or []) + codes))
    lead = by_code.get(all_codes[0]) if all_codes else None
    if not isinstance(lead, dict):
        return
    info = dict(lead)
    info["codes"] = all_codes
    ctx.extra["nvos_extract"] = info


def merge_into(ctx, rec: dict, src: str, rep=None) -> dict:
    """Выписка → ctx.objects / ctx.organization / ctx.extra['nvos_extracts'].

    Сначала — чья выписка: ИНН документа ≠ ИНН базы (оба заданы) — чужая
    (на одной площадке лежат документы двух лиц, 0.3: два комплекта
    протоколов генподрядчика и заказчика): объект НЕ заводится и не сливается с
    объектом РНС, имя/адрес/ОКВЭД не трогаются — одно сомнение на код
    (ревью второго захода, A1-1). Своя/первая выписка: объект через
    analyzer._merge_objects (код → объект; объект без кода по РНС получает
    код), затем наименование, адрес и категория — из выписки поверх РНС/ИИ
    (она главнее; замена видна в отчёте приёма; замок поля — по объекту),
    ЕРУЛ, дата внесения, критерий, орган выдачи — в новые поля объекта;
    статус «подлежит постановке» снимается, «сведения исключены» —
    помечается. Реквизиты заявителя → организация; ОКВЭД объекта →
    organization.okved (если пусто)."""
    from ecodoc.ai.analyzer import (Accepted, Conflict, ExtractionReport, Rejected,
                                    _merge_objects, _merge_org_fields, lock_text_field,
                                    text_field_lock)
    if rep is None:
        rep = ExtractionReport()
    out = {"added": 0, "rep": rep, "objects": [], "foreign": False}
    if not rec:
        return out
    if not isinstance(getattr(ctx, "extra", None), dict):
        ctx.extra = {}
    org = dict(rec.get("organization") or {})
    inn_doc = str(org.get("inn") or "").strip()
    inn_own = str(getattr(ctx.organization, "inn", "") or "").strip()
    if inn_doc and inn_own and inn_doc != inn_own:
        out["foreign"] = True
        _foreign_doubt(rec, inn_doc, inn_own, src, rep)
        foreign = ctx.extra.get("nvos_extracts_foreign") \
            if isinstance(ctx.extra.get("nvos_extracts_foreign"), list) else []
        foreign.append({"number": rec.get("number", ""), "date": rec.get("date", ""), "inn": inn_doc,
                        "organization": org.get("short_name") or org.get("name") or "",
                        "codes": [x.get("code") for x in (rec.get("objects") or []) if x.get("code")],
                        "src": src})
        ctx.extra["nvos_extracts_foreign"] = foreign
        return out
    old_labels = {id(o): _label(o) for o in ctx.objects}
    _guard_unregistered(ctx, rec, src, rep)
    winners: set[str] = set()
    for o in rec.get("objects") or []:
        code = o.get("code") or ""
        if not code:
            continue
        # вторая выписка на ТОТ ЖЕ объект: более поздняя «по состоянию на»
        # главнее (поля обновляются, видно в отчёте), иначе расхождения —
        # конфликт, не замена молча (ревью A1-3, R6)
        ver = _version(ctx, code, rec)
        newer = ver == "newer"
        if ver != "older":
            winners.add(code)
        upd = (f" (обновлено по выписке № {rec.get('number') or '—'}"
               + (f" от {rec['date']}" if rec.get("date") else "") + ", было: «{cur}»)")
        before = len(ctx.objects)
        _merge_objects(ctx, {"objects": [{"code": code, "name": o.get("name") or "",
                                          "address": o.get("address") or "",
                                          "category": o.get("category") or ""}]},
                       src, rep, kind="nvos_cert")
        target = next((x for x in ctx.objects if x.code == code), None)
        if target is None:
            continue
        out["added"] += max(0, len(ctx.objects) - before)
        out["objects"].append(target)
        # наименование/адрес/категория — из выписки поверх РНС и ИИ-пересказа
        for attr in ("name", "address", "category"):
            val = str(o.get(attr) or "").strip()
            cur = str(getattr(target, attr, "") or "").strip()
            if not val or cur == val:
                if val:
                    lock_text_field(ctx, attr, src, "nvos_cert", obj=target)
                continue
            lock = text_field_lock(ctx, attr, obj=target)
            if cur and lock and lock.get("kind") == "nvos_cert" and lock.get("src") != src and not newer:
                # две выписки на ОДИН объект с разными значениями — конфликт,
                # не замена молча
                rep.conflicts.append(Conflict(f"объект {code}.{attr}", cur, val, src))
                continue
            setattr(target, attr, val)
            lock_text_field(ctx, attr, src, "nvos_cert", obj=target)
            rep.accepted.append(Accepted(f"объект {code}.{attr}", val[:160]
                                         + ((upd.format(cur=cur[:80]) if newer
                                             else f" (заменено по выписке, было: «{cur[:80]}»)") if cur else ""), src))
        for attr, val in (("erul", o.get("erul")), ("registry_date", o.get("registry_date")),
                          ("criteria", o.get("criteria")), ("issued_by", rec.get("authority"))):
            val = str(val or "").strip()
            cur = str(getattr(target, attr, "") or "").strip()
            if not val or cur == val:
                continue
            if cur and ver == "older":
                # вторая выписка не новее хранящейся — расхождение видно, поле цело
                rep.conflicts.append(Conflict(f"объект {code}.{attr}", cur, val, src))
                continue
            setattr(target, attr, val)
            rep.accepted.append(Accepted(f"объект {code}.{attr}", val[:120]
                                         + (upd.format(cur=cur[:80]) if cur and newer else ""), src))
        st = str(rec.get("status") or "")
        if st == "исключены":
            target.status = "сведения исключены из реестра"
            rep.doubts.append(Rejected(f"объект {code}.status", target.status,
                                       "по выписке сведения об объекте исключены из реестра", src))
        elif "подлежит" in str(getattr(target, "status", "") or "").lower():
            target.status = ""
        # ОКВЭД объекта = основной вид деятельности организации на объекте
        okved = str(o.get("okved") or "").strip()
        if okved:
            cur = str(getattr(ctx.organization, "okved", "") or "").strip()
            if not cur:
                ctx.organization.okved = okved
                ctx.provenance["okved"] = {"src": src, "by": "text"}
                rep.accepted.append(Accepted("organization.okved", okved
                                             + (f" ({o.get('okved_name')})" if o.get("okved_name") else ""), src))
            elif cur != okved:
                rep.conflicts.append(Conflict("organization.okved", cur, okved, src))
    # пометки автоподбора ОКТМО были на объект без кода — тот же объект
    marks = ctx.extra.get("oktmo_auto")
    if isinstance(marks, list):
        for ob in ctx.objects:
            old = old_labels.get(id(ob))
            new = _label(ob)
            if old and old != new:
                for mrk in marks:
                    if isinstance(mrk, dict) and mrk.get("object") == old:
                        mrk["object"] = new
    # реквизиты заявителя — документ самой организации (ИНН совпал или база
    # пуста). Адрес заявителя в организацию НЕ пишется: в выписке он урезан
    # («г Санкт-Петербург, Песочная наб, д 40 литера А, помещ 18-Н» — без
    # индекса, МО и офиса), а адрес организации по плану 1.1 — из карточки
    # реквизитов/ЕГРЮЛ; записанный первым, он превращал полный адрес в
    # конфликт (ревью четвёртого захода, R5). Хранится справочно в
    # extra.nvos_extract(s).organization_address
    if org:
        _merge_org_fields(ctx, {k: v for k, v in org.items() if k in
                                ("name", "short_name", "inn", "ogrn")},
                          {}, src, rep, doc_type="выписка из реестра объектов НВОС")
    _store_extract(ctx, rec, src, winners)
    return out


def _guard_unregistered(ctx, rec: dict, src: str, rep) -> None:
    """Объект без кода (стройка по РНС) и выписка с новыми кодами: код
    достаётся объекту РНС только когда выписка на ОДИН объект и это та же
    площадка (sanitize_records.same_site_problem: кадастр/адрес/наименование).
    Выписка завода на несколько объектов или на другой участок — новые
    объекты заводятся рядом, объект РНС остаётся, сомнение видно (ревью
    четвёртого захода, R4: стройка превращалась в «Цех № 1», а кадастр, №
    РНС и ОКТМО стройки оставались на цехе). Без данных для сравнения (ни
    адреса, ни имени в выписке) — как раньше."""
    from ecodoc.ai.analyzer import Accepted, Rejected
    from ecodoc.core.models import NVOSObject
    from ecodoc.core.sanitize_records import same_site_problem
    free = [x for x in ctx.objects if not str(getattr(x, "code", "") or "").strip()]
    objs = [o for o in (rec.get("objects") or []) if o.get("code")]
    missing = [o for o in objs if not any(getattr(x, "code", "") == o["code"] for x in ctx.objects)]
    if not free or not missing:
        return
    org = getattr(ctx, "organization", None)
    org_name = " ".join(str(getattr(org, a, "") or "") for a in ("name", "short_name"))

    def _new(o: dict, prefill: bool) -> None:
        ob = NVOSObject(code=o["code"], region_code=o["code"].split("-")[0])
        ctx.objects.append(ob)
        rep.accepted.append(Accepted("objects[].code", o["code"], src))
        if prefill:
            for attr in ("name", "address", "category"):
                val = str(o.get(attr) or "").strip()
                if val:
                    setattr(ob, attr, val)
                    rep.accepted.append(Accepted(f"объект {o['code']}.{attr}", val[:160], src))

    if len(objs) > 1:
        for o in missing:
            _new(o, prefill=False)
        codes = ", ".join(o["code"] for o in objs)
        n = len(objs)
        word = "объект" if n % 10 == 1 and n % 100 != 11 else \
            "объекта" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "объектов"
        for f in free:
            what = f"{getattr(f, 'name', '') or getattr(f, 'cadastral', '') or '—'}"[:120]
            rep.doubts.append(Rejected(
                f"объект (без кода НВОС) «{_label(f)}»", what,
                f"выписка на {n} {word} ({codes}) — стройка по РНС № "
                f"{getattr(f, 'permit_number', '') or '—'}"
                + (f" (кадастр {f.cadastral})" if getattr(f, "cadastral", "") else "")
                + " ни с одним из них не сопоставлена; объект оставлен отдельно, "
                  "объедините вручную (вкладка ОБЪЕКТ)", src))
        return
    o = missing[0]
    if not (str(o.get("name") or "").strip() or str(o.get("address") or "").strip()):
        return                                   # сравнивать не с чем — как раньше
    probe = NVOSObject(code=o["code"], name=str(o.get("name") or "").strip(),
                       address=str(o.get("address") or "").strip())
    if not same_site_problem(probe, free[0], org_name):
        return                                   # та же площадка — объект РНС получает код
    _new(o, prefill=True)                        # другой участок: сомнение даст _absorb_unregistered


def render_lines(rec: dict, src_name: str) -> list[str]:
    out = []
    head = f"  ▸ {src_name} — выписка № {rec.get('number') or '—'}" + \
        (f" от {rec['date']}" if rec.get("date") else "") + \
        (f", {rec['authority'][:70]}" if rec.get("authority") else "")
    out.append(head)
    for o in rec.get("objects") or []:
        out.append(f"      объект {o.get('code')}: {o.get('category') or '—'} категория, "
                   f"{(o.get('name') or '—')[:60]}; {(o.get('address') or '—')[:80]}"
                   + (f"; ЕРУЛ {o['erul']}" if o.get("erul") else "")
                   + (f"; внесён {o['registry_date']}" if o.get("registry_date") else "")
                   + (f"; критерий {o['criteria']}" if o.get("criteria") else "")
                   + (f"; ОКВЭД {o['okved']}" if o.get("okved") else ""))
    org = rec.get("organization") or {}
    if org:
        out.append(f"      заявитель: {(org.get('short_name') or org.get('name') or '—')[:60]}"
                   + (f", ИНН {org['inn']}" if org.get("inn") else "")
                   + (f", ОГРН {org['ogrn']}" if org.get("ogrn") else "")
                   + (f"; адрес по выписке (справочно): {org['address'][:80]}" if org.get("address") else ""))
    return out


__all__ = ["extract", "is_nvos_cert_doc", "merge_into", "render_lines"]
