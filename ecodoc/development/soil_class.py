"""ЭКО.DOC."""
from __future__ import annotations

import math
import re
from fractions import Fraction
from dataclasses import dataclass, field
from pathlib import Path

from ecodoc.core.refdata import SANPIN_HYGIENE, SANPIN_TERRITORY
from ecodoc.core.sanitize import hazard_int


SOIL_TYPES: dict[str, str] = {
    "а": "песчаные и супесчаные",
    "б": "кислые (суглинистые и глинистые), pH KCl < 5,5",
    "в": "близкие к нейтральным, нейтральные (суглинистые и глинистые), pH KCl > 5,5",
}

DEFAULT_SOIL_TYPE = "а"
_SOIL_TYPE_WORDS = (("а", ("а", "a", "песч", "супес", "песок", "sand")),
                    ("б", ("б", "b", "кисл", "acid")),
                    ("в", ("в", "v", "нейтр", "neutral")))





SOIL_NORMS: dict[str, dict] = {
    "свинец": {"kind": "ОДК", "by_soil": {"а": 32.0, "б": 65.0, "в": 130.0},
               "hazard_class": 1, "organic": False, "row": 22},
    "кадмий": {"kind": "ОДК", "by_soil": {"а": 0.5, "б": 1.0, "в": 2.0},
               "hazard_class": 1, "organic": False, "row": 7},
    "цинк": {"kind": "ОДК", "by_soil": {"а": 55.0, "б": 110.0, "в": 220.0},
             "hazard_class": 1, "organic": False, "row": 30},
    "медь": {"kind": "ОДК", "by_soil": {"а": 33.0, "б": 66.0, "в": 132.0},
             "hazard_class": 2, "organic": False, "row": 9},
    "никель": {"kind": "ОДК", "by_soil": {"а": 20.0, "б": 40.0, "в": 80.0},
               "hazard_class": 2, "organic": False, "row": 17},
    "мышьяк": {"kind": "ОДК", "by_soil": {"а": 2.0, "б": 5.0, "в": 10.0},
               "hazard_class": 1, "organic": False, "row": 16},
    "ртуть": {"kind": "ПДК", "value": 2.1, "hazard_class": 1, "organic": False, "row": 21},
    "бенз(а)пирен": {"kind": "ПДК", "value": 0.02, "hazard_class": 1, "organic": True, "row": 1},
}




SOIL_NO_SANPIN_NORM: frozenset = frozenset({"нефтепродукты"})

CATEGORIES = ["чистая", "допустимая", "умеренно опасная",
              "опасная", "чрезвычайно опасная"]





USE_BASIS = f"приложение № 9 к {SANPIN_TERRITORY['short']}"
USE_BY_CATEGORY = {
    "чистая": "использование без ограничений, использование под любые культуры "
              "растений",
    "допустимая": "использование без ограничений, исключая объекты повышенного "
                  "риска, использование под любые культуры с контролем качества "
                  "пищевой продукции",
    "умеренно опасная": "использование в ходе строительных работ под отсыпки "
                        "котлованов и выемок, на участках озеленения с подсыпкой "
                        "слоя чистого грунта не менее 0,2 м, использование под "
                        "технические культуры",
    "опасная": "ограниченное использование под отсыпки выемок и котлованов с "
               "перекрытием слоем чистого грунта не менее 0,5 м; при наличии "
               "эпидемиологической опасности — использование после проведения "
               "дезинфекции (дезинвазии) с последующим лабораторным контролем, "
               "использование под технические культуры",
    "чрезвычайно опасная": "вывоз и утилизация на специализированных полигонах; "
                           "при наличии эпидемиологической опасности — "
                           "использование после проведения дезинфекции "
                           "(дезинвазии) с последующим лабораторным контролем",
}

_ROMAN = {1: "I", 2: "II", 3: "III"}


@dataclass
class SoilComponent:
    name: str
    ci: float
    norm: float = 0.0
    background: float = 0.0
    wi: float = 0.0
    soil_type: str = ""
    kmax: float = 0.0
    hazard_class: int = 0
    organic: bool | None = None


@dataclass
class SoilResult:
    category: str = ""
    zc: float | None = None
    exceedances: list = field(default_factory=list)
    hazard_class: int = 0
    k_total: float = 0.0
    use: str = ""
    warnings: list = field(default_factory=list)

    by_substance: list = field(default_factory=list)
    calculation: list[dict] = field(default_factory=list)
    provisional: bool = False
    unfinished: str = ""
    mineral_rest: float = 0.0


def soil_type_key(value) -> str:
    """Тип почвы из любого написания («а», «песчаные», «кислые суглинки»,
    «нейтральные» …) → ключ SOIL_TYPES; пусто или не распознано — ''."""
    s = str(value or "").strip().casefold().replace("ё", "е").rstrip(").")
    if not s:
        return ""
    if s in SOIL_TYPES:
        return s
    for key, words in _SOIL_TYPE_WORDS:
        if s in words or any(len(w) > 2 and w in s for w in words):
            return key
    return ""


def _substance_key(name: str) -> str:
    key = str(name or "").strip().lower()

    return "бенз(а)пирен" if key in {"бенз/а/пирен", "бенз[а]пирен"} else key


def _ref(c: SoilComponent) -> dict:
    return SOIL_NORMS.get(_substance_key(c.name), {})


def soil_norm(name: str, soil_type: str = "") -> float:
    """ПДК/ОДК вещества по табл. 4.1 (мг/кг) для типа почвы; тип не задан
    или не распознан — самая строгая ОДК (песчаные и супесчаные почвы);
    вещества нет в справочнике — 0."""
    ref = SOIL_NORMS.get(_substance_key(name), {})
    if "by_soil" in ref:
        return ref["by_soil"].get(soil_type_key(soil_type) or DEFAULT_SOIL_TYPE, 0.0)
    return float(ref.get("value", 0.0))


def _norm_for(c: SoilComponent, soil_type: str = "") -> float:
    if c.norm > 0:
        return c.norm
    return soil_norm(c.name, c.soil_type or soil_type)


def _num(value) -> str:
    from ecodoc.core import num
    return num.plain(int(value) if value == int(value) else value).replace(".", ",")


def _worse(cat: str) -> str:
    return CATEGORIES[min(CATEGORIES.index(cat) + 1, len(CATEGORIES) - 1)]


_ROMAN_IN = {"I": 1, "II": 2, "III": 3, "IV": 4}
_ROMAN_OUT = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}

_HAZARD_WORDY_RX = re.compile(r"([1-5])(?:[.,]0+)?(?:\s*-?\s*(?:Й|ГО|ОГО|ОЙ|ИЙ))?(?:\s+КЛАСС\w*)?")


def _hazard_class(value) -> int:
    """Класс опасности 1–5 из числа и записи «2», «II», «II класс», «2 класс»,
    «класс 2», «2-й» (общее правило sanitize.hazard_int); не задан или не
    разобран — 0."""
    if isinstance(value, bool):
        return 0
    s = str(value or "").strip().upper().replace("І", "I")
    word = s.split()[0] if s else ""
    if word in _ROMAN_IN:
        return _ROMAN_IN[word]
    try:
        n = hazard_int(value)
    except (TypeError, ValueError, OverflowError):
        n = 0
    if n:
        return n
    m = _HAZARD_WORDY_RX.fullmatch(s)
    return int(m.group(1)) if m else 0


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(b))


def _odk_list(by_soil: dict) -> str:
    return (f"песчаные и супесчаные — {_num(by_soil['а'])}, кислые суглинистые и "
            f"глинистые — {_num(by_soil['б'])}, близкие к нейтральным и нейтральные — "
            f"{_num(by_soil['в'])} мг/кг")


def _manual_norm_warning(c: SoilComponent, ref: dict, key: str, own_type: str,
                         hz: int, organic) -> str:
    """Норматив вещества табл. 4.1 введён вручную (окно может подставить его
    само): ручной ввод не заменяется, но сверяется с таблицей. Менее строгая
    ОДК металла без типа почвы — категория могла занизиться; ОДК не своего
    типа почвы или значение не из табл. 4.1 — просьба указать источник."""
    if c.norm <= 0 or not ref:
        return ""
    norm = _num(c.norm)
    tail = "категория посчитана по введённому нормативу — укажите его источник"
    by_soil = ref.get("by_soil")
    if not by_soil:
        value = float(ref.get("value", 0.0) or 0.0)
        if not value or _same(c.norm, value):
            return ""
        return (f"{c.name}: введён норматив {norm} мг/кг, а {ref.get('kind', 'ПДК')} "
                f"по табл. 4.1 — {_num(value)} мг/кг; {tail}")
    match = next((k for k, v in by_soil.items() if _same(c.norm, v)), "")
    if key:
        if match == key:
            return ""
        return (f"{c.name}: введён норматив {norm} мг/кг"
                + (f" (ОДК табл. 4.1 для почв «{SOIL_TYPES[match]}»)" if match else "")
                + f", а для заданного типа почвы «{SOIL_TYPES[key]}» ОДК по табл. 4.1 — "
                f"{_num(by_soil[key])} мг/кг; {tail}")
    if not match:
        return (f"{c.name}: введён норматив {norm} мг/кг — среди ОДК табл. 4.1 его нет "
                f"({_odk_list(by_soil)}); {tail}")
    strict = min(by_soil.values())
    if _same(c.norm, strict) or c.ci <= strict:
        return ""
    what = (f"тип почвы «{own_type}» не распознан" if str(own_type or "").strip()
            else "тип почвы не задан")
    alt = _substance_category(c, c.ci / strict, hz, organic)[0]
    return (f"{what}: у вещества «{c.name}» введён норматив {norm} мг/кг — ОДК табл. 4.1 "
            f"для почв «{SOIL_TYPES[match]}»; ОДК по типу почвы: {_odk_list(by_soil)}; "
            f"по ОДК песчаных и супесчаных почв (самой строгой) категория по веществу — "
            f"«{alt}». Укажите тип почвы")


def _substance_category(c: SoilComponent, ratio: float, hz: int, organic) -> tuple[str, str, str]:
    """Категория по одному веществу с превышением ПДК/ОДК (ratio > 1) по
    столбцам табл. 4.5: (категория, основание, предупреждение). Класс не
    задан (hz == 0), задан вне I–III (в табл. 4.5 граф для него нет) или не
    задана природа вещества — категория ориентировочная, и предупреждение
    называет именно то, чего не хватает."""
    if hz not in (1, 2, 3) or organic is None:
        cat = "опасная" if ratio > 5 else "умеренно опасная"
        what: list[str] = []
        why: list[str] = []
        if not hz:
            what.append("не задан класс опасности (табл. 4.1, графа 7)")
            why.append("класс опасности не задан")
        elif hz not in (1, 2, 3):
            roman = _ROMAN_OUT.get(hz, str(hz))
            what.append(f"класс опасности {roman} — в табл. 4.5 граф для него нет "
                        f"(графы только для I–III классов)")
            why.append(f"класс опасности {roman}: в табл. 4.5 графы только для I–III классов")
        if organic is None:
            what.append("не задана природа вещества (органическое / неорганическое)")
            why.append("природа вещества не задана")
        return (cat, "; ".join(why) + "; категория ориентировочная",
                f"{c.name}: {'; '.join(what)}; категория по табл. 4.5 не определяется; "
                f"принята ориентировочно: выше ПДК/ОДК — «умеренно опасная», более "
                f"5 ПДК/ОДК — «опасная»")
    high = hz in (1, 2)
    col = f"{_ROMAN[hz]} класс опасности, {'органич.' if organic else 'неорганич.'} соединения"
    if organic:
        if ratio <= 2:
            return "допустимая", f"{col}: от 1 до 2 ПДК", ""
        if ratio <= 5:
            return ("опасная" if high else "умеренно опасная"), f"{col}: от 2 до 5 ПДК", ""
        return ("чрезвычайно опасная" if high else "опасная"), f"{col}: более 5 ПДК", ""
    kmax = c.kmax if c.kmax > 0 else 0.0
    if kmax and c.ci > kmax:
        return ("чрезвычайно опасная" if high else "опасная"), f"{col}: более Кmax", ""
    cat = "опасная" if high else "умеренно опасная"
    if kmax:
        return cat, f"{col}: от ПДК до Кmax", ""
    return (cat, f"{col}: выше ПДК/ОДК, Кmax не задан",
            f"{c.name}: Кmax не задан — граница «от ПДК до Кmax» (табл. 4.5) не "
            f"проверена; категория «{cat}» — по превышению ПДК/ОДК, при содержании "
            f"выше Кmax — «{_worse(cat)}»")


def assess(components: list[SoilComponent], soil_type: str = "") -> SoilResult:
    """Категория почвы по СанПиН + (если заданы Wi) класс отхода (пр. № 158).
    soil_type — тип почвы для всех веществ (у вещества свой — главнее)."""
    res = SoilResult()


    worst = 0
    hyg = SANPIN_HYGIENE["short"]
    no_type: list[str] = []
    for c in components:
        if not str(c.name or "").strip():
            raise ValueError("Укажите название вещества в пробе грунта.")
        for label, amount in (("Ci", c.ci), ("ПДК/ОДК", c.norm), ("Кmax", c.kmax),
                              ("фон", c.background), ("Wi", c.wi)):
            if (isinstance(amount, bool) or not isinstance(amount, (int, float))
                    or not math.isfinite(amount) or amount < 0):
                raise ValueError(f"{c.name} — {label} должно быть конечным неотрицательным числом.")
        if c.ci > 1_000_000:
            raise ValueError(f"{c.name} — Ci превышает 1 000 000 мг/кг.")
        ref = _ref(c)
        own_type = c.soil_type or soil_type
        norm = _norm_for(c, soil_type)
        no_sanpin = c.name.strip().lower() in SOIL_NO_SANPIN_NORM
        if c.norm:
            basis = "ввод пользователя"
        elif ref:
            basis = f"{hyg}, табл. 4.1, строка {ref['row']} ({ref['kind']})"
            if "by_soil" in ref:
                basis += " — " + SOIL_TYPES[soil_type_key(own_type) or DEFAULT_SOIL_TYPE]
        else:
            basis = "нет норматива"
        res.calculation.append({
            "name": c.name, "ci": c.ci, "norm": norm or None, "norm_source": basis,
            "ratio": c.ci / norm if norm else None, "background": c.background or None,
            "kc": c.ci / c.background if c.background else None,
            "wi": c.wi or None, "ki": c.ci / c.wi if c.wi else None,
            "kmax": c.kmax or None, "unit": "мг/кг",
        })
        if any(v is not None and not math.isfinite(v) for v in
               (res.calculation[-1][k] for k in ("ratio", "kc", "ki"))):
            raise ValueError(f"{c.name} — проверьте порядки чисел и единицы измерения.")
        if norm <= 0:
            res.warnings.append(
                f"{c.name}: ПДК/ОДК в почве в {hyg} (табл. 4.1) не установлена — "
                "вещество не участвует в оценке (задайте норматив и его источник)"
                if no_sanpin else
                f"{c.name}: нет ПДК/ОДК — вещество не участвует "
                "в оценке по СанПиН (задайте норматив)")
            continue
        if no_sanpin:
            res.warnings.append(f"{c.name}: норматив задан вручную — в {hyg} (табл. 4.1) "
                                "его нет; укажите источник норматива в исходных данных")
        by_soil = ref.get("by_soil") if c.norm <= 0 else None
        if by_soil and not soil_type_key(own_type):
            values = (f"{_num(by_soil['а'])} мг/кг (кислые суглинистые и глинистые — "
                      f"{_num(by_soil['б'])}, близкие к нейтральным и нейтральные — "
                      f"{_num(by_soil['в'])})")
            if str(own_type or "").strip():
                res.warnings.append(f"{c.name}: тип почвы «{own_type}» не распознан — ОДК "
                                    f"взята для песчаных и супесчаных почв (табл. 4.1): "
                                    + values)
            elif c.ci > min(by_soil.values()):
                no_type.append(f"{c.name}: {values}")
        hz = _hazard_class(c.hazard_class) or _hazard_class(ref.get("hazard_class", 0))
        organic = c.organic if c.organic is not None else ref.get("organic")
        manual = _manual_norm_warning(c, ref, soil_type_key(own_type), own_type, hz, organic)
        if manual:
            res.warnings.append(manual)
        if c.kmax > 0 and c.kmax < norm:
            res.warnings.append(f"{c.name}: Кmax ({_num(c.kmax)} мг/кг) меньше ПДК/ОДК "
                                f"({_num(norm)} мг/кг) — проверьте исходные данные")
        ratio = c.ci / norm
        if ratio <= 1:
            continue

        shown = round(ratio, 2)
        if any(shown == edge and ratio != edge for edge in (1, 2, 5)):
            shown = ratio
        res.exceedances.append((c.name, shown))
        cat, basis, warn = _substance_category(c, ratio, hz, organic)
        if warn:
            res.warnings.append(warn)
        res.by_substance.append({"name": c.name, "ratio": shown,
                                 "category": cat, "basis": basis})
        worst = max(worst, CATEGORIES.index(cat))
    if no_type:
        res.warnings.append("тип почвы не задан: категория по металлам оценена по ОДК "
                            "песчаных и супесчаных почв (табл. 4.1); для суглинков и глин "
                            "она может быть ниже — " + "; ".join(no_type))


    over_bg = [Fraction(str(c.ci)) / Fraction(str(c.background)) for c in components
               if c.background > 0 and c.ci > c.background]
    zc = None
    if any(c.background > 0 for c in components):

        zc = sum(over_bg) - (len(over_bg) - 1) if over_bg else 0
        res.zc = float(zc)
        if any(not c.background for c in components):
            res.warnings.append("Zc рассчитан только по веществам с заданным фоном. "
                                "Для полной оценки укажите фон остальных веществ.")
    else:
        res.warnings.append("фоновые концентрации не заданы — Zc не считается, "
                            "возможна только оценка по кратности ПДК/ОДК")


    if zc is None:
        by_zc = "допустимая"
    elif zc > 128:
        by_zc = "чрезвычайно опасная"
    elif zc >= 32:
        by_zc = "опасная"
    elif zc >= 16:
        by_zc = "умеренно опасная"
    elif zc > 1:
        by_zc = "допустимая"
    else:
        by_zc = "чистая"
    res.category = CATEGORIES[max(worst, CATEGORIES.index(by_zc))]
    if not any(row["norm"] for row in res.calculation) and not over_bg:
        res.category = "не определена"
        res.warnings.append("Нет нормативов или превышений фона для определения категории.")
    elif res.category == "чистая" and any(not row["norm"] or not row["background"]
                                           for row in res.calculation):
        res.category = "не определена"
        res.warnings.append("Неполная проверка не позволяет считать почву чистой.")


    lead = max((c.ci for c in components if _substance_key(c.name) == "свинец"), default=0)
    mercury = max((c.ci for c in components if _substance_key(c.name) == "ртуть"), default=0)
    if lead and mercury and (lead > 20 or mercury > 1):
        res.warnings.append(
            f"Свинец + ртуть — {hyg}, табл. 4.1, строка 23. Сверьте совместное "
            f"содержание ({_num(lead)} и {_num(mercury)} мг/кг) с парой нормативов "
            "20 и 1 мг/кг соответственно. Одиночных нормативов для вывода недостаточно.")
        if res.category in ("чистая", "допустимая"):
            res.category = "не определена"
    res.use = USE_BY_CATEGORY.get(res.category, "нужна оценка специалиста")
    res.provisional = bool(res.warnings) or any(row["norm_source"] == "ввод пользователя"
                                                for row in res.calculation)
    if res.provisional and res.category in ("чистая", "допустимая"):
        res.use = "до сверки исходных данных рекомендации по использованию не выдаются"
    elif res.provisional and res.category != "не определена":
        res.use = "справочно, после проверки исходных данных — " + res.use



    if any(c.wi for c in components):
        from ecodoc.development.hazard_class import Component, calculate
        total = sum(Fraction(str(c.ci)) for c in components)
        comps = [Component(c.name, c.ci, c.wi) for c in components]
        if total < 1_000_000 and all(c.wi for c in components) and total > 0:
            res.mineral_rest = float(1_000_000 - total)
            comps.append(Component("минеральная основа (по разности)",
                                   res.mineral_rest, 1_000_000))
            res.provisional = True
            res.warnings.append("Предварительная оценка. Неизмеренный остаток "
                                f"{_num(res.mineral_rest)} мг/кг условно принят за "
                                "минеральную основу с Wi = 1 000 000 мг/кг. "
                                "Подтвердите состав и основание для применения п. 11.")
        r = calculate(comps)
        res.hazard_class = r.hazard_class or 0
        res.k_total = r.k_total
        res.unfinished = r.unfinished
        res.warnings.extend(r.warnings)
        res.provisional |= bool(r.unfinished) or r.hazard_class == 5
    else:
        res.unfinished = "Wi компонентов не заданы — класс отхода не рассчитан."
    return res


def generate(components: list[SoilComponent], out_path: str | Path,
             site_label: str = "", org_name: str = "", basis: str = "",
             soil_type: str = "") -> Path:
    """Заключение по грунту (.docx): обе оценки в одном документе."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Pt

    from ecodoc.core import docx_base

    r = assess(components, soil_type=soil_type)
    doc = docx_base.new_document(margins=(3, 1.5, 2, 2))

    if r.provisional or not basis:
        doc.add_paragraph("ЧЕРНОВИК — предварительная оценка. Проверьте первичные данные "
                          "и указанные ограничения до подписания.")
    if org_name:
        p = doc.add_paragraph()
        p.alignment = AL.CENTER
        p.add_run(org_name).bold = True
    t = doc.add_paragraph()
    t.alignment = AL.CENTER
    run = t.add_run("ОЦЕНКА загрязнённости грунта\n"
                    f"({SANPIN_HYGIENE['short']}, {USE_BASIS}, МУ 2.1.7.730-99; "
                    "приказ Минприроды России № 158 от 31.03.2025)")
    run.bold = True
    run.font.size = Pt(14)
    if site_label:
        doc.add_paragraph(f"Участок / проба: {site_label}")
    if basis:
        doc.add_paragraph(f"Исходные данные: {basis}")
    else:
        doc.add_paragraph("Источник пробы не указан. Сверьте номер, дату и место отбора.")
    kinds = {soil_type_key(c.soil_type or soil_type) for c in components}
    if len(kinds) == 1 and "" not in kinds:
        doc.add_paragraph(f"Тип почвы (ОДК металлов, {SANPIN_HYGIENE['short']}, "
                          f"табл. 4.1): {SOIL_TYPES[kinds.pop()]}")

    table = doc.add_table(rows=1, cols=6)
    table.style = "Table Grid"
    for i, text in enumerate(["Вещество", "Ci, мг/кг", "ПДК/ОДК, мг/кг",
                              "Ci / норматив", "Фон, мг/кг", "Wi, мг/кг"]):
        table.rows[0].cells[i].text = text
    for c in components:
        norm = _norm_for(c, soil_type)
        cells = table.add_row().cells
        cells[0].text = c.name
        cells[1].text = _num(c.ci)
        cells[2].text = _num(norm) if norm else "—"
        cells[3].text = _num(c.ci / norm) if norm else "—"
        cells[4].text = _num(c.background) if c.background else "—"
        cells[5].text = _num(c.wi) if c.wi else "—"

    doc.add_paragraph()
    doc.add_paragraph(f"1. Оценка как почвы ({SANPIN_HYGIENE['short']}, табл. 4.5):")
    for row in r.calculation:
        text = f"{row['name']} — {row['norm_source']}."
        if row["kmax"] is not None:
            text += f" Кmax = {_num(row['kmax'])} мг/кг."
        if row["kc"] is not None:
            text += f" Кс = {_num(row['ci'])} / {_num(row['background'])} = {_num(row['kc'])}."
        doc.add_paragraph(text)
    if r.zc is not None:
        factors = [_num(row["kc"]) for row in r.calculation if row["kc"] and row["kc"] > 1]
        if factors:
            doc.add_paragraph("Для значений выше фона Zc = Σ(Ci/Cфi) − (n − 1) = "
                              + " + ".join(factors) + f" − ({len(factors)} − 1) = {_num(r.zc)}")
        else:
            doc.add_paragraph("По веществам с указанным фоном превышений фона не выявлено.")
    for item in r.by_substance:
        doc.add_paragraph(f"   {item['name']}: превышение ПДК/ОДК в {_num(item['ratio'])} раза — "
                          f"«{item['category']}» ({item['basis']})")
    p = doc.add_paragraph()
    p.add_run(f"   КАТЕГОРИЯ ЗАГРЯЗНЕНИЯ: {r.category}").bold = True
    doc.add_paragraph(f"   Использование ({USE_BASIS}): {r.use}")

    doc.add_paragraph("Оценены только введённые химические показатели. Для решения об использовании "
                      "учтите назначение участка и санитарные исследования по пп. 117–119 "
                      "СанПиН 2.1.3684-21.")
    doc.add_paragraph("2. Оценка как отхода (приказ № 158):")
    for row in r.calculation:
        if row["ki"] is not None:
            doc.add_paragraph(f"{row['name']} — Ki = {_num(row['ci'])} / {_num(row['wi'])} "
                              f"= {_num(row['ki'])}")
        elif any(c.wi for c in components):
            doc.add_paragraph(f"{row['name']} — нет Wi. Вклад Ki неизвестен.")
    if r.mineral_rest:
        doc.add_paragraph(f"Условный остаток — {_num(r.mineral_rest)} / 1 000 000 "
                          f"= {_num(r.mineral_rest / 1_000_000)}. Это расчётное допущение.")
    if r.hazard_class:
        doc.add_paragraph(f"   K = Σ(Ci/Wi) = {_num(r.k_total)}")
        p = doc.add_paragraph()
        status = " (предварительно)" if r.mineral_rest or r.hazard_class == 5 else ""
        p.add_run(f"   КЛАСС ОПАСНОСТИ ОТХОДА: {r.hazard_class}{status}").bold = True
        if r.hazard_class == 5:
            doc.add_paragraph("V класс требует подтверждения биотестированием на тест-объектах "
                              "из разных систематических групп.")
    else:
        doc.add_paragraph("Класс отхода не определён. " + r.unfinished)
    for w in r.warnings:
        if w != r.unfinished:
            doc.add_paragraph(f"⚠ {w}")

    doc.add_paragraph()
    doc.add_paragraph("Оценку выполнил: ____________________ "
                      "/______________________/")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out
