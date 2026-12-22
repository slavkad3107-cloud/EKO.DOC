"""Расчёт платы за НВОС.

Плата по каждой позиции:
    плата = масса × ставка × Кинд × Кполоса × Кдоп

где Кполоса — коэффициент за нормативную «корзину» (в пределах норматива /
лимита / сверх), Кинд — коэффициент индексации ставок, Кдоп — прочие
коэффициенты (территория, специальные коэффициенты за отходы).

Основание: ст. 16.3 ФЗ-7 «Об охране окружающей среды», ПП РФ №913 (ставки),
ПП РФ №255 (правила исчисления). Числа берутся из data/*.json — проверяйте
ставки и коэффициент индексации перед сдачей.

Выбросы (ЗП3-8): перечень веществ и масса — сводка отчётной стадии
development/air_inventory.substance_totals (та же, что у инвентаризации, НДВ,
2-ТП (воздух) и ПЭК), а не все записи вкладки ВЫБРОСЫ: запись вкладки даёт
веществу только корзины лимит / сверх (если их не помечает признак испорченной
базы sanitize_sources.ai_pollutant_suspects), коэффициент территории и признак
ПНГ. Вещества воздуха без кода (кроме позиций ставок без кода), вне сводки
отчётной стадии и помеченные признаком, а также помеченные признаком записи
сбросов в плату не идут — названы в warnings «в плату не включено: …», и
декларация выходит только ЧЕРНОВИК_ (draft_reasons). Раньше фон и доли ПДК
таблиц ООС, записанные прежним автоприёмом как т/год без кода, получали ставку
по наименованию (объект А: «Взвешенные вещества» 320 т → 20 960 руб.).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from ecodoc.core import num, places, sanitize, waste_agg
from ecodoc.core.models import Medium, ReportContext
from ecodoc.core.money import D, fmt_money, money
from ecodoc.core.refdata import coefficients, rates_nvos


# Разделы расчёта по форме декларации. Р1–Р9 — Приказ № 1043 в ред. № 241
# от 29.04.2025 (за 2025 год); Р10 (искусственные грунты, признанные отходами)
# появился в форме Приказа Минприроды от 01.04.2026 № 182 — она применяется
# с 01.09.2026, т.е. начиная с декларации за 2026 год. Какие разделы печатать,
# решает report.py по отчётному году; расчёт держит все десять, чтобы плата
# по «грунтовым» отходам не терялась в общем итоге.
SECTIONS = {
    "Р1": "Выбросы ЗВ в атмосферу стационарными источниками",
    "Р2": "Выбросы при сжигании/рассеивании ПНГ (в пределах лимита)",
    "Р3": "Выбросы при сжигании/рассеивании ПНГ (сверх лимита)",
    "Р4": "Сбросы ЗВ в водные объекты",
    "Р5": "Размещение отходов производства",
    "Р6": "Размещение твёрдых коммунальных отходов (ТКО)",
    "Р7": "Размещение побочных продуктов производства",
    "Р8": "Размещение вскрышных и вмещающих горных пород",
    "Р9": "Размещение побочных продуктов животноводства",
    "Р10": "Размещение, в том числе складирование, искусственных грунтов, "
           "признанных отходами",
}
_WASTE_SECTION = {"prod": "Р5", "tko": "Р6", "byproduct": "Р7",
                  "overburden": "Р8", "livestock": "Р9", "soil": "Р10"}


@dataclass
class PayLine:
    medium: str          # air | water | waste
    code: str
    name: str
    band: str            # norm | limit | over
    mass: Decimal
    rate: Decimal
    k_ind: Decimal
    k_band: Decimal
    k_extra: Decimal
    amount: Decimal      # итог по строке, руб. (округлён до копеек)
    section: str = "Р1"  # раздел декларации Р1..Р10
    warning: str = ""    # напр. «нет ставки в справочнике»
    # код вещества записи (sanitize.norm_code; кода нет — «»): code — КЛЮЧ
    # СТАВКИ (у позиции ставок без кода — служебный «имя:…»), его не печатаем;
    # что печатать в графе «Код» — display_codes (ЗП-5, П4-1)
    record_code: str = ""
    # код записи, ОТВЕРГНУТЫЙ расчётом: в той же таблице ставок он — другая
    # позиция (сброс «Марганец» с кодом воздуха 0143 — в перечне сбросов 0143
    # «Аммоний-ион»; ставка взята по наименованию). Тогда record_code = «»:
    # такой код не печатается и по нему не ищутся НДС/ВРС (ревью ЗП-5)
    rejected_code: str = ""
    # почему ставки нет (волна ЗП-8): "unrated" — код в перечне
    # rates_nvos['unrated'] и ни в одной таблице ставок (ставка не
    # установлена, ст. 16.3 ФЗ-7 — текст из справочника); "not_in_table" —
    # ставки за год в справочнике программы нет (нейтральный no_rate_text, без
    # утверждений о норме; декларация — ЧЕРНОВИК_); "" — ставка есть. ООС
    # берёт этот признак, а не вычисляет свой
    no_rate: str = ""
    # составляющие k_extra (k_extra = Кот × Кво × Кп; графы бланка): Кво —
    # 0,5 по п. 6.1 ст. 16.3 ФЗ-7 (организация водоотведения, вещество не
    # технологически нормируемое), Кп — по примечанию к разделу II ставок
    # ПП № 913 (взвешенные вещества, 2018–2024)
    k_vo: Decimal = Decimal("1")
    k_p: Decimal = Decimal("1")
    # пояснение к строке (масса фосфат-иона по фосфору × 3,066 и т. п.)
    note: str = ""
    # таблица ставок строки: air / water / air_kfh / water_kfh / water_vo1 /
    # water_vo2 (разделы I, II, IV–VII); отходы — ""
    rate_table: str = ""
    # наименование позиции ставок, по которой взята ставка, без сносок («***»),
    # если масса строки пересчитана в форму этой позиции (фосфаты «по
    # фосфору» × 3,066 → «Фосфат-ион»): масса строки — в форме позиции, а
    # наименование записи («Фосфаты (по фосфору)») — в другой; печать берёт
    # это наименование, чтобы строка не утверждала «по фосфору 0,6132 т»
    # (волна ЗП-9). Пусто — масса как в записи
    rate_name: str = ""


@dataclass
class PaymentResult:
    lines: list[PayLine] = field(default_factory=list)
    by_section: dict = field(default_factory=dict)  # {"Р1": Decimal, ...}
    total_air: Decimal = Decimal("0")
    total_water: Decimal = Decimal("0")
    total_waste: Decimal = Decimal("0")   # Р5+Р6+Р7+Р8+Р9+Р10 (все отходы)
    total: Decimal = Decimal("0")
    warnings: list[str] = field(default_factory=list)
    # записи вкладок ВЫБРОСЫ / СБРОСЫ (или их поля лимит / сверх), не взятые в
    # плату (ЗП3-8): {medium, index (в ctx.pollutants; -1 — вещество ИЗАВ без
    # записи вкладки), code, name, field ("record" | "mass_limit" |
    # "mass_over"), mass (Decimal), reason, draft (bool — документ только
    # ЧЕРНОВИК_)}; каждая названа и в warnings («в плату не включено: …»)
    excluded: list[dict] = field(default_factory=list)
    # прочие причины ЧЕРНОВИК_: {medium ("air" | "water" | ""), text}
    draft_notes: list[dict] = field(default_factory=list)
    # коэффициенты корзин, применённые расчётом (по отчётному году и
    # категории объекта): {"air": {norm, limit, over}, "water": {…},
    # "flare": {…}, "waste": {norm, over}} — графы Кнд / Квр / Кпр бланка
    # печатаются по ним, если корзины у вещества нет
    k_bands: dict = field(default_factory=dict)
    # таблицы ставок (rate_tables): {"scheme", "air", "water", "payer"}
    tables: dict = field(default_factory=dict)


_BANDS = ("norm", "limit", "over")

#: начало предупреждения о записи, не взятой в плату (ЗП3-8)
EXCLUDED_PREFIX = "в плату не включено"
_FIELD_RU = {"mass_limit": " (лимит ВСВ)", "mass_over": " (сверх лимита)"}
_MASS_ATTRS = ("mass_norm", "mass_limit", "mass_over")


def waste_section(w) -> str:
    """Раздел декларации записи отхода (Р5–Р10) по действующему виду отхода
    записи — core.waste_agg.effective_waste_kind (вид из записи, иначе по
    коду ФККО: блок «7 3…» (ТКО) → Р6, прочие → Р5). Одно правило с формами,
    которые сводят записи-дубли (waste_agg.same_record_data), — своей копии
    правила не держим (ЗП-10). Публичная (волна ЗП-9): лист классов отходов
    (report) берёт её же."""
    return _WASTE_SECTION.get(waste_agg.effective_waste_kind(w), "Р5")


#: прежнее частное имя — синоним (report и тесты других зон)
_waste_section = waste_section


def _waste_rate_attrs(w) -> tuple:
    """Признаки записи, от которых зависят ставка и коэффициент платы за
    размещение: класс опасности, Кст (не задан — 1), ключ ставки V класса
    (waste_agg.industry_rate_key), раздел (waste_section)."""
    k = getattr(w, "k_st", None)
    return (str(getattr(w, "hazard_class", "") or "").strip(),
            D(1) if k in (None, "") else D(k), waste_agg.industry_rate_key(w), waste_section(w))


def waste_pay_records(wastes) -> list:
    """Записи перечня отходов, по которым начисляется плата за размещение, —
    по группам core.waste_agg.merge_same_code (одно правило со всеми формами,
    ЗП-10): записи-дубли одного кода (same_record_data) — один раз, без
    удвоения массы (сама запись — со своим классом, ставка по классу записи,
    как прежде); разные записи кода с одинаковыми классом, Кст, ключом ставки
    V класса и разделом (_waste_rate_attrs) — одна строка с суммой граф;
    различаются ими — по одной записи из каждой группы одинаковых (сумма масс
    при ставке и Кст первой записи была бы неверна). Причина ЧЕРНОВИК_ о
    дублях — у декларации (report, same_code_draft_reasons), здесь не
    дублируется. Перечень не меняется."""
    rows, notes = waste_agg.merge_same_code(list(wastes or []))
    by_row = {id(n["row"]): n for n in notes}
    out: list = []
    for row in rows:
        n = by_row.get(id(row))
        distinct = (n or {}).get("distinct") or []
        if len(distinct) == 1:
            out.append(distinct[0])
        elif len(distinct) > 1 and len({_waste_rate_attrs(x) for x in distinct}) > 1:
            out.extend(distinct)
        else:
            out.append(row)
    return out


# ── год, разделы ставок, коэффициенты корзин (волна ЗП-8) ───────────────

#: ставки за год в справочнике программы нет (нейтрально, без утверждения о
#: норме): декларация (PayLine.warning) и ООС печатают один и тот же текст
NO_RATE_TEXT = "ставка за {year} в справочнике программы не найдена — плата по веществу не рассчитана"

#: признак плательщика в ctx.extra (вкладка ОТЧЁТНОСТЬ): "" — общий
#: (разделы I, II ставок), "kfh" — крестьянское (фермерское) хозяйство
#: (разделы IV, V), "vodootvedenie" — организация, эксплуатирующая
#: централизованные системы водоотведения поселений или городских округов
#: (сбросы: раздел VI — объект I категории, VII — II категории). Разделы
#: IV–VII введены распоряжением № 2887-р (ставки 2026–2030 годов)
PAYER_KIND_KEY = "nvos_payer_kind"
PAYER_KFH = "kfh"
PAYER_VO = "vodootvedenie"
_PAYER_SYNONYMS = {"кфх": PAYER_KFH, "крестьянское (фермерское) хозяйство": PAYER_KFH,
                   "водоотведение": PAYER_VO, "водоканал": PAYER_VO}
#: организация водоотведения в период программы повышения экологической
#: эффективности / плана мероприятий (п. 6.1 ст. 16.3 ФЗ-7) — ctx.extra
PPEE_KEY = "nvos_ppee_period"
#: вид сточных вод очистных сооружений водоотведения: "mixed" — смешанные
#: (городские), "surface" — поверхностные (ПП РФ № 1430, прил. № 2 / № 3)
VO_WASTEWATER_KEY = "nvos_vo_wastewater"

#: таблица ставок → раздел (для текстов декларации и ООС)
SECTION_LABELS = {
    "air": "раздел I",
    "water": "раздел II",
    "air_kfh": "раздел IV (крестьянские (фермерские) хозяйства)",
    "water_kfh": "раздел V (крестьянские (фермерские) хозяйства)",
    "water_vo1": "раздел VI (централизованные системы водоотведения, объекты I категории)",
    "water_vo2": "раздел VII (централизованные системы водоотведения, объекты II категории)",
}
_SECTION_TABLES = ("air_kfh", "water_kfh", "water_vo1", "water_vo2")


def year_scheme(year, rates: dict | None = None) -> str:
    """Схема ставок отчётного года: "direct" — ставки года заданы актом
    напрямую (rates_by_year: 2025 — № 1852-р, 2026–2030 — № 2409-р);
    "indexed" — ставки 2018 года ПП № 913 × коэффициент индексации года
    (indexation_by_year: 2018–2024); "out" — год вне справочника (раньше
    2018, позже последнего года ставок) — ставки не применяются; "none" —
    год не указан (ставки 2018 × общий indexation, с предупреждением)."""
    rates = rates_nvos() if rates is None else rates
    if not year:
        return "none"
    if (rates.get("rates_by_year") or {}).get(str(year)):
        return "direct"
    if (rates.get("indexation_by_year") or {}).get(str(year)) is not None:
        return "indexed"
    return "out"


def year_rates(rates: dict | None = None, year=None) -> dict:
    """Справочник ставок отчётного года — одна точка выбора (расчёт,
    rate_tables, лист классов отходов декларации): год прямых ставок
    (rates_by_year: 2025 — № 1852-р, 2026–2030 — № 2409-р) — таблицы года
    (air, water, waste_by_class, разделы IV–VII) поверх общих ключей
    справочника; годы схемы ПП № 913 — ставки 2018 года, позиции года,
    установленные отдельно без коэффициента (air_by_year), — поверх; год вне
    справочника или не указан — справочник как есть (year_scheme «out» /
    «none» решает, применять ли ставки). Публичная (волна ЗП-9): раньше выбор
    повторялся в calculate, rate_tables и report."""
    rates = rates_nvos() if rates is None else rates
    scheme = year_scheme(year, rates)
    if scheme == "direct":
        return {**rates, **rates["rates_by_year"][str(year)]}
    if scheme == "indexed":
        over = (rates.get("air_by_year") or {}).get(str(year)) or {}
        if over:
            return {**rates, "air": {**(rates.get("air") or {}), **over}}
    return rates


def _year_text(year) -> str:
    return f"{year} год" if year else "отчётный год"


def no_rate_text(year) -> str:
    """Нейтральный текст «ставки нет в справочнике программы за год»."""
    return NO_RATE_TEXT.format(year=_year_text(year))


def _act_2409(rates: dict) -> tuple[str, str]:
    """(«распоряжение Правительства РФ от 01.09.2025 № 2409-р (ред. от
    13.10.2026)», «№ 2409-р») — из справочника (_source_2026), не из кода."""
    src = rates.get("_source_2026") or {}
    m = re.search(r"от (\d{2}\.\d{2}\.\d{4}) (№ \S+)", str(src.get("act") or ""))
    base = (f"распоряжение Правительства РФ от {m.group(1)} {m.group(2)}" if m
            else str(src.get("act") or "акт о ставках платы"))
    known = str((src.get("latest_known_act") or {}).get("date") or "")
    dm = re.match(r"(\d{4})-(\d{2})-(\d{2})$", known)
    if dm:
        base += f" (ред. от {dm.group(3)}.{dm.group(2)}.{dm.group(1)})"
    return base, (m.group(2) if m else "")


def year_out_text(year, rates: dict | None = None) -> str:
    """Причина ЧЕРНОВИК_: ставок отчётного года в справочнике программы нет."""
    rates = rates_nvos() if rates is None else rates
    years = sorted(int(y) for y in (rates.get("rates_by_year") or {}) if str(y).isdigit())
    first = sorted(int(y) for y, v in (rates.get("indexation_by_year") or {}).items()
                   if str(y).isdigit() and v is not None)
    if years and year > years[-1]:
        lo = int(rates.get("year") or years[0])
        _act, num_ = _act_2409(rates)
        return (f"ставки платы на {year} год в справочнике программы не установлены (действуют "
                f"на {lo}–{years[-1]} по распоряжению {num_ or 'о ставках платы'}) — обновите "
                f"справочник ставок")
    start = first[0] if first else (years[0] if years else "")
    return (f"ставки платы на {year} год в справочнике программы не установлены (справочник "
            f"программы — с {start} года) — проверьте отчётный год")


def payer_kind(ctx) -> str:
    """Признак плательщика ctx.extra['nvos_payer_kind'] → "" / "kfh" /
    "vodootvedenie" (нераспознанное значение — как есть)."""
    raw = str(((getattr(ctx, "extra", None) or {}).get(PAYER_KIND_KEY)) or "").strip().lower()
    return _PAYER_SYNONYMS.get(raw, raw)


def section_label(table_key: str) -> str:
    """«раздел IV (крестьянские (фермерские) хозяйства)» по ключу таблицы."""
    return SECTION_LABELS.get(table_key, table_key)


def _categories(ctx) -> list[str]:
    """Категории объектов НВОС контекста (без пустых), по возрастанию."""
    try:
        from ecodoc.calendar.engine import category_of
    except Exception:  # noqa: BLE001
        return []
    order = {"I": 1, "II": 2, "III": 3, "IV": 4}
    cats = {category_of(o) for o in (getattr(ctx, "objects", None) or [])} - {""}
    return sorted(cats, key=lambda c: order.get(c, 9))


def _payer_hint(ctx, rates: dict) -> str:
    """Признак плательщика пуст, а наименование организации / ОКВЭД
    указывают на КФХ или водоотведение — подсказка без автоподстановки."""
    org = getattr(ctx, "organization", None)
    name = " ".join(str(getattr(org, a, "") or "") for a in ("name", "short_name")).lower()
    okved = re.sub(r"\s", "", str(getattr(org, "okved", "") or ""))
    act, _n = _act_2409(rates)
    if re.search(r"(?<![а-яё])кфх(?![а-яё])", name) or (
            "крестьянск" in name and "фермерск" in name):
        return ("в наименовании организации — крестьянское (фермерское) хозяйство, а признак "
                "плательщика не указан: применены общие ставки (разделы I и II); для КФХ укажите "
                "признак плательщика во вкладке ОТЧЁТНОСТЬ — ставки разделов IV и V "
                f"({act})")
    if re.match(r"37(\.0+)?(?![\d.])", okved):
        return ("ОКВЭД 37.00 (сбор и обработка сточных вод), а признак плательщика не указан: "
                "применены общие ставки раздела II; для организации, эксплуатирующей "
                "централизованные системы водоотведения, укажите признак плательщика во вкладке "
                f"ОТЧЁТНОСТЬ — ставки разделов VI и VII ({act})")
    return ""


def rate_tables(ctx, rates: dict | None = None) -> dict:
    """Таблицы ставок отчётного года по плательщику — одна точка выбора
    раздела ставок (расчёт декларации; ООС берёт её же).

    → {"year", "scheme" (year_scheme), "payer" ("" / "kfh" / "vodootvedenie"),
    "air_key", "water_key" (air / water / air_kfh / water_kfh / water_vo1 /
    water_vo2), "air", "water" (таблицы {ключ: {name, rate, …}}),
    "water_general" (раздел II — для вещества, которого нет в разделе VI /
    VII; иначе None), "warnings" [текст], "draft" [(среда, текст)] — причины
    ЧЕРНОВИК_}.

    Правило (№ 2409-р в ред. № 2887-р): КФХ — выбросы по разделу IV, сбросы —
    по V; организация водоотведения — сбросы по VI (объект I категории) или
    VII (II категории), выбросы — общие; категория III / IV или не указана —
    общие ставки и предупреждение; объекты разной категории — общие ставки и
    ЧЕРНОВИК_ (раздел не угадываем). Годы без разделов IV–VII (до 2026) —
    признак ставку не меняет. Год вне справочника — общие таблицы (для
    наименований), ставки не применяются (scheme "out")."""
    rates = rates_nvos() if rates is None else rates
    year = getattr(getattr(ctx, "period", None), "year", None) or None
    scheme = year_scheme(year, rates)
    # таблицы года (позиции года без коэффициента — пыль каменного угля
    # 2020–2024 — поверх ставок 2018 года) — year_rates
    base = year_rates(rates, year)
    out = {"year": year, "scheme": scheme, "payer": "", "air_key": "air", "water_key": "water",
           "air": base.get("air") or {}, "water": base.get("water") or {},
           "water_general": None, "warnings": [], "draft": []}
    if scheme == "out":
        out["draft"].append(("", year_out_text(year, rates)))
        return out
    raw = str(((getattr(ctx, "extra", None) or {}).get(PAYER_KIND_KEY)) or "").strip()
    kind = payer_kind(ctx)
    has_sections = scheme == "direct" and all(k in base for k in _SECTION_TABLES)
    if kind and kind not in (PAYER_KFH, PAYER_VO):
        out["warnings"].append(f"признак плательщика «{raw}» не распознан — применены общие "
                               f"ставки (разделы I и II)")
        kind = ""
    out["payer"] = kind
    if not kind:
        hint = _payer_hint(ctx, rates) if has_sections else ""
        if hint:
            out["warnings"].append(hint)
        return out
    if not has_sections:
        return out
    act, _n = _act_2409(rates)
    if kind == PAYER_KFH:
        out.update(air_key="air_kfh", water_key="water_kfh", air=base["air_kfh"],
                   water=base["water_kfh"])
        out["warnings"].append(
            f"плательщик — крестьянское (фермерское) хозяйство: ставки {year} года — {act}, "
            f"{section_label('air_kfh')} — выбросы, {section_label('water_kfh')} — сбросы")
        return out
    cats = [c for c in _categories(ctx) if c in ("I", "II", "III", "IV")]
    if len(cats) > 1:
        out["draft"].append(("water", (
            f"плательщик — организация водоотведения, а объекты разной категории "
            f"({', '.join(cats)}): раздел ставок за сбросы (VI — объект I категории, VII — "
            f"II категории) по объекту не выбран — применены общие ставки раздела II; укажите "
            f"категорию объекта сброса")))
        return out
    if cats in (["I"], ["II"]):
        key = "water_vo1" if cats == ["I"] else "water_vo2"
        out.update(water_key=key, water=base[key], water_general=base.get("water") or {})
        out["warnings"].append(
            f"плательщик — организация водоотведения: ставки {year} года за сбросы — {act}, "
            f"{section_label(key)}")
        return out
    out["warnings"].append(
        f"плательщик — организация водоотведения, категория объекта "
        f"{cats[0] if cats else 'не указана'}: разделы VI и VII ставок применяются к объектам I и "
        f"II категории — применены общие ставки раздела II")
    return out


def band_coefficients(ctx, coef: dict | None = None, year=None) -> dict:
    """Коэффициенты корзин отчётного года (п. 5 ст. 16.3 ФЗ-7; 2016–2019 —
    ч. 8 ст. 11 № 219-ФЗ — data/coefficients.json band_2016_2019).

    → {"air", "water", "flare" {norm, limit, over}, "waste" {norm, over},
    "over_notes", "over_draft"}. С 2020 года «сверх нормативов» — 100 для
    объектов I и II категории, 25 для III (п. 5 ст. 16.3); категория не
    указана — 100 с предупреждением; объекты III и I / II категории вместе —
    100 и ЧЕРНОВИК_ (масса «сверх» к объекту не привязана). Факел ПНГ (Р2 /
    Р3) — прежние коэффициенты корзин."""
    coef = coefficients() if coef is None else coef
    if year is None:
        year = getattr(getattr(ctx, "period", None), "year", None)
    band = {b: coef["band"][b] for b in _BANDS}
    waste = {b: coef["waste_band"][b] for b in ("norm", "over")}
    out = {"air": dict(band), "water": dict(band), "flare": dict(band), "waste": waste,
           "over_notes": [], "over_draft": []}
    old = coef.get("band_2016_2019") or {}
    if year and old and int(old.get("from_year") or 0) <= int(year) <= int(old.get("to_year") or 0):
        ob = {b: old[b] for b in _BANDS}
        ow = coef.get("waste_band_2016_2019") or {}
        out.update(air=dict(ob), water=dict(ob))
        if ow:
            out["waste"] = {b: ow[b] for b in ("norm", "over")}
        return out
    all_cats = set(_categories(ctx))
    cats = {c for c in all_cats if c in ("I", "II", "III")}
    c3 = coef["band"].get("over_cat3")
    if not cats and "IV" in all_cats:
        # объект IV категории (волна ЗП-9; раньше — «категория объекта не
        # указана … укажите категорию»): нормативы допустимых выбросов и
        # сбросов для него не устанавливаются, коэффициента к массе «сверх» для
        # IV категории в п. 5 ст. 16.3 ФЗ-7 нет; лица, ведущие деятельность
        # только на объектах IV категории, плату не вносят (п. 1 ст. 16.1 ФЗ-7;
        # КонсультантПлюс, ред. от 04.08.2026,
        # https://www.consultant.ru/document/cons_doc_LAW_34823/fcf934102a38782574050b0cc92fb807a09efc9e/
        # и …/2b668f71b04cd6b6239a4827ec1430801c9da45b/, сверено 27.11.2026)
        out["over_notes"].append(
            f"объект IV категории: нормативы допустимых выбросов и сбросов для объектов IV "
            f"категории не устанавливаются, коэффициента к массе сверх нормативов для них п. 5 "
            f"ст. 16.3 ФЗ-7 не предусматривает — применён {coef['band']['over']} (как для I и II "
            f"категории); проверьте массу «сверх нормативов» и категорию объекта (лица, "
            f"осуществляющие деятельность исключительно на объектах IV категории, плату не "
            f"вносят — п. 1 ст. 16.1 ФЗ-7)")
        return out
    if cats == {"III"} and c3 is not None:
        out["air"]["over"] = out["water"]["over"] = c3
        out["over_notes"].append(
            f"объект III категории: к массе сверх нормативов применён коэффициент {c3} (п. 5 "
            f"ст. 16.3 ФЗ-7); у объекта III категории масса из отчёта ПЭК признаётся в пределах "
            f"нормативов, кроме радиоактивных, высокотоксичных веществ и веществ с канцерогенными, "
            f"мутагенными свойствами (I, II класса опасности; п. 8 ст. 16.3) — проверьте массу "
            f"«сверх нормативов»")
    elif "III" in cats and cats & {"I", "II"}:
        out["over_draft"].append(
            f"объекты разной категории ({', '.join(sorted(cats))}): коэффициент к массе сверх "
            f"нормативов зависит от категории объекта ({c3} — III категория, "
            f"{coef['band']['over']} — I и II; п. 5 ст. 16.3 ФЗ-7) — применён "
            f"{coef['band']['over']}; проверьте, к какому объекту относится масса «сверх»")
    elif not cats:
        out["over_notes"].append(
            f"категория объекта не указана: к массе сверх нормативов применён коэффициент "
            f"{coef['band']['over']} (объекты I и II категории); для объекта III категории — "
            f"{c3} (п. 5 ст. 16.3 ФЗ-7) — укажите категорию во вкладке ОБЪЕКТ")
    return out


def waste_class_rates(rates: dict | None = None, year=None) -> dict:
    """Ставки за размещение отходов по классам отчётного года — те же, что
    берёт расчёт: прямой год — rates_by_year[год].waste_by_class; годы схемы
    ПП № 913 — ставки 2018 года и ставка ТКО IV класса года
    (waste_tko_by_year, без коэффициента индексации); год вне справочника —
    {} (ставок нет)."""
    rates = rates_nvos() if rates is None else rates
    scheme = year_scheme(year, rates)
    if scheme == "direct":
        return dict(year_rates(rates, year).get("waste_by_class") or {})
    if scheme == "out":
        return {}
    wc = dict(rates.get("waste_by_class") or {})
    tko = (rates.get("waste_tko_by_year") or {}).get(str(year)) if year else None
    if isinstance(tko, dict) and tko.get("rate") is not None:
        wc["4_tko"] = {"rate": tko["rate"], "no_extra": True}
    return wc


def _waste_extra(rates: dict, year, scheme: str) -> tuple:
    """Доп. коэффициент к ставкам отходов I–V классов (кроме ТКО) на год
    прямых ставок 2026+ (подп. «б» п. 1 ПП РФ от 27.12.2025 № 2167):
    (значение | None, предупреждение «не установлен — применён 1» | "").
    Значение и дата проверки — из справочника (_source_2026.extra_coefficients)."""
    if scheme != "direct" or not year:
        return None, ""
    src = rates.get("_source_2026") or {}
    try:
        first = int(src.get("year") or rates.get("year") or 0)
    except (TypeError, ValueError):
        first = 0
    if not first or int(year) < first:
        return None, ""
    ex = src.get("extra_coefficients") or {}
    val = ex.get(f"waste_extra_coefficient_{year}")
    if val is not None:
        return D(val), ""
    checked = str(ex.get("waste_extra_checked") or src.get("checked_online") or "")
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", checked)
    when = f" (на {m.group(3)}.{m.group(2)}.{m.group(1)})" if m else ""
    act = re.sub(r"\s*[«\"].*$", "", str(ex.get("act") or "постановление о дополнительных коэффициентах"))
    return None, (f"дополнительный коэффициент к ставкам платы за размещение отходов I–V классов "
                  f"(кроме ТКО) на {year} год Правительством РФ не установлен{when} — применён 1 "
                  f"(подп. «б» п. 1, {act})")


def _rated_keys(rates: dict) -> set:
    """Ключи позиций со ставкой во всех таблицах справочника (все годы,
    разделы, ставки 2018 года) — «вещество есть в перечне ставок»."""
    out: set = set()
    tables = [rates.get("air") or {}, rates.get("water") or {}]
    for t in (rates.get("rates_by_year") or {}).values():
        if isinstance(t, dict):
            tables += [v for k, v in t.items() if k != "waste_by_class" and isinstance(v, dict)]
    for t in (rates.get("air_by_year") or {}).values():
        if isinstance(t, dict):
            tables.append(t)
    for t in tables:
        for k, row in t.items():
            if isinstance(row, dict) and D(row.get("rate")) > 0:
                out.add(str(k))
    return out


def _unrated_text(cx, key, code) -> str:
    """Текст «ставка не установлена» из rates_nvos['unrated'] — только для
    кода из перечня, которого нет ни в одной таблице ставок справочника."""
    unrated = cx.raw.get("unrated") or {}
    keys = [str(x).strip() for x in (key, sanitize.norm_code(code), code) if str(x or "").strip()]
    for k in keys:
        if k in unrated and not k.startswith("_") and k != "default":
            return "" if set(keys) & cx.rated else str(unrated[k])
    return ""


class _Cx:
    """Общие данные расчёта одного контекста для строк платы."""

    def __init__(self, **kw):
        self.__dict__.update(kw)
        extra = getattr(self.ctx, "extra", None) or {}
        self.ppee = _flag(extra.get(PPEE_KEY)) is True
        self.phosphate = (self.raw.get("_source_2026") or {}).get("phosphate") or {}
        # таблицы всех редакций — наименование записи → общий ключ позиции
        self.refs = {m: _ref_tables(self.raw, m) for m in ("air", "water")}


#: признак из формы / JSON: True / False / None (пусто, не распознано) — одно
#: правило core.num.flag, своей копии не держим (ЗП-10)
_flag = num.flag


# фосфат-ион: наименование записи — «(орто)фосфат(ы)», после которого не буква
# («Фосфаты», «Фосфаты (по фосфору)», «Фосфаты /по фосфору/», «фосфаты/по Р/»,
# «Фосфаты - по фосфору», «Фосфаты.», «Фосфаты*», «Фосфат-ион»), а если слово —
# то уточнение формы или состава («по …», «в пересчёте …», «ион», «общие»,
# «растворённые», «минеральные», …); фосфор фосфатов; PO4. Соль фосфорной
# кислоты («Фосфат аммония», «Фосфат натрия») — другое вещество: ставку
# фосфат-иона молча не получает (волна ЗП-9; раньше «фосфаты?(?![а-яё])»
# пропускал пробел после «фосфат» и соль считалась по ставке фосфат-иона).
# Слово после «фосфат(ы)», которого нет среди уточнений и которое не катион, —
# без ставки (общее «ставка не найдена», ЧЕРНОВИК_), а не молча по позиции.
_PHOSPHATE_QUAL = (r"(?:по\s|в\s+(?:пересч|ионн|виде|форме)|ион|общ|раствор|минерал|неорганич|"
                   r"суммар)")
_PHOSPHATE_RX = re.compile(rf"^\s*(?:(?:орто)?фосфаты?(?![а-яё])(?!\s+(?!{_PHOSPHATE_QUAL})[а-яё])|"
                           r"фосфор\s+фосфат|po4|ро4)", re.I)
# соль (соединение) фосфорной кислоты: катион в родительном падеже после
# «фосфат» («Фосфат аммония», «Фосфаты натрия»), катион перед «фосфат»
# («Натрия фосфат», «Натрий фосфорнокислый»), «три-/ди-/моно-/гидро…фосфат»
# («Тринатрийфосфат», «Дигидрофосфат калия»)
_SALT_CATION = (r"(?:аммони|натри|кали|кальци|магни|алюмини|желез|цинк|мед[иь]|марган|бари|лити|"
                r"хром|свин|никел|кобальт|стронци|серебр|олов|кадми)")
_PHOSPHATE_SALT_RX = re.compile(
    rf"^\s*(?:(?:орто|поли|мета|пиро)?фосфаты?[\s\-–]+{_SALT_CATION}|"
    rf"{_SALT_CATION}[а-яё]*\s+(?:[а-яё]*фосфат|фосфорнокисл)|"
    r"(?:три|ди|моно|гидро)[а-яё]*фосфат)", re.I)
# масса указана по фосфору («по P», «в пересчёте на P», «(P)»); «P2O5» /
# «Р2О5» — не масса по фосфору (цифра после P — формула оксида, волна ЗП-9)
_BY_P_RX = re.compile(r"по\s+фосфору|в\s+пересч[её]те\s+на\s+(?:фосфор|[pр](?![\dоoа-яёa-z]))|"
                      r"по\s+[pр](?![\dоoа-яёa-z])|\(\s*[pр]\s*\)|фосфор\s+фосфат", re.I)
# масса в пересчёте на оксид фосфора P2O5 (Р2О5 кириллицей)
_P2O5_RX = re.compile(r"[pр]\s*2\s*[oо]\s*5", re.I)
_ION_RX = re.compile(r"ион|po4|ро4", re.I)
# сноски к наименованию позиции ставок: «Фосфат-ион***», «Алюминий <**>»
_FOOTNOTE_RX = re.compile(r"\s*<?\*+>?")
# подстрочные и надстрочные цифры Unicode → обычные: формулу «P₂O₅» / «Р₂О₅» /
# «PO₄³⁻» так пишут в ячейках Excel и при копировании из Word; без приведения
# «₂» не цифра для шаблонов, и «в пересчёте на P₂O₅» принималось за массу «по
# фосфору» (× 3,066 за 2027 год — плата завышена в 2,29 раза)
_SUBSUP_DIGITS = str.maketrans("₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789" * 2)


def _plain_digits(text) -> str:
    """Наименование с обычными цифрами вместо подстрочных / надстрочных
    («Фосфаты по Р₂О₅» → «Фосфаты по Р2О5») — только для шаблонов фосфатов;
    в текстах для пользователя наименование записи — как в записи."""
    return str(text or "").translate(_SUBSUP_DIGITS)


def _position_name(entry) -> str:
    """Наименование позиции ставок без сносок («Фосфат-ион***» → «Фосфат-ион»)."""
    return _FOOTNOTE_RX.sub("", str((entry or {}).get("name") or "")).strip()


def _phosphate(res: PaymentResult, cx, entry, name) -> Decimal:
    """Множитель массы фосфат-иона (сноска *** к ставкам № 2409-р в ред.
    № 2887-р, позиции с phosphate_p): ставки с ion_form_from_year (2027) —
    к ионной форме, масса «по фосфору» × p_to_ion (3,066); масса без
    указания формы — как ионная, с предупреждением; ставка 2026 года и ставки
    2018–2024 (ПП № 913, позиция «Фосфаты (по фосфору)») — к массе по фосфору
    (запись «…-ион» без «по фосфору» — предупреждение). Масса в пересчёте на
    P2O5 (любой год) — не масса по фосфору и не ионная форма: множитель 1,
    ЧЕРНОВИК_ с просьбой указать массу по фосфору или в ионной форме (раньше
    «в пересчете на P2O5» принималось за «по фосфору» и × 3,066 завышало плату
    в 2,29 раза, а за 2018–2024 масса P2O5 молча шла как масса по фосфору)."""
    if not (entry or {}).get("phosphate_p"):
        return Decimal("1")
    nm = str(name or "").strip()
    # шаблоны — по наименованию с обычными цифрами («P₂O₅» = «P2O5»)
    plain = _plain_digits(nm)
    if _P2O5_RX.search(plain):
        _draft_note(res, "water",
                    f"{nm}: уточните форму массы фосфатов — масса в пересчёте на P2O5; укажите массу "
                    f"по фосфору (×0,4364) или в ионной форме (×1,338) — ставка позиции "
                    f"«{_position_name(entry)}» к массе P2O5 не применяется, плата посчитана по массе "
                    f"как указана")
        return Decimal("1")
    if not cx.year:
        return Decimal("1")
    start, factor = cx.phosphate.get("ion_form_from_year"), cx.phosphate.get("p_to_ion")
    if not start or not factor:
        return Decimal("1")
    by_p = bool(_BY_P_RX.search(plain))
    if int(cx.year) >= int(start):
        if by_p:
            return D(factor)
        text = (f"{nm}: уточните, масса фосфат-иона указана по фосфору или в ионной форме — ставка "
                f"{cx.year} года применяется к ионной форме, масса по фосфору умножается на "
                f"{_mass_text(D(factor))} (сноска *** к ставкам платы); принята масса как в ионной "
                f"форме")
    elif _ION_RX.search(plain) and not by_p:
        # ставки 2018–2024 (ПП № 913) — позиция «Фосфаты (по фосфору)», сноски нет
        pos = str((entry or {}).get("name") or "")
        why = ("сноска *** к ставкам платы" if "***" in pos or not pos
               else f"позиция ставок «{pos}»")
        text = (f"{nm}: ставка {cx.year} года применяется к массе по фосфору ({why}) — проверьте, "
                f"что масса фосфат-иона указана по фосфору")
    elif not by_p:
        # «Фосфаты», «Фосфаты общие / растворённые» без указания формы массы:
        # расчёт — как прежде (масса по фосфору), но допущение названо (ЗП-10,
        # решение по умолчанию на вопрос пользователя)
        text = (f"{nm}: масса фосфатов принята как масса по фосфору — уточните по протоколу "
                f"(ставка {cx.year} года применяется к массе по фосфору)")
    else:
        return Decimal("1")
    if text not in res.warnings:
        res.warnings.append(text)
    return Decimal("1")


def _warn_once(res: PaymentResult, text: str) -> None:
    if text not in res.warnings:
        res.warnings.append(text)


def _tech_normed_by_list(cx, key) -> bool | None:
    """Вещество технологически нормируемое по ПП РФ № 1430 (справочник
    _source_2026.tech_normed_pp1430): True / False; None — нормируется только
    для одного вида сточных вод (прил. № 2 — смешанные, № 3 — поверхностные),
    а вид не указан (ctx.extra['nvos_vo_wastewater'])."""
    lst = (cx.raw.get("_source_2026") or {}).get("tech_normed_pp1430") or {}
    if not lst:
        return None
    key = str(key or "")
    if key in (lst.get("both") or []):
        return True
    kind = str(((getattr(cx.ctx, "extra", None) or {}).get(VO_WASTEWATER_KEY)) or "").strip().lower()
    if key in (lst.get("mixed") or []):
        return {"mixed": True, "surface": False}.get(kind)
    if key in (lst.get("surface") or []):
        return {"surface": True, "mixed": False}.get(kind)
    return False


def _tech_list_start(cx) -> int | None:
    """Отчётный год, с которого декларация применяет перечень ПП РФ № 1430 —
    переключатель справочника _source_2026.tech_normed_pp1430.apply_from_year
    (умолчание программы 2020; не задан или не число — None)."""
    lst = (cx.raw.get("_source_2026") or {}).get("tech_normed_pp1430") or {}
    try:
        return int(lst.get("apply_from_year"))
    except (TypeError, ValueError):
        return None


def _tech_list_in_force(cx) -> bool:
    """Перечень технологически нормируемых веществ (ПП РФ № 1430) применяется
    к отчётному году не раньше года apply_from_year справочника
    (_source_2026.tech_normed_pp1430). Год начала применения — умолчание
    программы (2020: постановление опубликовано 21.09.2020, срока вступления
    в силу в нём нет, на конец 2020 отчётного года оно действовало), а не
    норма акта; переключается в справочнике (ЗП-10, вместо правила «год позже
    года опубликования», вписанного в код волной ЗП-9). Года в справочнике
    нет или год отчёта не указан — применяется (как до ЗП-9)."""
    start = _tech_list_start(cx)
    if start is None or not cx.year:
        return True
    return int(cx.year) >= start


def _ru_date(iso) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(iso or ""))
    return f"{m.group(3)}.{m.group(2)}.{m.group(1)}" if m else str(iso or "")


def _vo_coefficient(res: PaymentResult, cx, key, entry, name, rec) -> tuple[Decimal, bool]:
    """(Кво, период ППЭЭ) для сброса организации водоотведения — п. 6.1
    ст. 16.3 ФЗ-7: 0,5 к сбросам веществ, не относящихся к технологически
    нормируемым (признак записи tech_normed, иначе перечень ПП № 1430); в
    период программы повышения экологической эффективности / плана
    мероприятий — Кво 1, а к массе сверх нормативов вместо 25 и 100 —
    коэффициент 1 (абзац второй)."""
    one = Decimal("1")
    if cx.tables.get("payer") != PAYER_VO:
        return one, False
    vo = cx.coef.get("k_vo_non_tech") or {}
    val = vo.get("value")
    if val is None:
        return one, False
    start = vo.get("from_year")
    k_text = _mass_text(D(val))
    if not cx.year or (start and int(cx.year) < int(start)):
        _warn_once(res, f"организация водоотведения: проверьте коэффициент {k_text} (п. 6.1 ст. 16.3 "
                        f"ФЗ-7) к сбросам веществ, не относящихся к технологически нормируемым, — "
                        f"за {_year_text(cx.year)} программа его не применяет")
        return one, False
    if cx.ppee:
        _warn_once(res, "организация водоотведения в период программы повышения экологической "
                        "эффективности / плана мероприятий: коэффициент 0,5 не применяется, к массе "
                        "сверх нормативов — коэффициент 1 вместо 25 и 100 (п. 6.1 ст. 16.3 ФЗ-7)")
        return one, True
    if not entry:
        return one, False
    tn = _flag(getattr(rec, "tech_normed", None)) if rec is not None else None
    if tn is None and not _tech_list_in_force(cx):
        # за годы до начала применения перечня ПП № 1430 (умолчание программы
        # — с 2020 года, apply_from_year справочника) признак — только из
        # записи: без него — пробел, коэффициент не применён, документ
        # ЧЕРНОВИК_ (ЗП-10; в ЗП-9 было обычное предупреждение и чистовик)
        lst = (cx.raw.get("_source_2026") or {}).get("tech_normed_pp1430") or {}
        start = _tech_list_start(cx)
        _draft_note(res, "water",
                    f"{name}: проверьте коэффициент {k_text} (п. 6.1 ст. 16.3 ФЗ-7) — перечень "
                    f"технологически нормируемых веществ (ПП РФ от 15.09.2020 № 1430, опубликован "
                    f"{_ru_date(lst.get('published'))}) программа применяет к плате с "
                    f"{start} года, за {_year_text(cx.year)} — нет; укажите у записи сброса, "
                    f"относится ли вещество к технологически нормируемым — коэффициент не применён")
        return one, False
    if tn is None:
        tn = _tech_normed_by_list(cx, key)
    if tn is None:
        _warn_once(res, f"{name}: проверьте коэффициент {k_text} (п. 6.1 ст. 16.3 ФЗ-7) — вещество "
                        f"технологически нормируется только для одного вида сточных вод "
                        f"(смешанные (городские) или поверхностные, ПП РФ от 15.09.2020 № 1430, "
                        f"прил. № 2, 3); укажите признак у записи сброса — коэффициент не применён")
        return one, False
    if tn:
        return one, False
    _warn_once(res, f"организация водоотведения: к сбросам веществ, не относящихся к технологически "
                    f"нормируемым (ПП РФ от 15.09.2020 № 1430), применён коэффициент {k_text} "
                    f"(п. 6.1 ст. 16.3 ФЗ-7)")
    return D(val), False


def _ss_coefficient(res: PaymentResult, cx, key, entry, name, rec, masses) -> Decimal:
    """Кп к ставке за сбросы взвешенных веществ за годы схемы ПП № 913
    (2018–2024; примечание к разделу II ставок ПП № 913): 1 / (допустимое
    увеличение содержания взвешенных веществ при сбросе к фону + фоновая
    концентрация), принятые при установлении НДС — поля записи сброса
    ss_allowed_increase / ss_background. Без них — 1, предупреждение и
    ЧЕРНОВИК_. В № 1852-р и № 2409-р такого примечания нет."""
    one = Decimal("1")
    if cx.scheme != "indexed" or not entry:
        return one
    if not (str(key) == "1502" or sanitize.norm_name(entry.get("name")) == "взвешенные вещества"):
        return one
    if not any(D(masses.get(b)) > 0 for b in _BANDS):
        return one
    bg = num.to_decimal(getattr(rec, "ss_background", None)) if rec is not None else None
    inc = num.to_decimal(getattr(rec, "ss_allowed_increase", None)) if rec is not None else None
    if bg is not None and inc is not None and bg >= 0 and inc >= 0 and bg + inc > 0:
        k = one / (bg + inc)
        _warn_once(res, f"{name}: к ставке применён коэффициент 1 / ({_mass_text(inc)} + "
                        f"{_mass_text(bg)}) = {_mass_text(k.quantize(Decimal('0.000001')))} — "
                        f"примечание к разделу II ставок ПП РФ № 913 (допустимое увеличение "
                        f"содержания взвешенных веществ при сбросе к фону + фоновая концентрация, "
                        f"мг/дм³)")
        return k
    _draft_note(res, "water",
                f"{name}: к ставке за сбросы взвешенных веществ за {_year_text(cx.year)} применяется "
                f"коэффициент по примечанию к разделу II ставок ПП РФ № 913 — 1 / (допустимое "
                f"увеличение содержания взвешенных веществ при сбросе к фону + фоновая концентрация "
                f"взвешенных веществ, принятые при установлении НДС); укажите фон и допустимое "
                f"увеличение у записи сброса — плата посчитана без коэффициента")
    return one


def _border_region_warning(ctx, year, rates: dict) -> str:
    """ПП РФ от 19.11.2025 № 1831 п. 3: объекты из перечня Минприроды на
    территориях Белгородской, Брянской, Курской областей — за 2024 и 2025
    годы дополнительный коэффициент 0. Перечень не ведём — предупреждение по
    коду субъекта объекта (или первым цифрам ОКТМО объекта / плательщика)."""
    z = rates.get("zero_coefficient_1831") or {}
    if not year or int(year) not in [int(y) for y in (z.get("years") or [])]:
        return ""
    regions = {str(k) for k in (z.get("regions") or {})}
    okato = {str(k): str(v) for k, v in (z.get("okato") or {}).items()}
    found = set()
    objs = list(getattr(ctx, "objects", None) or [])
    for o in objs:
        rc = re.sub(r"\D", "", str(getattr(o, "region_code", "") or ""))
        if rc and rc.zfill(2) in regions:
            found.add(rc.zfill(2))
        okt = re.sub(r"\D", "", str(getattr(o, "oktmo", "") or ""))
        if okt[:2] in okato:
            found.add(okato[okt[:2]])
    if not objs:
        okt = re.sub(r"\D", "", str(getattr(getattr(ctx, "organization", None), "oktmo", "") or ""))
        if okt[:2] in okato:
            found.add(okato[okt[:2]])
    if not found:
        return ""
    names = ", ".join((z.get("regions") or {}).get(r, r) for r in sorted(found))
    act = re.sub(r"^Постановление Правительства", "ПП", str(z.get("act") or "ПП РФ № 1831"))
    return (f"объект на территории субъекта: {names} — проверьте, включён ли объект в перечень "
            f"Минприроды России ({act}, п. 3): за {year} год ставки платы применяются с "
            f"дополнительным коэффициентом 0; плата рассчитана без него")


def _byproduct_late(declaration: dict, code: str, year) -> bool | None:
    """Размещение на ОРО по подп. 1 п. 8 ст. 51.1, п. 6.2 ст. 16.3.

    Одно документированное событие на код. Для иных оснований признания,
    нескольких партий с разными датами и специальных сроков нужна сверка.
    """
    from calendar import monthrange
    from datetime import date
    dates = declaration.get("byproduct_dates")
    key = waste_agg.norm_fkko(code)
    if not isinstance(dates, dict) or len(key) != 11:
        return None
    rec = dates.get(key)
    if not isinstance(rec, dict) or rec.get("basis") != "placement":
        return None
    try:
        formed, placed = (date.fromisoformat(str(rec.get(k))) for k in ("formed", "placed"))
        if placed < formed or placed.year != int(year) or placed.year < 2023:
            return None
        y, m = divmod(formed.year * 12 + formed.month - 1 + 11, 12)
        deadline = date(y, m + 1, min(formed.day, monthrange(y, m + 1)[1]))
    except (ValueError, TypeError, OverflowError):
        return None
    return placed > deadline


def calculate(ctx: ReportContext) -> PaymentResult:
    raw = rates_nvos()
    coef = coefficients()
    res = PaymentResult()
    year = ctx.period.year

    # С 2026 года ставки установлены НАПРЯМУЮ на каждый год (Распоряжение
    # Правительства РФ № 2409-р в ред. № 4110-р, № 2887-р) — прежняя схема
    # «ставки 2018 × коэффициент индексации» к ним не применяется. Для более
    # ранних лет (2018–2024) остаётся старая схема; год вне справочника
    # (раньше 2018, позже последнего года ставок) — ставки не применяются,
    # ЧЕРНОВИК_ с причиной (волна ЗП-8; раньше — молча ставки 2018 × 1,32)
    scheme = year_scheme(year, raw)
    direct = (raw.get("rates_by_year") or {}).get(str(year)) if scheme == "direct" else None
    rates = year_rates(raw, year)
    # таблицы ставок по плательщику (разделы I, II / IV–VII № 2887-р)
    sel = rate_tables(ctx, raw)
    res.tables = {"scheme": scheme, "air": sel["air_key"], "water": sel["water_key"],
                  "payer": sel["payer"]}

    # коэффициент индексации: сначала по отчётному году, иначе общий
    by_year = rates.get("indexation_by_year") or {}
    if scheme == "out":
        k_ind = Decimal("1")
    elif direct:
        # Ставки года заданы актом напрямую. Единственный множитель — доп.
        # коэффициент (для 2025 это 1,045 по ПП РФ № 1034), и он применяется
        # не ко всем позициям: ставки, перенесённые из ПП РФ № 492, идут без
        # него — такие помечены в справочнике флагом no_extra.
        k_ind = D((rates.get("indexation_extra_by_year") or {}).get(str(year)) or 1)
        res.warnings.append(
            f"Ставки {year} года применены напрямую по действующему акту"
            + (f" с дополнительным коэффициентом {k_ind} " if k_ind != 1 else " ")
            + "(индексация к ставкам 2018 года не применяется). "
              "Проверьте перед сдачей.")
    elif year and str(year) in by_year:
        val = by_year[str(year)]
        if val is None:
            k_ind = D(rates.get("indexation", 1))
            res.warnings.append(
                f"Коэффициент индексации ставок на {year} год в справочнике ставок программы "
                f"не задан — уточните по действующему постановлению Правительства и обновите "
                f"справочник ставок (Сервис → Ставки платы за НВОС). Пока применён общий коэффициент "
                f"индексации {k_ind}.")
        else:
            k_ind = D(val)
    else:
        k_ind = D(rates.get("indexation", 1))

    # дополнительный повышающий коэффициент по году (напр. 1,045 за 2025 —
    # ПП РФ №1034 от 10.07.2025). Умножается на основную индексацию.
    # К прямым ставкам года не применяется — они уже итоговые.
    extra_by_year = {} if (direct or scheme == "out") else (
        rates.get("indexation_extra_by_year") or {})
    if year and str(year) in extra_by_year and extra_by_year[str(year)]:
        k_extra_year = D(extra_by_year[str(year)])
        k_ind = k_ind * k_extra_year
        res.warnings.append(
            f"К ставкам {year} применён дополнительный коэффициент "
            f"{k_extra_year} (ПП РФ №1034 от 10.07.2025); итоговый коэффициент "
            f"индексации = {k_ind}. Проверьте по действующему ПП перед сдачей.")

    by_section = {k: Decimal("0") for k in SECTIONS}

    if not year:
        res.warnings.append(
            "Отчётный год не указан — применён общий коэффициент индексации "
            f"{k_ind}. Заполните год во вкладке ОТЧЁТНОСТЬ: от него зависят ставки "
            "и коэффициенты, иначе сумма платы неверна.")
    for text in sel["warnings"]:
        if text not in res.warnings:
            res.warnings.append(text)
    for medium, text in sel["draft"]:
        _draft_note(res, medium, text)

    # коэффициенты корзин по году и категории объекта (п. 5 ст. 16.3 ФЗ-7;
    # 2016–2019 — ч. 8 ст. 11 № 219-ФЗ)
    bands = band_coefficients(ctx, coef, year)
    res.k_bands = {k: dict(bands[k]) for k in ("air", "water", "flare", "waste")}
    cx = _Cx(ctx=ctx, year=year, scheme=scheme, raw=raw, rates=rates, coef=coef,
             k_ind=k_ind, tables=sel, bands=bands, rated=_rated_keys(raw),
             missing={"air": [], "water": []})

    # --- выбросы / сбросы ---
    def pay(medium, code, name, masses, k_ot_value, is_flare, rec=None):
        _pay_item(res, by_section, cx, medium, code, name, masses, k_ot_value, is_flare, rec)

    # признак испорченной базы (контракт ЗП3-5, sanitize_sources): без папки
    # площадки — только признаки по полям базы; сбой — не «признаков нет»,
    # а ЧЕРНОВИК_ с причиной (как сбой стража реквизитов, ЗБ-55)
    suspects = _suspects(ctx, res)
    air = [(i, p) for i, p in enumerate(ctx.pollutants) if p.medium == Medium.AIR]
    mark = (len(res.warnings), len(res.excluded), len(res.draft_notes))
    try:
        items = _air_items(ctx, res, air, suspects, sel["air"], coef.get("k_ot_default", 1))
    except Exception as e:  # noqa: BLE001 — сводка не построена: не молча
        # частичные записи сбойного разбора — убрать, расчёт по вкладке целиком
        del res.warnings[mark[0]:], res.excluded[mark[1]:], res.draft_notes[mark[2]:]
        items = [{"code": p.code, "name": p.name, "masses": _masses(p),
                  "k_ot": p.k_ot, "is_flare": getattr(p, "is_flare", False)}
                 for _i, p in air]
        _draft_note(res, "air",
                    f"сводка выбросов отчётной стадии не построена ({type(e).__name__}: "
                    f"{str(e)[:120]}) — плата по выбросам посчитана по всем записям вкладки "
                    f"ВЫБРОСЫ; проверьте перед сдачей")
    for it in items:
        pay(Medium.AIR, it["code"], it["name"], it["masses"], it["k_ot"], it["is_flare"])
    for i, p in enumerate(ctx.pollutants):
        if p.medium == Medium.AIR:
            continue
        # сброс: как раньше (ставка по коду или по наименованию — вода без
        # кода законна у действующего предприятия), кроме записей, которые
        # помечает признак S3 (сток с площадки из проекта, код вещества
        # воздуха, пустая запись)
        why = (suspects.get(i) or {}).get("record")
        if why:
            mass = sum((D(getattr(p, a, None)) for a in _MASS_ATTRS), Decimal(0))
            if mass > 0:
                _exclude(res, "water", i, p.code, p.name, mass, why, source=p.source)
            continue
        pay(p.medium, p.code, p.name, _masses(p), p.k_ot, getattr(p, "is_flare", False), rec=p)

    # ставки за год в справочнике программы нет — плата по веществу не
    # рассчитана: ЧЕРНОВИК_ с перечнем (волна ЗП-8, N-6 / М6-29: раньше —
    # «вещество отсутствует в перечне … (ст. 16.3 ФЗ-7)» о веществах, которые
    # в перечне есть, и чистовик с заниженной платой)
    if scheme != "out":
        for medium, items_missing in cx.missing.items():
            if items_missing:
                what = "выбросам" if medium == "air" else "сбросам"
                _draft_note(res, medium,
                            f"нет ставки за {_year_text(year)} в справочнике программы "
                            f"({len(items_missing)}): " + "; ".join(items_missing[:12])
                            + ("; …" if len(items_missing) > 12 else "")
                            + f" — плата по этим {what} не рассчитана; проверьте код и "
                              f"наименование вещества или обновите справочник ставок")
    # коэффициент к массе «сверх нормативов» по категории объекта — только
    # если такая масса есть (стационарные выбросы и сбросы, не ПНГ)
    if any(ln.band == "over" and ln.section in ("Р1", "Р4") for ln in res.lines):
        for text in bands["over_notes"]:
            if text not in res.warnings:
                res.warnings.append(text)
        for text in bands["over_draft"]:
            _draft_note(res, "", text)

    # --- размещение отходов (Р5 производство / Р6 ТКО / Р7-Р9) ---
    # ставки классов года; у лет схемы ПП № 913 — ставка ТКО IV класса по
    # году (waste_tko_by_year), а не общая ставка IV класса × индексация
    wclass = waste_class_rates(raw, year)
    wband = bands["waste"]
    waste_extra, extra_note = _waste_extra(raw, year, scheme)
    tko_no_year = False
    extra_warned = False
    decl = (ctx.extra or {}).get("declaration")
    decl = decl if isinstance(decl, dict) else {}
    oro = decl.get("oro")
    oro = oro if isinstance(oro, dict) else {}
    for w in waste_pay_records(ctx.wastes):
        sect = _waste_section(w)
        entry = _waste_entry(w, wclass, sect)
        rate = D(entry.get("rate", 0))
        placed = D(w.placed_norm) > 0 or D(w.placed_over) > 0
        if not year and sect == "Р6" and str(w.hazard_class) == "4" and placed:
            tko_no_year = True
        # ТКО: ставка установлена отдельным актом, дополнительный коэффициент
        # к ней не применяется (к остальным классам отходов — применяется);
        # с 2026 года к ставкам отходов I–V классов (кроме ТКО) —
        # дополнительный коэффициент года (подп. «б» п. 1 ПП № 2167), пока он
        # не установлен — 1 с предупреждением
        is_tko = sect == "Р6" and str(w.hazard_class) == "4" and wclass.get("4_tko") is not None
        if entry.get("no_extra"):
            k_w = Decimal("1")
        elif waste_extra is not None and not is_tko:
            k_w = waste_extra
        else:
            k_w = k_ind
            if extra_note and placed and not is_tko and not extra_warned:
                extra_warned = True
                if extra_note not in res.warnings:
                    res.warnings.append(extra_note)
        # стимулирующий коэффициент Кст (ст. 16.3 ФЗ-7): 0.3 / 0 / 1 (по умолч.)
        k_st = D(w.k_st) if getattr(w, "k_st", None) is not None else Decimal("1")
        if placed and str(oro.get("status", "")).strip().lower() in {"no_impact", "decision"}:
            _draft_note(res, "waste", "Объект отмечен как исключающий негативное воздействие. "
                        "Сверьте решение, его срок и объект по п. 7 ст. 16.3 ФЗ-7. "
                        "Расчёт предварительный, освобождение от платы не применено.")
        name = w.name or w.fkko_code
        if placed and k_st not in {D(v) for v in ("0", "0.3", "0.33", "0.49", "0.5", "0.67", "1")}:
            _draft_note(res, "waste", f"{name}: Кст={k_st} не подтверждён п. 6 ст. 16.3 ФЗ-7. "
                        "До проверки применён 1.")
            k_st = D(1)
        late = None
        if sect == "Р7" and placed:
            late = _byproduct_late(decl, w.fkko_code, year)
            if late is None:
                _draft_note(res, "waste", f"Раздел 7, {name}: подтвердите признание отходом при размещении "
                            "по подп. 1 п. 8 ст. 51.1 ФЗ-7, укажите дату образования и дату "
                            "размещения побочного продукта на объекте размещения отходов в "
                            "отчётном году. Без проверки основания и срока плата по этой "
                            "позиции не включена в итог.")
                continue
            if k_st != 1:
                _draft_note(res, "waste", f"Раздел 7, {name}: проверьте основание для Кст. "
                            "В расчёте раздела 7 этот коэффициент не применяется.")
            k_st = D(1)
        for band, mass in (("norm", D(w.placed_norm)), ("over", D(w.placed_over))):
            if mass <= 0:
                continue
            k_band = D(wband[band])
            row_kst = k_st
            if band == "over" and k_st == D("0.3"):
                row_kst = D(1)
                _warn_once(res, f"{name}: Кст 0,3 не применяется к сверхлимитной части "
                           "размещения (п. 6 ст. 16.3 ФЗ-7).")
            if late is not None:
                # В разделе 7 графы сумм различаются по сроку. Внутри срока
                # до 11 месяцев предел лимита определяет коэффициент, а не графу.
                band = "over" if late else "norm"
                if late:
                    k_band = D(52)
            amount = money(mass * rate * k_w * k_band * row_kst)
            line = PayLine("waste", w.fkko_code, w.name or w.fkko_code, band,
                           mass, rate, k_w, k_band, row_kst, amount, sect)
            if scheme == "out":
                line.no_rate = "not_in_table"
                line.warning = no_rate_text(year)
            res.lines.append(line)
            by_section[sect] += amount
            res.total_waste += amount
    if tko_no_year:
        res.warnings.append(
            "Отчётный год не указан — ставка за размещение ТКО IV класса по году не определена: "
            "применена общая ставка IV класса с коэффициентом индексации; укажите год во вкладке "
            "ОТЧЁТНОСТЬ")
    border = _border_region_warning(ctx, year, raw)
    if border:
        res.warnings.append(border)

    res.by_section = {k: money(v) for k, v in by_section.items()}
    res.total_air = money(res.total_air)
    res.total_water = money(res.total_water)
    res.total_waste = money(res.total_waste)
    res.total = money(res.total_air + res.total_water + res.total_waste
                      + res.by_section["Р2"] + res.by_section["Р3"])
    return res


def _masses(p) -> dict:
    """Корзины записи вкладки: {"norm", "limit", "over"} → значение как в базе."""
    return {"norm": p.mass_norm, "limit": p.mass_limit, "over": p.mass_over}


def _pay_item(res: PaymentResult, by_section: dict, cx, medium, code, name, masses: dict,
              k_ot_value, is_flare: bool, rec=None) -> None:
    """Строки платы одного вещества по корзинам norm / limit / over (масса ≤ 0
    — без строки): ставка по коду (сбросы — и по наименованию) из таблицы
    раздела плательщика (rate_tables), коэффициенты корзин года и категории
    (band_coefficients), Кво (п. 6.1 ст. 16.3), Кп (взвешенные вещества
    ПП № 913), масса фосфат-иона по фосфору × 3,066 (сноска ***),
    предупреждения о ставке. rec — запись вкладки СБРОСЫ (признаки сброса)."""
    medium = medium if isinstance(medium, Medium) else Medium(str(medium))
    is_air = medium == Medium.AIR
    coef = cx.coef
    tkey = cx.tables["air_key"] if is_air else cx.tables["water_key"]
    table = cx.tables["air"] if is_air else cx.tables["water"]
    refs = cx.refs["air" if is_air else "water"]
    entry, key = _find_rate(table, code, name, refs)
    rejected = ""     # код записи указывает на другую позицию этой же таблицы
    if not is_air and entry and name:
        # сброс: код из другого перечня (0143 — «Аммоний-ион» в ставках за
        # сбросы, марганец — в перечне воздуха), а наименование — другая
        # позиция ставок за сбросы: наименование надёжнее кода (см. _find_rate)
        other, okey = _find_rate(table, "", name, refs)
        if other is not None and okey != key and not _same_position(name, entry.get("name")):
            res.warnings.append(
                f"{name} (код {code}): по коду в перечне ставок за сбросы — «{entry.get('name')}», "
                f"по наименованию — «{other.get('name')}»; применена ставка по наименованию — "
                f"проверьте код вещества во вкладке СБРОСЫ")
            entry, key = other, okey
            rejected = sanitize.norm_code(code) or str(code or "").strip()
    # вещество организации водоотведения, которого нет в разделе VI / VII, —
    # общая ставка раздела II (с предупреждением)
    general = cx.tables.get("water_general") if not is_air else None
    if (entry is None or not D(entry.get("rate"))) and general:
        g_entry, g_key = _find_rate(general, code, name, refs)
        if g_entry is not None:
            text = (f"{name} ({g_key or code}): в {section_label(tkey)} позиции нет — применена "
                    f"ставка раздела II")
            if text not in res.warnings:
                res.warnings.append(text)
            entry, key, tkey = g_entry, g_key, "water"
    if entry is None and not is_air and _PHOSPHATE_SALT_RX.match(_plain_digits(name)):
        # соль фосфорной кислоты: ставка позиции «Фосфат-ион» к массе соли не
        # применяется (масса соли ≠ масса иона) — без ставки, с подсказкой
        pos = next((r for r in table.values() if isinstance(r, dict) and r.get("phosphate_p")), None)
        if pos is not None:
            _warn_once(res, f"{name}: не фосфат-ион (соль или соединение фосфорной кислоты) — ставка "
                            f"позиции «{_position_name(pos)}» к массе вещества не применяется; если это "
                            f"фосфаты, пересчитайте массу на фосфат-ион (или по фосфору) и укажите "
                            f"вещество как «{_position_name(pos)}»")
    if cx.scheme == "out":
        entry = None                    # год вне справочника — ставки не применяются
    rate = D(entry["rate"]) if entry else Decimal("0")
    # часть ставок применяется без дополнительного коэффициента
    k_here = Decimal("1") if (entry or {}).get("no_extra") else cx.k_ind
    k_ot = D(k_ot_value) if k_ot_value is not None else D(coef.get("k_ot_default", 1))
    if k_ot < 1:
        res.warnings.append(
            f"{name} ({code}): коэффициент территории {k_ot} < 1 — "
            f"проверьте (обычно 1, для ООПТ 2)")
    # масса фосфат-иона по фосфору × 3,066 (сноска *** № 2887-р) — в массе
    # строки (графы «коэффициент к массе» в бланке нет)
    factor = _phosphate(res, cx, entry, name)
    k_vo, ppee = (Decimal("1"), False) if is_air else _vo_coefficient(res, cx, key, entry, name, rec)
    k_p = Decimal("1") if is_air else _ss_coefficient(res, cx, key, entry, name, rec, masses)
    bands = cx.bands["flare" if (is_air and is_flare) else ("air" if is_air else "water")]
    missing_noted = False
    for band in _BANDS:
        mass = D(masses.get(band))
        if mass <= 0:
            continue
        k_band = D(bands[band])
        if ppee and band in ("limit", "over"):
            k_band = Decimal("1")       # п. 6.1 ст. 16.3, абзац второй
        note = ""
        if factor != 1:
            pay_mass = mass * factor
            note = (f"масса по фосфору {_mass_text(mass)} т × {_mass_text(factor)} = "
                    f"{_mass_text(pay_mass)} т (ионная форма, сноска *** к ставкам платы)")
            text = f"{name}: {note}"
            if text not in res.warnings:
                res.warnings.append(text)
        else:
            pay_mass = mass
        k_extra = k_ot * k_vo * k_p
        amount = money(pay_mass * rate * k_here * k_band * k_extra)
        # ставка 0 — это тоже «нет ставки»: раньше нулевая строка
        # справочника считалась найденной и плата обнулялась молча
        no_rate = ""
        if entry and rate > 0:
            # ставка взята по другой позиции (пыль древесная → 2902):
            # скажем об этом, но плату начисляем
            warn = ""
            if entry.get("as_code"):
                text = (f"{name} ({key or code}): применена {entry.get('note') or 'ставка позиции ' + entry['as_code']}")
                if text not in res.warnings:
                    res.warnings.append(text)
        else:
            # ставки нет: «ставка не установлена» (ст. 16.3 ФЗ-7) — только для
            # кода из перечня rates_nvos['unrated'], которого нет ни в одной
            # таблице ставок; иначе — нейтрально: ставки за год в справочнике
            # программы нет (без утверждений о норме), ЧЕРНОВИК_
            law = _unrated_text(cx, key, code)
            if law and cx.scheme != "out":
                no_rate, warn = "unrated", law
            else:
                no_rate, warn = "not_in_table", no_rate_text(cx.year)
                if not missing_noted and cx.scheme != "out":
                    missing_noted = True
                    label = " ".join(x for x in (sanitize.norm_code(code), str(name or "").strip()) if x)
                    if label and label not in cx.missing[medium.value]:
                        cx.missing[medium.value].append(label)
        if is_air:
            sect = ("Р3" if band == "over" else "Р2") if is_flare else "Р1"
        else:
            sect = "Р4"
        line = PayLine(medium.value, key or code, name, band, pay_mass,
                       rate, k_here, k_band, k_extra, amount, sect, warn,
                       record_code="" if rejected else sanitize.norm_code(code),
                       rejected_code=rejected, no_rate=no_rate, k_vo=k_vo, k_p=k_p,
                       note=note, rate_table=tkey,
                       rate_name=_position_name(entry) if factor != 1 else "")
        res.lines.append(line)
        by_section[sect] += amount
        if warn:
            # одно вещество — одно предупреждение (а не по разу на корзину)
            text = f"{name} ({key or code}): {warn}"
            if text not in res.warnings:
                res.warnings.append(text)
        if sect == "Р1":
            res.total_air += amount       # только стационарные (без ПНГ)
        elif sect == "Р4":
            res.total_water += amount


def _same_position(name, official) -> bool:
    """Наименование записи — та же позиция перечня, что official: совпадает
    после norm_name или одно начинается с другого целым словом («Нефтепродукты»
    ≡ «Нефтепродукты (нефть, …)», «Аммоний» ≡ «Аммоний-ион»)."""
    a, b = sanitize.norm_name(name), sanitize.norm_name(official)
    if not a or not b:
        return True
    if a == b:
        return True
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return long_.startswith(short) and not long_[len(short)].isalnum()


# ── выбросы по сводке отчётной стадии (ЗП3-8) ───────────────────────────

def _tab_key(code, name) -> str:
    """Ключ вещества — как у сводки air_inventory._aggregate: код (к четырём
    знакам), иначе код как записан, иначе наименование строчными."""
    return sanitize.norm_code(code) or (code or "") or str(name or "").lower()


def _total(p) -> Decimal:
    return sum((D(getattr(p, a, None)) for a in _MASS_ATTRS), Decimal(0))


def _negative(p) -> bool:
    return any(D(getattr(p, a, None)) < 0 for a in _MASS_ATTRS)


def _mass_text(value) -> str:
    return num.doc(value) or "0"


def _exclude(res: PaymentResult, medium: str, index: int, code, name, mass, reason: str,
             field_name: str = "record", draft: bool = True, source: str = "") -> None:
    """Запись (или её поле лимит / сверх) не взята в плату — в res.excluded и
    предупреждением «в плату не включено: <код имя> <масса> т — <причина>».
    source — происхождение массы записи (Pollutant.source): по нему видно,
    меняет ли исключение решение «массы только проектные» (draft_reasons)."""
    code = str(code or "").strip()
    name = str(name or "").strip()
    res.excluded.append({"medium": medium, "index": index, "code": code, "name": name,
                         "field": field_name, "mass": D(mass), "reason": reason, "draft": draft,
                         "source": str(source or "")})
    label = " ".join(x for x in (code, name) if x) or "—"
    what = "сброс " if medium == "water" else ""
    text = (f"{EXCLUDED_PREFIX}: {what}{label} {_mass_text(mass)} т{_FIELD_RU.get(field_name, '')}"
            f" — {reason}")
    if text not in res.warnings:
        res.warnings.append(text)


def _draft_note(res: PaymentResult, medium: str, text: str) -> None:
    if not any(n["text"] == text for n in res.draft_notes):
        res.draft_notes.append({"medium": medium, "text": text})
    if text not in res.warnings:
        res.warnings.append(text)


def _suspects(ctx: ReportContext, res: PaymentResult) -> dict:
    """{индекс записи в ctx.pollutants: {поле: причина}} по
    sanitize_sources.ai_pollutant_suspects(ctx) (без site_dir — признаки по
    полям базы). Сбой проверки — {} и причина ЧЕРНОВИК_."""
    try:
        from ecodoc.core import sanitize_sources as ss
        found = ss.ai_pollutant_suspects(ctx)
    except Exception as e:  # noqa: BLE001
        _draft_note(res, "", f"проверка испорченных записей вкладок ВЫБРОСЫ / СБРОСЫ не выполнена "
                             f"({type(e).__name__}: {str(e)[:120]}) — проверьте записи перед сдачей")
        return {}
    out: dict = {}
    for s in found or []:
        try:
            out.setdefault(int(s.get("index")), {})[str(s.get("field") or "")] = str(s.get("reason") or "")
        except (TypeError, ValueError):
            continue
    return out


def _group_records(good: list, k_default) -> list[list]:
    """Записи вкладки одного вещества [(index, Pollutant, корзины)] — по
    группам «факел ПНГ × коэффициент территории» (Кот не задан — Кот по
    умолчанию); порядок групп — по первой записи."""
    groups: dict = {}
    for i, p, m in good:
        kot = D(p.k_ot) if p.k_ot is not None and str(p.k_ot).strip() != "" else D(k_default)
        groups.setdefault((bool(getattr(p, "is_flare", False)), kot), []).append((i, p, m))
    return list(groups.values())


def _merge_group(recs: list) -> dict:
    """Корзины группы записей: запись с массой в корзинах, пустых у
    предыдущих, — складывается (норматив в одной записи, лимит ВСВ из
    разрешения — в другой); та же корзина с той же массой — повтор (взят один
    раз, repeats); та же корзина с другой массой — conflicts (Х-44).
    → {flare, rep (index, Pollutant) — первая запись с массой, иначе первая;
    first — её индекс, masses, has_mass, parts — записей, давших массу,
    repeats, conflicts, kinds — корзины по записям для текста}."""
    acc = {b: Decimal(0) for b in _BANDS}
    rep, parts, repeats, conflicts = None, 0, [], []
    for i, p, m in recs:
        if not any(m[b] > 0 for b in _BANDS):
            continue
        if rep is None:
            rep = (i, p)
        overlap = [b for b in _BANDS if m[b] > 0 and acc[b] > 0]
        if any(m[b] != acc[b] for b in overlap):
            conflicts.append((i, p, m))
            continue
        new = [b for b in _BANDS if m[b] > 0 and acc[b] == 0]
        if new:
            parts += 1
            for b in new:
                acc[b] = m[b]
        else:
            repeats.append((i, p, m))
    if rep is None and recs:
        rep = (recs[0][0], recs[0][1])
    flare = bool(getattr(recs[0][1], "is_flare", False)) if recs else False
    return {"flare": flare, "rep": rep, "first": rep[0] if rep else -1, "masses": acc,
            "has_mass": any(v > 0 for v in acc.values()), "parts": parts,
            "repeats": repeats, "conflicts": conflicts,
            "k_ot": recs[0][1].k_ot if recs else None}


def _split_text(groups: list) -> str:
    """Чем различаются записи вещества: «стационарные и факел ПНГ», «разный
    коэффициент территории», «корзины в разных записях»."""
    out = []
    paid = [g for g in groups if g["has_mass"]]
    flares = {g["flare"] for g in paid}
    if len(flares) > 1:
        out.append("стационарные источники и факел ПНГ")
    if len(paid) > len(flares):            # группы различаются ещё и Кот
        out.append("разный коэффициент территории")
    if any(g["parts"] > 1 for g in groups):
        out.append("корзины в разных записях")
    return ", ".join(out) or "разные записи"


def _air_items(ctx: ReportContext, res: PaymentResult, air: list, suspects: dict,
               table: dict, k_default=1) -> list[dict]:
    """Вещества воздуха к оплате по сводке отчётной стадии:
    [{code, name, masses {norm, limit, over}, k_ot, is_flare}]; что в плату не
    идёт — в res.excluded / warnings, причины ЧЕРНОВИК_ — в res.draft_notes.

    Масса вещества — сводка air_inventory.substance_totals. Записи вкладки
    одного кода делятся на группы «факел ПНГ × коэффициент территории» (Р1 и
    Р2 / Р3, две территории — не повтор); внутри группы корзины записей
    складываются (норматив в одной записи, лимит ВСВ — в другой), повтор —
    только та же корзина: с той же массой — взят один раз, с другой — в плату
    не идёт (Х-44, ЧЕРНОВИК_). Поле лимит / сверх, помеченное признаком, — без
    него. Если масса сводки взята из вкладки (у вещества нет ИЗАВ —
    действующее предприятие без перечня источников, или у источников 0),
    каждая группа платится по своим корзинам, как раньше. Если масса — Σ по
    источникам: факел ПНГ и другой Кот — как записаны, основная группа
    (стационарные, Кот первой записи) — лимит и сверх из вкладки, норматив =
    масса сводки − факел / другой Кот − лимит − сверх (меньше 0 — ЧЕРНОВИК_).
    Ни одна запись вкладки не взята в плату — масса только у ИЗАВ: плата по
    выбросам не рассчитывается (как без вкладки — так же будет и после
    исправления базы)."""
    from ecodoc.development import air_inventory as ai
    if not air:
        rows = ai.substance_totals(ctx)
        if rows:
            res.warnings.append(
                f"во вкладке ВЫБРОСЫ нет веществ воздуха, а у ИЗАВ отчётной стадии они есть "
                f"({len(rows)}) — плата по выбросам не рассчитана: перенесите массы во вкладку "
                f"ВЫБРОСЫ (пересчёт масс по источникам)")
        return []
    rows = ai.substance_totals(ctx)
    notes = ai.summary_notes(ctx)
    summary = {}
    for r in rows:
        summary.setdefault(_tab_key(r.get("code"), r.get("name")), r)
    tab: dict[str, list] = {}
    for i, p in air:
        k = _tab_key(p.code, p.name)
        if k:
            tab.setdefault(k, []).append((i, p))
    foreign = {_tab_key(f.get("code"), f.get("name")) for f in notes.get("foreign") or []}
    twins = {sanitize.norm_code(d.get("code")) or str(d.get("code") or ""): d.get("twin") or ""
             for d in notes.get("dropped") or []}
    stage = ""
    try:
        from ecodoc.core import sanitize_sources as ss
        stage = ss.site_stage(ctx)
    except Exception:  # noqa: BLE001
        stage = ""

    def record_reason(i) -> str:
        return (suspects.get(i) or {}).get("record") or ""

    def code_hint(name) -> str:
        entry, key = _find_rate(table, "", name)
        return f" (по наименованию — {key})" if entry is not None and str(key).isdigit() else ""

    def no_code_reason(name) -> str:
        return (f"вещество без кода{code_hint(name)}: плата по выбросам начисляется по веществу "
                f"перечня с кодом — укажите код во вкладке ВЫБРОСЫ")

    def rate_name_only(name) -> bool:
        """Позиция ставок воздуха БЕЗ кода («имя:…» — фосген, пыль каменного
        угля…): такое вещество законно записано без кода."""
        entry, key = _find_rate(table, "", name)
        return entry is not None and not str(key).isdigit()

    def exclude_record(i, p, why, draft=True):
        mass = _total(p)
        if mass != 0:
            _exclude(res, "air", i, p.code, p.name, mass, why, draft=draft, source=p.source)

    def record_masses(i, p) -> dict:
        """Корзины записи; поле лимит / сверх, помеченное признаком, — 0 и в
        res.excluded (как после «Проверки данных»)."""
        m = {"norm": D(p.mass_norm), "limit": D(p.mass_limit), "over": D(p.mass_over)}
        for band, attr in (("limit", "mass_limit"), ("over", "mass_over")):
            why = (suspects.get(i) or {}).get(attr)
            if m[band] > 0 and why:
                _exclude(res, "air", i, p.code, p.name, m[band], why, field_name=attr,
                         source=p.source)
                m[band] = Decimal(0)
        return m

    def note_group(code, g, strict: bool, total=None) -> None:
        """Повторы внутри группы. strict (масса группы — как записана): запись с
        другой массой в той же корзине в плату не идёт (Х-44, ЧЕРНОВИК_), с той
        же — взята один раз. Иначе (масса — Σ по источникам) — только
        предупреждение: корзины по первой записи."""
        for i, p, m in g["conflicts"]:
            if strict:
                # масса записи — без поля, уже названного признаком
                _exclude(res, "air", i, p.code, p.name, sum(m.values(), Decimal(0)),
                         f"вещество записано во вкладке ВЫБРОСЫ повторно с другой массой в той же "
                         f"корзине — в плату взята первая запись "
                         f"({_mass_text(sum(g['masses'].values(), Decimal(0)))} т)", source=p.source)
            else:
                res.warnings.append(f"{code} {p.name}: вещество записано во вкладке ВЫБРОСЫ повторно "
                                    f"({_mass_text(_total(p))} т) — масса в плате по сводке выбросов "
                                    f"(Σ по источникам {_mass_text(total)} т), корзины — по первой записи")
        for i, p, m in g["repeats"]:
            res.warnings.append(f"{code} {p.name}: вещество записано во вкладке ВЫБРОСЫ повторно "
                                f"с той же массой — в плату взято один раз")

    def item(code, r, g, masses) -> dict:
        rec = g["rep"][1] if (g is not None and g["rep"] is not None) else None
        return {"code": code or (rec.code if rec else ""),
                "name": (rec.name if rec else "") or r.get("name") or "",
                "masses": masses,
                "k_ot": rec.k_ot if rec else None,
                "is_flare": bool(g["flare"]) if g is not None else False,
                "from_record": rec is not None}

    items: list[dict] = []
    order = list(tab) + [k for k in summary if k not in tab]
    for k in order:
        recs = tab.get(k, [])
        r = summary.get(k)
        code = sanitize.norm_code(r.get("code") if r else "") or (
            sanitize.norm_code(recs[0][1].code) if recs else "")
        if r is not None and not code and not rate_name_only(r.get("name")):
            r = None                       # вещество без кода — в плату не идёт
        if r is None:
            # запись вкладки не в сводке отчётной стадии / без кода — в плату не
            # идёт; причина — признак испорченной записи, отсутствие кода,
            # отрицательная масса, группа суммации, дубль 0401, другая стадия
            orig = summary.get(k)
            if orig is not None and orig.get("from_sources") and (orig.get("src_t") or 0) > 0:
                # вещество без кода у ИЗАВ: масса источников тоже не в плате
                _exclude(res, "air", -1, "", orig.get("name"),
                         num.to_decimal(orig.get("src_t")) or 0,
                         f"у ИЗАВ вещество записано без кода{code_hint(orig.get('name'))} — укажите "
                         f"код вещества у источника")
            for i, p in recs:
                why, draft = record_reason(i), True
                pcode = sanitize.norm_code(p.code)
                if why:
                    pass
                elif not pcode and not rate_name_only(p.name):
                    why = no_code_reason(p.name)
                elif _negative(p):
                    why = "отрицательная масса — в сводку выбросов не взята"
                elif sanitize.is_sum_group(p.code):
                    why, draft = ("группа суммации, а не вещество — её масса учтена кодами "
                                  "веществ группы"), False
                elif pcode in twins:
                    why, draft = (f"сумма «углеводородов» распечатки АТП — дубль {twins[pcode]} "
                                  f"той же массы"), False
                elif k in foreign:
                    why = (f"вещества нет у ИЗАВ отчётной стадии"
                           + (f" («{stage}»)" if stage and stage != "*" else "")
                           + " — вне сводки выбросов")
                else:
                    why = "вещества нет в сводке выбросов отчётной стадии"
                exclude_record(i, p, why, draft)
            continue
        # записи вкладки этого вещества: отрицательная масса в сводку не идёт;
        # запись, помеченная признаком целиком (record), — ни массой, ни корзинами;
        # поле лимит / сверх с признаком — без него (как после «Проверки данных»)
        good = []
        for i, p in recs:
            if _negative(p):
                exclude_record(i, p, "отрицательная масса — в сводку выбросов не взята")
            elif record_reason(i):
                exclude_record(i, p, record_reason(i))
            else:
                good.append((i, p, record_masses(i, p)))
        total = num.to_decimal(r.get("t_year")) or Decimal(0)
        from_tab = (not r.get("from_sources")) or (r.get("tab_t") or 0) > 0
        # записи одного кода — по группам «факел ПНГ × коэффициент территории»
        # (ревью ЗП3-8: стационарные и факельные записи, две территории — не
        # повтор, а разные строки Р1 / Р2–Р3 и разный Кот); внутри группы корзины
        # записей складываются, повтор — только та же корзина (Х-44)
        groups = [_merge_group(g) for g in _group_records(good, k_default)]
        label = (good[0][1].name if good else "") or r.get("name") or ""
        if from_tab:
            # масса сводки — масса записей вкладки (вещество без ИЗАВ): каждая
            # группа — по своим корзинам, как раньше
            if not any(g["has_mass"] for g in groups):
                continue                   # масса сводки — масса исключённой записи
            paid = Decimal(0)
            for g in groups:
                note_group(code, g, strict=True)
                if g["has_mass"]:
                    items.append(item(code, r, g, g["masses"]))
                    paid += sum(g["masses"].values(), Decimal(0))
            if sum(g["parts"] for g in groups) > 1 and paid != total:
                # не молча: другие документы по сводке видят одну запись
                res.warnings.append(
                    f"{code} {label}: во вкладке ВЫБРОСЫ несколько записей вещества ("
                    + _split_text(groups) + f") — в плату взяты все ({_mass_text(paid)} т); "
                    f"сводка выбросов отчётной стадии (инвентаризация, 2-ТП (воздух)) берёт одну "
                    f"запись — {_mass_text(total)} т")
            continue
        # масса сводки — Σ по источникам: группа «стационарные с первым Кот» —
        # основная (её лимит / сверх, норматив = остаток сводки); факел ПНГ и
        # другой Кот — как записаны (их масса вычитается из сводки)
        main = next((g for g in groups if not g["flare"]), None)
        others = [g for g in groups if g is not main and g["has_mass"]]
        for g in others:
            note_group(code, g, strict=True)
        if main is not None:
            note_group(code, main, strict=False, total=total)
        other_t = sum((sum(g["masses"].values(), Decimal(0)) for g in others), Decimal(0))
        rest = total - other_t
        if rest < 0:
            _draft_note(res, "air",
                        f"{code} {label}: масса записей вкладки ВЫБРОСЫ на факеле ПНГ / с другим "
                        f"коэффициентом территории ({_mass_text(other_t)} т) больше массы вещества в "
                        f"сводке выбросов ({_mass_text(total)} т) — проверьте записи")
            rest = Decimal(0)
        mm = main["masses"] if main is not None else {}
        limit, over = D(mm.get("limit")), D(mm.get("over"))
        if limit + over > rest:
            _draft_note(res, "air",
                        f"{code} {label}: масса в корзинах лимит / сверх во вкладке ВЫБРОСЫ "
                        f"({_mass_text(limit + over)} т) больше массы вещества в сводке выбросов "
                        f"({_mass_text(total)} т"
                        + (f", без факела ПНГ / другого Кот — {_mass_text(rest)} т" if others else "")
                        + ") — в плату взята масса сводки, норматив 0; проверьте корзины")
            over = min(over, rest)
            limit = min(limit, rest - over)
        norm = rest - limit - over
        if main is not None and D(mm.get("norm")) == norm:
            norm = D(mm.get("norm"))       # то же число — запись как в базе («0.153450»)
        out = [(main, {"norm": norm, "limit": limit, "over": over})] if (
            main is not None or norm + limit + over > 0) else []
        out += [(g, g["masses"]) for g in others]
        out.sort(key=lambda x: x[0]["first"] if x[0] is not None else -1)
        for g, masses in out:
            items.append(item(code, r, g, masses))
    if items and not any(it["from_record"] for it in items):
        # ни одна запись вкладки не взята в плату — масса только у ИЗАВ: как
        # без вкладки (после исправления базы будет так же)
        res.warnings.append(
            f"во вкладке ВЫБРОСЫ нет записей веществ воздуха, взятых в плату, а у ИЗАВ отчётной "
            f"стадии вещества есть ({len(items)}) — плата по выбросам не рассчитана: перенесите "
            f"массы во вкладку ВЫБРОСЫ (пересчёт масс по источникам)")
        items = []
    mism = ai.mass_mismatch(ctx)
    if mism:
        _draft_note(res, "air", ai.MISMATCH_NOTE + " (" + ", ".join(
            str(m.get("code") or m.get("name") or "—") for m in mism) + ") — в плату взята масса сводки")
    return items


def _excluded_list(ex: list) -> str:
    parts = [" ".join(x for x in (e["code"], e["name"][:60]) if x) + f" {_mass_text(e['mass'])} т"
             + _FIELD_RU.get(e["field"], "") for e in ex]
    return "; ".join(parts[:12]) + ("; …" if len(parts) > 12 else "")


#: место ввода признака «проектные массы выбросов приняты как фактические»
#: (ключ air_fact_confirmed; поля в окне нет) — словами окна, как у отчёта
#: декларации (report.AIR_FACT_PLACE), без ключа базы в тексте причины
_AIR_FACT_PLACE = places.json_place("признак «проектные массы выбросов приняты как фактические»",
                                    '"air_fact_confirmed": true')


def draft_reasons(res: PaymentResult, air_counted: bool = True,
                  if_confirmed: tuple | None = None) -> list[str]:
    """Почему декларация выходит только ЧЕРНОВИК_ (пусто — чистовик): записи,
    не взятые в плату (в предупреждениях «в плату не включено: …»), и прочие
    причины расчёта (масса в корзинах больше сводки, расхождение вкладки
    ВЫБРОСЫ со сводкой > 5 %, сбой проверки).

    air_counted=False — плата по выбросам не рассчитывается (массы, взятые в
    плату, только проектные — report.air_not_counted): причины по выбросам на
    суммы документа не влияют, кроме записей вкладки ВЫБРОСЫ, не взятых в плату
    целиком (испорченные, без кода, вне сводки), — решение «только проект»
    принято без них, база испорчена: ЧЕРНОВИК_ с пояснением, что будет с
    выбросами после исправления (запись без источника — то же, плата не
    рассчитывается; запись с источником учёта, получив код, снимет «только
    проект» — плата по сводке) и при подтверждении учёта (if_confirmed =
    (Σ масс, Σ руб.) плата по сводке)."""
    out = []
    ex = [e for e in res.excluded if e.get("draft") and (air_counted or e.get("medium") != "air")]
    if ex:
        out.append(f"в плату не включены записи вкладок ВЫБРОСЫ / СБРОСЫ ({len(ex)}): "
                   + _excluded_list(ex)
                   + " — причины в предупреждениях «в плату не включено»; исправьте записи "
                     "(вкладки ВЫБРОСЫ / СБРОСЫ, «Проверка данных»)")
    if not air_counted:
        # решение «только проект» принято без этих записей, а с ними было бы
        # иным (масса не проектная — учёт или пустой source): база испорчена,
        # документ зависит от исключения — ЧЕРНОВИК_; исключённая запись с
        # проектной массой решения не меняет (фикстура объекта Б: 2704 / 0401
        # из ООС эксплуатации) — черновика не даёт
        from ecodoc.core import sanitize_sources as ss
        held = [e for e in res.excluded if e.get("draft") and e.get("medium") == "air"
                and e.get("field") == "record"
                and (e.get("index") if e.get("index") is not None else -1) >= 0
                and not ss.is_project_mass(e.get("source"))]
        if held:
            text = (f"в базе записи вкладки ВЫБРОСЫ, не взятые в плату ({len(held)}): "
                    + _excluded_list(held)
                    + " — без них массы выбросов только проектные (ООС / НДВ): плата по выбросам "
                      "не рассчитывается (Раздел 1 без строк)")
            # что будет после исправления, зависит от происхождения записи:
            # без источника (мусор прежнего автоприёма) — удаляется, решение то
            # же; с источником учёта (ПЭК, протокол, 2-ТП…) — после исправления
            # (код вещества) запись войдёт в плату, и массы перестанут быть
            # только проектными (ревью ЗП3-8: черновик предсказывает итог)
            fact = [e for e in held if str(e.get("source") or "").strip()]
            if len(fact) < len(held):
                text += (", так же будет и после исправления записей"
                         + (" без источника" if fact else "")
                         + ", пока учёт не подтверждён")
            if fact:
                srcs = sorted({str(e["source"]).strip()[:40] for e in fact})
                text += (f"; записи с источником учёта ({len(fact)}: «" + "», «".join(srcs[:3])
                         + ("», …" if len(srcs) > 3 else "»")
                         + "): если это учёт и после исправления (код вещества, вещество ИЗАВ "
                           "отчётной стадии) запись войдёт в плату, массы перестанут быть только "
                           "проектными — выбросы пойдут в плату по сводке отчётной стадии")
            if if_confirmed and D(if_confirmed[0]) > 0:
                amount = fmt_money(if_confirmed[1]).replace(".", ",")
                text += (f"; если проектные массы принять как фактические ({_AIR_FACT_PLACE}), "
                         f"выбросы пойдут в плату по сводке отчётной стадии — "
                         f"Σ {_mass_text(if_confirmed[0])} т, {amount} руб.")
            out.append(text + " — исправьте записи (вкладка ВЫБРОСЫ, «Проверка данных»)")
    out += [n["text"] for n in res.draft_notes if air_counted or n.get("medium") != "air"]
    return out


# ── код вещества для печати (ЗП-5, П4-1) ────────────────────────────────

#: начало ключа позиции ставок без кода в data/rates_nvos.json («имя:фосген»)
NAME_KEY_PREFIX = "имя:"


def display_codes(lines, records=()) -> list[str]:
    """Графа «Код» строк расчёта — по строкам (XML декларации <Код>, служебный
    лист «Разделы 2-3 (ПНГ)», табл. 10.1.2 ООС).

    PayLine.code — КЛЮЧ СТАВКИ (_pay_item: key or code); у позиции ставок без
    кода это служебный «имя:…» (ревью ЗП-4 П4-1 / docs-1: в XML декларации
    печаталось «имя:ацетальдегид» вместо 1317, у фосгена без кода —
    «имя:фосген»). Такой ключ — не код: печатается код записи, из которой
    строка (PayLine.record_code), иначе код записи с тем же наименованием
    (records — пары (код, наименование) записей той же среды из
    ctx.pollutants), у записи кода нет — пусто. Код-ключ (цифры, код ФККО)
    — как есть. Ключ PayLine.code не меняется. Перенос
    development/oos._line_codes (то же поведение; сигнатуру не менять — её
    берёт ООС).

    Код, который расчёт отверг (PayLine.rejected_code: в той же таблице
    ставок это другая позиция — «Марганец» 0143 в сбросах, где 0143 —
    «Аммоний-ион»), не печатается: ни из record_code (он пуст), ни из записи
    с тем же наименованием (пара «наименование — отвергнутый код» из records
    пропускается). Иначе в <Код> Марганца ушёл бы код Аммоний-иона, а по нему
    — чужие НДС/ВРС (ревью ЗП-5)."""
    rejected = {(sanitize.norm_name(getattr(ln, "name", "")),
                 sanitize.norm_code(getattr(ln, "rejected_code", "")))
                for ln in lines if getattr(ln, "rejected_code", "")}
    by_name: dict[str, str] = {}
    for code, name in records or ():
        c, n = sanitize.norm_code(code), sanitize.norm_name(name)
        if c and n and (n, c) not in rejected:
            by_name.setdefault(n, c)
    out = []
    for ln in lines:
        c = str(getattr(ln, "code", "") or "").strip()
        if not c or c.startswith(NAME_KEY_PREFIX):
            c = (str(getattr(ln, "record_code", "") or "").strip()
                 or by_name.get(sanitize.norm_name(getattr(ln, "name", "")), ""))
        out.append(c)
    return out


def _ref_tables(rates: dict, medium: str) -> list:
    """Таблицы ставок среды medium всех редакций справочника (годы
    rates_by_year — с последнего, затем ставки 2018 года ПП № 913): по ним
    наименование записи переводится в ключ позиции — ключи позиций общие для
    всех таблиц, а наименования у редакций разные («Нитрит-ион» — «Нитрит-
    анион», «Сульфат-ион» — «Сульфат-анион (сульфаты)»)."""
    out = []
    by_year = rates.get("rates_by_year") or {}
    for y in sorted((y for y in by_year if str(y).isdigit()), key=int, reverse=True):
        t = (by_year.get(y) or {}).get(medium)
        if isinstance(t, dict):
            out.append(t)
    if isinstance(rates.get(medium), dict):
        out.append(rates[medium])
    return out


def _find_rate(table: dict, code, name, refs=None) -> tuple[dict | None, str]:
    """Ставка вещества по коду, а если код не совпал — по наименованию.

    Код ищем нормализованным: в перечнях ЗВ он четырёхзначный с ведущим нулём
    («0301»), а из документов и от ИИ приходит как «301» — без нормализации
    ставка не находилась и плата молча обнулялась.

    Поиск по наименованию нужен для сбросов: коды ЗВ для водных объектов и для
    воздуха — разные перечни, и в документах у одного и того же вещества
    («аммоний-ион») код может стоять из чужого перечня. Наименование в такой
    ситуации надёжнее кода.

    Наименование не совпало с наименованием таблицы года — ключ позиции
    «имя:» + наименование и ключ позиции с тем же наименованием в таблицах
    refs (другие редакции, _ref_tables): за 2018–2024 годы (ПП № 913)
    «Нитрит-ион», «Сульфат-ион», «Хлорид-ион» находят позиции «Нитрит-анион»,
    «Сульфат-анион (сульфаты)», «Хлорид-анион (хлориды)» — раньше ставка 0,
    ЧЕРНОВИК_. Совпадение только точное (после norm_name), без похожих."""
    key = sanitize.norm_code(code) or str(code or "").strip()
    entry = table.get(key) or table.get(str(code or "").strip())
    if entry:
        return entry, key
    nm = sanitize.norm_name(name)
    if not nm:
        return None, key
    for k, row in table.items():
        if not isinstance(row, dict):
            continue                    # служебные ключи вроде "_note"
        if sanitize.norm_name(row.get("name")) == nm:
            return row, k
    # «Фосфаты (по фосфору)», «Фосфор фосфатов» — позиция «Фосфат-ион***»
    # (сноска *** № 2887-р: масса по фосфору пересчитывается — _phosphate);
    # только в таблицах, где позиция помечена phosphate_p
    if _PHOSPHATE_RX.match(_plain_digits(name)):
        for k, row in table.items():
            if isinstance(row, dict) and row.get("phosphate_p"):
                return row, k
    # та же позиция под другим наименованием редакции — по общему ключу
    keys = ["имя:" + nm]
    for ref in refs or ():
        if ref is table or not isinstance(ref, dict):
            continue
        for k, row in ref.items():
            if isinstance(row, dict) and sanitize.norm_name(row.get("name")) == nm:
                keys.append(k)
                break
    for k in keys:
        row = table.get(k)
        if isinstance(row, dict):
            return row, k
    return None, key


def _waste_entry(w, wclass: dict, section: str = "") -> dict:
    """Строка справочника для отхода: ставка и её особенности.

    Ставка зависит не только от класса:
      • у ТКО IV класса она своя и намного ниже общей ставки IV класса
        (99,30 ₽/т против 1001,43 на 2025) — раздел Р6 берёт ключ «4_tko»;
      • у V класса три разные ставки: добывающая промышленность,
        перерабатывающая и прочие — раньше ключ «5_processing» не
        использовался никогда, и такие отходы считались как «прочие»
        (26,12 вместо 60,55 — вдвое дешевле).
    """
    cls = str(w.hazard_class)
    if section == "Р6" and cls == "4" and wclass.get("4_tko") is not None:
        key = "4_tko"
    elif cls == "5":
        kind = (getattr(w, "industry", "") or "").strip().lower()
        if w.is_mining or kind.startswith("добыв"):
            key = "5_mining"
        elif kind.startswith("перераб") or kind.startswith("обрабат"):
            key = "5_processing"
        else:
            key = "5_other"
        if key not in wclass:
            key = "5_other"
    else:
        key = cls
    row = wclass.get(key)
    if isinstance(row, dict):
        return row
    return {"rate": row if row is not None else 0}


def waste_rate(w, wclass: dict, section: str = "") -> Decimal:
    """Ставка за размещение тонны отхода (без коэффициентов) по таблице
    классов года wclass (waste_class_rates) и разделу записи (waste_section).
    Публичная (волна ЗП-9): лист классов отходов (report) берёт её же."""
    return D(_waste_entry(w, wclass, section).get("rate", 0))


#: прежнее частное имя — синоним (report и тесты других зон)
_waste_rate = waste_rate
