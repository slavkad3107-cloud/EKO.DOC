"""Таблицы отходов из ООС/ПНООЛР — детерминированно, без ИИ.

Эколог (08.09.2026): «ООС загружен был», а нормативов нет — ИИ-разбор
279-страничного тома упирался в лимиты облака и молчал. Между тем сводные
таблицы «Количество отходов, ожидаемых при проведении строительных работ» /
«… при эксплуатации» в тексте ООС читаются напрямую: наименование, код по
ФККО, класс, м³, т. Здесь они разбираются по тексту страниц (в т.ч. из
кэша текста и после OCR) и отдаются в том же виде, что ждёт
`analyzer._merge_oos_wastes` (stage, fkko, name, hazard_class, mass_t,
volume_m3, density, page).

Текст таблицы из PDF приходит «рваным»: наименование разбито по строкам,
иногда его хвост стоит ПОСЛЕ кода, два числа могут стоять в одной строке,
рядом мелькают номера строк. Поэтому опора — код ФККО: наименование и
класс берутся из каталога ФККО (если код там есть), а из текста — только
числа после кода (объём и масса, порядок — по шапке таблицы).
"""
from __future__ import annotations

import re



_CODE = re.compile(r"^\s*(\d(?:\s?\d){10})\s*$")



_NAME_CODE = re.compile(r"^\s*(?P<name>[^\n]*?[А-ЯЁа-яё][^\n]*?)[\s,;:–—-]*[(\[/]?\s*"
                        r"(?:код\w*(?:\s+по)?(?:\s+фкко)?\s*[:№-]?\s*)?"
                        r"(?<![\d,.])(?P<code>\d(?: ?\d){10})(?![\d,.])\s*[)\]/]?\s*[.;,]?\s*$", re.I)


_NAME_CODE_HDR = re.compile(r"(?:наименован|вид\w*\s+отход)[^\n]*(?:код|фкко)", re.I)


def _row_code_line(t: str) -> bool:
    """Строка начинает строку таблицы отходов: код ФККО отдельной ячейкой
    или наименование с кодом в хвосте (_NAME_CODE)."""
    return bool(_CODE.match(t) or _NAME_CODE.match(t))
_CLASS = re.compile(r"^\s*(I{1,3}|IV|V|[1-5])\s*(класс[а-я]*)?\s*$", re.I)
_NUMS = re.compile(r"(?<![\d,.])-?\d{1,7}(?:[.,]\d{1,4})?(?![\d,.])")
_DASH = re.compile(r"^\s*[-–—]\s*$")
_HEAD = re.compile(r"таблица\s*[\d.]*\s*[-–—]?\s*([^\n]{0,120})", re.I)
_STOP = re.compile(r"^\s*(всего|итого)\b", re.I)
_MEASURE = re.compile(r"оператор|размещен|утилизац|обезвреж|обработк|передач|лицензи|договор|"
                      r"полигон|захорон|накоплен|спецавтотранспорт|вывоз|переработ|"
                      r"специализирован|организац[а-я]*,? имеющ|региональн|"
                      r"^(передача|сдача|продажа|использован)", re.I)




_OP_WORDS = (("обработк", "обработка"), ("обезвреж", "обезвреживание"),
             ("утилизац", "утилизация"), ("размещен", "размещение"),
             ("захорон", "захоронение"), ("переработ", "переработка"),
             ("передач", "передача"), ("накоплен", "накопление"))



_OP_LEAD = (r"(?:(?:переда[её]тся|передаются|направля[ею]тся|вывоз(?:ится|ятся)?|сда[её]тся|сдаются|"
            r"сдача|вывоз)\s+)?на\s+")







_OP_VERB = (r"(?:переда[её]тся|передаются|направля[ею]тся|вывоз(?:ится|ятся)?|сда[её]тся|сдаются|"
            r"сдача|вывоз)")
_OP_ANY = r"(?:обработк|обезвреж|утилизац|размещ|захорон|переработ)[а-яё]*"
_OP_ACC = r"(?:размещение|утилизацию|обработку|обезвреживание|захоронение|переработку)(?![а-яё])"
_OP_GEN = r"(?:размещения|утилизации|обработки|обезвреживания|захоронения|переработки)(?![а-яё])"



_OP_VERB_LEAD = _OP_VERB + r"(?![а-яё])(?:\s+[^\n]{0,160}?)??\s+(?:на|для|в)\s+"



_OP_BARE = re.compile(r"^\s*(?:для\s+" + _OP_GEN + r"|в\s+" + _OP_ACC + r")", re.I)


_NAME_DANGLE = re.compile(r"(?:^|[\s,(])(?:не|и|или|(?:не)?пригодн[а-яё]*|подлежащ[а-яё]*|предназначенн[а-яё]*|"
                          r"используем[а-яё]*|направляем[а-яё]*|передаваем[а-яё]*|поступающ[а-яё]*)\s*,?\s*$"
                          r"|,\s*$", re.I)
_OP_LINE = re.compile(r"^\s*(?P<lead>" + _OP_VERB_LEAD + r"(?=" + _OP_ANY + r")|на\s+|в\s+(?=" + _OP_ACC
                      + r")|для\s+(?=" + _OP_GEN + r"))?"
                      r"(?P<op>(?:обработк|обезвреж|утилизац|размещен|захорон|"
                      r"переработ|передач|накоплен)[а-яё]*)(?P<tail>[^\d\n]{0,80}?)\s*(?P<fn>\d)?\s*\)?\s*$",
                      re.I)
_FOOTNOTE = re.compile(r"^\s*(?P<n>\d)\s*[-–—)]\s*(?P<t>\S.*)$")




_FOOTNOTE_DOT = re.compile(r"^\s*(?P<n>\d)\s*[.)]\s*(?P<t>(?![\d.]).*)$")
_NOTE_HEAD = re.compile(r"^\s*примечани\w*\s*[:.]?\s*(?P<rest>.*)$", re.I)
_ORG_RX = re.compile(r"(?P<opf>ООО|ЗАО|АО|ОАО|ПАО|НАО|МУП|ГУП|ФГУП|СПб ГУП|ИП|000|OOO|3АО)\s*"
                     r"[«\"“]\s*(?P<name>[^»\"”\n]{2,80}?)\s*[»\"”]", re.I)
_OPF_FIX = {"000": "ООО", "OOO": "ООО", "3АО": "ЗАО"}
_LIC_RX = re.compile(r"лиц(?:ензи\w*|\.)\s*(?:серия\s*)?(?:№\s*)?"
                     r"(?P<no>[А-ЯA-Z]?\d[\w/-]*(?:\s*№\s*\d+)?)"
                     r"(?:\s*(?:от|выдан\w*:?)\s*(?P<date>\d{1,2}[\s.]+(?:\d{1,2}|[а-я]+)[\s.]+\d{2,4})\s*г?\.?)?",
                     re.I)
_LIC_DATE_FIRST = re.compile(r"лиценз\w*\s+от\s+(?P<date>\d{1,2}\.\d{1,2}\.\d{2,4})\s*г?\.?\s*"
                             r"№\s*(?P<no>[А-ЯA-Z]?\d[\w/-]*)", re.I)
_GRORO_RX = re.compile(r"(?:ГРОРО|реестр\w*\s+(?:объектов\s+)?размещения\s+отходов)[^\n]{0,80}?"
                       r"№?\s*(?P<no>\d{2}-\d{5}-[ЗЗ3]-\d{5}-\d{6})", re.I)


_DECISION_HEAD = re.compile(r"решени\w+\s+по\s+(?:утилизации|обращению)[^\n]{0,60}отход", re.I)
_DECISION_SECTION = re.compile(r"отходы,?\s+подлежащие\s+передаче\s+на\s+(?P<op>[а-яё]+)", re.I)




_DECISION_END = re.compile(r"^\s*(?:(?:итого|всего)\s*(?::|за\s+период\b|по\s+(?:объекту|таблице)\b)|"
                           r"(?-i:[Сс]тадия|[Ээ]тап|Период)\s+(?:строительства|эксплуатации)\s*$)", re.I)


_SUBSECTION = re.compile(r"^\s*\d{1,2}(?:\.\d{1,2})+\.?\s+[А-ЯЁ][а-яё]+\s+[а-яё]")


_STAMP_LINE = re.compile(r"^\s*(?:кол\.?\s*уч?\.?|№\s*док\.?|лист|изм\.?(?:\s+кол\.?\s*уч\.?)?|"
                         r"подпись(?:\s+и)?(?:\s+дата)?|дата|подп\.?\s+и\s+дата|взам(?:ен)?\.?\s+инв\.?\s*№?|"
                         r"инв\.?\s*№\s*подл\.?|\d+/\S+\.(?:тч|пз)|(?:продолжение|окончание)\s+табл\w*.*)\s*$",
                         re.I)


_DEC_NUM = r"(?:\d{1,3}(?:[  ]\d{3})+|\d+)(?:[.,]\d+)?"
_LEAD_NUM = re.compile(r"^\s*(?P<num>[-–—]|" + _DEC_NUM + r"(?:\s+" + _DEC_NUM + r")?)\s+"
                       r"(?P<rest>(?:специализирован|(?:ООО|ЗАО|ОАО|ПАО|НАО|АО|МУП|ГУП|ФГУП|ИП)\s*[«\"“]).*)$",
                       re.I)

_RECV_CELL = re.compile(r"^(?:специализирован|ная\s+организац|организац)", re.I)
_DEC_SKIP = re.compile(r"^(?:специализирован\w*|ная\s+организац\w*|организац\w*|перевозчик\w*|получател\w*|"
                       r"название\s+отход\w*|количеств\w*|отходов|м3|т)(?![\w])", re.I)
_SITE_RX = re.compile(r"МВНО\s*№\s*(?P<n>\d+)\s*[-–—:.]?\s*(?P<t>.*)$", re.I)
_SITE_STOP = re.compile(r"^\s*(зона\s+складирования|септик|грунт,|количество\s+контейнеров|"
                        r"площадка\s+для\s+контейнера|периодичность|для\s+исключения|сбор,|"
                        r"бытовые,|n\s*=|р\s*=|\d+[,.]\d+\s*[-–—]\s*коэффициент)", re.I)
_SITE_KINDS = ((r"камер\w*\s+мойки", "камера мойки колёс"), ("бункер", "бункер"),
               ("контейнер", "контейнер"), ("ёмкост|емкост", "ёмкость"),
               ("отвал", "отвал"), ("септик", "септик"), ("площадк", "площадка"),
               (r"корпус\w*\s+установк", "корпус установки"))
_NUM_WORDS = {"один": 1, "одного": 1, "два": 2, "три": 3, "четыре": 4, "пять": 5,
              "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10}
_MACH_HEAD = re.compile(r"характеристик\w+\s+автомобилей/дорожной\s+техники", re.I)
_MACH_CAT = re.compile(r"^\s*(колесн\w+|гусеничн\w+)\s*$", re.I)
_JUNK = re.compile(r"^(№|вид отхода|наименование.*|код по фкко|класс|опасно|опасности|сти|"
                   r"количество|ожидаемых|отходов|мероприятие по|обращению с|отходом|"
                   r"м3|м³|куб\.?\s?м|т|изм\.|кол\.уч\.|лист|№док\.|подпись|дата|"
                   r"взамен инв\.№|подпись и дата|инв\.№ подл)\s*$", re.I)
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}
_VOL_HDR = re.compile(r"^\s*(м3|м³|куб\.?\s?м)(/(год|период))?\s*$", re.I)
_MASS_HDR = re.compile(r"^\s*(т|тонн[а-я]*)(/(год|период))?\s*$", re.I)




_TABLE_NO = re.compile(r"^\s*таблица\s*(?P<no>\d+(?:\.\d+)*)\s*[-–—:.]?\s*(?P<rest>.*)$", re.I)




_CODE_INLINE = re.compile(r"(?<![\d,.])(?P<code>\d(?: ?\d){10})(?![\d,.]| ?\d)")

_CODE_LABEL_TAIL = re.compile(r"[/(\[«]?\s*(?:код\w*(?:\s+по)?(?:\s+фкко)?)?\s*[:№]?\s*$", re.I)


_FUNC_WORDS = {"и", "в", "с", "на", "от", "по", "при", "для", "из", "к", "о",
               "об", "со", "их", "или", "под", "над"}





_LIMIT_WORDS = {"не", "без", "исключая", "исключением", "кроме", "только", "практически"}

_CALC_HEAD = re.compile(r"расч[её]т\w*", re.I)

_CALC_STEM_STOP = {"отход", "отхо", "накоп", "нако", "види", "вид", "след", "врем", "ство",
                   "коли", "расч", "обра", "норм", "объе", "масс", "коль"}













_SITE_SOURCES = (
    (re.compile(r"мойк\w*\s+(?:кол[её]с|автотранспорт\w*|автомобил\w*|машин\w*|техник\w*)|автомойк\w*", re.I),
     "мойка колёс"),
    (re.compile(r"септик\w*|выгреб\w*", re.I), "септик"),
    (re.compile(r"биотуалет\w*|туалетн\w+\s+кабин\w*", re.I), "туалетные кабины"),
    (re.compile(r"нефтеловушк\w*|нефтеуловител\w*|бензомаслоотделител\w*|маслобензоотделител\w*|"
                r"бензомаслоуловител\w*", re.I), "нефтеловушка"),
    (re.compile(r"\bлос\b|локальн\w+\s+очистн\w*|очистн\w+\s+сооружен\w*|очистн\w+\s+установк\w*", re.I),
     "очистные сооружения"),
    (re.compile(r"жироуловител\w*|жироотделител\w*", re.I), "жироуловитель"),
    (re.compile(r"пескоуловител\w*|песколовк\w*|пескоотделител\w*", re.I), "песколовка"),
    (re.compile(r"отстойник\w*", re.I), "отстойник"),
    (re.compile(r"\bгоу\b|газоочистн\w*|пылеуловител\w*|пылегазоочист\w*|циклон\w*|рукавн\w+\s+фильтр\w*", re.I),
     "газоочистная установка"),
    (re.compile(r"столов\w*|пищеблок\w*|буфет\w*", re.I), "столовая"),
    (re.compile(r"медпункт\w*|медицинск\w+\s+(?:кабинет|пункт)\w*", re.I), "медпункт"),
    (re.compile(r"сварочн\w*|сварк\w*", re.I), "сварочный пост"),
    (re.compile(r"бетонн\w+\s+(?:узл|узел|завод)\w*|растворн\w+\s+узл\w*|\bбру\b|\bрбу\b|бетоносмесител\w*", re.I),
     "бетонный узел"),
    (re.compile(r"компрессорн\w*", re.I), "компрессорная"),
    (re.compile(r"котельн\w*", re.I), "котельная"),

    (re.compile(r"ремонтн\w+\s+(?:зон|мастерск|бокс|цех)\w*|мастерск\w*|\b(?-i:СТО)\b|"
                r"пункт\w*\s+(?:технического\s+обслуживания|то)\b", re.I), "ремонтная зона"),
    (re.compile(r"окрасочн\w*|покрасочн\w*|малярн\w*", re.I), "окрасочные работы"),
    (re.compile(r"аккумуляторн\w*", re.I), "аккумуляторная"),
    (re.compile(r"\bдэс\b|\bдгу\b|дизель[\s-]*генератор\w*|дизельн\w+\s+электростанци\w*", re.I),
     "дизельная электростанция"),
    (re.compile(r"\bазс\b|склад\w*\s+гсм|топливозаправ\w*", re.I), "склад ГСМ"),
    (re.compile(r"лаборатори\w*", re.I), "лаборатория"),
    (re.compile(r"бытовк\w*|бытов\w+\s+городк\w*|стройгородк\w*|административно-бытов\w*", re.I), "бытовки"),
)

_SITE_KIND_WORDS = re.compile(
    r"\b(?:камер\w*|контейнер\w*|бункер\w*|[её]мкост\w*|отвал\w*|площадк\w*|корпус\w*|установк\w*|"
    r"бак\w*|бочк\w*|поддон\w*|мешк\w*|ящик\w*|металлическ\w*|пластиков\w*|закрыт\w*|открыт\w*|"
    r"крышк\w*|объ[её]м\w*|шт)\b", re.I)

_SOURCE_STEM_STOP = {"отход", "накоп", "време", "строи", "площа", "участ", "здани", "помещ", "корпу",
                     "терри", "объек", "работ", "произ", "пункт", "устан", "систе", "строй", "времн"}


_SITE_STEM_STOP = {"отход", "отхо", "накоп", "нако", "види", "вид", "след", "врем", "ство"}


def _stage_of(heading: str) -> str:
    """Стадия по заголовку таблицы. «Снос» — отдельным словом: «опасности»
    («класс опасности … при эксплуатации») содержит «снос» внутри слова и
    стройкой не делает (ревью ЗП-7)."""
    h = heading.lower().replace("ё", "е")
    if "строител" in h or re.search(r"(?<![а-я])снос", h) or "демонтаж" in h:
        return "строительство"
    if "эксплуатац" in h:
        return "эксплуатация"
    return ""


def _clean_name(lines: list[str]) -> str:
    keep = []
    for ln in lines:
        t = ln.strip(" \t;")
        if not t or _JUNK.match(t) or _MEASURE.search(t) or _DASH.match(t):
            continue
        if _STOP.match(t) or _CLASS.match(t) or re.fullmatch(r"\d{1,3}", t):
            continue
        if _NUMS.fullmatch(t):
            continue
        keep.append(t)
    name = " ".join(keep)
    name = re.sub(r"\s+", " ", name).strip(" ,;")
    return name[:200]






_CELL = re.compile(r"(?<![\d,.])-?(?:\d{1,3}(?:[  ]\d{3})+|\d+)(?:[.,]\d+)?(?![\d,.])")
_THOUSANDS_SPACE = re.compile(r"^-?\d{1,3}(?: \d{3})+(?:[.,]\d+)?$")
_UNIT_TAIL = re.compile(r"\s*(м3|м³|куб\.?\s?м|т|тонн\w*|т/год)\.?\s*$", re.I)


def _cell_numbers(line: str) -> list[str] | None:
    """Числа строки-ячейки таблицы или None, если строка — не числовая ячейка.

    Сквозная проверка (19.09.2026): «189 718,45» читалось как «718,45»
    (пробел — разделитель тысяч), дробь длиннее 4 знаков терялась, грунт
    выходил 111 т вместо 189 718 т. Числовая ячейка — строка, в которой нет
    ничего, кроме чисел, единиц измерения и разделителей."""
    t = line.strip()
    if not t:
        return None
    if _DASH.match(t):
        return [""]
    rest = _CELL.sub(" ", t)
    rest = re.sub(r"(м3|м³|куб\.?\s?м|тонн\w*|т/год|т|[/;|])", " ", rest, flags=re.I)
    if rest.strip():
        return None
    return [m.group(0).replace(" ", "").replace(" ", "").replace(",", ".")
            for m in _CELL.finditer(t)]


def _glued_cells(line: str) -> list[str] | None:
    """«5 250,0» одной строкой — не разделитель тысяч, а две склеенные ячейки
    (объём и масса), если так они дают правдоподобную плотность
    (0,1–5 т/м³ в любом порядке граф); иначе None. Разделитель NBSP —
    всегда тысячи (ревью Opus, мелочь 7)."""
    t = line.strip()
    if "\xa0" in t or not _THOUSANDS_SPACE.match(t):
        return None
    a, b = t.split(" ", 1)
    parts = [a.replace(",", "."), b.replace(" ", "").replace(",", ".")]
    try:
        x, y = float(parts[0]), float(parts[1])
    except ValueError:
        return None
    if x <= 0 or y <= 0:
        return None
    ratio = y / x
    if 0.1 <= ratio <= 5 or 0.1 <= 1 / ratio <= 5:
        return parts
    return None


def _cell_ahead(lines: list[str], start: int, bound: int) -> bool:
    """Дальше в этой же строке таблицы есть ещё числовая ячейка."""
    k = start
    while k < len(lines) and k < bound:
        t = lines[k].strip()
        if _row_code_line(t) or _STOP.match(t) or _HEAD.search(t):
            return False
        if _cell_numbers(t) is not None:
            return True
        k += 1
    return False


def _small_int(t: str, nums: list[str]) -> bool:
    """Ячейка — одно малое целое без дробной части («5», «12»): номер строки,
    класс опасности арабской цифрой или круглое количество."""
    return len(nums) == 1 and bool(nums[0]) and "." not in nums[0] \
        and len(nums[0].lstrip("-")) < 3 and not _DASH.match(t)





_OP_CELL_START = re.compile(r"^\s*(?:обработк|обезвреж|утилизац|размещ|захорон|переработ|передач|"
                            r"накоплен|вывоз|сдача|продажа|использован|региональн|оператор|"
                            r"спецавтотранспорт|специализирован|лицензи|договор|полигон|"
                            r"самовывоз|сбор\b|хранени|транспортир)", re.I)
_NEXT_ROW_TEXT = 15


def _next_row_at(lines: list[str], start: int) -> bool:
    """С этой строки начинается СЛЕДУЮЩАЯ строка таблицы: дальше либо сразу
    код ФККО (графы «№ | код | наименование»), либо наименование (текст, не
    ячейка графы обращения), а за ним — код ФККО, без числовых ячеек между
    ними (ревью ЗП-1, B13: «Утилизация» после «2» — графа обращения той же
    строки, а не наименование следующей; последняя строка таблицы кода за
    собой не имеет). Границей строки таблицы поиск не ограничен — длинное
    наименование следующего отхода идёт до _NEXT_ROW_TEXT строк."""
    k, text = start, 0
    while k < len(lines) and text <= _NEXT_ROW_TEXT:
        t = lines[k].strip()
        k += 1
        if not t:
            continue
        if _row_code_line(t):
            return True
        if _STOP.match(t) or _HEAD.search(t) or _cell_numbers(t) is not None:
            return False
        if text == 0 and _OP_CELL_START.match(t):
            return False
        text += 1
    return False


def _row_no_next(t: str, nums: list[str], row_no: int | None, lines: list[str], k: int) -> bool:
    """Ячейка t (строка k) — номер СЛЕДУЮЩЕЙ строки таблицы: малое целое,
    равное row_no + 1, и с неё начинается следующая строка (_next_row_at)."""
    return row_no is not None and _small_int(t, nums) and int(nums[0]) == row_no + 1 \
        and _next_row_at(lines, k + 1)


def _cells_ahead(lines: list[str], start: int, bound: int, row_no: int | None = None) -> int:
    """Сколько числовых ячеек (прочерк — тоже графа) дальше в этой строке
    таблицы — до следующего кода/итога; номер следующей строки (row_no + 1,
    за ним наименование и код следующей строки) не считается и кончает
    строку."""
    n, k = 0, start
    while k < len(lines) and k < bound:
        t = lines[k].strip()
        if _row_code_line(t) or _STOP.match(t) or _HEAD.search(t):
            break
        nums = _cell_numbers(t)
        if nums is not None:
            if _row_no_next(t, nums, row_no, lines, k):
                break
            n += 1
        k += 1
    return n


def _numbers(lines: list[str], start: int, limit: int = 16,
             row_no_before: bool = False, *, row_no: int | None = None,
             no_col: bool | None = None, code: str = "", class_col: bool = False,
             info: dict | None = None, want: int = 2) -> list[str]:
    """Две графы количества после кода (объём и масса в порядке шапки).

    Идём по строкам до следующего кода/итога; берём только строки-ячейки.
    Малое целое без дробной части («5», «12») по величине не угадывается
    (ПЛ-12, P6-25: «12» м³ без графы «№» терялось, масса вставала в графу
    объёма) — решают проверяемые признаки:
      * row_no — номер ЭТОЙ строки, стоявший перед кодом в графе «№». Малое
        целое после кода — номер СЛЕДУЮЩЕЙ строки, только если оно равно
        row_no + 1 и с него начинается следующая строка: дальше код ФККО
        либо наименование (не графа обращения: «Утилизация», «Вывоз …») и за
        ним код (_next_row_at); иначе это количество — в том числе в
        последней строке таблицы и при графе обращения после числа (ревью
        ЗП-1). Номер следующей строки, а графы количества у строки ещё не
        найдено — количество это или номер, не понять: количество не
        пишется, сомнение (info["doubt"]);
      * no_col — в шапке таблицы есть графа «№» (True), нет (False), шапка
        не видна (None). Нет графы «№» — малые целые не пропускаются вовсе.
        Графа есть (или шапка не видна), а номера перед кодом у строки нет
        (перенос страницы) — прежнее правило: первое малое целое — номер
        строки, пропускается, но с сомнением;
      * класс арабской цифрой: первая ячейка — одна цифра 1–5, равная 11-му
        знаку кода (code), когда в шапке графа «класс» стоит между кодом и
        количеством (class_col) либо дальше в строке ещё не меньше двух
        числовых ячеек, — это класс опасности, не количество. Только если
        между кодом и ней класса ещё не было: после «IV» (римский класс уже
        прочитан) «4» — объём, а не второй класс (ревью ЗП-1).
    row_no_before — прежний флаг «номер перед кодом был» без самого номера
    (вызовы до ПЛ-12): малое целое — количество, только если дальше есть
    ещё ячейка.

    Единственная ячейка строки вида «5 250,0» с правдоподобной плотностью
    при делении — две склеенные графы (мелочь 7).

    info (необязательный словарь) получает: end — строка после последней
    прочитанной ячейки количества; doubt — текст сомнения («» — сомнений
    нет); single — найдено одно значение вместо двух граф; class_skipped.

    want — сколько граф количества читать (подграфы по годам «2025 | 2026 |
    Всего» — по числу подграф; по умолчанию 2)."""
    out: list[str] = []
    glued: list[str] | None = None
    doubt = ""
    class_skipped = False
    class_seen = False
    bound = start + limit
    j = end = start
    while j < len(lines) and j < bound and len(out) < want:
        t = lines[j].strip()
        if _row_code_line(t) or _STOP.match(t) or _HEAD.search(t):
            break
        nums = _cell_numbers(t)
        if nums is None and t and _CLASS.match(t):
            class_seen = True
        if nums is not None:
            small = _small_int(t, nums)
            if small and not out and not class_skipped and not class_seen and code \
                    and nums[0] in "12345" and nums[0] == code[-1] \
                    and (class_col or _cells_ahead(lines, j + 1, bound, row_no) >= 2):
                class_skipped = True
                end = j + 1
                j += 1
                continue
            if small:
                v = int(nums[0])
                if row_no is not None:
                    if _row_no_next(t, nums, row_no, lines, j):
                        if not out:
                            doubt = (f"количество прочитано не полностью: после кода найдено «{v}» — "
                                     f"номер следующей строки ({v}) или количество? В базу не записано, "
                                     "проверьте по таблице")
                        break
                elif no_col is False:
                    pass
                elif row_no_before:
                    if not out and not _cell_ahead(lines, j + 1, bound):
                        j += 1
                        continue
                elif not out:
                    doubt = (f"количество прочитано не полностью: после кода «{v}» принято за номер "
                             "строки (номера перед кодом нет — перенос страницы?) — номер строки "
                             "или количество? Проверьте по таблице")
                    j += 1
                    continue
            if not out and len(nums) == 1:
                glued = _glued_cells(t)
            out.extend(nums)
            end = j + 1
        j += 1
    if len(out) == 1 and glued:
        out = glued
    if info is not None:
        info.update(end=end, doubt=doubt, class_skipped=class_skipped,
                    single=len([x for x in out if x]) == 1 and len(out) == 1)
    return out[:want]


def _class_near(lines: list[str], idx: int) -> int:
    """Класс опасности рядом с кодом (до 2 строк выше и до 3 ниже)."""
    for k in list(range(idx + 1, min(len(lines), idx + 4))) + [idx - 1, idx - 2]:
        if 0 <= k < len(lines):
            m = _CLASS.match(lines[k].strip())
            if m:
                tok = m.group(1).upper()
                return _ROMAN.get(tok) or int(tok)
    return 0






_VOL_TAIL = re.compile(r"(?:м3|м³|куб\.?\s?м)\.?(?:/\w+\.?)?\)?\s*$", re.I)
_MASS_TAIL = re.compile(r"(?:(?<=[\s,(])т|тонн\w*)\.?(?:/\w+\.?)?\)?\s*$", re.I)

_DENS_HDR = re.compile(r"плотн|(?:т|кг)\s*/\s*(?:м3|м³|куб)", re.I)


_FIRST_CELL = re.compile(r"^\s*(?:наименован|вид\w*\s+отход|код(?![а-яё]))", re.I)


_VOL_HINT = re.compile(r"^\s*(?:объ[её]м|м3|м³|куб\.?\s?м)", re.I)
_VOL_HINT_CELL = 40
_HINT_STOP = re.compile(r"наименован|код|класс|масс|количеств|получател|обращени|№", re.I)


def _qty_col_kind(t: str) -> str:
    """Строка шапки — графа количества: «vol» (м³), «mass» (т), «» — нет.
    Ячейка «м3»/«т» целиком — всегда; единица в конце строки («Количество,
    т», «Норматив образования отходов, т/год») — при любой длине строки, если
    в ней нет цифр (кроме «м3» и года «2025»): строка абзаца («… составит 15
    т») графой не считается; плотность («т/м3») — не графа."""
    if _VOL_HDR.match(t):
        return "vol"
    if _MASS_HDR.match(t):
        return "mass"
    s = str(t or "").strip()
    if _DENS_HDR.search(s) or re.search(r"\d", re.sub(r"м3|(?<!\d)(?:19|20)\d\d(?!\d)", "", s, flags=re.I)):
        return ""
    if _VOL_TAIL.search(s):
        return "vol"
    if _MASS_TAIL.search(s):
        return "mass"
    return ""


def _qty_cols(lines: list[str], lo: int, hi: int) -> dict:
    """Графы количества шапки lines[lo:hi]: vol / mass — строка первой графы
    м³ / т (None — нет), exact — ячейки «м3»/«т» целиком (главнее «…, т» в
    строке заголовка), hint — графа объёма без единицы («Объём» | «Масса, т»;
    None — нет). Строки до первой ячейки шапки («№», «Наименование …», «Код
    …») — заголовок таблицы и его перенос: по их хвосту графа не
    определяется. Строка «Объём …» — сама графа массы, если следом идёт её
    единица отдельной строкой («Объем образования» + «т/год», «Годовой объем
    образования» + «т»), — не графа объёма."""
    lo = max(0, lo)
    first = next((k for k in range(lo, hi) if _NO_HDR.match(lines[k]) or _FIRST_CELL.match(lines[k])), None)
    vi = mi = hint = None
    exact: dict[str, int] = {}
    for k in range(lo, hi):
        t = lines[k]
        if _VOL_HDR.match(t) or _MASS_HDR.match(t):
            kind = "vol" if _VOL_HDR.match(t) else "mass"
            exact.setdefault(kind, k)
        elif first is not None and k < first:
            continue
        else:
            kind = _qty_col_kind(t)
        if vi is None and kind == "vol":
            vi = k
        if mi is None and kind == "mass":
            mi = k
        if not kind and hint is None and len(t.strip()) <= _VOL_HINT_CELL and _VOL_HINT.search(t):
            unit_below = False
            nxt = [x for x in lines[k + 1:hi] if x.strip()][:2]
            for x in nxt:
                if _MASS_HDR.match(x):
                    unit_below = True
                    break
                if _qty_col_kind(x) or _HINT_STOP.search(x):
                    break
            if not unit_below:
                hint = k
    if len(exact) == 2:
        vi, mi = exact["vol"], exact["mass"]
    return {"vol": vi, "mass": mi, "hint": hint}


def _header_order(lines: list[str], upto: int, start: int = 0) -> str:
    """«vol» — в шапке сначала м³, потом т (обычно); «mass» — наоборот;
    «» — шапка не найдена. Смотрим только шапку ЭТОЙ таблицы (от заголовка
    до первого кода) — иначе колонки соседней мелкой таблицы выше путали
    порядок. Графы — как в _header_info (_qty_cols: «т» отдельной строкой либо
    в конце строки любой длины: «Количество, т», «Норматив образования
    отходов, т/год», «…, тонн»; так же м³). В шапке названа одна графа
    количества (В-060 п. 3): только масса — «mass» (одно число строки —
    масса, не объём), только объём — «vol»; масса и графа объёма без единицы
    («Объём» | «Масса, т») — по порядку граф (одно число при них — сомнение
    строки, _header_info.two)."""
    q = _qty_cols(lines, max(start, upto - 40), upto)
    vi, mi = q["vol"], q["mass"]
    if vi is None and mi is None:
        return ""
    if vi is None and q["hint"] is not None:
        vi = q["hint"]
    if mi is not None and (vi is None or mi < vi):
        return "mass"
    return "vol"




_NO_HDR = re.compile(r"^\s*(?:№|N)\s*(?:п\s*/?\s*п\.?)?\s*$|^\s*№\s*п\s*/?\s*п|^\s*№\s+[А-ЯЁа-яё]", re.I)
_HDR_WORD = re.compile(r"наименован|код|количеств|класс|^\s*(?:м3|м³|т)(?:/\w+)?\s*$|куб\.?\s?м", re.I)
_QTY_HDR = re.compile(r"количеств|^\s*(?:м3|м³|т|тонн\w*)(?:/\w+)?\s*$|куб\.?\s?м|,\s*(?:м3|м³|т)\b", re.I)
_OP_HDR = re.compile(r"мероприяти\w*\s+по\s+обращени|цел\w*\s+накоплени|способ\w*\s+обращени", re.I)


_YEAR_COL = re.compile(r"^\s*((?:19|20)\d\d)\s*(?:г\.?|год\w*)?\s*$", re.I)
_TOTAL_COL = re.compile(r"^\s*(?:всего|итого)\s*[:.]?\s*$", re.I)


def _header_info(lines: list[str], head: int) -> dict:
    """Шапка таблицы отходов от заголовка (строка head) до первого кода ФККО
    (ПЛ-12): no_col — есть ли графа «№» (None — шапки не видно: таблица
    продолжается на другом листе либо шапки нет); class_col — графа класса
    стоит между графой кода и графами количества; two — в шапке названы обе
    графы количества (м³ и т)."""
    k = head + 1
    while k < len(lines) and k < head + 40 and not _row_code_line(lines[k]):
        k += 1
    win = [x for x in lines[head + 1:k]]
    if not any(_HDR_WORD.search(x) for x in win):
        return {"no_col": None, "class_col": False, "two": None}
    no_col = any(_NO_HDR.match(x) for x in win)
    ki = next((n for n, x in enumerate(win) if re.search(r"\bкод", x, re.I)), None)
    ci = next((n for n, x in enumerate(win) if re.match(r"^\s*класс", x, re.I)), None)
    qi = next((n for n, x in enumerate(win) if _QTY_HDR.search(x)
               and (ki is None or n > ki)), None)
    class_col = ki is not None and ci is not None and ki < ci and (qi is None or ci < qi)



    q = _qty_cols(lines, head + 1, k)
    vol = q["vol"] is not None or q["hint"] is not None
    mass = q["mass"] is not None


    om = _OP_HDR.search(" ".join(win))
    op_name = ""
    if om:
        w = om.group(0).lower()
        op_name = ("Мероприятие по обращению" if w.startswith("мероприят") else
                   "Цели накопления" if w.startswith("цел") else "Способ обращения")


    name_code = any(_NAME_CODE_HDR.search(x) for x in win)


    year_cols: list[str] = []
    if qi is not None:
        for x in win[qi + 1:]:
            t = x.strip()
            if not t:
                continue
            ym = _YEAR_COL.match(t)
            if ym:
                year_cols.append(ym.group(1))
            elif _TOTAL_COL.match(t):
                year_cols.append("всего")
            else:
                break
    if not any(c != "всего" for c in year_cols):
        year_cols = []
    return {"no_col": no_col, "class_col": class_col, "two": vol and mass, "op_col": bool(om),
            "op_name": op_name, "name_code": name_code, "year_cols": year_cols}


def _header_order_ahead(lines: list[str], head: int) -> str:
    """Порядок колонок по шапке сразу после заголовка таблицы — до первого
    кода ФККО. Нужен, когда шапка на одной странице, а строки — на следующей
    (ООС объекта Б: «т/год, м3/год» на стр. 56, отходы на стр. 57)."""
    k = head + 1
    while k < len(lines) and k < head + 40 and not _row_code_line(lines[k]):
        k += 1
    return _header_order(lines, k, start=head + 1)


def _norm_op(word: str) -> str:
    w = str(word or "").lower().replace("ё", "е")
    for stem, full in _OP_WORDS:
        if w.startswith(stem):
            return full
    return ""


def _name_dangles(t: str) -> bool:
    """Строка наименования оборвана на причастии/прилагательном, частице или
    запятой («Отходы …, не пригодные») — следующая строка её продолжение."""
    t = (t or "").strip()
    if not t or t.endswith("."):
        return False
    return bool(_NAME_DANGLE.search(t))


def _bare_op_ok(lines: list[str], j: int) -> bool:
    """Строка j с формой операции без глагола («Для утилизации», «В
    утилизацию») — ячейка графы операции, а не хвост наименования ФККО
    («… не пригодные» / «для утилизации»). Ячейка — только если это вся строка
    (без продолжения фразы), строка стоит после ячеек количества или кода своей
    строки (не сразу за строкой наименования) и ближайшая строка наименования
    выше не оборвана (_name_dangles). Строки другой формы — без изменений
    (True)."""
    t = lines[j].strip() if 0 <= j < len(lines) else ""
    if not _OP_BARE.match(t):
        return True
    m = _OP_LINE.match(t)
    if not m or m.group("tail").strip(" .,;:*)"):
        return False
    k = j - 1
    while k >= 0 and not lines[k].strip():
        k -= 1
    if k < 0:
        return False
    p = lines[k].strip()
    if not (_row_code_line(p) or _cell_numbers(p) is not None):
        return False
    while k >= 0:
        p = lines[k].strip()
        if p and _NAME_CODE.match(p) and not _CODE.match(p):
            return not _name_dangles(_NAME_CODE.match(p).group("name"))
        if p and not _CODE.match(p) and _cell_numbers(p) is None and not _CLASS.match(p):
            return not _name_dangles(p)
        k -= 1
    return True


def _unnamed_op_why(cell: str) -> str:
    """Причина сомнения по ячейке операции, из которой операция не прочитана:
    «слова операции нет» — только когда в ячейке действительно нет основы
    операции; слово есть, а фраза не разобрана — так и сказано."""
    m = re.search(r"(?<![а-яё])" + _OP_ANY, cell or "", re.I)
    if m:
        return (f"слово «{m.group(0)}» в ячейке есть, но операцию из этой записи "
                "прочитать не удалось")
    return "слова операции (утилизация, размещение, обезвреживание …) в ячейке нет"


def _handling_near(lines: list[str], start: int, limit: int = 16) -> tuple[str, str]:
    """(операция, номер сноски) из графы «Цели накопления»/«Мероприятие по
    обращению» — строки с операцией между кодом и количеством (объект Б:
    «Обработка1», «Утилизация 2») либо сразу после количества (общий случай:
    «размещение», «передача лицензированной организации»), в том числе с «на»
    и глаголом передачи («На утилизацию», «передается на размещение*») и
    сноской со скобкой («Утилизация 1)»); «на …» после операции — продолжение
    фразы ячейки («Передача» / «на утилизацию» — «передача»). Остановка — на
    следующем коде/итоге/заголовке; строки наименования следующего отхода
    операцией не считаются."""
    ops: list[str] = []
    fn = ""
    seen_cell = False
    j = start
    while j < len(lines) and j < start + limit:
        t = lines[j].strip()
        if _row_code_line(t) or _STOP.match(t) or _HEAD.search(t):
            break
        if _cell_numbers(t) is not None and not _DASH.match(t):
            if ops:
                break
            seen_cell = True
            j += 1
            continue
        m = _OP_LINE.match(t)
        if m and not _bare_op_ok(lines, j):
            m = None
        if m and m.group("lead") and ops:


            j += 1
            continue
        if m:
            op = _norm_op(m.group("op"))
            if op and op not in ops:
                ops.append(op)
            if m.group("fn") and not fn:
                fn = m.group("fn")
            j += 1
            continue
        if ops or seen_cell:


            if ops and _MEASURE.search(t) and not _CLASS.match(t) and len(ops) < 3 \
                    and j - start < limit and not re.fullmatch(r"\d{1,3}", t):
                j += 1
                continue
            break
        j += 1
    return "/".join(ops), fn


def _regional_operator_near(lines: list[str], start: int, limit: int = 16) -> bool:
    """В графе «Мероприятие по обращению» строки стоит «Региональный
    оператор» (одной строкой или двумя: «Региональный» / «оператор») —
    объект В, табл. 3.6.2.1 (ПЛ-11 п. 3): это получатель, а не операция.
    Ищется между кодом и следующим кодом/итогом/заголовком."""
    j = start
    while j < len(lines) and j < start + limit:
        t = lines[j].strip()
        if _row_code_line(t) or _STOP.match(t) or _HEAD.search(t):
            return False
        m = re.fullmatch(r"региональн\w*(?:\s+(оператор\w*))?", t, re.I)
        if m and (m.group(1) or (j + 1 < len(lines)
                                 and re.fullmatch(r"оператор\w*", lines[j + 1].strip(), re.I))):
            return True
        j += 1
    return False


def _org_name(m: re.Match) -> str:
    opf = m.group("opf")
    opf = _OPF_FIX.get(opf, opf.upper() if opf.lower() in ("ооо", "зао", "ао") else opf)
    name = re.sub(r"\s+", " ", m.group("name")).strip()
    return f"{opf} «{name}»"


def _license_in(text: str) -> str:
    """ЭКО.DOC."""
    t = re.sub(r"(\w-)\s+(\d)", r"\1\2", text)
    m = _LIC_RX.search(t)
    if not m:


        m2 = _LIC_DATE_FIRST.search(t)
        return f"№{m2.group('no').strip(' .,;')} от {m2.group('date')}" if m2 else ""
    no = m.group("no").strip(" .,;")
    date = re.sub(r"\s+", " ", m.group("date") or "").strip(" .")
    if re.fullmatch(r"\d{1,2}", no) and not date:
        return ""
    return f"{no} от {date}" if date else no


def parse_footnotes(text: str) -> dict[str, dict]:
    """ЭКО.DOC."""
    lines = text.splitlines()
    out: dict[str, dict] = {}
    cur: str | None = None
    buf: list[str] = []
    after_note = False

    def flush():
        if cur is None or not buf:
            return
        joined = re.sub(r"\s+", " ", " ".join(buf)).strip()
        m = _ORG_RX.search(joined)
        ops = [full for stem, full in _OP_WORDS
               if re.search(stem, joined, re.I) and full not in ("передача", "накопление")]
        out[cur] = {"text": joined[:400], "receiver": _org_name(m) if m else "",
                    "license": _license_in(joined), "handling": "/".join(ops[:2])}

    for i, ln in enumerate(lines):
        nh = _NOTE_HEAD.match(ln)
        if nh:
            flush()
            cur, buf = None, []
            after_note = True
            ln = nh.group("rest")
            if not ln.strip():
                continue
        m = _FOOTNOTE.match(ln) or (_FOOTNOTE_DOT.match(ln) if after_note else None)
        if m and (cur is None or int(m.group("n")) == int(cur) + 1):
            flush()
            cur, buf = m.group("n"), [m.group("t")] if m.group("t").strip() else []
            continue
        if cur is None:
            continue
        joined = " ".join(buf).rstrip()





        if not ln.strip() and joined:
            nxt = next((x for x in lines[i + 1:i + 4] if x.strip()), "")
            if re.match(r"^\s*[А-ЯЁ]", nxt):
                flush()
                cur, buf = None, []
            continue
        if ln.strip().startswith("*") or _SITE_RX.search(ln) \
                or re.match(r"^\s*на территории", ln, re.I) or len(buf) >= 12 \
                or (joined.endswith(".") and re.match(r"^\s*[А-ЯЁ][а-яё]", ln)):
            flush()
            cur, buf = None, []
            continue
        buf.append(ln)
    flush()
    return out


def _join_quoted(lines: list[str]) -> list[str]:
    """Организация, разбитая по строкам текста PDF («ЗАО» / «Полигон-1»»,
    «АО «Условный» / «экологический» / «оператор»»), склеивается в одну строку
    (до 4 строк, пока не закроется кавычка)."""
    out: list[str] = []
    i = 0
    while i < len(lines):
        t = lines[i].strip()
        if re.search(r"(?:^|\s)(ООО|ЗАО|АО|ОАО|ПАО|НАО|МУП|ГУП|ФГУП|ИП)\s*$", t) \
                and i + 1 < len(lines) and re.match(r"^\s*[«\"“]", lines[i + 1]):
            t = f"{t} {lines[i + 1].strip()}"
            i += 1
        if re.search(r"[«\"“][^»\"”]*$", t):
            k = 0
            while i + 1 < len(lines) and k < 3 and not re.search(r"[»\"”]", t):
                t = f"{t} {lines[i + 1].strip()}"
                i += 1
                k += 1
        out.append(t)
        i += 1
    return out


def _decision_starts(lines: list[str]) -> list[tuple[int, str, str]]:
    """Начала таблиц «Решения по утилизации/обращению … отходов» на листе:
    [(строка заголовка, номер таблицы, заголовок)]. Опора — строка «Таблица N
    – Решения …» (название может стоять на 1–2 строках ниже); без неё —
    первая строка с «Решения по …» (прежнее правило: фраза текста «Решения по
    обращению с каждым конкретным видом отхода …» перед таблицей объекта А, л. 120
    шапкой не считается, если ниже есть «Таблица 55 – Решения …»)."""
    out: list[tuple[int, str, str]] = []
    for i, ln in enumerate(lines):
        tm = _TABLE_NO.match(ln)
        if not tm:
            continue
        rest = tm.group("rest").strip()
        title = rest if rest else " ".join(x.strip() for x in lines[i + 1:i + 3])
        if _DECISION_HEAD.search(title):
            out.append((i, tm.group("no"), re.sub(r"\s+", " ", title).strip()))
    if not out:
        for i, ln in enumerate(lines):
            if _DECISION_HEAD.search(ln):
                out.append((i, "", ln.strip()))
                break
    return out


def _decision_stop(lines: list[str], k: int) -> bool:
    """Строка k кончает таблицу «Решения …»: новая таблица («Таблица N»,
    заголовок другой таблицы) — всегда; общая «ИТОГО:» / «Итого за период …» /
    заголовок стадии — если ниже на этом листе нет новой секции «Отходы,
    подлежащие передаче на …» (у другого проекта «Итого:» может закрывать
    секцию, а не таблицу)."""
    t = lines[k].strip()
    if not t:
        return False
    if _TABLE_NO.match(t) or (_HEAD.search(t) and not _DECISION_HEAD.search(t)):
        return True
    return bool(_DECISION_END.match(t)) and not any(_DECISION_SECTION.search(x) for x in lines[k + 1:])


def _decision_end_at(lines: list[str]) -> int | None:
    """Номер строки, на которой таблица «Решения …» кончается (None — идёт до
    конца листа и, возможно, продолжается на следующем)."""
    return next((k for k in range(len(lines)) if _decision_stop(lines, k)), None)


_CONT_NO = re.compile(r"^\s*(?:продолжение|окончание)\s+табл\w*\s*(?:№\s*)?(?P<no>\d+(?:\.\d+)*)", re.I)


def _col_numbers_row(text: str) -> bool:
    """ЭКО.DOC."""
    toks = str(text or "").split()
    return len(toks) >= 3 and all(x.isdigit() for x in toks) \
        and [int(x) for x in toks] == list(range(1, len(toks) + 1))


def _col_number_runs(lines: list[str], least: int = 4) -> set[int]:
    """Номера граф столбиком: строки «1», «2», … «N» подряд (пустые строки
    между ними не в счёт), N ≥ least, — номера строк lines, где они стоят."""
    out: set[int] = set()
    k = 0
    while k < len(lines):
        if lines[k].strip() == "1":
            run, want, j = [k], 2, k + 1
            while j < len(lines):
                t = lines[j].strip()
                if t and t != str(want):
                    break
                if t:
                    run.append(j)
                    want += 1
                j += 1
            if len(run) >= least:
                out.update(run)
                k = j
                continue
        k += 1
    return out


def _codes_after_section(lines: list[str]) -> bool:
    """Первый код ФККО в lines (строка номеров граф — не код) стоит в строке
    таблицы «Решения …» сразу после секции «Отходы, подлежащие передаче на
    …»: секция выше кода, и между ними нет ячеек количества (код — графа
    строки решения, а не тело перечня отходов и не строка после решений без
    кода)."""
    sec = False
    for x in lines:
        t = str(x or "").strip()
        if not t or _col_numbers_row(t):
            continue
        if _DECISION_SECTION.search(t):
            sec = True
            continue
        if _CODE.match(t):
            return sec
        cells = _cell_numbers(t)
        if cells is not None and any(cells):
            sec = False
    return False


def _continuation_lines(text: str, table_no: str | None = None,
                        code_col: bool = False, need_party: bool = False) -> list[str] | None:
    """ЭКО.DOC."""
    lines = (text or "").splitlines()


    top_runs = _col_number_runs(lines)
    k = 0
    while k < len(lines) and k not in top_runs and (not lines[k].strip() or _STAMP_LINE.match(lines[k].strip())
                                                    or re.fullmatch(r"\s*\d{1,4}\s*", lines[k])):
        k += 1
    body = lines[k:]
    runs = _col_number_runs(body)
    sig = [x.strip() for n, x in enumerate(body) if x.strip() and n not in runs][:8]
    if table_no is not None:

        nos = [m.group("no") for m in map(_CONT_NO.match, [x.strip() for x in lines[:k]] + sig) if m]
        if any(no != table_no for no in nos):
            return None
    if not code_col and any(_CODE.match(x) and not _col_numbers_row(x) for x in sig) \
            and not _codes_after_section(sig):






        return None
    if code_col and need_party and any(_CODE.match(x) and not _col_numbers_row(x) for x in sig) \
            and not _codes_after_section(sig):
        end = _decision_end_at(body)
        part = body if end is None else body[:end]
        if not any(_ORG_RX.search(x) or (_OP_CELL_LINE.match(x.strip()) and _bare_op_ok(part, i))
                   or _RECV_CELL.search(x.strip()) for i, x in enumerate(part)):


            return None
    seen = 0
    for n, ln in enumerate(body):
        t = ln.strip()
        if not t or _col_numbers_row(t) or n in runs:
            continue
        if _decision_stop(body, n) or _SUBSECTION.match(t):
            return None
        if _DECISION_SECTION.search(t):
            return body
        cells = _cell_numbers(t)
        if cells is not None and any(cells):
            return body
        seen += 1
        if seen >= 8:
            break
    return None


def _decision_rows(segs: list[tuple[int, list[str]]], cols: dict | None = None) -> list[dict]:
    """Строки таблицы «Решения …» по кускам листов [(лист, строки)]: секция
    «Отходы, подлежащие передаче на размещение/переработку/утилизацию»
    задаёт операцию и переносится через лист (объект А, табл. 55: секция «на
    утилизацию» начинается на л. 120 и идёт на л. 121); строка —
    наименование, м³, т (прочерк «-» — графа без значения, Х-306) и
    получатель — организация в кавычках сразу после количества. Число,
    склеенное с графой «Организация» («0,08659 Специализирован-»), — графа
    «т». «Специализированная организация» без названия — получатель пустой.
    Служебное: _cells — сколько строк граф «Организация» стоит у строки на
    месте (прочерк «-» сразу за количеством — тоже графа на месте, пустая в
    проекте; 0 — графы ссыпаны в другое место листа).

    Графы по шапке (_decision_cols, ревью ЗП-6): код ФККО — ячейка строки
    (fkko), не количество; на листе шапки код таблицу не кончает, на
    листе-продолжении без графы кода в шапке — кончает (М5-4: тело перечня
    отходов); код строки (fkko) — только при графе кода в шапке. Одна графа
    количества («Масса, т» без м³ или наоборот) — строка по одному числу;
    порядок граф м³/т — по шапке. Класс арабской цифрой в графе класса
    (цифра = 11-й знак кода строки) — не количество. Строка номеров граф
    «1 2 … N» (одной строкой или столбиком) — не код и не количество: строки
    над ней — шапка. Так же — ячейка шапки отдельной строкой («Наименование
    отхода», «Объем, м3», «Масса, т», «Получатель», «Организация перевозчик»,
    «Код по ФККО», «Класс опасности» — _DEC_HDR_CELL) до первой строки данных
    листа: строки над ней на этом листе (заголовок таблицы, перенос ячеек
    шапки) в наименование первой строки не идут; хвост ячейки шапки со
    строчной буквы («Направление» / «использования») — тоже шапка
    (_dec_head_wrap); строка со словом графы, за которой сразу количества
    строки («Код условный отход» / 7 / 4 / ООО «…»), — наименование
    (_dec_row_name_at), если с прошлого листа не перенесено наименование.
    cols — графы таблицы, если
    их установил разбор листов (графа кода, доказанная листом-продолжением);
    None — по шапке первого куска (_decision_cols)."""
    out: list[dict] = []
    op = ""
    name_buf: list[str] = []
    nums: list[str] = []
    pending: dict | None = None
    code_buf = ""
    class_done = False
    op_buf = ""
    two_cols = _carrier_receiver_head(segs[0][1] if segs else [])
    if cols is None:
        cols = _decision_cols(segs[0][1] if segs else [])
    qty = cols["qty"]
    for n_seg, (pno, seg) in enumerate(segs):
        joined = _join_quoted(seg)
        col_nos = _col_number_runs(joined)



        carry = (list(name_buf), list(nums), pending, code_buf, class_done, len(out),
                 (pending["_cells"], list(pending["_seq"])) if pending is not None else None)
        data = False
        head_here = False
        for k, ln in enumerate(joined):
            t = ln.strip()
            if not t:
                continue
            sm = _DECISION_SECTION.search(t)
            if sm:
                op = _norm_op(sm.group("op")) or sm.group("op").lower()
                name_buf, nums, pending, code_buf, class_done = [], [], None, "", False
                op_buf = ""
                continue
            if _decision_stop(joined, k):
                return _row_receivers(out, two_cols)
            if _col_numbers_row(t) or k in col_nos:






                if not data and len(out) == carry[5]:
                    name_buf, nums, pending, code_buf, class_done = \
                        list(carry[0]), list(carry[1]), carry[2], carry[3], carry[4]
                    if pending is not None:
                        pending["_cells"], pending["_seq"] = carry[6][0], list(carry[6][1])
                continue
            if not data and len(out) == carry[5] and _dec_head_cell(t) \
                    and not (pending is not None and _RECV_CELL.search(t)) \
                    and not (not carry[0] and _dec_row_name_at(joined, k, len(qty), col_nos)):









                name_buf, nums, pending, code_buf, class_done = \
                    list(carry[0]), list(carry[1]), carry[2], carry[3], carry[4]
                if pending is not None:
                    pending["_cells"], pending["_seq"] = carry[6][0], list(carry[6][1])
                head_here = True
                continue
            if head_here and not data and len(out) == carry[5] and not carry[0] and not name_buf \
                    and pending is None and t[:1].islower() and _dec_head_wrap(joined, k):




                continue
            if _CODE.match(t):
                if n_seg and not cols["code"]:


                    return _row_receivers(out, two_cols)
                data = True



                code = re.sub(r"\s", "", t) if cols["code"] else ""
                if cols["code_after_qty"] and pending is not None and not name_buf and not nums \
                        and not pending.get("fkko"):
                    pending["fkko"] = code
                else:
                    code_buf = code
                continue
            if _STOP.match(t):
                name_buf, nums, pending, code_buf, class_done = [], [], None, "", False
                op_buf = ""
                continue
            lead = _LEAD_NUM.match(t)
            cells = _cell_numbers(lead.group("num")) if lead else _cell_numbers(t)
            if lead and cells is None:
                lead = None
                cells = _cell_numbers(t)
            if cells is not None and not lead and cols["class"] and not class_done and not nums \
                    and len(cells) == 1 and cells[0] in ("1", "2", "3", "4", "5"):



                if cols["class_first"]:
                    code, here = code_buf, bool(name_buf)
                else:
                    code = pending.get("fkko", "") if pending is not None else ""
                    here = pending is not None and not name_buf
                if here and code and code[-1] == cells[0]:
                    class_done = True
                    continue
            if cells is not None and (any(cells) or lead):
                data = True
            if cells is not None:
                if pending is not None and not nums and not name_buf and not any(cells):




                    pending["_cells"] += len(cells)
                    pending["_seq"] += [("dash", "")] * len(cells)
                    if not lead:
                        continue
                    t = lead.group("rest").strip()
                    cells = None
            if cells is not None:
                if pending is not None and not nums:
                    pending = None
                nums.extend(cells)
                if len(nums) >= len(qty) and name_buf:
                    vals = dict(zip(qty, nums))
                    if any(vals.values()):
                        pending = {"name": re.sub(r"\s+", " ", " ".join(name_buf)).strip(" ,;"),
                                   "volume_m3": vals.get("volume_m3", ""), "mass_t": vals.get("mass_t", ""),
                                   "handling": op, "receiver": "", "page": pno, "_cells": 0, "_seq": []}
                        if code_buf:
                            pending["fkko"] = code_buf
                        else:


                            ncm = _NAME_CODE.match(pending["name"])
                            if ncm:
                                pending["fkko"] = re.sub(r"\s", "", ncm.group("code"))
                                pending["name"] = ncm.group("name").strip(" ,;")
                        if op_buf:
                            pending["_op_cell"] = op_buf
                            cm_ = _OP_LINE.match(op_buf)
                            cell_op = _norm_op(cm_.group("op")) if cm_ else ""
                            if cell_op:
                                pending["handling"] = cell_op
                            else:
                                pending["_op_text"] = op_buf
                        out.append(pending)
                    name_buf, nums, code_buf, op_buf = [], [], "", ""
                if not lead:
                    continue
                t = lead.group("rest").strip()
            if cols.get("op") and not lead and not re.match(r"региональн", t, re.I):





                bare_ok = not _OP_BARE.match(t) or not _name_dangles(
                    name_buf[-1] if name_buf else (pending or {}).get("name", ""))
                if pending is not None and not name_buf and not nums \
                        and ((_OP_CELL_LINE.match(t) and bare_ok) or (pending.get("_op_cell") and t[:1].islower())):
                    if not pending.get("_op_cell"):
                        pending["_op_cell"] = t
                        cm_ = _OP_LINE.match(t)
                        cell_op = _norm_op(cm_.group("op")) if cm_ else ""
                        if cell_op:
                            pending["handling"] = cell_op
                        else:
                            pending["_op_text"] = t
                    continue
                if pending is None and name_buf and not nums and cols.get("op_before_qty", True) \
                        and ((_OP_CELL_LINE.match(t) and bare_ok) or (op_buf and t[:1].islower())):




                    op_buf = op_buf or t
                    continue
            om = _ORG_RX.search(t)
            if om:
                data = True
                if pending is not None and not name_buf:
                    pending["_cells"] += 1
                    pending["_seq"].append(("org", _org_name(om)))
                else:


                    name_buf = []
                continue
            if _DEC_SKIP.search(t) or _DASH.match(t) or _CLASS.match(t):
                if not name_buf:
                    if pending is not None and _RECV_CELL.search(t):
                        pending["_cells"] += 1

                        if re.match(r"специализирован", t, re.I) or not pending["_seq"] \
                                or pending["_seq"][-1][0] != "spec":
                            pending["_seq"].append(("spec", ""))
                    continue
            if re.search(r"[а-яё]{3,}", t, re.I):
                pending = None
                if not name_buf:
                    nums = []
                    class_done = False
                name_buf.append(t)
    return _row_receivers(out, two_cols)











_DEC_CODE_CELL = re.compile(r"(?:^|(?<=\s))(?:Код|КОД)(?![а-яёА-ЯЁa-zA-Z])")
_DEC_CODE_WORD = re.compile(r"фкко|(?<![а-яё])код(?![а-яё])", re.I)
_DEC_CLASS_HDR = re.compile(r"(?<![а-яё])класс", re.I)
_DEC_VOL_HDR = re.compile(r"м3|м³|куб\.?\s?м|объ[её]м", re.I)
_DEC_MASS_HDR = re.compile(r"(?<![а-яёa-z])т(?![а-яёa-z])|(?<![а-яё])тонн|(?<![а-яё])масс", re.I)
_DEC_QTY_HDR = re.compile(r"количеств", re.I)
_DEC_OP_HDR = re.compile(r"^[(«\"]?\s*(?:(?:способ\w*|вид\w*|направлени\w*)\s+(?:обращени|операци)|"
                         r"операци[яи](?![а-яё])|мероприяти\w*\s+по\s+обращени)", re.I)
_DEC_HEAD_CELL = 50















_DEC_HDR_CELL = re.compile(
    r"^[(«\"]?\s*(?:наименовани[ея]|вид(?:ы)?\s+(?:отход|обращени|деятельност|работ)\w*|объ[её]м(?:ы)?|"
    r"масс[аы]|количеств[оа]|норматив\w*|получател[ьи]|организаци[яи]|перевозчик\w*|код(?:ы)?|фкко|"
    r"класс(?:ы)?|операци[яи]|способ\w*|мероприяти[ея]|место|срок\w*|примечани[ея]|ед\.?\s*изм\w*|"
    r"единиц[аы]\s+измерени\w*|№|лицензи\w*|объект\w*|адрес\w*|принимающ\w*|направлени\w*|цел[ьи]|"
    r"наличи\w*|предприяти\w*|реквизит\w*|сведени\w*|номер\w*|дата|договор\w*|расстояни\w*|"
    r"периодичност\w*|этап\w*|стади[яи]|агрегатн\w*|физическ\w*|характеристик\w*|степен\w*|плотност\w*|"
    r"удельн\w*|инн|гроро|реестр\w*|исполнител\w*|подрядчик\w*|собственник\w*|оператор\w*|"
    r"местоположени\w*|расположени\w*|тип(?:ы)?)(?![а-яёa-z])",
    re.I)


_DEC_HDR_ONLY = re.compile(r"^[(«\"]?\s*(?:наименовани|получател|организаци|перевозчик|специализирован|"
                           r"количеств|№|ед\.?\s*изм|единиц)", re.I)

_DEC_UNIT_CELL = re.compile(r",\s*(?:т|м3|м³|кг|тонн\w*|т/год|м3/год|шт\.?)(?![а-яёa-z\d])", re.I)


def _dec_head_cell(t: str) -> bool:
    """Строка t — ячейка шапки таблицы «Решения …» (_DEC_HDR_CELL; короткая
    строка без количества)."""
    s = str(t or "").strip()
    return 0 < len(s) <= _DEC_HEAD_CELL and bool(_DEC_HDR_CELL.match(s)) and not _CODE.match(s)


def _dec_row_name_at(lines: list[str], k: int, n_qty: int, skip: set[int]) -> bool:
    """Строка k со словом графы в начале («Код …», «Место …», «Способ …») —
    наименование строки таблицы «Решения …», а не ячейка шапки: сразу за ней
    — количества строки (числа не меньше граф количества n_qty; строка
    номеров граф «1 2 … N» и номера столбиком skip — не они), а за ними — не
    ячейка шапки: организация, «Специализированная организация», прочерк,
    итог, секция «Отходы, подлежащие передаче на …», код ФККО, ячейка
    операции, конец листа или наименование следующей строки (кроме номера
    строки «1» за шапкой с графой «№»: «Способ обращения» / «1» / «Отходы
    …»). Годы граф («Масса, т» / «2025» / «2026» / «Получатель») так не
    читаются; ячейка с единицей («Масса, т», «Объем, м3») и слова, с которых
    наименование не начинается (_DEC_HDR_ONLY: «Наименование»,
    «Получатель», «Организация», «№»), — всегда шапка."""
    s = str(lines[k] or "").strip()
    if _DEC_HDR_ONLY.match(s) or _DEC_UNIT_CELL.search(s):
        return False
    seen: list[str] = []
    j = k + 1
    while j < len(lines):
        t = lines[j].strip()
        if not t:
            j += 1
            continue
        if j in skip or _col_numbers_row(t):
            return False
        lead = _LEAD_NUM.match(t)
        cells = _cell_numbers(lead.group("num")) if lead else _cell_numbers(t)
        if cells is None:
            break
        if not any(cells) and not _DASH.match(lead.group("num") if lead else t):
            return False
        seen += cells
        if lead:
            return len(seen) >= n_qty
        j += 1
    if not seen or len(seen) < n_qty:
        return False
    if j >= len(lines):
        return True
    t = lines[j].strip()
    if _ORG_RX.search(t) or re.match(r"специализирован", t, re.I) or _STOP.match(t) \
            or _DECISION_SECTION.search(t) or _CODE.match(t) or _OP_CELL_LINE.match(t):
        return True
    if _dec_head_cell(t):
        return False
    return seen != ["1"]


def _dec_head_wrap(lines: list[str], k: int) -> bool:
    """Строка k (со строчной буквы) — хвост ячейки шапки, перенесённой на
    следующую строку текста («Направление» / «использования»): ниже, до первой
    строки с числом, кодом, организацией или секцией, есть строка с прописной
    буквы (наименование первой строки таблицы) либо лист кончается (шапка
    до конца листа, строки — на следующем). Строчная строка прямо перед
    числами — часть наименования строки, не шапка."""
    for x in lines[k + 1:]:
        t = str(x or "").strip()
        if not t:
            continue
        nums = _cell_numbers(t)
        if (nums is not None and any(nums)) or _CODE.match(t) or _ORG_RX.search(t) \
                or _DECISION_SECTION.search(t) or _LEAD_NUM.match(t):
            return False
        if re.match(r"[«\"]?[А-ЯЁA-Z]", t):
            return True
    return True





_DEC_SENTENCE = re.compile(r"^\S+(?:\s+\S+){2,}\.\s*$")
_DEC_BARE_NUM = re.compile(r"(?<![мm/])\d")


def _dec_head_proven(lines: list[str]) -> bool:
    """Шапка таблицы «Решения …» без номера таблицы доказана её ячейками (ревью
    ЗП-9): в строках шапки — до первой строки абзаца (длинная строка, фраза
    с точкой) или данных (код ФККО, число, секция «Отходы, подлежащие передаче
    на …», организация) — не меньше двух ячеек шапки (_dec_head_cell, без
    чисел вне единиц «м3», «т/год»), и хотя бы одна строка шапки — графа
    количества («Объем, м3», «Масса, т», «Количество», «м3» отдельной
    строкой). Подзаголовок раздела «Решения по обращению с отходами …» с
    абзацем «Организация сбора отходов», «Место накопления — …» шапкой не
    считается."""
    cells = 0
    qty = False
    for x in lines:
        t = str(x or "").strip()
        if not t or _col_numbers_row(t):
            continue
        if len(t) > _DEC_HEAD_CELL or _DEC_SENTENCE.match(t) or _CODE.match(t) \
                or _DECISION_SECTION.search(t) or _ORG_RX.search(t):
            break
        nums = _cell_numbers(t)
        if nums is not None and any(nums):
            break
        cell = _dec_head_cell(t) and not _DEC_BARE_NUM.search(t)
        cells += cell
        if (cell or nums == []) and (_DEC_VOL_HDR.search(t) or _DEC_MASS_HDR.search(t) or _DEC_QTY_HDR.search(t)):
            qty = True
        if cells >= 2 and qty:
            return True
    return False


def _decision_cols(lines: list[str]) -> dict:
    """Графы таблицы «Решения …» по шапке — строкам до первой секции
    «Отходы, подлежащие передаче на …», первого кода ФККО или первой ячейки с
    числом (не дальше 40 строк); признаки граф — только в коротких строках
    (ячейки шапки, не абзац текста перед таблицей): code — графа кода ФККО
    (по строкам таблицы на листе шапки: строка-код среди них — графа есть,
    как бы ни называлась ячейка шапки; строки есть, а кодов нет — графы нет;
    строк на листе шапки нет (номера граф «1 2 … N» и столбиком — не строки)
    — по своей ячейке шапки «Код …», не по слову «код»/«ФККО» в ячейке
    наименования); class — графа класса, class_first
    — она стоит перед графами количества; code_after_qty — графа кода после
    граф количества; qty — графы количества по порядку шапки: обе (м³ и т;
    порядок — по шапке, по умолчанию м³, т — как было) либо одна («Масса, т»,
    а м³ в шапке нет нигде — mass_t; «Объём, м³» без т — volume_m3). Шапки не
    видно — как было: м³, т, графы кода и класса нет."""
    head: list[str] = []
    for ln in lines[:40]:
        t = ln.strip()
        if _DECISION_SECTION.search(t) or _CODE.match(t):
            break
        cells = _cell_numbers(t)
        if cells and any(cells):
            break
        head.append(t)
    short = [x for x in head if len(x) <= _DEC_HEAD_CELL]
    text = " ".join(short)
    whole = " ".join(head)

    def pos(rx: re.Pattern) -> int | None:
        m = rx.search(text)
        return m.start() if m else None
    cls, vol, mass = (pos(rx) for rx in (_DEC_CLASS_HDR, _DEC_VOL_HDR, _DEC_MASS_HDR))




    rest = [x.strip() for x in lines[len(head):]]
    runs = _col_number_runs(rest)
    body = [x for k, x in enumerate(rest) if k not in runs and not _col_numbers_row(x)]
    code_at = next((k for k, x in enumerate(body) if _CODE.match(x)), None)
    has_rows = code_at is not None or any(any(_cell_numbers(x) or []) for x in body)
    cell = None
    at = 0
    for x in short:
        cm = _DEC_CODE_CELL.search(x)
        if cm:
            cell = at + cm.start()
            break
        at += len(x) + 1
    code = None
    after_by_rows = False
    if code_at is not None:
        code = cell if cell is not None else pos(_DEC_CODE_WORD)
        if code is None:


            prev_ln = next((body[j] for j in range(code_at - 1, -1, -1) if body[j]), "")
            after_by_rows = bool(any(_cell_numbers(prev_ln) or []))
            code = 0
    elif not has_rows:
        code = cell

    if vol is not None and mass is None and not _DEC_MASS_HDR.search(whole):
        qty: tuple[str, ...] = ("volume_m3",)
    elif mass is not None and vol is None and not _DEC_VOL_HDR.search(whole):
        qty = ("mass_t",)
    elif vol is not None and mass is not None and mass < vol:
        qty = ("mass_t", "volume_m3")
    else:
        qty = ("volume_m3", "mass_t")
    q = [p for p in (vol, mass, pos(_DEC_QTY_HDR)) if p is not None]
    first_qty = min(q) if q else None




    op_col = any(_DEC_OP_HDR.match(x) for x in short)



    op_at = None
    at = 0
    for x in short:
        if _DEC_OP_HDR.match(x):
            op_at = at
            break
        at += len(x) + 1
    return {"op_before_qty": op_at is not None and (first_qty is None or op_at < first_qty),
            "code": code is not None, "class": cls is not None,
            "class_first": cls is not None and (first_qty is None or cls < first_qty),
            "code_after_qty": code is not None and (after_by_rows or (first_qty is not None and code > first_qty)),
            "qty": qty, "op": op_col}


def _carrier_receiver_head(lines: list[str]) -> bool:
    """В шапке таблицы «Решения …» (строки до первой секции «Отходы,
    подлежащие передаче на …») есть обе графы: «… перевозчик» и «Получатель»
    (объект А, табл. 55, 56: «Организация / перевозчик / Получатель»)."""
    head: list[str] = []
    for ln in lines[:40]:
        if _DECISION_SECTION.search(ln):
            break
        head.append(ln)
    text = " ".join(head)
    return bool(re.search(r"перевозчик", text, re.I) and re.search(r"получател", text, re.I))


def _row_receivers(rows: list[dict], two_cols: bool) -> list[dict]:
    """Получатель строки решения по ячейкам граф «Организация» на месте
    (_seq: организация / «Специализированная организация» / прочерк — по
    порядку). H-4: при графах «перевозчик» и «Получатель» в шапке — получатель
    — последняя организация строки, перевозчик (другая организация первой
    ячейки) — carrier; организация только в графе перевозчика, а в графе
    получателя — «Специализированная организация» или прочерк, — получатель
    пустой, организация — carrier. Шапка без этих граф и две разные
    организации в строке — получатель пустой, receiver_doubt."""
    for d in rows:
        seq = d.pop("_seq", None) or []
        uniq = list(dict.fromkeys(n for kind, n in seq if kind == "org"))
        if not uniq:
            continue
        if two_cols:
            if len(uniq) > 1:
                d["receiver"], d["carrier"] = uniq[-1], uniq[0]
            elif seq[-1][0] == "org" or len(seq) == 1:
                d["receiver"] = uniq[0]
            else:
                d["carrier"] = uniq[0]
        elif len(uniq) > 1:
            d["receiver_doubt"] = (f"в строке «{d['name']}» таблицы «Решения по утилизации отходов» две "
                                   f"организации ({', '.join(uniq)}), а графы «перевозчик» и «Получатель» в "
                                   "шапке не названы — получатель не записан, проверьте проект")
        else:
            d["receiver"] = uniq[0]
    return rows


def _tail_orgs(text: str) -> list[str]:
    """Графа «Получатель», ссыпанная текстом PDF в конец листа (объект А, табл. 55:
    л. 120 — «ЗАО "Полигон-1"» 13 раз после «ИТОГО IVкл.», л. 121 — 22 раза
    после текста раздела): организации последних строк листа, где нет ничего,
    кроме организаций. Пусто, если перед ними стоит количество или графа
    «Специализированная организация» — тогда это ячейка последней строки
    таблицы, а не ссыпанная графа."""
    lines = _join_quoted((text or "").splitlines())
    k = len(lines)
    while k > 0 and (not lines[k - 1].strip() or _STAMP_LINE.match(lines[k - 1].strip())):
        k -= 1
    orgs: list[str] = []
    while k > 0:
        t = lines[k - 1].strip()
        if not t:
            k -= 1
            continue
        om = _ORG_RX.search(t)
        if not om or (t[:om.start()] + t[om.end():]).strip(" ,.;"):
            break
        orgs.append(_org_name(om))
        k -= 1
    if not orgs:
        return []
    prev = next((lines[j].strip() for j in range(k - 1, -1, -1) if lines[j].strip()), "")
    cells = _cell_numbers(prev)



    if (cells is not None and any(cells)) or _RECV_CELL.search(prev) \
            or (_OP_CELL_LINE.match(prev) and not re.match(r"региональн", prev, re.I)):
        return []
    return orgs[::-1]


def _decision_label(no: str, pages: list[int]) -> str:
    ps = sorted({p for p in pages if p})
    where = (f"листы {ps[0]}–{ps[-1]}" if len(ps) > 1 else f"лист {ps[0]}") if ps else ""
    head = f"табл. {no}" if no else "таблица «Решения по утилизации отходов»"
    return f"{head}, {where}" if where else head


def _assign_tail_receivers(rows: list[dict], texts: dict[int, str]) -> None:
    """ЗП3-Б4: строки листа, у которых граф «Организация» на месте нет
    (_cells == 0) и получатель пуст, получают организацию, ссыпанную в конец
    листа (_tail_orgs), если там только повторы ОДНОЙ организации и их не
    меньше, чем таких строк; receiver_src — «табл. N, листы …: графа
    «Получатель» одной организацией на блок». Разные организации или их
    меньше, чем строк, — получатель пустой, сомнение (receiver_doubt)."""
    for pno, text in texts.items():
        elig = [d for d in rows if d.get("page") == pno and not d["receiver"] and not d.get("_cells")]
        if not elig:
            continue
        orgs = _tail_orgs(text)
        if not orgs:
            continue
        uniq = list(dict.fromkeys(orgs))
        if len(uniq) == 1 and len(orgs) >= len(elig):
            for d in elig:
                d["receiver"] = uniq[0]
                d["receiver_src"] = f"{d.get('_label') or _decision_label('', [pno])}: графа «Получатель» " \
                                    "одной организацией на блок"
            continue
        why = (f"разными организациями ({', '.join(uniq)})" if len(uniq) > 1 else
               f"организацией {uniq[0]} {len(orgs)} раз(а) при {len(elig)} строках без получателя")
        no = elig[0].get("table") or ""
        msg = (f"в {'табл. ' + no if no else 'таблице «Решения по утилизации отходов»'} (лист {pno}) графа "
               f"«Получатель» ссыпана в конец листа {why} — получатель строк «"
               + "», «".join(d["name"] for d in elig) + "» не записан, проверьте проект")
        for d in elig:
            d["receiver_doubt"] = msg


def _finish_decisions(rows: list[dict]) -> list[dict]:
    for d in rows:
        d.pop("_cells", None)
        d.pop("_label", None)
        d.pop("_op_cell", None)
        d.pop("_op_text", None)
    return rows


def parse_decisions(text: str, page: int = 0) -> list[dict]:
    """Таблица «Решения …» одного листа — тонкая обёртка над
    parse_decision_pages (приём документа зовёт именно parse_decision_pages):
    лист text стоит на месте page (0 — первый лист), продолжения на других
    листах нет."""
    page = max(int(page or 0), 1)
    return parse_decision_pages([""] * (page - 1) + [text or ""])


def parse_decision_pages(pages: list[str], doubts: list | None = None) -> list[dict]:
    """Таблицы «Решения по утилизации/обращению … отходов» документа (листы
    pages, номер листа — с 1; объекта А, табл. 55, 56): секция «Отходы,
    подлежащие передаче на размещение/переработку/утилизацию» задаёт
    операцию, строка — наименование, м³, т и получатель (организация в
    кавычках сразу после количества; прочерк в графе м³ — volume_m3 «»,
    Х-306; при графах «перевозчик» и «Получатель» — последняя организация,
    перевозчик — carrier, H-4). Таблица собирается с листа шапки и следующих
    листов (до 2), пока не встретится общая «ИТОГО:», «Итого за период …»,
    заголовок стадии, номер нового подраздела или новая «Таблица N» (ЗП3-Б4:
    табл. 55 объекта А продолжается на л. 121 без шапки — 11 строк блока «на
    утилизацию»); лист с кодами ФККО в начале (у таблицы без графы кода в
    шапке) или «Продолжение таблицы» другой таблицы — не продолжение (М5-4).
    Графа «Код по ФККО» в шапке — код строки (fkko), не количество; одна графа
    количества в шапке («Масса, т») — строка по одному числу (ревью ЗП-6).
    Операция секции переносится
    через лист; графа «Получатель», ссыпанная в конец листа повторами одной
    организации, — получатель строк без организации на месте (receiver_src),
    по каждому листу отдельно; разные организации — пусто и receiver_doubt.
    Лист-продолжение с секцией «Отходы, подлежащие передаче на …» перед
    кодами ФККО (код в ячейке наименования шапки, на листе шапки строк нет)
    — продолжение, коды его строк — fkko. Таблица с шапкой до конца листа, из
    которой не прочитано ни одной строки (продолжение не признано, листа
    нет), — не тишина: строка сомнения в doubts (необязательный список,
    дополняется; приём получает её через extract → handling_doubt строк).
    Сомнение — только у доказанной шапки: «Таблица N – Решения …» с ячейками
    шапки или таблица без номера с ячейками шапки и графой количества
    (_dec_head_proven); подзаголовок раздела с абзацем текста — не таблица.
    → [{name, volume_m3, mass_t, handling, receiver, page, table, stage[,
    fkko, carrier, receiver_src, receiver_doubt]}]."""
    out, notes = _decision_tables(pages)
    if doubts is not None:
        doubts.extend(text for _, text in notes if text not in doubts)
    return out


def _decision_tables(pages: list[str]) -> tuple[list[dict], list[tuple[str, str]]]:
    """parse_decision_pages → (решения, [(стадия таблицы, сомнение)])."""
    out: list[dict] = []
    notes: list[tuple[str, str]] = []
    texts: dict[int, str] = {}
    for pno, text in enumerate(pages, start=1):
        if not text or not _DECISION_HEAD.search(text):
            continue
        lines = text.splitlines()
        for i, no, title in _decision_starts(lines):
            head = lines[i + 1:]
            end = _decision_end_at(head)
            head_open = end is None
            segs = [(pno, head if end is None else head[:end])]
            head_cols = _decision_cols(segs[0][1])
            code_col = head_cols["code"]



            party = head_cols["op"] or any(
                len(x.strip()) <= _DEC_HEAD_CELL and re.search(r"получател|организаци|перевозчик", x, re.I)
                for x in segs[0][1])
            cols = None
            refused = None
            q = pno + 1
            while end is None and q <= len(pages) and q <= pno + 2:
                cont = _continuation_lines(pages[q - 1], no, code_col, need_party=party)
                if cont is None:
                    refused = q
                    break
                end = _decision_end_at(cont)
                part = cont if end is None else cont[:end]
                if not code_col and _codes_after_section(part):




                    cols = dict(_decision_cols([x for _, s in segs for x in s] + part), code=True)
                    code_col = True
                segs.append((q, part))
                q += 1
            rows = _decision_rows(segs, cols)
            stage = _stage_of(title)





            proven = (bool(no) and any(_dec_head_cell(x) for x in segs[0][1])) or _dec_head_proven(segs[0][1])
            if not rows and head_open and proven:
                what = (f"табл. {no}" if no else "таблица") + f" «{title[:120]}» (лист {pno})"
                if len(segs) > 1:
                    why = f"строки таблицы на листах {pno}–{segs[-1][0]} не прочитаны"
                elif refused:
                    why = f"на листе шапки строк нет, а лист {refused} продолжением таблицы не признан"
                else:
                    why = "на листе шапки строк нет, а продолжения таблицы в документе нет"
                notes.append((stage, f"{what}: {why} — решения по обращению с отходами из неё не взяты, "
                                     "сверьте по проекту"))
            label = _decision_label(no, [d["page"] for d in rows])



            op_hdr = next((x.strip() for x in segs[0][1]
                           if len(x.strip()) <= _DEC_HEAD_CELL and _DEC_OP_HDR.match(x.strip())), "") \
                if (cols or head_cols).get("op") else ""
            op_name = op_hdr.strip("«»\"() ")
            prev_op = ""
            for d in rows:
                d.update(table=no, stage=stage, _label=label)
                texts.setdefault(d["page"], pages[d["page"] - 1])
                if op_hdr and not d.get("handling") and not d.get("_op_cell") and not d.get("_op_text") \
                        and not d.get("handling_doubt"):
                    where = (f"табл. {no}, " if no else "") + f"лист {d['page']}"
                    above = (f", вероятно, объединена со строкой выше («{prev_op}»)" if prev_op else "")
                    d["handling_doubt"] = (f"операция не прочитана: ячейка графы «{op_name}» "
                                           f"({where}) у отхода «{d['name']}» пуста{above} — "
                                           "проверьте по проекту")
                prev_op = d.get("handling") or d.get("_op_cell") or ""
                cell = d.pop("_op_text", None)
                if cell and not d.get("handling"):


                    where = (f"табл. {no}, " if no else "") + f"лист {d['page']}"
                    d["handling_doubt"] = (f"операция не определена: в графе операции ({where}) у отхода "
                                           f"«{d['name']}» записано «{cell}» — {_unnamed_op_why(cell)}, "
                                           "в базу операция не записана, проверьте по проекту")
            out += rows
    _assign_tail_receivers(out, texts)
    return _finish_decisions(out), notes











_STAGE_STRONG = re.compile(r"(?:период\w*|стади[яи]|этап\w*|процесс\w*)\s+(?:строительства|эксплуатации)|"
                           r"отходов\s+(?:строительства|эксплуатации)", re.I)
_STAGE_WEAK = (("строительство", ("стройгородк", "стройплощадк", "строительной площадк",
                                  "строительных площадк", "при строительстве")),
               ("эксплуатация", ("при эксплуатации объекта", "при эксплуатации здания")))


def _flat_low(s: str) -> str:
    return re.sub(r"\s+", " ", s).lower().replace("ё", "е")


def _stage_strong(text: str) -> str:
    """Последний заголовок стадии в тексте («» — заголовков нет)."""
    last = ""
    for m in _STAGE_STRONG.finditer(_flat_low(text)):
        last = "строительство" if "строительств" in m.group(0) else "эксплуатация"
    return last


def _site_stage(text_before: str, hint: str = "") -> str:
    """Стадия МВНО: заголовок стадии на листе до абзаца, иначе стадия с
    предыдущих листов (hint), иначе слова стройплощадки в последних 2500
    знаках листа."""
    st = _stage_strong(text_before)
    if st:
        return st
    if hint:
        return hint
    tail = _flat_low(text_before)[-2500:]
    best, best_pos = "", -1
    for stage, words in _STAGE_WEAK:
        p = max(tail.rfind(w) for w in words)
        if p > best_pos:
            best, best_pos = stage, p
    return best


def parse_accumulation_sites(text: str, stage_hint: str = "") -> list[dict]:
    """Абзацы «МВНО №N – …» → места накопления: номер, описание, вид
    (контейнер/бункер/камера мойки/…), объём м³, число ёмкостей, отходы
    (после «для накопления отход…:» или списком «- …»). Абзац тянется до
    следующего МВНО, формул расчёта или пустой строки. stage_hint — стадия,
    перенесённая с предыдущих листов документа."""
    lines = text.splitlines()
    out: list[dict] = []
    i = 0
    prev_end: int | None = None
    prev_stage = ""
    while i < len(lines):
        m = _SITE_RX.search(lines[i])
        if not m:
            i += 1
            continue
        buf = [m.group("t").strip()]
        j = i + 1
        while j < len(lines) and j < i + 10:
            t = lines[j].strip()
            if not t or _SITE_RX.search(t) or _SITE_STOP.match(t):
                break
            buf.append(t)
            j += 1
        joined = re.sub(r"\s+", " ", " ".join(buf)).strip(" ;,")
        if prev_end is None:
            stage = _site_stage("\n".join(lines[:i]), stage_hint)
        else:

            stage = _stage_strong("\n".join(lines[prev_end:i])) or prev_stage
        rec = {"number": m.group("n"), "name": joined[:300], "kind": "",
               "volume_m3": "", "count": "", "wastes": "", "stage": stage}
        low = joined.lower().replace("ё", "е")
        for rx, kind in _SITE_KINDS:
            if re.search(rx, low):
                rec["kind"] = kind
                break
        v = re.search(r"объ[её]м\w*\s*(?:по\s*)?(\d+[.,]?\d*)\s*(?:м3|м³|куб)", low) \
            or re.search(r"v\s*=\s*(\d+[.,]?\d*)\s*(л|м3|м³)", low) \
            or re.search(r"(\d+[.,]?\d*)\s*(?:м3|м³)\b", low)
        if v:
            val = v.group(1).replace(",", ".")
            if v.re.pattern.startswith("v") and v.group(2) == "л":
                val = f"{float(val) / 1000:g}"
            rec["volume_m3"] = val
        c = re.search(r"(\d+|" + "|".join(_NUM_WORDS) + r")\s+(?:металлическ\w+\s+)?(?:контейнер|бункер|емкост)", low)
        if c:
            rec["count"] = str(_NUM_WORDS.get(c.group(1), c.group(1)))
        wastes = ""
        starts = [x.end() for x in re.finditer(r"для\s+(?:временного\s+)?накоплени[яе]\s+", joined, re.I)]
        if starts:
            tail = joined[starts[-1]:]
            wm = re.match(r"(?:следующих\s+видов\s+)?отход(?:а|ов)\s*:\s*(.{3,400})", tail, re.I)
            if wm:

                items = [x.strip(" ,;:«»\"") for x in re.split(r"(?:^|\s)[-–—]\s+(?=[а-яё])",
                                                                wm.group(1), flags=re.I) if x.strip(" ,;:")]
                if len(items) > 1 or wm.group(1).lstrip().startswith(("-", "–", "—")):
                    wastes = "; ".join(re.sub(r"[.;]\s*$", "", x) for x in items if x)
                else:
                    wastes = re.split(r";|\.\s+(?=[А-ЯЁ])|\.$", wm.group(1), 1)[0]
            else:





                em = re.match(r"(?P<head>[^:;.]{3,80}?отход(?:а|ов))\s*:\s*(?P<list>[^;]{3,300})", tail, re.I)
                if em and re.search(r"[а-яё]", em.group("list"), re.I) and not re.match(
                        r"\s*(контейнер|бункер|емкост|ёмкост|площадк|металлическ)", em.group("list"), re.I):
                    items = [re.sub(r"\s+и\s+пр\.?\s*$", "", x).strip(" ,;:«»\"")
                             for x in re.split(r",\s*(?=[а-яё])", em.group("list"), flags=re.I)]
                    items = [re.split(r"\.\s+(?=[А-ЯЁ])|\.$", x, 1)[0] for x in items if x]
                    wastes = em.group("head").strip() + ": " + "; ".join(x for x in items if x)
                else:
                    wastes = re.split(r";|:\s|\.\s+(?=[А-ЯЁ])|\.$", tail, 1)[0]
        wastes = re.sub(r"\s+(на|в)\s+(стройплощадке|строительной площадке)\s*$", "", wastes, flags=re.I)
        wastes = re.sub(r"\s*,?\s*[-–—]?\s*для\s+накоплени[яе].*$", "", wastes, flags=re.I)
        rec["wastes"] = wastes.strip(" ,;:«»\"")[:300]
        out.append(rec)
        prev_end, prev_stage = j, stage
        i = j
    return out


def extract_accumulation_sites(doc, rows: list[dict] | None = None) -> list[dict]:
    """Все МВНО документа (с листом), без дублей по (номер, описание);
    стадия переносится между листами по последнему заголовку стадии.
    Отходы места привязываются к строкам таблиц отходов документа по
    тексту (_bind_site_wastes; rows — строки extract(), иначе разбираются
    здесь): wastes_bound/waste_codes/wastes_how — только когда привязка
    есть; wastes — всегда текст документа."""
    pages = list(getattr(doc, "pages", None) or []) or [getattr(doc, "text", "") or ""]
    out: list[dict] = []
    seen: set = set()
    carry = ""
    for pno, text in enumerate(pages, start=1):
        if not text:
            continue
        if "МВНО" in text:
            for rec in parse_accumulation_sites(text, carry):
                key = (rec["number"], rec["name"][:60])
                if key in seen:
                    continue
                seen.add(key)
                rec["page"] = pno
                out.append(rec)
        carry = _stage_strong(text) or carry
    if out:
        _bind_site_wastes(out, extract(doc) if rows is None else rows, pages, doc)
    return out


def _stems(text: str) -> set[str]:
    """Основы слов (4 буквы) описания/наименования без слов «отход»,
    «накопление», «вид», «временный» — как в analyzer._site_waste_rows."""
    out: set[str] = set()
    for w in re.findall(r"[а-яё]{3,}", str(text or "").lower().replace("ё", "е")):
        if w[:4] in _SITE_STEM_STOP or w[:5] in _SITE_STEM_STOP:
            continue
        out.add(w[:4])
    return out


def _name_in_text(name: str, text: str) -> bool:
    """Наименование строки ООС названо в тексте целиком: все основы его слов
    есть среди основ слов текста (≥ 2 основ: «Мусор от офисных и бытовых
    помещений организаций несортированный (исключая крупногабаритный)» в
    перечне МВНО объекта А — да; «строительных отходов» против
    «Отходы (мусор) от строительных и ремонтных работ» — нет)."""
    ns = _stems(name)
    return len(ns) >= 2 and ns <= _stems(text)


def _calc_stems(text: str) -> set[str]:
    return {w[:4] for w in re.findall(r"[а-яё]{3,}", str(text or "").lower().replace("ё", "е"))
            if w[:4] not in _CALC_STEM_STOP and w[:5] not in _CALC_STEM_STOP}


def _site_source_fallback(text: str) -> list[tuple[re.Pattern, str]]:
    """Источник вне словаря _SITE_SOURCES — по словам самого описания МВНО:
    первая фраза описания (до точки) без слов вида и тары, если она короткая
    (не длиннее 6 слов) и не перечень отходов («предназначено для накопления
    …»). Признак — основы (5 букв) всех её слов длиннее 4 букв, кроме общих
    (_SOURCE_STEM_STOP); все они должны быть в заголовке расчёта отхода
    («пункт обжига извести» → «обжиг», «извес» ↔ «Расчет … обжига извести»).
    → [(регэксп-признак, фраза)] либо []."""
    head = re.split(r"[.;:]\s|\.$", str(text or "").strip(), 1)[0]
    low = head.lower().replace("ё", "е")
    if not head or len(head.split()) > 6 or re.search(r"накоплен|предназнач|\bдля\b|отход", low):
        return []
    low = _SITE_KIND_WORDS.sub(" ", low)
    stems = {w[:5] for w in re.findall(r"[а-я]{5,}", low) if w[:5] not in _SOURCE_STEM_STOP}
    if not stems or len(stems) > 3:
        return []
    rx = re.compile("".join(rf"(?=.*\b{re.escape(s)}\w*)" for s in sorted(stems)), re.I | re.S)
    return [(rx, re.sub(r"\s+", " ", low).strip())]


def _row_by_source(rx: re.Pattern, cand: list[dict], pages: list[str],
                   ments: list[dict]) -> tuple[dict | None, str, str]:
    """ЭКО.DOC."""
    hits: list[tuple[dict, str, str]] = []
    for m in ments:
        if m["kind"] != "текст" or not (1 <= m["page"] <= len(pages)):
            continue
        lines = pages[m["page"] - 1].splitlines()
        phrase = ""
        sm = rx.search(m.get("name") or "")
        if sm:
            phrase = re.sub(r"\s+", " ", sm.group(0) or (m.get("name") or "")).strip(" :;.,")[:80]
        else:
            stems = _calc_stems(m.get("name") or "") | _calc_stems(m.get("catalog_name") or "")
            for ln in lines[max(0, m["line"] - 4):m["line"] + 3]:
                if _CALC_HEAD.search(ln) and rx.search(ln) and stems & _calc_stems(ln):
                    phrase = re.sub(r"\s+", " ", ln).strip(" :;.,")
                    break
        if not phrase:
            continue
        r = next((x for x in cand if x["fkko"] == m["fkko"]), None)
        if r is None:
            r = next((x for x in cand if x["fkko"][:5] == m["fkko"][:5]
                      and (same_waste_name(x["name"], m["catalog_name"])
                           or same_waste_name(x["name"], m["name"]))), None)
        if r is not None and all(h[0] is not r for h in hits):
            hits.append((r, f"л. {m['page']}: «{phrase}»", m["fkko"]))
    return hits[0] if len(hits) == 1 else (None, "", "")


def _bind_site_wastes(sites: list[dict], rows: list[dict], pages: list[str], doc) -> None:
    """Отходы МВНО по тексту (К8): код ФККО в описании места → строка таблиц
    ООС (или каталожное имя кода); наименование строки ООС целиком в
    описании → эта строка; описание без отходов, но с источником
    образования (камера мойки колёс) → отход, расчёт которого ведётся от
    того же источника (_row_by_source). Описание места (wastes) остаётся
    текстом документа — провенанс: в базе видно, что написано в ООС, а что
    нашла программа; привязанные строки — отдельным полем wastes_bound
    [{fkko, name, hazard_class, how, conflict}] (их берёт
    analyzer._merge_accumulation_sites и пишет wastes_how), waste_codes —
    коды, wastes_how — как найдено. conflict — у отхода в ООС разные коды
    (К8: code_conflicts) либо расчёт вёлся под другим кодом той же
    подгруппы; такие привязки и привязка по тексту расчёта — в сомнения
    (site_binding_notes), не молча. Ничего не нашлось — поля не
    добавляются, место остаётся без отходов (честно пусто)."""
    from ecodoc.core import fkko
    ments: list[dict] | None = None
    conflicts: dict[str, dict] | None = None
    for s in sites:
        text = str(s.get("name") or "")
        stage = str(s.get("stage") or "")
        cand = [r for r in rows if r.get("fkko")
                and (not stage or not r.get("stage") or r.get("stage") == stage)]
        by_code = {r["fkko"]: r for r in cand}
        bound: list[dict] = []
        hows: list[str] = []

        def take(rec: dict, how: str, conflict: str = "") -> dict:
            b = next((x for x in bound if x["fkko"] == rec["fkko"]), None)
            if b is None:
                b = {"fkko": rec["fkko"], "name": rec.get("name", ""),
                     "hazard_class": rec.get("hazard_class") or 0, "how": how}
                bound.append(b)
            if conflict and not b.get("conflict"):
                b["conflict"] = conflict
            if how not in hows:
                hows.append(how)
            return b

        def by_codes(fragment: str) -> int:
            n = 0
            for cm in _CODE_INLINE.finditer(fragment):
                code = re.sub(r"\D", "", cm.group("code"))
                rec = by_code.get(code)
                if rec is None:
                    chk = fkko.check(code)
                    if not chk.ok or not chk.name:
                        continue
                    rec = {"fkko": code, "name": chk.name,
                           "hazard_class": int(code[-1]) if code[-1] in "12345" else 0}
                take(rec, "код в описании МВНО")
                n += 1
            return n

        for it in (x.strip() for x in str(s.get("wastes") or "").split(";")):
            if it and not by_codes(it):
                for r in cand:
                    if _name_in_text(r["name"], it):
                        take(r, "наименование в описании МВНО")

        by_codes(text)
        if not bound:



            srcs = [(rx, label) for rx, label in _SITE_SOURCES if rx.search(text)] \
                or _site_source_fallback(text)
            if srcs and ments is None:
                ments = code_mentions(doc, rows)
            found: list[tuple[dict, str, str]] = []
            for rx, _label in srcs:
                rec, where, code = _row_by_source(rx, cand, pages, ments)
                if rec is not None and all(f[0] is not rec for f in found):
                    found.append((rec, where, code))



            named = _stems(str(s.get("wastes") or ""))
            if named:
                found = [f for f in found if named & _stems(f[0]["name"])]
            if len(found) == 1:
                rec, where, code = found[0]
                take(rec, f"по тексту расчёта отхода ({where})",
                     f"в расчёте {fkko.fmt(code)}, в таблице {fkko.fmt(rec['fkko'])}"
                     if code and code != rec["fkko"] else "")
        if not bound:
            continue
        if conflicts is None:
            conflicts = {c["row_fkko"]: c for c in code_conflicts(doc, rows)}
        for b in bound:
            c = conflicts.get(b["fkko"])
            if c:
                b["conflict"] = " / ".join(f"{fkko.fmt(x['fkko'])} ({x['where']})" for x in c["codes"])
        s["wastes_bound"] = bound
        s["waste_codes"] = [b["fkko"] for b in bound]
        s["wastes_how"] = "; ".join(hows)






_HYPHENS = "-‐‑"
_DASHES = ("-", "–", "—")

_MACH_SKIP = re.compile(r"марка|категория|мощность двигателя|эс|да|нет", re.I)





_MACH_POWER = re.compile(
    r"(?:(?:до|от|свыше|более|менее)\s+\d+(?:[.,]\d+)?|\d+\s*[-–]\s*\d+)\s*квт\b"
    r"|\d+(?:[.,]\d+)?\s*квт\s*\(\s*\d[\d\s–-]*л\.?\s*с", re.I)


_MACH_TYPE_HEAD = re.compile(r"[А-ЯЁа-яё][а-яё]+(?:[-‐‑][а-яё]+)*")
_MACH_TYPE_WORD = re.compile(r"[а-яё]+(?:[-‐‑][а-яё]+)*")



_MACH_PARSED_KEYS = {"type", "brand", "category", "page", "src", "doc", "stage_by", "brand_doubt"}






_MACH_CAR_CAT = re.compile(r"^(?:(?P<pre>.*\S)\s+)?(?P<cat>(?-i:Грузов|Легков|Автобус)\w*)\s*$", re.I)
_MACH_CAR_SKIP = re.compile(r"^(?:снг|зарубежн\w*|иностран\w*|импортн\w*|"
                            r"\d\s*(?:диз|бенз|карб|инж|газ|гбо|элек)\w*\.?|\d{1,2}|да|нет)$", re.I)


_MACH_CAR_CAT_ONLY = re.compile(r"(?:(?:грузов|легков|автобус)\w*[\s,/-]*)+", re.I)
_MACH_CAR_END = re.compile(r"количество\s+по\s+месяцам|^месяц$|^участок\s*№", re.I)


_WRAP_KEEP = _FUNC_WORDS | {"для", "без", "под", "над"}


def _mach_power(line: str) -> bool:
    return bool(_MACH_POWER.match(line) or re.search(r"\d+\s*[-–]\s*\d+\s*квт", line, re.I))


def _soft_hyphen(prev: str, nxt: str, known=None) -> bool:
    """Дефис в конце строки ячейки — знак переноса слова («Автобетоносмесите-»
    + «ли АБС-9» → «Автобетоносмесители»), а не дефис составного слова
    («Экскаватор-» + «погрузчик») и не дефис марки («АСФ-Г-» + «3-01»: после
    дефиса цифра или прописная — дефис всегда остаётся). По порядку: слово с
    дефисом начинается с марки техники из словаря программы (sanitize_sources.
    machine_name: «экскаватор-…», «мини-экскаватор», «бурильно-крановая») —
    составное, дефис остаётся; слитное слово есть в том же словаре или хвост
    после дефиса — не больше трёх букв («-ли», «-чик», «-вая»: вторая часть
    составного названия машины короче четырёх букв не бывает) — перенос;
    слитное слово стоит отдельным словом в тексте того же документа (known) —
    перенос; иначе дефис остаётся, как в документе."""
    a = re.search(r"\S+(?=[" + _HYPHENS + r"]$)", prev)
    b = re.match(r"[а-яё]+", nxt)
    if not a or not b or not re.fullmatch(r"[а-яё]", a.group(0)[-1]):
        return False
    left, right = a.group(0), b.group(0)
    solid, hyph = left + right, f"{left}-{right}"
    from ecodoc.core import sanitize_sources as ss
    if ss.machine_name(hyph):
        return False
    if ss.machine_name(solid) or len(right) <= 3:
        return True
    return bool(known and known(re.sub(r"^[^А-ЯЁа-яё]+", "", solid)))


def _wrap_glue(prev: str, nxt: str) -> bool:
    """Перенос строки внутри слова без знака переноса (графа «Марка
    автомобиля» участка типа 7 узкая: «Автосамосв» / «ал КАМАЗ-»,
    «Поливомоеч» / «ная машина», «Фронтальн» / «ый», «Пневмокато» / «к»),
    когда строки месяцев с этим названием нет: следующая строка начинается с
    хвоста слова из 1–3 строчных букв — не служебного слова («Автомобиль» /
    «с прицепом» — пробел), если только этот хвост не вся строка («к»); либо
    слитное слово — марка техники из словаря программы, а левая часть — нет
    («Автосамо» + «свал»)."""
    a = re.search(r"([А-ЯЁа-яё]+)$", prev)
    b = re.match(r"([а-яё]+)(?![А-ЯЁа-яё])", nxt)
    if not a or not b:
        return False
    left, right = a.group(1), b.group(1)
    if len(right) <= 3 and (right.lower() not in _WRAP_KEEP or nxt.strip() == right):
        return True
    from ecodoc.core import sanitize_sources as ss
    return bool(ss.machine_name(left + right)) and not ss.machine_name(left)


def _space_in(heading: str, offset: int) -> bool | None:
    """Стоит ли в названии из строки месяцев пробел после offset значащих
    знаков (без пробелов); None — название короче."""
    n = 0
    for k, ch in enumerate(heading):
        if ch.isspace():
            continue
        if n == offset:
            return k > 0 and heading[k - 1].isspace()
        n += 1
    return None


def _join_car_name(pieces: list[tuple[str, bool]], heading: str = "", known=None) -> str:
    """Строки графы «Марка автомобиля» (участок типа 7) → название. pieces —
    [(строка, перед ней были пустые строки)]. Дефис в конце строки — как у
    join_machine_name. Без дефиса: пустые строки между частями — перевод
    строки в самом названии, это граница слов (объект А, л. 187: «Бортовой» / … /
    «автомобиль»); иначе — перенос по ширине графы: решает строка «<название>
    : количество по месяцам» того же блока (heading: в ней пробел на этом
    месте — пробел, нет — слово склеено: «Каток» / «гладковальц» / «овый» →
    «Каток гладковальцовый»), а без неё — _wrap_glue."""
    out = ""
    seen = 0
    for p, gap in pieces:
        p = " ".join(str(p or "").split())
        if not p:
            continue
        if not out:
            out = p
        elif out[-1] in _HYPHENS:
            out = join_machine_name([out, p], known)
        else:
            sp = _space_in(heading, seen) if heading else None
            if gap or sp is True:
                out = f"{out} {p}"
            elif sp is False or (sp is None and _wrap_glue(out, p)):
                out += p
            else:
                out = f"{out} {p}"
        seen = len(re.sub(r"\s", "", out))
    return out


def join_machine_name(pieces, known=None) -> str:
    """Строки одной ячейки «Марка» → название одной строкой. Перенос строки —
    пробел («Самоходный» + «виброкаток ДУ-85»); после дефиса в конце строки
    пробела нет («Асфальтоукладчик АСФ-Г-» + «3-01» → «…АСФ-Г-3-01»), сам дефис
    убирается только у переноса слова (_soft_hyphen); тире, отбитое пробелом
    («КДМ -» + «180»), остаётся тире. Ничего не достраивается: «John De»
    остаётся «John De». known(слово) → bool — есть ли слово в тексте документа
    (для переносов; без него решают словарь техники и длина хвоста)."""
    out = ""
    for p in pieces:
        p = " ".join(str(p or "").split())
        if not p:
            continue
        if not out:
            out = p
        elif out[-1] not in _HYPHENS or out[-2:-1] in ("", " "):
            out = f"{out} {p}"
        elif _soft_hyphen(out, p, known):
            out = out[:-1] + p
        else:
            out += p
    return out


def split_machine_name(name: str) -> tuple[str, str]:
    """Название машины из графы «Марка» → (тип, марка) — по словам, а не по
    строкам ячейки: тип — первое слово и следующие за ним слова строчными
    русскими буквами («Каток грунтовый вибрационный», «Бурильно-крановая
    машина», «Экскаватор - погрузчик»); марка — всё, начиная с первого слова
    с прописной буквой, латиницей, цифрой или в кавычках («ДУ-85», «Hitachi
    X330-5G», «"Клинцы" КС-35715-1», «КДМ - 180»). Название, которое не
    начинается со слова типа («КАМАЗ 55111»), не делится: целиком в тип."""
    toks = str(name or "").split()
    if not toks or not _MACH_TYPE_HEAD.fullmatch(toks[0]):
        return " ".join(toks), ""
    i = 1
    while i < len(toks) and (_MACH_TYPE_WORD.fullmatch(toks[i]) or toks[i] in _DASHES):
        i += 1
    j = i
    while j > 1 and toks[j - 1] in _DASHES:
        j -= 1
    return " ".join(toks[:j]), " ".join(toks[i:])


def machine_key(rec: dict) -> str:
    """Ключ одной машины: тип и марка подряд без пробелов, дефисов и кавычек,
    строчными — одинаков у целого названия и у разрезанного по строкам ячейки
    («Самоходный» / «виброкаток ДУ-85», «Автобетоносмесите-» / «ли АБС-9»)."""
    s = f"{rec.get('type') or rec.get('name') or ''}{rec.get('brand') or ''}".lower()
    return re.sub(r"[\s\-‐‑–—\"'«»“”„]", "", s)


def machinery_record(rec):
    """Запись extra.oos_machinery для чтения (мост К5 — раздел II программы
    ПЭК и инвентаризация). В базах, собранных до ЗБ-112, название разрезано по
    строкам ячейки (тип «Самоходный», марка «виброкаток ДУ-85»; тип
    «Автобетоносмесите-», марка «ли АБС-9») либо целиком стоит в типе
    («Экскаватор ET-16») — возвращается копия с тем же делением на тип и
    марку, что даёт свежий разбор; база не меняется. Запись без «type»
    (заведена иначе, с «name») и не словарь возвращаются как есть."""
    if not isinstance(rec, dict) or rec.get("name"):
        return rec
    typ, brand = rec.get("type"), rec.get("brand") or ""
    if not isinstance(typ, str) or not typ.strip() or not isinstance(brand, str):
        return rec
    t2, b2 = split_machine_name(join_machine_name([typ, brand]))
    if (t2, b2) == (typ, brand):
        return rec
    return dict(rec, type=t2, brand=b2)


def _user_fields(x: dict) -> set[str]:
    """Поля записи техники сверх разбора (заведены к записи отдельно);
    стадия, проставленная разбором (stage_by «doc»), — поле разбора."""
    keys = set(x) - _MACH_PARSED_KEYS
    if x.get("stage_by") == "doc":
        keys.discard("stage")
    return keys


def merge_machinery(store, mach: list[dict], src: str, sha1: str = "",
                    others=()) -> tuple[list, dict]:
    """Свежий разбор техники документа → список extra.oos_machinery. src — имя
    файла, sha1 — sha1 документа, если он известен (пишется в запись полем
    «doc»); others — ключи машин (machine_key), записанных под этим же именем
    файла ДРУГИМ документом в этом же приёме.

    Имя файла документ не определяет (ревью ЗБ-112): под одним именем приходят
    разные тома — подпапки этапов, новая партия после очистки исходников, два
    sha1 с одним именем на объекте Б (Х-22). Поэтому прежняя запись с тем же
    именем файла:
      * ТОГО ЖЕ документа («doc» записи равен sha1) — заменяется свежей на том
        же месте списка (раньше свежие добавлялись к прежним, и после
        исправления разбора разрезанные названия остались бы рядом с целыми —
        ЗБ-112); машины в свежем разборе нет — запись убирается, а с
        заведённым к ней полем (стадия) остаётся;
      * ДРУГОГО документа («doc» есть и не равен sha1; либо машина из others —
        её только что записал другой документ этого приёма) — не трогается;
      * чей документ НЕИЗВЕСТЕН (запись сделана до появления «doc» либо sha1
        не определён) — свежей заменяется только запись той же машины
        (machine_key: исправление названия старой базы); прежняя запись,
        которой в свежем разборе нет, ОСТАЁТСЯ — тот же это документ или
        другой том с тем же именем, по записи не понять, и стирать её по
        одному совпадению имени нельзя.
    Записи других файлов не трогаются; машина, уже записанная из другого
    документа, второй раз не заводится (как и раньше). Поля, заведённые к
    прежней записи сверх разбора (стадия и т. п.), переходят в новую запись
    той же машины.

    Возвращает (новый список, счёт): new — заведено, same — осталось как было,
    renamed — получило исправленное название, dropped — убрано, kept —
    оставлено из-за заведённых полей, dup — уже есть из другого документа,
    other — записей другого документа с тем же именем файла (оставлены),
    unsure — названия прежних записей с тем же именем файла, оставленных
    потому, что их документ неизвестен, а в свежем разборе их нет."""
    store = list(store) if isinstance(store, list) else []
    sha1 = sha1 if isinstance(sha1, str) else ""
    stats = {"new": 0, "same": 0, "renamed": 0, "dropped": 0, "kept": 0, "dup": 0,
             "other": 0, "unsure": []}

    others = set(others or ())

    def whose(x: dict) -> str:
        if sha1 and x.get("doc") == sha1:
            return "same"
        if (sha1 and x.get("doc")) or machine_key(x) in others:
            return "other"
        return "?"

    fresh: dict[str, dict] = {}
    for m in mach:
        rec = dict(m, src=src)
        if sha1:
            rec["doc"] = sha1
        if machine_key(rec) in fresh:
            stats["dup"] += 1
        else:
            fresh[machine_key(rec)] = rec


    taken = {machine_key(x) for x in store if isinstance(x, dict)
             and (x.get("src") != src or whose(x) == "other")}
    stats["dup"] += sum(1 for k in fresh if k in taken)
    out: list = []
    slot = None
    matched: dict[str, dict] = {}
    extras: dict[str, dict] = {}
    kept: list[dict] = []
    for x in store:
        if not isinstance(x, dict) or x.get("src") != src:
            out.append(x)
            continue
        w = whose(x)
        if w == "other":
            stats["other"] += 1
            out.append(x)
            continue
        k = machine_key(x)
        if k in fresh and k not in taken:
            if slot is None:
                slot = len(out)
            if k in matched:
                stats["dropped"] += 1
            else:
                matched[k] = x
            for f in _user_fields(x):
                extras.setdefault(k, {}).setdefault(f, x[f])
        elif w == "same":
            if slot is None:
                slot = len(out)
            if k not in taken and _user_fields(x):
                kept.append(x)
                stats["kept"] += 1
            else:
                stats["dropped"] += 1
        else:
            if k not in fresh:
                stats["unsure"].append(f"{x.get('type') or ''} {x.get('brand') or ''}".strip())
            out.append(x)
    block: list[dict] = []
    for k, rec in fresh.items():
        if k in taken:
            continue
        prev = matched.get(k)
        if prev is None:
            stats["new"] += 1
        else:
            if "doc" not in rec and prev.get("doc"):
                rec["doc"] = prev["doc"]
            for f, v in extras.get(k, {}).items():
                if f == "stage" and rec.get("stage_by") == "doc" and rec.get("stage") != v:
                    rec["stage"] = v
                    rec.pop("stage_by", None)
                else:
                    rec.setdefault(f, v)
            same = (prev.get("type"), prev.get("brand") or "") == (rec.get("type"), rec.get("brand") or "")
            stats["same" if same else "renamed"] += 1
        block.append(rec)
    slot = len(out) if slot is None else slot
    return out[:slot] + block + kept + out[slot:], stats


def _doc_words(pages: list[str]):
    """known(слово) для join_machine_name: слово (с любым окончанием) стоит в
    тексте документа отдельным словом; текст склеивается при первом вопросе."""
    low: list[str] = []
    memo: dict[str, bool] = {}

    def known(word: str) -> bool:
        w = str(word or "").lower()
        if len(w) < 6:
            return False
        if w not in memo:
            if not low:
                low.append("\n".join(p or "" for p in pages).lower())
            stem = w[:-2] if len(w) > 7 else w
            memo[w] = re.search(r"(?<![а-яё" + _HYPHENS + r"])" + re.escape(stem)
                                + r"[а-яё]{0,3}(?![а-яё" + _HYPHENS + r"])", low[0]) is not None
        return memo[w]
    return known


def _appendix_stages(pages: list[str]) -> dict[str, str]:
    """Состав тома (первые листы): «Приложение Б / Исходные данные, результаты
    расчета выбросов … на период строительства / на 79-и листах» → {«Б»:
    «строительство»}; приложение без стадии в названии не попадает."""
    out: dict[str, str] = {}
    for text in pages[:12]:
        lines = [ln.strip() for ln in str(text or "").splitlines()]
        for i, ln in enumerate(lines):
            m = re.fullmatch(r"приложение\s+([А-ЯЁA-Z]|\d{1,2})\.?", ln, re.I)
            if not m:
                continue
            title: list[str] = []
            for x in lines[i + 1:i + 6]:
                if re.match(r"приложение\s", x, re.I) or re.match(r"на\s+\d+", x, re.I):
                    break
                title.append(x)
            st = _stage_of(" ".join(title))
            if st:
                out.setdefault(m.group(1).upper(), st)
    return out


def machinery_stages(pages: list[str]) -> list[str]:
    """Стадия каждого листа для техники (ПЛ-210): карта стадий листов ООС
    (oos_air_tables.page_stages — состав тома с номерами приложений, «ВИД:»),
    а когда она молчит — приложение листа по его метке «Приложение Б»
    (последняя метка на этом или предыдущих листах; листы с тремя и больше
    метками — оглавление, не метка) и название этого приложения в составе
    тома («… на период эксплуатации») либо на самой метке («Приложение 4.
    Расчет количества выбросов … при эксплуатации объекта», объект Г, л. 126);
    строка «Расчет выбросов ЗВ на период строительства» в начале распечатки
    (объект Д, л. 129) — стадия с этого листа. Новое приложение без стадии в
    названии стадию сбрасывает. «» — стадия не определена."""
    try:
        from ecodoc.parsers.oos_air_tables import page_stages
        infos = page_stages([str(p or "") for p in pages])
    except Exception:
        infos = []
    toc = _appendix_stages(pages)
    out: list[str] = []
    app, run = None, ""
    for pno, text in enumerate(pages, start=1):
        text = str(text or "")
        marks = list(re.finditer(r"(?m)^\s*приложение\s+(?P<x>[А-ЯЁA-Z]|\d{1,2})(?:\.|\s|$)(?P<rest>[^\n]*)",
                                 text, re.I))
        if 1 <= len(marks) <= 2:
            m = marks[-1]
            x = m.group("x").upper()
            if x != app:
                app = x
                rest = m.group("rest").strip()
                title = " ".join([rest] + text[m.end():].splitlines()[1:3]) if rest else ""
                run = toc.get(x) or _stage_of(title)
        for cm in re.finditer(r"(?m)^\s*расч[её]т\w*\s+(?:количества\s+)?выброс\w*[^\n]{0,100}", text, re.I):
            st = _stage_of(cm.group(0))
            if st:
                run = st
        st = infos[pno - 1]["stages"] if pno <= len(infos) else set()
        out.append(next(iter(st)) if len(st) == 1 else run)
    return out


def _car_rows(lines: list[str], k: int, known, more=()) -> tuple[list[tuple[str, str]], int]:
    """Строки блока участка типа 7 («Марка автомобиля | Категория | Место
    пр-ва | О/Г/К | Тип двиг. | Код топл. | Нейтрализатор») от строки k
    (после заголовка блока) → ([(название, категория)], конец блока). Название
    — строки графы «Марка автомобиля» до категории («Грузовой»; категория может
    стоять в той же строке: «автомобиль Грузовой»); слова, перенесённые по
    ширине графы без знака переноса, склеиваются по строке «<название> :
    количество по месяцам» того же блока (_join_car_name; строки месяцев
    продолжаются на следующих листах — more); после категории — «СНГ»,
    «3 Диз.», «3», «нет» до следующего названия. Берутся только машины
    категории «Грузовой» — легковые и автобусы внутреннего проезда (стоянка
    жилого дома, остановка) техникой стройки не бывают; блоки листов
    эксплуатации отсекает extract_machinery."""
    rows: list[tuple[str, str]] = []

    j = k
    while j < len(lines) and j < k + 16:
        if re.fullmatch(r"нейтрализат\w*", lines[j], re.I):
            j += 1
            if j < len(lines) and re.fullmatch(r"ор", lines[j], re.I):
                j += 1
            break
        j += 1
    else:
        return rows, k
    raw: list[tuple[list[tuple[str, bool]], str]] = []
    pieces: list[tuple[str, bool]] = []
    gap = after_cat = False
    while j < len(lines):
        t = lines[j]
        if _MACH_CAR_END.search(t) or _HEAD.search(t) or _MACH_HEAD.search(t):
            break
        if not t:
            gap = bool(pieces)
            j += 1
            continue
        if after_cat and _MACH_CAR_SKIP.fullmatch(t):
            j += 1
            continue
        after_cat = False
        m = _MACH_CAR_CAT.match(t)
        if m:
            if m.group("pre"):
                pieces.append((m.group("pre"), gap))
            if pieces:
                raw.append((pieces, m.group("cat").lower()))
            pieces, after_cat = [], True
        else:
            pieces.append((t, gap))
        gap = False
        j += 1

    heads: dict[str, str] = {}
    for t in list(lines[j:]) + [x.strip() for x in more]:
        if re.match(r"^участок\s*№", t, re.I) or _MACH_HEAD.search(t):
            break
        hm = re.match(r"^(?P<n>.+?)\s*:\s*количество\s+по\s+месяцам", t, re.I)
        if hm:
            heads.setdefault(re.sub(r"\s", "", hm.group("n")).lower(), hm.group("n").strip())
    for pcs, cat in raw:
        if not cat.startswith("грузов"):
            continue
        head = heads.get(re.sub(r"\s", "", "".join(p for p, _ in pcs)).lower(), "")
        name = _join_car_name(pcs, head, known)
        if name:
            rows.append((name, cat))
    return rows, j


def truncated_brand(brand: str, others) -> str:
    """Марка, похожая на обрезанную (ЗБ-113): в том же документе есть марка
    (или название машины), в которой эта марка стоит с начала слова и
    продолжается буквами того же слова («John De» при «John Deere 750 J»:
    обрыв посреди слова). Возвращает это полное написание (самое длинное)
    либо «». Конец на границе слова или дефиса («КАМАЗ» при «КАМАЗ-65115»,
    «КС» при «КС-6476») обрезкой не считается. others — марки/названия того
    же документа. Марка не достраивается: признак — только для сомнения
    (приём, инвентаризация)."""
    b = re.sub(r"\s+", " ", str(brand or "")).strip().lower()
    if len(b) < 2 or not b[-1].isalpha():
        return ""
    best = ""
    for o in others or ():
        full = re.sub(r"\s+", " ", str(o or "")).strip()
        f = full.lower()
        pos = f.find(b)
        if not f or f == b or pos < 0 or (pos and f[pos - 1].isalnum()):
            continue
        nxt = f[pos + len(b):pos + len(b) + 1]
        if nxt.isalpha() and len(full) > len(best):
            best = full
    return best


_LAT2CYR = str.maketrans("aeopcxkmtbhyABEKMHOPCTXY", "аеорсхкмтвнуАВЕКМНОРСТХУ")


def brand_key(brand) -> str:
    """Марка целиком для сравнения (ПЛ-210 п. 4): строчными, латиница,
    похожая на кириллицу, — кириллицей («ET-16» = «ЕТ-16»), без пробелов,
    дефисов, кавычек, точек и скобок. «ДУ-96» и «ДУ-47» — разные ключи."""
    s = str(brand or "").translate(_LAT2CYR).lower()
    return re.sub(r"[\s\-‐‑–—\"'«»“”„.,()]", "", s)


def same_brand(a, b) -> bool | None:
    """Одна ли марка у двух записей техники одного типа: сравнивается марка
    целиком (brand_key), а не слова марки длиной от трёх знаков — короткая
    марка «ДУ-96» против «ДУ-47» — расхождение (False). None — у одной из
    записей марки нет (сравнивать нечем)."""
    ka, kb = brand_key(a), brand_key(b)
    if not ka or not kb:
        return None
    return ka == kb


def extract_machinery(doc) -> list[dict]:
    """Техника из блоков «Характеристики автомобилей/дорожной техники на
    участке» (распечатки расчёта выбросов АТП «Эколог» в ООС: графы «Марка»,
    «Категория» — колёсная/гусеничная, «Мощность двигателя», «ЭС») →
    [{type, brand, category, page[, stage, stage_by][, brand_doubt]}] без
    дублей. Название берётся из графы «Марка» целиком: строки ячейки
    склеиваются (join_machine_name) и делятся на тип и марку по словам
    (split_machine_name), а не по строкам — раньше типом становилась первая
    строка ячейки («Самоходный» | «виброкаток ДУ-85», «Автобетоносмесите-» |
    «ли АБС-9», ЗБ-112).

    ПЛ-210 (волна ЗП-1, B13): блоки участков типа 7 (внутренний проезд —
    графа «Марка автомобиля», категория «Грузовой»: объект А, л. 187 «Автосамосвал
    КАМАЗ-65115», объект В, л. 95, 122, 166) тоже разбираются (_car_rows);
    category — «грузовой». Стадия листа (machinery_stages: карта стадий ООС,
    иначе приложение по составу тома) пишется в stage с пометкой stage_by
    «doc»; стадия, заведённая к записи пользователем, при повторном приёме
    главнее (merge_machinery). Участки типа 7 на листах расчёта
    ЭКСПЛУАТАЦИИ (объект В, л. 166: «Газель», «Вывоз мусора» — действующее здание; объект Г,
    л. 148/165) не выдаются вовсе: проезд автотранспорта действующего
    объекта — не техника (К5: техника ООС — техника стройки; ревью ЗП-1);
    название из одного слова категории («грузовой», «грузовые») — тоже.
    Марка, похожая на обрезанную (truncated_brand: «John De» при «John Deere
    750 J»), записывается как в источнике, с brand_doubt.

    Идёт в сверку с ведомостью ПОС (П14, insight.machinery_issues) и — когда
    ведомости ПОС в базе нет — в чистовики: раздел II программы ПЭК и
    инвентаризация выбросов печатают её как технику стройки (мост К5,
    air_inventory.machinery). В ИЗАВ не идёт."""
    pages = list(getattr(doc, "pages", None) or []) or [getattr(doc, "text", "") or ""]
    out: list[dict] = []
    seen: set = set()
    known = _doc_words(pages)
    stages: list[str] = []

    def add(typ: str, brand: str, category: str, pno: int) -> None:
        if not typ:
            return
        if not stages:
            stages.extend(machinery_stages(pages))
        st = stages[pno - 1] if pno <= len(stages) else ""
        key = (typ.lower(), brand.lower(), st)
        if key in seen:
            return
        seen.add(key)
        rec = {"type": typ, "brand": brand, "category": category, "page": pno}
        if st:
            rec.update(stage=st, stage_by="doc")
        out.append(rec)

    for pno, text in enumerate(pages, start=1):
        if not text or not _MACH_HEAD.search(text):
            continue
        lines = [ln.strip() for ln in text.splitlines()]
        k = 0
        while k < len(lines):
            if not _MACH_HEAD.search(lines[k]):
                k += 1
                continue
            k += 1
            head = [x for x in lines[k:k + 6] if x][:2]
            if len(head) == 2 and re.fullmatch(r"марка", head[0], re.I) \
                    and re.fullmatch(r"автомобил\w*", head[1], re.I):
                more = "\n".join(str(x or "") for x in pages[pno:pno + 3]).splitlines()
                rows, k = _car_rows(lines, k, known, more)
                if not stages:
                    stages.extend(machinery_stages(pages))
                if (stages[pno - 1] if pno <= len(stages) else "") == "эксплуатация":




                    continue
                for name, cat in rows:
                    if _MACH_CAR_CAT_ONLY.fullmatch(name):
                        continue
                    typ, brand = split_machine_name(name)
                    add(typ, brand, cat, pno)
                continue
            buf: list[str] = []
            while k < len(lines):
                t = lines[k]
                if re.search(r"количество по месяцам|^месяц$", t, re.I) or _HEAD.search(t):
                    break
                if _MACH_CAT.match(t):
                    pieces = [x for x in buf if x and not _MACH_SKIP.fullmatch(x) and not _mach_power(x)]
                    typ, brand = split_machine_name(join_machine_name(pieces, known))
                    add(typ, brand, t.lower(), pno)
                    buf = []
                elif re.fullmatch(r"да|нет", t, re.I) or _mach_power(t):
                    pass
                else:
                    buf.append(t)
                k += 1
    names = [f"{m['type']} {m['brand']}".strip() for m in out] + [m["brand"] for m in out if m["brand"]]
    for m in out:
        full = truncated_brand(m["brand"], names) if m["brand"] else ""
        if full:
            src = next((x for x in out if full in (x["brand"], f"{x['type']} {x['brand']}".strip())), None)
            m["brand_doubt"] = (f"марка «{m['brand']}» похожа на обрезанную — в том же документе «{full}»"
                                + (f" (л. {src['page']})" if src else "")
                                + "; записана как в источнике, проверьте")
    return out


def _op_cell_empty(lines: list[str], code_at: int, consumed: int, hdr: dict, row: dict) -> bool:
    """ЭКО.DOC."""
    if not (hdr or {}).get("op_col") or row.get("handling") or row.get("receiver") or row.get("footnote"):
        return False
    if not (row.get("volume_m3") or row.get("mass_t")):
        return False
    for ln in lines[code_at + 1:consumed]:
        t = ln.strip()
        if t and (_MEASURE.search(t) or _OP_LINE.match(t) or re.search(r"региональн", t, re.I)):
            return False
    nxt = next((x.strip() for x in lines[consumed:] if x.strip()), "")
    return bool(nxt) and bool(_STOP.match(nxt) or _row_code_line(nxt) or _HEAD.search(nxt))














_OP_CELL_LINE = re.compile(r"^\s*(?:(?:размещение|утилизация|обработка|обезвреживание|захоронение|переработка|"
                           r"передача|накопление)(?![а-яё])|" + _OP_LEAD
                           + r"(?:размещение|утилизацию|обработку|обезвреживание|захоронение|переработку|"
                           r"полигон\w*)(?![а-яё])|" + _OP_VERB_LEAD + r"(?:" + _OP_ANY + r"|полигон\w*)|"
                           r"(?:на|в)\s+(?:" + _OP_ACC + r"|полигон\w*)|для\s+" + _OP_GEN + r"|"
                           r"(?:переда[её]тся|передаются|направля[ею]тся|сда[её]тся|сдаются)(?![а-яё])|"
                           r"вывоз(?![а-яё])|региональн\w*)", re.I)


def _op_cell_shared(lines: list[str], prev_end: int | None, code_at: int,
                    prev: dict | None = None) -> bool:
    """Признак общей ячейки «Мероприятие по обращению» на две строки (INT-1):
    у предыдущей строки того же блока (prev) прочитаны операция или
    получатель, а между её количеством (prev_end) и кодом этой строки
    (code_at) отдельной строкой стоит текст ячейки операции (_OP_CELL_LINE) —
    объединённая по вертикали ячейка выводится текстом PDF посередине, между
    строками; по тексту пустая ячейка и объединённая с верхней неотличимы,
    поэтому «в проекте не указано» без сетки PDF не утверждается. Итог
    («Всего …»), заголовок между ними — другой блок, признака нет; у строки
    выше операции и получателя нет — признака нет (М6-6: пустая ячейка), если
    только у неё не записан текст ячейки операции, слово операции в котором
    не названо (_op_text: «Вывоз на полигон»)."""
    if prev_end is None or prev_end >= code_at:
        return False
    if not prev or not (prev.get("handling") or prev.get("receiver") or prev.get("_op_text")):
        return False
    found = False
    for k in range(prev_end, code_at):
        t = lines[k].strip()
        if not t:
            continue
        if _STOP.match(t) or _HEAD.search(t) or _row_code_line(t):
            return False
        if _OP_CELL_LINE.match(t) and _bare_op_ok(lines, k):
            found = True
    return found


def _op_cell_text(lines: list[str], start: int, limit: int = 16) -> str:
    """Текст ячейки графы операции отдельной строкой (_OP_CELL_LINE) между
    кодом строки (start — строка после кода) и следующим кодом/итогом/
    заголовком; «Региональный оператор» — получатель, не текст операции."""
    j = start
    while j < len(lines) and j < start + limit:
        t = lines[j].strip()
        if _row_code_line(t) or _STOP.match(t) or _HEAD.search(t):
            break
        if _OP_CELL_LINE.match(t) and not re.match(r"региональн", t, re.I) and _bare_op_ok(lines, j):
            return t
        j += 1
    return ""


def parse_page(text: str, stage_hint: str = "") -> tuple[list[dict], str]:
    """Строки таблицы отходов на странице; возвращает (строки, стадия
    последней найденной таблицы) — стадия переносится на следующую страницу,
    если таблица продолжается без заголовка."""
    rows, stage, _ = parse_page_ex(text, stage_hint)
    return rows, stage


def parse_page_ex(text: str, stage_hint: str = "", order_hint: str = "") -> tuple[list[dict], str, str]:
    """То же, что parse_page, плюс порядок колонок («vol»/«mass») последней
    таблицы — он тоже переносится на страницу-продолжение."""
    rows, stage, order, _ = _parse_page(text, stage_hint, order_hint)
    for r in rows:
        r.pop("_op_shared", None)
        r.pop("_op_text", None)
        r.pop("_op_col", None)
    return rows, stage, order


def _list_head_proven(lines: list[str], head: int, title: str) -> bool:
    """Заголовок «Таблица N – … отходов …» (строка head) — перечень отходов с
    распознанной шапкой: до первой строки таблицы (не дальше 40 строк) есть
    ячейка наименования («Наименование …», «Вид отхода»), упоминание кода
    («Код по ФККО», «(код по ФККО)») и графа количества (м³ / т). Таблицы
    «Решения …», «Мероприятия по обращению …» (матрица — по сетке PDF) и мест
    накопления перечнем не считаются."""
    if _DECISION_HEAD.search(title) or _MATRIX_PAGE.search(title) or _CALC_HEAD.match(title.strip()) \
            or re.search(r"мест\w*\s+(?:временного\s+)?накоплени|расч[её]т", title, re.I):
        return False
    k = head + 1
    while k < len(lines) and k < head + 40 and not _row_code_line(lines[k]):
        cells = _cell_numbers(lines[k])
        if cells and any(cells) and not all(re.fullmatch(r"(?:19|20)\d\d", x) for x in cells):
            break
        k += 1
    win = lines[head + 1:k]
    q = _qty_cols(lines, head + 1, k)
    return any(re.search(r"наименован|вид\w*\s+отход", x, re.I) for x in win) \
        and any(re.search(r"(?<![а-яё])код|фкко", x, re.I) for x in win) \
        and (q["vol"] is not None or q["mass"] is not None)


def _norm_grid(lines: list[str], head: int, stage: str, table: str):
    """DOCX/XLSX сохраняет табуляцию между ячейками. Плотность здесь
    самостоятельная графа, а не вторая величина после массы."""
    from decimal import Decimal
    from ecodoc.core import fkko

    cells = [_flat_low(s).strip() for s in lines[head].split("\t")]
    codes = [i for i, s in enumerate(cells) if re.fullmatch(r"(?:код\s+(?:отхода\s+)?(?:по\s+)?)?фкко", s)]
    names = [i for i, s in enumerate(cells) if re.fullmatch(r"(?:наименование|вид) отход(?:а|ов)", s)]
    masses = [i for i, s in enumerate(cells) if s.startswith("норматив") and _qty_col_kind(s) == "mass"]
    dens = [i for i, s in enumerate(cells) if "плотност" in s]
    if not (codes and names and masses and dens):
        return None
    volumes = [i for i, s in enumerate(cells) if _qty_col_kind(s) == "vol"]


    classes = [i for i, s in enumerate(cells) if s in {"класс", "класс опасности"}]
    if not table:
        context = _flat_low("\n".join(lines[:head]))
        stages = {_stage_of(m.group()) for m in _STAGE_STRONG.finditer(context)}
        if stages:
            stage = next(iter(stages)) if len(stages) == 1 else ""
        if "строительств" in context and "эксплуатац" in context:
            stage = ""
    annual = re.search(r"\b(?:т|тонн\w*)\.?\s*/\s*год\.?\)?$", cells[masses[0]])
    unit = re.search(r"\b(кг|т)\s*/\s*(?:м[³3]|куб\.?\s*м)\)?$", cells[dens[0]])
    valid = (stage and unit and annual and len(codes) == len(names) == len(masses) == len(dens) == 1
             and len(volumes) <= 1 and len(classes) <= 1)

    def quantity(value):
        numbers = _cell_numbers(value)
        return numbers[0] if numbers and len(numbers) == 1 and not numbers[0].startswith("-") else ""

    rows = []
    rejected = 0
    end = head + 1
    while end < len(lines) and "\t" in lines[end] and "фкко" not in lines[end].lower():
        line = lines[end]
        row = [s.strip() for s in line.split("\t")]
        end += 1
        if _STOP.match(line) or not any(row) or _col_numbers_row(line):
            continue
        rejected += 1
        if not valid or len(row) != len(cells):
            continue
        code, name = re.sub(r"\s+", "", row[codes[0]]), row[names[0]]
        mass, density = quantity(row[masses[0]]), quantity(row[dens[0]])
        if not (name and re.fullmatch(r"\d{10}[1-5]", code) and mass):
            continue
        if classes and row[classes[0]] and _class_near([row[classes[0]]], -1) != int(code[-1]):
            continue
        if not density and row[dens[0]] and not _DASH.match(row[dens[0]]):
            continue
        rejected -= 1
        if density and unit.group(1) == "кг":
            density = format(Decimal(density) / 1000, "f")
        catalog = fkko.check(code)
        rows.append(dict(stage=stage, table=table, fkko=code, hazard_class=int(code[-1]),
                         name=catalog.name if catalog.verified and catalog.name else name,
                         doc_name=name, mass_t=mass, density=density,
                         volume_m3=quantity(row[volumes[0]]) if volumes else "",
                         handling="", footnote="", receiver="", license=""))
    return rows, end, rejected


def _parse_page(text: str, stage_hint: str = "", order_hint: str = "",
                hdr_hint: dict | None = None,
                tables: list | None = None) -> tuple[list[dict], str, str, dict | None]:
    """parse_page_ex плюс шапка последней таблицы (_header_info: графа «№»,
    графа класса, обе графы количества) — она переносится на
    страницу-продолжение, как порядок колонок (ПЛ-12).

    tables (необязательный список, общий для листов документа) получает по
    записи на каждый заголовок таблицы отходов: {no, title, line, proven
    (_list_head_proven), rows — сколько строк прочитано под ней, в том числе
    на листах-продолжениях}."""
    from ecodoc.core import fkko
    lines = text.splitlines()
    rows: list[dict] = []
    stage = stage_hint
    buf: list[str] = []
    buf_at: list[int] = []
    consumed = 0
    head_at, order = 0, order_hint
    hdr = dict(hdr_hint) if hdr_hint else None
    table_no = ""
    last_end: int | None = None
    i = 0
    while i < len(lines):
        ln = lines[i]
        if "\t" in ln and "фкко" in ln.lower():
            grid = _norm_grid(lines, i, stage, table_no)
            if grid is not None:
                parsed, end, rejected = grid
                if tables is not None:
                    if not table_no or not tables:
                        tables.append(dict(no="", title="Нормативы образования отходов",
                                           line=i, proven=True, rows=0))
                    tables[-1]["proven"] = True
                    tables[-1]["rows"] += len(parsed)
                    tables[-1]["rejected"] = tables[-1].get("rejected", 0) + rejected
                rows.extend(parsed)
                buf, buf_at = [], []
                i = end
                continue
        m = _HEAD.search(ln)
        title = m.group(1) if m else ""
        if m and not re.search(r"отход", title, re.I):


            title = " ".join([title] + [x.strip() for x in lines[i + 1:i + 3]])
        if m and re.search(r"отход", title, re.I):
            st = _stage_of(title)
            if st:
                stage = st
            buf, buf_at = [], []
            head_at = i
            tn = re.search(r"таблица\s*(\d+(?:\.\d+)*)", ln, re.I)
            table_no = tn.group(1) if tn else ""
            order = _header_order_ahead(lines, i)
            hdr = _header_info(lines, i)
            last_end = None
            if tables is not None:
                tables.append({"no": table_no, "title": re.sub(r"\s+", " ", title).strip(" –—-")[:120],
                               "line": i, "proven": _list_head_proven(lines, i, title), "rows": 0})
            i += 1
            continue
        if _col_numbers_row(ln):


            buf, buf_at = [], []
            i += 1
            continue
        cm = _CODE.match(ln)
        code_txt = cm.group(1) if cm else ""
        if not cm and stage and (hdr or {}).get("name_code"):



            cm = _NAME_CODE.match(ln)
            if cm:
                code_txt = cm.group("code")
                buf.append(cm.group("name"))
                buf_at.append(i)
        if cm and stage:
            code = re.sub(r"\s", "", code_txt)
            name = _clean_name(buf)




            row_nos = [k for k, x in enumerate(buf) if re.fullmatch(r"\d{1,3}", x.strip())]
            doc_name = _clean_name(buf[row_nos[-1] + 1:]) if row_nos else name



            own_nos = [k for k in row_nos if buf_at[k] >= consumed]
            row_no = int(buf[own_nos[-1]].strip()) if own_nos else None
            buf, buf_at = [], []


            hazard = int(code[-1]) if code[-1] in "12345" else _class_near(lines, i)
            chk = fkko.check(code)
            if getattr(chk, "verified", False) and getattr(chk, "name", ""):
                name = chk.name
                hazard = hazard or int(getattr(chk, "hazard", 0) or 0)




                if not _doc_name_plausible(doc_name, chk.name):
                    doc_name = ""
            if not hazard and code[-1] in "12345":
                hazard = int(code[-1])
            hd = hdr or {}
            info: dict = {}



            ycols = list(hd.get("year_cols") or []) if not hd.get("two") else []
            nums = _numbers(lines, i + 1, row_no=row_no, no_col=hd.get("no_col"),
                            code=code, class_col=bool(hd.get("class_col")), info=info,
                            want=max(2, len(ycols)))
            consumed = info.get("end", i + 1)
            if not order:
                order = _header_order(lines, i, start=head_at) or "vol"
            by_year: dict[str, str] = {}
            year_doubt = ""
            if ycols:
                vals = dict(zip(ycols, nums))
                by_year = {c: vals[c] for c in ycols if c != "всего" and vals.get(c)}
                q = vals.get("всего", "")
                what = "масса" if order == "mass" else "объём"
                if not q and by_year:
                    first = next(iter(by_year))
                    q = by_year[first]
                    year_doubt = (f"графы количества по годам ("
                                  + "; ".join(f"{y} г.: {v}" for y, v in by_year.items())
                                  + f"), графы «Всего» нет — в базу записана графа {first} г.; проверьте, "
                                    f"к какому году {what}")
                elif len([c for c in ycols if vals.get(c)]) < len(ycols):
                    year_doubt = (f"графы количества по годам прочитаны не полностью ({len(nums)} из "
                                  f"{len(ycols)}) — проверьте по таблице")
                mass, vol = (q, "") if order == "mass" else ("", q)
            elif order == "mass":
                mass = nums[0] if len(nums) > 0 else ""
                vol = nums[1] if len(nums) > 1 else ""
            else:
                vol = nums[0] if len(nums) > 0 else ""
                mass = nums[1] if len(nums) > 1 else ""
            handling, footnote = _handling_near(lines, i + 1)
            row = {"stage": stage, "fkko": code, "name": name, "hazard_class": hazard,
                   "volume_m3": vol, "mass_t": mass, "density": "",
                   "handling": handling, "footnote": footnote,
                   "receiver": "", "license": "", "table": table_no,
                   "doc_name": doc_name}


            if not handling and _regional_operator_near(lines, i + 1):
                row["receiver"] = "региональный оператор"
            if not handling and not row["receiver"] and hd.get("op_col"):



                cell = _op_cell_text(lines, i + 1)
                if cell:
                    row["_op_text"] = cell
                    row["_op_col"] = hd.get("op_name") or "Мероприятие по обращению"
            if _op_cell_empty(lines, i, consumed, hd, row):
                prev = rows[-1] if rows and last_end is not None else None
                if _op_cell_shared(lines, last_end, i, prev):




                    row["_op_shared"] = {"op": prev.get("handling") or prev.get("receiver") or prev.get("_op_text"),
                                         "col": hd.get("op_name") or "Мероприятие по обращению"}
                else:
                    row["handling_none"] = "в проекте не указано" + (f" (табл. {table_no})" if table_no else "")
            last_end = consumed



            if by_year:
                row["by_year"] = by_year
            doubt = info.get("doubt") or year_doubt
            if not doubt and info.get("single") and hd.get("two"):
                got = next(x for x in nums if x)
                col = "т" if (mass and not vol) else "м³"
                doubt = (f"количество прочитано не полностью: после кода найдено одно число «{got}» "
                         f"при двух графах (м³ и т) — записано в графу «{col}» по порядку шапки, "
                         "проверьте по таблице")
            if doubt:
                row["qty_doubt"] = doubt
            try:
                if vol and mass and float(vol) > 0:
                    row["density"] = f"{float(mass) / float(vol):.3f}"
            except ValueError:
                pass
            rows.append(row)
            if tables:
                tables[-1]["rows"] += 1
            i += 1
            continue
        if _STOP.match(ln):
            buf, buf_at = [], []
        else:
            buf.append(ln)
            buf_at.append(i)
        i += 1
    return rows, stage, order, hdr


def _doc_pages(doc) -> list[str]:
    return list(getattr(doc, "pages", None) or []) or [getattr(doc, "text", "") or ""]


def _table_rows(pages: list[str], tables: list | None = None) -> list[dict]:
    """Строки таблиц отходов по листам (первый проход extract); tables — как
    у _parse_page (у записи — лист page)."""
    out: list[dict] = []
    stage = order = ""
    hdr: dict | None = None
    seen: set = set()
    prev_table = prev_stage = ""
    for pno, text in enumerate(pages, start=1):
        if not text or ("ФККО" not in text.upper()
                        and not re.search(r"\d \d\d \d\d\d \d\d \d\d \d", text)):

            if not re.search(r"Таблица", text or ""):
                stage = order = ""
                hdr = None
                prev_table = prev_stage = ""
            continue
        n0 = len(tables) if tables is not None else 0
        rows, stage, order, hdr = _parse_page(text, stage, order, hdr, tables)
        for t in (tables or [])[n0:]:
            t["page"] = pno
        for r in rows:


            if not r.get("table") and prev_table and r["stage"] == prev_stage:
                r["table"] = prev_table
            prev_table, prev_stage = r.get("table") or "", r["stage"]
            key = (r["stage"], r["fkko"])
            if key in seen:
                continue
            seen.add(key)
            r["page"] = pno
            if r.get("handling_none"):

                r["handling_none"] = _no_op_mark(r)
            out.append(r)
    return out


def table_doubts(doc) -> list[str]:
    """Перечни отходов с распознанной шапкой (_list_head_proven: наименование,
    код, графа количества), из которых не прочитано ни одной строки, — строки
    сомнения для отчёта приёма (принято + отклонено + сомнения = пришло):
    таблица не пропадает молча."""
    tables: list[dict] = []
    _table_rows(_doc_pages(doc), tables)
    out = []
    for t in tables:
        if not t["proven"] or (t["rows"] and not t.get("rejected")):
            continue
        what = (f"табл. {t['no']}" if t["no"] else "таблица") + (f" «{t['title']}»" if t["title"] else "") \
            + f" (лист {t.get('page') or '—'})"
        msg = (f"{what}: шапка таблицы отходов есть, а ни одной строки (код ФККО и количество) не прочитано — "
               "отходы из неё не взяты, сверьте по проекту")
        if t["rows"]:
            msg = (f"{what}: пропущено строк с неоднозначными данными — {t['rejected']}. "
                   "Сверьте коды ФККО, классы опасности и числовые графы с проектом")
        if msg not in out:
            out.append(msg)
    return out


def extract(doc) -> list[dict]:
    """Все строки таблиц отходов документа (ExtractedDoc: pages/text).
    Перечень с шапкой, но без прочитанных строк — table_doubts(doc)."""
    pages = _doc_pages(doc)
    out = _table_rows(pages)



    _merged_op_cells(doc, out)


    unsure = []
    unnamed = []
    for r in out:
        sh = r.pop("_op_shared", None)
        if sh and not (r.get("handling") or r.get("receiver") or r.get("handling_none")):
            unsure.append((r, sh))
        cell, col = r.pop("_op_text", None), r.pop("_op_col", None)
        if cell:
            unnamed.append((r, cell, col or "Мероприятие по обращению"))
    _apply_footnotes(out, pages)
    dec_notes = _apply_decisions(out, pages) or []
    if out:



        matrix_handling(doc, out)
        extract_receivers(doc, out)


        for r in out:
            if r.get("handling") and "handling_none" in r:
                r.pop("handling_none")
    for r, sh in unsure:
        if r.get("handling") or r.get("handling_doubt"):
            continue
        where = "(" + (f"табл. {r['table']}, " if r.get("table") else "") + f"лист {r['page']})"
        r["handling_doubt"] = (f"операция не прочитана: ячейка графы «{sh.get('col') or 'Мероприятие по обращению'}» "
                               f"{where}, вероятно, объединена со строкой выше («{sh.get('op') or ''}») — "
                               "проверьте по проекту")
    for r, cell, col in unnamed:
        if r.get("handling") or r.get("receiver") or r.get("handling_doubt"):
            continue
        where = "(" + (f"табл. {r['table']}, " if r.get("table") else "") + f"лист {r['page']})"
        r["handling_doubt"] = (f"операция не определена: в графе «{col}» {where} записано «{cell}» — "
                               f"{_unnamed_op_why(cell)}, в базу операция не записана, проверьте по проекту")


    _apply_decision_notes(out, dec_notes)
    return out


def _before_new_table(text: str) -> str:
    """Текст листа до первой шапки новой таблицы отходов («Таблица 7.5 —
    … отходов …», заголовок может стоять на 1–2 строках ниже)."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        m = _HEAD.search(ln)
        if not m:
            continue
        title = " ".join([m.group(1)] + [x.strip() for x in lines[i + 1:i + 3]])
        if re.search(r"отход", title, re.I):
            return "\n".join(lines[:i])
    return text


def _apply_footnotes(rows: list[dict], pages: list[str]) -> None:
    """Сноски под таблицей → receiver/license строк с номером сноски; операция
    из сноски — если в графе её не было. Сноски берутся с листа строки; со
    следующего листа — только до шапки новой таблицы отходов и только если
    они продолжают нумерацию листа строки (или на нём сносок нет вовсе):
    иначе таблица эксплуатации (объект Б л. 57) получила бы получателей
    из сносок таблицы строительства (л. 63)."""
    if not any(r.get("footnote") for r in rows):
        return
    own_cache: dict[int, dict] = {}
    next_cache: dict[int, dict] = {}

    def own(pno: int) -> dict:
        if pno not in own_cache:
            own_cache[pno] = parse_footnotes(pages[pno - 1]) if 1 <= pno <= len(pages) else {}
        return own_cache[pno]

    def following(pno: int) -> dict:
        if pno not in next_cache:
            next_cache[pno] = parse_footnotes(_before_new_table(pages[pno - 1])) \
                if 1 <= pno <= len(pages) else {}
        return next_cache[pno]

    for r in rows:
        if not r.get("footnote"):
            continue
        notes = own(r["page"])
        fn = notes.get(r["footnote"])
        if fn is None:
            nxt = following(r["page"] + 1)
            if nxt and (not notes or min(map(int, nxt)) > max(map(int, notes))):
                fn = nxt.get(r["footnote"])
        if not fn:
            continue
        r["receiver"] = r.get("receiver") or fn["receiver"]
        r["license"] = r.get("license") or fn["license"]
        r["handling"] = r.get("handling") or fn["handling"]
        r["footnote_text"] = fn["text"]


def _apply_decisions(rows: list[dict], pages: list[str]) -> None:
    """Таблица «Решения по утилизации …» (parse_decision_pages: с листами-
    продолжениями) → handling/receiver строк той же стадии (стадия — по
    заголовку таблицы: «… отходов строительства/эксплуатации»):
    сопоставление по коду ФККО (графа кода в таблице решений, одно решение
    с этим кодом), по массе и объёму (точное); у строки решения с прочерком в
    м³ — по массе, если такая масса у одной строки стадии и у одного решения
    и наименования совпадают (Х-306: лампы объект А, табл. 56; совпадение одной
    массы у разных отходов — не решение); иначе по наименованию — только среди решений,
    не взятых по количеству другой строкой, и если наименование решения
    подходит одной строке (одно решение двум строкам не раздаётся: «Лом и
    отходы изделий из полиэтилена» — не решение для «Отходы плёнки
    полиэтилена»). Заполненное не перезаписывается; взятое получает
    handling_src / receiver_src («табл. N, лист P»; получатель ссыпанной графы
    — её источник); сомнение о ссыпанной графе — в handling_doubt строки,
    если получатель пуст. → [(стадия, сомнение)] таблиц «Решения …», из
    которых не прочитано ни одной строки (extract отдаёт их строкам без
    операции или получателя)."""
    decisions, notes = _decision_tables(pages)
    if not decisions:
        return notes
    from ecodoc.parsers.protocol_tables import names_match

    def num(x) -> str:
        try:
            return f"{float(str(x).replace(',', '.')):.6g}"
        except ValueError:
            return ""

    def same_stage(a: dict, b: dict) -> bool:
        return not a.get("stage") or not b.get("stage") or a["stage"] == b["stage"]
    hits: dict[int, dict] = {}
    for r in rows:
        decs = [d for d in decisions if same_stage(d, r)]
        hit = None



        code = re.sub(r"\D", "", str(r.get("fkko") or ""))
        by_code = [d for d in decs if code and d.get("fkko") == code]
        if len(by_code) == 1:
            hit = by_code[0]
        if hit is None and r.get("mass_t") and r.get("volume_m3"):
            hit = next((d for d in decs if d["volume_m3"] and num(d["mass_t"]) == num(r["mass_t"])
                        and num(d["volume_m3"]) == num(r["volume_m3"])), None)
        if hit is None and r.get("mass_t"):




            by_mass = [d for d in decs if not d["volume_m3"] and d["mass_t"]
                       and num(d["mass_t"]) == num(r["mass_t"])]
            twins = [x for x in rows if same_stage(x, r) and num(x.get("mass_t") or "") == num(r["mass_t"])]
            hit = by_mass[0] if len(by_mass) == 1 and len(twins) == 1 \
                and names_match(by_mass[0]["name"], r.get("name", "")) else None
        if hit is not None:
            hits[id(r)] = hit
    used = {id(d) for d in hits.values()}
    for r in rows:
        if id(r) in hits:
            continue
        cands = [d for d in decisions if same_stage(d, r) and id(d) not in used
                 and names_match(d["name"], r.get("name", ""))]
        if len(cands) != 1:
            continue
        d = cands[0]
        if any(x is not r and id(x) not in hits and same_stage(d, x) and names_match(d["name"], x.get("name", ""))
               for x in rows):
            continue
        hits[id(r)] = d
        used.add(id(d))
    for r in rows:
        hit = hits.get(id(r))
        if hit is None:
            continue
        src = _decision_label(hit.get("table") or "", [hit.get("page") or 0])
        if not r.get("handling") and hit["handling"]:
            r["handling"] = hit["handling"]
            r["handling_src"] = src
        if not r.get("receiver") and hit["receiver"]:
            r["receiver"] = hit["receiver"]
            r["receiver_src"] = hit.get("receiver_src") or src
        if hit.get("receiver_doubt") and not r.get("receiver") and not r.get("handling_doubt"):
            r["handling_doubt"] = hit["receiver_doubt"]
        if hit.get("handling_doubt") and not r.get("handling") and not r.get("handling_doubt"):
            r["handling_doubt"] = hit["handling_doubt"]
    return notes


def _apply_decision_notes(rows: list[dict], notes: list[tuple[str, str]]) -> None:
    """Сомнение о таблице «Решения …», из которой не прочитано ни одной строки
    (_decision_tables), — строкам той же стадии (стадия таблицы не определена
    — всем), у которых после всех источников нет операции или получателя и
    своего сомнения по обращению: отчёт приёма печатает его (handling_doubts)
    с кодами этих строк. У строк с операцией и получателем таблица ничего не
    отнимала — им сомнение не пишется."""
    for stage, text in notes:
        for r in rows:
            if stage and r.get("stage") and r["stage"] != stage:
                continue
            if r.get("handling") and r.get("receiver"):
                continue
            if r.get("handling_doubt"):
                continue
            r["handling_doubt"] = text









_MATRIX_PAGE = re.compile(r"мероприяти\w*\s+по\s+обращени", re.I)
_MATRIX_TITLE = re.compile(r"таблица\s*(?P<no>\d+(?:\.\d+)*)\s*[-–—.:]?\s*(?P<title>мероприяти[^\n]*)", re.I)
_MATRIX_OPS = ("утилизац", "размещен", "обезвреж", "обработк", "захорон")
_OP_CELL = re.compile(r"(?:утилизац|размещен|обезвреж|обработк|захорон|переработ)[а-яё]*\.?", re.I)
_QTY_CELL = re.compile(r"кол[-\s.]*во|количеств", re.I)
_TOTAL_CELL = re.compile(r"^\s*(?:итого|всего)\b", re.I)
_MATRIX_CACHE: dict = {}


def _gcell(c) -> str:
    """Текст ячейки сетки одной строкой; перенос со знаком «-» в конце строки
    склеивается («прове-» + «дении» → «проведении»)."""
    s = re.sub(r"-\s*\n\s*(?=[а-яё])", "", str(c or ""))
    return " ".join(s.split())


def _spans(row: list, width: int) -> list[tuple[int, int, str]]:
    """Ячейки строки сетки с их шириной: объединённая ячейка find_tables —
    текст в первой графе и None в остальных → (начало, конец, текст)."""
    cols = [j for j, c in enumerate(row) if c is not None]
    return [(j, cols[k + 1] if k + 1 < len(cols) else width, _gcell(row[j]))
            for k, j in enumerate(cols)]


def _span_number(row: list, cols: range) -> tuple[float | None, str]:
    """Число в графах cols строки сетки: ячейки склеиваются подряд (число,
    разорванное на соседние ячейки «4.» + «21» → 4.21); буквы наименования,
    съехавшие в ячейку количества («е / в / 8,08 / ,»), не мешают. Два и
    больше чисел — графа не прочитана (None)."""
    raw = "".join(str(row[j] or "") for j in cols if j < len(row))
    nums = re.findall(r"(?<![\d,.])\d+(?:[.,]\d+)?(?![\d])", raw.replace(" ", ""))
    if len(nums) != 1:
        return None, ""
    return float(nums[0].replace(",", ".")), nums[0]


def parse_matrix_grid(grid) -> dict | None:
    """Сетка таблицы (строки find_tables().extract(): списки ячеек, None —
    продолжение объединённой ячейки) → {ops: [операции граф], entries:
    [{name, qty, qty_text, op}]} либо None, если это не матрица (в шапке нет
    двух граф-операций). Чистая функция — без PDF.

    Графы операций — по строке шапки (ячейка ровно из слова-операции, ширина —
    до следующей заполненной ячейки); графа количества — по ячейке «Кол-во» /
    «Количество» шапки; наименование — графы левее количества. Строка данных
    — наименование и количество; операция строки — графа, в которой
    количество повторено (одна; две графы с числом — операция не определена).
    Наименование из соседней строки сетки без чисел (объединённые ячейки:
    «Грунт…», «Лом железобетонных…») относится к строке с числом без
    наименования; строки «Итого…/Всего…» пропускаются."""
    rows = [list(r) for r in (grid or []) if r]
    if len(rows) < 3:
        return None
    width = max(len(r) for r in rows)
    hi = None
    for k, r in enumerate(rows[:6]):
        ops = {_norm_op(c) for c in map(_gcell, r) if c and _OP_CELL.fullmatch(c)}
        if len(ops) >= 2:
            hi = k
            break
    if hi is None:
        return None
    op_cols: dict[int, str] = {}
    for a, b, text in _spans(rows[hi], width):
        if text and _OP_CELL.fullmatch(text):
            for j in range(a, b):
                op_cols[j] = _norm_op(text)
    first_op = min(op_cols)
    qty_cols: range | None = None
    for r in rows[:hi + 1]:
        for a, b, text in _spans(r, width):
            if text and _QTY_CELL.search(text) and b <= first_op:
                qty_cols = range(a, b)
                break
        if qty_cols is not None:
            break
    if qty_cols is None:
        return None
    name_cols = range(0, qty_cols.start)
    ops_order: list[str] = []
    for j in sorted(op_cols):
        if op_cols[j] not in ops_order:
            ops_order.append(op_cols[j])
    entries: list[dict] = []
    pending = ""
    for r in rows[hi + 1:]:
        r = r + [None] * (width - len(r))
        name = " ".join(x for x in (_gcell(r[j]) for j in name_cols) if x)
        if _TOTAL_CELL.match(name):
            pending = ""
            continue
        qty, qty_text = _span_number(r, qty_cols)
        found: dict[str, tuple[float, str]] = {}
        for op in ops_order:
            v = _span_number(r, range(width)[min(j for j in op_cols if op_cols[j] == op):
                                              max(j for j in op_cols if op_cols[j] == op) + 1])
            if v[0] is not None:
                found[op] = v
        if qty is None and not found:
            if name:
                if entries and not entries[-1]["name"]:
                    entries[-1]["name"] = name
                else:
                    pending = name
            continue
        if qty is None and len(found) == 1:
            qty, qty_text = next(iter(found.values()))
        same = [op for op, (v, _) in found.items() if qty is not None and abs(v - qty) <= 0.005]
        entries.append({"name": name or pending, "qty": qty, "qty_text": qty_text,
                        "op": same[0] if len(same) == 1 else ""})
        pending = ""
    return {"ops": ops_order, "entries": entries}


def _close_stems(text: str) -> set[str]:
    return {w[:4] for w in re.findall(r"[а-яё]{3,}", str(text or "").lower().replace("ё", "е"))
            if w[:4] not in _SITE_STEM_STOP and w[:5] not in _SITE_STEM_STOP and w not in _FUNC_WORDS}


def _close_name(a: str, b: str) -> bool:
    """Наименования похожи (не тождество): общих основ (4 буквы) не меньше
    60 % основ КАЖДОГО из двух (у обоих не меньше двух основ) — «Лом и
    отходы … черные металлы … изделий, кусков» и «Лом бетонных изделий …
    в кусковой форме» (3 общих основы из 9 и 5) не похожи. Нужно, чтобы
    увидеть, что рваное наименование матрицы («Мусор от быт вых помещений…»)
    указывает на строку «Мусор от офисных и бытовых помещений…», хотя
    same_waste_name (строгое вложение слов) его не узнаёт."""
    sa, sb = _close_stems(a), _close_stems(b)
    if len(sa) < 2 or len(sb) < 2:
        return False
    return len(sa & sb) >= 0.6 * max(len(sa), len(sb))


def _row_label(r: dict) -> str:
    name = str(r.get("name") or r.get("doc_name") or "")
    return name if len(name) <= 90 else name[:90].rsplit(" ", 1)[0] + "…"


def _qty_fmt(x) -> str:
    try:
        v = float(str(x).replace(",", "."))
    except ValueError:
        return str(x)
    return f"{v:g}".replace(".", ",")


def apply_matrix(rows: list[dict], matrix: dict, table: str = "", page: int = 0,
                 stage: str = "") -> list[str]:
    """Операции матрицы (parse_matrix_grid) → handling строк rows той же
    стадии; → строки сомнений. Правила (ничего не подбирать, когда проект
    сам себе противоречит):
      * наименование (same_waste_name) и количество (масса ± 0,005) указывают
        на одну строку — операция принята;
      * наименование не узнано строго, а количество — у единственной строки,
        и наименование «не против» (не похоже на другую строку) — принята;
      * наименование указывает на одну строку, количество — на другую —
        операция ни одной из них не пишется, сомнение (пара строк,
        перепутанных проектом, — одно сомнение с обоими наименованиями);
      * строка матрицы с операцией ни с чем не сопоставлена — сомнение.
    Заполненная операция не перезаписывается; принятая получает
    handling_src «табл. N, лист P»; строки пары-противоречия — handling_doubt."""
    cand = [r for r in rows if r.get("fkko") and (not stage or not r.get("stage") or r.get("stage") == stage)]
    if not cand or not matrix:
        return []
    src_tables = sorted({str(r.get("table") or "") for r in cand if r.get("table")})
    src_t = f"табл. {src_tables[0]}" if len(src_tables) == 1 else "таблице отходов"
    mt = (f"табл. {table}" if table else "матрице «Мероприятия по обращению»") \
        + (f" (лист {page})" if page else "")

    def mass(r):
        return _num(r.get("mass_t"))

    decided: list[tuple[dict, dict | None, dict | None, dict | None]] = []
    for e in matrix.get("entries") or []:
        if not e.get("op") or e.get("qty") is None:
            continue
        by_qty = [r for r in cand if mass(r) is not None and abs(mass(r) - e["qty"]) <= 0.005]



        strict = [r for r in cand if e["name"] and same_waste_name(e["name"], r.get("name") or "")]
        if len(strict) > 1:
            strict = [r for r in strict if r in by_qty] or strict
        if len(strict) == 1:
            rn = strict[0]
            if rn in by_qty:
                decided.append((e, rn, rn, rn))
            else:
                decided.append((e, None, rn, by_qty[0] if len(by_qty) == 1 else None))
            continue
        if strict or len(by_qty) != 1:
            decided.append((e, None, None, None))
            continue
        rq = by_qty[0]
        against = [r for r in cand if r is not rq and e["name"] and _close_name(e["name"], r.get("name") or "")]
        if len(against) == 1:
            decided.append((e, None, against[0], rq))
        elif against:
            decided.append((e, None, None, None))
        else:
            decided.append((e, rq, rq, rq))
    conflicts = [(e, rn, rq) for e, ok, rn, rq in decided if ok is None and rn is not None and rq is not None]
    blocked = {id(r) for _, rn, rq in conflicts for r in (rn, rq)}
    doubts: list[str] = []
    for e, ok, rn, rq in decided:
        if ok is None or id(ok) in blocked:
            continue
        if not ok.get("handling"):
            ok["handling"] = e["op"]
            ok["handling_src"] = f"табл. {table}, лист {page}" if table else f"матрица обращения, лист {page}"
    used: set[int] = set()
    for k, (e, rn, rq) in enumerate(conflicts):
        if k in used:
            continue
        used.add(k)
        pair = next((m for m, (e2, rn2, rq2) in enumerate(conflicts)
                     if m not in used and rn2 is rq and rq2 is rn), None)
        if pair is not None:
            used.add(pair)
            e2 = conflicts[pair][0]
            text = (f"в {mt} у «{e['name']}» количество {_qty_fmt(e['qty_text'])} т, у «{e2['name']}» — "
                    f"{_qty_fmt(e2['qty_text'])} т, а в {src_t} наоборот: {_qty_fmt(e['qty_text'])} т у "
                    f"«{_row_label(rq)}», {_qty_fmt(e2['qty_text'])} т — у «{_row_label(rn)}» — обращение "
                    "по этим двум строкам не принято, проверьте проект")
        else:
            text = (f"в {mt} у «{e['name']}» количество {_qty_fmt(e['qty_text'])} т, а в {src_t} оно у "
                    f"«{_row_label(rq)}» (наименование указывает на «{_row_label(rn)}») — обращение "
                    "по этим строкам не принято, проверьте проект")
        for r in (rn, rq):
            if not r.get("handling_doubt"):
                r["handling_doubt"] = text
        doubts.append(text)
    for e, ok, rn, rq in decided:
        if ok is None and (rn is None or rq is None):
            doubts.append(f"в {mt} строка «{e['name'] or '—'}» ({_qty_fmt(e['qty_text'])} т, {e['op']}) "
                          f"не сопоставлена со строками {src_t} однозначно — обращение не записано, "
                          "проверьте проект")
    return doubts


def _matrix_grids(doc) -> list[dict]:
    """Матрицы обращения документа: [{ops, entries, page, table, stage}]. Только
    PDF с текстовым слоем, файл которого доступен (doc.path); листы-кандидаты
    — по тексту листа («Мероприяти… по обращению» и не меньше двух слов-
    операций); сетка — page.find_tables(). Разбор кэшируется по файлу и его
    размеру/времени изменения (extract зовут несколько раз на документ)."""
    from pathlib import Path
    pages = list(getattr(doc, "pages", None) or [])
    path = getattr(doc, "path", None)


    if not pages or not path or str(getattr(doc, "method", "") or "") not in (
            "pdf-text", "pdf-text+ocr", "pdf-text+ocr-finereader"):
        return []
    cand = []
    for pno, text in enumerate(pages, start=1):
        if text and _MATRIX_PAGE.search(text):
            low = text.lower()
            if sum(1 for w in _MATRIX_OPS if w in low) >= 2:
                cand.append(pno)
    if not cand:
        return []
    p = Path(path)
    try:
        if p.suffix.lower() != ".pdf" or not p.is_file():
            return []
        st = p.stat()
    except OSError:
        return []
    key = (str(p), st.st_mtime_ns, st.st_size, tuple(cand))
    if key in _MATRIX_CACHE:
        return _MATRIX_CACHE[key]
    out: list[dict] = []
    try:
        import fitz
        with fitz.open(p) as pdf:
            if len(pdf) != len(pages):
                return []
            for pno in cand:
                titles = [(m.group("no"), m.group("title")) for m in _MATRIX_TITLE.finditer(pages[pno - 1])]
                found = []
                for t in pdf[pno - 1].find_tables().tables:
                    mx = parse_matrix_grid(t.extract())
                    if mx and mx["entries"]:
                        found.append(mx)
                for k, mx in enumerate(found):
                    no, title = titles[k] if k < len(titles) else ("", "")
                    out.append(dict(mx, page=pno, table=no, stage=_stage_of(title)))
    except Exception:
        return []
    if len(_MATRIX_CACHE) > 32:
        _MATRIX_CACHE.clear()
    _MATRIX_CACHE[key] = out
    return out


def matrix_handling(doc, rows: list[dict]) -> list[str]:
    """Операции из таблиц-матриц «Мероприятия по обращению с отходами»
    документа → handling строк rows (apply_matrix); → строки сомнений.
    Работает, только если файл документа доступен (PDF с текстовым слоем);
    иначе ничего не делает. Повторный вызов на тех же строках ничего не
    меняет и возвращает те же сомнения (приём зовёт его ради отчёта)."""
    doubts: list[str] = []
    for mx in _matrix_grids(doc):
        doubts += apply_matrix(rows, mx, mx.get("table") or "", mx.get("page") or 0, mx.get("stage") or "")
    return doubts







_OPCELL_CACHE: dict = {}


def _no_op_mark(r: dict) -> str:
    return "в проекте не указано (" + (f"табл. {r['table']}, " if r.get("table") else "") + f"лист {r['page']})"


def grid_op_cell(grid, boxes, code: str) -> tuple[str, str] | None:
    """Ячейка графы «Мероприятие по обращению» (шапка: _OP_HDR) у строки сетки
    с кодом ФККО code. grid — строки find_tables().extract() (None —
    продолжение объединённой ячейки), boxes — те же строки с bbox ячеек
    (x0, y0, x1, y1) или None. Чистая функция — без PDF.
    → ("own", текст) — своя ячейка строки ('' — пустая в проекте);
      ("merged", текст) — ячейки у строки нет, а ячейка строки выше того же
      блока (до «Всего/Итого») по геометрии накрывает середину этой строки;
      None — графы нет, код не найден или стоит в нескольких строках,
      объединение не доказано (нет геометрии, ячейка выше строку не накрывает)."""
    rows = [list(r) for r in (grid or [])]
    if not rows or not code:
        return None
    width = max(len(r) for r in rows)
    rows = [r + [None] * (width - len(r)) for r in rows]
    bx = [list(b) + [None] * (width - len(b)) for b in (boxes or [])]
    hi = span = None
    for k, r in enumerate(rows[:6]):
        span = next(((a, b) for a, b, t in _spans(r, width) if t and _OP_HDR.search(t)), None)
        if span:
            hi = k
            break
    if span is None:
        return None
    a, b = span
    at = [k for k, r in enumerate(rows) if k > hi
          and any(c is not None and re.sub(r"\s", "", str(c)) == code for c in r)]
    if len(at) != 1:
        return None
    k = at[0]
    own = [j for j in range(a, b) if rows[k][j] is not None]
    if own:
        return "own", " ".join(_gcell(rows[k][j]) for j in own if _gcell(rows[k][j]))
    if len(bx) != len(rows):
        return None
    mine = [x for x in bx[k] if x is not None]
    if not mine:
        return None
    cy = (min(x[1] for x in mine) + max(x[3] for x in mine)) / 2
    for m in range(k - 1, hi, -1):
        name = " ".join(_gcell(c) for c in rows[m][:a] if c)
        if _TOTAL_CELL.match(name):
            return None
        cells = [j for j in range(a, b) if rows[m][j] is not None]
        if not cells:
            continue
        box = bx[m][cells[0]]
        if box is None or not (box[1] - 0.5 <= cy <= box[3] + 0.5):
            return None
        return "merged", " ".join(_gcell(rows[m][j]) for j in cells if _gcell(rows[m][j]))
    return None


def _op_of_cell(text: str) -> tuple[str, str, bool]:
    """Текст ячейки графы операции → (операция, номер сноски, «Региональный
    оператор»)."""
    t = str(text or "")
    if re.search(r"региональн\w*\s+оператор", t, re.I):
        return "", "", True
    ops: list[str] = []
    fn = ""
    m = _OP_LINE.match(t)
    if m:
        ops.append(_norm_op(m.group("op")))
        fn = m.group("fn") or ""
    else:
        for w in re.findall(r"[а-яё]+", t, re.I):
            op = _norm_op(w)
            if op and op not in ops:
                ops.append(op)
                break
    return "/".join(o for o in ops if o), fn, False


def _op_grids(doc, pnos: list[int]) -> dict[int, list[tuple[list, list]]]:
    """Сетки таблиц листов pnos: {лист: [(extract(), bbox ячеек)]}. Только PDF
    с текстовым слоем, файл которого доступен и число листов которого равно
    числу листов текста (как _matrix_grids); кэш — по файлу и его
    размеру/времени изменения."""
    from pathlib import Path
    pages = list(getattr(doc, "pages", None) or [])
    path = getattr(doc, "path", None)
    if not pnos or not pages or not path or str(getattr(doc, "method", "") or "") not in (
            "pdf-text", "pdf-text+ocr", "pdf-text+ocr-finereader"):
        return {}
    p = Path(path)
    try:
        if p.suffix.lower() != ".pdf" or not p.is_file():
            return {}
        st = p.stat()
    except OSError:
        return {}
    key = (str(p), st.st_mtime_ns, st.st_size, tuple(pnos))
    if key in _OPCELL_CACHE:
        return _OPCELL_CACHE[key]
    out: dict[int, list[tuple[list, list]]] = {}
    try:
        import fitz
        with fitz.open(p) as pdf:
            if len(pdf) != len(pages):
                return {}
            for pno in pnos:
                out[pno] = [(t.extract(), [list(r.cells) for r in t.rows])
                            for t in pdf[pno - 1].find_tables().tables]
    except Exception:
        return {}
    if len(_OPCELL_CACHE) > 32:
        _OPCELL_CACHE.clear()
    _OPCELL_CACHE[key] = out
    return out


def _merged_op_cells(doc, rows: list[dict]) -> None:
    """INT-1: строки без операции и получателя на листах с графой операции —
    по сетке PDF (grid_op_cell): ячейка объединена с ячейкой строки выше —
    строка получает её операцию (handling, handling_src «табл. N, лист P»;
    сноска ячейки — footnote) или получателя «региональный оператор»
    (receiver_src); пометки «в проекте не указано» нет. Своя ячейка с текстом,
    который разбор текста листа не прочёл, — так же (ячейка в проекте не
    пустая). Своя ячейка пуста, а текст пометку не поставил только из-за
    признака общей ячейки (_op_shared), — пометка ставится (сетка доказала
    пустоту). Без файла — ничего."""
    pages = list(getattr(doc, "pages", None) or [])
    cand = [r for r in rows if not r.get("handling") and not r.get("receiver") and not r.get("footnote")
            and r.get("page") and r.get("fkko") and 1 <= r["page"] <= len(pages)
            and _OP_HDR.search(re.sub(r"\s+", " ", pages[r["page"] - 1] or ""))]
    if not cand:
        return
    grids = _op_grids(doc, sorted({r["page"] for r in cand}))
    for r in cand:
        hit = None
        for grid, boxes in grids.get(r["page"]) or []:
            hit = grid_op_cell(grid, boxes, r["fkko"])
            if hit:
                break
        if not hit:
            continue
        kind, text = hit
        src = f"табл. {r['table']}, лист {r['page']}" if r.get("table") else f"лист {r['page']}"
        if not text:
            if kind == "own" and r.get("_op_shared"):
                r["handling_none"] = _no_op_mark(r)
            continue
        op, fn, regional = _op_of_cell(text)
        if regional:
            r["receiver"] = "региональный оператор"
            r["receiver_src"] = src
        elif op:
            r["handling"] = op
            r["handling_src"] = src
            if fn:
                r["footnote"] = fn
        r.pop("handling_none", None)


def handling_doubts(rows: list[dict]) -> list[str]:
    """Сомнения строк по обращению (handling_doubt), без повторов — для
    отчёта приёма."""
    out: list[str] = []
    for r in rows:
        d = r.get("handling_doubt")
        if d and d not in out:
            out.append(d)
    return out


def extract_receivers_note(doc) -> dict:
    """ЭКО.DOC."""
    pages = list(getattr(doc, "pages", None) or []) or [getattr(doc, "text", "") or ""]
    for pno, text in enumerate(pages, start=1):
        if not text:
            continue
        m = re.search(r"отходы\s+передаются\s+на\s+полигон[^\n]{0,40}", text, re.I)
        if not m:
            continue
        chunk = re.sub(r"\s+", " ", text[m.start():m.start() + 600])
        om = _ORG_RX.search(chunk)
        gm = _GRORO_RX.search(chunk)
        return {"receiver": _org_name(om) if om else "", "groro": gm.group("no") if gm else "",
                "license": _license_in(chunk), "page": pno}
    return {}



_QUOTED = re.compile(r"[«\"“](?P<n>[^»\"”]{3,300})[»\"”]")





_RECV_GENERAL = re.compile(r"(?:Отходы|ОТХОДЫ)\s+(?i:передаются\s+на\s+полигон)")


_RECV_ADJ = re.compile(r"(?<![А-ЯЁа-яё-])(?P<what>[А-ЯЁ][а-яё-]*\s+(?:[а-яё][а-яё-]*\s+){0,3}?)отходы\s+(?i:переда(?:ются|ется))\s+"
                       r"(?P<rest>.{0,300})")
_RECV_EXCEPT = re.compile(r"кроме\s+отход\w*\s*(?P<list>(?:[«\"“][^»\"”]{3,300}[»\"”][\s,и]*)+)", re.I)

_RECV_NAMED = re.compile(r"\bотход\w*\s+(?P<list>(?:[«\"“][^»\"”]{3,300}[»\"”][\s,и]*)+?)\s*"
                         r"переда(?:ются|ется|ют)\s+(?P<rest>.{0,300})", re.I)

_RECV_PLAIN = re.compile(r"\bотходы\s+(?P<what>[а-яё][а-яё ,-]{2,80}?)\s+переда(?:ются|ется)\s+"
                         r"(?P<rest>.{0,300})", re.I)


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _sentence(s: str) -> str:
    """Текст до конца предложения: точка, пробел и прописная буква
    («г. №00001/2019», «см. Приложение» в скобках конца не дают)."""
    return re.split(r"(?<!г)(?<!см)(?<!д)(?<!ул)\.\s+(?=[А-ЯЁ])", s, 1)[0]


def _stage_marks(pages: list[str]) -> list[list[tuple[int, str]]]:
    """По каждому листу: [(позиция в сплющенном тексте листа, стадия)] —
    заголовки таблиц отходов («Таблица N … отходов … при строительстве /
    эксплуатации», название может стоять на следующих 1–2 строках)."""
    out: list[list[tuple[int, str]]] = []
    for text in pages:
        marks: list[tuple[int, str]] = []
        flat = _flat(text)
        for m in re.finditer(r"таблиц[аы]\s*\d+(?:\.\d+)*\s*[-–—.:]?\s*(?P<t>[^.]{0,160})", flat, re.I):
            if re.search(r"отход", m.group("t"), re.I):
                st = _stage_of(m.group("t"))
                if st:
                    marks.append((m.start(), st))
        out.append(marks)
    return out


def _general_at(text: str, flat: str) -> list[re.Match]:
    """Абзацы общего получателя на листе (совпадения _RECV_GENERAL в
    сплющенном тексте flat): «Отходы» — подлежащее в начале предложения:
    перед ним начало листа, конец предложения, двоеточие, скобка или число
    (объект В: «Итого подлежит утилизации: 32351,84 / Отходы передаются
    …») либо «Отходы» начинает строку исходного текста листа (абзац после
    ячейки таблицы со словом). Совпадения в text и flat идут в одном порядке
    — flat лишь сжимает пробелы."""
    in_text = list(_RECV_GENERAL.finditer(text))
    out: list[re.Match] = []
    for n, m in enumerate(_RECV_GENERAL.finditer(flat)):
        before = flat[:m.start()].rstrip()
        ok = not before or not before[-1].isalpha()
        if not ok and n < len(in_text):
            line_head = text[:in_text[n].start()].rstrip(" \t\xa0")
            ok = not line_head or line_head.endswith("\n")
        if ok:
            out.append(m)
    return out


def _rows_named(name: str, rows: list[dict]) -> list[dict]:
    """Строки, чьё наименование однозначно совпало с названным в тексте:
    same_waste_name, иначе все основы названного (≥ 2, без «отход») есть в
    наименовании строки («бурового шлама» ↔ «Шламы буровые …»)."""
    hit = [r for r in rows if same_waste_name(name, r.get("name") or "")]
    if not hit:
        hit = [r for r in rows if _name_in_text(name, r.get("name") or "")]
    return hit


def extract_receivers(doc, rows: list[dict]) -> dict:
    """Получатели из абзацев после таблицы отходов (ПЛ-11, объект В л. 56–57)
    → receiver/license строк rows той же стадии:
      * «Отход «A» и «B» передаются на утилизацию ООО «…» (Лицензия от … №
        …)» и «Отходы <название> передаются ООО «…»» — получатель и лицензия
        строкам, чьё наименование совпало однозначно (_rows_named);
      * «Отходы передаются на полигон … ЗАО «Полигон-1» … ГРОРО № …, кроме
        отхода «A», «B»» — общий получатель остальным строкам стадии; номер
        ГРОРО — не лицензия: ключом groro (license не пишется). Общий —
        только абзац, подлежащее которого ровно «Отходы» в начале
        предложения (_general_at); «Твердые коммунальные отходы передаются
        на полигон ООО «…»», «Строительные отходы …» — получатель одного
        вида отходов: строке, чьё наименование совпало однозначно, иначе
        сомнение (ревью ЗП-1: ТКО-полигон доставался ртутным лампам и лому).
    Заполненные поля не перезаписываются; исключение, не найденное среди
    строк, — общий получатель не раздаётся никому (кому он не положен, не
    понять), сомнение. Стадия абзаца — по последнему заголовку таблицы
    отходов выше (на этом листе либо раньше); абзац без стадии (выше первой
    таблицы отходов) общего получателя не раздаёт — сомнение. Общая заметка
    (extract_receivers_note) остаётся как была.
    → {note, assigned: {fkko: receiver}, doubts: [str]}."""
    pages = list(getattr(doc, "pages", None) or []) or [getattr(doc, "text", "") or ""]
    res: dict = {"note": extract_receivers_note(doc), "assigned": {}, "doubts": []}
    if not rows:
        return res
    marks = _stage_marks(pages)
    carry = ""
    general: list[tuple[str, str, list[str], int]] = []

    named: list[tuple[str, str, str, str, int, str]] = []
    for pno, text in enumerate(pages, start=1):
        flat = _flat(text)

        def stage_at(pos: int) -> str:
            st = carry
            for p, s in marks[pno - 1]:
                if p <= pos:
                    st = s
            return st
        if re.search(r"переда(?:ются|ется)", flat, re.I):
            for m in _general_at(text or "", flat):
                chunk = flat[m.start():m.start() + 900]
                chunk = re.split(r"(?<=[»)])\s*\.\s+(?=[А-ЯЁ])", chunk, 1)[0]
                om = _ORG_RX.search(chunk)
                if not om:
                    continue
                gm = _GRORO_RX.search(chunk)
                em = _RECV_EXCEPT.search(chunk)
                exc = [_flat(q.group("n")) for q in _QUOTED.finditer(em.group("list"))] if em else []
                general.append((stage_at(m.start()), _org_name(om), gm.group("no") if gm else "", exc, pno))
            for m in _RECV_NAMED.finditer(flat):
                rest = _sentence(m.group("rest"))
                om = _ORG_RX.search(rest)
                if not om:
                    continue
                lic = _license_in(rest)
                for q in _QUOTED.finditer(m.group("list")):
                    named.append((stage_at(m.start()), _flat(q.group("n")), _org_name(om), lic, pno, ""))
            for m in _RECV_PLAIN.finditer(flat):
                rest = _sentence(m.group("rest"))
                om = _ORG_RX.search(rest[:40])
                if not om or re.search(r"полигон", rest[:om.start()], re.I):
                    continue
                named.append((stage_at(m.start()), _flat(m.group("what")), _org_name(om),
                              _license_in(rest), pno, ""))
            for m in _RECV_ADJ.finditer(flat):
                rest = _sentence(m.group("rest"))
                om = _ORG_RX.search(rest[:80])
                if not om:
                    continue
                gm = _GRORO_RX.search(rest)
                named.append((stage_at(m.start()), _flat(m.group("what") + "отходы"), _org_name(om),
                              _license_in(rest), pno, gm.group("no") if gm else ""))
        carry = (marks[pno - 1][-1][1] if marks[pno - 1] else carry)
    taken: set[int] = set()
    for stage, name, org, lic, pno, groro in named:
        cand = [r for r in rows if not stage or r.get("stage") == stage]
        hit = _rows_named(name, cand)
        if len(hit) != 1:
            res["doubts"].append(f"получатель {org} (лист {pno}) назван для «{name}», а строка таблицы отходов "
                                 + ("не найдена" if not hit else f"не одна ({len(hit)})")
                                 + " — получатель не записан, проверьте")
            continue
        r = hit[0]
        taken.add(id(r))
        if not r.get("receiver"):
            r["receiver"] = org
            r["receiver_src"] = f"текст ООС, лист {pno}"
            res["assigned"][r["fkko"]] = org
            if lic and not r.get("license"):
                r["license"] = lic
            if groro and not r.get("groro"):
                r["groro"] = groro
    for stage, org, groro, exc, pno in general:
        if not stage:


            res["doubts"].append(f"получатель {org} (лист {pno}) назван для всех отходов, но стадия абзаца не "
                                 "определена (нет заголовка таблицы отходов выше) — общий получатель не "
                                 "записан, проверьте")
            continue
        cand = [r for r in rows if r.get("stage") == stage]
        excluded: set[int] = set()
        lost = []
        for name in exc:
            hit = _rows_named(name, cand)
            if len(hit) == 1:
                excluded.add(id(hit[0]))
            else:
                lost.append(name)
        if lost:
            res["doubts"].append(f"получатель {org} (лист {pno}) назван для отходов стадии «{stage or '—'}» "
                                 f"кроме «{'», «'.join(lost)}», а такой строки таблицы отходов нет (или их "
                                 "несколько) — общий получатель не записан, проверьте")
            continue
        for r in cand:
            if id(r) in excluded or id(r) in taken or r.get("receiver"):
                continue
            r["receiver"] = org
            r["receiver_src"] = f"текст ООС, лист {pno}"
            if groro and not r.get("groro"):
                r["groro"] = groro
            res["assigned"][r["fkko"]] = org
    return res



def _waste_words(s: str) -> set[str]:
    """Слова наименования для сравнения: нижний регистр, ё→е, без знаков
    препинания (содержимое скобок остаётся — «(шлам)» значимо), без
    служебных слов; числа остаются («15»)."""
    s = str(s or "").lower().replace("ё", "е")
    s = re.sub(r"[^a-zа-я0-9\s]", " ", s)
    return {w for w in s.split()
            if (len(w) >= 3 or w.isdigit() or w in _LIMIT_WORDS) and w not in _FUNC_WORDS}


def same_waste_name(a: str, b: str) -> bool:
    """Одно наименование отхода в строгом смысле: все слова более короткого
    наименования входят в более длинное (не меньше 3 слов), а слова-
    отрицания и ограничители (_LIMIT_WORDS) — одни и те же у обоих.
    «Осадок (шлам) … менее 15%, обводненный» ⊇ «Осадок … менее 15%» — одно;
    «Отходы (мусор) от строительных и ремонтных работ» и «Отходы (остатки)
    песчано-гравийной смеси при строительных, ремонтных работах»
    (объекта А, табл. 48) — разные, хотя protocol_tables.names_match
    даёт им 75 % пересечения; «15 % и более» ≠ «менее 15 %»; «Отходы из
    жилищ несортированные (исключая крупногабаритные)» ≠ «Отходы из жилищ
    крупногабаритные» (ограничитель «исключая» только у одного)."""
    wa, wb = _waste_words(a), _waste_words(b)
    if len(wa) < 3 or len(wb) < 3:
        return False
    if (wa & _LIMIT_WORDS) != (wb & _LIMIT_WORDS):
        return False
    small, big = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    return small <= big


def _num(x) -> float | None:
    try:
        return float(str(x or "").replace(",", ".").replace(" ", "").replace("\xa0", ""))
    except ValueError:
        return None


def _same_amounts(a: dict, b: dict) -> bool:
    """Количества двух строк таблиц совпадают: сравниваются масса и объём,
    где они есть у обеих (хотя бы одна графа), и все сравнённые равны."""
    compared = False
    for k in ("mass_t", "volume_m3"):
        x, y = _num(a.get(k)), _num(b.get(k))
        if x is None or y is None:
            continue
        compared = True
        if abs(x - y) > 1e-6 * max(1.0, abs(x)):
            return False
    return compared


def _same_doc_name(a: str, b: str) -> bool:
    """Одно наименование по тексту документа (не каталожное): вложение слов
    (same_waste_name) либо равные наборы слов от двух слов («Мусор уличный»)."""
    wa, wb = _waste_words(a), _waste_words(b)
    return (len(wa) >= 2 and wa == wb) or same_waste_name(a, b)


def _doc_name_plausible(doc_name: str, catalog_name: str) -> bool:
    """Наименование из текста таблицы похоже на каталожное этого кода (не
    меньше половины слов каталожного): иначе текст до кода — не эта строка."""
    wd, wc = _waste_words(doc_name), _waste_words(catalog_name)
    return bool(wd) and bool(wc) and (same_waste_name(doc_name, catalog_name)
                                      or len(wd & wc) * 2 >= len(wc))


def _table_titles(pages: list[str]) -> list[dict]:
    """Заголовки таблиц документа [{no, title, page, line}]; название может
    стоять на 1–2 строках ниже номера («Таблица 7.4 / Количество отхода
    осадок механической очистки …»)."""
    out: list[dict] = []
    for pno, text in enumerate(pages, start=1):
        lines = (text or "").splitlines()
        for i, ln in enumerate(lines):
            m = _TABLE_NO.match(ln)
            if not m:
                continue
            title = " ".join([m.group("rest").strip()] + [x.strip() for x in lines[i + 1:i + 3]])
            out.append({"no": m.group("no"), "title": re.sub(r"\s+", " ", title).strip()[:200],
                        "page": pno, "line": i})
    return out


def _mention_name(lines: list[str], i: int, start: int, end: int, lo: int = 0) -> str:
    """ЭКО.DOC."""
    def letters(s: str) -> int:
        return len(re.findall(r"[а-яёa-z]{3,}", s, re.I))

    def cont(s: str) -> bool:
        return bool(re.match(r"^\s*[(«\"а-яёa-z]", s))

    def plain(s: str) -> bool:
        t = s.strip()
        return bool(t) and not _CODE_INLINE.search(t) and _cell_numbers(t) is None \
            and not _CLASS.match(t) and not _TABLE_NO.match(t)

    def above(first: str) -> list[str]:
        parts = [first] if first else []
        k = i - 1
        while k >= 0 and k >= i - 3 and plain(lines[k]) and (not parts or cont(parts[0])):
            parts.insert(0, lines[k].strip())
            k -= 1
        return parts

    raw_before = lines[i][lo:start]
    before = _CODE_LABEL_TAIL.sub("", raw_before).strip(" \t-–—:;,(«")
    after = re.sub(r"^\s*[/)\]»]?\s*[-–—:;,.]?\s*", "", lines[i][end:]).strip()
    after = re.split(r"\s/\s|/\s*Код|\s{2,}\d|[;]", after, 1)[0].strip()
    if letters(before) >= 1:
        parts = above(before)
    elif letters(after) >= 1:
        parts = [after]
        k = i + 1
        while k < len(lines) and k <= i + 2 and plain(lines[k]) and cont(lines[k]):
            parts.append(lines[k].strip())
            k += 1
    elif re.search(r"код", raw_before, re.I):
        parts = above("")
    else:
        parts = []
        if i + 1 < len(lines) and plain(lines[i + 1]) and letters(lines[i + 1]) >= 2 \
                and lo == 0 and not raw_before.strip():
            parts = [lines[i + 1].strip()]
        if not parts:
            parts = above("")

    joined = re.sub(r"[•▪●]\s*", "", " ".join(parts))
    return re.sub(r"\s+", " ", joined).strip(" ,;:-–—/«»\"")[:200]


def code_mentions(doc, rows: list[dict] | None = None) -> list[dict]:
    """Все упоминания кодов ФККО в документе → [{fkko, name, catalog_name,
    page, line, kind, table, stage, quote}]: kind «таблица» — строка
    разобранной таблицы отходов (из rows), «текст» — код в тексте раздела,
    в перечне, в заголовке расчёта. Ряды цифр, которых нет в каталоге ФККО
    (телефоны, номера документов), не берутся."""
    from ecodoc.core import fkko
    pages = list(getattr(doc, "pages", None) or []) or [getattr(doc, "text", "") or ""]
    rows = extract(doc) if rows is None else rows
    out: list[dict] = []
    row_keys: set = set()
    for r in rows:
        row_keys.add((r.get("page"), r["fkko"]))
        out.append({"fkko": r["fkko"], "name": r.get("name", ""), "catalog_name": r.get("name", ""),
                    "doc_name": r.get("doc_name") or "",
                    "mass_t": r.get("mass_t") or "", "volume_m3": r.get("volume_m3") or "",
                    "page": r.get("page") or 0, "line": -1, "kind": "таблица",
                    "table": r.get("table") or "", "stage": r.get("stage") or "", "quote": ""})
    cache: dict = {}
    for pno, text in enumerate(pages, start=1):
        if not text:
            continue
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            lo = 0
            for m in _CODE_INLINE.finditer(ln):
                code = re.sub(r"\D", "", m.group("code"))
                if _CODE.match(ln) and (pno, code) in row_keys:
                    continue
                chk = cache.get(code)
                if chk is None:
                    chk = cache[code] = fkko.check(code)
                if not chk.ok:
                    continue
                out.append({"fkko": code, "name": _mention_name(lines, i, m.start(), m.end(), lo),
                            "catalog_name": chk.name or "", "doc_name": "", "mass_t": "", "volume_m3": "",
                            "page": pno, "line": i, "kind": "текст",
                            "table": "", "stage": "", "quote": re.sub(r"\s+", " ", ln).strip()[:160]})
                lo = m.end()
    return out


def _amounts_under(t: dict, pages: list[str], row: dict) -> bool:
    """Под заголовком таблицы (до 12 строк) стоят и масса, и объём строки
    (табл. 7.4 объекта Б: 1,703 т / 1,419 м³ — те же, что в табл. 7.5)."""
    want = [_num(row.get("mass_t")), _num(row.get("volume_m3"))]
    if any(x is None for x in want):
        return False
    lines = (pages[t["page"] - 1] if 1 <= t["page"] <= len(pages) else "").splitlines()
    nums: list[float] = []
    for ln in lines[t["line"] + 1:t["line"] + 14]:
        for c in _cell_numbers(ln) or []:
            v = _num(c)
            if v is not None:
                nums.append(v)
    return all(any(abs(v - w) <= 1e-6 * max(1.0, abs(w)) for v in nums) for w in want)


def _near_table(m: dict, titles: list[dict], row: dict, pages: list[str]) -> dict | None:
    """Ближайшая ниже по тексту таблица (тот же или следующий лист, не дальше
    6 заголовков), в названии которой то же наименование либо под названием
    те же количества, что у строки: расчёт к ней и есть место упоминания
    («расчёт к табл. 7.4»). Без такой таблицы вложение каталожных имён
    двух кодов — не подтверждение, что речь об одном отходе."""
    cand = [t for t in titles if (t["page"] == m["page"] and t["line"] > m["line"])
            or t["page"] == m["page"] + 1]
    for t in cand[:6]:
        if same_waste_name(t["title"], row["name"]) \
                or (m.get("name") and same_waste_name(t["title"], m["name"])) \
                or _amounts_under(t, pages, row):
            return t
    return None


def _amounts_near(m: dict, pages: list[str], row: dict) -> int:
    """Лист, на котором после упоминания кода (остаток его листа и следующий
    лист) напечатаны и масса, и объём строки таблицы — результат расчёта
    отхода под упоминанием («1,703 т / 1,419 м³» в табл. 7.4 на л. 61 под
    расчётом с л. 60), в любой строке, не только под заголовком таблицы:
    документ сам называет один отход с одними количествами под двумя кодами
    (ЗА-23 — общий признак «тот же отход», не завязанный на структуру
    объекта Б «расчёт → таблица к нему»). Количеством считается только
    число с дробной частью и не нуль: целые («9 х22 дн.= 264 рабочих дня»
    на л. 61 объекта Б, год, номер листа) и «0,000» в итогах встречаются
    всюду и совпадают случайно; каждая графа — своя ячейка (у строки с
    равными массой и объёмом должны быть напечатаны оба числа). Одно число
    из двух признака не даёт. 0 — количеств рядом нет."""
    want = [_num(row.get("mass_t")), _num(row.get("volume_m3"))]
    if any(x is None or x <= 0 for x in want) or not (1 <= m["page"] <= len(pages)):
        return 0
    found = [0, 0]
    for pno in (m["page"], m["page"] + 1):
        if pno > len(pages):
            break
        lines = (pages[pno - 1] or "").splitlines()
        for ln in lines[m["line"] + 1 if pno == m["page"] else 0:]:
            for c in _CELL.finditer(ln):
                s = c.group(0)
                if not re.search(r"[.,]\d", s):
                    continue
                v = _num(re.sub(r"\s", "", s))
                if v is None:
                    continue
                for k, w in enumerate(want):
                    if not found[k] and abs(v - w) <= 1e-6 * max(1.0, abs(w)):
                        found[k] = pno
                        break
        if all(found):
            return max(found)
    return 0


def _code_ref(code: str, page: int, kind: str, table: str, stage: str, quote: str,
              near: dict | None, amounts_page: int = 0) -> dict:
    if kind == "таблица":
        where = f"табл. {table}, л. {page}" if table else f"таблица отходов ({stage or 'стадия не определена'}), л. {page}"
    else:
        where = f"текст, л. {page}"
        if near:
            where += f"; расчёт к табл. {near['no']}" + (f" (л. {near['page']})" if near["page"] != page else "")
        elif amounts_page:
            where += f"; количества строки ниже (л. {amounts_page})"
    return {"fkko": code, "page": int(page or 0), "kind": kind,
            "table": table or (near["no"] if near else ""), "where": where, "quote": quote}


def code_conflicts(doc, rows: list[dict] | None = None) -> list[dict]:
    """ЭКО.DOC."""
    pages = list(getattr(doc, "pages", None) or []) or [getattr(doc, "text", "") or ""]
    rows = extract(doc) if rows is None else rows
    if not rows:
        return []
    ments = code_mentions(doc, rows)
    titles = _table_titles(pages)
    row_codes = {r["fkko"] for r in rows}
    out: list[dict] = []
    seen: set = set()
    for r in rows:
        for m in ments:
            if m["fkko"] == r["fkko"] or m["fkko"][:5] != r["fkko"][:5]:
                continue
            near, amounts_page = None, 0
            if m["kind"] == "таблица":
                if m["stage"] == (r.get("stage") or "") and m["table"] == (r.get("table") or ""):
                    continue
                dn_r, dn_m = r.get("doc_name") or "", m.get("doc_name") or ""
                if not (dn_r and dn_m and _same_doc_name(dn_r, dn_m) and _same_amounts(r, m)):
                    continue
            else:
                text_pair = bool(m["name"]) \
                    and (same_waste_name(r["name"], m["name"])
                         or same_waste_name(r.get("doc_name") or "", m["name"])) \
                    and not (m["catalog_name"] and same_waste_name(m["catalog_name"], m["name"]))
                catalog_pair = bool(m["catalog_name"]) and same_waste_name(r["name"], m["catalog_name"])
                if not (text_pair or catalog_pair):
                    continue
                near = _near_table(m, titles, r, pages)
                if not text_pair:




                    if m["fkko"] in row_codes:
                        continue
                    if near is None:
                        amounts_page = _amounts_near(m, pages, r)
                        if not amounts_page:
                            continue
            key = frozenset((r["fkko"], m["fkko"]))
            if key in seen:
                continue
            seen.add(key)
            codes = [_code_ref(r["fkko"], r.get("page") or 0, "таблица", r.get("table") or "",
                               r.get("stage") or "", "", None),
                     _code_ref(m["fkko"], m["page"], m["kind"], m["table"], m["stage"], m["quote"],
                               near, amounts_page)]
            codes.sort(key=lambda c: (c["page"], c["kind"] != "текст"))
            out.append({"name": r["name"], "stage": r.get("stage") or "", "row_fkko": r["fkko"],
                        "codes": codes, "pages": sorted({c["page"] for c in codes})})
    out.sort(key=lambda c: (c["pages"][0] if c["pages"] else 0, c["row_fkko"]))
    return out


def conflict_text(c: dict) -> str:
    """ЭКО.DOC."""
    from ecodoc.core import fkko
    parts = " и ".join(f"{fkko.fmt(x['fkko'])} ({x['where']})" for x in c.get("codes") or [])
    name = str(c.get("name") or "")
    if len(name) > 80:
        name = name[:80].rsplit(" ", 1)[0] + "…"
    return (f"в ООС разные коды одного отхода: {parts} — «{name}»; "
            "выберите код (расхождение показано, программа код сама не выбирает)")


def site_binding_notes(site: dict) -> list[tuple[str, str]]:
    """(что, почему) по отходам места накопления, которые программа привязала
    не по перечню в описании места: по тексту расчёта отхода и/или к
    строке, у которой в ООС разные коды (К8). Показать, не решать (В-006
    п. 3): в базу идёт код строки таблицы, пользователь подтверждает."""
    from ecodoc.core import fkko
    out: list[tuple[str, str]] = []
    for b in site.get("wastes_bound") or []:
        if not isinstance(b, dict) or not b.get("fkko"):
            continue
        how, conflict = str(b.get("how") or ""), str(b.get("conflict") or "")
        if not (how.startswith("по тексту расчёта") or conflict):
            continue
        value = f"{fkko.fmt(b['fkko'])} {str(b.get('name') or '')[:60]}".strip()
        reason = ("отход в описании места не назван — взят " if how.startswith("по тексту расчёта")
                  else "отход взят ") + how
        if conflict:
            reason += f"; у отхода в ООС разные коды: {conflict} — в базу взят код таблицы"
        out.append((value, reason + "; подтвердите"))
    return out


def site_binding_doubts(sites: list[dict]) -> list[str]:
    """ЭКО.DOC."""
    out: list[str] = []
    for s in sites:
        head = f"МВНО № {s.get('number') or '—'}" + (f" ({s['kind']})" if s.get("kind") else "")
        out += [f"{head}: {v} — {r}" for v, r in site_binding_notes(s)]
    return out


def code_conflict_doubts(doc, rows: list[dict] | None = None) -> list[str]:
    """Строки сомнений К8 для отчёта приёма: по одной на конфликт кодов плюс
    места накопления, чей отход взят по тексту расчёта или привязан к
    строке с конфликтом кодов (инвариант «принято + отклонено + сомнения =
    пришло»: второй код отхода в ООС и выбор кода для МВНО не молчат)."""
    rows = extract(doc) if rows is None else rows
    out = [conflict_text(c) for c in code_conflicts(doc, rows)]
    if rows:
        out += site_binding_doubts(extract_accumulation_sites(doc, rows))
    return out


def is_project_doc(doc) -> bool:
    """Похож ли документ на ООС/ПНООЛР/инвентаризацию (по имени и тексту)."""
    name = str(getattr(doc, "path", "") or "").lower().replace("ё", "е")
    head = (getattr(doc, "text", "") or "")[:6000].lower()
    return bool(re.search(r"оос|пмоос|пноолр|инвентаризац|мероприятий по охране окружающей", name)
                or re.search(r"перечень мероприятий по охране окружающей среды|"
                             r"проект нормативов образования отходов|"
                             r"оценка воздействия на окружающую среду", head))
