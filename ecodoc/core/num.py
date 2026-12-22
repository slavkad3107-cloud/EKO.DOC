"""Общий формат чисел: обычная десятичная запись — без экспоненты и без
потери значащих цифр (ПЛ-226; пункты очереди Х-60, Х-86).

Почему отдельный модуль. str(Decimal) у малых чисел даёт экспоненту:
str(Decimal("0.0000009")) — «9E-7», у «нормализованных» круглых —
str(Decimal("350").normalize()) — «3.5E+2»; str(float) — «9e-07». Такая
запись уходила в базу площадки (context.json — serialize._enc, и так же
показывалась в поле формы после «Взять «0.0000009»»), в XML форм отчётности
(render/xmlutil.el: <Масса>9E-7</Масса>), а число в ячейке Excel с форматом
«Общий» показывается «9E-07». Каркасы томов НДС / СЗЗ печатали числа
выгрузки «Эколога» через str() — с точкой (Х-86).

Все выводы числа строкой идут через этот модуль:

* plain(v) — запись для базы и XML: точка, без экспоненты; хвостовые нули
  Decimal сохраняются, как записал пользователь («1.50» → «1.50»,
  «9E-7» → «0.0000009», «3.5E+2» → «350»); float — до 15 значащих цифр
  (точность Excel: хвост двоичного представления суммы — 1e-07 + 1.2e-06
  = 1.2999999999999998e-06 — не печатается);
* plain_decimal(v) — то же без хвостовых нулей («350.00» → «350»), «-0» →
  «0» (intake.candidates.plain_decimal и core.docx_base._plain — обёртки);
* doc(v) — число для документа: plain_decimal с запятой («0,0000009»);
  doc_text(v) — то же и для числа, пришедшего строкой с точкой («12.5» →
  «12,5»); сложное оформление (знаки после запятой, прочерк) —
  core.docx_base.num, он тоже без экспоненты;
* xlsx_plain(wb) — ячейкам с числом в формате «Общий», которые Excel
  показал бы с экспонентой, ставит формат с нужным числом знаков
  («0,0000009»); значение ячейки — то же число.

Не число (текст, дата, «—») возвращается как есть (str).

Здесь же — разбор признака «да / нет» из формы и JSON (flag): True / False /
None одним правилом для перечисленных в его докстринге потребителей (было —
по своей копии в расчёте и проверка «is False» в календаре); признак системы
2-ТП (водхоз) — исключение со своими словами (см. flag)."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

#: |число| меньше — формат «Общий» Excel может показать его с экспонентой
#: («9E-07»; уже 0,00001 показывается «1E-05»)
_XLSX_SMALL = Decimal("0.001")
#: |число| не меньше — «Общий» показывает экспоненту у 12-значных и длиннее
_XLSX_LARGE = Decimal("1E11")
#: больше знаков после запятой формат Excel не держит (30 — его предел)
_XLSX_MAX_DIGITS = 30


def to_decimal(value) -> Decimal | None:
    """Decimal из числа или строки-числа («0,0000009», «9E-7», «1 234,5»);
    не число, bool, NaN / бесконечность — None. float — по кратчайшей записи
    repr (9e-07 → 9E-7, а не 8.99999999999999959…E-7; 40.0 → «40.0»), но не
    больше 15 значащих цифр (точность Excel): сумма малых масс 1e-07 +
    1.2e-06 → 0.0000013, а не 0.0000012999999999999998 (ревью ЗП-2 NUM № 1)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        d = value
    elif isinstance(value, int):
        d = Decimal(value)
    elif isinstance(value, float):
        try:
            d = Decimal(repr(value))
            if d.is_finite() and len(d.as_tuple().digits) > 15:
                # больше 15 значащих — хвост двоичного представления: до 15
                # (запись «40.0» / «0.0» без хвоста остаётся как была — XML форм)
                d = Decimal(format(value, ".15g"))
        except InvalidOperation:
            return None
    else:
        s = str(value).strip().replace("\xa0", "").replace(" ", "").replace(",", ".")
        if not s:
            return None
        try:
            d = Decimal(s)
        except InvalidOperation:
            return None
    return d if d.is_finite() else None


def plain(value) -> str:
    """Запись числа для базы и XML: точка, без экспоненты, значащие цифры и
    хвостовые нули Decimal — как есть («9E-7» → «0.0000009», «1.50» →
    «1.50», «3.5E+2» → «350»). int — как есть; float — до 15 значащих цифр
    (to_decimal); строка с экспонентой («9E-7») переписывается, прочая
    строка — как есть (запятая не меняется); None — «»; ноль без знака
    («-0E-7» → «0.0000000»)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        s = value.strip()
        if "e" not in s.lower() or not _looks_numeric(s):
            return value
        d = to_decimal(s)
        return _f(d) if d is not None else value
    d = to_decimal(value)
    if d is None:
        return str(value)
    return _f(d)


def _f(d: Decimal) -> str:
    """format(d, "f") — у нуля без знака («-0E-7» давал «-0.0000000»)."""
    return format(d.copy_abs() if d == 0 else d, "f")


def plain_decimal(value) -> str:
    """Число обычной записью, без хвостовых нулей и БЕЗ экспоненты: «350.00»
    → «350», «9E-7» → «0.0000009», «-0» → «0». Не число — str как есть."""
    d = to_decimal(value)
    if d is None:
        return "" if value is None else str(value)
    if d == 0:
        return "0"
    s = format(d.normalize(), "f")
    return "0" if s in ("-0", "") else s


def doc(value, empty: str = "") -> str:
    """Число для документа: без экспоненты, без хвостовых нулей, с запятой
    («0,0000009», «179,2», «350»). float — до 15 значащих цифр (точность
    Excel: 5.594999999999999 → «5,595», 9e-07 → «0,0000009»). Строка с
    экспонентой («9E-07») переписывается; прочая строка (текст, дата, «—»,
    номер «0001», число текстом) — как есть; None / пусто — empty."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return empty
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, str):
        s = value.strip()
        if "e" not in s.lower() or not _looks_numeric(s):
            return value
        d = to_decimal(s)
    else:
        d = to_decimal(value)          # float — 15 значащих цифр
    if d is None:
        return str(value)
    return plain_decimal(d).replace(".", ",")


def doc_text(value, empty: str = "") -> str:
    """Ячейка документа из базы / выгрузки: число — как doc (запятая, без
    экспоненты), и число, пришедшее СТРОКОЙ с точкой («12.5» — объём выпуска
    из базы, текстовая ячейка выгрузки «Эколога»), — с запятой, как записано
    («12.50» → «12,50»; ревью ЗП-2 NUM № 3: doc отдавал такую строку как
    есть). Номер «0001», код «0301», дата «12.05.2025», «4.1.1», текст — как
    есть."""
    if isinstance(value, str):
        s = value.strip()
        if s and "e" not in s.lower() and "." in s and _looks_numeric(s):
            return s.replace(".", ",")
    return doc(value, empty)


def sig(value, digits: int, comma: bool = True) -> str:
    """digits значащих цифр без экспоненты: f"{v:.4g}" давал «1e-05» у малой
    концентрации и «1e+05» у K отхода I класса (ПЛ-226); здесь 0,00001234 →
    «0,00001234», 123456,7 → «123500». comma=False — с точкой (служебный
    текст). Не число — str как есть, None — «»."""
    d = to_decimal(value)
    if d is None:
        return "" if value is None else str(value)
    if d == 0:
        return "0"
    s = plain_decimal(Decimal(format(d, f".{max(1, int(digits))}g")))
    return s.replace(".", ",") if comma else s


#: записи признака «да / нет» из формы окна и ручного JSON базы (без регистра,
#: без пробелов по краям); правило — то же, что у декларации НВОС (calc._flag)
FLAG_TRUE = ("1", "true", "да", "yes", "y", "on")
FLAG_FALSE = ("0", "false", "нет", "no", "n", "off")


def flag(value) -> bool | None:
    """Признак «да / нет» из формы окна и ручного JSON: True / False / None
    (пусто, не распознано — решает вызывающий). bool — как есть; число и
    строка — по записи без регистра и пробелов по краям: «1», «true», «да»,
    «yes», «y», «on» → True; «0», «false», «нет», «no», «n», «off» → False
    (окно и ручная правка JSON сохраняют «нет» / «да» строкой — проверка
    «is False» такой признак не видела); прочее («может», «», 2) — None.

    Потребители этого правила: обязанности календаря (calendar/engine),
    применимость (core/applicability), декларация о составе сточных вод
    (development/ww_declaration), расчёт декларации НВОС
    (reports/declaration_nvos/calc._flag — то же правило) и переключатели
    отчёта ПЭК (reports/pek/report._flag).

    Исключение — признак системы в 2-ТП (водхоз)
    (reports/tp2_water/report._flag): у него свои слова («есть», «имеется»,
    «предусмотрена» / «отсутствует», «не предусмотрена»), а «1» / «0» в той
    же графе — объём, а не признак; к flag его не сводить."""
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    s = str(value).strip().lower()
    if s in FLAG_TRUE:
        return True
    if s in FLAG_FALSE:
        return False
    return None


def _looks_numeric(s: str) -> bool:
    """Строка — целиком число (а не дата «12.05.2025», код «4.1.1», «12 м»)."""
    import re
    t = s.strip().replace("\xa0", "").replace(" ", "")
    return bool(re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d{1,3})?", t))


def xlsx_number_format(value) -> str | None:
    """Формат ячейки Excel для числа, которое формат «Общий» показал бы с
    экспонентой (|v| < 0,001 или ≥ 1E11): «0.0000000» — столько знаков после
    запятой, сколько у числа (9e-07 → «0,0000009»; разделитель — по языку
    Excel). Остальные числа и не числа — None (формат не меняется)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    d = to_decimal(value)
    if d is None or d == 0:
        return None
    a = abs(d)
    if _XLSX_SMALL <= a < _XLSX_LARGE:
        return None
    s = plain_decimal(d)
    frac = s.partition(".")[2]
    digits = min(len(frac), _XLSX_MAX_DIGITS)
    return "0." + "0" * digits if digits else "0"


def xlsx_fixed_format(value, fmt: str) -> str:
    """Фиксированный формат графы («0.000000» — т, 6 знаков) для числа, у
    которого знаков после запятой больше: формат расширяется до числа знаков
    значения (0,0000009 т в графе «0.000000» показалась бы «0,000001» —
    потеря значащей цифры; ПЛ-226). Не число / формат не вида «0.000» — fmt
    как есть."""
    import re
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return fmt
    m = re.fullmatch(r"0\.(0+)", fmt or "")
    if not m:
        return fmt
    d = to_decimal(format(value, ".15g") if isinstance(value, float) else value)
    if d is None or d == 0:
        return fmt
    need = min(len(plain_decimal(d).partition(".")[2]), _XLSX_MAX_DIGITS)
    return "0." + "0" * need if need > len(m.group(1)) else fmt


def xlsx_plain(wb) -> int:
    """Всем листам книги openpyxl: числу в формате «Общий», которое Excel
    показал бы с экспонентой («9E-07»), — формат с нужным числом знаков
    (xlsx_number_format). Значение ячейки не меняется. Ответ — сколько
    ячеек переоформлено."""
    n = 0
    for ws in getattr(wb, "worksheets", []):
        for row in ws.iter_rows():
            for c in row:
                v = getattr(c, "value", None)
                if v is None or isinstance(v, (str, bool)):
                    continue
                if str(getattr(c, "number_format", "General") or "General") != "General":
                    continue
                fmt = xlsx_number_format(v)
                if fmt:
                    c.number_format = fmt
                    n += 1
    return n
