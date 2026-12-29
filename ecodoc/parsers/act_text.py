"""ЭКО.DOC."""
from __future__ import annotations

import re

from ecodoc.parsers import act_fields


_HEAD_RX = re.compile(
    r"(?:\bакт\b|\bakt\b|\bакта\b)[^\n]{0,60}(?:при[её]ма[\s\-]*передачи|передачи|"
    r"утилизац|обезвреж|размещен|сдачи)[^\n]{0,40}отход|"
    r"справк\w*[^\n]{0,40}(?:об?\s+(?:утилизации|обезвреживании|размещении|передаче|захоронении)|"
    r"о движении|о\s+при[её]ме)[^\n]{0,40}отход|"
    r"акт[^\n]{0,40}о\s+(?:приёме|приеме)\s+отход", re.I)













_NOTE_ML = (r"\bсправк\w*[^\n]{0,40}\n[^\S\n]*(?:об?\s+(?:утилизац|обезвреж|размещени|передач|"
            r"захоронени)\w*|о\s+(?:движении|при[её]ме))[^\n]{0,60}?(?:\n[^\n]{0,40}?)?отход")
_HEAD_ML_RX = re.compile(
    r"(?:\bакт\b|\bakt\b|\bакта\b)[^\n]{0,60}\n(?:[^\n]{0,60}\n)?[^\n]{0,60}?"
    r"(?:при[её]ма[\s\-]*передачи|передачи|утилизац|обезвреж|размещен|сдачи)[^\n]{0,40}отход|"
    + _NOTE_ML, re.I)






_SERVICE_HEAD_RX = re.compile(
    r"(?:\bакт\b|\bakt\b)[^\n]{0,60}?(?:\n[^\n]{0,60}?)?"
    r"(?:сдачи[\s\-]*при[её]мки\s+(?:работ|услуг|оказанн|выполненн)|оказанн\w*\s+услуг|"
    r"выполненн\w*\s+работ|об\s+оказании\s+услуг)", re.I)
_WASTE_MARK_RX = re.compile(
    r"образовател\w*\s+отход|переда\w*[^.\n]{0,120}?отход|код\w*\s+(?:по\s+)?фкко|(?<![а-яё])фкко(?![а-яё])",
    re.I)
_SERVICE_SPAN = 1500


_EARLY_HEAD = 200

_NOT_ACT_RX = re.compile(r"акт\w*\s+(?:отбора|при[её]мки)\s+проб|акт\w*\s+отбора", re.I)





_SAMPLE_WORD_RX = re.compile(
    r"(?<![а-яё])(?:проб(?:ы|а|у|ам|ами|ах)?|образ(?:ец|ца|цы|цов|цу|цам|цами|цах)|сверк[аиу]?)(?![а-яё])",
    re.I)



_OTHER_DOC_RX = re.compile(
    r"(?:^|\n)[ \t]*(?:товарно[\s-]*)?транспортн\w*\s+накладн\w*[ \t]*(?=\n|$)", re.I)

_MONTH_ALT = (r"январ\w*|феврал\w*|март\w*|апрел\w*|ма[йя](?![а-яё])|июн\w*|июл\w*|август\w*|"
              r"сентябр\w*|октябр\w*|ноябр\w*|декабр\w*")





_PERIOD_RX = re.compile(
    r"(?:за\s+|период\w*\s*:\s*)(?P<q>[1-4]|IV|I{1,3})\s*(?:-?[йи]\s*)?(?:кв\.?|квартал\w*)\s*(?P<qy>\d{4})|"
    r"за\s+(?P<h>[12]|II|I)\s*(?:-?[ео]?е?\s*)?полугоди\w*\s*(?P<hy>\d{4})|"
    r"(?:за\s+|период\w*\s*:?\s*)(?P<r1>" + _MONTH_ALT + r")\s*[-–—]\s*(?P<r2>" + _MONTH_ALT + r")\s*"
    r"(?P<ry>\d{4})|"
    r"за\s+(?P<m>" + _MONTH_ALT + r")\s+(?P<my>\d{4})|"
    r"за\s+(?P<y>\d{4})\s*(?:г\.|год)", re.I)
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4"}
_MONTH_STEMS = (("январ", 1), ("феврал", 2), ("март", 3), ("апрел", 4), ("ма", 5), ("июн", 6),
                ("июл", 7), ("август", 8), ("сентябр", 9), ("октябр", 10), ("ноябр", 11), ("декабр", 12))
_MONTH_NAMES = ("", "январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август",
                "сентябрь", "октябрь", "ноябрь", "декабрь")
_DATE_RX = re.compile(r"\b(\d{1,2}\.\d{2}\.\d{4})\b")
_CARRIER_RX = re.compile(r"передан[оыа]?\s+(?P<c>[^\n(]{3,120}?)\s*\(\s*перевозчик", re.I)
_RECEIVER_AFTER_GRORO_RX = re.compile(
    r"в\s+ГРОРО\s*\)\s*(?P<r>[^\n(]{3,120}?)\s*\(\s*лиценз", re.I)
_RECEIVER_BEFORE_LIC_RX = re.compile(
    r"(?P<r>(?:ООО|АО|ЗАО|ПАО|ОАО|НАО|МУП|ГУП|ФГУП|ИП|000|OOO|3АО)\s*[«\"][^»\"\n]{2,80}[»\"])"
    r"\s*\(\s*лиценз", re.I)
_LICENSE_RX = re.compile(r"\(\s*лицензи\w*\s*(?P<l>[^)\n]{4,80}?)\s*\)", re.I)
_OPERATION_RX = re.compile(r"с\s+целью\s+(?P<op>[а-яё/\s]{5,60}?)\s+(?:на|в)\b", re.I)
_OP_WORDS = {"размещения": "размещение", "утилизации": "утилизация",
             "обезвреживания": "обезвреживание", "захоронения": "захоронение",
             "хранения": "хранение", "обработки": "обработка",
             "накопления": "накопление", "транспортирования": "транспортирование"}



_ROW_OPS = (("утил", "утилизация"), ("обезвреж", "обезвреживание"), ("размещ", "размещение"),
            ("захорон", "захоронение"), ("обработ", "обработка"))
_ROW_OPS_MINOR = ("сбор", "транспорт", "накоплен")




_ORG_FORM = (r"ООО|ОАО|ЗАО|ПАО|НАО|АО|МУП|ГУП|ФГУП|000|OOO|3АО|"
             r"обществ[оаеуом]{0,2}\s+с\s+ограниченной\s+ответственностью|акционерн\w+\s+обществ\w*")
_ORG_RX = re.compile(
    r"(?<![а-яёa-z\d])(?P<f>" + _ORG_FORM + r")\s*[«\"“”„'’]{1,2}\s*(?P<n>[^«»\"“”„'’\n]{2,80}?)\s*[»\"“”'’]{1,2}",
    re.I)


_ROLE = r"(?P<role>при[её]мщик|получател|полигон|исполнител|принимающ|оператор|перевозчик|образовател)"
_ROLE_BEFORE_RX = re.compile(_ROLE + r"[а-яё]*(?:\s+отход\w*)?(?:\s*\([^()]{0,30}\))?\s*[:\-–—]?\s*$", re.I)
_ROLE_AFTER_RX = re.compile(r"[^.;]{0,60}?(?:далее|в\s+дальнейшем)[^.;«»]{0,40}?" + _ROLE, re.I)
_ADDRESSEE_RX = re.compile(r"переда\w*\s+(?:в\s+адрес|в\s+собственность)\s*$", re.I)


_DOC_TOTAL_RX = re.compile(
    r"общей\s+массой\s+(?P<m>\d+(?:[.,]\d+)?)\s*(?:\([^)]{0,120}\))?\s*(?:тонн\w*|т\.?)\s*,?\s*"
    r"что\s+составляет\s+(?P<v>\d+(?:[.,]\d+)?)\s*(?:\([^)]{0,120}\))?\s*"
    r"(?:метр\w*\s+кубическ\w*|куб\w*\.?\s*м|м\s*[3³])", re.I)


_FKKO_RX = re.compile(r"(?<![\d.,:])(\d[  ]?\d{2}[  ]?\d{3}[  ]?\d{2}[  ]?\d{2}[  ]?\d)(?![\d.,:])")



_FKKO_LOOSE_RX = re.compile(r"(?<![\d.,:])(?<!\d[  ])(\d(?:[  ]?\d){10})(?![\d.,:])(?![  ]\d)")

_TOTAL_LINE_RX = re.compile(r"^\s*(?:итого|всего|ит[а-яё]{0,3}\s*:)", re.I)

_CELL_RX = re.compile(r"[-−–]?[\dоОoO]{1,6}(?:[.,][\dоОoOнН]{1,4})?")
_MINUS = "-−–"


_NUM_DEC_RX = re.compile(r"(?<![\d.,:а-яa-z])(\d{1,3}(?:[  ]\d{3})*[.,]\d{1,4}|\d+[.,]\d{1,4})(?![\d.,:])")
_NUM_INT_RX = re.compile(r"(?<![\d.,:№])(\d{2,6})(?![\d.,:])")

_MASS_UNIT_RX = re.compile(r"(?<![\d.,:а-яa-z])(\d{1,3}(?:[  ]\d{3})*[.,]\d{1,4}|\d+[.,]\d{1,4}|\d+)"
                           r"\s*(?:т\.?(?![а-яё/])|тонн\w*|t\b)", re.I)
_VOLUME_UNIT_RX = re.compile(r"(?<![\d.,:])(\d+(?:[.,]\d+)?)\s*(?:м\s*[3³]|куб)", re.I)


_KG_AFTER_RX = re.compile(r"\s*(?:кг(?![а-яё])|руб|р\.|₽)", re.I)



_TONNE_HEAD_RX = re.compile(
    r"(?:масс\w*|кол[\s.\-]*во|количеств\w*)[^\n]{0,25}?(?:\(\s*в\s+тоннах\s*\)|в\s+тоннах|\(\s*т\.?\s*\)|"
    r",\s*т\.?(?![а-яё])|\(\s*тонн\w*\s*\)|,\s*тонн\w*)", re.I)






_MONEY_HEAD_RX = re.compile(r"(?<![а-яё])(?:цен[аыуе]?|сумм[аыуе]?|стоимост\w*|руб\w*|ндс)(?![а-яё])", re.I)


_MONEY_COL_RX = re.compile(
    r"(?P<q>(?<![а-яё])(?:масс[аы]?|кол[\s.\-]*во|количеств[оа])(?![а-яё]))|"
    r"(?P<p>(?<![а-яё])цен[аыуе]?(?![а-яё]))|"
    r"(?P<s>(?<![а-яё])(?:сумм[аыуе]?|стоимост\w*)(?![а-яё]))|"
    r"(?P<v>(?<![а-яё])ндс(?![а-яё]))|"
    r"(?P<o>(?<![а-яё])объ[её]м\w*)", re.I)
_TONNE_COL_RX = re.compile(r"\(\s*т\.?\s*\)|,\s*т\.?(?![а-яё])|тонн|(?<![а-яё])тн(?![а-яё])", re.I)

_TABLE_HEAD_RX = re.compile(r"наименован|код\w*\s+(?:отход\w*\s+)?(?:по\s+)?фкко|(?<![а-яё])фкко", re.I)


_HEADER_WORDS_RX = re.compile(r"наименован|код\s+отход|фкко|кол[\s.-]*(?:во|ичество)|класс|"
                              r"опасност|размещени\w*\s*/|утилизац\w*\s*$|№\s*п/п|n/n|п/п|"
                              r"масса|тонн|ед\.?\s*изм", re.I)
_ADDRESS_LINE_RX = re.compile(r"адрес|кадастров|инн\b|кпп\b|огрн|р/с|к/с|бик\b|\bтел", re.I)



_NOT_ACT_KINDS = frozenset({
    "oos", "pnoolr", "pos", "permit", "ndv", "expertise", "hearings", "protocol_kha",
    "biotest", "passport", "journal", "contract", "license", "egrul", "nvos_cert",
    "declaration", "pek_report", "pek_program", "inventory_waste", "inventory_air",
    "recultivation", "noise", "payment",

    "survey"})
_HEAD_SPAN = 3000


def _is_header_line(ln: str) -> bool:
    if _FKKO_RX.search(ln) or _NUM_DEC_RX.search(ln):
        return False
    if _HEAD_RX.search(ln):
        return True
    words = len({m.group(0).lower()[:5] for m in _HEADER_WORDS_RX.finditer(ln)})

    return words >= 2 or (words == 1 and len(ln) <= 30)










_FORM_RX = re.compile(
    r"(?<![а-яa-z])(?:образец|образца|шаблон|бланк)(?![а-яa-z])|"
    r"(?<![а-яa-z])(?:пример\w*|образ\w+)\s+заполнени|"
    r"типов\w+\s+форм|(?<![а-яa-z])форма\s+акта|\(\s*форма\s*\)|"
    r"(?:^|\n)[^\nа-яa-z\d]{0,5}форма[^\nа-яa-z\d]{0,5}(?=\n|$)", re.I)




_BLANK_DATE_RX = re.compile(
    r"«\s*_*\s*»|[\"“]\s*_+\s*[\"”]|20\s*_+\s*(?:г(?![а-яa-z])|год)|"
    r"_{2,}\s*20\d{0,2}\s*_*\s*(?:г(?![а-яa-z])|год)|(?<![а-яa-z])за\s*_{2,}", re.I)
_BLANK_NO_RX = re.compile(r"(?:№|(?<![а-яa-z])N[oо]?)\s*_{2,}", re.I)

_APPENDIX_RX = re.compile(r"приложени\w*", re.I)


_APPENDIX_LINE_RX = re.compile(r"(?:^|\n)[ \t]*приложени[ея]\s*(?:№|N[oо]?(?![а-яa-z])|\d)", re.I)

_CONTRACT_BODY_RX = re.compile(r"именуем\w*\s+(?:в\s+дальнейшем|далее)", re.I)
_APPENDIX_HEAD_MAX = 600
_FORM_SPAN = 400


_SENTENCE_RX = re.compile(
    r"(?<![а-яёa-z])(?:[а-яё]+[еёуюаяи]тся|подлеж[иа]т|долж(?:ен|на|но|ны)|явля[ею]т\w*|"
    r"подписыва[ею]т|составля[ею]т|оформля[ею]т|направля[ею]т|переда[её]т|"
    r"предоставля[ею]т|служит)(?![а-яёa-z])", re.I)

_CONTRACT_WORD_RX = re.compile(r"(?:договор|контракт|соглашени)\w*", re.I)


def _title_line(text: str, m: re.Match) -> bool:
    """Совпадение _HEAD_RX — строка-заголовок акта: стоит с начала строки (не
    пункт договора «7. АКТ ПРИЕМА-ПЕРЕДАЧИ ОТХОДОВ» — договор № N/26, л. 4 — и не
    слова в теле фразы «…стороны подписывают акт приема-передачи отходов») и
    сама не предложение («АКТ приема-передачи отходов оформляется ежеквартально.»,
    «…(заполняется Заказчиком)»)."""
    line_start = text.rfind("\n", 0, m.start()) + 1
    if re.search(r"[а-яёa-z\d]", text[line_start:m.start()], re.I):
        return False
    line_end = text.find("\n", m.end())
    return not _SENTENCE_RX.search(text[m.start(): len(text) if line_end < 0 else line_end])


def _service_head(text: str, limit: int | None = None):
    """ПЛ-16: заголовок «Акт сдачи-приёмки работ (услуг)» / «Акт оказанных
    услуг» / «Акт выполненных работ» строкой-заголовком (_title_line), под
    которым (_SERVICE_SPAN знаков) есть признак передачи отходов («Образователь
    отходов», «передал … отходы», «Код по ФККО») и таблица дала хотя бы одну
    строку с кодом ФККО и массой — акт передачи отходов (форма полигона,
    СПР_НС). Акт услуг без кодов и масс (Х-17) — None. limit — заголовок
    должен начинаться раньше этой позиции.

    Ревью ПЛ-16 (замечание 1): масса в тоннах должна быть названа — числом с
    «т/тонн» или графой «Масса (в тоннах)/Кол-во, т» (_TONNE_HEAD_RX); акт
    выполненных работ перевозчика, где код ФККО стоит в названии услуги, а
    числа строки — количество рейсов/м3, цена и сумма, — не акт передачи."""
    for m in _SERVICE_HEAD_RX.finditer(text):
        if limit is not None and m.start() >= limit:
            break
        if not _title_line(text, m):
            continue
        if not _WASTE_MARK_RX.search(text[m.end(): m.end() + _SERVICE_SPAN]):
            continue
        body = text[m.end(): m.end() + _SERVICE_SPAN + _HEAD_SPAN]
        flat = re.sub(r"\s*\n\s*", " ", body)
        if not (_MASS_UNIT_RX.search(flat) or _TONNE_HEAD_RX.search(flat)):
            continue
        if any(r.get("fkko") and r.get("mass_t") for r in parse_rows(body)):
            return m
    return None


def _ml_head(text: str, limit: int | None = None):
    """Заголовок акта в несколько строк (_HEAD_ML_RX) — только строкой-заголовком."""
    for m in _HEAD_ML_RX.finditer(text):
        if limit is not None and m.start() >= limit:
            break
        if _title_line(text, m) and not _SAMPLE_WORD_RX.search(m.group(0)):
            return m
    return None


def _find_head(text: str, limit: int | None = None):
    """Заголовок акта/справки о передаче отходов — самый ранний из: заголовка
    в одну строку (_HEAD_RX, как прежде), заголовка в несколько строк
    (_HEAD_ML_RX, строкой-заголовком) и акта сдачи-приёмки работ/услуг с
    таблицей отходов (_service_head). None — заголовка нет."""
    cands = []



    m = next((x for x in _HEAD_RX.finditer(text) if not _SAMPLE_WORD_RX.search(x.group(0))), None)
    if m and (limit is None or m.start() < limit):
        cands.append(m)
    lim = min([c.start() for c in cands], default=limit)
    ml = _ml_head(text, lim)
    if ml:
        cands.append(ml)
        lim = ml.start()
    s = _service_head(text, lim)
    if s:
        cands.append(s)
    return min(cands, key=lambda x: x.start()) if cands else None


def _title_heads(page: str) -> list:
    """Все строки-заголовки акта на листе (для актов-приложений, Х-16): в одну
    строку и в несколько строк; перекрывающиеся — один заголовок."""
    found = [m for m in _HEAD_RX.finditer(page) if _title_line(page, m)]
    found += [m for m in _HEAD_ML_RX.finditer(page) if _title_line(page, m)]
    found = [m for m in found if not _SAMPLE_WORD_RX.search(m.group(0))]
    out: list = []
    for m in sorted(found, key=lambda x: x.start()):
        if out and m.start() < out[-1].end():
            continue
        out.append(m)
    return out


def _other_doc_page(page: str) -> bool:
    """ПЛ-16: лист другого документа, подшитого за актом, — транспортная
    накладная (строка-заголовок «Транспортная накладная» и графа
    «Грузоотправитель»): код ФККО и объём груза в ней — не строки акта."""
    return bool(_OTHER_DOC_RX.search(page[:1500]) and re.search(r"грузоотправител", page, re.I))


def _contract_ref_date(joined: str, pos: int) -> bool:
    """Дата на позиции pos стоит сразу за «к договору/контракту № … от» — это
    дата ДОГОВОРА («АКТ приема-передачи отходов к договору № 91/25 от 15.12.2025»),
    датой акта она не считается. «По договору № 5 акт № 7 от 30.06.2026» — дата
    акта: между словом «договор» и «от» стоит слово «акт» (или другая дата)."""
    before = joined[max(0, pos - 140):pos]
    if not re.search(r"(?<![а-яa-z])от\s*[«\"]?\s*$", before, re.I):
        return False
    refs = list(_CONTRACT_WORD_RX.finditer(before))
    if not refs:
        return False
    gap = before[refs[-1].end():]
    return not (re.search(r"(?<![а-яa-z])(?:акт|akt|справк)", gap, re.I) or _DATE_RX.search(gap))


def _appendix_regions(doc) -> list[dict]:
    """Части документа под заголовками акта (акт-приложение к договору, Х-16):
    от строки-заголовка акта (_title_line) до заголовка следующего приложения
    («Приложение № …» с начала строки), следующего заголовка акта или конца
    документа; таблица акта может продолжаться на следующих листах.
    → [{"lead": текст перед заголовком — от шапки его приложения (не больше 400
    знаков), "parts": [(лист, текст)]}]; первый кусок начинается заголовком.
    Строки «код + масса» ВЫШЕ заголовка и в соседних приложениях («Перечень
    отходов … планируемое количество, т/год») в акт не входят."""
    pages = list(getattr(doc, "pages", None) or [getattr(doc, "text", "") or ""])
    regions: list[dict] = []
    cur: dict | None = None
    for i, page in enumerate(pages, 1):
        page = page or ""
        events = [(m.start(), 0, "title") for m in _title_heads(page)]
        for m in _APPENDIX_LINE_RX.finditer(page):
            start = m.start() + (1 if m.group(0).startswith("\n") else 0)


            if re.search(r"(?<![а-яa-z])к\s+акту", " ".join(page[start:start + 240].split("\n")[:2]), re.I):
                continue
            events.append((start, 1, "appendix"))
        pos, lead_from = 0, 0
        for start, _order, kind in sorted(events):
            if kind == "appendix" and cur is not None and cur["parts"] == [] \
                    and page[pos:start].count("\n") <= 2:


                continue
            if cur is not None and start > pos:
                cur["parts"].append((i, page[pos:start]))
            if kind == "title":
                cur = {"lead": page[lead_from:start][-_FORM_SPAN:], "parts": []}
                regions.append(cur)
            else:
                cur = None
                lead_from = start
            pos = start
        if cur is not None and pos < len(page):
            cur["parts"].append((i, page[pos:]))
    return [r for r in regions if r["parts"]]


def _blank_form(region: dict) -> bool:
    """Часть документа под заголовком акта — бланк/образец, а не акт: слова
    бланка рядом с заголовком (_FORM_RX: над ним от шапки приложения и в 400
    знаках от него) либо незаполненные реквизиты заголовка (дата-прочерк; номер-
    прочерк, когда рядом нет ни даты, ни периода) — в строке заголовка и двух
    строках под ней."""
    body = region["parts"][0][1]
    if _FORM_RX.search(region["lead"] + "\n" + body[:_FORM_SPAN]):
        return True
    near = "\n".join([ln for ln in body.split("\n") if ln.strip()][:3])[:400]
    if _BLANK_DATE_RX.search(near):
        return True
    return bool(_BLANK_NO_RX.search(near)) and not (_DATE_RX.search(near) or _PERIOD_RX.search(near))


def _appendix_acts(doc) -> list[dict]:
    """Заполненные акты-приложения документа: части под заголовками акта, которые
    не бланк и где есть таблица — хотя бы одна строка «код ФККО + масса»."""
    return [r for r in _appendix_regions(doc)
            if not _blank_form(r)
            and any(row.get("mass_t") for _pg, part in r["parts"] for row in parse_rows(part))]


def _name_is_act(name: str) -> bool:
    """Имя файла — первичного документа, хотя классификатор по слову «договор»
    отнёс его к договорам: «Акт приема-передачи отходов к договору № 5.pdf»,
    «Приложение 3 к договору 91-26 Акт приема-передачи отходов.pdf» — то же
    правило имени, что у гейта актов ИИ-пути (analyzer.not_primary_kind)."""
    try:
        from ecodoc.ai.analyzer import not_primary_kind
        return not_primary_kind(name)[0] == ""
    except Exception:
        return False


def _appendix_act(doc, head: str, m: re.Match, name: str) -> bool:
    """Акт, оформленный приложением к договору (Х-16): файл по имени — договор
    («Приложение № 3 к договору 91-26 Акт приема-передачи отходов.pdf», «Акт …
    к договору № 5.pdf») и/или над заголовком акта стоит шапка «Приложение № …
    к договору № … от …». Раньше такой акт текстом не разбирался вовсе (имя →
    contract, слово «договор» перед заголовком) и шёл только ИИ-путём.

    Признак первичного акта — по заголовку листа и данным, не по имени:
      * заголовок акта/справки — строкой-заголовком (_title_line): с начала
        строки (не пункт договора «7. АКТ ПРИЕМА-ПЕРЕДАЧИ ОТХОДОВ» и не слова в
        теле фразы) и не предложение («Акт … оформляется ежеквартально.»);
      * перед заголовком — только шапка приложения (не дальше 600 знаков, без
        преамбулы самого договора «именуемое в дальнейшем»); если слова
        «договор» перед заголовком нет — файл должен называться актом
        (правило имени гейта актов) или приложением;
      * это не образец/бланк (_blank_form: «Форма», «Образец», «Пример
        заполнения» рядом с заголовком, незаполненные «№ ___ от «__» ____ 20__ г.»);
      * ПОД заголовком акта, до следующего приложения, есть таблица — хотя бы
        одна строка с кодом ФККО и массой (_appendix_acts): строки соседнего
        приложения («Перечень отходов … планируемое количество») — не акт."""
    if not _title_line(head, m):
        return False
    before = head[:m.start()]
    if re.search(r"договор", before, re.I):
        if len(before.strip()) > _APPENDIX_HEAD_MAX or not _APPENDIX_RX.search(before) \
                or _CONTRACT_BODY_RX.search(before):
            return False
    elif not (_name_is_act(name) or _APPENDIX_RX.search(name) or _APPENDIX_RX.search(before)):
        return False
    return bool(_appendix_acts(doc))


def _act_mode(doc) -> str:
    """Каким путём разбирается документ: 'act' — акт/справка о передаче отходов
    (заголовок в начале текста), 'appendix' — акт-приложение к договору (разбор
    только части под заголовком акта, _appendix_acts), '' — не акт."""
    text = getattr(doc, "text", "") or ""
    m = _find_head(text, _HEAD_SPAN)
    if not m:
        return ""
    head = text[:max(_HEAD_SPAN, m.end())]
    if _only_sampling_act(head[:m.end() + 200]):
        return ""
    name = getattr(getattr(doc, "path", None), "name", "") or ""
    try:
        from ecodoc.intake import classify
        name_kind = classify.classify_name(name).kind
        text_kind = classify.classify(doc).kind
    except Exception:
        name_kind = text_kind = ""
    if name_kind in _NOT_ACT_KINDS and name_kind != "contract":
        return ""
    before = head[:m.start()]





    early = len(before.strip()) <= _EARLY_HEAD and not re.search(r"договор", before, re.I)



    if text_kind in _NOT_ACT_KINDS and text_kind != "contract" and not early:
        return ""


    if name_kind == "contract" or re.search(r"договор", before, re.I):
        return "appendix" if _appendix_act(doc, head, m, name) else ""
    return "act"


def is_act_doc(doc) -> bool:
    """Документ — акт/справка о передаче отходов: заголовок акта в начале
    текста (первые ~3000 знаков), документ по имени и по тексту не проект,
    протокол, паспорт, журнал, договор и т.п., и это не акт отбора проб.

    Класс «act» классификатора НЕ требуется: по тексту он даётся только при
    словах «утилизац/обезвреж/размещени» рядом с «акт», и обычный «АКТ
    приёма-передачи отходов» без них не разбирался (ревью пачки 4).

    Акт-приложение к договору (имя файла — договор, либо шапка «Приложение №
    … к договору …» над заголовком акта) — акт, когда это видно по заголовку
    листа и таблице масс под ним (_appendix_act, Х-16); сам договор с пунктом
    об акте и бланк-образец акта — по-прежнему нет."""
    return bool(_act_mode(doc))


def extract(doc) -> list[dict]:
    """Акты из текста документа — записи в формате disposal_acts ИИ
    (date/period, counterparty, license, carrier, fkko, waste_name, mass_t,
    hazard_class, operation) + _page. Пустой список, если это не акт.

    У акта-приложения к договору берутся только строки ПОД заголовком акта (до
    следующего приложения), шапка — от заголовка: дата договора из шапки
    приложения датой акта не становится (ревью волны ЗБ, 13.11.2026)."""
    mode = _act_mode(doc) if doc is not None else ""
    if not mode:
        return []
    out: list[dict] = []
    if mode == "appendix":
        for region in _appendix_acts(doc):
            head = parse_header(region["parts"][0][1])
            for page_no, part in region["parts"]:
                for row in parse_rows(part):
                    rec = dict(head)
                    rec.update(row)
                    rec["_page"] = page_no
                    out.append(rec)
        return _dedupe(out)
    pages = list(getattr(doc, "pages", None) or [getattr(doc, "text", "") or ""])
    head: dict = {}
    layout = None
    table = None
    by_head: list[tuple[dict, list[dict]]] = []
    for i, page in enumerate(pages, 1):
        page = page or ""
        if _find_head(page) and not _only_sampling_act(page):
            head = parse_header(page)
            layout = table = None
            by_head.append((head, []))
        elif head and _other_doc_page(page):

            head, layout, table = {}, None, None
        if not head:
            continue

        lay = _month_layout(page)
        if lay is None and layout is not None and not _header_before_first_code(page):
            lay = layout
        layout = lay
        rows, table = _parse_rows(page, lay, table)
        for row in rows:
            rec = {k: v for k, v in head.items() if not k.startswith("_doc_")}
            rec.update(row)
            rec["_page"] = i
            out.append(rec)
            by_head[-1][1].append(rec)


    for h, recs in by_head:
        if h.get("_doc_volume") and len(recs) == 1 and not recs[0].get("volume_m3") \
                and _same_num(recs[0].get("mass_t"), h.get("_doc_mass")):
            recs[0]["volume_m3"] = h["_doc_volume"]
    return _dedupe(out)


def _only_sampling_act(page: str) -> bool:
    return bool(_NOT_ACT_RX.search(page)) and not re.search(
        r"при[её]ма[\s\-]*передачи|передачи\s+отход", page, re.I)


def parse_header(text: str) -> dict:
    """Шапка акта: период, перевозчик, получатель, лицензия, операция.

    Период и дата — свои, а не договора (ревью волны ЗБ, 13.11.2026: у акта под
    шапкой «Приложение № 3 к договору № 91/25 от 15.12.2025» датой акта
    становилась дата договора — акт уезжал в чужой год): когда над заголовком
    акта стоит шапка приложения/ссылка на договор, период и дата ищутся от
    заголовка акта; дата сразу за «к договору/контракту № … от» датой акта не
    считается. Своей даты и периода нет — пусто (акт примется с сомнением
    «период не распознан»), чужая дата не подставляется."""
    flat = re.sub(r"[ \t]+", " ", text.replace("\r", ""))
    joined = re.sub(r"\s*\n\s*", " ", flat)
    head: dict = {"period": "", "date": "", "carrier": "", "counterparty": "",
                  "license": "", "operation": ""}
    hm = _find_head(flat)
    own = joined
    if hm and re.search(r"приложени|договор|контракт", flat[:hm.start()], re.I):
        own = re.sub(r"\s*\n\s*", " ", flat[hm.start():])
    m = _PERIOD_RX.search(own)
    period = _period_of(m) if m else ""
    span = act_fields.service_period(own, _MONTH_NAMES)
    if span is not None:
        head["date" if _DATE_RX.fullmatch(span) else "period"] = span
    elif period:
        head["period"] = period
    else:
        for d in _DATE_RX.finditer(own[:400]):
            if not _contract_ref_date(own, d.start()):
                head["date"] = d.group(1)
                break
    m = _CARRIER_RX.search(joined)
    if m:
        head["carrier"] = _org(m.group("c"))
    m = _RECEIVER_AFTER_GRORO_RX.search(joined) or _RECEIVER_BEFORE_LIC_RX.search(joined)
    if m:
        head["counterparty"] = _org(m.group("r"))
    if not head["counterparty"] or not head["carrier"]:

        receiver, carrier = _roles(joined)
        head["counterparty"] = head["counterparty"] or receiver
        head["carrier"] = head["carrier"] or carrier
    m = _LICENSE_RX.search(joined)
    if m:
        head["license"] = m.group("l").strip(" .;")
    m = _OPERATION_RX.search(joined)
    if m:
        words = [w for w in re.split(r"[\s/]+", m.group("op").strip().lower()) if w]
        ops = [_OP_WORDS[w] for w in words if w in _OP_WORDS]
        head["operation"] = "/".join(dict.fromkeys(ops))
    if not head["operation"] and re.search(
            r"\b(?:принят[оы]?\s+для\s+размещения|на\s+размещение\s+принят[оы]?|для\s+размещения\s+принят[оы]?)\b", joined, re.I):
        head["operation"] = "размещение"
    m = _DOC_TOTAL_RX.search(joined)
    if m:

        head["_doc_mass"] = m.group("m").replace(",", ".")
        head["_doc_volume"] = m.group("v").replace(",", ".")
    return head


def _month_no(word: str) -> int:
    w = str(word or "").lower().replace("ё", "е")
    for stem, n in _MONTH_STEMS:
        if w.startswith(stem):
            return n
    return 0


def _period_of(m: re.Match) -> str:
    """Период акта из совпадения _PERIOD_RX; диапазон месяцев — только если
    это целый квартал, полугодие, год или один месяц (иначе пусто: «август —
    сентябрь» кварталом не выдумывается)."""
    if m.group("q"):
        q = _ROMAN.get(m.group("q").lower(), m.group("q"))
        return f"{q} квартал {m.group('qy')}"
    if m.group("h"):
        h = _ROMAN.get(m.group("h").lower(), m.group("h"))
        return f"{h} полугодие {m.group('hy')}"
    if m.group("r1"):
        a, b, y = _month_no(m.group("r1")), _month_no(m.group("r2")), m.group("ry")
        if not a or not b:
            return ""
        if a == b:
            return f"{_MONTH_NAMES[a]} {y}"
        if b - a == 2 and a in (1, 4, 7, 10):
            return f"{(a - 1) // 3 + 1} квартал {y}"
        if (a, b) == (1, 6):
            return f"1 полугодие {y}"
        if (a, b) == (7, 12):
            return f"2 полугодие {y}"
        if (a, b) == (1, 12):
            return f"{y} год"
        return ""
    if m.group("m"):
        return f"{m.group('m').lower()} {m.group('my')}"
    return f"{m.group('y')} год"


def _org_name(m: re.Match) -> str:
    """«Общества с ограниченной ответственностью «Релайтер»» → «ООО «Релайтер»»."""
    f = m.group("f").lower()
    if f.startswith("обществ") or f in ("ооо", "000", "ooo"):
        abbr = "ООО"
    elif f.startswith("акционерн"):
        abbr = "АО"
    elif f == "3ао":
        abbr = "ЗАО"
    else:
        abbr = m.group("f").upper()
    return f"{abbr} «{m.group('n').strip()}»"


def _roles(joined: str) -> tuple[str, str]:
    """ПЛ-16: (получатель, перевозчик) по ролям сторон в тексте акта —
    «<Роль>: ООО «X»» / «передал Полигону - ООО «X»» / «Исполнителю
    (Принципалу): Обществу … «…» (ООО «X»)» (роль ПЕРЕД организацией) либо
    «ООО «X», далее именуемое Приемщик» (роль ПОСЛЕ, со словами «далее»/«в
    дальнейшем»). Получатель — приёмщик, получатель, полигон, исполнитель,
    принимающая сторона, оператор; перевозчик — перевозчик; образователь
    (наша сторона) не берётся. Роли получателя нет — получатель тот, кому
    «передало в адрес …». Полное наименование со скобкой «(далее - ООО «X»)» /
    «(ООО «X»)» сразу за ним — краткое из скобки. Ничего не нашлось — пусто."""
    orgs = list(_ORG_RX.finditer(joined))
    receiver = carrier = addressee = ""
    for k, om in enumerate(orgs):
        prev_end = orgs[k - 1].end() if k else 0
        nxt = orgs[k + 1] if k + 1 < len(orgs) else None
        name = _org_name(om)
        if nxt is not None and re.fullmatch(r"\s*\(\s*(?:далее\s*[-–—]?\s*)?", joined[om.end():nxt.start()], re.I):
            name = _org_name(nxt)
        before = joined[max(prev_end, om.start() - 60): om.start()]
        after = joined[om.end(): min(nxt.start() if nxt is not None else len(joined), om.end() + 120)]
        rm = _ROLE_BEFORE_RX.search(before) or _ROLE_AFTER_RX.match(after)
        role = rm.group("role").lower() if rm else ""
        if role.startswith("перевоз"):
            carrier = carrier or name
        elif role.startswith("образов"):
            continue
        elif role:
            receiver = receiver or name
        elif _ADDRESSEE_RX.search(before):
            addressee = addressee or name
    return receiver or addressee, carrier


def _org(s: str) -> str:
    """Наименование организации из фрагмента: OCR-«000»/«OOO» → «ООО»,
    хвосты «для транспортирования» и т.п. отрезаются."""
    s = re.sub(r"\s+", " ", str(s or "")).strip(" ,;:")
    s = re.sub(r"^(?:000|OOO|ООО|3АО)(?=\s)", lambda m: "ЗАО" if m.group(0) == "3АО" else "ООО", s)

    m = re.match(r"^(.*?[»\"])(?:\s|$)", s)
    if m:
        s = m.group(1)
    return s.strip()


def parse_rows(page: str, layout: dict | None = None, money: dict | None = None) -> list[dict]:
    """Строки таблицы: каждый код ФККО на странице → запись. Наименование и
    масса — из окна строк между предыдущим кодом и этим (не больше трёх),
    шапка таблицы и реквизиты не в счёт.

    ПЛ-16: графы строки «в столбик» (наименование строками над кодом, «0,94 м3»
    / «0,753 тонн» / класс / вид обращения строками под ним) — масса в тоннах,
    объём в м3 (volume_m3) и вид обращения (operation) из строк под кодом;
    код, разорванный переносом строки, склеивается; помесячные графы с «итого
    за квартал» (layout — _month_layout листа; None — определить по листу) —
    масса и объём из графы «итого». Масса со знаком «-» знак сохраняет
    (ПЛ-205) — такую строку merge_into в акт не принимает.

    Ревью ПЛ-16: в таблице с графами цены/суммы (_table_money; money — шапка
    таблицы, начатой на прошлом листе) масса — только число с единицей «т» или
    графа «Масса/Кол-во (т)»; вид обращения — только отдельной графой правее
    массы/класса (_tail_op) или строкой под кодом, не словами наименования.

    Необязательные поля записи — только когда есть: volume_m3, operation;
    служебные (в базу не идут): _mass_raw (масса как в акте, если со знаком
    «-»), _code_raw (код с разбивкой не по ФККО), _months (графы месяцев),
    _doubts (сомнения разбора), _reject (почему массы нет)."""
    return _parse_rows(page, layout, money)[0]


def _parse_rows(page: str, layout: dict | None = None, money: dict | None = None) -> tuple[list[dict], dict | None]:
    """parse_rows + шапка денежной таблицы, действующая в конце листа (для
    продолжения таблицы на следующем листе без своей шапки)."""
    lines = _join_split_codes([ln.strip(" \u00a0") for ln in page.replace("\r", "").split("\n")])
    if layout is None:
        layout = _month_layout(page, lines)
    rows: list[dict] = []
    prev_end = -1
    prev_code_line = -1
    table = money
    fields = (table or {}).get("fields")
    for i, ln in enumerate(lines):
        if "\t" in ln and "фкко" in ln.lower():
            fields = act_fields.columns(ln)
        codes = _line_codes(ln)
        if codes:

            tm = _table_money(_head_block(lines, i, max(prev_code_line, prev_end)))
            if tm is not None:
                table = tm
            prev_code_line = i
        for k, (code, cs, ce, raw_code) in enumerate(codes):
            lo = max(prev_end + 1, i - 2)

            window = [(j, lines[j]) for j in range(lo, i)
                      if lines[j] and not _is_header_line(lines[j])
                      and not _ADDRESS_LINE_RX.search(lines[j])]

            code_txt = _strip_codes(ln, codes)
            texts = [t for _j, t in window] + [code_txt]

            tail = ln[ce: codes[k + 1][1] if k + 1 < len(codes) else len(ln)]
            row: dict = {"fkko": code, "waste_name": "", "mass_t": "",
                         "hazard_class": int(code[-1]) if code[-1] in "12345" else None}
            last = i
            explicit = act_fields.read_row(fields, ln, code) if len(codes) == 1 else None
            if explicit is None and not tail.strip(" :;") and len(codes) == 1:
                explicit, last = act_fields.labeled_values(lines, i)
            cells = _month_cells(lines, i, tail, layout) if layout else None
            if explicit is not None:
                row.update(explicit)
                if _tail_op(tail):
                    row["operation"] = _tail_op(tail)
            elif cells is not None and not (cells["row"].get("_reject") and cells["count"] <= 1):
                row.update(cells["row"])
                last = max(last, cells["last"])
            else:




                pr = _plain_row(lines, i, texts, tail, code, table)
                last = max(last, pr["last"])
                row["mass_t"] = pr["mass"]
                if pr["mass"].startswith("-"):
                    row["_mass_raw"] = pr["raw"]
                if pr["volume"]:
                    row["volume_m3"] = pr["volume"]
                if pr["op"]:
                    row["operation"] = pr["op"]
                reject = pr["reject"] or (cells["row"].get("_reject", "") if cells is not None else "")
                if reject and not pr["mass"]:
                    row["_reject"] = reject
            name = row["waste_name"] or _name_block(lines, i, prev_end, code_txt) or _clean_name(" ".join(texts))
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if not name and nxt and not _line_codes(nxt) and not _is_header_line(nxt) \
                    and not re.search(r"\d", nxt):
                name = _clean_name(nxt)
            row["waste_name"] = name
            if raw_code:
                row["_code_raw"] = raw_code
            rows.append(row)
            prev_end = last
    if fields or (table or {}).get("fields"):
        table = dict(table or {}, fields=fields)
    return rows, table


def _head_block(lines: list[str], i: int, stop: int) -> list[str]:
    """Строки над строкой i (выше строки stop не идём): вверх, пока строки
    пустые, короткие (до 40 знаков — шапка «в столбик») или строки шапки
    (_is_header_line); не больше 15 строк."""
    out: list[str] = []
    for j in range(i - 1, max(stop, i - 16), -1):
        s = lines[j]
        if s and len(s) > 40 and not _is_header_line(s):
            break
        out.insert(0, s)
    return out


def _table_money(block: list[str]) -> dict | None:
    """Шапка таблицы в строках block: None — шапки нет (строка продолжает
    прежнюю таблицу); {"money": False} — обычная таблица; {"money": True,
    "cols": графы-числа по порядку, "mass": номер графы массы в тоннах или
    None} — таблица с графами цены/суммы (_MONEY_HEAD_RX)."""
    if not any(s and _TABLE_HEAD_RX.search(s) for s in block):
        return None
    txt = "\n".join(block)
    if not _MONEY_HEAD_RX.search(txt):
        return {"money": False}
    ms = list(_MONEY_COL_RX.finditer(txt))
    cols: list[str] = []
    for n, m in enumerate(ms):
        kind = m.lastgroup or ""
        if kind == "q":
            nxt = ms[n + 1].start() if n + 1 < len(ms) else len(txt)
            if _TONNE_COL_RX.search(txt[m.end(): min(nxt, m.end() + 30)]):
                kind = "t"
        cols.append(kind)
    return {"money": True, "cols": cols, "mass": cols.index("t") if cols.count("t") == 1 else None}


def _money_cell(tail: str, tm: dict) -> tuple[str, str]:
    """Масса из графы «Масса/Кол-во (т)» денежной таблицы: десятичных чисел
    правее кода ровно столько, сколько граф-чисел в шапке, — число той графы;
    иначе пусто (графы не сопоставить — масса не угадывается)."""
    decs = [m for m in _NUM_DEC_RX.finditer(tail) if not _pct(tail, m.end(1))]
    if tm.get("mass") is None or len(decs) != len(tm.get("cols") or []):
        return "", ""
    m = decs[tm["mass"]]
    return _signed(tail, m.start(1), m.group(1))


_MONEY_REJECT = ("нет массы — в таблице акта графы цены/суммы: число без единицы «т» массой не взято "
                 "(это может быть сумма в рублях); впишите массу вручную (вкладка ОТХОДЫ → акты)")


def _plain_row(lines: list[str], i: int, texts: list[str], tail: str, code: str,
               table: dict | None) -> dict:
    """Графы обычной (не помесячной) строки таблицы с кодом в строке i: масса,
    объём, вид обращения — в строке кода (texts — окно строк и строка кода
    без кодов, tail — текст правее кода), иначе строками под кодом. table —
    шапка таблицы (_table_money): в денежной таблице масса — только с единицей
    «т» или из графы «Масса/Кол-во (т)», иначе отказ «нет массы»."""
    money = bool(table and table.get("money"))
    mass, raw = _pick_mass_raw(texts, code, unit_only=money)
    if not mass and money:
        mass, raw = _money_cell(tail, table)
    volume = _pick_volume(texts)
    op = _tail_op(tail)
    last = i
    if not mass:

        sc = _scan_after(lines, i, unit_only=money)
        mass, raw = sc["mass"], sc["raw"]
        volume = volume or sc["volume"]
        op = op or sc["op"]
        last = max(last, sc["last"])
    return {"mass": mass, "raw": raw, "volume": volume, "op": op, "last": last,
            "reject": _MONEY_REJECT if money and not mass else ""}


def _catalog_codes() -> dict:
    try:
        from ecodoc.core import fkko as cat
        return cat.codes() or {}
    except Exception:
        return {}


def _join_split_codes(lines: list[str]) -> list[str]:
    """ЭКО.DOC."""
    out = list(lines)
    have_cat = bool(_catalog_codes())
    for i in range(len(out) - 1):
        a = out[i].rstrip()
        ta = re.search(r"(?<![\d.,:])(\d(?:[  ]?\d)*)$", a)
        if not ta:
            continue
        nd = len(re.sub(r"\D", "", ta.group(1)))
        if not 4 <= nd <= 10:
            continue
        hb = re.match(r"[  ]*(\d(?:[  ]?\d){%d})(?![\d.,:])(?![  ]?\d)" % (10 - nd), out[i + 1])
        if not hb:
            continue
        combined = ta.group(1).strip() + " " + hb.group(1)
        code = re.sub(r"\D", "", combined)
        if code[0] == "0" or not _FKKO_RX.fullmatch(combined):
            continue
        if not (_in_catalog(code) if have_cat else re.search(r"фкко|код", a, re.I)):
            continue
        out[i] = a + " " + hb.group(1)
        out[i + 1] = out[i + 1][hb.end():].strip()
    return out


def _line_codes(ln: str) -> list[tuple[str, int, int, str]]:
    """Коды ФККО строки: [(код, начало, конец, запись в акте)] по порядку;
    запись в акте — только у кода с разбивкой не по ФККО (_FKKO_LOOSE_RX)."""
    out: list[tuple[str, int, int, str]] = []
    for m in _FKKO_RX.finditer(ln):
        code = re.sub(r"\D", "", m.group(1))
        if len(code) != 11 or code[0] == "0":
            continue



        if not re.search(r"[  ]", m.group(1)) and not _in_catalog(code):
            continue
        out.append((code, m.start(1), m.end(1), ""))
    if not _ADDRESS_LINE_RX.search(ln):
        for m in _FKKO_LOOSE_RX.finditer(ln):
            if any(s < m.end(1) and m.start(1) < e for _c, s, e, _r in out):
                continue
            raw = m.group(1)
            code = re.sub(r"\D", "", raw)
            if code[0] == "0" or not re.search(r"[  ]", raw) or not _in_catalog(code):
                continue
            out.append((code, m.start(1), m.end(1), raw))
    return sorted(out, key=lambda x: x[1])


def _strip_codes(ln: str, codes: list) -> str:
    for _c, s, e, _r in sorted(codes, key=lambda x: -x[1]):
        ln = ln[:s] + " " + ln[e:]
    return ln


def _column_wise(code_txt: str) -> bool:
    """В строке кода нет ничего, кроме кода и слов «Код (по) ФККО» — графы
    строки таблицы распознаны «в столбик» (наименование — строками выше)."""
    return not re.sub(r"(?i)(?<![а-яё])(?:код|по|фкко)(?![а-яё])|[\W\d_]", "", code_txt)


def _name_block(lines: list[str], i: int, prev_end: int, code_txt: str) -> str:
    """ПЛ-16: наименование отхода строками НАД кодом, когда графы распознаны
    «в столбик» (СПР_КГ: «Отходы (мусор) от» / «строительных и» / «ремонтных
    работ» / «Код ФККО …»): до № п/п строкой, шапки, реквизитов, строки с
    числом-массой, пустой строки или конца предыдущей строки таблицы. ''
    — наименование берётся из окна, как прежде."""
    if not _column_wise(code_txt):
        return ""
    block: list[str] = []
    for j in range(i - 1, max(prev_end, i - 7), -1):
        s = lines[j]
        if not s or _is_header_line(s) or _ADDRESS_LINE_RX.search(s) or _NUM_DEC_RX.search(s) \
                or re.fullmatch(r"\d{1,3}\.?", s) or s.endswith(":") or _line_codes(s):
            break
        block.insert(0, s)
    return _clean_name(" ".join(block)) if block else ""


def _num(s: str) -> str:
    return s.replace(" ", "").replace(" ", "").replace(",", ".")


def _signed(s: str, pos: int, num: str) -> tuple[str, str]:
    """(масса, как в акте) с учётом знака «-» перед числом (ПЛ-205): минус
    сразу перед цифрой и после пробела/начала/графы — знак числа, «5-1,5» —
    нет (диапазон)."""
    neg = pos > 0 and s[pos - 1] in _MINUS and (pos == 1 or s[pos - 2] in " \t|(;:")
    return ("-" if neg else "") + _num(num), (s[pos - 1] if neg else "") + num.strip()


def _pct(s: str, end: int) -> bool:
    return bool(re.match(r"\s*%", s[end:]))


def _has_number(s: str) -> bool:
    return bool(_NUM_DEC_RX.search(s) or _NUM_INT_RX.search(s))


def _pick_mass(texts: list[str], code: str) -> str:
    """Масса из строк окна (см. _pick_mass_raw)."""
    return _pick_mass_raw(texts, code)[0]


def _pick_mass_raw(texts: list[str], code: str, unit_only: bool = False) -> tuple[str, str]:
    """(масса, как в акте) из строк окна. Приоритет: число с единицей «т/тонн»
    (не «м3»); иначе ПОСЛЕДНЕЕ десятичное число окна (графа массы правее
    кода/класса, объём «220,0 м3» левее); целое — только если оно не в начале
    строки (№ п/п) и в окне ровно одно такое. Неоднозначность — пусто: отказ
    «нет массы» виден в отчёте приёма, а не выдуманная масса (ревью пачки 4).
    Число с «%» («в количестве менее 15 %») и с «кг» — не масса в тоннах.
    Знак «-» сохраняется (ПЛ-205: «-1,50» — не 1,50). unit_only — только число
    с единицей «т/тонн» (таблица с графами цены/суммы, ревью ПЛ-16)."""
    blob = " ".join(texts)
    with_unit = list(_MASS_UNIT_RX.finditer(blob))
    if with_unit:
        m = with_unit[-1]
        return _signed(blob, m.start(1), m.group(1))
    if unit_only:
        return "", ""
    volumes = {_num(v) for v in _VOLUME_UNIT_RX.findall(blob)}
    decs = [m for m in _NUM_DEC_RX.finditer(blob)
            if _num(m.group(1)) not in volumes and not _pct(blob, m.end(1))
            and not _KG_AFTER_RX.match(blob, m.end(1))]
    if decs:
        m = decs[-1]
        return _signed(blob, m.start(1), m.group(1))
    groups = {code[:1], code[1:3], code[3:6], code[6:8], code[8:10], code[10:]} if code else set()
    ints = []
    for t in texts:
        for mm in _NUM_INT_RX.finditer(t):
            c = mm.group(1)
            if c in groups or len(c) > 6 or _num(c) in volumes or _pct(t, mm.end(1)) \
                    or _KG_AFTER_RX.match(t, mm.end(1)):
                continue
            if mm.start() == 0:
                continue
            ints.append((t, mm))
    if len(ints) == 1:
        t, mm = ints[0]
        return _signed(t, mm.start(1), mm.group(1))
    return "", ""


def _pick_volume(texts: list[str]) -> str:
    """Объём строки «0,94 м3» / «0.230 куб. м» — только если он в окне один."""
    vols = list(dict.fromkeys(_num(v) for v in _VOLUME_UNIT_RX.findall(" ".join(texts))))
    return vols[0] if len(vols) == 1 else ""


def _row_op(s: str) -> str:
    """Конечный вид обращения в графе строки: «Обработка», «Размещение»,
    «Сбор, транспортирование, утилизация» → «утилизация»; OCR «Ути ли шниЯ» →
    «утилизация». Два конечных вида в графе («Размещение/утилизация») — оба,
    как написаны (ревью ПЛ-16, замечание 3: графа молча сужалась до последнего
    слова). Только сбор/транспортирование — ''."""
    low = re.sub(r"\s+", "", str(s or "").lower().replace("ё", "е"))
    found = sorted((m.start(), op) for stem, op in _ROW_OPS for m in re.finditer(stem, low))
    return "/".join(dict.fromkeys(op for _p, op in found))




_OP_NOISE_RX = re.compile(r"(?<![а-яёa-z])(?:I{1,3}|IV|VI{0,3}|класс\w*|опасн\w*|т|тн|тонн\w*|м|куб\w*)"
                          r"(?![а-яёa-z])\.?", re.I)


def _tail_op(tail: str) -> str:
    """Вид обращения графой строки правее кода — только отдельная графа: текст
    правее последнего числа строки (массы, объёма, класса) без класса римской
    цифрой и единиц, если _op_line признаёт его графой вида обращения. Слова
    наименования отхода правее кода («Отходы при механической обработке …»,
    в каталоге ФККО 517 таких наименований) — не графа: вид обращения из них
    не берётся (ревью ПЛ-16, замечание 3), остаётся вид из шапки акта."""
    nums = list(re.finditer(r"\d", tail))
    if not nums:
        return ""
    rest = _OP_NOISE_RX.sub(" ", tail[nums[-1].end():])
    rest = re.sub(r"[|;:()\[\]\t]+", " ", rest).strip(" ,.;-–—")
    return _row_op(rest) if rest and _op_line(rest) else ""


def _op_line(s: str) -> bool:
    """Строка — графа вида обращения: без чисел и либо все её слова — слова
    обращения («Сбор, транспортирование, утилизация»), либо она короткая (до
    15 знаков) со словом обращения, разорванным OCR («Ути ли шниЯ»).
    «Шлам от утилизации» (наименование следующей строки) — не графа."""
    if re.search(r"\d", s) or len(s) > 60:
        return False
    stems = [st for st, _op in _ROW_OPS] + list(_ROW_OPS_MINOR)
    words = re.findall(r"[а-яёa-z]+", s.lower().replace("ё", "е"))
    if words and all(any(st in w for st in stems) for w in words):
        return True
    low = re.sub(r"\s+", "", s.lower())
    return len(s.strip()) <= 15 and any(st in low for st in stems)


def _scan_after(lines: list[str], i: int, unit_only: bool = False) -> dict:
    """ПЛ-16: графы строки таблицы ПОД кодом (распознаны «в столбик»): масса
    (число с «т/тонн», иначе десятичное без единицы; unit_only — только с
    единицей, таблица с графами цены/суммы), объём («м3», «куб»), вид
    обращения; класс («4», «1У(четвёртый)») пропускается. Стоп — следующий
    код, «Итого», шапка, реквизиты, строка с текстом (наименование следующей
    строки таблицы) или второе число-масса. last — последняя взятая строка."""
    res = {"mass": "", "raw": "", "volume": "", "op": "", "last": i}
    for j in range(i + 1, min(len(lines), i + 9)):
        s = lines[j]
        if not s:
            continue
        if _op_line(s) and not _TOTAL_LINE_RX.match(s):


            res["op"] = _row_op(s) or res["op"]
            res["last"] = j
            continue
        if _line_codes(s) or _TOTAL_LINE_RX.match(s) or _is_header_line(s) or _ADDRESS_LINE_RX.search(s):
            break
        if _NUM_DEC_RX.search(s) or _MASS_UNIT_RX.search(s):
            letters = re.sub(r"(?i)тонн\w*|(?<![а-яё])т\.?(?![а-яё])|м\s*[3³]|куб\.?|[^а-яёa-z]", "", s)
            if len(letters) > 3:
                break
            mass, raw = _pick_mass_raw([s], "", unit_only=unit_only)
            volume = _pick_volume([s])
            if mass and res["mass"]:
                break
            if mass:
                res["mass"], res["raw"] = mass, raw
            if volume and not res["volume"]:
                res["volume"] = volume
            if mass or volume:
                res["last"] = j
            continue
        if len(s) <= 20:
            continue
        break
    return res


_MONTH_WORD_RX = re.compile(r"(?<![а-яё])(?:" + _MONTH_ALT + r")", re.I)



_MONTH_HEAD_WORD_RX = re.compile(
    r"(?<![а-яёa-z])(?:наименован\w*|отход\w*|код\w*|по|фкко|класс\w*|опасн\w*|итог\w*|юго|и|всего|за|"
    r"квартал\w*|т|тн|тонн\w*|м|куб\w*|масс\w*|кол|во|количеств\w*|вид\w*|обращ\w*|ед|изм|"
    r"объ[её]м\w*|передан\w*|принят\w*|п|н|в|том|числе)(?![а-яёa-z])", re.I)

_MONTH_FILL_RX = re.compile(r"(?:и\s*)?(?:итог\w*|юго|всего)(?:\s+за)?(?:\s+квартал\w*)?|за|за\s+квартал\w*|"
                            r"квартал\w*|т|тн|тонн\w*|м\s*[3³]|куб\.?\s*м", re.I)


def _month_line(s: str) -> list[int] | None:
    """Месяцы строки шапки помесячных граф: строка из одного месяца («июль»)
    или строка, где кроме двух и больше месяцев только слова шапки
    (_MONTH_HEAD_WORD_RX) и нет года/дат; иначе None."""
    s = s.strip(" .,:;|")
    found = [m.group(0) for m in _MONTH_WORD_RX.finditer(s)]
    if not found:
        return None
    if len(found) == 1 and _MONTH_WORD_RX.fullmatch(s):
        return [_month_no(found[0])]
    if len(found) < 2 or re.search(r"\d{2,}", s):
        return None
    rest = _MONTH_HEAD_WORD_RX.sub(" ", _MONTH_WORD_RX.sub(" ", s))
    if re.search(r"[а-яёa-z]", rest, re.I):
        return None
    return [_month_no(w) for w in found]


def _month_runs(lines: list[str], lo: int, k: int) -> list[dict]:
    """Группы строк шапки с месяцами в строках lo..k-1: месяцы идут подряд
    (соседними строками либо в одной строке), между ними — только пустые
    строки и заполнители «итого за / квартал / т / м3»."""
    runs: list[dict] = []
    cur: dict | None = None
    for j in range(lo, k):
        s = lines[j].strip()
        if not s:
            continue
        ms = _month_line(s)
        if ms:
            if cur is None:
                cur = {"start": j, "end": j, "months": []}
            cur["months"] += ms
            cur["end"] = j
            continue
        if cur is not None and _MONTH_FILL_RX.fullmatch(s.strip(" .,:;|()").lower()):
            cur["end"] = j
            continue
        if cur is not None:
            runs.append(cur)
            cur = None
    if cur is not None:
        runs.append(cur)
    return [r for r in runs if len(r["months"]) >= 2]


def _month_head_start(lines: list[str], run: dict, lo: int) -> int | None:
    """Строка начала шапки таблицы («Наименование…», «Код по ФККО») для группы
    месяцев: на строке первого месяца или выше (не дальше 15 строк), и между
    ними только строки шапки (короткие, до 40 знаков, или _is_header_line).
    None — месяцы стоят не в шапке таблицы (дата, разбитая OCR по строкам,
    «Период вывоза: июль / август / сентябрь» над таблицей)."""
    for h in range(run["start"], max(lo, run["start"] - 16) - 1, -1):
        s = lines[h]
        if h < run["start"] and s and len(s) > 40 and not _is_header_line(s):
            return None
        if _TABLE_HEAD_RX.search(s):
            return h
    return None


def _month_layout(page: str, lines: list[str] | None = None) -> dict | None:
    """ПЛ-16: помесячные графы таблицы акта (СПР_ТЭК: «Передано отходов» → «т» /
    «м3», в каждой — «июль / август / сентябрь / итого за квартал»). Только по
    шапке самой таблицы над первым кодом листа (ревью ПЛ-16, замечание 4):
    месяцы подряд (_month_runs) — графами (строка из одного месяца) или в одной
    строке шапки (кроме месяцев только слова шапки), не выше строки начала
    шапки «Наименование/Код по ФККО» (_month_head_start), и в шапке есть
    «итого за» или единицы «т/м3». Группы граф — по единицам «т» / «м3» в
    порядке шапки; графа «итого» — если в шапке есть «итого». None —
    помесячных граф нет. Единица группы не определилась — t/m3 = None (масса не
    берётся, причина в _reject)."""
    if lines is None:
        lines = _join_split_codes([ln.strip() for ln in page.replace("\r", "").split("\n")])
    k = next((j for j, ln in enumerate(lines) if _line_codes(ln)), None)
    if k is None:
        return None
    lo = max(0, k - 80)
    for run in reversed(_month_runs(lines, lo, k)):
        h = _month_head_start(lines, run, lo)
        if h is None:
            continue
        lay = _month_groups(run["months"], lines[h:run["end"] + 1])
        if lay is not None:
            return lay
    return None


def _month_groups(months: list[int], zone: list[str]) -> dict | None:
    """Раскладка помесячных граф по месяцам шапки и строкам шапки zone (от
    начала шапки до последней строки месяцев): None — месяцы не складываются
    в группы граф или рядом нет ни «итого за», ни единиц «т/м3»."""
    groups = months.count(months[0])
    per = len(months) // groups
    if per < 2 or per * groups != len(months) or months != months[:per] * groups \
            or len(set(months[:per])) != per:
        return None
    ztxt = "\n".join(zone).lower().replace("ё", "е")
    total = bool(re.search(r"итог|всего|юго\s+за", ztxt))
    units: list[str] = []
    for ln in zone:
        s = ln.strip().lower().strip(" .,:;()")
        u = ("t" if re.fullmatch(r"т|тн|тонн\w*|масса,?\s*т", s)
             else "m3" if re.fullmatch(r"м\s*[3³]|куб\.?\s*м|м\.?\s*куб|объ[её]м,?\s*м\s*[3³]", s) else "")
        if u and u not in units:
            units.append(u)
    t_word = bool(re.search(r"(?<![а-яa-z])(?:т|тонн\w*)(?![а-яa-z])|масс", ztxt))
    if not (total or units or t_word):
        return None
    t = m3 = None
    if len(units) == groups:
        t = units.index("t") if "t" in units else None
        m3 = units.index("m3") if "m3" in units else None
    elif groups == 1 and not units and t_word:
        t = 0
    return {"months": months[:per], "groups": groups, "size": per + int(total), "total": total,
            "t": t, "m3": m3, "class": "класс" in ztxt}


def _header_before_first_code(page: str) -> bool:
    """Над первым кодом листа есть строка шапки таблицы (своя таблица листа)."""
    for ln in page.replace("\r", "").split("\n"):
        ln = ln.strip()
        if _line_codes(ln):
            return False
        if ln and _is_header_line(ln):
            return True
    return False


def _cell_val(tok: str) -> str | None:
    """Число графы: «0,000» → '0.000'; OCR «о,ооо» → '0.000'; «-»/нечитаемое — None."""
    if not tok or tok in ("-", "—", "–"):
        return None
    neg = tok[0] in _MINUS
    t = re.sub(r"[оОoO]", "0", tok[1:] if neg else tok)
    if not re.fullmatch(r"\d+(?:[.,]\d+)?", t):
        return None
    return ("-" if neg else "") + t.replace(",", ".")


def _month_cells(lines: list[str], i: int, tail: str, layout: dict) -> dict:
    """ПЛ-16: графы строки помесячной таблицы — числа правее кода (в строке и
    строками ниже) до вида обращения/следующего кода/«Итого». Класс опасности
    первой графой пропускается. Масса — графа «итого» группы «т», объём —
    «итого» группы «м3»; месяцы — в _months (в модели акта их нет). Сумма
    месяцев ≠ «итого» — сомнение; граф «итого» нет — масса суммой месяцев, с
    сомнением; число граф не то — массы нет, причина в _reject (count — сколько
    граф-чисел нашлось: parse_rows при одном числе разбирает строку как обычную).
    Вид обращения — только графой правее чисел строки (текст после последней
    графы-числа либо строка под ними, _op_line), не словами наименования."""
    need = layout["groups"] * layout["size"]
    cells: list[str] = []
    op, last, cls_done = "", i, False
    seq = [(i, tail)] + [(j, lines[j]) for j in range(i + 1, min(len(lines), i + need + 14))]
    for j, s in seq:
        if j > i:
            if not s:
                continue
            if _line_codes(s) or _TOTAL_LINE_RX.match(s) or _ADDRESS_LINE_RX.search(s):
                break
        took = False
        after: list[str] = []
        for tok in re.split(r"[\s|]+", s.strip()):
            if not tok:
                continue
            if not cells and not cls_done and layout.get("class") \
                    and re.fullmatch(r"[1-5]|I{1,3}|IV|V|[1І]?[УV]", tok, re.I):
                cls_done = True
                continue
            if len(cells) < need and (_CELL_RX.fullmatch(tok) or tok in ("-", "—", "–")):
                cells.append(tok)
                took = True
                after = []
            else:
                after.append(tok)
        if took:
            last = j
        rest = " ".join(after)
        if cells and rest and _op_line(rest):
            op, last = _row_op(rest) or op, j
            break
        if len(cells) >= need:

            for j2 in range(j + 1, min(len(lines), j + 4)):
                if not lines[j2]:
                    continue
                if _op_line(lines[j2]):
                    op, last = _row_op(lines[j2]) or op, j2
                break
            break
        if not took and j > i and len(re.sub(r"[^а-яёa-z]", "", s.lower())) > 15:
            break
    row: dict = {}
    if op:
        row["operation"] = op
    out = {"row": row, "last": last, "count": len(cells)}
    if len(cells) != need:
        row["_reject"] = (f"нет массы — помесячная таблица: в строке {len(cells)} чисел, по шапке "
                          f"ожидалось {need} — масса за период не взята, впишите вручную (вкладка ОТХОДЫ → акты)")
        return out
    size, per = layout["size"], len(layout["months"])
    vals = [_cell_val(c) for c in cells]

    def _grp(g: int) -> tuple[list, str | None, str]:
        part = vals[g * size:(g + 1) * size]
        raw = cells[g * size:(g + 1) * size]
        return part[:per], (part[per] if layout["total"] else None), (raw[per] if layout["total"] else "")

    doubts: list[str] = []
    if layout.get("t") is None:
        row["_reject"] = ("нет массы — помесячная таблица: по шапке не понять, какая группа граф — "
                          "масса в тоннах; впишите вручную (вкладка ОТХОДЫ → акты)")
        return out
    months, tot, tot_raw = _grp(layout["t"])
    row["_months"] = [(_MONTH_NAMES[mo], v) for mo, v in zip(layout["months"], months)]
    from decimal import Decimal, InvalidOperation
    try:
        msum = sum(Decimal(v) for v in months) if all(v is not None for v in months) else None
    except InvalidOperation:
        msum = None
    t0 = layout["t"] * size
    mlabel = ", ".join(f"{_MONTH_NAMES[mo]} {c}" for mo, c in zip(layout["months"], cells[t0:t0 + per]))
    if layout["total"]:
        if tot is None:
            row["_reject"] = (f"нет массы — помесячная таблица: графа «итого» не читается («{tot_raw}») — "
                              "впишите вручную (вкладка ОТХОДЫ → акты)")
            return out
        mass, raw = tot, tot_raw
        if re.search(r"[оОoO]", tot_raw):
            doubts.append(f"масса «{tot_raw}» — в графе «итого» буква «о» прочитана как ноль, сверьте с листом")
        if msum is not None and msum != Decimal(tot):
            doubts.append(f"сумма граф по месяцам ({mlabel}) = {msum} не равна графе «итого» {tot} — "
                          "масса взята по графе «итого», сверьте с листом")
    else:
        if msum is None:
            row["_reject"] = (f"нет массы — помесячная таблица без графы «итого», месяцы не читаются ({mlabel}) — "
                              "впишите вручную (вкладка ОТХОДЫ → акты)")
            return out
        mass, raw = format(msum, "f"), format(msum, "f")
        doubts.append(f"графы «итого» в акте нет — масса за период сложена из граф по месяцам ({mlabel}), "
                      "сверьте с листом")
    row["mass_t"] = mass
    if mass.startswith("-"):
        row["_mass_raw"] = raw
    if layout.get("m3") is not None:
        _vm, vtot, _vr = _grp(layout["m3"])
        if vtot is not None and not vtot.startswith("-"):
            row["volume_m3"] = vtot
    if doubts:
        row["_doubts"] = doubts
    return out


_NAME_NOISE_RX = re.compile(r"(?<![а-яa-z])(?:I{1,3}|IV|V|тонн\w*|м\s*[3³]|куб\.?\s*м|класс\w*|"
                            r"опасност\w*|т|м)(?![а-яa-z])", re.I)


def _clean_name(blob: str) -> str:

    s = re.sub(r"(?<![а-яa-z])(?:код\s*(?:по\s*)?)?фкко(?:[\s-]*\d{4})?(?![а-яa-z])", " ", blob, flags=re.I)
    s = _NUM_DEC_RX.sub(" ", s)
    s = re.sub(r"(?<![а-яa-z])\d+(?![а-яa-z])", " ", s)
    s = _NAME_NOISE_RX.sub(" ", s)
    s = re.sub(r"[|№#*%]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" ,;:-–—.")
    return s


def _dedupe(recs: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for r in recs:
        key = (r.get("fkko"), r.get("mass_t"), r.get("period") or r.get("date"),
               (r.get("counterparty") or "").lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def _same_num(a, b) -> bool:
    from decimal import Decimal, InvalidOperation
    try:
        return Decimal(_num(str(a))) == Decimal(_num(str(b)))
    except (InvalidOperation, ValueError):
        return False


def _in_catalog(code: str) -> bool:
    return bool(_catalog_codes().get(code))


def _fmt_code(code: str) -> str:
    c = re.sub(r"\D", "", str(code or ""))
    return f"{c[0]} {c[1:3]} {c[3:6]} {c[6:8]} {c[8:10]} {c[10:]}" if len(c) == 11 else c


def _nearest_codes(code: str, limit: int = 3) -> list[str]:
    """Каталожные коды, отличающиеся от code одной цифрой или перестановкой
    соседних цифр (ошибка OCR) — для сомнения «ближайший каталожный»."""
    cat = _catalog_codes()
    if not cat or len(code) != 11:
        return []
    near: list[str] = []
    for i in range(11):
        for d in "0123456789":
            c = code[:i] + d + code[i + 1:]
            if c != code and c in cat and c not in near:
                near.append(c)
        if i < 10:
            c = code[:i] + code[i + 1] + code[i] + code[i + 2:]
            if c != code and c in cat and c not in near:
                near.append(c)
    return near[:limit]


def _code_doubt(code: str, raw: str = "") -> str:
    """ПЛ-16: сомнение о коде строки акта ('' — код каталожный и записан по
    разбивке ФККО). Код не «исправляется» молча: запись идёт с кодом из акта,
    эколог сверяет с листом."""
    cat = _catalog_codes()
    if raw:
        name = (cat.get(code) or {}).get("name", "") if isinstance(cat.get(code), dict) else ""
        return (f"код в акте записан как «{raw}» — разбивка цифр не по ФККО; цифры совпадают с "
                f"каталожным {_fmt_code(code)}" + (f" «{name[:80]}»" if name else "") + " — сверьте с листом")
    if not cat or code in cat:
        return ""
    near = _nearest_codes(code)
    if near:
        nm = (cat.get(near[0]) or {}).get("name", "") if isinstance(cat.get(near[0]), dict) else ""
        tail = (f"ближайший каталожный {_fmt_code(near[0])}" + (f" «{nm[:80]}»" if nm else "")
                if len(near) == 1 else "ближайшие каталожные: " + ", ".join(_fmt_code(c) for c in near))
    else:
        tail = "близких каталожных кодов нет"
    return (f"код в акте распознан как {_fmt_code(code)} — в каталоге ФККО его нет; {tail} — код не "
            "исправлен, сверьте с листом (вкладка ОТХОДЫ → акты)")


def catalog_name(fkko: str) -> str:
    """Наименование по каталогу ФККО (пусто, если каталога нет / кода нет)."""
    try:
        from ecodoc.core import fkko as cat
        chk = cat.check(fkko)
        return chk.name if chk.ok and chk.verified else ""
    except Exception:
        return ""


def merge_into(ctx, recs: list[dict], src: str, rep=None) -> dict:
    """Акты из текста → ctx.waste_acts через analyzer._merge_acts (тот же
    ключ дедупа, те же отказы). Наименование — по каталогу ФККО, текст акта
    остаётся в extra.disposal_acts как _text_name.

    ПЛ-205: строка с массой со знаком «-» (корректировка, сторно) в акт не
    принимается — сомнение с цитатой массы и листом. ПЛ-16: строка, у которой
    разбор знает причину отсутствия массы (_reject, помесячная таблица), —
    отказ с этой причиной; сомнения разбора (_doubts: сумма месяцев ≠ итого,
    код с разбивкой не по ФККО, кода нет в каталоге) — к принятым строкам.
    В extra.disposal_acts кладутся только строки с годной массой (отклонённая
    по массе строка — не акт: сверка отходов читает extra как акты)."""
    from decimal import Decimal, InvalidOperation
    from ecodoc.ai.analyzer import (ExtractionReport, Rejected, _act_mass_problem, _merge_acts,
                                    add_doubt)
    if rep is None:
        rep = ExtractionReport()
    if not recs:
        return {"added": 0, "rep": rep}
    items = []
    doubts_of: list[tuple[dict, list[str], int]] = []
    negatives: list[dict] = []
    for r in recs:
        fkko = re.sub(r"\D", "", str(r.get("fkko") or ""))
        page = r.get("_page") or 1
        mass = str(r.get("mass_t") or "").strip()
        if mass.startswith("-"):
            negatives.append({"fkko": fkko, "mass": r.get("_mass_raw") or mass, "page": page})


            what = f"«{r.get('_mass_raw') or mass}» т (лист {page}) → {r.get('counterparty') or '—'}"
            rep.rejected.append(Rejected(
                f"акт {fkko or '—'}", what,
                "масса со знаком «-» (корректировка, сторно?) — строка в акт не принята: передача в базе "
                "не уменьшается и положительной не учитывается (см. ⚠)", src))
            add_doubt(rep, f"акт {fkko or '—'}", what,
                      "масса со знаком «-» — сверьте с листом: если это исправление прежнего акта, "
                      "поправьте акт вручную (вкладка ОТХОДЫ → акты)", src)
            continue
        if r.get("_reject") and not mass:
            rep.rejected.append(Rejected(f"акт {fkko or '—'}", f"лист {page} → {r.get('counterparty') or '—'}",
                                         str(r["_reject"]), src))
            continue
        item = {k: v for k, v in r.items() if not k.startswith("_")}
        cname = catalog_name(item.get("fkko") or "")
        if cname:
            item["_text_name"] = item.get("waste_name") or ""
            item["waste_name"] = cname
        item["_method"] = "text"
        items.append(item)
        notes = list(r.get("_doubts") or [])
        cd = _code_doubt(fkko, str(r.get("_code_raw") or "")) if len(fkko) == 11 else ""
        if cd:
            notes.insert(0, cd)
        if notes:
            doubts_of.append((item, notes, page))
    before = len(ctx.waste_acts)


    if items:
        _merge_acts(ctx, {"disposal_acts": [dict(it) for it in items]}, src, rep, text_rows=True)
    added = len(ctx.waste_acts) - before
    new_acts = ctx.waste_acts[before:]
    for item, notes, page in doubts_of:
        try:
            m = Decimal(_num(str(item.get("mass_t") or "")))
        except (InvalidOperation, ValueError):
            continue
        code = re.sub(r"\D", "", str(item.get("fkko") or ""))
        if not any(a.fkko_code == code and a.mass == m for a in new_acts):
            continue
        for note in notes:
            add_doubt(rep, f"акт {code}", f"{item.get('mass_t')} т (лист {page}) → "
                      f"{item.get('counterparty') or '—'}", note, src)
    if added and isinstance(ctx.extra, dict):
        store = ctx.extra.setdefault("disposal_acts", [])

        def _ident(r: dict) -> tuple:
            return tuple(str(r.get(k) or "") for k in ("fkko", "mass_t", "period", "date", "counterparty"))

        from ecodoc.core import act_decisions, waste_exclude
        accepted = {act_decisions.key(a) for a in new_acts}
        for it in items:
            if (act_decisions.source_key(it) not in accepted
                    or waste_exclude.is_excluded(ctx, it.get("fkko"))):
                continue
            if _act_mass_problem(it.get("mass_t")):
                continue
            rec = dict(it)
            rec["_src"] = src
            rec["_method"] = "text"


            if rec not in store and not any(
                    isinstance(r, dict) and r.get("_method") == "text" and r.get("_src") == src
                    and r.get("_dup_of") and _ident(r) == _ident(rec) for r in store):
                store.append(rec)
    if negatives and isinstance(ctx.extra, dict):
        _mark_negative_doc(ctx.extra, src, negatives)
    return {"added": added, "rep": rep}


def _mark_negative_doc(extra: dict, src: str, negatives: list[dict]) -> None:
    """Ревью ПЛ-205 (замечание 2): документ, где разбор текста нашёл строку с
    массой «-1,50», отмечается в extra.disposal_acts служебной записью разбора
    текста — без полей fkko/mass_t (это не акт: сверка отходов и исключение
    отходов её не видят), только _src, _method="text" и _rejected. Иначе, когда
    других принятых строк у документа нет, analyzer._text_act_sources его не
    знает, и ИИ-строка того же акта с массой 1.50 (знак модель теряет, а
    mass_in_text находит «1,50» внутри «-1,50») ложилась в базу +1,50 т молча.
    С отметкой ИИ-строки документа идут в дубли/сомнения, как у любого
    документа, разобранного по тексту. Запись есть у документа — второй раз не
    кладётся."""
    from ecodoc.ai.analyzer import _doc_base
    store = extra.setdefault("disposal_acts", [])
    if not isinstance(store, list):
        return
    base = _doc_base(src)
    if any(isinstance(r, dict) and r.get("_method") == "text" and _doc_base(r.get("_src")) == base
           for r in store):
        return
    store.append({"_src": src, "_method": "text",
                  "_rejected": "масса со знаком «-» (корректировка, сторно?) — строки в акт не приняты",
                  "_rows": [dict(n) for n in negatives]})


def render_lines(recs: list[dict], src_name: str) -> list[str]:
    out = []
    for r in recs:


        out.append(f"  ▸ {src_name} (лист {r.get('_page') or 1}) — {r.get('fkko')} "
                   f"{(r.get('waste_name') or '')[:50]}: {r.get('_mass_raw') or r.get('mass_t') or '—'} т, "
                   f"{r.get('period') or r.get('date') or 'период не найден'}, "
                   f"→ {r.get('counterparty') or '—'}"
                   + (f" ({r['operation']})" if r.get("operation") else "")
                   + (f"; объём {r['volume_m3']} м3" if r.get("volume_m3") else ""))
    return out


__all__ = ["extract", "is_act_doc", "parse_header", "parse_rows", "merge_into",
           "render_lines", "catalog_name"]
