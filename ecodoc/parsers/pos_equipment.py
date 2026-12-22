"""Ведомость техники и срок строительства из ПОС — детерминированно, по тексту
(этап 1 обучения по эталонам, П10; ревизия 28.10.2026, волна 2, К3/К4/В-006 п. 5
«режим по вводу»: реестр техники из ПОС п. 11.1 + график работы вводом).

Что берётся (ничего не выдумывается, значения — только из документа):
  * таблица «Потребность в основных строительных машинах, механизмах и
    транспортных средствах» (объект А, ПОС п. 11.1, л. 41–42: графы
    область применения | наименование | марка | краткая техническая
    характеристика | кол-во — 22 позиции; объект В, ПОС п. 11.6,
    л. 65–66: графы область применения | наименование (марка в той же графе)
    | характеристика | кол-во | по годам — 33 позиции) → extra.machinery
    [{stage (область применения = «этап работ» ведомости эколога), name,
    brand/model, spec, power, count, counts_extra (по годам), category,
    engine, emits, izav, page, src}];
  * продолжительность строительства из решения ПОС («Примем продолжительность
    строительства равной 9,0 мес.», л. 81; «продолжительность работ … в ПОС
    принимается равной 22 месяца, в том числе подготовительный период 3
    месяца») и из ТЭП («Общая продолжительность строительства … мес. 9,0») →
    extra.construction {months, prep_months, quote, page, src}. Нормативы
    аналога («здание школы … с нормативной продолжительностью 14 мес») не
    берутся — только принятое решение.
График работы (месяцы, дней в месяц, часов в сутки) в текстовой части ПОС не
приводится (календарный план — чертёж без текстового слоя) — поля остаются
пустыми, их просит gaps() генераторов (режим «по вводу», В-009).

Выводимые поля с указанием основания (basis — в отчёте приёма, пользователь
может поправить):
  * category — «строительная техника» / «автотехника» / «оборудование» по
    наименованию машины (те же слова считает air_inventory_docx: «строит»,
    «авто», «оборуд»);
  * engine — «ДВС» (самоходная машина / автотехника, слова «бензиновым
    двигателем», «дизель») или «электро» — только при прямом свидетельстве:
    напряжение (220/380 В), мощность в кВА, слово «электр…» либо тип
    оборудования с заведомо электрическим приводом (башенный кран, станция
    прогрева, станок, вибратор/виброрейка, сварочный аппарат, трансформатор,
    подъёмник). Голое «кВт» у ручного/навесного оборудования (трамбовка,
    компрессор, бетононасос, установка мойки колёс) приводом не считается —
    так пишут и мощность бензинового двигателя (ревью волны B: «Трамбовка
    ручного типа TSS HCD70, Р = 2,2 кВт» печаталась в чистовике как «не
    является источником»); не определить — engine «» и emits не выставляется
    (пусто — не факт), сомнение ⚠ «укажите привод» в отчёте приёма;
  * emits — источник выбросов (три состояния, как тип ИЗАВ: True / False /
    None — ключа нет), правило emits_rule (ПЛ-22, P4-8а): привод — факт о
    приводе, а выброс зависит и от процесса. Сварочное оборудование —
    источник при любом приводе (сварочный аэрозоль; эталон объекта А:
    сварочный аппарат в табл. 2.1 источников и ИЗА «сварочные работы», а
    раньше «Сварочный аппарат инверторного типа Wert SWI 190» по электроприводу
    печатался «не являющимся источником»); ДВС — источник; окрасочное /
    малярное / битумное оборудование, резка металла без ДВС — не определено
    (сомнение ⚠ «укажите, даёт ли оборудование выброс»: «Штукатурно-малярной
    станции СО-154А» в эталоне нет ни в одном перечне); электропривод — не
    источник; привод не определён — не определено. Основание — emits_basis;
    emits, не равный значению своего основания (у сомнения парсер emits не
    пишет — там любой emits ручной), без основания и не выведенный из привода
    прежним парсером, с основанием EMITS_USER_BASIS — ручной (parser_emits);
  * izav_suggested — ПРЕДЛОЖЕНИЕ привязки к ИЗАВ стадии «строительство» из
    базы по наименованию источника («Строительная техника» → стройтехника,
    «Работа автотехники» → автотехника, «Сварочный пост» → сварочное
    оборудование); только когда подходящий источник ровно один; с
    основанием izav_basis «подтвердите». Поле izav (его читают
    air_inventory.rows_machinery_izav, machinery_hours — таблица
    «Распределение машин и механизмов по источникам выбросов» чистовика)
    остаётся пустым до подтверждения пользователем (GUI/JSON) — ревью волны
    B: предложение печаталось как подтверждённая привязка при расходящихся
    перечнях ООС и ПОС.

Стадия площадки: ведомость и срок — техника и срок СТРОЙКИ; у действующего
объекта (sanitize_sources.site_stage «эксплуатация», либо объект на учёте /
учётные источники без признаков стройки — ПОС реконструкции у завода,
котельной) merge_into ничего не записывает: ⚠ в отчёте приёма с просьбой
сменить стадию площадки (extra.site_stage = «строительство» / «все»), счётчики
0 — иначе программа ПЭК и инвентаризация действующего предприятия печатали
ведомость стройтехники (ревью волны B). Записи помечены site_stage =
«строительство» (читатели могут фильтровать по стадии).

Повторный приём того же ПОС: значения, выведенные парсером (engine с
engine_basis, emits, равный значению своего основания или выведенный прежним
парсером из привода, izav_suggested), обновляются; введённые пользователем
(график, izav, engine без engine_basis, ручной emits — с пометкой
EMITS_USER_BASIS, строки без src) сохраняются.

Отчёт приёма: каждая строка таблицы — принята (✓) или отклонена (✖ с причиной),
плюс сомнения (⚠); инвариант «принято + отклонено = строк таблицы».
"""
from __future__ import annotations

import re

# ── распознавание документа ──────────────────────────────────────────────
_POS_NAME_RX = re.compile(r"(?<![а-яa-z])пос(?![а-яa-z])|организации\s+строительства", re.I)
_POS_TEXT_RX = re.compile(r"проект\w*\s+организации\s+строительства", re.I)
# заголовок ведомости: «Потребность в основных строительных машинах, механизмах
# и транспортных средствах» (п. 11.1 / 11.6), «Ведомость потребности в …»
_TITLE_RX = re.compile(r"потребност\w*\s+в\s+(?:основных\s+)?(?:строительных\s+)?машин", re.I)
# последняя графа шапки
_COUNT_HEAD_RX = re.compile(r"^\s*(?:кол-?\s?во|кол\.|количество|колич\.?)[\s,.]*(?:ед\.?|шт\.?)?\s*$", re.I)
_HEAD_WORDS_RX = re.compile(r"область|применени|наименовани|марка|тип|краткая|техническ|характеристик|"
                            r"кол-?\s?во|количество|по\s+годам|примечани|назначени", re.I)
# хвост шапки: «По годам», нумерация граф «1 2 3», «ед.», «шт.»
_HEAD_TAIL_RX = re.compile(r"^\s*(?:по\s+годам|\d{1,2}|ед\.?|шт\.?|всего|год\w*|\d-?\s*й\s+год)\s*$", re.I)
# рамка листа (штамп): «Подп. и дата», «Взам. Инв. №», «Инв. № подл.», номер
# листа, шифр «N-ПОС.ТЧ» / «N/АБ-22-ПОС.ПЗ», «Изм. Кол.уч Лист № док.»
_FRAME_RX = re.compile(
    r"^\s*(?:изм\.?\b.*|кол\.?\s*уч\.?.*|лист(?:ов)?\b.*|№\s*док\.?.*|подп(?:ись|\.)(?:\s*и\s*дата)?|"
    r"дата|стадия|разработал|проверил|н\.?\s*контроль|гап|п|инв\.?\s*№?\s*подл\.?|"
    r"взам\.?\s*(?:инв\.?\s*)?№?\s*(?:подл\.?)?|\d{1,3}|[\w/.\- ]*ПОС[\w.\-]*)\s*$", re.I)
# конец таблицы: обозначения, примечания, следующий пункт «11.2. …», текст
_END_RX = re.compile(r"^\s*(?:обозначени|примечани|номенклатур|условн\w+\s+обозначен|\*\s*|"
                     r"указанн\w+\s+машин|\d{1,2}\.\d{1,2}(?:\.\d{1,2})?\.?\s+[А-ЯЁ])", re.I)
_COUNT_RX = re.compile(r"^\s*(\d{1,3})\s*$")
_EXTRA_COUNT_RX = re.compile(r"^\s*(?:\d{1,3}|[-–—])\s*$")
_MAX_CELL_LEN = 90                      # ячейка длиннее — это абзац текста, не таблица
_MAX_PAGES = 6

# «техническая» строка: «=», «:», число с единицей («8,4 тн», «380 В», «58м3»)
_UNIT_MULTI = (r"тн|кг|м3|м³|м2|м²|мм|см|км|квт|ква|вт|гц|бар|мпа|кпа|па|мин|час|сек|об/мин|мин-1|"
               r"куб\.?\s*м|т/час|т/ч|м3/ч|м3/час|м3/мин|м/с|м/ч|л/с|л/мин|шт|тонн|%|°c|°с")
_TECH_RX = re.compile(r"[=:]|\d\s*(?:" + _UNIT_MULTI + r")(?![а-яa-z])|\d\s+(?:т|г|м|л|в|а|ч|с)(?![а-яa-z\d])",
                      re.I)
# «марочная» строка: цифра, латиница, кавычки или слово ПРОПИСНЫМИ (ДУГА, ВИХРЬ, ЗИЛ)
_BRANDISH_RX = re.compile(r"\d|[A-Za-z]|[«\"“]|(?<![А-ЯЁа-яё])[А-ЯЁ]{2,}(?![а-яё])")
_LOWER_WORD_RX = re.compile(r"[А-ЯЁ]?[а-яё]+")
_CAP_WORD_RX = re.compile(r"^[А-ЯЁ][а-яё]")
_POWER_RX = re.compile(r"(\d+(?:[.,]\d+)?)\s*(кВ[тА])(?![а-яa-z])|(?:мощност\w*)[^\d\n]{0,12}(кВ[тА])[:\s]*(\d+(?:[.,]\d+)?)",
                       re.I)

# ── продолжительность строительства ──────────────────────────────────────
_DUR_A = re.compile(r"(?:примем|принима\w+|принят\w+)[^.;]{0,120}?продолжительност\w*[^.;]{0,80}?"
                    r"равн\w+\s*(\d+(?:[.,]\d+)?)\s*мес", re.I)
_DUR_B = re.compile(r"продолжительност\w*[^.;]{0,100}?(?:примем|принима\w+|принят\w+)[^.;]{0,60}?"
                    r"равн\w+\s*(\d+(?:[.,]\d+)?)\s*мес", re.I)
_DUR_TEP = re.compile(r"общая\s+продолжительность\s+строительства.{0,160}?мес\.?\s*(\d+(?:[.,]\d+)?)"
                      r"(?![.,]?\s*[А-ЯЁа-яё])", re.I | re.S)      # не «мес. 2. Здания» из таблицы аналога
_PREP_RX = re.compile(r"подготовительн\w+\s+период\w*\s*[–—:-]?\s*(?:составля\w+\s*)?(\d+(?:[.,]\d+)?)\s*мес",
                      re.I)

# ── категория / двигатель ─────────────────────────────────────────────────
_AUTO_RX = re.compile(r"^авто(?!матич)|самосвал|тягач|поливомоечн|бетоносмесител|мусоровоз|ассенизатор|"
                      r"прицеп|фургон|грузовик|автомобил|автовышк|автогидроподъ|бортов\w+\s+автомобил", re.I)
_BUILD_RX = re.compile(r"экскаватор|погрузчик|бульдозер|каток|асфальтоукладч|кран\b|кран-|башенн|бетононасос|"
                       r"буров|трактор|грейдер|скрепер|копер|сваебойн|сваевдавлив|гнб|дорожн|планировщ", re.I)
# самоходная машина (ДВС по типу): бетононасос и «машина» вообще сюда не
# входят — стационарный бетононасос (SoilMec Р6.80) бывает и электрическим,
# привод из текста не виден (ревью волны B)
_SELF_PROPELLED_RX = re.compile(r"экскаватор|погрузчик|бульдозер|каток|асфальтоукладч|автокран|автосамосвал|"
                                r"автопоезд|автобетон|поливомоечн|грузовик|тягач|трактор|грейдер|"
                                r"скрепер|буров|мусоровоз|ассенизатор|автомобил|автовышк|самосвал|"
                                r"кран-манипулятор|автогидроподъ", re.I)
_FUEL_RX = re.compile(r"бензин|дизел|двс|солярк", re.I)
# типы оборудования с заведомо электрическим приводом
_ELECTRIC_NAME_RX = re.compile(r"электр|башенн\w+\s+кран|станци\w+\s+прогрев|штукатурн|станок|вибратор|виброрейк|"
                               r"трансформатор|сварочн\w+\s+аппарат|подъемник|подъёмник|тельфер|лебедк", re.I)
# прямое свидетельство электропривода в характеристике: напряжение, кВА,
# «электр…»; голое «кВт» — нет (мощность бензинового двигателя пишут так же)
_ELECTRIC_SPEC_RX = re.compile(r"ква(?![а-яa-z])|напряжени|(?<!\d)(?:380|220)\s*в(?![а-яa-z])|электр", re.I)
# источник выбросов по процессу, а не по приводу (ПЛ-22, P4-8а): сварка даёт
# сварочный аэрозоль и на электроприводе (эталон объекта А: сварочный аппарат
# — в табл. 2.1 источников, ИЗА «сварочные работы»)
_EMITS_WELD_RX = re.compile(r"свароч|сварк", re.I)
EMITS_WELD_BASIS = ("сварка — источник сварочного аэрозоля при любом приводе (эталон: "
                    "табл. 2.1 и ИЗА «сварочные работы»)")
# процесс может давать выброс и без ДВС — утверждать «не источник» нельзя
_EMITS_DOUBT_RX = re.compile(r"окрас|маляр|краскопульт|битум|резк\w*\s+металл", re.I)
EMITS_DOUBT_BASIS = ("окрасочные / малярные / битумные работы, резка металла — укажите, даёт ли "
                     "оборудование выброс")
EMITS_DVS_BASIS = "привод ДВС — источник выбросов"
EMITS_ELECTRIC_BASIS = "электропривод — не источник выбросов"
# признак задан пользователем: повторный приём ПОС и отчёт его не пересчитывают
# (ревью ЗП-1 B3: ручной emits у записи с основанием парсера терялся)
EMITS_USER_BASIS = "указано пользователем — повторный приём ПОС не пересчитывает"
# какое значение emits парсер пишет при каждом своём основании; при сомнении
# (EMITS_DOUBT_BASIS) признак не пишется вовсе — любой emits там ручной
_BASIS_EMITS = {EMITS_WELD_BASIS: True, EMITS_DVS_BASIS: True,
                EMITS_ELECTRIC_BASIS: False, EMITS_DOUBT_BASIS: None}
_IZAV_RULES = (
    # категория/признак техники → признак наименования ИЗАВ стадии «строительство»
    ("строительная техника", re.compile(r"строительн\w*\s+техник|дорожн\w*\s+техник|стройтехник", re.I)),
    ("автотехника", re.compile(r"автотехник|автотранспорт|автомобил", re.I)),
    ("сварка", re.compile(r"сварочн|сварк", re.I)),
)


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def is_pos_doc(doc) -> bool:
    """Проект организации строительства: по имени файла (ПОС) или по
    заголовку текста; ООС/ПНООЛР/НДВ сюда не попадают."""
    name = str(getattr(getattr(doc, "path", None), "name", "") or "")
    try:
        from ecodoc.intake import classify
        kind = classify.classify(doc).kind
    except Exception:
        kind = ""
    if kind == "pos":
        return True
    if kind and kind != "other":
        return False
    head = (getattr(doc, "text", "") or "")[:6000]
    return bool(_POS_NAME_RX.search(name) or _POS_TEXT_RX.search(head))


# ── таблица техники ──────────────────────────────────────────────────────

def _is_tech(line: str) -> bool:
    return bool(_TECH_RX.search(line))


def _brandish(line: str) -> bool:
    return bool(_BRANDISH_RX.search(line)) and not _is_tech(line)


def _lower_words(line: str) -> int:
    """Сколько в строке обычных слов (с строчными буквами)."""
    return sum(1 for w in re.findall(r"[А-ЯЁа-яё]+", line) if re.search(r"[а-яё]", w))


def _split_name_brand(line: str) -> tuple[str, str]:
    """«Виброкаток ДУ-85» → («Виброкаток», «ДУ-85»); «Подъемник типа ПМГ-» →
    («Подъемник типа», «ПМГ-»); «Terex CBR 40H-R» → («», «Terex CBR 40H-R»);
    «А 42» → («», «А 42») — марка начинается с первого слова без строчных
    букв либо с цифрой/латиницей/кавычкой."""
    toks = line.split()
    for i, t in enumerate(toks):
        if not re.search(r"[а-яё]", t) or _BRANDISH_RX.search(t):
            return " ".join(toks[:i]), " ".join(toks[i:])
    return line, ""


def _join(prev: str, line: str) -> str:
    if not prev:
        return line
    if prev.endswith("-"):
        return prev + line
    return prev + " " + line


def _clean_brand(brand: str) -> str:
    return _flat(brand).strip(" ,;«»\"“”").replace("« ", "«").replace(" »", "»")


class _Row:
    __slots__ = ("cells", "brand", "spec", "count", "extra", "page", "first_line", "brand_seen", "done")

    def __init__(self, page: int):
        self.cells: list[str] = []
        self.brand = ""
        self.spec: list[str] = []
        self.count = None
        self.extra: list[str] = []
        self.page = page
        self.first_line = ""
        self.brand_seen = False
        self.done = False

    def add_cell_line(self, line: str) -> None:
        if not self.cells:
            self.cells.append(line)
        elif (not _CAP_WORD_RX.match(line) or self.cells[-1].endswith(("-", ","))
              or line.startswith("(")):
            self.cells[-1] = _join(self.cells[-1], line)
        else:
            self.cells.append(line)

    def add_brand_line(self, line: str) -> None:
        if self.brand and (self.brand.endswith("-") or self.brand.endswith("/")):
            self.brand += line
        else:
            self.brand = _join(self.brand, line)
        self.brand_seen = True


def _table_lines(pages: list[str], start_page: int) -> list[tuple[int, str]]:
    """Строки таблицы с номерами листов: с заголовка ведомости до конца
    таблицы (обозначения/примечания/следующий пункт), рамка листа и
    повторная шапка на продолжениях сняты."""
    out: list[tuple[int, str]] = []
    first = True
    for pno in range(start_page, min(len(pages), start_page + _MAX_PAGES - 1) + 1):
        lines = [ln.rstrip() for ln in (pages[pno - 1] or "").splitlines()]
        i = 0
        if first:
            # заголовок ведомости → шапка (до графы «Кол-во») → хвост шапки
            while i < len(lines) and not _TITLE_RX.search(lines[i]):
                i += 1
            j = i
            while j < len(lines) and j < i + 25 and not _COUNT_HEAD_RX.match(lines[j]):
                j += 1
            if j >= len(lines) or j >= i + 25:
                return []                        # шапка с графой «Кол-во» не найдена
            i = j + 1
            first = False
        else:
            # продолжение: рамка листа, потом (если есть) повтор шапки
            while i < len(lines) and (not lines[i].strip() or _FRAME_RX.match(lines[i])):
                i += 1
            k = i
            seen_head = False
            while k < len(lines) and k < i + 14 and (not lines[k].strip() or _HEAD_WORDS_RX.search(lines[k])):
                if _COUNT_HEAD_RX.match(lines[k]):
                    seen_head = True
                    k += 1
                    break
                k += 1
            if seen_head:
                i = k
        while i < len(lines) and (not lines[i].strip() or _HEAD_TAIL_RX.match(lines[i])):
            i += 1
        ended = False
        for ln in lines[i:]:
            s = ln.strip()
            if not s:
                continue
            if _END_RX.match(s) or len(s) > _MAX_CELL_LEN + 40:
                ended = True
                break
            out.append((pno, s))
        if ended:
            break
    return out


def _parse_rows(tlines: list[tuple[int, str]]) -> tuple[list[dict], list[dict]]:
    """Строки таблицы → (принятые, отклонённые). Каждая строка текста попадает
    ровно в одну строку таблицы."""
    rows: list[_Row] = []
    cur: _Row | None = None
    after_count: _Row | None = None            # строка, у которой уже есть кол-во
    for pno, s in tlines:
        if after_count is not None:
            # хвост строки после графы «Кол-во»: количество по годам («1», «-»)
            # и характеристики, вёрстка которых ниже числа («Vковша экскаватора
            # =», «ДхШ = 4,4 х 1,4 м.» после переноса листа)
            if _EXTRA_COUNT_RX.match(s):
                after_count.extra.append(s)
                continue
            if _is_tech(s):
                after_count.spec.append(s)
                continue
            after_count = None
        if cur is None:
            if _FRAME_RX.match(s) and not _brandish(s):
                continue
            cur = _Row(pno)
            cur.first_line = s
        m = _COUNT_RX.match(s)
        if m and not (cur.brand_seen and cur.brand.endswith("-") and not cur.spec):
            if not cur.cells and not cur.brand and not cur.spec:
                continue                        # одиночное число до строки — номер листа
            cur.count = int(m.group(1))
            cur.done = True
            rows.append(cur)                    # без наименования — отклонится с причиной
            after_count = cur
            cur = None
            continue
        if cur.brand_seen or cur.spec:
            # продолжение марки: «КМП-» + «400/100Р», «Volvo» + «FM-Truck» +
            # «6x2», «АБС-6ДА» + «Камаз 53229»; «Емкость цистерны - 6» (два
            # обычных слова) и «Напряжение 380 В» (единица) — характеристика
            if cur.brand_seen and not cur.spec and (cur.brand.endswith(("-", "/"))
                                                   or (_brandish(s) and _lower_words(s) <= 1)):
                cur.add_brand_line(s)
            else:
                cur.spec.append(s)
            continue
        if _is_tech(s):
            cur.spec.append(s)
            continue
        if _brandish(s):
            pre, code = _split_name_brand(s)
            if not code:
                cur.add_cell_line(s)
                continue
            # «базе ЗИЛ КО-806» / «бетона КТПТО-45» — хвост наименования + марка;
            # «Виброкаток ДУ-85» без отдельной графы «Марка» — наименование +
            # марка; при уже названной машине («Насос» / «Гном 10-10») вся
            # строка — марка
            if pre and (not _CAP_WORD_RX.match(pre) or len(cur.cells) < 2):
                cur.add_cell_line(pre)
                cur.brand = code
                cur.brand_seen = True
            else:
                cur.add_brand_line(s)
            continue
        if len(s) > _MAX_CELL_LEN:
            break
        cur.add_cell_line(s)
    if cur is not None and (cur.cells or cur.brand or cur.spec):
        rows.append(cur)                        # недочитанная строка — в отклонённые
    accepted, rejected = [], []
    for r in rows:
        cells = [_flat(c) for c in r.cells if _flat(c)]
        name = cells[-1] if cells else ""
        stage = " ".join(cells[:-1]) if len(cells) > 1 else ""
        rec = {"stage": stage, "name": name, "brand": _clean_brand(r.brand),
               "spec": "; ".join(_flat(x) for x in r.spec), "count": r.count,
               "counts_extra": list(r.extra), "page": r.page}
        if r.count is None:
            rec["reason"] = "нет количества — строка таблицы не дочитана"
            rejected.append(rec)
        elif not name:
            rec["reason"] = "нет наименования машины"
            rejected.append(rec)
        else:
            accepted.append(rec)
    return accepted, rejected


def _power(spec: str) -> str:
    m = _POWER_RX.search(spec or "")
    if not m:
        return ""
    if m.group(1):
        return f"{m.group(1)} {m.group(2)}"
    return f"{m.group(4)} {m.group(3)}"


def _category(name: str) -> str:
    low = name.lower()
    if _AUTO_RX.search(low):
        return "автотехника"
    if _BUILD_RX.search(low):
        return "строительная техника"
    return "оборудование"


def _engine(name: str, spec: str, category: str) -> tuple[str, str]:
    """(ДВС | электро | «», основание). «Электро» — только при прямом
    свидетельстве (напряжение, кВА, «электр…») или у типа оборудования с
    заведомо электрическим приводом; голое «кВт» у ручного/навесного
    оборудования (трамбовка, компрессор, бетононасос) — привод не определён."""
    text = f"{name} {spec}"
    if _FUEL_RX.search(text):
        return "ДВС", "по словам о топливе в наименовании/характеристике"
    if re.search(r"башенн\w+\s+кран", name, re.I):
        return "электро", "башенный кран — электропривод"
    if category == "автотехника" or _SELF_PROPELLED_RX.search(name):
        return "ДВС", "самоходная машина / автотехника"
    if re.search(r"электр", name, re.I):
        return "электро", "«электр…» в наименовании"
    if _ELECTRIC_SPEC_RX.search(spec):
        return "электро", "напряжение / кВА / «электр…» в характеристике"
    if _ELECTRIC_NAME_RX.search(name):
        return "электро", ("по типу оборудования (станок, станция прогрева, вибратор, "
                           "сварочный аппарат, трансформатор, подъёмник)")
    return "", ""


def emits_rule(name: str, engine: str) -> tuple[bool | None, str]:
    """Источник выбросов у машины / оборудования ведомости — три состояния
    (ПЛ-22, P4-8а): (True / False / None, основание).

    Привод — факт о приводе, а выброс зависит и от процесса: сварочное
    оборудование — источник при любом приводе (сварочный аэрозоль); ДВС —
    источник; окрасочное / малярное / битумное оборудование и резка металла
    без ДВС — не определено (утверждать «не источник» нельзя); электропривод —
    не источник; привод не определён («») — не определено. Одно правило для
    приёма ПОС (_enrich, merge_into) и для отчёта по инвентаризации
    (air_inventory.machinery)."""
    name = str(name or "")
    if _EMITS_WELD_RX.search(name):
        return True, EMITS_WELD_BASIS
    if engine == "ДВС":
        return True, EMITS_DVS_BASIS
    if _EMITS_DOUBT_RX.search(name):
        return None, EMITS_DOUBT_BASIS
    if engine == "электро":
        return False, EMITS_ELECTRIC_BASIS
    return None, ""


def parser_emits(rec: dict) -> bool:
    """Признак emits записи выведен парсером ПОС, а не введён пользователем —
    только когда значение РАВНО тому, что парсер написал бы при этом
    основании: с основанием emits_basis этого парсера — значение основания
    (сварка / ДВС → True, электропривод → False; при сомнении «укажите, даёт
    ли оборудование выброс» парсер признак не пишет — любой emits там
    ручной); основание иного текста (своё основание пользователя, другая
    редакция правила) — значение правила emits_rule; EMITS_USER_BASIS —
    ручной. У записи прежнего парсера (emits_basis ещё не писался) — значение,
    которое тот выводил из привода с основанием engine_basis: emits = привод
    не «электро». Иное значение — ручная правка, она не пересчитывается
    (ревью ЗП-1 B3: раньше любое непустое emits_basis считалось выводом
    парсера, и «false», вписанный пользователем по пробелу gaps у
    штукатурно-малярной станции, сварочного аппарата или экскаватора,
    отчёт и повторный приём молча возвращали к правилу)."""
    if "emits" not in rec or rec.get("emits") is None:
        return False
    emits = bool(rec.get("emits"))
    basis = str(rec.get("emits_basis") or "").strip()
    if basis:
        if basis == EMITS_USER_BASIS:
            return False
        if basis in _BASIS_EMITS:
            return _BASIS_EMITS[basis] is not None and _BASIS_EMITS[basis] == emits
        return emits == emits_rule(rec.get("name"), str(rec.get("engine") or "").strip())[0]
    return bool(str(rec.get("engine_basis") or "").strip()) and \
        emits == (rec.get("engine") != "электро")


def _user_emits(prev: dict) -> bool:
    """Признак «источник выбросов» в записи базы введён пользователем (emits
    задан, а парсером не выведен — parser_emits)."""
    return "emits" in prev and prev.get("emits") is not None and not parser_emits(prev)


def _set_emits(rec: dict, engine: str) -> None:
    """emits / emits_basis записи по правилу emits_rule; не определено — emits
    нет (пусто — не факт), при сомнении — только основание EMITS_DOUBT_BASIS
    (ручной emits к нему parser_emits считает ручным)."""
    rec.pop("emits", None)
    rec.pop("emits_basis", None)
    emits, basis = emits_rule(rec.get("name"), engine)
    if emits is not None:
        rec["emits"] = emits
    if basis:
        rec["emits_basis"] = basis


def _enrich(rec: dict, src: str) -> dict:
    cat = _category(rec["name"])
    eng, basis = _engine(rec["name"], rec["spec"], cat)
    # график работы — ключи читателей (air_inventory.machinery: months/days_month/
    # hours_day; pek_program._machinery: те же) — пусто до ввода; izav — пусто
    # до подтверждения пользователем (предложение — izav_suggested, merge_into)
    rec.update({
        "model": rec["brand"], "power": _power(rec["spec"]), "category": cat,
        "engine": eng, "engine_basis": basis,
        "months": "", "days_month": "", "hours_day": "", "izav": "",
        "site_stage": "строительство", "src": src, "_method": "text",
    })
    # источник выбросов — по процессу и приводу (emits_rule): сварочный аппарат
    # на электроприводе — источник, малярная станция — не определено
    _set_emits(rec, eng)
    return rec


def extract(doc) -> dict | None:
    """ПОС → {machinery: [...], rejected: [...], doubts: [...], construction:
    {months, prep_months, quote, page} | None, table_page}; None — это не
    ПОС. У ПОС без ведомости/срока — пустые поля без ошибок."""
    if not is_pos_doc(doc):
        return None
    pages = list(getattr(doc, "pages", None) or []) or [getattr(doc, "text", "") or ""]
    src = str(getattr(getattr(doc, "path", None), "name", "") or "ПОС")
    out: dict = {"machinery": [], "rejected": [], "doubts": [], "construction": None,
                 "table_page": 0, "src": src}
    # заголовок ведомости есть и в содержании тома (л. 2–6) — берётся первый
    # лист, где за заголовком идёт шапка с графой «Кол-во»
    starts = [n for n, t in enumerate(pages, start=1) if t and _TITLE_RX.search(t)]
    tlines: list = []
    start = 0
    for n in starts:
        tlines = _table_lines(pages, n)
        if tlines:
            start = n
            break
    if starts:
        out["table_page"] = start or starts[-1]
        if not tlines:
            out["doubts"].append(f"ведомость техники (л. {starts[-1]}): шапка с графой «Кол-во» "
                                 "не распознана — таблица не разобрана")
        else:
            acc, rej = _parse_rows(tlines)
            out["machinery"] = [_enrich(r, src) for r in acc]
            out["rejected"] = rej
            no_engine = [f"{r['name']} {r['brand']}".strip() for r in out["machinery"] if not r["engine"]]
            if no_engine:
                out["doubts"].append("тип привода (ДВС/электро) по тексту не определён — укажите в реестре "
                                     "техники: " + "; ".join(no_engine[:8])
                                     + (" …" if len(no_engine) > 8 else ""))
            # привод известен, а выброс от процесса не определить (окраска,
            # битум, резка металла) — не «не источник» молча (ПЛ-22)
            no_emits = [f"{r['name']} {r['brand']}".strip() for r in out["machinery"]
                        if r["engine"] and "emits" not in r]
            if no_emits:
                out["doubts"].append("является ли оборудование источником выбросов, по тексту не "
                                     "определено (окрасочные / малярные / битумные работы, резка металла) "
                                     "— укажите, даёт ли оборудование выброс: " + "; ".join(no_emits[:8])
                                     + (" …" if len(no_emits) > 8 else ""))
            if out["machinery"] and all(not r["stage"] for r in out["machinery"]):
                out["doubts"].append("графа «Область применения» в ведомости не распознана — этап работ пуст")
    out["construction"] = _duration(pages)
    return out


def _duration(pages: list[str]) -> dict | None:
    """Принятая продолжительность строительства: решение ПОС (примем/принимается
    равной N мес.) и/или строка ТЭП; расхождение между ними — в note."""
    found: list[dict] = []
    for pno, text in enumerate(pages, start=1):
        if not text:
            continue
        flat = re.sub(r"\s+", " ", text)         # решение переносится на следующую строку
        for rx, kind in ((_DUR_A, "decision"), (_DUR_B, "decision"), (_DUR_TEP, "tep")):
            for m in rx.finditer(flat):
                months = m.group(1).replace(",", ".")
                try:
                    val = float(months)
                except ValueError:
                    continue
                if not 0 < val < 240:
                    continue
                quote = _flat(flat[max(0, m.start() - 20):m.end() + 60])
                sent = _flat(flat[m.start():m.end() + 160])
                pm = _PREP_RX.search(sent)
                found.append({"months": val, "prep": float(pm.group(1).replace(",", ".")) if pm else None,
                              "page": pno, "quote": quote[:200], "kind": kind})
    if not found:
        return None
    decision = [f for f in found if f["kind"] == "decision"]
    best = decision[0] if decision else found[0]
    months = int(best["months"]) if float(best["months"]).is_integer() else best["months"]
    rec = {"months": months, "prep_months": None, "page": best["page"], "quote": best["quote"],
           "basis": ("решение ПОС («примем/принимается равной»)" if best["kind"] == "decision"
                     else "технико-экономические показатели ПОС")}
    preps = [f["prep"] for f in found if f["prep"] is not None]
    if preps:
        p = preps[0]
        rec["prep_months"] = int(p) if float(p).is_integer() else p
    others = sorted({f["months"] for f in found if abs(f["months"] - best["months"]) > 1e-9})
    if others:
        rec["note"] = ("в ПОС встречаются и другие значения продолжительности: "
                       + ", ".join(f"{int(x) if float(x).is_integer() else x} мес." for x in others)
                       + f" — взято решение л. {best['page']}")
    return rec


# ── слияние в базу ───────────────────────────────────────────────────────

def _construction_sources(ctx) -> list[dict]:
    e = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    return [s for s in (e.get("emission_sources") or []) if isinstance(s, dict)]


def suggest_izav(ctx, rec: dict) -> tuple[str, str]:
    """(номер ИЗАВ, основание) — по наименованиям источников стадии
    «строительство» в базе; пусто, если подходящих нет или их несколько.
    Сварочное оборудование проверяется ДО отсечения по электроприводу (ПЛ-22):
    сварочный аппарат на электроприводе — источник сварочного аэрозоля, ему
    предлагается единственный ИЗАВ стройки со «свар…» в названии (раньше
    правило «сварка» было недостижимо: engine «электро» отсекался первым)."""
    try:
        from ecodoc.core import sanitize_sources as ss
        build = [s for s in _construction_sources(ctx)
                 if ss.norm_stage(s.get("stage")) in ("", ss.STAGE_BUILD)]
    except Exception:
        build = _construction_sources(ctx)
    if not build:
        return "", ""
    name = str(rec.get("name") or "")
    want = None
    if _EMITS_WELD_RX.search(name):
        want = "сварка"
    elif rec.get("engine") == "электро":
        return "", ""
    elif rec.get("category") in ("строительная техника", "автотехника") and rec.get("engine") == "ДВС":
        want = rec["category"]
    if not want:
        return "", ""
    rx = next(r for k, r in _IZAV_RULES if k == want)
    hits = [s for s in build if rx.search(str(s.get("name") or ""))]
    if len(hits) != 1:
        return "", ""
    s = hits[0]
    return str(s.get("number") or ""), f"по наименованию ИЗАВ базы «{s.get('name')}» — подтвердите"


def stage_block(ctx) -> str:
    """Почему ведомость техники и срок строительства из ПОС у этой площадки
    НЕ записываются (пусто — записываются): стадия площадки «эксплуатация»
    либо действующий объект без признаков стройки (на учёте / учётные
    источники, стадия не определена) — ПОС реконструкции у завода или
    котельной; стройка (явная или по умолчанию), «все» и площадка без
    объекта/источников (ПОС — первый документ) — записываются."""
    try:
        from ecodoc.core import sanitize_sources as ss
        stage = ss.site_stage(ctx)
        if stage == ss.STAGE_OPER:
            return "стадия площадки — «эксплуатация»"
        if not stage and (ss.has_registered_object(ctx) or ss.has_fact_sources(ctx)):
            return ("стадия площадки не определена: объект на учёте / учётные источники без "
                    "признаков стройки")
    except Exception:                        # pragma: no cover — стадия не вычислилась: не блокировать
        return ""
    return ""


def _user_engine(prev: dict) -> bool:
    """Привод в записи базы введён пользователем (без engine_basis парсера)."""
    return bool(prev.get("engine")) and not prev.get("engine_basis")


def _user_izav(prev: dict) -> bool:
    """ИЗАВ в записи базы подтверждён пользователем: не пустой и не предложение
    парсера первой редакции (izav с basis «подтвердите» без izav_suggested)."""
    if not prev.get("izav"):
        return False
    return not ("подтвердите" in str(prev.get("izav_basis") or "") and not prev.get("izav_suggested"))


def merge_into(ctx, rec: dict, src: str, rep=None) -> dict:
    """Записать ведомость и срок в базу. Действующий объект (stage_block) —
    ничего не записывается, ⚠ в отчёте. extra.machinery: пусто или заведён
    из этого же документа — записывается (график работы, подтверждённый ИЗАВ
    и привод, введённые пользователем для той же машины, сохраняются;
    выведенные парсером — обновляются); заведён из другого источника — не
    трогается, сомнение. Привязка к ИЗАВ — только предложение
    (izav_suggested + izav_basis), izav пуст до подтверждения.
    extra.construction.months: пусто — записывается; иное значение —
    конфликт, не перезаписывается.
    Возвращает {added, kept, construction (bool), blocked (причина | «»)}."""
    from ecodoc.ai.analyzer import Accepted, Conflict, Rejected
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    e = ctx.extra
    res = {"added": 0, "kept": 0, "construction": False, "blocked": ""}
    items = [r for r in (rec.get("machinery") or []) if isinstance(r, dict)]
    con = rec.get("construction")
    has_con = isinstance(con, dict) and bool(con.get("months"))
    blocked = stage_block(ctx) if (items or has_con) else ""
    if blocked:
        res["blocked"] = blocked
        if rep is not None:
            what = " и ".join(x for x in (
                f"ведомость техники ({len(items)} позиций)" if items else "",
                f"срок строительства {con['months']} мес." if has_con else "") if x)
            rep.doubts.append(Rejected("техника и срок (ПОС)", what, (
                f"ПОС у действующего объекта ({blocked}): реестр техники и срок строительства не "
                "записаны — технику и срок стройки действующему предприятию не приписываем; смените "
                "стадию площадки на «строительство» или «все» (extra.site_stage) и примите ПОС снова"),
                src))
        return res
    if items:
        old = [m for m in (e.get("machinery") or []) if isinstance(m, dict)]
        foreign = [m for m in old if str(m.get("src") or "") not in ("", src)]
        if foreign:
            if rep is not None:
                rep.doubts.append(Rejected("техника (ПОС)", f"{len(items)} позиций", (
                    f"реестр техники уже заведён ({len(old)} позиций, источник "
                    f"{', '.join(sorted({str(m.get('src') or 'ввод') for m in foreign}))}) — ведомость "
                    f"ПОС не записана; очистите extra.machinery для переразбора"), src))
        else:
            by_key = {(_flat(m.get("name")).lower(), _flat(m.get("brand") or m.get("model")).lower()): m
                      for m in old}
            matched: set[int] = set()
            new_list = []
            for r in items:
                prev = by_key.get((r["name"].lower(), r["brand"].lower()))
                row = dict(r)
                izav, basis = suggest_izav(ctx, row)
                if izav:
                    row["izav_suggested"], row["izav_basis"] = izav, basis
                if prev:
                    matched.add(id(prev))
                    for k in ("months", "days_month", "hours_day", "category"):
                        if prev.get(k) not in (None, ""):
                            row[k] = prev[k]
                    if _user_izav(prev):
                        row["izav"] = prev["izav"]
                    if _user_engine(prev):
                        # привод задан пользователем — признак источника по тому же
                        # правилу (emits_rule), ручной emits ниже главнее
                        row["engine"], row["engine_basis"] = prev["engine"], ""
                        _set_emits(row, prev["engine"])
                    if _user_emits(prev):
                        # «источник / не источник», заданный пользователем, не трогается;
                        # основание — пометка «указано пользователем» (или своё основание
                        # пользователя), чтобы и следующий приём не принял его за вывод
                        # парсера (при совпадении с правилом прежнего парсера)
                        row["emits"] = bool(prev["emits"])
                        own = str(prev.get("emits_basis") or "").strip()
                        row["emits_basis"] = own if own and own not in _BASIS_EMITS else EMITS_USER_BASIS
                    res["kept"] += 1
                new_list.append(row)
                if rep is not None:
                    rep.accepted.append(Accepted(
                        f"техника: {row['stage'] or '—'} — {row['name']}",
                        f"{row['brand'] or '—'} × {row['count']}"
                        + (f", {row['power']}" if row["power"] else "")
                        + f" ({row['engine'] or 'привод не определён'}, {row['category']}"
                        + (f"; ИЗАВ {row['izav']}" if row.get("izav") else
                           f"; ИЗАВ {row['izav_suggested']}? (предложение, подтвердите)"
                           if row.get("izav_suggested") else "") + ")",
                        src, f"л. {row['page']}"))
            # строки, добавленные пользователем (без src), остаются
            new_list += [m for m in old if id(m) not in matched and not str(m.get("src") or "")]
            e["machinery"] = new_list
            res["added"] = len(items)
    for r in rec.get("rejected") or []:
        if rep is not None:
            rep.rejected.append(Rejected("техника (ПОС)", _flat(r.get("name") or r.get("stage") or r.get("brand")
                                                            or r.get("spec"))[:80],
                                         r.get("reason", "строка не разобрана"), src))
    for d in rec.get("doubts") or []:
        if rep is not None:
            # «тип привода … не определён — укажите …: список»: значение — до
            # тире, причина — остальное (строка отчёта не повторяет текст дважды)
            head, sep, tail = d.partition(" — ")
            rep.doubts.append(Rejected("техника (ПОС)", head[:80], tail if sep else d, src))
    if has_con:
        store = e.get("construction") if isinstance(e.get("construction"), dict) else {}
        cur = store.get("months")
        same = cur not in (None, "", 0) and abs(float(str(cur).replace(",", ".")) - float(con["months"])) < 1e-9
        if cur in (None, "", 0) or same or str(store.get("src") or "") == src:
            store.update({"months": con["months"], "src": src, "page": con["page"],
                          "quote": con["quote"], "basis": con["basis"], "site_stage": "строительство"})
            if con.get("prep_months") is not None:
                store["prep_months"] = con["prep_months"]
            if con.get("note"):
                store["note"] = con["note"]
            e["construction"] = store
            res["construction"] = True
            if rep is not None:
                rep.accepted.append(Accepted("срок строительства, мес.", str(con["months"])
                                             + (f" (подготовительный период {con['prep_months']} мес.)"
                                                if con.get("prep_months") is not None else ""),
                                             src, con["quote"][:120]))
                if con.get("note"):
                    rep.doubts.append(Rejected("срок строительства", str(con["months"]), con["note"], src))
        elif rep is not None:
            rep.conflicts.append(Conflict("extra.construction.months", str(cur), str(con["months"]), src))
    return res


def render_lines(rec: dict, src_name: str, res: dict | None = None) -> list[str]:
    """Строки отчёта приёма (сводка; построчно — rep.accepted/rejected).
    res — итог merge_into: при blocked (действующий объект) сводка говорит
    «не записано», а не «→ extra.machinery»."""
    out = []
    items = rec.get("machinery") or []
    blocked = str((res or {}).get("blocked") or "")
    if items or rec.get("rejected") or rec.get("table_page"):
        pages = sorted({r["page"] for r in items} | {r["page"] for r in rec.get("rejected") or []})
        pl = (f"л. {pages[0]}" if len(pages) == 1 else f"л. {pages[0]}–{pages[-1]}") if pages \
            else f"л. {rec.get('table_page')}"
        out.append(f"  ▸ {src_name}: ведомость техники ({pl}) — {len(items)} позиций "
                   + ("разобрано" if blocked else "принято")
                   + (f", {len(rec['rejected'])} строк не разобрано" if rec.get("rejected") else "")
                   + (f" — НЕ записано: {blocked} (см. ⚠)" if blocked
                      else " → extra.machinery (график работы — ввод)"))
    else:
        out.append(f"  ▸ {src_name}: ведомости «Потребность в основных строительных машинах…» в тексте нет")
    con = rec.get("construction")
    if con:
        out.append(f"      продолжительность строительства {con['months']} мес."
                   + (f", подготовительный период {con['prep_months']} мес." if con.get("prep_months") is not None else "")
                   + f" (л. {con['page']}: «{con['quote'][:90]}»)"
                   + (" — НЕ записано (действующий объект, см. ⚠)" if blocked else " → extra.construction.months"))
    else:
        out.append("      продолжительность строительства в тексте ПОС не найдена (extra.construction.months — ввод)")
    return out


__all__ = ["is_pos_doc", "extract", "merge_into", "render_lines", "suggest_izav", "stage_block"]
