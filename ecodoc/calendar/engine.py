"""Движок календаря: профиль организации → состав обязанностей → график на год."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ecodoc.calendar.obligations import OBLIGATIONS, Obligation, OrgProfile
from ecodoc.core.models import Medium, ReportContext
from ecodoc.core.money import D

_CAT_NORM = {"1": "I", "2": "II", "3": "III", "4": "IV",
             "I": "I", "II": "II", "III": "III", "IV": "IV"}


def norm_category(value) -> str:
    """Категория объекта НВОС к виду «I»…«IV».

    Категорию пишут по-разному — «III», «3», «III категория», «объект III
    категории», и сама программа подставляет «III категория» (nvos.py).
    Сравнение сырых строк отбрасывало такие объекты, и с ними из календаря
    пропадали обязанности (декларация, ПЭК и др.)."""
    import re
    s = str(value or "").strip().upper().replace("Ё", "Е")
    s = re.sub(r"КАТЕГОРИ\w*", " ", s)          # «III категория» → «III»
    s = re.sub(r"[^IVХ0-9]", " ", s.replace("Х", "X")).strip()
    if not s:
        return ""
    token = s.split()[0]
    return _CAT_NORM.get(token, "")


def _to_water_body(receiver, to_water_bodies=None) -> bool:
    """Приёмник стоков — водный объект, а не сеть водоотведения: одно правило
    с заявкой о постановке на учёт (nvos_application.receiver_kind — по целым
    словам и сокращениям: «пр. …» (проспект) и «тер. …» — не «р.», «оз. …» —
    озеро). to_water_bodies — признак эколога «сброс в водные объекты»
    (extra.water.discharge_to_water_bodies): решает приёмники без признаков и
    с признаками и сети, и водного объекта. Раньше календарь искал «р.»
    подстрокой — свой вывод, расходившийся с заявкой."""
    from ecodoc.development.nvos_application import receiver_kind
    return receiver_kind(receiver, to_water_bodies) == "body"


def category_of(obj) -> str:
    """Категория объекта: из поля, а если там мусор — из буквы кода НВОС."""
    cat = norm_category(getattr(obj, "category", ""))
    if cat:
        return cat
    try:
        from ecodoc.core import nvos
        return norm_category(nvos.category(getattr(obj, "code", "")))
    except Exception:
        return ""


# хвост единиц среднесуточного сброса («30 м3/сут», «45 м³/сутки», «12 куб. м/сут»)
_M3_DAY_TAIL = re.compile(r"\s*(?:м3|м³|куб\.?\s*м\.?)\s*(?:/|в)\s*сут(?:ки|ок)?\.?\s*$", re.I)
# пробел между группами тысяч: обычный, неразрывный, узкий неразрывный, тонкий,
# цифровой (символы — через chr: невидимых знаков в исходнике нет)
_THOUSANDS_SPACE = re.compile(r"(?<=\d)[" + "".join(map(chr, (0x20, 0xA0, 0x202F, 0x2009, 0x2007)))
                              + r"](?=\d{3}(?!\d))")


def _number(value) -> float | None:
    """Неотрицательное число из ввода среднесуточного сброса: строка целиком
    («7,35», «31», 31.0, «1 234,5» — пробелы и неразрывные пробелы между
    тысячами, хвост единиц «м3/сут»); иначе — None. Отрицательное и
    неоднозначное («-5», «1,234.5», «3.5e1», «около 40») — None, а не первое
    число строки: раньше «1,234.5» давало 1,234, «3.5e1» — 3,5, «-5» — −5, и
    значение молча оказывалось ниже порога 30 м³/сут (applicability называет
    такой ввод — sewer_avg_unparsed)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return f if math.isfinite(f) and f >= 0 else None
    s = _M3_DAY_TAIL.sub("", str(value).strip()).strip()
    s = _THOUSANDS_SPACE.sub("", s)
    if not re.fullmatch(r"\d+(?:[.,]\d+)?", s):
        return None
    return float(s.replace(",", "."))


def _ww_block(ctx) -> dict:
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    ww = extra.get("ww_declaration")
    return ww if isinstance(ww, dict) else {}


# источники среднесуточного сброса по старшинству: два поля величины п. 124
# (период 1 июля – 30 июня) — данные декларации, затем вкладка СБРОСЫ; объём
# за истекший КАЛЕНДАРНЫЙ год (примечание 6 формы) — величина другого периода,
# только запасное значение (applicability._ww_declaration ставит пометку).
# Окно (gui/index.html sewerAvgPick) повторяет это правило — сверяет тест
# tests/test_zp8_gui.py
SEWER_AVG_P124_KEYS = ("ww_declaration.avg_m3_day", "water.sewer_avg_m3_day")
SEWER_AVG_FALLBACK_KEY = "ww_declaration.avg_m3_day_last_year"


def sewer_avg_source(ctx) -> tuple[float | None, str]:
    """(среднесуточный сброс, м³/сут; ключ «блок.поле», откуда он взят) —
    см. SEWER_AVG_P124_KEYS / SEWER_AVG_FALLBACK_KEY; нет значения — (None, "")."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    blocks = {"ww_declaration": _ww_block(ctx),
              "water": extra.get("water") if isinstance(extra.get("water"), dict) else {}}
    for key in SEWER_AVG_P124_KEYS + (SEWER_AVG_FALLBACK_KEY,):
        block, field = key.split(".")
        n = _number(blocks[block].get(field))
        if n is not None:
            return n, key
    return None, ""


def sewer_avg_m3_day(ctx) -> float | None:
    """Среднесуточный сброс в централизованную систему водоотведения за период
    с 1 июля прошлого по 30 июня текущего года, м³/сут (п. 124 Правил № 644):
    extra.ww_declaration.avg_m3_day, иначе extra.water.sewer_avg_m3_day; нет
    обоих — запасным значением avg_m3_day_last_year (за календарный год,
    примечание 6; раньше он стоял перед полем СБРОСЫ и перекрывал его — ревью
    ЗП-8). Годовой объём на 365 не делится — период п. 124 другой. Нет
    значения — None."""
    return sewer_avg_source(ctx)[0]


# что показывать пользователю о поле среднесуточного сброса
SEWER_AVG_LABEL = {
    "ww_declaration.avg_m3_day": "данные декларации о сточных водах, сброс за 1 июля – 30 июня",
    "water.sewer_avg_m3_day": "вкладка «Сбросы», среднесуточный сброс в ЦСВ",
    SEWER_AVG_FALLBACK_KEY: "данные декларации о сточных водах, сброс за истекший календарный год",
}


def sewer_avg_unparsed(ctx) -> list[tuple[str, str]]:
    """Введённые, но не разобранные как неотрицательное число значения
    среднесуточного сброса: [(ключ «блок.поле», введённый текст)] в порядке
    старшинства источников (sewer_avg_source). Такое значение не считается ни
    нулём, ни величиной ниже порога: применимость называет его и просит
    исправить ввод («сброс не распознан»). Пусто и bool — не ввод."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    blocks = {"ww_declaration": _ww_block(ctx),
              "water": extra.get("water") if isinstance(extra.get("water"), dict) else {}}
    out = []
    for key in SEWER_AVG_P124_KEYS + (SEWER_AVG_FALLBACK_KEY,):
        block, field = key.split(".")
        raw = blocks[block].get(field)
        if raw is None or isinstance(raw, bool) or not str(raw).strip():
            continue
        if _number(raw) is None:
            out.append((key, str(raw).strip()))
    return out


# ТСЖ / ЖСК по наименованию — только когда ОПФ стоит в НАЧАЛЕ наименования
# и коммерческой ОПФ нет НИ В ОДНОМ наименовании организации (полном и
# сокращённом; п. 124 Правил № 644): «ООО «ЖСК Строй»» (жилищно-строительная
# компания), «АО «… ТСЖ-Сервис»», полное «Общество с ограниченной
# ответственностью «ЖСК Строй»» при сокращённом «ЖСК Строй» — не ТСЖ и не ЖСК;
# раньше слово в любом месте наименования молча исключало декларацию, а
# сокращённое наименование проверялось отдельно от полного. Коммерческая ОПФ
# ищется вне кавычек: «ТСЖ «АО Дом»» — ТСЖ. «ЖК» в начале наименования не
# исключает (это и жилищный кооператив, и название жилого комплекса: «ЖК
# Северный» у застройщика) — только подсказка housing_name_hint
_HOUSING = ("товарищество собственников жилья", "тсж", "жилищно-строительный кооператив",
            "жилищный кооператив", "жск")
_HOUSING_OPF_START = re.compile(
    r"^(?:товарищество\s+собственников\s+жилья|жилищно[-\s]*строительный\s+кооператив|"
    r"жилищный\s+кооператив|тсж|жск)(?![а-яa-z0-9])")
_JK_START = re.compile(r"^жк(?![а-яa-z0-9])")
_COMMERCIAL_OPF = re.compile(
    r"(?<![а-яa-z])(?:ооо|оао|зао|пао|нао|ао|ип|общество\s+с\s+ограниченной\s+ответственностью|"
    r"(?:публичное\s+|непубличное\s+)?акционерное\s+общество|индивидуальный\s+предприниматель)"
    r"(?![а-яa-z])")
# пары кавычек: «…», "…", „…“, “…”
_QUOTED = re.compile(r"«[^«»]*»|\"[^\"]*\"|„[^„“”]*[“”]|“[^“”]*”")


def _org_names(ctx) -> list[str]:
    """Наименования организации (полное, сокращённое) — строчными, ё → е, без
    кавычек и пробелов в начале."""
    org = getattr(ctx, "organization", None)
    out = []
    for a in ("name", "short_name"):
        s = re.sub(r"\s+", " ", str(getattr(org, a, "") or "")).strip().lower().replace("ё", "е")
        s = s.lstrip(" «»\"'„“”")
        if s:
            out.append(s)
    return out


def _outside_quotes(s: str) -> str:
    """Наименование без частей в кавычках (вложенные снимаются изнутри
    наружу; незакрытая кавычка — без хвоста): там, где стоит ОПФ."""
    prev = None
    while prev != s:
        prev, s = s, _QUOTED.sub(" ", s)
    return re.split(r"[«\"„“]", s, maxsplit=1)[0]


def _commercial_name(ctx) -> bool:
    """В полном или сокращённом наименовании (вне кавычек) — коммерческая ОПФ
    (ООО, АО, ПАО, ИП…)."""
    return any(_COMMERCIAL_OPF.search(_outside_quotes(n)) for n in _org_names(ctx))


def housing_by_name(ctx) -> bool:
    """Организация — ТСЖ / ЖСК по наименованию: ОПФ ТСЖ / ЖСК в начале полного
    или сокращённого наименования и коммерческой ОПФ (ООО, АО, ПАО, ИП…) нет
    ни в одном из них. «ЖК» в начале не исключает (см. housing_name_hint)."""
    names = _org_names(ctx)
    return (any(_HOUSING_OPF_START.match(n) for n in names)
            and not _commercial_name(ctx))


def housing_name_hint(ctx) -> str:
    """Слово ТСЖ / ЖСК в наименовании организации, которое НЕ исключает
    декларацию по наименованию (стоит не в начале или в наименованиях есть
    коммерческая ОПФ: «ООО «ЖСК Строй»», полное с ООО при сокращённом «ЖСК
    Строй»), или «ЖК» в начале наименования (жилищный кооператив или жилой
    комплекс), — для просьбы отметить признак housing; «» — такого слова нет
    или организация уже ТСЖ / ЖСК по наименованию."""
    if housing_by_name(ctx):
        return ""

    def shown(word: str) -> str:
        word = re.sub(r"\s+", " ", word)
        return word.upper() if len(word) <= 3 else word

    names = _org_names(ctx)
    for n in names:                    # ОПФ в начале, но есть коммерческая ОПФ
        m = _HOUSING_OPF_START.match(n)
        if m:
            return shown(m.group(0))
    for n in names:
        for w in _HOUSING:
            m = re.search(rf"(?<![а-яa-z]){re.escape(w)}(?![а-яa-z])", n)
            if m:
                return shown(m.group(0))
    if any(_JK_START.match(n) for n in names):
        return "ЖК"
    return ""


def housing_name_note(ctx) -> str:
    """Оговорка о признаке housing по наименованию (housing_name_hint), пока
    признак в данных декларации о сточных водах не отмечен: почему по
    наименованию нельзя ни исключить декларацию, ни быть уверенным в
    обязанности; «» — оговорка не нужна. Общая для применимости и записи
    календаря."""
    from ecodoc.core.num import flag
    hint = housing_name_hint(ctx)
    if not hint or flag(_ww_block(ctx).get("housing")) is not None:
        return ""
    names = _org_names(ctx)
    if hint == "ЖК":
        why = ("наименование организации начинается с «ЖК» — это может быть и жилищный кооператив, "
               "и название жилого комплекса")
    elif any(_HOUSING_OPF_START.match(n) for n in names):
        why = (f"одно наименование организации начинается с «{hint}», а в другом — коммерческая "
               "организационно-правовая форма")
    else:
        why = (f"в наименовании организации есть «{hint}», но организационно-правовая форма — "
               "не ТСЖ / ЖСК")
    return (f"{why}: если организация — ТСЖ, ЖСК, управляющая организация многоквартирных домов "
            "или собственник жилых помещений, отметьте это в данных декларации о сточных водах "
            "(на них порядок декларирования не распространяется, п. 124), иначе декларация "
            "обязательна")


def ww_declaration_excluded(ctx) -> str:
    """Почему декларация о составе и свойствах сточных вод не подаётся
    независимо от объёма (п. 124 Правил № 644), «» — не исключена: нет
    контрольного канализационного колодца (extra.ww_declaration.control_well
    = нет); ТСЖ, ЖСК, управляющая организация МКД или собственник жилых
    помещений (extra.ww_declaration.housing = да; ТСЖ / ЖСК — и по
    наименованию организации, housing_by_name, если признак не снят явно
    «нет»). Признаки «да / нет» — одним правилом core/num.flag (окно и ручной
    JSON сохраняют их и строкой «нет» / «да»; раньше проверка «is False» /
    «is True» такие не видела)."""
    from ecodoc.core.num import flag
    ww = _ww_block(ctx)
    if flag(ww.get("control_well")) is False:
        return ("нет контрольного канализационного колодца — подача декларации не допускается "
                "(п. 124 Правил № 644)")
    housing = flag(ww.get("housing"))
    if housing is True or (housing is None and housing_by_name(ctx)):
        return ("порядок декларирования не распространяется на ТСЖ, ЖСК, управляющие организации "
                "многоквартирных домов и собственников жилых помещений (п. 124 Правил № 644)")
    return ""


def has_registered_object(ctx) -> bool:
    """В базе есть объект, поставленный на учёт НВОС (верный код объекта)."""
    try:
        from ecodoc.core import nvos
    except Exception:  # noqa: BLE001
        return False
    return any(nvos.is_valid(nvos.normalize(getattr(o, "code", "") or "")) for o in ctx.objects)


def profile_from_context(ctx: ReportContext) -> OrgProfile:
    """Собрать профиль из данных контекста + ручных флагов ctx.extra['profile']."""
    p = OrgProfile()
    for o in ctx.objects:
        c = category_of(o)
        if c:
            p.categories.add(c)
        if o.region_code:
            p.region_codes.add(str(o.region_code))
    p.has_registered_object = has_registered_object(ctx)
    # декларация о сточных водах — по среднесуточному сбросу периода п. 124
    # (нет значения — 0, обязанность не показывается) и исключениям п. 124
    p.sewer_avg_m3_day = sewer_avg_m3_day(ctx) or 0.0
    p.ww_declaration_excluded = bool(ww_declaration_excluded(ctx))
    p.has_air = any(x.medium == Medium.AIR for x in ctx.pollutants)
    p.has_water = any(x.medium == Medium.WATER for x in ctx.pollutants)
    p.has_waste = bool(ctx.wastes)
    p.has_hazardous_waste = any(1 <= int(w.hazard_class) <= 4 for w in ctx.wastes)
    # сброс в водный объект — это отдельный факт, а не «есть строка со средой
    # вода»: у большинства объектов стоки уходят в городскую канализацию, и
    # ни 2-ТП (водхоз), ни проект НДС им не требуются. Признак берём из блока
    # водоучёта (приёмник — водный объект) либо из ручного флага профиля.
    water = (ctx.extra or {}).get("water") or {}
    from ecodoc.core.num import flag
    to_bodies = flag(water.get("discharge_to_water_bodies")) if isinstance(water, dict) else None
    p.discharges_to_water_body = any(
        _to_water_body(d.get("receiver"), to_bodies) for d in (water.get("discharge") or [])
        if isinstance(d, dict))

    # ручные флаги перекрывают автоопределение
    prof = ctx.extra.get("profile", {}) if isinstance(ctx.extra, dict) else {}
    if "is_msp" in prof:
        p.is_msp = bool(prof["is_msp"])
    for key in ("has_air", "has_water", "has_waste", "has_hazardous_waste",
                "discharges_to_water_body", "needs_szz", "is_rop", "has_registered_object"):
        if key in prof:
            setattr(p, key, bool(prof[key]))
    if prof.get("categories"):
        p.categories |= {norm_category(c) or str(c) for c in prof["categories"]}
    if prof.get("region_codes"):
        p.region_codes |= {str(c) for c in prof["region_codes"]}
    return p


@dataclass
class CalendarEntry:
    due: date | None          # фактический срок (с переносом с выходного)
    code: str
    title: str
    domain: str
    periodicity: str
    where: str
    coverage: str
    basis: str
    due_norm: date | None = None   # нормативная дата (как в НПА, без переноса)
    done: str = ""                 # отметка о сдаче: дата/номер квитанции
    # «info» — право, а не обязанность (Obligation.optional): прошедший срок —
    # не просрочка (окно календаря, ics, xlsx); «» — обычная обязанность
    status_hint: str = ""


# пометка записи-права в календаре, ics и xlsx
OPTIONAL_NOTE = "право, не обязанность"


def _ww_fallback_note(ctx) -> str:
    """Оговорка записи «декларация о сточных водах», когда обязанность
    поставлена по запасному значению — среднесуточному сбросу за истекший
    КАЛЕНДАРНЫЙ год (ww_declaration.avg_m3_day_last_year), а не за период п. 124
    (1 июля – 30 июня); «» — величина п. 124 задана. Та же оговорка, что у
    применимости (core/applicability._ww_declaration)."""
    avg, src = sewer_avg_source(ctx)
    if avg is None or src != SEWER_AVG_FALLBACK_KEY:
        return ""
    shown = f"{avg:g}".replace(".", ",")
    return (f"обязанность — по среднесуточному сбросу за истекший календарный год ({shown} м³/сут), "
            "а не за 1 июля – 30 июня (период п. 124): проверьте сброс за 1 июля – 30 июня")


def submitted_marks(ctx) -> dict:
    """Отметки о сдаче: {код обязанности: «сдано 28.01.2026, вх. №…»}."""
    marks = (ctx.extra or {}).get("submitted") or {}
    return {str(k): str(v) for k, v in marks.items() if v}


# коды форм в программе ↔ коды обязанностей в реестре: без этой карты
# подсказка о сроке не показывалась для отчёта ПЭК и кадастра
FORM_TO_OBLIGATION = {
    "pek": "pek-report",
    "cadastre-spb": "cadastre",
}


def _penalty(obl) -> str:
    """Чем грозит просрочка именно этой обязанности (своё последствие у
    обязанности — Obligation.penalty: декларация о сточных водах —
    коэффициент 2 к плате по Правилам № 644, а не ст. 8.5 КоАП)."""
    if getattr(obl, "penalty", ""):
        return obl.penalty
    if obl.code in ("2tp-air", "2tp-waste", "2tp-water", "4-oos"):
        return ("Статистическая форма — ответственность по ст. 13.19 КоАП "
                "(непредоставление первичных статистических данных).")
    if obl.code in ("nvos-payment", "nvos-advance"):
        return ("За просрочку платы начисляются пени (п. 4 ст. 16.4 ФЗ-7).")
    return "Возможен штраф по ст. 8.5 КоАП (сокрытие экологической информации)."


def workday(d: date) -> date:
    """Срок, выпавший на выходной, переносится на ближайший рабочий день.

    Общее правило (ст. 193 ГК РФ, п. 7 ст. 6.1 НК РФ). Без этого программа
    объявляла отчёт просроченным в его же законный последний день."""
    while d.weekday() >= 5:            # 5 — суббота, 6 — воскресенье
        d = date.fromordinal(d.toordinal() + 1)
    return d


def due_date(obl: Obligation, norm: date) -> date:
    """Фактический срок обязанности по нормативной дате: с выходного —
    вперёд (workday, общее правило), назад (Obligation.shift = "back": норма
    отсекает подачу после даты — декларация о сточных водах, п. 130 Правил №
    644: 31.10.2026 — суббота, срок 30.10, а не 02.11) или без переноса
    ("none")."""
    shift = getattr(obl, "shift", "forward") or "forward"
    if shift == "none":
        return norm
    if shift == "back":
        d = norm
        while d.weekday() >= 5:
            d = date.fromordinal(d.toordinal() - 1)
        return d
    return workday(norm)


def obligations_for(profile: OrgProfile) -> list[Obligation]:
    return [o for o in OBLIGATIONS if _safe(o, profile)]


def _safe(o: Obligation, p: OrgProfile) -> bool:
    try:
        return bool(o.applies(p))
    except Exception:
        return False


def submission_key(code: str, year: int, period: str = "") -> str:
    """Повторяющийся срок различаем по нормативной дате, до переноса выходного."""
    obligation = next((o for o in OBLIGATIONS if o.code == code), None)
    if obligation is not None and len(obligation.due or ()) > 1:
        if period not in {date(year, m, d).isoformat() for m, d in obligation.due}:
            raise ValueError("Выберите конкретный срок в календаре и повторите отметку.")
        return f"{code}:{period}"
    return f"{code}:{year}"


def _calendar_rules(ctx, year, profile):
    """Проверка по редакции отчётного года, а не года отправки."""
    from copy import copy
    from dataclasses import replace
    from ecodoc.core import applicability

    snapshot = copy(ctx)
    snapshot.period = copy(ctx.period)
    snapshot.period.year = year - 1
    for rule in OBLIGATIONS:
        if rule.code not in ("2tp-air", "2tp-water"):
            if _safe(rule, profile):
                yield rule, False
            continue
        decision = applicability.check(snapshot, rule.code)
        needed = decision["applicable"]
        if needed is False:
            continue
        if needed is None and not _safe(rule, profile):
            continue
        detail = f"за {year - 1} г. — {decision['reason']}"
        title = rule.title if needed else f"{rule.title} — уточнить обязанность"
        yield replace(rule, basis=decision["norm"], title=title, coverage=detail), needed is None


def build_calendar(ctx: ReportContext, year: int) -> tuple[list[CalendarEntry], list[CalendarEntry]]:
    """Вернуть (периодические записи с датами, чек-лист наличия без дат)."""
    profile = profile_from_context(ctx)
    marks = submitted_marks(ctx)
    periodic: list[CalendarEntry] = []
    possession: list[CalendarEntry] = []
    for o, uncertain in _calendar_rules(ctx, year, profile):
        if o.kind == "periodic" and o.due:
            if o.years and year not in o.years:
                continue                   # разовая обязанность другого года
            coverage = o.coverage
            if o.code == "ww-declaration":
                # по объёму за календарный год и слово ТСЖ / ЖСК / ЖК в
                # наименовании без исключения — оговорки в записи, консоли,
                # ics и xlsx (раньше — только в применимости)
                for note in (_ww_fallback_note(ctx), housing_name_note(ctx)):
                    coverage = f"{coverage}; {note}" if note and coverage else (note or coverage)
            for (m, d) in o.due:
                norm = date(year, m, d)
                key = submission_key(o.code, year, norm.isoformat())
                recurring = len(o.due) > 1
                done = marks.get(key, "") if recurring else marks.get(key, marks.get(o.code, ""))
                old = (marks.get(f"{o.code}:{year}") or marks.get(o.code)) if recurring else None
                note = f"{coverage}. Есть прежняя отметка без периода — уточните срок." if old else coverage
                periodic.append(CalendarEntry(
                    due_date(o, norm), o.code, o.title, o.domain,
                    o.periodicity, o.where, note, o.basis, norm,
                    done=done, status_hint="check" if uncertain else
                    ("info" if getattr(o, "optional", False) else "")))
        else:
            possession.append(CalendarEntry(
                None, o.code, o.title, o.domain, o.periodicity,
                o.where, o.coverage, o.basis))
    periodic.sort(key=lambda e: e.due)
    return periodic, possession


def render_console(ctx: ReportContext, year: int) -> str:
    profile = profile_from_context(ctx)
    periodic, possession = build_calendar(ctx, year)
    lines = [
        f"КАЛЕНДАРЬ ЭКОЛОГИЧЕСКОЙ ОТЧЁТНОСТИ на {year} год",
        f"Организация: {ctx.organization.name or '—'}",
        f"Категории объектов: {', '.join(sorted(profile.categories)) or '— (не задана!)'}"
        f"   Воздух:{_yn(profile.has_air)} Вода:{_yn(profile.has_water)} "
        f"Отходы:{_yn(profile.has_waste)} МСП:{_yn(profile.is_msp)}",
        "",
        "── Сроки подачи (контур «Отчётность») ──",
    ]
    for e in periodic:
        lines.append(f"  {e.due:%d.%m.%Y}  {_title(e)}")
        lines.append(f"              {e.coverage} · {e.where} · осн.: {e.basis}")
    if not periodic:
        lines.append("  (нет периодических обязанностей — проверьте категорию и виды воздействия)")
    lines += ["", "── Обязательны к наличию (контур «Разработка») ──"]
    for e in possession:
        lines.append(f"  • {e.title}  [{e.where}]  осн.: {e.basis}")
    if not possession:
        lines.append("  (нет)")
    lines.append("\n⚠ Сроки/применимость сверяйте с действующими НПА; кадастр — срок региональный.")
    return "\n".join(lines)


# Документ «на год вперёд» (Obligation.due_year_offset < 0): его год — не
# отчётный год базы (ctx.period.year), а год самого документа; функция,
# которая этот год знает, — та же, что печатает его в документе.
# Год — строгим разбором (strict=True): введённый, но не распознанный год
# («28», «следующий») — 0, срока нет; раньше подставлялся год подготовки + 1
# и подсказка звала «на 2027 год», хотя документ печатал «год не распознан».
_DOC_YEAR = {
    "ww-declaration": ("ecodoc.development.ww_declaration", "decl_year", {"strict": True}),
}


def _doc_year(code: str, ctx) -> int:
    """Год документа «на год вперёд» по данным ctx (0 — не определить)."""
    ref = _DOC_YEAR.get(code)
    if not ref or ctx is None:
        return 0
    try:
        import importlib
        import inspect
        fn = getattr(importlib.import_module(ref[0]), ref[1])
        kw = dict(ref[2]) if len(ref) > 2 else {}
        params = inspect.signature(fn).parameters
        kw = {k: v for k, v in kw.items() if k in params}   # прежняя сигнатура — без строгости
        year = fn(ctx, **kw)
    except Exception:  # noqa: BLE001
        return 0
    return year if isinstance(year, int) and 1990 < year < 2200 else 0


def deadline_note(form_code: str, report_year: int,
                  today: date | None = None, ctx=None) -> str:
    """Подсказка о сроке сдачи формы за report_year (пусто, если срока нет).

    Срок берётся из реестра обязанностей: год отчёта + Obligation.
    due_year_offset (обычно + 1 — «за предыдущий год»), перенос с выходного —
    по Obligation.shift (due_date). Возвращает предупреждение о просрочке или
    напоминание, если срок близко.

    Документ на год вперёд (due_year_offset < 0: декларация о сточных водах на
    год N подаётся до 1 ноября года N − 1) — год берётся из ctx тем же
    способом, что в самом документе (ww_declaration.decl_year), а report_year
    (отчётный год базы, ctx.period.year) не используется: по нему срок вышел
    бы чужим («на 2025 год истёк … (31.10.2024)» у декларации на 2027 год).
    Без ctx год такого документа неизвестен — подсказки нет.
    """
    today = today or date.today()
    code = FORM_TO_OBLIGATION.get(form_code, form_code)
    obl = next((o for o in OBLIGATIONS
                if o.code == code and o.kind == "periodic" and o.due), None)
    if not obl:
        return ""
    if getattr(obl, "due_year_offset", 1) < 0:
        report_year = _doc_year(obl.code, ctx)
    if not report_year:
        return ""
    due_year = report_year + getattr(obl, "due_year_offset", 1)
    if obl.years and due_year not in obl.years:
        return ""
    nearest = min((due_date(obl, date(due_year, m, d)) for (m, d) in obl.due),
                  key=lambda dd: abs((dd - today).days))
    delta = (nearest - today).days
    when = nearest.strftime("%d.%m.%Y")
    # документ на год вперёд (декларация о сточных водах) — «на N год»
    period = f"{'на' if getattr(obl, 'due_year_offset', 1) < 0 else 'за'} {report_year} год"
    if getattr(obl, "optional", False):
        # право, а не обязанность: прошедший срок — не просрочка
        return (f"⏰ До срока «{obl.title}» ({OPTIONAL_NOTE}) — {delta} дн. ({when})."
                if 0 <= delta <= 30 else "")
    if delta < 0:
        return (f"⚠ Срок сдачи «{obl.title}» {period} истёк "
                f"{-delta} дн. назад ({when}). {_penalty(obl)}")
    if delta <= 30:
        return f"⏰ До срока сдачи «{obl.title}» {period} — {delta} дн. ({when})."
    return ""


def export_ics_text(ctx: ReportContext, year: int) -> str:
    """Календарь сроков в формате iCalendar (Outlook/Google/Яндекс).

    Каждый срок — событие на весь день с напоминанием за 7 дней.
    """
    periodic, _ = build_calendar(ctx, year)
    org = ctx.organization.short_name or ctx.organization.name or "ЭКО.DOC"

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")

    lines = ["BEGIN:VCALENDAR", "VERSION:2.0",
             "PRODID:-//EKO.DOC//calendar//RU",
             "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{esc('Экоотчётность ' + org)}"]
    for e in periodic:
        d = e.due.strftime("%Y%m%d")
        lines += ["BEGIN:VEVENT",
                  f"UID:ecodoc-{e.code}-{d}@ekodoc",
                  f"DTSTART;VALUE=DATE:{d}",
                  f"SUMMARY:{esc(_title(e))}",
                  f"DESCRIPTION:{esc(f'{e.coverage} · {e.where} · осн.: {e.basis}')}",
                  "BEGIN:VALARM", "ACTION:DISPLAY",
                  f"DESCRIPTION:{esc('Через 7 дней срок: ' + _title(e))}",
                  "TRIGGER:-P7D", "END:VALARM",
                  "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def export_ics(ctx: ReportContext, year: int, out_path: Path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(export_ics_text(ctx, year), encoding="utf-8")
    return out_path


def export_xlsx(ctx: ReportContext, year: int, out_path: Path) -> Path:
    from ecodoc.render import xlsx

    periodic, possession = build_calendar(ctx, year)
    wb = xlsx.new_workbook()

    ws = wb.create_sheet("Сроки подачи")
    xlsx.header_row(ws, 1, ["Срок", "Отчёт", "Покрытие", "Куда", "Периодичность", "Основание"],
                    widths=[12, 46, 34, 26, 14, 34])
    r = 2
    for e in periodic:
        xlsx.data_row(ws, r, [e.due.strftime("%d.%m.%Y"), _title(e), e.coverage,
                              e.where, e.periodicity, e.basis])
        r += 1

    ws2 = wb.create_sheet("Наличие документов")
    xlsx.header_row(ws2, 1, ["Документ", "Где", "Основание"], widths=[52, 30, 36])
    r = 2
    for e in possession:
        xlsx.data_row(ws2, r, [e.title, e.where, e.basis])
        r += 1
    return xlsx.save(wb, out_path)


def _yn(v: bool) -> str:
    return "да" if v else "нет"


def _title(e: CalendarEntry) -> str:
    """Наименование записи для консоли, ics и xlsx: у записи-права —
    с пометкой «право, не обязанность» (её срок — не срок просрочки)."""
    return f"{e.title} ({OPTIONAL_NOTE})" if e.status_hint == "info" else e.title
