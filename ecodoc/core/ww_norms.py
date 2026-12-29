"""Справочник декларации о составе и свойствах сточных вод (Правила № 644).

Первоисточники (КонсультантПлюс, Правила холодного водоснабжения и
водоотведения, утв. ПП РФ от 29.07.2013 № 644, ред. от 28.11.2023; сверено
26.11.2026):
  * форма декларации — приложение № 1(1) (введено ПП РФ от 22.05.2020 № 728):
    FORM_URL;
  * порядок подачи — разд. VIII, пп. 124–130: RULES_URL;
  * перечень веществ и показателей — приложение № 5 (ред. ПП № 1134 и № 728):
    APPENDIX5_URL;
  * плата за негативное воздействие на ЦСВ по заявленным значениям — разд. VII,
    пп. 119, 123, 123(2) (результаты контроля ВКХ учитываются при подаче
    декларации на очередной год): PAYMENT_URL.
Реквизиты формы — одна строка в core/forms_norms.NORMS['ww-declaration']
(FORM_NPA берётся оттуда). Здесь — только то, что нужно генератору
(development/ww_declaration.py): сроки, порог обязанности, точность, перечень
приложения № 5 с единицами как в первоисточнике и синонимы названий веществ
для сопоставления с протоколами.
"""
from __future__ import annotations

import re
from dataclasses import dataclass



CHECKED = "2026-11-26"
FORM_URL = "https://www.consultant.ru/document/cons_doc_LAW_150474/297ebbfe493a86432f2c63868043bcb2bf3423fa/"
RULES_URL = "https://www.consultant.ru/document/cons_doc_LAW_150474/32f365a3f482ecde9ff655f83741ef27333b68cf/"
APPENDIX5_URL = "https://www.consultant.ru/document/cons_doc_LAW_150474/d4c6cb4e5630ac0fbc8c7ff7aba49e22c1cca718/"


PAYMENT_URL = "https://www.consultant.ru/document/cons_doc_LAW_150474/bf492074891113f8d73fdf856a6da75eccfec8f8/"



RULES_NO = "Правил № 644"
RULES_NO_DAT = "Правилам № 644"


def _form_npa() -> str:
    """Реквизиты формы — из реестра норм (одно место для реквизитов НПА)."""
    try:
        from ecodoc.core.forms_norms import NORMS
        npa = str((NORMS.get("ww-declaration") or {}).get("npa") or "")
    except Exception:
        npa = ""
    return npa or ("постановление Правительства РФ от 29.07.2013 № 644 — Правила холодного "
                   "водоснабжения и водоотведения, приложение № 1(1)")


FORM_NPA = _form_npa()



DEADLINE = (10, 31)



MANDATORY_M3_DAY = 30


MAX_DECIMALS = 6




VKH_LOOKBACK_YEARS = 2


OWN_WINDOW_YEARS_DEFAULT = 2


SYSTEM_GENERAL = ("бытовая", "общесплавная")
SYSTEM_STORM = ("ливневая",)


@dataclass(frozen=True)
class Position:
    """Позиция приложения № 5: номер, ключ, наименование и единица как в
    первоисточнике, максимальное допустимое значение (текст первоисточника)."""
    no: int
    key: str
    name: str
    unit: str
    limit: str
    kind: str = "mg"





APPENDIX5_GENERAL: tuple[Position, ...] = (
    Position(1, "suspended", "Взвешенные вещества", "мг/дм3", "300"),
    Position(2, "bod5", "БПК5", "мг/дм3", "300 (500)"),
    Position(3, "cod", "ХПК", "мг/дм3", "500 (700)"),
    Position(4, "n_total", "Азот общий", "мг/дм3", "50"),
    Position(5, "p_total", "Фосфор общий", "мг/дм3", "12"),
    Position(6, "oil", "Нефтепродукты", "мг/дм3", "10"),
    Position(7, "chlorine", "Хлор и хлорамины", "мг/дм3", "5"),
    Position(8, "cod_bod5", "Соотношение ХПК:БПК5", "-", "не более 2,5", "ratio"),
    Position(9, "phenols", "Фенолы (сумма)", "мг/дм3", "5"),
    Position(10, "sulfides", "Сульфиды (S-H2S+S2-)", "мг/дм3", "1,5"),
    Position(11, "sulfates", "Сульфаты", "мг/дм3", "1000"),
    Position(12, "chlorides", "Хлориды", "мг/дм3", "1000"),
    Position(13, "al", "Алюминий", "мг/дм3", "5"),
    Position(14, "fe", "Железо", "мг/дм3", "5"),
    Position(15, "mn", "Марганец", "мг/дм3", "1"),
    Position(16, "cu", "Медь", "мг/дм3", "1"),
    Position(17, "zn", "Цинк", "мг/дм3", "1"),
    Position(18, "cr_total", "Хром общий", "мг/дм3", "0,5"),
    Position(19, "cr6", "Хром шестивалентный", "мг/дм3", "0,05 (0,1)"),
    Position(20, "ni", "Никель", "мг/дм3", "0,25 (0,5)"),
    Position(21, "cd", "Кадмий", "мг/дм3", "0,015 (0,1)"),
    Position(22, "pb", "Свинец", "мг/дм3", "0,25"),
    Position(23, "as", "Мышьяк", "мг/дм3", "0,05 (0,1)"),
    Position(24, "hg", "Ртуть", "мг/дм3", "0,005"),
    Position(25, "ph", "Водородный показатель (pH)", "единиц", "6 - 9", "ph"),
    Position(26, "temp", "Температура", "°C", "+40", "temp"),
    Position(27, "fats", "Жиры", "мг/дм3", "50"),
    Position(28, "voc", "Летучие органические соединения (ЛОС) (толуол, бензол, ацетон, метанол, этанол, "
                        "бутанол-1, бутанол-2, пропанол-1, пропанол-2 - по сумме ЛОС)", "мг/дм3", "20"),
    Position(29, "surf_nonionic", "СПАВ неионогенные", "мг/дм3", "10"),
    Position(30, "surf_anionic", "СПАВ анионные", "мг/дм3", "10"),
)


APPENDIX5_STORM: tuple[Position, ...] = (
    Position(32, "suspended", "Взвешенные вещества", "мг/л", "300"),
    Position(33, "bod5", "БПК5", "мг/л", "30"),
    Position(34, "nh4_n", "Азот аммонийный", "мг/л", "2"),
    Position(35, "oil", "Нефтепродукты", "мг/л", "8"),
    Position(36, "sulfides", "Сульфиды", "мг/л", "1,5"),
    Position(37, "sulfates", "Сульфаты", "мг/л", "500"),
    Position(38, "chlorides", "Хлориды", "мг/л", "1000"),
    Position(39, "ph", "Водородный показатель (pH)", "единиц", "6 - 9", "ph"),
    Position(40, "temp", "Температура", "°C", "+40", "temp"),
)



PH_RANGE = (6, 9)


RATIO_KEY = "cod_bod5"
RATIO_PARTS = ("cod", "bod5")




SYNONYMS: dict[str, str] = {
    "взвешенные вещества": "suspended", "взвешенные в-ва": "suspended",
    "бпк5": "bod5", "бпк 5": "bod5", "бпк-5": "bod5", "бпк₅": "bod5",
    "биохимическое потребление кислорода (бпк5)": "bod5",
    "хпк": "cod", "химическое потребление кислорода": "cod", "химическое потребление кислорода (хпк)": "cod",
    "бихроматная окисляемость": "cod", "бихроматная окисляемость (хпк)": "cod",
    "азот общий": "n_total", "общий азот": "n_total",
    "фосфор общий": "p_total", "общий фосфор": "p_total",
    "нефтепродукты": "oil", "нефтепродукты (суммарно)": "oil",
    "хлор и хлорамины": "chlorine",
    "соотношение хпк:бпк5": "cod_bod5", "хпк:бпк5": "cod_bod5", "хпк/бпк5": "cod_bod5",
    "фенолы (сумма)": "phenols", "фенолы": "phenols", "сумма фенолов": "phenols", "фенолы общие": "phenols",
    "фенолы (суммарно)": "phenols",
    "сульфиды (s-h2s+s2-)": "sulfides", "сульфиды": "sulfides", "сероводород и сульфиды": "sulfides",
    "сульфид-ион": "sulfides",
    "сульфаты": "sulfates", "сульфат-ион": "sulfates", "сульфат-ионы": "sulfates", "сульфат ион": "sulfates",
    "хлориды": "chlorides", "хлорид-ион": "chlorides", "хлорид-ионы": "chlorides", "хлорид ион": "chlorides",
    "алюминий": "al", "железо": "fe", "железо общее": "fe", "марганец": "mn", "медь": "cu", "цинк": "zn",
    "хром общий": "cr_total", "хром (общий)": "cr_total",
    "хром шестивалентный": "cr6", "хром (vi)": "cr6", "хром vi": "cr6", "хром (6+)": "cr6", "хром(vi)": "cr6",
    "никель": "ni", "кадмий": "cd", "свинец": "pb", "мышьяк": "as", "ртуть": "hg",
    "водородный показатель (ph)": "ph", "водородный показатель": "ph", "ph": "ph", "рн": "ph",
    "водородный показатель (рн)": "ph",
    "температура": "temp", "температура воды": "temp", "температура сточных вод": "temp",
    "жиры": "fats", "жиры (липиды)": "fats",
    "летучие органические соединения (лос)": "voc", "летучие органические соединения": "voc", "лос": "voc",
    "спав неионогенные": "surf_nonionic", "нпав": "surf_nonionic", "неионогенные пав": "surf_nonionic",
    "неионогенные спав": "surf_nonionic", "поверхностно-активные вещества неионогенные": "surf_nonionic",
    "спав анионные": "surf_anionic", "апав": "surf_anionic", "анионные пав": "surf_anionic",
    "анионные спав": "surf_anionic", "аспав": "surf_anionic",
    "поверхностно-активные вещества анионные": "surf_anionic",
    "анионные синтетические поверхностно-активные вещества": "surf_anionic",
    "азот аммонийный": "nh4_n", "аммонийный азот": "nh4_n",
}


def norm_name(name) -> str:
    """Наименование для сравнения: нижний регистр, ё → е, «₅» → «5», пробелы
    и дефисы схлопнуты."""
    s = str(name or "").lower().replace("ё", "е").replace("₅", "5").replace("\xa0", " ")
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"\s+", " ", s).strip(" .;,")
    return s


def key_of(name) -> str:
    """Ключ позиции приложения № 5 по наименованию из протокола; не найдено —
    «» (вещество вне перечня — например, по местным нормативам состава)."""
    s = norm_name(name)
    if not s:
        return ""
    if s in SYNONYMS:
        return SYNONYMS[s]
    for p in APPENDIX5_GENERAL + APPENDIX5_STORM:
        if norm_name(p.name) == s:
            return p.key
    base = re.sub(r"\s*\([^()]*\)\s*$", "", s).strip()
    if base and base != s:
        return SYNONYMS.get(base, "")
    return ""


def positions(system: str) -> tuple[Position, ...]:
    """Перечень приложения № 5 для системы водоотведения выпуска: ливневая —
    раздел II, бытовая и общесплавная — раздел I."""
    return APPENDIX5_STORM if str(system or "").strip().lower() in SYSTEM_STORM else APPENDIX5_GENERAL


def position(key: str, system: str = "") -> Position | None:
    for p in positions(system):
        if p.key == key:
            return p
    return None


def unit_norm(unit) -> str:
    """Единица протокола для сравнения: нижний регистр, без пробелов, «³» → «3»,
    «мгО2» (и опечатка «мг02») → «мг», «куб. дм» и «л» → «дм3» — одна запись у
    равнозначных единиц: «мг/дм3», «мг/л», «мг О2/дм³», «мг/дм.3» → «мг/дм3»;
    «мкг/л» → «мкг/дм3». Разные строки — разные единицы: числа в них без
    пересчёта не сравниваются (мг/дм3 и мкг/дм3, градусы цветности, баллы,
    «мгО/дм3» перманганатной окисляемости)."""
    u = (str(unit or "").lower().replace(" ", "").replace("\xa0", "").replace("³", "3")
         .replace("^", "").replace("₂", "2"))

    u = re.sub(r"мг[оo0]2", "мг", u).replace("куб.дм", "дм3").replace("кубдм", "дм3")

    return re.sub(r"/(?:л|дм\.3)$", "/дм3", u)





def oxygen_indicator(key: str) -> bool:
    """БПК полное — отдельный показатель, не синоним БПК5 перечня."""
    return key in RATIO_PARTS or key in {
        "bod_full", "x:бпкполн", "x:бпк полн", "x:бпк полное", "x:бпкполн.",
        "x:бпк полная", "x:бпкполное", "x:бпкполная",
    }


def unit_ok(kind: str, unit, key: str = "") -> bool:
    u = unit_norm(unit)
    if kind == "mg":


        if u in ("мго/дм3", "мгo/дм3"):
            return oxygen_indicator(key)
        return u == "мг/дм3"
    if kind == "ph":

        return bool(re.fullmatch(r"(?:ед(?:иниц[аы]?)?\.?)?(?:[рp][нh]\.?)?", u))
    if kind == "temp":

        t = re.sub(r"цельси\w*", "c", u)
        return t != "" and bool(re.fullmatch(r"(?:[°º]|[оo](?=[сc])|град(?:ус(?:ы|ов|а)?)?\.?)?[сc]?", t))
    return False
