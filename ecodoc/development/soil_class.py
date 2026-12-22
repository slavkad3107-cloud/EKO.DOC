"""Оценка грунта двумя путями: как ОТХОДА и как ПОЧВЫ.

Требование ТЗ (ИЭИ): «класс грунта по МПР и по СанПиН». Это два разных
норматива, и они дают разные ответы на разные вопросы:

  1. Как отход — класс опасности I–V по критериям Минприроды (действует
     приказ № 158 от 31.03.2025, заменил № 536): K = Σ Ci/Wi.
     Нужен для передачи грунта на размещение/утилизацию (ФККО 8 11 100 01 49 5
     и близкие). Считает ecodoc.development.hazard_class.

  2. Как почва — категория загрязнения по СанПиН 1.2.3685-21 (разд. IV,
     табл. 4.5 «Степени химического загрязнения почвы») и МУ 2.1.7.730-99:
     «чистая» / «допустимая» / «умеренно опасная» / «опасная» /
     «чрезвычайно опасная». Определяет, куда грунт можно использовать — по
     приложению № 9 к СанПиН 2.1.3684-21 «Правила выбора вида использования
     почв в зависимости от степени их загрязнения». Показатели: содержание
     вещества относительно ПДК/ОДК с учётом класса опасности и природы
     вещества (органическое / неорганическое; для неорганических — и Кmax,
     п. 21 разд. IV) и суммарный показатель загрязнения
     Zc = Σ(Ci/Cфi) − (n − 1) по веществам с Ci > Cф. Итоговая категория —
     худшая из категорий по веществам и по Zc.

Справочные ПДК/ОДК, классы опасности — СанПиН 1.2.3685-21, разд. IV,
табл. 4.1 (валовое содержание; ред. от 24.12.2025, https://base.garant.ru/400274954/,
сверено 26.11.2026). ОДК металлов зависят от типа почвы (табл. 4.1,
подпункты а/б/в); тип почвы не задан — берётся самая строгая ОДК (песчаные и
супесчаные почвы), о чём говорит предупреждение. Норматив, введённый вручную
(или подставленный окном), не заменяется, но сверяется с табл. 4.1: менее
строгая ОДК без типа почвы, ОДК не своего типа или значение не из таблицы —
предупреждение. Фон обязателен для Zc;
если фона нет, Zc не считается (и об этом говорится прямо).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ecodoc.core.refdata import SANPIN_HYGIENE, SANPIN_TERRITORY
from ecodoc.core.sanitize import hazard_int

# Тип почвы для ОДК металлов — подпункты табл. 4.1 СанПиН 1.2.3685-21.
SOIL_TYPES: dict[str, str] = {
    "а": "песчаные и супесчаные",
    "б": "кислые (суглинистые и глинистые), pH KCl < 5,5",
    "в": "близкие к нейтральным, нейтральные (суглинистые и глинистые), pH KCl > 5,5",
}
# тип почвы не задан — самые строгие ОДК (песчаные и супесчаные почвы)
DEFAULT_SOIL_TYPE = "а"
_SOIL_TYPE_WORDS = (("а", ("а", "a", "песч", "супес", "песок", "sand")),
                    ("б", ("б", "b", "кисл", "acid")),
                    ("в", ("в", "v", "нейтр", "neutral")))

# вещество → норматив валового содержания в почве, мг/кг — СанПиН 1.2.3685-21,
# табл. 4.1: kind — ПДК или ОДК; value — одно значение, by_soil — ОДК по типу
# почвы (SOIL_TYPES); hazard_class — графа 7 «Класс опасности»; organic —
# органическое соединение (столбцы табл. 4.5); row — № п/п в табл. 4.1.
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
# Вещества, часто нормируемые в грунте, но без ПДК/ОДК в табл. 4.1 СанПиН
# 1.2.3685-21: прежнее «нефтепродукты 1000» не имело названного первоисточника
# и выдавалось за норматив СанПиН. Норматив такого вещества задаёт эколог (с
# источником) — программа говорит, что он не из СанПиН.
SOIL_NO_SANPIN_NORM: frozenset = frozenset({"нефтепродукты"})

CATEGORIES = ["чистая", "допустимая", "умеренно опасная",
              "опасная", "чрезвычайно опасная"]

# Рекомендации по использованию — приложение № 9 к СанПиН 2.1.3684-21
# (https://base.garant.ru/400289764/, сверено 26.11.2026), текст источника;
# строки его таблицы описывают степени загрязнения по возрастанию — категории
# сопоставлены по порядку строк.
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
    ci: float                 # измеренная концентрация, мг/кг
    norm: float = 0.0         # ПДК/ОДК, мг/кг (0 — взять из справочника)
    background: float = 0.0   # фоновая концентрация Cф, мг/кг (для Zc)
    wi: float = 0.0           # Wi по Критериям (пр. № 158) — для класса отхода
    soil_type: str = ""       # тип почвы для ОДК металлов: а / б / в (SOIL_TYPES)
    kmax: float = 0.0         # Кmax, мг/кг (неорганические вещества, табл. 4.5)
    hazard_class: int = 0     # класс опасности 1–3 (0 — из справочника)
    organic: bool | None = None   # органическое соединение (None — из справочника)


@dataclass
class SoilResult:
    category: str = ""            # категория загрязнения почвы (СанПиН)
    zc: float | None = None       # суммарный показатель загрязнения
    exceedances: list = field(default_factory=list)   # [(имя, крат. ПДК)]
    hazard_class: int = 0         # класс отхода по Критериям (0 — не считался)
    k_total: float = 0.0
    use: str = ""                 # что можно делать с таким грунтом
    warnings: list = field(default_factory=list)
    # категория по каждому веществу с превышением: {name, ratio, category, basis}
    by_substance: list = field(default_factory=list)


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


def _ref(c: SoilComponent) -> dict:
    return SOIL_NORMS.get(c.name.strip().lower(), {})


def soil_norm(name: str, soil_type: str = "") -> float:
    """ПДК/ОДК вещества по табл. 4.1 (мг/кг) для типа почвы; тип не задан
    или не распознан — самая строгая ОДК (песчаные и супесчаные почвы);
    вещества нет в справочнике — 0."""
    ref = SOIL_NORMS.get(str(name or "").strip().lower(), {})
    if "by_soil" in ref:
        return ref["by_soil"].get(soil_type_key(soil_type) or DEFAULT_SOIL_TYPE, 0.0)
    return float(ref.get("value", 0.0))


def _norm_for(c: SoilComponent, soil_type: str = "") -> float:
    if c.norm > 0:
        return c.norm
    return soil_norm(c.name, c.soil_type or soil_type)


def _num(value) -> str:
    return f"{value:g}".replace(".", ",")


def _worse(cat: str) -> str:
    return CATEGORIES[min(CATEGORIES.index(cat) + 1, len(CATEGORIES) - 1)]


_ROMAN_IN = {"I": 1, "II": 2, "III": 3, "IV": 4}
_ROMAN_OUT = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}
# «2,0», «2-й», «2-го класса» — запись, которую не разбирает sanitize.hazard_int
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
    except (TypeError, ValueError, OverflowError):        # NaN, бесконечность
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
        return ""            # самая строгая ОДК или содержание не выше любой ОДК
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
    high = hz in (1, 2)                     # I и II класс — одна графа табл. 4.5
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

    # ── категория по каждому веществу (табл. 4.1 → табл. 4.5) ────────
    worst = 0
    hyg = SANPIN_HYGIENE["short"]
    no_type: list[str] = []
    for c in components:
        ref = _ref(c)
        own_type = c.soil_type or soil_type
        norm = _norm_for(c, soil_type)
        no_sanpin = c.name.strip().lower() in SOIL_NO_SANPIN_NORM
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
        res.exceedances.append((c.name, round(ratio, 2)))
        cat, basis, warn = _substance_category(c, ratio, hz, organic)
        if warn:
            res.warnings.append(warn)
        res.by_substance.append({"name": c.name, "ratio": round(ratio, 2),
                                 "category": cat, "basis": basis})
        worst = max(worst, CATEGORIES.index(cat))
    if no_type:
        res.warnings.append("тип почвы не задан: категория по металлам оценена по ОДК "
                            "песчаных и супесчаных почв (табл. 4.1); для суглинков и глин "
                            "она может быть ниже — " + "; ".join(no_type))

    # ── Zc по фону ────────────────────────────────────────────────────
    over_bg = [(c.ci / c.background) for c in components
               if c.background > 0 and c.ci > c.background]
    if any(c.background > 0 for c in components):
        if over_bg:
            res.zc = round(sum(over_bg) - (len(over_bg) - 1), 2)
        else:
            res.zc = 0.0
    else:
        res.warnings.append("фоновые концентрации не заданы — Zc не считается, "
                            "категория оценена только по кратности ПДК/ОДК")

    # ── категория: худшая из категорий по веществам и по Zc (табл. 4.5) ──
    zc = res.zc or 0.0
    if zc > 128:
        by_zc = "чрезвычайно опасная"
    elif zc >= 32:
        by_zc = "опасная"
    elif zc >= 16:
        by_zc = "умеренно опасная"
    elif zc > 1:
        by_zc = "допустимая"          # выше фона, но в пределах ПДК/ОДК
    elif res.zc is not None:
        by_zc = "чистая"              # фон задан, выше фона ничего нет
    else:
        by_zc = "допустимая"          # без фона «чистую» не присваиваем
    res.category = CATEGORIES[max(worst, CATEGORIES.index(by_zc))]
    res.use = USE_BY_CATEGORY.get(res.category, "")

    # ── класс отхода по Критериям № 158 (если есть Wi) ───────────────
    with_wi = [c for c in components if c.wi > 0]
    if with_wi:
        from ecodoc.development.hazard_class import Component, calculate
        total = sum(c.ci for c in components)
        rest = 1_000_000 - total
        comps = [Component(c.name, c.ci, c.wi) for c in with_wi]
        if rest > 0:
            # природная минеральная основа грунта — практически неопасна
            comps.append(Component("минеральная основа (по разности)",
                                   rest, 1_000_000))
        r = calculate(comps)
        res.hazard_class = r.hazard_class
        res.k_total = r.k_total
        res.warnings += [w for w in r.warnings if "Сумма концентраций" not in w]
    return res


def generate(components: list[SoilComponent], out_path: str | Path,
             site_label: str = "", org_name: str = "", basis: str = "",
             soil_type: str = "") -> Path:
    """Заключение по грунту (.docx): обе оценки в одном документе."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Pt

    from ecodoc.core import docx_base
    num = docx_base.num

    r = assess(components, soil_type=soil_type)
    doc = docx_base.new_document(margins=(3, 1.5, 2, 2))     # А4 (Ф1)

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
    kinds = {soil_type_key(c.soil_type or soil_type) for c in components}
    if len(kinds) == 1 and "" not in kinds:
        doc.add_paragraph(f"Тип почвы (ОДК металлов, {SANPIN_HYGIENE['short']}, "
                          f"табл. 4.1): {SOIL_TYPES[kinds.pop()]}")

    table = doc.add_table(rows=1, cols=6)
    table.style = "Table Grid"
    for i, text in enumerate(["Вещество", "Ci, мг/кг", "ПДК/ОДК, мг/кг",
                              "Крат. ПДК", "Фон, мг/кг", "Wi"]):
        table.rows[0].cells[i].text = text
    for c in components:
        norm = _norm_for(c, soil_type)
        cells = table.add_row().cells
        cells[0].text = c.name
        cells[1].text = num(c.ci)
        cells[2].text = num(norm) if norm else "—"
        cells[3].text = num(c.ci / norm, 2, fixed=True) if norm else "—"
        cells[4].text = num(c.background) if c.background else "—"
        cells[5].text = num(c.wi) if c.wi else "—"

    doc.add_paragraph()
    doc.add_paragraph(f"1. Оценка как почвы ({SANPIN_HYGIENE['short']}, табл. 4.5):")
    if r.zc is not None:
        doc.add_paragraph(f"   Zc = Σ(Ci/Cфi) − (n − 1) = {num(r.zc)}")
    for item in r.by_substance:
        doc.add_paragraph(f"   {item['name']}: превышение ПДК/ОДК в {num(item['ratio'])} раза — "
                          f"«{item['category']}» ({item['basis']})")
    p = doc.add_paragraph()
    p.add_run(f"   КАТЕГОРИЯ ЗАГРЯЗНЕНИЯ: {r.category}").bold = True
    doc.add_paragraph(f"   Использование ({USE_BASIS}): {r.use}")

    doc.add_paragraph("2. Оценка как отхода (приказ № 158):")
    if r.hazard_class:
        doc.add_paragraph(f"   K = Σ(Ci/Wi) = {num(f'{r.k_total:.4g}', raw=True)}")
        p = doc.add_paragraph()
        p.add_run(f"   КЛАСС ОПАСНОСТИ ОТХОДА: {r.hazard_class}").bold = True
        if r.hazard_class == 5:
            doc.add_paragraph("   V класс подлежит подтверждению "
                              "биотестированием (2 тест-объекта).")
    else:
        doc.add_paragraph("   Wi компонентов не заданы — класс отхода не "
                          "рассчитан. Для расчёта заполните Wi по приложению "
                          "к приказу № 158 или банку данных БДО.")
    for w in r.warnings:
        doc.add_paragraph(f"⚠ {w}")

    doc.add_paragraph()
    doc.add_paragraph("Оценку выполнил: ____________________ "
                      "/______________________/")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out
