"""Источники выбросов из выгрузки УПРЗА «Эколог» в разделе ООС — без ИИ.

Приёмочная проверка, пачка 5 (01.10.2026). Разделы ООС всех трёх объектов
(две школы — объекты В и Б, объект А) содержат одну и ту
же выгрузку УПРЗА «Эколог» — таблицу «Параметры источников выбросов»: по
каждому ИЗАВ учёт («+»), номер, наименование, вариант, тип, высота, диаметр,
объём и скорость ГВС, плотность, температура, ширина, отклонение, коэф.
рельефа, координаты X1 Y1 X2 Y2, а под ним подтаблица «Код в-ва /
Наименование вещества / Выброс (г/с) / Выброс (т/г) / F / Лето … / Зима …».
ИИ на этой таблице давал источники с «фразовыми» номерами, технику вместо
ИЗАВ и путал стадии; текст читается напрямую и детерминированно, результат —
записи в формате extra.emission_sources (как у analyzer._merge_sources), с
_method="text": при слиянии текст главнее ИИ-записей того же документа.

Текст PDF приходит «по одной ячейке на строку» и рваным:
  * имена веществ у объекта В напечатаны одним блоком ПОСЛЕ всех кодов —
    наименование берётся по справочнику кода, текст — только запасной;
  * числа «3,0000000E-\\n08» разорваны по строкам, координаты — 1–4 строки;
  * у объекта Б пустые ячейки объёма/скорости — пустые строки;
  * номер «1» печатается без нулей: по типу УПРЗА 1 (точечный) → «0001»,
    3 (неорганизованный) → «6001» — так его зовут текст ООС и инвентаризация
    (нумерация по Порядку № 871); печатный номер хранится в number_raw;
  * тот же расчёт печатается в ООС несколько раз (лето/зима/средние): одна
    запись, листы — в pages; разные «Вар.» одного номера — вариант 1 в
    отчётность, прочие в variants с пометкой;
  * на стыке листов в графы и строки веществ попадают номер листа, штамп
    ГОСТ-рамки («Изм. Кол.уч. Лист №док. Подп. Дата», «Лист 12») и шифр
    тома — на краю листа словесные строки штампа пропускаются, а целое без
    дробной части первой/последней строкой листа или сразу после «Лист»
    считается номером листа (Эколог печатает все величины с запятой, кроме
    F и коэффициента рельефа) — ревью пачки 5.
Таблица УПРЗА узнаётся не по одному заголовку (у ООС есть СВОЯ таблица
«Параметры источников выбросов»), а по шапке Эколога за ним («Учет: / при
расч. / Вар. Тип / № пл.:»); без шапки заголовок пропускается, а открытая
таблица закрывается, если долго не встречается ни одного источника.
Стадия — по ближайшей строке «ВИД: N, …» шапки расчёта УПРЗА (это граница
расчёта: «Период строительства» / «Расчет на период эксплуатации»; имя без
стадии — «Существующее положение», «2027 год» — даёт пустую стадию, выше не
ищем) или, если шапки «ВИД:» нет, по короткому заголовку раздела со словами
«строительств…»/«эксплуатац…»; запасной признак — стадия раздела, которому
принадлежит лист (page_stages: «Состав тома», маркер «ПРИЛОЖЕНИЕ N»,
заголовки текстовой части); неясно — "".
Та же карта листов (sheet_stage) даёт стадию ИИ-строкам чанка по листу-
источнику (волна A, зона G2, К5).
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

# ── вёрстка таблицы ───────────────────────────────────────────────────────
_TABLE_HEAD = re.compile(r"^\s*Параметры источников выбросов\W*\d*\s*$", re.I)
# шапка Эколога за заголовком — признак выгрузки УПРЗА, а не таблицы ООС
_ECOLOG_HEAD = (
    re.compile(r"^\s*Учет\s*:?\s*$", re.I),
    re.compile(r"^\s*(при\s*расч\.?|при|расч\.?)\s*$", re.I),
    re.compile(r"^\s*Вар\.\s*Тип\s*$", re.I),
    re.compile(r"^\s*№\s*пл\.?\s*:", re.I),
    re.compile(r"^\s*Код в-ва\b", re.I),
)
_HEAD_WINDOW = 80           # строк после заголовка, где ждём шапку Эколога
_TABLE_IDLE = 90            # строк без единого источника — таблица кончилась
# конец таблицы: следующий раздел выгрузки УПРЗА
_TABLE_END = re.compile(r"^\s*(Выбросы источников по веществам|Расчет проводился по веществам|"
                        r"Расчетные точки|Расчетные области|Результаты расчета|"
                        r"Вклады источников|Метеорологические параметры)", re.I)
_MARK = re.compile(r"^\s*([+%\-])\s*$")
_PLOT = re.compile(r"^\s*№\s*пл\.?\s*:\s*(\d+)\s*,\s*№\s*цеха\s*:\s*(\d+)", re.I)
_SUB_HEAD = re.compile(r"^\s*Код в-ва\b", re.I)
_SUB_HEAD_WORDS = re.compile(
    r"^\s*(Код в-ва|Наименование вещества|Выброс,?(\s*\(т/г\))?|\(г/с\)|\(т/г\)|F|Лето|Зима|"
    r"Cm/ПДК|Xm|Um)\s*$", re.I)
# шапка расчёта УПРЗА: «ВИД: 1, Период строительства», «ВИД: 2, Расчет на
# период эксплуатации»
_VID = re.compile(r"^\s*ВИД\s*:\s*\d+\s*,\s*(.+?)\s*$", re.I)
_STAGE_HEAD = re.compile(r"строител|эксплуатац", re.I)
# строки шапки УПРЗА и реквизитов — не заголовки раздела («Предприятие: 111,
# Строительство школы» у объекта В)
_NOT_HEAD = re.compile(r"^\s*(Предприятие|Объект|Город|Район|Адрес|Программа|Copyright|УПРЗА|"
                       r"ПК|Вариант|Расчетные константы|Расчет проводился|Заказчик|Исполнитель|"
                       r"Регистрационный номер|Шифр|Наименование|Отчет|Отчёт)\b", re.I)
_NUM_RX = re.compile(r"^-?\d+(?:[.,]\d+)?(?:[eEе][+\-]?\d+)?$")
_NUM_CUT = re.compile(r"^-?\d+(?:[.,]\d+)?[eEе][+\-]?$")      # «3,0000000E-» + «08»
_INT = re.compile(r"^\d+$")
_CODE = re.compile(r"^(\d{4})(?:\s+(\D.*))?$")
_SRC_NUM = re.compile(r"^(\d{1,6})(?:\s+(\D.*))?$")
_VAR_TYPE_ONE = re.compile(r"^(\d{1,2})\s+(\d{1,2})$")
_SMALL_INT = re.compile(r"^\d{1,2}$")
_NAME_PREFIX = re.compile(r"^\[\s*\d+\s*\]\s*")
_PAGE_JUNK = re.compile(r"^\s*ПРИЛОЖЕНИЕ\s*\d*\s*$", re.I)
# штамп ГОСТ-рамки и колонтитулы (на любом листе тома ПД)
_STAMP = re.compile(
    r"^\s*(Изм\.?|Кол\.?\s*уч\.?|Лист|Листов|Лист\s+\d+|Листов\s+\d+|№\s*док\.?|Подп\.?|Дата|"
    r"Взам\.?\s*инв\.?\s*№?|Инв\.?\s*№\s*(?:подл|дубл)\.?|Подп\.?\s*и\s*дата|Формат\s*[AА]\d|"
    r"Приложение\s*\d*|Стадия|Копировал|Разраб\.?|Пров\.?|Н\.?\s*контр\.?|ГИП|Утв\.?)\s*$", re.I)
_LIST_WORD = re.compile(r"^\s*Лист\s*$", re.I)

TYPES = {1: "точечный", 2: "линейный", 3: "неорганизованный",
         4: "совокупность точечных", 5: "с зависимостью выброса от скорости ветра",
         6: "точечный с зонтом или горизонтальным выбросом",
         7: "совокупность точечных (зонт или выброс вбок)",
         8: "автомагистраль (неорганизованный линейный)",
         9: "точечный с выбросом вбок", 10: "свеча",
         11: "неорганизованный (полигон)", 12: "передвижной"}
_ORGANIZED_TYPES = {1, 2, 4, 6, 7, 9, 10}
_PARAM_KEYS = ("height", "diameter", "volume", "speed", "density", "temperature",
               "width", "angle", "direction", "relief", "x1", "y1", "x2", "y2")
_MAX_NAME_LINES = 8
_MAX_PARAM_LINES = 40
_SUB_HEAD_LOOKAHEAD = 15
_SUB_IDLE_LINES = 20        # словесных строк подряд без кода — подтаблица кончилась
_STAGE_LOOKBACK_PAGES = 3
_EDGE_LINES = 10            # «край листа»: первые/последние строки листа


def _dec(value) -> Decimal | None:
    s = str(value or "").strip().replace(",", ".").replace(" ", "").replace(" ", "")
    s = s.replace("е", "e").replace("Е", "E")
    if not s or s == "-":
        return None
    try:
        d = Decimal(s)
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def _fmt(d: Decimal | None) -> str:
    """Число как строка без экспоненты и хвостовых нулей («5,00» → «5»,
    «3,0000000E-08» → «0.00000003»)."""
    if d is None:
        return ""
    if d == 0:
        return "0"
    text = f"{d:.10f}".rstrip("0").rstrip(".")
    return text or "0"


def _is_num(tok: str) -> bool:
    return bool(_NUM_RX.match(tok.strip()))


def _tokens(line: str) -> list[str] | None:
    """Токены числовой строки (несколько чисел/прочерков в строке —
    координаты «121897,82 93701,58 121991,48 93793,45»); None — в строке
    есть слова."""
    parts = line.split()
    if not parts:
        return [""]
    if all(_is_num(p) or p == "-" or _NUM_CUT.match(p) for p in parts):
        return parts
    return None


def _clean_pages(pages: list[str]) -> list[list[str]]:
    """Строки по листам без колонтитулов: «ПРИЛОЖЕНИЕ 4» в начале листа,
    номер листа (целое ≥ 13) последней строкой, пустые строки по краям.
    Номера листов < 13 и номера в верхнем колонтитуле режутся уже в разборе
    граф и веществ — по положению на краю листа (см. _Flat)."""
    out = []
    for text in pages:
        lines = [ln.rstrip() for ln in (text or "").replace("\r", "").split("\n")]
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        while lines and _PAGE_JUNK.match(lines[0]):
            lines.pop(0)
            while lines and not lines[0].strip():
                lines.pop(0)
        if lines and _INT.match(lines[-1].strip()) and int(lines[-1].strip()) >= 13:
            lines.pop()
            while lines and not lines[-1].strip():
                lines.pop()
        out.append(lines)
    return out


class _Flat:
    """Сквозной список строк документа с номером листа у каждой и знанием,
    где край листа (там живут номера листов и штампы)."""

    def __init__(self, cleaned: list[list[str]]):
        self.lines: list[str] = []
        self.page_of: list[int] = []
        self.idx_of: list[int] = []
        self.first: set[int] = set()
        self.last: set[int] = set()
        self._tail: list[int] = []          # строк до конца листа
        for pno, ls in enumerate(cleaned, start=1):
            if not ls:
                continue
            start = len(self.lines)
            self.lines.extend(ls)
            self.page_of.extend([pno] * len(ls))
            self.idx_of.extend(range(len(ls)))
            self._tail.extend(range(len(ls) - 1, -1, -1))
            self.first.add(start)
            self.last.add(len(self.lines) - 1)

    def __len__(self) -> int:
        return len(self.lines)

    def boundary(self, i: int) -> bool:
        return i in self.first or i in self.last

    def edge(self, i: int) -> bool:
        return self.idx_of[i] < _EDGE_LINES or self._tail[i] < _EDGE_LINES

    def after_list_word(self, i: int) -> bool:
        """Строка сразу после слова «Лист» штампа — номер листа."""
        k = i - 1
        while k >= 0 and not self.lines[k].strip():
            k -= 1
        return k >= 0 and bool(_LIST_WORD.match(self.lines[k]))

    def page_number_like(self, i: int, tok: str) -> bool:
        """Целое без дробной части первой/последней строкой листа или сразу
        после «Лист» — номер листа, а не величина."""
        return bool(_INT.match(tok)) and (self.boundary(i) or self.after_list_word(i))

    def junk(self, i: int) -> bool:
        """Словесная строка штампа/колонтитула: штамп — где угодно, прочие
        слова — только на краю листа."""
        s = self.lines[i].strip()
        if not s:
            return False
        if _STAMP.match(s) or _PAGE_JUNK.match(s):
            return True
        if self.edge(i) and _tokens(s) is None and not _SUB_HEAD.match(s) \
                and not _TABLE_END.match(s) and not _TABLE_HEAD.match(s) and not _PLOT.match(s):
            return True
        return False


def _stage_of(text: str) -> str:
    from ecodoc.core.sanitize_sources import norm_stage
    return norm_stage(text)


def _stage_before_info(pages: list[list[str]], pno: int, idx: int) -> tuple[str, bool]:
    """(стадия, граница) по ближайшей строке-заголовку ДО таблицы (на этом
    листе выше таблицы и на предыдущих _STAGE_LOOKBACK_PAGES листах): строка
    «ВИД: …» шапки расчёта УПРЗА — граница расчёта, стадия берётся из неё и
    выше не ищется (имя без стадии — «Существующее положение», «2027 год» —
    даёт ("", True): стадии нет, и запасные признаки не применяются); иначе
    короткий заголовок раздела со словом строительств/эксплуатац (строки
    реквизитов «Предприятие:», «Объект:» и строки с обеими стадиями не
    считаются) — (стадия, False); ничего — ("", False)."""
    first = max(0, pno - _STAGE_LOOKBACK_PAGES)
    for p in range(pno, first - 1, -1):
        lines = pages[p]
        upto = idx if p == pno else len(lines)
        for k in range(upto - 1, -1, -1):
            ln = lines[k].strip()
            if not ln:
                continue
            m = _VID.match(ln)
            if m:
                st = _stage_of(m.group(1))
                return st, not st
            if _NOT_HEAD.match(ln) or _TABLE_HEAD.match(ln):
                continue
            if len(ln) <= 120 and _STAGE_HEAD.search(ln):
                st = _stage_of(ln)
                both = re.search(r"строител", ln, re.I) and re.search(r"эксплуатац", ln, re.I)
                if st and not both:
                    return st, False
    return "", False


def _stage_before(pages: list[list[str]], pno: int, idx: int) -> str:
    """Стадия по ближайшей строке-заголовку ДО таблицы (см. _stage_before_info)."""
    return _stage_before_info(pages, pno, idx)[0]


# ── стадия листа по разделам документа (волна A, зона G2, К5) ─────────────
# Строка ИИ приходит с листа, а раздел ООС, которому лист принадлежит,
# читается детерминированно (объект А: «0401 Углеводороды» — керосин ИЗАВ
# 6502 из распечатки АТП-Эколог Приложения 6 «…на период строительства», лист
# 156, без стадии; «2704» — расчёт ИЗАВ 0001 из Приложения 3 «…на период
# эксплуатации», лист 88, ИИ назвал его «строительством»). Признаки раздела:
#   * «Состав тома» в первых листах: «Приложение N — …на период
#     строительства/эксплуатации» (название тянется на несколько строк, до
#     номера страницы) + маркер «ПРИЛОЖЕНИЕ N» в начале или в конце листа
#     (колонтитул: у объекта А — шапка, у объекта Б — подвал) —
#     твёрдый признак (firm);
#   * строка «ВИД: N, Расчет на период …» шапки УПРЗА (как в _stage_before) —
#     твёрдый признак; действует до начала распечатки другой программы
#     («Валовые и максимальные выбросы предприятия…», «Расчет произведен
#     программой…»), следующей строки «ВИД:» или маркера приложения:
#     у объекта В за расчётом УПРЗА стройки (лист 146) идут распечатки
#     АТП-Эколог ИЗАВ 6002–6004 эксплуатации (листы 165–186) — им стадия
#     стройки не достаётся (ревью G2);
#   * в текстовой части — нумерованные заголовки со словом стадии («5.4. …
#     при эксплуатации», «5.5. … в период строительства») — признак
#     НЕтвёрдый (совещательный): пустую стадию ИИ заполняет, названную — не
#     меняет (analyzer._resolve_stage). Раздел закрывает заголовок того же
#     или более высокого уровня, заголовок другой главы (в любом регистре:
#     «4 Программа производственного экологического контроля…» у
#     объекта В закрывает «3.10.2 … в период эксплуатации»), начало
#     приложений (маркер, «ВИД:», распечатка расчёта). «1. Методика …»,
#     «2. Точка расчёта …» (номер не больше номера текущей главы) — пункты
#     списков, не заголовки. Листы оглавления (отточия) не читаются.
#     «площадки/района/участка/объекта строительства» — название места или
#     объекта, не стадия; «41.20 Строительство жилых и нежилых зданий» —
#     код ОКВЭД, не заголовок. Заголовок с ТЕМ ЖЕ номером, что у открытого
#     раздела стадии (N-ООС объекта А: «5.4. Характеристика объекта …
#     при эксплуатации объекта» на л. 25 и ещё раз «5.4. Источники выброса по
#     объекту» на л. 28 — ошибка нумерации внутри раздела), раздел не
#     закрывает: иначе табл. 5.5/5.6 (результаты расчёта рассеивания
#     эксплуатации, п. 5.4.5, л. 32) оставались без стадии (ПЛ-211, Х-77 п. 3).
# Лист, на котором названы обе стадии (5.6.1/5.6.2), «ВИД: N, Существующее
# положение» (расчёт без стадии — лист без стадии) и чанк, у которого не
# все листы одной стадии, стадии не дают ("") — лучше не угадать, чем
# угадать неверно (ревью Opus, К1). Приоритет у ИИ-записи: таблица УПРЗА
# (двойник по номеру) > твёрдая стадия листа > стадия ИИ > совещательная
# стадия листа (analyzer._resolve_stage).
_APPX_MARK = re.compile(r"^\s*ПРИЛОЖЕНИЕ\s*(?:№\s*)?(\d{1,2}|[А-ЯЁA-Z])\s*\.?\s*$", re.I)
_TOC_APPX = re.compile(r"^\s*Приложение\s*(?:№\s*)?(\d{1,2})(?!\d)(?!\.\d)\s*[.:—–-]?\s*(.*?)\s*$", re.I)
# любая строка-пункт состава/оглавления «Приложение N …» / «Приложение Б …»
_TOC_APPX_ANY = re.compile(r"^\s*Приложение\s*(?:№\s*)?(?:\d{1,2}|[А-ЯЁA-Z])(?![\wа-яё])", re.I)
_TOC_PAGE_NUM = re.compile(r"^\d{1,4}$")                 # номер страницы отдельной строкой
_TOC_ENTRY = re.compile(r"^\d{1,2}(?:\.\d{1,2})*\.?\s+\S")  # пункт оглавления «3.6 …»
_TOC_DOTS = re.compile(r"\.{4,}")                         # отточие оглавления
_TOC_ENTRY_PAGE = re.compile(r"^\d{1,2}(?:\.\d{1,2})*\.?\s+[А-ЯЁа-яёA-Za-z].*?\s(\d{1,3})\s*$")
_NUM_HEAD = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+([А-ЯЁA-Z][^\n]{3,160})$")
_OKVED_NUM = re.compile(r"^\d{2}\.\d{2}(?:\.\d{1,2})?$")   # «41.20», «41.20.1» — код ОКВЭД
_DOTTED_NUM = re.compile(r"^\s*\d{1,2}\.")                 # «1. Методика …» — пункт списка
# слово стадии — с начала слова («градостроительного зонирования» — не стройка)
_BUILD_WORD = re.compile(r"(?<![а-яёa-z])(?:строител|демонтаж|реконструкц)", re.I)
_OPER_WORD = re.compile(r"(?<![а-яёa-z])эксплуатац", re.I)
# начало распечатки расчётной программы (не УПРЗА — у той своя строка «ВИД:»)
_PRINTOUT_HEAD = re.compile(r"Валовые и максимальные выбросы предприятия|Расчет произведен программой|"
                            r"РАСЧЕТ УДЕЛЬНЫХ ВЫБРОСОВ|Расчет годового выброса", re.I)
_TOC_PAGES = 15             # «Состав тома» ищем в первых листах
_TOC_TITLE_LINES = 8        # название пункта состава — не больше стольких строк
_HEAD_TOP_LINES = 3         # заголовок в первых строках ТЕКСТА листа (штамп не в счёт) — лист весь его
_TEXT_LINE_MIN = 24         # строка текста (не штамп «Подпись и дата», не номер листа) — не короче
_MARK_EDGE_LINES = 3        # маркер приложения — в первых/последних непустых строках листа
_SRC_PAGES = re.compile(r"\(лист\w*\s*(\d+)(?:\s*[–\-]\s*(\d+))?\)\s*$", re.I)
# «объект строительства», «проект организации строительства», «площадка /
# район / участок / территория строительства» — название объекта, документа
# или места, а не стадия («3 Краткие сведения об объекте строительства»,
# «1.3 … климатических условий района и площадки строительства», «1.7
# Характеристика водной среды в районе строительства» — объект Б)
_OBJECT_OF_BUILD = re.compile(r"объект\w*\s+(?:капитального\s+)?строительств\w*|"
                              r"проект\w*\s+организации\s+строительств\w*|"
                              r"(?:площадк|район|участк|территори|земл|пятн)\w*\s+"
                              r"(?:размещения\s+)?строительств\w*", re.I)


def _upper_heading(text: str) -> bool:
    """Заголовок главы прописными буквами (не меньше 60 % букв — прописные)."""
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if c.isupper()) >= 0.6 * len(letters)


def _stage_words(text: str) -> set[str]:
    """Стадии, названные в тексте: пусто / одна / обе."""
    from ecodoc.core.sanitize_sources import STAGE_BUILD, STAGE_OPER
    out: set[str] = set()
    if _BUILD_WORD.search(text or ""):
        out.add(STAGE_BUILD)
    if _OPER_WORD.search(text or ""):
        out.add(STAGE_OPER)
    return out


def _page_lines(page: str) -> list[str]:
    return [ln.strip() for ln in (page or "").replace("\r", "").split("\n")]


# данные таблицы над заголовком нового раздела (ревью ЗП-1, B13): строка
# «Таблица N» / «Продолжение таблицы», ячейка с дробным числом («0,78»,
# «<0,01»), код ФККО, код вещества («0301», «0337 Углерод оксид»; годы
# 19xx/20xx — не код)
_DATA_TABLE_LINE = re.compile(r"^(?:продолжение\s+)?таблиц[аы]\b|^окончание\s+таблиц", re.I)
_DATA_DEC_CELL = re.compile(r"^[<>≤≥]?\s*-?\d+[.,]\d+(?:\s+[<>≤≥]?\s*-?\d+(?:[.,]\d+)?)*$")
_DATA_FKKO = re.compile(r"^\d(?:\s?\d){10}$")
_DATA_SUBST = re.compile(r"^(?!19\d\d|20\d\d)\d{4}(?:\s+[А-ЯЁA-Z][а-яёa-z]|\s*$)")
_DATA_DEC_MIN = 3


def _data_above(lines: list[str]) -> str:
    """Часть листа над заголовком — не сплошной текст, а данные таблицы
    (возвращает, что найдено, «» — сплошной текст). Объект В, л. 34: над «3.1.2 …
    при эксплуатации» — табл. 3.1.1.4 концентраций СТРОЙКИ и вывод о ней;
    такой лист началом раздела новой стадии (opens) не считается, чтобы
    чанк с него не получил чужую стадию. Номера листа штампа («30», «37») —
    целые, дробных ячеек не дают."""
    dec = 0
    for ln in lines:
        if not ln:
            continue
        if _DATA_TABLE_LINE.match(ln):
            return f"«{ln[:40]}»"
        if _DATA_FKKO.match(ln):
            return f"код ФККО «{ln}»"
        if _DATA_SUBST.match(ln):
            return f"код вещества «{ln[:30]}»"
        if _DATA_DEC_CELL.match(ln):
            dec += 1
            if dec >= _DATA_DEC_MIN:
                return f"{dec} числовых ячеек"
    return ""


def _is_toc_page(nonempty: list[str]) -> bool:
    """Лист оглавления: отточия («3.10.2 Мероприятия … .......... 69»,
    объект В) или много нумерованных пунктов с номером страницы в конце
    (номера страниц не убывают — строки кодов ФККО «7 33 100 01 72 4» в
    таблице отходов оглавлением не считаются). Заголовки с такого листа не
    читаются — иначе пункт «… в период эксплуатации» оглавления открывал
    раздел на листах 7–14."""
    if sum(1 for ln in nonempty if _TOC_DOTS.search(ln)) >= 3:
        return True
    nums = [int(m.group(1)) for m in (_TOC_ENTRY_PAGE.match(ln) for ln in nonempty) if m]
    return len(nums) >= 5 and all(a <= b for a, b in zip(nums, nums[1:]))


def _text_line(ln: str) -> bool:
    """Строка текста листа (не штамп «Подпись и дата», не шифр, не номер
    листа): не короче _TEXT_LINE_MIN и с буквами."""
    return len(ln) >= _TEXT_LINE_MIN and sum(1 for c in ln if c.isalpha()) >= 4


def _toc_appendices(pages: list[str]) -> dict[int, tuple[str, str]]:
    """Приложение N → (стадия, название) из «Состава тома» первых листов:
    название тянется со строки «Приложение N» до пустой строки / номера
    страницы / следующего пункта (не больше _TOC_TITLE_LINES строк — у
    объекта Б название разбито по слову на строку: «Приложение 7.
    Расчет рассеивания ЗВ в / зимний / период / … / этап / строительства /
    239»); название с обеими стадиями или без них даёт пустую стадию.
    Один-единственный пункт составом не считается (случайное «Приложение 2
    …» в тексте)."""
    found: dict[int, tuple[str, str]] = {}
    for page in pages[:_TOC_PAGES]:
        lines = _page_lines(page)
        i = 0
        while i < len(lines):
            m = _TOC_APPX.match(lines[i])
            if not m:
                i += 1
                continue
            n = int(m.group(1))
            title = [m.group(2)] if m.group(2) else []
            j = i + 1
            while j < len(lines) and j <= i + _TOC_TITLE_LINES and lines[j] \
                    and not _TOC_APPX_ANY.match(lines[j]) and not _TOC_PAGE_NUM.match(lines[j]) \
                    and not _TOC_ENTRY.match(lines[j]):
                title.append(lines[j])
                j += 1
            text = re.sub(r"\s+", " ", " ".join(title)).strip()
            words = _stage_words(text)
            if n not in found:
                found[n] = (next(iter(words)) if len(words) == 1 else "", text)
            i = j
    return found if len(found) >= 2 else {}


def _appendix_mark(nonempty: list[str]):
    """Маркер приложения на листе: строка «ПРИЛОЖЕНИЕ N» / «Приложение Б»
    среди первых или последних _MARK_EDGE_LINES непустых строк (шапка или
    подвал листа). Лист состава/оглавления (две и более строки «Приложение
    …») маркером не считается. Возвращает номер (int) / букву (str) / None."""
    if sum(1 for ln in nonempty if _TOC_APPX_ANY.match(ln)) >= 2:
        return None
    edge = nonempty[:_MARK_EDGE_LINES] + nonempty[-_MARK_EDGE_LINES:]
    for ln in edge:
        m = _APPX_MARK.match(ln)
        if m:
            g = m.group(1)
            return int(g) if g.isdigit() else g.upper()
    return None


def page_stages(pages: list[str]) -> list[dict]:
    """По каждому листу (по порядку, 1-based снаружи) — стадии его раздела:
    {"stages": set, "why": str, "firm": bool}. Пустое множество — раздел не
    определён, два элемента — на листе названы обе стадии; why — откуда
    стадия (пусто, если стадия не единственная); firm — признак твёрдый
    (состав тома + маркер приложения, «ВИД:»), False — стадия от
    нумерованного заголовка текстовой части (совещательная). Правила — в
    комментарии к блоку выше."""
    toc = _toc_appendices(pages)
    out: list[dict] = []
    appx = None                         # текущее приложение (номер/буква); None — текстовая часть
    in_app = False                      # начались приложения/распечатки — заголовков разделов нет
    run, run_why, run_kind, run_level, run_chapter = "", "", "", 0, 0
    run_num = ""                        # номер заголовка, открывшего раздел стадии
    for pno, page in enumerate(pages, start=1):
        lines = _page_lines(page)
        nonempty = [ln for ln in lines if ln]
        if _is_toc_page(nonempty):
            out.append({"stages": set(), "why": "", "firm": True})
            continue
        mark = _appendix_mark(nonempty)
        if mark is not None and mark != appx:
            appx, in_app = mark, True
            st, title = toc.get(mark, ("", "")) if isinstance(mark, int) else ("", "")
            run, run_kind, run_level = st, "toc", 0
            run_why = f"Приложение {mark} «{title[:70]}» (состав тома)" if st else ""
        stages: set[str] = {run} if run else set()
        why = run_why
        firm = run_kind != "head"
        opens, opens_why = "", ""           # раздел стадии, начатый заголовком ниже верха листа
        carried, switches = run, 0          # стадия, пришедшая с прежних листов; таких заголовков на листе
        seen = 0                            # строк текста листа до текущей (штамп не в счёт)
        for k, ln in enumerate(lines):
            if not ln:
                continue
            if _text_line(ln):
                seen += 1
            m = _VID.match(ln)
            if m:
                in_app = True
                st = _stage_of(m.group(1))
                if st:
                    run, run_why, run_kind = st, f"«{ln[:60]}» (лист {pno})", "vid"
                    stages.add(run)
                    why, firm = run_why, True
                else:
                    # «ВИД: 1, Существующее положение», «2027 год» — граница
                    # расчёта без стадии: выше не ищем (как в _stage_before),
                    # и лист стадии приложения не получает (ревью G2)
                    run, run_why, run_kind = "", "", "vid0"
                    stages, why = set(), ""
                continue
            if _PRINTOUT_HEAD.search(ln):
                # начало распечатки другой программы: стадия «ВИД:» прежнего
                # расчёта и заголовка текстовой части сюда не тянется
                in_app = True
                if run_kind in ("vid", "head"):
                    run, run_why, run_kind = "", "", "print"
                    stages, why, firm = set(), "", True
                continue
            if appx is not None or in_app:
                continue                    # внутри приложений заголовков разделов нет
            mh = _NUM_HEAD.match(ln)
            if not mh:
                continue
            num, text = mh.group(1), mh.group(2)
            if _OKVED_NUM.match(num):
                continue                    # «41.20 Строительство жилых и нежилых зданий» — ОКВЭД
            level = num.count(".") + 1
            chapter = int(num.split(".")[0])
            upper = _upper_heading(text)
            if level == 1 and not upper:
                # «1. Методика …», «3. Учебные классы» (номер с точкой) —
                # пункты списков, не заголовки; глава в строчных без точки
                # («4 Программа …», «6 Выводы» — ГОСТ 2.105) с номером больше
                # номера текущей главы раздел закрывает, но сама (без
                # прописных) раздел стадии не открывает
                if run_kind == "head" and chapter > run_chapter and not _DOTTED_NUM.match(ln):
                    run, run_why, run_kind = "", "", ""
                    if seen <= _HEAD_TOP_LINES:
                        stages = set()      # лист с начала в новой главе без стадии
                continue
            # заголовок, оборванный переносом строки («… на период» + «эксплуатации»)
            nxt = lines[k + 1] if k + 1 < len(lines) else ""
            if nxt and len(nxt) <= 60 and not _NUM_HEAD.match(nxt) and nxt[:1].islower():
                text = f"{text} {nxt}"
            words = _stage_words(_OBJECT_OF_BUILD.sub(" ", text))
            if len(words) == 1:
                run, run_kind, run_level, run_chapter = next(iter(words)), "head", level, chapter
                run_num = num
                run_why = f"заголовок «{num} {text[:60]}» (лист {pno})"
                if seen <= _HEAD_TOP_LINES:
                    # раздел начинается с верха листа (после колонтитула) —
                    # лист целиком в нём, стадия прежнего раздела не считается
                    stages = {run}
                else:
                    stages.add(run)
                    switches += 1
                    if not _data_above(lines[:k]):
                        # над заголовком — сплошной текст (N-ООС объекта А, л. 35);
                        # таблица прежней стадии над ним (объект В, л. 34) — нет
                        opens, opens_why = run, run_why
                why, firm = run_why, False
            elif len(words) == 2:
                run, run_why, run_kind, run_level, run_chapter = "", "", "head", level, chapter
                stages |= words
            elif run_kind == "head" and num != run_num and (level <= run_level or chapter != run_chapter
                                                            or (level == 1 and upper)):
                run, run_why, run_kind = "", "", ""
                if seen <= _HEAD_TOP_LINES:
                    stages = set()          # лист с начала в новом разделе без стадии
        rec = {"stages": stages, "why": why if len(stages) == 1 else "", "firm": firm or not stages}
        if switches == 1 and carried and opens and opens != carried and run == opens \
                and stages == {carried, opens}:
            # лист с концом раздела одной стадии и началом (единственным)
            # раздела другой (N-ООС л. 35: хвост 5.4.8 эксплуатации и «5.5 …
            # в период строительства») — какой раздел на нём начался (span_stage);
            # лист с двумя разделами (5.6.1 эксплуатация + 5.6.2 стройка) — нет
            rec.update(opens=opens, opens_why=opens_why)
        out.append(rec)
    return out


def span_stage(infos: list[dict], first: int, last: int) -> tuple[str, str, bool]:
    """(стадия, почему, твёрдо) листов first..last (1-based): стадия есть,
    только когда КАЖДЫЙ лист отрезка в разделе одной и той же стадии (лист без
    стадии или с обеими — отрезок без стадии: у объекта Б чанк 79–85
    начинается в «2.2 Стадия эксплуатации», а кончается таблицей результатов
    стройки за заголовком главы 3); твёрдо — все листы с твёрдым признаком.
    Первый лист отрезка, на котором кончается раздел прежней стадии и
    начинается раздел новой (opens: N-ООС л. 35 — хвост 5.4.8 и «5.5 … в
    период строительства»), считается листом новой стадии, если отрезок на
    нём не кончается (чанк 35–39 — строительство)."""
    lo, hi = max(1, first), min(len(infos), last)
    if lo > hi:
        return "", "", True
    got: set[str] = set()
    why, firm = "", True
    for p in range(lo, hi + 1):
        inf = infos[p - 1]
        if p == lo < hi and len(inf["stages"]) == 2 and inf.get("opens") in inf["stages"]:
            got, why, firm = {inf["opens"]}, inf.get("opens_why") or "", False
            continue
        if len(inf["stages"]) != 1:
            return "", "", True
        got |= inf["stages"]
        if len(got) > 1:
            return "", "", True
        firm = firm and bool(inf.get("firm", True))
        why = why or inf["why"]
    return next(iter(got)), why, firm


def stage_for_pages(infos: list[dict], first: int, last: int) -> str:
    """Единственная стадия листов first..last (1-based; у каждого листа —
    именно она), иначе "" (см. span_stage)."""
    return span_stage(infos, first, last)[0]


def src_pages(src: str) -> tuple[int, int] | None:
    """Листы из метки чанка «ООС.pdf (листы 88–93)» / «(лист 87)»; None —
    метки нет (весь документ)."""
    m = _SRC_PAGES.search(str(src or ""))
    if not m:
        return None
    a = int(m.group(1))
    b = int(m.group(2) or a)
    return min(a, b), max(a, b)


def _page_infos(doc, pages: list[str]) -> list[dict]:
    """page_stages документа с кэшем на самом объекте (чанков у ООС десятки)."""
    cache = getattr(doc, "_page_stage_cache", None) if doc is not None else None
    if isinstance(cache, tuple) and cache[0] == len(pages):
        return cache[1]
    infos = page_stages(pages)
    if doc is not None:
        try:
            doc._page_stage_cache = (len(pages), infos)
        except Exception:                   # объект без атрибутов — без кэша
            pass
    return infos


def sheet_stage_info(doc, src: str = "") -> tuple[str, str, bool]:
    """(стадия, почему, твёрдо) раздела документа doc (ExtractedDoc:
    pages/text), из которого пришёл чанк src («N-ООС.pdf (листы 88–93)»);
    без метки листов — по всему документу. ("", "", True) — документа нет,
    раздел не определён, не все листы чанка одной стадии. Твёрдо (True) —
    стадия из состава тома / маркера приложения / «ВИД:»; False — из
    нумерованного заголовка текстовой части (совещательная)."""
    if doc is None:
        return "", "", True
    pages = [str(p or "") for p in (getattr(doc, "pages", None) or [])]
    if not pages:
        text = str(getattr(doc, "text", "") or "")
        pages = [text] if text else []
    if not pages:
        return "", "", True
    infos = _page_infos(doc, pages)
    span = src_pages(src) or (1, len(pages))
    return span_stage(infos, *span)


def sheet_stage(doc, src: str = "") -> tuple[str, str]:
    """(стадия, почему) раздела документа doc для чанка src — см.
    sheet_stage_info (без признака твёрдости)."""
    st, why, _firm = sheet_stage_info(doc, src)
    return st, why


def _ref_name(code: str) -> str:
    """Наименование вещества по справочникам (перечень ставок, substances.json)."""
    try:
        from ecodoc.core.refdata import official_air, substances
        name = str(official_air().get(code) or "")
        if name:
            return name
        for r in substances():
            if str(r.get("code") or "") == code and r.get("medium", "air") == "air":
                return str(r.get("name") or "")
    except Exception:                       # справочники необязательны
        pass
    return ""


def norm_number(raw: str, type_code: int | None) -> str:
    """Номер ИЗАВ из печатного: четырёхзначный — как есть («0001», «6501»);
    короткий без нулей — по типу УПРЗА: организованный (точечный, линейный,
    совокупность точечных, свеча) → «0001», неорганизованный (площадной,
    автомагистраль, полигон, передвижной) → «6001». Длиннее четырёх знаков —
    как есть."""
    s = str(raw or "").strip()
    if not s.isdigit():
        return s
    if len(s) >= 4:
        return s
    n = int(s)
    if type_code in _ORGANIZED_TYPES or type_code is None:
        return f"{n:04d}"
    return f"{6000 + n:04d}" if n < 1000 else s


def _ecolog_head_ahead(fl: _Flat, i: int) -> bool:
    """За заголовком «Параметры источников выбросов» в пределах _HEAD_WINDOW
    строк идёт шапка Эколога (не меньше двух её признаков: «Учет:», «при
    расч.», «Вар. Тип», «№ пл.:», «Код в-ва») — это выгрузка УПРЗА, а не
    собственная таблица ООС с тем же названием."""
    hits: set[int] = set()
    for k in range(i + 1, min(len(fl), i + 1 + _HEAD_WINDOW)):
        s = fl.lines[k].strip()
        if not s:
            continue
        if _TABLE_HEAD.match(s):
            break
        for n, rx in enumerate(_ECOLOG_HEAD):
            if rx.match(s):
                hits.add(n)
        if len(hits) >= 2:
            return True
    return False


def _parse_source_head(fl: _Flat, i: int) -> tuple[dict, int] | None:
    """Шапка источника с позиции i: номер, наименование (1–8 строк: узкая
    колонка Эколога рвёт длинные имена), «Вар.», «Тип» — первая пара малых
    целых (тип 1–12) после номера. Строки штампа на краю листа пропускаются.
    Возвращает (запись, индекс строки после типа) или None."""
    lines = fl.lines
    if i >= len(lines):
        return None
    m = _SRC_NUM.match(lines[i].strip())
    if not m:
        return None
    number_raw = m.group(1)
    name_lines = [m.group(2).strip()] if m.group(2) else []
    j = i + 1
    var = typ = None
    while j < len(lines) and len(name_lines) <= _MAX_NAME_LINES:
        ln = lines[j].strip()
        mm = _VAR_TYPE_ONE.match(ln)
        if mm and 1 <= int(mm.group(2)) <= 12:
            var, typ = int(mm.group(1)), int(mm.group(2))
            j += 1
            break
        if _SMALL_INT.match(ln) and j + 1 < len(lines) and _SMALL_INT.match(lines[j + 1].strip()) \
                and 1 <= int(lines[j + 1].strip()) <= 12:
            var, typ = int(ln), int(lines[j + 1].strip())
            j += 2
            break
        if not ln or _SUB_HEAD.match(ln) or _MARK.match(ln):
            return None
        if _STAMP.match(ln) or _PAGE_JUNK.match(ln) or (fl.page_number_like(j, ln) and name_lines):
            j += 1
            continue
        name_lines.append(ln)
        j += 1
    if typ is None or not name_lines:
        return None
    name = re.sub(r"\s+", " ", " ".join(name_lines)).strip()
    name = _NAME_PREFIX.sub("", name).strip() or name
    return ({"number_raw": number_raw, "number": norm_number(number_raw, typ),
             "name": name, "variant": var, "type_code": typ,
             "type": TYPES.get(typ, str(typ))}, j)


def _parse_params(fl: _Flat, i: int) -> tuple[dict, int]:
    """Числовые графы источника до подтаблицы веществ / следующего источника.
    Токены: числа, прочерки, пустые ячейки (пустые строки); штамп и слова на
    краю листа пропускаются, номер листа на краю отбрасывается. 14 токенов —
    позиционно по шапке; иначе — без пустых; 15 с одним номером листа —
    без него; иначе надёжны только высота (первая графа) и координаты
    (последние четыре), остальное пусто с пометкой."""
    lines = fl.lines
    toks: list[str] = []
    pn: list[int] = []                      # позиции токенов-«номеров листа»
    j = i
    while j < len(lines) and j < i + _MAX_PARAM_LINES:
        s = lines[j].strip()
        if _SUB_HEAD.match(s) or _TABLE_END.match(s) or _TABLE_HEAD.match(s) or _PLOT.match(s):
            break
        if _MARK.match(s):
            # «-» — и прочерк в графе (отклонение выброса), и метка «источник
            # не учитывается» следующей строки-источника
            if s != "-" or len(toks) >= len(_PARAM_KEYS) \
                    or _parse_source_head(fl, j + 1) is not None:
                break
        if s and fl.junk(j):
            j += 1
            continue
        t = _tokens(s)
        if t is None:
            break                           # слова — это уже не графы
        if len(t) == 1 and t[0] and fl.page_number_like(j, t[0]):
            pn.append(len(toks))
        toks.extend(t)
        j += 1
    params: dict = {k: "" for k in _PARAM_KEYS}
    note = ""
    cand = toks
    if len(cand) != len(_PARAM_KEYS):
        drop = set(pn)
        cand = [t for k, t in enumerate(toks) if t != "" and k not in drop]
        if len(cand) == len(_PARAM_KEYS) + 1 and _INT.match(cand[-1]):
            cand = cand[:-1]                # номер листа после координат
    if len(cand) == len(_PARAM_KEYS):
        for k, t in zip(_PARAM_KEYS, cand):
            params[k] = t
    else:
        nums = [t for t in cand if t]
        if nums:
            params["height"] = nums[0]
        if len(nums) >= 11:
            for k, t in zip(("x1", "y1", "x2", "y2"), nums[-4:]):
                params[k] = t
        note = (f"графы параметров разобраны неуверенно ({len(cand)} ячеек вместо "
                f"{len(_PARAM_KEYS)}): взяты только высота и координаты, остальные графы "
                f"пусты — дозаполните по документу")
    out: dict = {}
    for k in ("height", "diameter", "volume", "speed", "density", "temperature",
              "width", "x1", "y1", "x2", "y2"):
        out[k] = _fmt(_dec(params[k]))
    out["angle"] = params["angle"] if params["angle"] not in ("", "-") else ""
    out["direction"] = params["direction"] if params["direction"] not in ("", "-") else ""
    out["relief"] = _fmt(_dec(params["relief"]))
    if note:
        out["_params_note"] = note
    return out, j


def _skip_sub_head(lines: list[str], i: int) -> int:
    j = i
    while j < len(lines) and j < i + 20 and _SUB_HEAD_WORDS.match(lines[j].strip()):
        j += 1
    return j


def _parse_pollutants(fl: _Flat, i: int) -> tuple[list[dict], int]:
    """Строки подтаблицы веществ: код (4 цифры), наименование (0–n строк,
    у объекта В — все имена блоком после последнего кода), г/с, т/г, F,
    шесть чисел лето/зима. Разорванные «E-» склеиваются; штамп и номер
    листа на краю листа пропускаются (г/с и т/г Эколог печатает с
    запятой — целое на краю листа в их позиции не величина)."""
    lines = fl.lines
    rows: list[dict] = []
    j = i
    cur: dict | None = None
    nums: list[str] = []
    text: list[str] = []
    idle = 0

    def close():
        nonlocal cur, nums, text
        if cur is not None and len(nums) >= 2:
            cur["g_s"] = _fmt(_dec(nums[0]))
            cur["t_year"] = _fmt(_dec(nums[1]))
            cur["name_doc"] = re.sub(r"\s+", " ", " ".join(text)).strip()
            if len(nums) < 9:
                cur["_row_note"] = f"в строке вещества {len(nums)} чисел вместо 9"
            rows.append(cur)
        cur, nums, text = None, [], []

    while j < len(lines):
        s = lines[j].strip()
        if _MARK.match(s) or _TABLE_END.match(s) or _TABLE_HEAD.match(s) or _PLOT.match(s):
            break
        if _SUB_HEAD.match(s):
            close()
            j = _skip_sub_head(lines, j)
            continue
        mc = _CODE.match(s)
        if mc and (cur is None or len(nums) >= 2) and _code_ahead(fl, j + 1):
            close()
            idle = 0
            cur = {"code": mc.group(1)}
            if mc.group(2):
                text.append(mc.group(2).strip())
            j += 1
            continue
        if cur is None:
            # мусор между строками (номер листа, штамп, имена веществ блоком
            # у объекта В); длинный словесный текст — подтаблица кончилась
            if not s or fl.junk(j) or _INT.match(s) or _SUB_HEAD_WORDS.match(s) \
                    or _tokens(s) is not None:
                idle = 0
            else:
                idle += 1
                if idle > _SUB_IDLE_LINES:
                    break
            j += 1
            continue
        if s and (_STAMP.match(s) or _PAGE_JUNK.match(s)):
            j += 1                          # штамп рамки между строками
            continue
        t = _tokens(s)
        if t is None:
            if len(nums) >= 9:
                close()
                continue
            if not nums:
                text.append(s)
            j += 1
            continue
        for tok in t:
            if not tok:
                continue
            if nums and _NUM_CUT.match(nums[-1]):
                nums[-1] = nums[-1] + tok   # «3,0000000E-» + «08»
            elif len(t) == 1 and len(nums) != 2 and fl.page_number_like(j, tok):
                continue                    # номер листа на стыке (не F)
            else:
                nums.append(tok)
        j += 1
        if len(nums) >= 9 and not _NUM_CUT.match(nums[-1]):
            close()
    close()
    return rows, j


def _code_ahead(fl: _Flat, i: int) -> bool:
    """После строки-кода в пределах 10 строк есть число (строка вещества),
    а не следующая шапка источника."""
    lines = fl.lines
    for k in range(i, min(len(lines), i + 10)):
        s = lines[k].strip()
        if _MARK.match(s) or _SUB_HEAD.match(s):
            return False
        t = _tokens(s)
        if t is not None and any(x for x in t):
            return True
    return False


def _sub_head_ahead(fl: _Flat, j: int) -> int | None:
    """Индекс строки «Код в-ва» в пределах _SUB_HEAD_LOOKAHEAD строк после
    граф (между ними бывает штамп/колонтитул), None — подтаблицы нет
    (следующий источник, конец таблицы)."""
    lines = fl.lines
    for k in range(j, min(len(lines), j + _SUB_HEAD_LOOKAHEAD)):
        s = lines[k].strip()
        if _SUB_HEAD.match(s):
            return k
        if _MARK.match(s) or _TABLE_END.match(s) or _TABLE_HEAD.match(s) or _PLOT.match(s):
            return None
    return None


def parse_pages(pages: list[str], notes: list[str] | None = None) -> list[dict]:
    """Все источники из таблиц «Параметры источников выбросов» документа
    (по листам, таблица может переходить с листа на лист). Каждая запись:
    number, number_raw, name, variant, type_code, type, kind, stage, accounted,
    параметры (height, diameter, volume, speed, density, temperature, width,
    angle, direction, relief, x1, y1, x2, y2), pollutants [{code, name,
    name_doc, g_s, t_year}], page. Повторы и варианты не схлопываются — см.
    extract(). В notes (если передан) — строки-источники, которые не
    разобрались (лист и метка), чтобы приём их не потерял молча."""
    cleaned = _clean_pages(pages)
    fl = _Flat(cleaned)
    lines = fl.lines
    out: list[dict] = []
    i = 0
    in_table = False
    stage = ""
    last_hit = 0
    infos: list[dict] | None = None     # стадии листов по разделам (запасной признак)
    while i < len(lines):
        s = lines[i].strip()
        if _TABLE_HEAD.match(s):
            if _ecolog_head_ahead(fl, i):
                in_table = True
                stage, boundary = _stage_before_info(cleaned, fl.page_of[i] - 1, fl.idx_of[i])
                if not stage and not boundary:
                    # шапки «ВИД:» и короткого заголовка рядом нет — стадия
                    # раздела, которому принадлежит лист (состав тома,
                    # «ПРИЛОЖЕНИЕ N»); за границей «ВИД: N, Существующее
                    # положение» стадия пустая, запасной признак не ищется
                    if infos is None:
                        infos = page_stages(pages)
                    stage = stage_for_pages(infos, fl.page_of[i], fl.page_of[i])
                last_hit = i
            else:
                in_table = False            # собственная таблица ООС
            i += 1
            continue
        if not in_table:
            i += 1
            continue
        if _TABLE_END.match(s) or i - last_hit > _TABLE_IDLE:
            in_table = False
            i += 1
            continue
        mark = _MARK.match(s)
        start = i + 1 if mark else i
        head = _parse_source_head(fl, start) if (mark or _SRC_NUM.match(s)) else None
        if head is None:
            if mark and notes is not None and start < len(lines) \
                    and _SRC_NUM.match(lines[start].strip()) \
                    and (mark.group(1) != "-" or _tokens(lines[start].strip()) is None):
                notes.append(f"лист {fl.page_of[i]}: строка-источник после метки «{mark.group(1)}» "
                             f"(«{lines[start].strip()[:30]}») не разобрана — источник не взят, "
                             f"проверьте таблицу УПРЗА")
            i += 1
            continue
        rec, j = head
        rec["accounted"] = mark.group(1) if mark else ""
        rec["stage"] = stage
        rec["page"] = fl.page_of[start]
        params, j = _parse_params(fl, j)
        rec.update(params)
        polls: list[dict] = []
        k = _sub_head_ahead(fl, j)
        if k is not None:
            polls, j = _parse_pollutants(fl, k)
        rec["pollutants"] = polls
        out.append(rec)
        last_hit = j
        i = j
    return out


def _poll_key(p: dict) -> tuple:
    return (p.get("code"), p.get("g_s"), p.get("t_year"))


def _same_polls(a: list[dict], b: list[dict]) -> bool:
    return sorted(_poll_key(p) for p in a) == sorted(_poll_key(p) for p in b)


def extract(doc, notes: list[str] | None = None) -> list[dict]:
    """Источники выбросов документа (ExtractedDoc: pages/text/path) в
    формате extra.emission_sources: один и тот же (стадия, номер, вариант),
    напечатанный несколько раз, — одна запись (листы в pages); несколько
    вариантов одного номера — вариант с наименьшим «Вар.» основной, остальные
    в variants с пометкой. Пусто, если таблиц УПРЗА в документе нет.
    notes — список для замечаний разбора (см. parse_pages)."""
    if doc is None:
        return []
    text = getattr(doc, "text", "") or ""
    if not re.search(r"Параметры источников выбросов", text):
        return []
    pages = list(getattr(doc, "pages", None) or []) or [text]
    recs = parse_pages(pages, notes)
    from ecodoc.core.sanitize_sources import number_kind
    by_key: dict = {}
    order: list = []
    for r in recs:
        polls = []
        for p in r["pollutants"]:
            name = _ref_name(p["code"]) or p.get("name_doc") or ""
            q = {"code": p["code"], "name": name, "g_s": p["g_s"], "t_year": p["t_year"]}
            if p.get("name_doc") and p["name_doc"] != name:
                q["name_doc"] = p["name_doc"]
            if p.get("_row_note"):
                q["_row_note"] = p["_row_note"]
            polls.append(q)
        r["pollutants"] = polls
        r["kind"] = number_kind(r["number"]) or (
            "организованный" if r["type_code"] in _ORGANIZED_TYPES else "неорганизованный")
        r["pages"] = [r["page"]]
        key = (r["stage"], r["number"], r["variant"])
        first = by_key.get(key)
        if first is None:
            by_key[key] = r
            order.append(key)
            continue
        if r["page"] not in first["pages"]:
            first["pages"].append(r["page"])
        if not _same_polls(first["pollutants"], r["pollutants"]):
            first.setdefault("alt_prints", []).append(
                {"page": r["page"], "pollutants": r["pollutants"]})
            first["_alt_note"] = (f"тот же источник на листе {r['page']} напечатан с другими "
                                  f"числами — взята первая печать (лист {first['page']})")
    # варианты одного номера в одной стадии
    out: list[dict] = []
    seen: set = set()
    for key in order:
        stage, num, var = key
        if (stage, num) in seen:
            continue
        seen.add((stage, num))
        group = sorted((k for k in order if k[0] == stage and k[1] == num),
                       key=lambda k: (k[2] is None, k[2] or 0))
        main = by_key[group[0]]
        for k in group[1:]:
            v = by_key[k]
            main.setdefault("variants", []).append(
                {"variant": v["variant"], "page": v["page"], "pollutants": v["pollutants"],
                 "name": v["name"]})
        if len(group) > 1:
            main["_variant_note"] = (
                f"в таблице УПРЗА у источника №{num} несколько вариантов расчёта "
                f"(Вар. {', '.join(str(k[2]) for k in group)}) — в отчётность взят вариант "
                f"{main['variant']}, остальные сохранены в variants")
        out.append(main)
    return out


# ── слияние в базу ───────────────────────────────────────────────────────
def _src_label(docname: str, pages: list[int]) -> str:
    pages = sorted(set(pages))
    if not pages:
        return docname
    if len(pages) == 1:
        return f"{docname} (лист {pages[0]})"
    return f"{docname} (листы {pages[0]}–{pages[-1]})"


def _is_text(rec) -> bool:
    return isinstance(rec, dict) and rec.get("_method") == "text"


_COPY_KEYS = ("number", "number_raw", "name", "variant", "type_code", "type", "kind",
              "accounted", "height", "diameter", "volume", "speed", "density", "temperature",
              "width", "angle", "direction", "relief", "x1", "y1", "x2", "y2",
              "page", "pages", "variants", "_variant_note", "alt_prints", "_alt_note",
              "_params_note")


def merge_into(ctx, recs: list[dict], docname: str, rep=None,
               notes: list[str] | None = None) -> dict:
    """Записи парсера → ctx.extra['emission_sources'] (тем же санитаром, что
    и ИИ-записи: check_source, normalize_pollutants, find_duplicate), с
    _method="text" и source по виду документа («ООС»/«НДВ»/учёт).

    Источник без единой строки веществ не принимается (у выгрузки УПРЗА у
    каждого ИЗАВ есть подтаблица веществ — пустая значит «не разобрано»),
    замечания разбора (notes из extract) уходят в сомнения отчёта.

    Дубль (тот же номер и стадия):
      * ИИ-запись ЭТОГО ЖЕ документа — текст главнее: номер, имя, параметры
        и вещества заменяются табличными; вещества ИИ, которых в таблице нет,
        не берутся (сомнение в отчёте); так же — ИИ-запись ДРУГОГО документа,
        кроме явно учётного (ss.table_replaces_ai; Х-304, ЗП-5: итог не
        зависит от порядка приёма «ИИ → таблица» / «таблица → ИИ»);
      * повторное чтение той же таблицы: вещества записи, которых в строке
        нет и которые не помечены законно долитыми (_from_doc), снимаются в
        сомнения (ss.table_foreign_extras; лечение старых баз, Х-304);
      * запись другого документа (инвентаризация, ПЭК, ручной ввод, таблица
        УПРЗА второго экземпляра ООС / НДВ) — как раньше: доливаются
        недостающие вещества и единицы; метка происхождения учётной записи
        (инвентаризация, ПЭК) не меняется — иначе учётный источник
        становился «проектным» и выпадал из массы (ревью пачки 5, критично).
    После приёма ИИ-записи этого же документа, не подтверждённые таблицей
    (sanitize_sources.absorb_ai_orphans), уходят из базы в сомнения, их
    массы пересчитываются (пачка 6, зона G).
    Возвращает {'added', 'merged', 'rep'}."""
    from ecodoc.ai.analyzer import (Accepted, ExtractionReport, Rejected, _apply_air_rebuild,
                                    _doc_kind)
    from ecodoc.core import sanitize_sources as ss
    if rep is None:
        rep = ExtractionReport()
    for note in notes or []:
        rep.doubts.append(Rejected("источник выбросов (таблица УПРЗА)", "строка таблицы", note,
                                   docname))
    if not recs:
        return {"added": 0, "merged": 0, "rep": rep}
    if ss.is_noise_document(docname, ""):
        rep.rejected.append(Rejected("источники выбросов (таблица УПРЗА)", f"{len(recs)} зап.",
                                     "документ — том «Защита от шума» / акустический расчёт", docname))
        return {"added": 0, "merged": 0, "rep": rep}
    kind_doc, project = _doc_kind(docname)
    origin = ss.source_label(kind_doc, project, docname)
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    store = ctx.extra.setdefault("emission_sources", [])
    added = merged = 0
    orphans: list[str] = []                 # вещества ИИ, которых в таблице нет
    # Х-304 (зона SS, ЗП-5): вещества всех строк таблицы с тем же № ИЗАВ —
    # лечение старых баз сверяет запись с ними, а не с одной строкой
    row_polls: dict = {}
    for r in recs:
        row_polls.setdefault(r.get("number"), []).extend(
            p for p in r.get("pollutants") or [] if isinstance(p, dict))
    for r in recs:
        src = _src_label(docname, r.get("pages") or [r.get("page")])
        num, name, stage = r["number"], r["name"], r.get("stage") or ""
        polls, notes_p = ss.normalize_pollutants(r.get("pollutants"))
        for note in notes_p:
            rep.doubts.append(Rejected(f"источник №{num}: вещество", note.split(":")[0], note, src))
        if not polls:
            rep.rejected.append(Rejected(
                "источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                "в таблице УПРЗА у источника не прочитано ни одной строки веществ — строка "
                "не разобрана (у выгрузки Эколога у каждого ИЗАВ есть подтаблица веществ); "
                "источник не заведён, проверьте документ", src))
            continue
        v = ss.check_source(num, name, polls, r.get("kind"))
        if not v.ok:
            rep.rejected.append(Rejected("источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                                         v.reason, src))
            continue
        if v.suspect and v.reason:
            rep.doubts.append(Rejected("источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                                       v.reason, src))
        label = f"№{num} {name} ({len(polls)} ЗВ" + (f", {stage}" if stage else "") \
            + (f", {origin}" if origin else "") + ")"
        for key in ("_variant_note", "_alt_note", "_params_note"):
            if r.get(key):
                rep.doubts.append(Rejected("источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                                           r[key], src))
        if r.get("number_raw") and r["number_raw"] != num:
            rep.doubts.append(Rejected(
                "источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                f"в таблице УПРЗА номер напечатан как «{r['number_raw']}» — по типу источника "
                f"({r.get('type')}) записан №{num} (нумерация по Порядку № 871: организованные "
                f"0001–5999, неорганизованные 6001–9999)", src))
        if r.get("accounted") == "-":
            rep.doubts.append(Rejected(
                "источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                "в расчёте рассеивания источник помечен «-» (не учитывается) — проверьте, "
                "действующий ли это ИЗАВ", src))
        item = {k: r[k] for k in _COPY_KEYS if k in r}
        item.update({"number": num, "name": name, "stage": stage, "source": origin,
                     "pollutants": polls, "_src": src, "_method": "text",
                     "_stage_from": ss.STAGE_FROM_DOC if stage else ""})
        dup, num2 = ss.find_duplicate(store, num, name, stage)
        if dup is None:
            store.append(item)
            added += 1
            rep.accepted.append(Accepted("источник выбросов → extra.emission_sources (таблица УПРЗА)",
                                         label, src))
            continue
        same_doc = ss.doc_of(dup.get("_src")) == ss.doc_of(src)
        if _is_text(dup):
            # Х-304 (зона SS, ЗП-5): повторное чтение той же таблицы — вещества
            # записи, которых в строке таблицы нет и которые не помечены как
            # законно долитые (_from_doc), — наследство старых баз (0301 ИИ
            # «ООС.2.pdf» у 0001–0003 объекта В): снять в сомнения
            gone, kept = (ss.table_foreign_extras(dup, polls + row_polls.get(num, []), store)
                          if same_doc else ([], []))
            ss.merge_into(dup, {"pollutants": polls, "stage": stage,
                                "_src": src, "_method": "text"})
            rep.doubts.append(Rejected(
                "источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                f"тот же источник уже взят из таблицы УПРЗА ({dup.get('_src') or '—'}) — "
                f"вторая запись не заведена, недостающее долито", src))
            if gone:
                codes = ", ".join(str(p.get("code") or p.get("name") or "") for p in gone[:6])
                orphans.extend(str(p.get("code") or "") for p in gone)
                rep.doubts.append(Rejected(
                    "источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                    f"у источника в базе были вещества {codes}, которых нет в строке таблицы "
                    f"УПРЗА — долиты раньше другим документом (ИИ); сняты (таблица главнее), "
                    f"проверьте документ", src))
            if kept:
                codes = ", ".join(str(p.get("code") or p.get("name") or "") for p in kept[:6])
                rep.doubts.append(Rejected(
                    "источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                    f"у источника в базе есть вещества {codes}, которых нет в строке таблицы "
                    f"УПРЗА — оставлены: в базе есть учётные документы (инвентаризация, ПЭК), "
                    f"вещество могло прийти из них; если нет — уберите вручную", src))
        elif same_doc or ss.table_replaces_ai(dup, src):
            # ИИ-запись того же документа или другого, не учётного (Х-304,
            # зона SS, ЗП-5: итог не зависит от порядка приёма): таблица главнее
            have = {ss.norm_code(p.get("code")) for p in polls}
            extra_ai = [p for p in (dup.get("pollutants") or [])
                        if isinstance(p, dict) and ss.norm_code(p.get("code")) not in have]
            old_name = str(dup.get("name") or "")
            old_doc = ss.doc_of(dup.get("_src"))
            dup.update(item)
            dup["_src_ai"] = dup.get("_src_ai") or ""
            if extra_ai:
                codes = ", ".join(str(p.get("code") or p.get("name") or "") for p in extra_ai[:6])
                orphans.extend(str(p.get("code") or "") for p in extra_ai)
                whose = "этого документа" if same_doc else f"другого документа («{old_doc}»)"
                rep.doubts.append(Rejected(
                    "источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                    f"у ИИ-записи {whose} были вещества {codes}, которых нет в "
                    f"таблице УПРЗА — не взяты (таблица главнее); проверьте документ", src))
            rep.accepted.append(Accepted(
                "источник выбросов → extra.emission_sources (таблица УПРЗА)",
                label + (f"; заменена ИИ-запись «{old_name[:40]}»" if old_name and
                         ss.norm_name(old_name) != ss.norm_name(name) else "; заменена ИИ-запись")
                + ("" if same_doc else f" документа «{old_doc}»"),
                src))
        else:
            ss.merge_into(dup, {"pollutants": polls, "stage": stage})
            for k in ("height", "diameter", "volume", "speed", "temperature", "width",
                      "x1", "y1", "x2", "y2"):
                if item.get(k) and not dup.get(k):
                    dup[k] = item[k]
            # метка происхождения: учётная запись (инвентаризация, ПЭК) своей
            # метки не теряет — иначе она становилась «ООС» и выпадала из масс
            ss.adopt_origin(dup, origin)
            rep.doubts.append(Rejected(
                "источник выбросов (таблица УПРЗА)", f"№{num} {name}",
                f"источник №{num} уже есть в базе из «{ss.doc_of(dup.get('_src')) or '—'}» "
                f"(«{str(dup.get('name') or '')[:40]}») — вещества и параметры из таблицы "
                f"УПРЗА долиты, где было пусто; числа другого документа не заменены"
                + ("" if ss.is_project_mass(dup.get("source")) or not origin else
                   f"; запись осталась учётной (не «{origin}»), массы считаются по ней"), src))
        merged += 1
    # ИИ-записи ЭТОГО документа, которые таблица не подтвердила (нет ИЗАВ с
    # таким номером и стадией; «604 Строительная площадка» с именем
    # табличного 6001 — в него), из базы уходят в сомнения: порядок приёма
    # «ИИ → таблица» даёт тот же итог, что «таблица → ИИ» (пачка 6, зона G:
    # техника 0002–0008 объекта А и 6002–6010 объекта Б, «6003 …
    # (Газель)» объекта В оставались в базе и в массах рядом с таблицей)
    dropped_ai = 0
    for entry in ss.absorb_ai_orphans(store, docname):
        rep.doubts.append(Rejected("источник выбросов (ИИ, таблица УПРЗА)", entry["label"],
                                   entry["reason"], entry["src"]))
        # коды, ушедшие с записью (у слитой — вещества, которых в таблице у
        # двойника нет): их авто-массы тоже снимаются (ревью пачки 6: 0703
        # слитой «604» оставался при порядке «ИИ → таблица»)
        orphans.extend(entry["codes"])
        if not entry["merged"]:
            dropped_ai += 1
    if added or merged or dropped_ai:
        ss.assign_stages(store)
        _apply_air_rebuild(ctx, rep, docname)
        # масса, заведённая пересчётом по заменённой или снятой ИИ-записи, без
        # которой вещества нет ни у одного источника, — убирается (иначе 0703
        # ИИ оставался в массах после замены таблицей; ревью пачки 5)
        for code, mass in ss.drop_orphan_auto_masses(ctx, orphans):
            rep.rejected.append(Rejected(
                "вещество (воздух)", f"{code} — {mass} т/год",
                "масса была посчитана по ИИ-записи, которую заменила или сняла таблица УПРЗА; в "
                "таблице этого вещества нет ни у одного источника — из масс убрано", docname))
    return {"added": added, "merged": merged, "rep": rep}


def render_lines(recs: list[dict], docname: str) -> list[str]:
    out = []
    for r in recs:
        st = f", {r['stage']}" if r.get("stage") else ", стадия не определена"
        pages = r.get("pages") or [r.get("page")]
        out.append(f"  ▸ {docname} (лист {pages[0]}) — №{r['number']} {r['name'][:50]}: "
                   f"{len(r.get('pollutants') or [])} ЗВ, тип {r.get('type_code')} "
                   f"({r.get('type')}), H={r.get('height') or '—'} м{st}"
                   + (f"; варианты {len(r['variants']) + 1}" if r.get("variants") else ""))
    return out


__all__ = ["extract", "parse_pages", "merge_into", "render_lines", "norm_number", "TYPES",
           "page_stages", "stage_for_pages", "span_stage", "sheet_stage", "sheet_stage_info",
           "src_pages"]
