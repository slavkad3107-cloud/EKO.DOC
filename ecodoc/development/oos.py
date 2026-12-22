"""Раздел 8 ООС — «Перечень мероприятий по охране окружающей среды» (том).

Почему переписано: прежняя версия выдавала «листик» — 10 пунктов п. 25 с
тремя таблицами. Настоящий раздел (эталоны в OneDrive\\Формы\\Разработка\\ООС:
АК-01-25-ООС1 — 334 листа; 03-26-1-ООС1/ООС.2 «Выборжец» — прошёл экспертизу)
— это том с 11 разделами, ~60 таблицами и 13+3 приложениями. Структура
(заголовки и шапки таблиц дословно) вынесена в oos_structure.py, расчёт
нормативов образования отходов — в oos_waste_calc.py; здесь — сборка .docx.

Откуда берутся данные (и что машина НЕ выдумывает):
  * организация/объект/период           — ctx.organization, ctx.objects, ctx.period;
  * выбросы по стадиям (т/год, г/с)     — ИЗАВ extra['emission_sources'] своей стадии
    (_stage_sources, ss.norm_stage; без стадии — стадия, по которой площадка
    отчитывается): таблицы стройки 5.1.1.1/5.1.1.3/10.1.1/11.2.1 — ИЗАВ стадии
    «строительство» (extra.oos.construction — только если их нет), таблицы
    эксплуатации 5.2.1/5.2.2/10.1.2/11.2.3 — ИЗАВ стадии «эксплуатация». Т/год
    и плата стадии — сводка отчётной стадии (ctx.pollutants, costs()), если
    она и есть эта стадия, иначе Σ по ИЗАВ стадии по правилам сводки и тот же
    расчёт декларации на подконтексте (stage_air_pay, ЗП-5 П4-2; Х-275);
  * сбросы                              — ctx.pollutants (water), extra['water'];
  * отходы эксплуатации                 — ctx.wastes / waste_acts / waste_passports
                                          (+ расчёт по нормативам накопления);
  * всё «проектное» — ведомость материалов, техника, численность,
    источники/точки/концентрации из УПРЗА, шум, баланс воды, климат, фон —
    extra['oos'] (схема — в _OOS_SCHEMA ниже; заполняется в данных площадки —
    вкладка ОБЪЕКТ → «Расширенно: все поля в формате JSON», из «Задания ИИ»
    или из выгрузок «Эколога»).

Чего нет — в документе остаётся «[требуется: …]», и та же строка попадает
в gaps(): пользователь видит список до генерации. Раздел «Современное
состояние среды» НЕ пересказывает ИЭИ (решение пользователя 22.08.2026):
в нём ссылка на технический отчёт ИЭИ как на источник и таблицы фона/замеров,
только если значения переданы в extra['oos']['iei'].
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from ecodoc.core.models import Medium, ReportContext
from ecodoc.core.site_profile import document_site
from ecodoc.development import oos_waste_calc as wc
from ecodoc.development.oos_structure import (APPENDICES_GRAPHIC, APPENDICES_TEXT,
                                              NPA, REFERENCES, SECTIONS, TABLES,
                                              act_on, rates2025_act, rates_act_on,
                                              references_dropped, references_on,
                                              section_titles)

TITLE = "Раздел 8. Перечень мероприятий по охране окружающей среды"
STAMP = "ПРОЕКТНАЯ ДОКУМЕНТАЦИЯ"
TYPICAL = "(типовая формулировка — уточнить по проекту)"

# Схема extra['oos'] — документация для вкладки/ИИ; ключи необязательны.
_OOS_SCHEMA = {
    # дата выпуска тома (дд.мм.гггг): по ней — редакции актов, сменившихся с
    # даты (критерии категорий, паспортизация, учёт отходов), и срок СанПиН;
    # нет — сегодня (doc_day)
    "date": "дата тома",
    "project": {"code": "шифр (АК-01-25)", "title": "наименование объекта по ТЗ",
                "designer": "проектная организация", "customer": "заказчик",
                "cadastral": "кадастровый номер ЗУ", "stage": "П",
                "description": "проектные решения (абзацы)", "months": 24,
                "workers": 39, "itr": 8, "shifts": 2, "days": 720,
                "tep": [{"name": "Площадь застройки", "unit": "м2", "value": ""}],
                "land_tep": [{"name": "Площадь земельного участка", "m2": ""}],
                "machinery": [{"area": "", "name": "", "brand": "", "spec": "", "qty": ""}]},
    "iei": {"report": "шифр/наименование отчёта ИЭИ", "background":
            [{"name": "Диоксид азота", "value": "0.054", "unit": "мг/м3"}],
            "noise": [{"place": "", "leq": "", "lmax": "", "minutes": "", "pdu": ""}],
            "soil_category": "чистая", "radiation": "в норме", "oopt": "отсутствуют",
            "water_bodies": "", "flora_fauna": "", "location": "", "geology": ""},
    "climate": {"A": 200, "t_warm": 25.2, "t_cold": -0.3, "u5": 8.5,
                "wind": {"С": 12, "СВ": 16, "В": 21, "ЮВ": 6, "Ю": 10, "ЮЗ": 17,
                         "З": 9, "СЗ": 9, "штиль": 2}},
    "construction": {
        "sources": [{"number": "6001", "kind": "передвижной", "name": "Земляные работы",
                     "height": 5, "organized": False}],
        "pollutants": [{"code": "0301", "name": "", "criterion": "ПДК м/р",
                        "value": 0.2, "hazard": 3, "g_s": "", "t_year": ""}],
        "points": [{"code": 1, "x": "", "y": "", "h": 2, "type": "на границе жилой зоны"}],
        "skip": [{"code": "", "name": "", "sum": ""}],
        "concentrations": [{"code": "", "name": "", "values": []}],
        "noise_sources": [], "noise_results": [], "noise_bg": [],
        "water": {"workers_shift": 39, "itr": 8, "q_hoz_l": 15, "k_h": 2,
                  "q_hoz_ls": "", "q_fire_ls": 5, "q_prod_ls": "", "q_total_ls": ""},
        "materials": [{"name": "Бетон", "kind": "бетон", "qty": 4027, "unit": "м3"}],
        "electrodes_t": 0.469, "wheel_wash": {"cars_per_day": 3, "water_m3": 0.3},
        "soil_excess_m3": 6208, "cesspool_shifts": 1440},
    "operation": {
        "sources": [{"number": "0001", "kind": "организованный", "name": "",
                     "height": 19.5}],
        "pollutants": [{"code": "", "criterion": "", "value": "", "hazard": ""}],
        "points": [], "skip": [], "concentrations": [],
        "noise_sources": [], "noise_pdu": [], "noise_bg": [],
        "water_balance": [{"consumer": "", "in_day": "", "in_year": "",
                           "out_day": "", "out_year": "", "to": ""}],
        "water_text": "описание систем водоснабжения/водоотведения",
        "wastes_norm": [{"name": "", "fkko": "", "hazard": 4, "count": "",
                         "count_unit": "чел.", "norm_m3": "", "density": ""}],
        "lamps": [{"name": "", "count": "", "life_h": "", "hours": 4380, "mass_kg": ""}],
        "waste_handling": {"<ФККО>": "вид обращения / получатель"}},
    "pek": {"category": "III", "periodicity": "1 раз в год",
            "monitoring": [{"area": "Почвы", "points": "", "kind": "", "sample": "",
                            "method": "", "components": "", "org": ""}]},
}


# ───────────────────────── общие утилиты ─────────────────────────────────
def _num(value) -> str:
    """Число для тома — с запятой, без экспоненты (core/docx_base.num, Ф1)."""
    from ecodoc.core import docx_base
    return docx_base.num(value, empty="—", zero="0")


def _oos(ctx: ReportContext) -> dict:
    x = (ctx.extra or {}).get("oos") or {}
    return x if isinstance(x, dict) else {}


def doc_day(ctx: ReportContext | None) -> date:
    """Дата тома: extra.oos.date (иначе extra.oos.project.date; «дд.мм.гггг»,
    «гггг-мм-дд», «дд.мм.гг», «15 августа 2026», «август 2026» — 1-е число),
    нет — сегодня (refdata.today, в тестах закреплена). По ней выбираются
    акты, сменившиеся с даты (oos_structure.act_on: критерии категорий ПП №
    2398 / № 636, паспортизация № 1026 / № 286, учёт отходов № 1028 / №
    227), редакция распоряжения о ставках, и напоминание о сроке СанПиН
    (gaps). Источник даты и пробел о ней — doc_day_info."""
    return doc_day_info(ctx)["day"]


# месяц словом (именительный / родительный падеж) → номер
_MONTH_RX = (("январ[ья]", 1), ("феврал[ья]", 2), ("марта?", 3), ("апрел[ья]", 4), ("ма[йя]", 5),
             ("июн[ья]", 6), ("июл[ья]", 7), ("августа?", 8), ("сентябр[ья]", 9),
             ("октябр[ья]", 10), ("ноябр[ья]", 11), ("декабр[ья]", 12))
_YEAR_TAIL = r"(?:\s*г(?:\.|ода?)?)?"


def _parse_doc_date(value) -> tuple[date | None, str]:
    """Дата тома из ввода пользователя → (дата, вид): «given» — число
    указано (дд.мм.гггг, гггг-мм-дд, дд.мм.гг — 20гг, «15 августа 2026»);
    «month» — только месяц и год («август 2026» → 1-е число); не разобрано
    или только год («2026»: какое число — неизвестно) — (None, «»)."""
    import re

    from ecodoc.core import refdata
    if isinstance(value, date):
        return refdata.as_date(value), "given"
    s = re.sub(r"\s+", " ", str(value or "")).strip()
    # число в кавычках, как на титулах и грифах: ««15» августа 2026 г.» →
    # «15 августа 2026 г.» (М9-67: раньше не распознавалось); слово в
    # кавычках («август») не трогается
    s = re.sub(r"[«\"„“”]\s*(\d{1,2})\s*[»\"“”]", r"\1", s)
    if not s or s.isdigit():
        return None, ""
    try:
        m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2})" + _YEAR_TAIL, s)
        if m:
            return date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1))), "given"
        for rx, month in _MONTH_RX:
            m = re.fullmatch(rf"(\d{{1,2}}) {rx} (\d{{4}})" + _YEAR_TAIL, s, re.IGNORECASE)
            if m:
                return date(int(m.group(2)), month, int(m.group(1))), "given"
            m = re.fullmatch(rf"{rx},? (\d{{4}})" + _YEAR_TAIL, s, re.IGNORECASE)
            if m:
                return date(int(m.group(1)), month, 1), "month"
    except ValueError:
        return None, ""
    d = refdata.as_date(s)
    if d and re.search(r"\d{1,2}[./-]\d{1,2}[./-]\d{4}|\d{4}-\d{2}-\d{2}", s):
        return d, "given"
    return None, ""


def doc_day_info(ctx: ReportContext | None) -> dict:
    """Дата тома и её источник (М8-28: заданная, но нераспознанная дата
    раньше молча заменялась сегодняшней — по ней выбирались ПП № 2398 / №
    636, № 1026 / № 286, № 1028 / № 227 и срок СанПиН):
    {'day': date, 'source': «given» (задана) | «month» (только месяц и год —
    1-е число) | «today» (не задана — refdata.today) | «unparsed» (задана, но
    не распознана — сегодня), 'raw': введённое значение, 'gap': пробел для
    gaps() и пометки черновика («» — пробела нет)}. Ручной ввод не
    заменяется: нераспознанная дата названа пробелом с введённым текстом."""
    from ecodoc.core import refdata
    o = _oos(ctx) if ctx is not None else {}
    pr = o.get("project") if isinstance(o.get("project"), dict) else {}
    given = [v for v in (o.get("date"), pr.get("date"))
             if v not in (None, "") and not isinstance(v, bool) and str(v).strip()]
    bad = ""
    for v in given:
        d, kind = _parse_doc_date(v)
        if d:
            gap = ""
            if kind == "month":
                gap = (f"дата тома «{str(v).strip()}» указана без числа — акты и редакции НПА "
                       f"выбраны на {d:%d.%m.%Y}; укажите дату тома ДД.ММ.ГГГГ")
            elif bad:
                gap = (f"дата тома «{bad}» не распознана — взята дата проекта {d:%d.%m.%Y}; "
                       f"укажите дату тома ДД.ММ.ГГГГ")
            return {"day": d, "source": kind, "raw": str(v).strip(), "gap": gap}
        bad = bad or str(v).strip()
    day = refdata.today()
    if bad:
        return {"day": day, "source": "unparsed", "raw": bad,
                "gap": (f"дата тома «{bad}» не распознана — укажите ДД.ММ.ГГГГ; акты и редакции "
                        f"НПА выбраны на сегодня ({day:%d.%m.%Y})")}
    return {"day": day, "source": "today", "raw": "", "gap": ""}


def _with_doc_year(ctx: ReportContext) -> ReportContext:
    """М8-30: отчётный год не указан, а дата тома задана (doc_day_info:
    «given» / «month») — год тома: по нему ставки платы (_rates_scheme,
    costs, stage_air_pay — тем же расчётом декларации) и год на титуле.
    Раньше том без года считал по ставкам 2018 года × общий коэффициент
    справочника и молчал об этом. Год указан или даты тома нет — ctx как
    есть (без года — пробел _year_gap). Копия контекста: исходный не
    меняется."""
    import dataclasses

    from ecodoc.core.models import ReportPeriod
    if ctx is None or getattr(getattr(ctx, "period", None), "year", None):
        return ctx
    info = doc_day_info(ctx)
    if info["source"] not in ("given", "month"):
        return ctx
    period = ReportPeriod(year=info["day"].year, quarter=getattr(ctx.period, "quarter", None))
    return dataclasses.replace(ctx, period=period)


def _year_gap(ctx: ReportContext) -> str:
    """Пробел о годе ставок платы (М8-30) — по исходному контексту (до
    _with_doc_year): год указан — «»; года нет, а дата тома задана — год
    взят из неё, это названо (не молча); нет и её — плата посчитана по
    ставкам 2018 года ПП № 913 × общий коэффициент справочника (как расчёт
    декларации без года): пробел «укажите отчётный год» (раньше — молча)."""
    if ctx is None or getattr(getattr(ctx, "period", None), "year", None):
        return ""
    year = _with_doc_year(ctx).period.year
    if year:
        return (f"отчётный год не указан — взят год даты тома «{doc_day_info(ctx)['raw']}» "
                f"({year}): по нему ставки платы раздела 10 и год на титуле; укажите отчётный "
                f"год, если он другой")
    return ("раздел 10: отчётный год не указан — плата рассчитана по ставкам 2018 года (ПП РФ "
            f"№ 913) × {_num(_rates_scheme(ctx)['k'])}; укажите отчётный год")


def _sub(ctx: ReportContext, *keys) -> dict:
    d = _oos(ctx)
    for k in keys:
        d = d.get(k) or {}
        if not isinstance(d, dict):
            return {}
    return d


def _lst(d: dict, key: str) -> list[dict]:
    v = d.get(key) or []
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def media(ctx: ReportContext) -> set[str]:
    """По каким средам есть данные о воздействии."""
    out: set[str] = set()
    for p in ctx.pollutants:
        out.add("air" if p.medium == Medium.AIR else "water")
    if ctx.wastes or ctx.waste_acts:
        out.add("waste")
    return out


def rows_air(ctx: ReportContext, stage: str | None = None) -> list[dict]:
    """Вещества стадии для табл. 5.2.2 (stage=None — «эксплуатация») и 5.1.1.3
    («строительство»): [{code, name, criterion, value, hazard, g_s, mass}].

    Т/год — сводка отчётной стадии (ctx.pollutants: записи вкладки ВЫБРОСЫ,
    как раньше), если она и есть эта стадия (_summary_is: действующее
    предприятие без стадий, отчётная стадия «эксплуатация»; у стройки —
    «строительство»); иначе — Σ т/год по ИЗАВ этой стадии по правилам сводки
    (_stage_air: те же массы, что в табл. 10.1.x). Г/с — Σ по ИЗАВ ЭТОЙ
    стадии (повтор ИЗАВ / вещества — один раз, как в сводке). Раньше табл.
    5.2.2 «эксплуатация» стройки печатала массы стройки, а г/с — суммой ИЗАВ
    обеих стадий (ЗП-5 П4-2, стройка «объект А»: 0301 — масса стройки и г/с
    обеих стадий вместо т/год эксплуатации). Эксплуатация при отчётной стадии «» /
    «все» с ИЗАВ стройки — и записи вкладки ВЫБРОСЫ, которых нет у ИЗАВ
    эксплуатации, но которые идут в табл. 10.1.2 / 10.1.3 (факел ПНГ,
    вещество без ИЗАВ; _tab_carry, ревью ЗП-5 DV № 1).

    Группа суммации (sanitize.is_sum_group: 6204 …) — не вещество, её масса
    учтена кодами веществ группы: строкой таблицы она не идёт ни в одной
    ветке (сводка, ИЗАВ, вкладка ООС) и в «Всего веществ» по т/год и г/с не
    входит; справочно под таблицей — _air_groups (раньше ветка сводки
    печатала 6204 строкой-веществом, и итог т/год удваивал массу группы)."""
    return _air_table(ctx, stage)[0]


def _air_groups(ctx: ReportContext, stage: str | None = None) -> list[dict]:
    """Группы суммации стадии — справочно под табл. 5.1.1.3 / 5.2.2, вне
    «Всего веществ»: [{code, name, g_s, mass, where: [ИЗАВ № …]}] из той же
    ветки, что строки таблицы (rows_air: сводка отчётной стадии — записи
    вкладки ВЫБРОСЫ; иначе — ИЗАВ стадии, у стройки без т/год ИЗАВ — и
    данные раздела ООС (extra.oos.construction); эксплуатация при «» / «все» — и записи вкладки,
    перенесённые в табл. 10.1.2)."""
    return _air_table(ctx, stage)[1]


def _air_table(ctx: ReportContext, stage: str | None = None) -> tuple[list[dict], list[dict]]:
    """(строки табл. 5.1.1.3 / 5.2.2 — rows_air, группы суммации — _air_groups)."""
    from ecodoc.core import num, sanitize
    from ecodoc.core import sanitize_sources as ss
    stage = stage or ss.STAGE_OPER
    report = _report_stage(ctx)
    info = _stage_air(ctx, stage, report)
    groups: dict[str, dict] = {}

    def group(code, name, mass, g_s=None, where=""):
        c = _code(sanitize.norm_code(code) or code)
        g = groups.setdefault(c, {"code": c, "name": "", "g_s": None, "mass": None, "where": []})
        g["name"] = g["name"] or str(name or "").strip()
        for fld, val in (("mass", mass), ("g_s", g_s)):
            d = num.to_decimal(val)
            if d is not None and d >= 0:
                g[fld] = (g[fld] or Decimal(0)) + d
        if where and where not in g["where"]:
            g["where"].append(where)

    def done(rows: list[dict]) -> tuple[list[dict], list[dict]]:
        return (_zero_rows(ctx, stage, report, rows),
                sorted(groups.values(), key=lambda g: g["code"]))

    def izav_groups() -> None:
        for g in info.get("groups") or []:
            group(g["code"], g["name"], g["t"], g["g_s"], g.get("where") or "")

    g_s = {_code(x["code"]): x["g_s"] for x in info["subst"] if x["code"] and x["g_s"] is not None}
    crit = {_code(p.get("code")): p for p in _lst(
        _sub(ctx, "construction" if stage == ss.STAGE_BUILD else "operation"), "pollutants")}
    ref = _substances()

    def row(code, name, mass) -> dict:
        c = crit.get(code) or {}
        r = ref.get(code) or {}
        criterion = c.get("criterion") or ("ПДК м/р" if r.get("pdk_mr") else
                                           "ПДК с/с" if r.get("pdk_ss") else "")
        value = c.get("value") or r.get("pdk_mr") or r.get("pdk_ss") or ""
        return {"code": code, "name": name, "criterion": criterion,
                "value": value, "hazard": c.get("hazard") or "",
                "g_s": g_s.get(code) if code else None, "mass": mass}

    if _summary_is(ctx, stage, report):
        air = [p for p in ctx.pollutants if p.medium == Medium.AIR]
        tab = [row(_code(p.code), p.name, p.mass_norm + p.mass_limit + p.mass_over)
               for p in air if not sanitize.is_sum_group(p.code)]
        if tab or stage != ss.STAGE_BUILD:
            # группа суммации вкладки — справочно (масса — вкладки, г/с — ИЗАВ стадии)
            gs = {_code(g["code"]): g["g_s"] for g in info.get("groups") or []}
            for p in air:
                if sanitize.is_sum_group(p.code):
                    group(p.code, p.name, _pmass(p))
            for c, g in groups.items():
                if g["g_s"] is None and gs.get(c) is not None:
                    g["g_s"] = gs[c]
            # М9-64: группа, записанная и у ИЗАВ стадии как вещество, — где
            # (справка черновика _groups_note), как в ветке ИЗАВ
            for ig in info.get("groups") or []:
                g = groups.get(_code(ig["code"]))
                w = str(ig.get("where") or "")
                if g is not None and w.startswith("ИЗАВ") and w not in g["where"]:
                    g["where"].append(w)
            return done(tab)
        # стройка без вкладки ВЫБРОСЫ — по ИЗАВ стройки, как табл. 10.1.1
    izav_groups()
    out = [row(_code(x["code"]), x["name"], x["t"]) for x in info["subst"]
           if not sanitize.is_sum_group(x["code"])]
    if stage == ss.STAGE_BUILD and not info["rows"]:
        # ЗП-6 М5-19: у ИЗАВ стройки т/год нет — табл. 10.1.1 платит по
        # extra.oos.construction.pollutants (stage_air_pay, basis «oos»); т/год
        # табл. 5.1.1.3 — оттуда же по коду (на 6d1b874 — «—» и итог «0» при
        # плате по 0,25 и 0,08 т); вещество вкладки ООС без ИЗАВ — строкой
        oos_t ={_air_key(r["code"], r["name"]): r for r in _oos_construction_rows(ctx)}
        g_oos = {_air_key(p.get("code"), p.get("name")): p for p in _lst(
            _sub(ctx, "construction"), "pollutants")}
        seen = set()
        for r in out:
            k = _air_key(r["code"], r["name"])
            seen.add(k)
            if k in oos_t and not r["mass"]:
                r["mass"], r["mass_from"] = oos_t[k]["t"], "oos"
        for k, x in oos_t.items():
            if k not in seen:
                r = row(_code(x["code"]), x["name"], x["t"])
                r["g_s"], r["mass_from"] = num.to_decimal((g_oos.get(k) or {}).get("g_s")), "oos"
                out.append(r)
        out.sort(key=lambda r: (not r["code"], r["code"]))
        for p in g_oos.values():                # группа суммации вкладки ООС — справочно
            if sanitize.is_sum_group(p.get("code")) and _code(p.get("code")) not in groups:
                group(p.get("code"), p.get("name"), p.get("t_year"), p.get("g_s"))
    if stage == ss.STAGE_OPER:
        # ревью ЗП-5 DV № 1: отчётная стадия «» / «все» с ИЗАВ стройки — записи
        # вкладки ВЫБРОСЫ, которых нет у ИЗАВ эксплуатации (факел ПНГ, вещество
        # без ИЗАВ), идут и в табл. 10.1.2 / 10.1.3 (_tab_carry) — и здесь
        carry = _tab_carry(ctx, report)
        out += [row(_code(p.code), p.name, _pmass(p)) for p in carry["rows"]]
        out.sort(key=lambda r: (not r["code"], r["code"]))
        for p in carry["records"]:              # группа суммации вкладки — справочно
            if sanitize.is_sum_group(p.code) and _code(p.code) not in groups:
                group(p.code, p.name, _pmass(p))
    return done(out)


def _mass_total(rows: list[dict], key: str = "mass") -> str:
    """Итог т/год табл. 5.1.1.3 / 5.2.2 — Σ известных масс; т/год нет ни у
    одной строки — «—», а не рассчитанный «0» (ЗП-6 М5-19). Строка без т/год
    в итог не входит — она названа пометкой (_left_out / _zero_rows). key —
    графа: «mass» (т/год) или «g_s» (М7-45: итог г/с по тому же правилу —
    раньше sum(g_s or 0) печатал «0» при «—» во всех строках)."""
    from ecodoc.core import num
    vals = [num.to_decimal(r.get(key)) for r in rows]
    vals = [v for v in vals if v is not None]
    return _num(sum(vals, Decimal(0))) if vals else "—"


def _user_mass(ctx: ReportContext, code, name=None) -> bool:
    """Массу вещества воздуха записал пользователь (ввод вручную, «Взять»,
    правка во вкладке ВЫБРОСЫ — запись источника by user / user-accepted)."""
    from ecodoc.core import sanitize_sources as ss
    try:
        _key, rec = ss.mass_provenance(ctx, code, name=name)
    except Exception:  # noqa: BLE001
        return False
    return isinstance(rec, dict) and str(rec.get("by") or "") in ss.MASS_BY_USER


def _zero_t(ctx: ReportContext, stage: str, report: str | None = None) -> dict[str, str]:
    """ЗП-6 SRC-4: вещества ИЗАВ ПРОЕКТА стадии, у которых т/год напечатан
    нулём при г/с > 0 (таблица УПРЗА с 6 знаками: «0,000000»;
    sanitize_sources.source_totals 't_zero'), → {код: пометка}. Текст —
    тот же, что у сомнения «Проверки данных» (sanitize_sources.
    _rounded_zero_note, сводного значения нет): масса за период по проекту
    не определена. Ноль, который даёт и работа круглый год, — верный: не
    помечается."""
    from ecodoc.core import sanitize_sources as ss
    mine = _stage_sources(ctx, stage, report)
    if not mine:
        return {}
    extra = dict(ctx.extra or {})
    extra["emission_sources"] = mine
    extra["site_stage"] = stage
    sub = ReportContext(organization=ctx.organization, objects=list(ctx.objects),
                        period=ctx.period, extra=extra, provenance=ctx.provenance)
    try:
        totals = ss.source_totals(sub, stage)
    except Exception:  # noqa: BLE001
        return {}
    tab = "табл. 5.1.1.3" if stage == ss.STAGE_BUILD else "табл. 5.2.2"
    out = {}
    for code, info in totals.items():
        try:
            note = ss._rounded_zero_note(code, info, totals, {}, None)
        except Exception:  # noqa: BLE001
            note = ""
        if note:
            out[_code(code)] = (f"{tab}, ИЗАВ стадии «{stage}»: {note}; в графе т/год — прочерк, "
                                f"в плату вещество не вошло")
    return out


def _zero_rows(ctx: ReportContext, stage: str, report: str | None, rows: list[dict]) -> list[dict]:
    """ЗП-6 SRC-4: т/год вещества у ИЗАВ проекта округлены до 0 при г/с > 0
    (_zero_t), а в строке таблицы 5.1.1.3 / 5.2.2 т/год 0 — это не
    рассчитанное значение: в графе «—» (mass None), пометка — row['zero_note']
    (черновик и gaps()). Масса, записанная пользователем, — как есть."""
    zero = _zero_t(ctx, stage, report) if any(not r["mass"] for r in rows) else {}
    for r in rows:
        note = zero.get(r["code"])
        if note and r["mass"] is not None and r["mass"] == 0 and not _user_mass(ctx, r["code"], r["name"]):
            r["mass"], r["zero_note"] = None, note
    return rows


def rows_water(ctx: ReportContext) -> list[dict]:
    return [{"name": p.name, "code": p.code,
             "mass": p.mass_norm + p.mass_limit + p.mass_over}
            for p in ctx.pollutants if p.medium == Medium.WATER]


def rows_waste(ctx: ReportContext) -> list[dict]:
    from ecodoc.development.waste_inventory import collect
    return collect(ctx)


def _code(code) -> str:
    s = str(code or "").strip()
    return s.zfill(4) if s.isdigit() and len(s) < 4 else s


def _substances() -> dict[str, dict]:
    try:
        from ecodoc.core import refdata
        return {_code(s.get("code")): s for s in refdata.substances()
                if isinstance(s, dict) and s.get("medium", "air") == "air"}
    except Exception:
        return {}


# ───────────────────────── расчётные блоки ───────────────────────────────
def construction_wastes(ctx: ReportContext) -> dict:
    """Все расчёты отходов периода строительства + сводная таблица 9.1.16."""
    c = _sub(ctx, "construction")
    pr = _sub(ctx, "project")
    workers, itr = int(pr.get("workers") or 0), int(pr.get("itr") or 0)
    months = int(pr.get("months") or 0)
    days = int(pr.get("days") or (months * 30 if months else 0))
    res: dict = {"tko": [], "wheel": [], "materials": [], "electrodes": None,
                 "soil": None, "cesspool": None, "summary": []}
    summary: dict[str, dict] = {}

    def add(fkko, name, hazard, t, m3, handling=""):
        row = summary.setdefault(fkko or name, {
            "name": name, "fkko": fkko, "hazard": hazard, "t": Decimal(0),
            "m3": Decimal(0), "handling": handling})
        row["t"] += t
        row["m3"] += m3

    if workers and months:
        res["tko"] = wc.tko_construction(workers, itr, months)
        add("73310001724", "Мусор от офисных и бытовых помещений организаций "
            "несортированный (исключая крупногабаритный)", 4,
            sum(r["t"] for r in res["tko"]), sum(r["m3"] for r in res["tko"]),
            "передача региональному оператору")
        res["cesspool"] = wc.cesspool(workers + itr, int(c.get("cesspool_shifts") or days or 0))
        add("73210001304", "Отходы (осадки) из выгребных ям", 4,
            res["cesspool"]["t"], res["cesspool"]["m3"],
            "вывоз ассенизационной машиной по договору")
    ww = c.get("wheel_wash") or {}
    if ww.get("cars_per_day") and days:
        res["wheel"] = wc.wheel_wash(wc._d(ww["cars_per_day"]), wc._d(ww.get("water_m3"), "0.3"), days)
        add("72310101394", "Осадок (шлам) механической очистки нефтесодержащих сточных "
            "вод, содержащий нефтепродукты в количестве менее 15 %, обводненный", 4,
            sum(r["t"] for r in res["wheel"]), sum(r["m3"] for r in res["wheel"]),
            "передача лицензированной организации на обезвреживание")
    mats = _lst(c, "materials")
    if mats:
        res["materials"] = wc.material_waste(mats)
        for r in res["materials"]:
            if not r["note"]:
                add(r["fkko"], r["waste_name"], r["hazard"], r["t"], r["m3"],
                    "передача лицензированной организации на утилизацию")
    if c.get("electrodes_t"):
        res["electrodes"] = wc.electrodes(wc._d(c["electrodes_t"]))
        add("91910001205", "Остатки и огарки стальных сварочных электродов", 5,
            res["electrodes"]["t"], res["electrodes"]["m3"], "передача на утилизацию")
    if c.get("soil_excess_m3"):
        res["soil"] = wc.soil_excess(wc._d(c["soil_excess_m3"]))
        add("81110001495", "Грунт, образовавшийся при проведении землеройных работ, "
            "не загрязненный опасными веществами", 5, res["soil"]["t"], res["soil"]["m3"],
            "передача лицензированной организации / использование по ТУ")
    # нормативы из загруженного ООС/ПНООЛР (стадия строительства): то, что не
    # посчитано по исходным данным выше, берётся из таблицы проекта — раньше
    # все отходы базы уезжали в «эксплуатацию», и раздел писал «строительство
    # — 0 т» при всей массе в эксплуатации (объекты проверки, 19.09.2026)
    for it in _oos_rows(ctx, "строительство"):
        if it["fkko"] not in summary:
            add(it["fkko"], it["name"], it["hazard"], it["t"], it["m3"], it["handling"])
    res["summary"] = sorted(summary.values(), key=lambda r: (r["hazard"], r["name"]))
    return res


def _oos_rows(ctx: ReportContext, stage: str) -> list[dict]:
    """Строки extra.oos_wastes заданной стадии в виде сводной таблицы отходов."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    out = []
    for x in extra.get("oos_wastes") or []:
        if not isinstance(x, dict) or str(x.get("stage") or "") != stage:
            continue
        if stage == "эксплуатация" and x.get("decision") == "skip":
            continue
        code = "".join(ch for ch in str(x.get("fkko") or "") if ch.isdigit())
        if len(code) != 11:
            continue
        out.append({"fkko": code, "name": str(x.get("name") or ""),
                    "hazard": int(x.get("hazard_class") or (int(code[-1]) if code[-1] in "12345" else 5)),
                    "t": wc._d(x.get("mass_t") or 0), "m3": wc._d(x.get("volume_m3") or 0),
                    "handling": str(x.get("handling") or "")})
    return out


def _construction_only_codes(ctx: ReportContext) -> set[str]:
    build = {r["fkko"] for r in _oos_rows(ctx, "строительство")}
    oper = {r["fkko"] for r in _oos_rows(ctx, "эксплуатация")}
    return build - oper


def operation_wastes(ctx: ReportContext) -> dict:
    """Отходы эксплуатации: расчёты по нормативам + лампы + заведённые отходы."""
    op = _sub(ctx, "operation")
    handling = op.get("waste_handling") or {}
    res = {"norm": wc.by_norm(_lst(op, "wastes_norm")), "lamps": wc.lamps(_lst(op, "lamps")),
           "summary": []}
    summary: dict[str, dict] = {}

    def add(fkko, name, hazard, t, m3, h=""):
        key = fkko or name
        row = summary.setdefault(key, {"name": name, "fkko": fkko, "hazard": hazard,
                                       "t": Decimal(0), "m3": Decimal(0),
                                       "handling": h or handling.get(fkko, "")})
        row["t"] += Decimal(str(t or 0))
        row["m3"] += Decimal(str(m3 or 0))
        row["name"] = row["name"] or name

    for r in res["norm"]:
        if not r["note"]:
            add(r["fkko"], r["name"], r["hazard"], r["t"], r["m3"])
    if res["lamps"]:
        add("48241100525", "Лампы накаливания, утратившие потребительские свойства", 5,
            sum(r["t"] for r in res["lamps"]), sum(r["m3"] for r in res["lamps"]),
            "передача на обезвреживание/утилизацию")
    for it in _oos_rows(ctx, "эксплуатация"):
        if it["fkko"] not in summary:
            add(it["fkko"], it["name"], it["hazard"], it["t"], it["m3"], it["handling"])
    build_only = _construction_only_codes(ctx)
    for r in rows_waste(ctx):
        code = "".join(ch for ch in str(r["fkko"] or "") if ch.isdigit())
        if r["fkko"] in summary or code in summary or code in build_only:
            continue                    # отход стадии строительства — не эксплуатация
        add(r["fkko"], r["name"], r["hazard"], r.get("generated") or 0, 0,
            ", ".join(r.get("operations") or []) +
            (" — " + ", ".join(r.get("receivers") or []) if r.get("receivers") else ""))
    res["summary"] = sorted(summary.values(), key=lambda r: (r["hazard"] or 9, r["name"]))
    return res


def costs(ctx: ReportContext) -> dict:
    """Плата за НВОС (эксплуатация) — строки по веществам/отходам и итоги."""
    try:
        from ecodoc.reports.declaration_nvos.calc import calculate
        r = calculate(ctx)
    except Exception:
        return {}
    if not r.lines:
        return {"excluded": list(r.excluded)} if r.excluded else {}
    # excluded — записи вкладок, не взятые в плату (с причиной): по ним
    # пометки «в табл. 10.1.x не вошло» (ЗП-6 F:docs-F6)
    return {"air": r.total_air, "water": r.total_water, "waste": r.total_waste,
            "total": r.total, "lines": r.lines, "warnings": r.warnings,
            "excluded": list(r.excluded)}


# Х-275: плата за выбросы периода эксплуатации (табл. 10.1.2) у площадки,
# которая отчитывается по стадии «строительство»
OPER_AIR_NEED = "выбросы периода эксплуатации (т/год) — расчёт платы по табл. 10.1.2"
OPER_AIR_NEED_BUILD = (OPER_AIR_NEED + ": у площадки отчётная стадия «строительство», а ИЗАВ "
                       "стадии «эксплуатация» не заведены")
# ИЗАВ эксплуатации есть, а т/год у них нет (только г/с) — не «не заведены»
OPER_AIR_NEED_NO_T = (OPER_AIR_NEED + ": у площадки отчётная стадия «строительство», а у ИЗАВ "
                      "стадии «эксплуатация» не указан валовый выброс, т/год")
# площадка без отчётной стадии «строительство» (действующее предприятие с ИЗАВ
# стройки, «все»), а ИЗАВ эксплуатации нет / у них нет т/год (ЗП-5 П4-3)
OPER_AIR_NEED_NONE = OPER_AIR_NEED + ": ИЗАВ стадии «эксплуатация» не заведены"
OPER_AIR_NEED_NONE_T = OPER_AIR_NEED + ": у ИЗАВ стадии «эксплуатация» не указан валовый выброс, т/год"
# начало пометок о записях ИЗАВ эксплуатации, не взятых в табл. 10.1.2 как есть
# (повтор источника / вещества, 0401-дубль, группа суммации, безномерные…)
OPER_AIR_NOTE = "табл. 10.1.2, ИЗАВ стадии «эксплуатация»"
# ЗП-5 П4-2: плата за выбросы периода строительства (табл. 10.1.1) — по ИЗАВ
# стадии «строительство» (extra.oos.construction.pollutants — только без них)
CONSTR_AIR_NEED = ("расчёт выбросов периода строительства (АТП-Эколог/«Дизель»/«Сварка») — "
                   "табл. 5.1.1.3, расчёт платы по табл. 10.1.1")
CONSTR_AIR_NEED_NO_T = ("выбросы периода строительства (т/год) — расчёт платы по табл. 10.1.1: у "
                        "ИЗАВ стадии «строительство» не указан валовый выброс, т/год")
CONSTR_AIR_NOTE = "табл. 10.1.1, ИЗАВ стадии «строительство»"
# ЗП-6 М5-18: в сводке отчётной стадии одни строки ПНГ (Р2 / Р3)
PNG_ONLY_TEXT = "от стационарных источников (кроме сжигания и рассеивания ПНГ) выбросов нет"
# место ввода без своего поля в окне — словами, без ключа базы (ЗП-9 H-R6:
# пользователь видел «(extra.oos.project)», «(extra.oos.construction.…)»,
# «(extra.emission_sources[].pollutants)»): данные площадки в «Расширенно: все
# поля в формате JSON» вкладки ОБЪЕКТ (те же слова, что у air_inventory, dvos,
# nmu, nvos_application); ключи — только в комментариях и docstring
from ecodoc.core.places import JSON_PLACE  # noqa: E402 — одно место слов окна (core/places)

OOS_DATA = f"данные раздела ООС ({JSON_PLACE})"
# ЗП-6 М5-19: ИЗАВ стройки есть, а т/год у них нет — т/год табл. 5.1.1.3 и
# плата 10.1.1 — по extra.oos.construction.pollutants (данные раздела ООС)
CONSTR_AIR_FROM_OOS = (CONSTR_AIR_NOTE + ": у ИЗАВ стадии «строительство» не указан валовый выброс, "
                       "т/год (табл. 5.1.1.3) и плата (табл. 10.1.1) взяты из данных раздела ООС "
                       "(вещества периода строительства: {codes}; " + JSON_PLACE + ") — сверьте "
                       "с расчётом выбросов")
# ревью ЗП-5 DV № 1: начало пометок о записях вкладки ВЫБРОСЫ (корзины лимит /
# сверх лимита, факел ПНГ, вещества без ИЗАВ), которые при отчётной стадии «» /
# «все» и ИЗАВ стройки идут в табл. 10.1.2 / 10.1.3 вместе с ИЗАВ эксплуатации,
# но в плату взяты не как записаны
OPER_TAB_NOTE = "табл. 10.1.2 / 10.1.3, вкладка ВЫБРОСЫ"
# ИЗАВ стройки есть, а в extra.oos.construction заведены свои источники /
# вещества: таблицы стройки — по ИЗАВ, ручные данные вкладки ООС не
# подставляются — и не молча (gaps)
CONSTR_OOS_UNUSED = ("данные раздела ООС о периоде строительства ({what}) не использованы: таблицы "
                     "стройки 5.1.1.1, 5.1.1.3, 10.1.1 и 11.2.1 построены по {basis} — сверьте с "
                     "ними " + OOS_DATA)
# корзины строк платы (как declaration_nvos.report._BAND_RU): у строк лимита /
# сверх лимита — в наименовании (ЗП-5 docs-3)
_BAND_RU = {"limit": "в пределах лимита", "over": "сверх лимита/норматива"}


def _report_stage(ctx: ReportContext) -> str:
    """Отчётная стадия площадки (sanitize_sources.site_stage); сбой — «»
    (без фильтра стадий: плата по costs, как раньше)."""
    try:
        from ecodoc.core import sanitize_sources as ss
        return ss.site_stage(ctx)
    except Exception:  # noqa: BLE001
        return ""


def _stage_sources(ctx: ReportContext, stage: str, report: str | None = None) -> list[dict]:
    """ИЗАВ extra.emission_sources стадии stage («строительство» /
    «эксплуатация», ss.norm_stage) — ОДИН выбор для таблиц тома 5.1.1.x /
    5.2.x / 10.1.x / 11.2.x (ЗП-5 П4-2, П4-R3). Источник без стадии — стадии,
    по которой площадка отчитывается: при отчётной «строительство» он в
    отчётности стройки (sanitize_sources._in_stage), иначе — эксплуатация
    (действующее предприятие без стадий: все ИЗАВ — эксплуатация, как
    раньше). Раньше таблицы эксплуатации брали все ИЗАВ обеих стадий
    («объект А»: ИЗАВ стройки 65NN «Строительная техника» в 5.2.1 и плане ПЭК
    эксплуатации), а таблицы стройки — только extra.oos.construction."""
    from ecodoc.core import sanitize_sources as ss
    report = _report_stage(ctx) if report is None else report
    dflt = ss.STAGE_BUILD if report == ss.STAGE_BUILD else ss.STAGE_OPER
    return [s for s in ((ctx.extra or {}).get("emission_sources") or [])
            if isinstance(s, dict) and (ss.norm_stage(s.get("stage")) or dflt) == stage]


def _summary_is(ctx: ReportContext, stage: str, report: str | None = None) -> bool:
    """Сводка отчётной стадии (вкладка ВЫБРОСЫ ctx.pollutants, плата costs())
    — это выбросы стадии stage и только они: отчётная стадия и есть stage;
    без фильтра стадий («») и при «все» сводка — все ИЗАВ, и она —
    эксплуатация, только если ИЗАВ стадии «строительство» нет (общий случай:
    котельная, завод — как раньше). Стройка при отчётной стадии не
    «строительство» — всегда по своим ИЗАВ (ЗП-5 П4-3 в: при «все» табл.
    10.1.2 была суммой стадий). «» с ИЗАВ стройки — так же, как «все»: сводка
    без фильтра — сумма стадий, и масса стройки стояла бы и в 10.1.1, и в
    10.1.2; по ИЗАВ эксплуатации с корзинами / ПНГ вкладки (_tab_carry) табл.
    10.1.2 та же, что при ответе «все» на вопрос о стадии, а массы и корзины
    веществ ИЗАВ — те же, что при ответе «эксплуатация» (ревью ЗП-5 DV № 1)."""
    from ecodoc.core import sanitize_sources as ss
    report = _report_stage(ctx) if report is None else report
    if report in (ss.STAGE_BUILD, ss.STAGE_OPER):
        return stage == report
    return stage == ss.STAGE_OPER and not _stage_sources(ctx, ss.STAGE_BUILD, report)


# выбросы записаны у ИЗАВ эксплуатации, а сводки отчётной стадии (вкладка
# ВЫБРОСЫ) нет: табл. 5.2.2 и 10.1.2 строятся по сводке и пусты — это не
# «раздел нечем наполнять» (план ПЭК того же тома печатает вещества ИЗАВ)
IZAV_NO_SUMMARY = ("выбросы есть у источников ({where}), но сводки по веществам нет — табл. 5.2.2 "
                   "и 10.1.2 не заполнены: заполните вкладку ВЫБРОСЫ или пересоберите сводку по "
                   "источникам")


def _izav_no_summary(ctx: ReportContext, report: str | None = None) -> str:
    """Пробел «выбросы есть у источников (ИЗАВ № …), но сводки по веществам
    нет»: таблицы эксплуатации 5.2.2 / 10.1.2 берут сводку отчётной стадии
    (_summary_is), записей выбросов в ней нет, а у ИЗАВ стадии «эксплуатация»
    вещества записаны (extra.emission_sources[].pollutants). Иначе — «».
    Раньше такой том получал пробел «нет ни выбросов, ни сбросов, ни отходов
    — раздел ООС нечем наполнять»."""
    from ecodoc.core import sanitize_sources as ss
    if any(p.medium == Medium.AIR for p in ctx.pollutants):
        return ""
    report = _report_stage(ctx) if report is None else report
    if not _summary_is(ctx, ss.STAGE_OPER, report):
        return ""
    nums = []
    for s in _stage_sources(ctx, ss.STAGE_OPER, report):
        polls = [p for p in (s.get("pollutants") or [])
                 if isinstance(p, dict) and (str(p.get("code") or "").strip()
                                             or str(p.get("name") or "").strip())]
        if polls:
            n = str(s.get("number") or "").strip()
            label = f"ИЗАВ № {n}" if n else f"«{str(s.get('name') or '—').strip()[:30]}»"
            if label not in nums:
                nums.append(label)
    if not nums:
        return ""
    where = ", ".join(nums[:5]) + ("…" if len(nums) > 5 else "")
    return IZAV_NO_SUMMARY.format(where=where)


def _stage_air(ctx: ReportContext, stage: str, report: str | None = None) -> dict:
    """Сводка выбросов ИЗАВ стадии stage (_stage_sources) для таблиц тома
    (табл. 5.x.2 и 10.1.x; Х-275, ЗП-5 П4-2): {'rows': [{code, name, t,
    source}] — вещества с т/год > 0 (к плате), 'subst': [{code, name, t
    (Decimal | None — т/год не записан), g_s (Decimal | None)}] — все вещества
    сводки стадии (табл. 5.x.2), 'notes': [пометки], 'stated': есть ли ИЗАВ
    этой стадии, 'groups': [{code, name, t, g_s, where}] — группы суммации,
    записанные у ИЗАВ как вещество (не пробел: справочно, _air_groups)}.

    Массы — ТЕМ ЖЕ путём, что сводка отчётной стадии (air_inventory.sources /
    substance_totals — по ней платит декларация, declaration_nvos.calc), на
    контексте «отчётная стадия — stage» с одними ИЗАВ этой стадии:
    повторно записанный ИЗАВ сливается в одну строку (ПЛ-214, Х-79), повтор
    вещества у источника берётся один раз (Х-93 п. 2), безномерная запись
    рядом с пронумерованными в сводку не идёт, группа суммации и 0401, равный
    2704 / 2732, — тоже (ревью ЗП-4 DV № 1: раньше сырые записи складывались,
    у стройки масса и плата удваивались — 1,0 т и 219,02 руб. вместо 0,5 т и
    109,51 при отчётной «эксплуатация»). Источник без стадии — стадии, по
    которой площадка отчитывается (_stage_sources). Вкладка ВЫБРОСЫ в массы
    не идёт — она сводка отчётной стадии. Σ т/год и г/с по коду считаются в
    Decimal по записям источников (без потерь float); порядок — по коду, как у
    пересчёта масс (rebuild_air_masses). Что из записей в сводку не взято, —
    пометки notes (не молча)."""
    from ecodoc.core import num, sanitize
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.development import air_inventory as ai
    mine = _stage_sources(ctx, stage, report)
    out: dict = {"rows": [], "subst": [], "notes": [], "stated": bool(mine), "groups": []}
    if not mine:
        return out
    extra = dict(ctx.extra or {})
    extra["emission_sources"] = mine
    extra["site_stage"] = stage
    sub = ReportContext(organization=ctx.organization, objects=list(ctx.objects),
                        period=ctx.period, extra=extra, provenance=ctx.provenance)
    srcs = ai.sources(sub)
    summary = ai.substance_totals(sub)
    info = ai.summary_notes(sub)

    def key(code, name) -> str:         # ключ сводки — как в air_inventory._aggregate
        return sanitize.norm_code(code) or str(code or "") or str(name or "").lower()

    every = {key(r.get("code"), r.get("name")): str(r.get("name") or "").strip() for r in summary}
    names = {key(r.get("code"), r.get("name")): str(r.get("name") or "").strip() for r in summary
             if (r.get("t_year") or 0) > 0}
    ref = _substances()
    acc: dict[str, dict] = {}
    allv: dict[str, dict] = {}
    for s in srcs:
        for p in s["pollutants"]:
            k = key(p["code"], p["name"])
            if k in every:
                v = allv.setdefault(k, {"code": sanitize.norm_code(p["code"]),
                                        "name": every[k] or str(p["name"] or "").strip(),
                                        "t": None, "g_s": None})
                for fld, val in (("t", p["t_year"]), ("g_s", p["g_s"])):
                    d = num.to_decimal(val)
                    if d is not None and d >= 0:
                        v[fld] = (v[fld] or Decimal(0)) + d
            t = num.to_decimal(p["t_year"])
            if k not in names or t is None or t <= 0:
                continue
            row = acc.setdefault(k, {"code": sanitize.norm_code(p["code"]),
                                     "name": names[k] or str(p["name"] or "").strip(),
                                     "t": Decimal(0), "origins": set()})
            row["t"] += t
            row["origins"].add(str(s.get("source") or ""))
    rows = []
    for row in sorted(acc.values(), key=lambda r: (not r["code"], r["code"], r["name"])):
        if not row["name"]:
            row["name"] = str((ref.get(_code(row["code"])) or {}).get("name") or "")
        origins = {o for o in row.pop("origins") if o}
        # Pollutant.source — как у пересчёта масс (sanitize_sources._origin)
        row["source"] = (f"{next(iter(origins))} ({stage}): Σ по источникам"
                         if len(origins) == 1 and ss.is_project_mass(next(iter(origins)))
                         else f"источники выбросов ({stage})")
        rows.append(row)
    out["rows"] = rows
    subst = sorted(allv.values(), key=lambda r: (not r["code"], r["code"], r["name"]))
    for v in subst:
        if not v["name"]:
            v["name"] = str((ref.get(_code(v["code"])) or {}).get("name") or "")
    out["subst"] = subst
    # не молча: что из записей ИЗАВ стадии в табл. 10.1.x не взято как есть
    notes = list(ai.duplicate_gaps(sub))
    if info.get("dropped"):
        notes.append("0401 «углеводороды» ("
                     + ", ".join(ai.fmt_ru(d.get("t_year")) for d in info["dropped"])
                     + " т) совпадает с " + "/".join(sorted({d.get("twin") or "2732"
                                                              for d in info["dropped"]}))
                     + " той же массы — сумма составляющих распечатки АТП, в плату не включён")
    # группа суммации у ИЗАВ стадии — не пробел (М7-47): в сводку и плату не
    # идёт (её масса учтена кодами веществ группы), под табл. 5.x.2 —
    # справочно (_air_groups), в черновике — справка (refs), в gaps() — нет
    # (раньше «требуется: … группа суммации записана как вещество» уводил
    # раздел в черновик, хотя расчёт декларации её причиной черновика не считает)
    groups = [g for g in info.get("groups") or [] if str(g.get("where", "")).startswith("ИЗАВ")]
    out["groups"] = [{"code": sanitize.norm_code(g.get("code")) or str(g.get("code") or ""),
                      "name": str(g.get("name") or "").strip(), "t": g.get("t_year"),
                      "g_s": g.get("g_s"), "where": str(g.get("where") or "")} for g in groups]
    neg = [n for n in info.get("negative") or [] if str(n.get("where", "")).startswith("ИЗАВ")]
    if neg:
        # место ввода словами (H-R6), ключ базы — extra.emission_sources[].pollutants
        notes.append("отрицательная масса выброса ("
                     + "; ".join(f"{n['code'] or n['name'] or '—'} — {n['where']}" for n in neg)
                     + ") в плату не взята; исправьте значение в веществах источника (записи "
                       "источников выбросов в данных площадки, " + JSON_PLACE + ")")
    try:
        loose = ss.masses_outside_report(sub, stage)
    except Exception:  # noqa: BLE001
        loose = []
    if loose:
        notes.append("т/год источников без номера ИЗАВ ("
                     + ", ".join(f"«{str(s.get('name') or '—')[:30]}»" for s in loose[:5])
                     + ("…" if len(loose) > 5 else "")
                     + ") в плату не включены: рядом есть пронумерованные ИЗАВ — проставьте номер "
                       "(0001…, 6001…) или удалите запись, если это участок расчёта внутри ИЗАВ")
    prefix = CONSTR_AIR_NOTE if stage == ss.STAGE_BUILD else OPER_AIR_NOTE
    out["notes"] = [f"{prefix}: {n}" for n in notes]
    return out


def _oper_air(ctx: ReportContext) -> dict:
    """Сводка выбросов ИЗАВ стадии «эксплуатация» (Х-275) — _stage_air."""
    from ecodoc.core import sanitize_sources as ss
    return _stage_air(ctx, ss.STAGE_OPER)


def oper_air_masses(ctx: ReportContext) -> list[dict]:
    """Вещества ИЗАВ стадии «эксплуатация» — Σ т/год по коду (Х-275):
    [{code, name, t (Decimal), source}] по порядку кодов. Правила — те же,
    что у сводки отчётной стадии (см. _stage_air): повтор ИЗАВ / вещества не
    удваивает массу, источник без стадии — эксплуатация, только если
    площадка отчитывается не по стадии «строительство», масса ≤ 0 и
    нечисловая — пропуск."""
    return _oper_air(ctx)["rows"]


def _pay_rate(ln) -> Decimal:
    """Ставка за 1 т С КОЭФФИЦИЕНТАМИ строки платы: ставка × Кинд × Кполосы ×
    Кдоп (территория / Кст) — так, чтобы масса × ставка = сумма (до
    округления суммы до копеек). Раньше графа «Ставка» печатала базовую ставку
    (138,8 за 2024), а «Сумма» — с коэффициентами (183,22): сверить таблицу
    было нельзя (ЗП-5 П4-R2, docs-3: 0,3 т × 209,59 → 1642,66)."""
    return ln.rate * ln.k_ind * ln.k_band * ln.k_extra


def _pay_rows(lines: list, codes: list, draft: bool, waste: bool = False,
              hazard=None, out: bool = False) -> list[list]:
    """Строки табл. 10.1.x (воздух) / 10.2.1 (waste=True; hazard(code) —
    класс опасности): графа ставки — ставка с коэффициентами (_pay_rate);
    ставки нет (rate 0 — вещество без ставки, ст. 16.3 ФЗ-7) — «—» в
    чистовике, «[нет ставки]» только в черновике (ЗП-5 П4-3 б, docs-5:
    раньше «0» в 10.1.2 и «[нет ставки]» в чистовике 10.1.1); строки лимита /
    сверх лимита — с корзиной в наименовании (docs-3). out — год вне
    справочника ставок (М8-24): плата не рассчитана — в графе суммы «—», а
    не «0»."""
    rows = []
    for i, (ln, code) in enumerate(zip(lines, codes), start=1):
        rate = (_num(_pay_rate(ln)) if ln.rate else ("[нет ставки]" if draft else "—"))
        amount = "—" if out and not ln.rate else _num(ln.amount)
        name = ln.name + (f" ({_BAND_RU[ln.band]})" if ln.band in _BAND_RU else "")
        if waste:
            rows.append([i, name, _fkko(code), hazard(code) if hazard else "", _num(ln.mass),
                         rate, amount])
        else:
            rows.append([i, code, name, "т", _num(ln.mass), rate, amount])
    return rows


# ставки платы до 2025 года — ставки 2018 года ПП РФ № 913 × коэффициент
# индексации года (data/rates_nvos.json: «ставки ПП РФ № 913 (2018) ×
# коэффициент индексации»; реквизиты — как в разделах ООС проектов:
# «Постановлением Правительства РФ от 13.09.2016 №913 … «О ставках платы за
# негативное воздействие на окружающую среду и дополнительных коэффициентах»)
RATES_2018 = ("постановление Правительства РФ от 13.09.2016 № 913 «О ставках платы за негативное "
              "воздействие на окружающую среду и дополнительных коэффициентах» (ставки 2018 года)")
# дополнительный коэффициент 2025 года (data/rates_nvos.json _source_2025.extra)
PP_1034 = "постановление Правительства РФ от 10.07.2025 № 1034"
# ставки вещества за год в справочнике программы нет, а вещества нет и в
# перечне «ставка не установлена» (PayLine.no_rate = «not_in_table»): тот же
# нейтральный текст, что у расчёта декларации (calc.no_rate_text — М6-29: ООС
# и декларация одной базы не расходятся), без утверждений о норме
NO_RATE_CHECK = "; проверьте код и наименование вещества или обновите справочник ставок"


def _no_rate_text(year) -> str:
    """Текст «ставки за год в справочнике программы нет» — из расчёта
    декларации (calc.no_rate_text), одно место."""
    from ecodoc.reports.declaration_nvos.calc import no_rate_text
    return no_rate_text(year)


def _rates_scheme(ctx: ReportContext | None) -> dict:
    """Схема ставок отчётного года — ТА ЖЕ, что у расчёта
    (declaration_nvos.calc: year_scheme и rate_tables, по ctx.period.year):
    'direct' — ставки года заданы актом напрямую (rates_nvos['rates_by_year']:
    2025 — распоряжение № 1852-р, 2026–2030 — № 2409-р), к ним — только
    дополнительный коэффициент года; иначе (2018–2024, год не указан) —
    ставки 2018 года ПП № 913 × коэффициент индексации ('extra' — к нему ещё
    дополнительный коэффициент года); 'out' — год вне справочника (раньше
    2018, позже последнего года ставок): ставки не применяются, 'out_text' —
    причина, как у декларации (calc.year_out_text); 'unrated' — коды, по
    которым ставка не установлена (rates_nvos['unrated'] без служебных
    ключей); 'k' — коэффициент к ставкам по справочнику (только когда строк
    платы нет); 'air_key' / 'payer' — раздел ставок за выбросы по признаку
    плательщика (calc.rate_tables: КФХ — раздел IV № 2887-р); 'day' — дата
    тома (doc_day): по ней редакция распоряжения о ставках в абзаце о плате
    и списке литературы (oos_structure.rates_act_on; docs-3, М8-29)."""
    try:
        from ecodoc.core.refdata import rates_nvos
        rates = rates_nvos()
    except Exception:  # noqa: BLE001
        rates = {}
    year = getattr(getattr(ctx, "period", None), "year", None) if ctx is not None else None
    try:
        from ecodoc.reports.declaration_nvos import calc
        kind = calc.year_scheme(year, rates)
    except Exception:  # noqa: BLE001
        calc, kind = None, ("direct" if year and (rates.get("rates_by_year") or {}).get(str(year))
                            else "indexed" if year else "none")
    direct, out = kind == "direct", kind == "out"
    extra_y = (rates.get("indexation_extra_by_year") or {}).get(str(year)) if year else None
    if out:
        k, extra_y = 1, None
    elif direct:
        k = extra_y or 1
    else:
        by_year = rates.get("indexation_by_year") or {}
        k = (by_year.get(str(year)) if year else None) or rates.get("indexation") or 1
        k = Decimal(str(k)) * Decimal(str(extra_y or 1))
    unrated = {str(c) for c in (rates.get("unrated") or {})
               if not str(c).startswith("_") and str(c) != "default"}
    tables = {}
    if calc is not None and ctx is not None:
        try:
            tables = calc.rate_tables(ctx, rates)
        except Exception:  # noqa: BLE001
            tables = {}
    out_text = ""
    if out and calc is not None:
        try:
            out_text = calc.year_out_text(year, rates)
        except Exception:  # noqa: BLE001
            out_text = f"ставок платы на {year} год в справочнике программы нет"
    return {"year": year, "direct": direct, "extra": bool(extra_y) and not direct,
            "k": Decimal(str(k)), "unrated": unrated, "scheme": kind, "out": out,
            "out_text": out_text, "air_key": tables.get("air_key") or "air",
            "payer": tables.get("payer") or "", "day": doc_day(ctx)}


def _k_values(lines: list) -> list:
    """Коэффициенты к ставкам (PayLine.k_ind ≠ 1, строки со ставкой) — как
    применены в расчёте, без повторов."""
    return sorted({ln.k_ind for ln in lines if ln.rate and ln.k_ind != 1})


def _sections(scheme: dict, lines: list) -> list[str]:
    """Разделы ставок № 2409-р (ред. № 2887-р), по которым считались строки
    платы, кроме общих I и II (PayLine.rate_table: air_kfh — раздел IV …);
    строк со ставкой нет — раздел схемы по признаку плательщика."""
    try:
        from ecodoc.reports.declaration_nvos.calc import section_label
    except Exception:  # noqa: BLE001
        return []
    general = ("", "air", "water")
    keys = [ln.rate_table for ln in lines
            if ln.rate and str(getattr(ln, "rate_table", "") or "") not in general]
    if not any(ln.rate for ln in lines) and scheme.get("air_key") not in general:
        keys = [scheme["air_key"]]
    return [section_label(k) for k in dict.fromkeys(keys)]


def _rates_text(scheme: dict, lines: list) -> str:
    """По каким ставкам рассчитана плата (абзац раздела 10; акт — в
    именительном падеже, как в списке литературы) — по году так же, как
    расчёт (_rates_scheme), коэффициент — из строк платы (PayLine.k_ind),
    чтобы абзац не расходился с графой ставки (ЗП-6 SRC-2: за 2024 абзац
    называл ставки 2025 года × 1,045, а графа — 138,8 × 1,32); строк нет —
    коэффициент по справочнику ставок программы. Раздел ставок плательщика
    (КФХ — раздел IV, организация водоотведения — VI / VII) назван после
    акта. Год вне справочника — «» (ставки не применялись). Акт о ставках —
    тот же, что в списке литературы (_rate_acts): 2026+ — в редакции на
    дату тома (rates_act_on(scheme['day'])), 2025 — rates2025_act()."""
    if scheme.get("out"):
        return ""
    if any(ln.rate for ln in lines):
        ks = _k_values(lines)           # как применены (ТКО и позиции ПП № 492 — без доп. коэфф.)
    else:
        ks = [scheme["k"]] if scheme["k"] != 1 else []
    kt = " / ".join(_num(k) for k in ks)
    year = scheme["year"]
    if scheme["direct"]:
        sections = _sections(scheme, lines)
        if year >= 2026:
            # М9-62: редакция — вступившая в силу на дату тома, а раздел более
            # поздней редакции (КФХ — раздел IV) — с той редакцией, что его ввела
            act = rates_act_on(scheme.get("day"), sections=sections)
        elif year == 2025:
            act = rates2025_act()
        else:
            act = f"ставки платы на {year} год"
        if sections:
            act += ", " + "; ".join(sections)
        if not kt:
            return act
        return act + f" с дополнительным коэффициентом {kt}" + (f" ({PP_1034})" if year == 2025 else "")
    text = RATES_2018
    if kt:
        text += f" с коэффициентом индексации {kt}"
        if scheme["extra"]:
            text += " (с учётом дополнительного коэффициента года)"
    return text


# акт в именительном падеже → творительный («по ставкам, утверждённым
# распоряжением …»): в абзаце о плате — творительный, в списке литературы —
# именительный (как в NPA)
_INSTRUMENTAL = (("распоряжение ", "распоряжением "), ("постановление ", "постановлением "))


def _rates_sentence(scheme: dict, lines: list) -> str:
    """Первая фраза абзаца о плате раздела 10: «Размер платы … рассчитан по
    ставкам, утверждённым распоряжением …» (падеж согласован; раньше «по
    ставкам распоряжение …»). Год вне справочника ставок — плата не
    рассчитана, без акта (ставки не применялись; причина — в gaps и
    черновике, как у декларации)."""
    head = "Размер платы за выбросы загрязняющих веществ и размещение отходов"
    if scheme.get("out"):
        return (f"{head} не рассчитан: ставок платы на {scheme['year']} год в справочнике "
                f"программы нет.")
    text = _rates_text(scheme, lines)
    for nom, ins in _INSTRUMENTAL:
        if text.startswith(nom):
            return f"{head} рассчитан по ставкам, утверждённым {ins}{text[len(nom):]}."
    return f"{head} рассчитан по ставкам: {text}."


def _rate_lines(ctx: ReportContext, pay: dict | None = None, build: dict | None = None,
                oper: dict | None = None) -> list:
    """Строки платы, по которым абзац раздела 10 (_rates_sentence) называет
    акт и разделы ставок: Р1 и ПНГ табл. 10.1.1 / 10.1.2 (stage_air_pay) и
    строки отходов (costs). Одно место для абзаца, списка литературы
    (_rate_acts) и пробела о редакции (rates_edition_gap) — ревью ЗП-10 OS:
    у КФХ с одними отходами список литературы и пробел брали раздел IV по
    признаку плательщика, а абзац — без раздела (разные редакции в одном
    томе и ложный пробел). ctx — уже с годом тома (_with_doc_year)."""
    from ecodoc.core import sanitize_sources as ss
    pay = costs(ctx) if pay is None else pay
    build = stage_air_pay(ctx, ss.STAGE_BUILD, pay) if build is None else build
    oper = stage_air_pay(ctx, ss.STAGE_OPER, pay) if oper is None else oper
    return (build["lines"] + oper["lines"] + build["png"] + oper["png"]
            + [ln for ln in (pay.get("lines") or []) if ln.medium == "waste"])


def _edition_matters(scheme: dict) -> bool:
    """Редакция распоряжения о ставках зависит от разделов строк платы
    (прямые ставки 2026+): только тогда нужны строки платы (_rate_lines)."""
    return bool(scheme.get("direct")) and not scheme.get("out") and (scheme.get("year") or 0) >= 2026


def _rate_acts(scheme: dict, lines: list | None = None) -> list[str]:
    """Акты о ставках для «Списка литературы» — те же, что называет абзац
    раздела 10 (_rates_text) и применяет расчёт (_rates_scheme): прямые
    ставки 2026+ — распоряжение № 2409-р в редакции на дату тома
    (oos_structure.rates_act_on(scheme['day']) — реквизиты и редакции из
    справочника ставок программы, data/rates_nvos.json _source_2026; docs-3,
    М8-29: раньше «ред. от 13.10.2026» литералом и в томе, датированном
    раньше этой редакции); 2025 — распоряжение № 1852-р (rates2025_act: из
    _source_2025.act в виде соседних пунктов — «распоряжение Правительства РФ
    …», М7-46: раньше «Распоряжение Правительства Российской Федерации …»
    как в справочнике) и ПП № 1034 (доп. коэффициент); год не указан и до
    2024 — ПП № 913 (ставки 2018 года). Акт о коэффициенте индексации года
    не называется: реквизитов таких актов в справочнике программы нет
    (indexation_by_year — только числа). Прямые ставки иного года (акта в
    справочнике нет) — прежний пункт. Редакция 2026+ — по разделам тех же
    строк платы, что у абзаца (lines — _rate_lines; ревью ЗП-10 OS: раньше
    по признаку плательщика, и у КФХ с одними отходами список называл «ред.
    от 13.10.2026», а абзац — «ред. от 26.12.2025»); lines не переданы — как
    у абзаца без строк платы (раздел схемы плательщика)."""
    year = scheme.get("year")
    if scheme.get("out"):
        return []                       # год вне справочника — ставки не применялись
    if scheme.get("direct") and year == 2025:
        return [rates2025_act(), PP_1034]
    if scheme.get("direct"):
        return [rates_act_on(scheme.get("day"), sections=_sections(scheme, lines or []))]
    return [RATES_2018.replace(" (ставки 2018 года)", "")]


def _ctx_rate_lines(ctx: ReportContext | None, scheme: dict, lines: list | None) -> list | None:
    """Строки платы для выбора редакции: переданные, иначе — _rate_lines(ctx),
    но только когда редакция от них зависит (_edition_matters)."""
    if lines is not None or ctx is None or not _edition_matters(scheme):
        return lines
    try:
        return _rate_lines(ctx)
    except Exception:  # noqa: BLE001 — нет строк — как у абзаца без строк платы
        return None


def rates_edition_gap(ctx: ReportContext, lines: list | None = None) -> str:
    """М9-62: дата тома раньше вступления в силу редакции распоряжения о
    ставках, по которой рассчитана плата (разделы строк платы абзаца —
    lines / _rate_lines: КФХ с выбросами — раздел IV № 2887-р), — пробел
    gaps() и пометка черновика (не молча; том с ним — черновик). Иначе —
    «»."""
    ctx = _with_doc_year(ctx)
    scheme = _rates_scheme(ctx)
    if not _edition_matters(scheme):
        return ""
    from ecodoc.development.oos_structure import rates_edition_on
    sections = _sections(scheme, _ctx_rate_lines(ctx, scheme, lines) or [])
    info = rates_edition_on(scheme["day"], sections=sections)
    ed = info["edition"]
    if not (info["late"] and ed):
        return ""
    named = "; ".join(sections) if sections else "разделы ставок"
    return (f"дата тома раньше вступления в силу редакции, по которой рассчитана плата: "
            f"{named} — в ред. от {ed['signed']:%d.%m.%Y}"
            + (f" (№ {ed['number']})" if ed["number"] else "")
            + f", действует с {ed['in_force']:%d.%m.%Y}, а дата тома {scheme['day']:%d.%m.%Y} — "
            f"проверьте дату тома или признак плательщика")


def rates_late_gap(ctx: ReportContext, lines: list | None = None) -> str:
    """М9-63: акт схемы ставок (список литературы, абзац о плате) принят позже
    даты тома — акт остаётся (по нему посчитана плата), а пробел gaps() и
    пометка черновика называют его. Иначе — «». lines — строки платы абзаца
    (_rate_lines), как у _rate_acts."""
    from ecodoc.development.oos_structure import references_late
    ctx = _with_doc_year(ctx)
    day = doc_day(ctx)
    scheme = _rates_scheme(ctx)
    late = references_late(day, rates_acts=_rate_acts(scheme, _ctx_rate_lines(ctx, scheme, lines)))
    if not late:
        return ""
    names = [a.split(" «")[0].split(" (")[0].rstrip(".") for a in late]
    return (f"плата рассчитана по акту, принятому позже даты тома ({day:%d.%m.%Y}): "
            + "; ".join(dict.fromkeys(names)) + " — проверьте дату тома или год расчёта")


def _references(ctx: ReportContext | None, lines: list | None = None) -> list[str]:
    """«Список литературы» тома (GEN6-1): REFERENCES на дату тома
    (oos_structure.references_on(doc_day): критерии категорий, паспортизация,
    учёт отходов — акт, действовавший на дату), в котором пункт об акте о
    ставках (NPA['rates2026']) заменён актами схемы ставок года
    (_rate_acts(_rates_scheme(ctx))) — как в абзаце раздела 10 и в расчёте.
    Раньше список всегда называл № 2409-р, а абзац за 2024 / без года — ПП
    № 913, за 2025 — № 1852-р и ПП № 1034. Акты, принятые позже даты тома,
    не печатаются, редакции позже неё сняты (references_on; DOCS7-6; что не
    напечатано — справкой черновика, references_dropped). Редакция акта о
    ставках — по строкам платы абзаца (lines / _rate_lines; ревью ЗП-10 OS)."""
    scheme = _rates_scheme(ctx)
    return references_on(doc_day(ctx), rates_acts=_rate_acts(scheme, _ctx_rate_lines(ctx, scheme, lines)))


def _no_rate(lines: list, codes: list, scheme: dict | None = None) -> list[tuple]:
    """Строки без ставки (rate 0): [(строка, код, ставка не установлена)].
    «Не установлена» (ст. 16.3 ФЗ-7) — по признаку расчёта декларации
    PayLine.no_rate == «unrated» (код из перечня rates_nvos['unrated'], которого
    нет ни в одной таблице ставок; М6-29: ООС не решает это сама — раньше по
    своему перечню 0410 «Метан» за 2024 шёл как «не установлена», а расчёт брал
    ставку ПП № 913); прочее — ставки нет в справочнике программы за год (ЗП-6
    F:docs-F7). Строка без признака (старый расчёт) — по перечню схемы."""
    scheme = scheme or _rates_scheme(None)
    out = []
    for ln, code in zip(lines, codes):
        if ln.rate:
            continue
        why = str(getattr(ln, "no_rate", "") or "")
        if why:
            law = why == "unrated"
        else:
            keys = {str(x or "").strip() for x in (code, ln.code, getattr(ln, "record_code", ""))}
            law = bool(keys & scheme["unrated"])
        out.append((ln, code, law))
    return out


def _pay_notes(doc, lines: list, codes: list, draft: bool, waste: bool = False,
               scheme: dict | None = None) -> None:
    """Пояснения под таблицей платы: какие коэффициенты вошли в графу ставки
    (только если они есть) и почему у вещества прочерк в графе ставки. В
    черновике — и пометка у каждой такой строки (docs-5).

    Коэффициент к ставкам назван так же, как в расчёте и декларации (ЗП-6
    GEN-3; scheme — _rates_scheme): прямые ставки года (2025: распоряжение №
    1852-р) — «дополнительного коэффициента к ставкам года (1,045)», а не
    «индексации» (декларация той же базы: «индексация к ставкам 2018 года
    не применяется»); ставки 2018 года — «индексации ставок». Прочерк:
    «ставка не установлена (ст. 16.3 ФЗ-7)» — только у веществ перечня
    rates_nvos['unrated'], у прочих — ставка в справочнике программы за год
    не найдена (F:docs-F7: за 2024 том утверждал это про 1317 Ацетальдегид,
    ставка которого в ПП № 913 есть)."""
    scheme = scheme or _rates_scheme(None)
    kinds = []
    ks = _k_values(lines)
    if ks:
        kt = ", ".join(_num(k) for k in ks)
        if scheme["direct"]:
            kinds.append(f"дополнительного коэффициента к ставкам {scheme['year']} года ({kt})")
        elif scheme["extra"]:
            kinds.append(f"индексации ставок с дополнительным коэффициентом ({kt})")
        else:
            kinds.append(f"индексации ставок ({kt})")
    if any(ln.rate and ln.k_band != 1 for ln in lines):
        kinds.append("за размещение сверх лимита" if waste else
                     "за выброс в пределах лимита / сверх лимита")
    if any(ln.rate and ln.k_extra != 1 for ln in lines):
        kinds.append("стимулирующего (Кст)" if waste else "территории (Кот)")
    if kinds:
        doc.p("Ставка платы за 1 тонну приведена с учётом коэффициентов: " + ", ".join(kinds)
              + "; сумма платы = количество × ставка (с округлением до копеек).", italic=True)
    unrated = _no_rate(lines, codes, scheme)
    if not unrated:
        return
    no_rate = _no_rate_text(scheme["year"])
    if draft:
        if scheme.get("out"):
            return            # год вне справочника — одной пометкой у абзаца раздела 10
        for ln, code, law in unrated:
            label = _fkko(code) if waste else (code or ln.name)
            doc.need(f"{label}: " + ((ln.warning or "ставка платы не установлена — плата не начислена")
                                     if law else no_rate + NO_RATE_CHECK))
        return
    if waste:
        return            # отход без ставки: прочерк в графе, причина — в gaps() / черновике
    names, missing = [], []
    for ln, code, law in unrated:
        label = code or ln.name
        bucket = names if law else missing
        if label not in bucket:
            bucket.append(label)
    law = NPA["fz7"].replace("Федеральный закон", "Федерального закона", 1)
    if names:
        doc.p("Прочерк в графе ставки: ставка платы по веществу не установлена, плата не начисляется "
              f"(ст. 16.3 {law}) — " + ", ".join(names) + ".", italic=True)
    if missing:
        doc.p("Прочерк в графе ставки: " + no_rate + " — " + ", ".join(missing) + ".", italic=True)


def _no_rate_gaps(ctx: ReportContext, tables: list) -> list[str]:
    """Строки gaps() о веществах с нулевой ставкой не из перечня «ставка не
    установлена» (F:docs-F7): tables — [(«табл. 10.1.x», lines, codes)]. Текст
    — тот же, что у расчёта декларации (calc.no_rate_text и ЧЕРНОВИК_
    декларации: «проверьте код и наименование вещества или обновите
    справочник ставок»). Год вне справочника ставок — одна строка с причиной
    декларации (calc.year_out_text), а не по строке на вещество."""
    scheme = _rates_scheme(ctx)
    if scheme.get("out"):
        return ["раздел 10: плата не рассчитана — " + scheme["out_text"]]
    no_rate = _no_rate_text(scheme["year"])
    out = []
    for tab, lines, codes in tables:
        for ln, code, law in _no_rate(lines, codes, scheme):
            if law:
                continue
            text = f"{tab}: {code or '—'} {ln.name} — " + no_rate + NO_RATE_CHECK
            if text not in out:
                out.append(text)
    return out


def _site_kot(ctx: ReportContext):
    """Коэффициент территории площадки по вкладке ВЫБРОСЫ: у всех записей
    воздуха (без факела ПНГ) он задан и один — он; иначе None (по умолчанию)."""
    from ecodoc.core import num
    vals = set()
    for p in ctx.pollutants:
        if p.medium == Medium.AIR and not getattr(p, "is_flare", False):
            vals.add(None if p.k_ot in (None, "") else num.to_decimal(p.k_ot))
    return next(iter(vals)) if len(vals) == 1 else None


def _line_codes(lines: list, records) -> list[str]:
    """Графа «код» табл. 10.1.x: PayLine.code — ключ ставки
    (declaration_nvos.calc._pay_item: key or code), у позиции ставок без кода
    — служебный «имя:…» (ревью ЗП-4 DV № 2, «объект Б»: «имя:ацетальдегид»
    вместо 1317 в чистовике). Такой ключ — не код: печатается код записи с тем
    же наименованием (records: [(код, наименование)]), у записи кода нет —
    пусто. Обёртка над declaration_nvos.calc.display_codes (одно правило с
    XML декларации, ЗП-5 П4-1: код строки PayLine.record_code, отвергнутый
    расчётом код не печатается)."""
    from ecodoc.reports.declaration_nvos.calc import display_codes
    return display_codes(lines, records)


def _air_key(code, name) -> str:
    """Ключ вещества — как у сводки (air_inventory._aggregate, _stage_air):
    код, без кода — наименование."""
    from ecodoc.core import sanitize
    return sanitize.norm_code(code) or str(code or "") or str(name or "").strip().lower()


def _pmass(p) -> Decimal:
    """Масса записи вкладки ВЫБРОСЫ: норматив + лимит + сверх лимита."""
    from ecodoc.core import num
    return sum((num.to_decimal(getattr(p, a, None)) or Decimal(0)
                for a in ("mass_norm", "mass_limit", "mass_over")), Decimal(0))


def _tab_carry(ctx: ReportContext, report: str | None = None) -> dict:
    """Записи вкладки ВЫБРОСЫ, которые идут в табл. 10.1.2 / 10.1.3 / 5.2.2
    вместе с ИЗАВ стадии «эксплуатация», когда сводка отчётной стадии — не
    эксплуатация, а отчётная стадия — не «строительство» («» — стадия не
    определена, «все»; у площадки есть ИЗАВ стройки). Вкладка такой площадки
    — сводка всех стадий (так её платит декларация), и то, чего у ИЗАВ нет, —
    данные эксплуатации: источник без стадии при такой отчётной стадии — тоже
    эксплуатация (_stage_sources). Ревью ЗП-5 DV № 1: раньше ветка ИЗАВ брала
    одни т/год источников — корзины лимит / сверх лимита из разрешения и
    строки ПНГ (факел) выпадали из тома без следа (завод «реконструкция?»:
    0301 лимит 0,3 т — 1642,66 руб., факел 0410 — 511,26 руб.).

    → {'records': [Pollutant] — в расчёт платы (_calc_rows): вещество ИЗАВ
    эксплуатации с т/год (корзины лимит / сверх — из записи, норматив —
    остаток массы ИЗАВ, правило декларации), факел ПНГ (как записан),
    вещество, которого нет у ИЗАВ стройки (у ИЗАВ эксплуатации его тоже нет
    или нет его т/год — масса записи); 'rows': [Pollutant] — из них строки
    табл. 5.2.2 сверх веществ ИЗАВ эксплуатации (факел, вещество без ИЗАВ);
    'left': [Pollutant] — записи с корзинами лимит / сверх у вещества одних
    ИЗАВ стройки: табл. 10.1.1 — по т/год ИЗАВ стройки без корзин, в 10.1.2
    им не место — пометка}. Отчётная стадия «строительство» (вкладка —
    сводка стройки) и сводка-эксплуатация (_summary_is) — пусто."""
    from ecodoc.core import num, sanitize
    from ecodoc.core import sanitize_sources as ss
    out: dict = {"records": [], "rows": [], "left": []}
    report = _report_stage(ctx) if report is None else report
    if report == ss.STAGE_BUILD or _summary_is(ctx, ss.STAGE_OPER, report):
        return out
    oinfo = _stage_air(ctx, ss.STAGE_OPER, report)
    oper_t = {_air_key(x["code"], x["name"]) for x in oinfo["rows"]}
    oper_all = {_air_key(x["code"], x["name"]) for x in oinfo["subst"]}
    build_all = {_air_key(x["code"], x["name"])
                 for x in _stage_air(ctx, ss.STAGE_BUILD, report)["subst"]}
    for p in ctx.pollutants:
        if p.medium != Medium.AIR:
            continue
        k = _air_key(p.code, p.name)
        if not k:
            continue
        if getattr(p, "is_flare", False) or k in oper_t or k not in build_all:
            out["records"].append(p)
            if k not in oper_all and not sanitize.is_sum_group(p.code) and _pmass(p) > 0:
                out["rows"].append(p)
        elif any((num.to_decimal(getattr(p, a, None)) or 0) > 0 for a in ("mass_limit", "mass_over")):
            out["left"].append(p)
    return out


def _oos_construction_rows(ctx: ReportContext) -> list[dict]:
    """Вещества extra.oos.construction.pollutants с т/год > 0 в виде строк
    сводки стадии ({code, name, t, source}) — для табл. 10.1.1, только когда
    ИЗАВ стадии «строительство» с т/год нет (ЗП-5 П4-2)."""
    from ecodoc.core import num, sanitize
    from ecodoc.core import sanitize_sources as ss
    acc: dict[str, dict] = {}
    for p in _lst(_sub(ctx, "construction"), "pollutants"):
        t = num.to_decimal(p.get("t_year"))
        code = sanitize.norm_code(p.get("code"))
        name = str(p.get("name") or "").strip()
        if t is None or t <= 0 or not (code or name) or sanitize.is_sum_group(code):
            continue
        row = acc.setdefault(code or name.lower(), {
            "code": code, "name": name, "t": Decimal(0),
            "source": f"ООС ({ss.STAGE_BUILD}): табл. 5.1.1.3"})
        row["t"] += t
        row["name"] = row["name"] or name
    ref = _substances()
    for row in acc.values():
        if not row["name"]:
            row["name"] = str((ref.get(_code(row["code"])) or {}).get("name") or "")
    return sorted(acc.values(), key=lambda r: (not r["code"], r["code"], r["name"]))


def _calc_rows(ctx: ReportContext, rows: list[dict], carry: list | None = None,
               sources: list | None = None):
    """Плата по строкам сводки стадии ({code, name, t, source}) — тем же
    расчётом декларации (declaration_nvos.calc.calculate: ставка года,
    индексация и доп. коэффициент года — 1,32 за 2024, 1,045 за 2025), что
    при отчётной стадии; коэффициент территории — как у записи вкладки
    ВЫБРОСЫ с тем же кодом, а у вещества, которого во вкладке нет, — общий
    Кот площадки (один у всех записей вкладки), иначе по умолчанию.

    carry — записи вкладки ВЫБРОСЫ (_tab_carry['records']) с ИЗАВ стадии
    sources: в подконтекст они идут как есть, вместо строки сводки того же
    вещества, а массы веществ ИЗАВ сводка подконтекста считает по sources —
    и расчёт декларации сам сводит корзины (_air_items: лимит / сверх — из
    записи, норматив = масса ИЗАВ − факел − лимит − сверх; факел ПНГ — Р2 /
    Р3; вещество без ИЗАВ — по записи), ОДНИМ правилом с декларацией (ревью
    ЗП-5 DV № 1). → (PaymentResult, индексы записей carry в подконтексте)."""
    import copy

    from ecodoc.core import sanitize
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.core.models import Pollutant
    from ecodoc.reports.declaration_nvos.calc import calculate
    kot = {}
    for p in ctx.pollutants:
        if p.medium == Medium.AIR and p.k_ot not in (None, "") and not getattr(p, "is_flare", False):
            kot.setdefault(ss.norm_code(p.code) or "", p.k_ot)
    site_kot = _site_kot(ctx)
    from ecodoc.reports.declaration_nvos import calc as _calc
    sub = ReportContext(organization=ctx.organization, period=ctx.period)
    # признак плательщика (раздел ставок № 2887-р: КФХ — раздел IV) — как у
    # расчёта по всей базе (costs): раньше подконтекст его терял, и табл.
    # 10.1.1 КФХ за 2030 шла по общей ставке 1965,9 при 256,2 в 10.1.2
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    sub.extra = {k: extra[k] for k in (_calc.PAYER_KIND_KEY, _calc.PPEE_KEY,
                                       _calc.VO_WASTEWATER_KEY) if k in extra}
    items, have = [], set()
    for p in carry or []:
        items.append((p, True))
        if not getattr(p, "is_flare", False):
            have.add(_air_key(p.code, p.name))
    if carry:
        # ИЗАВ стадии — массы сводки подконтекста; «все» — без фильтра стадий
        # (источники уже одной стадии) и без «вещества нет у ИЗАВ отчётной
        # стадии» для записей вкладки без ИЗАВ (их так же платит декларация)
        sub.extra.update({"emission_sources": list(sources or []), "site_stage": "все"})
    for r in rows:
        if _air_key(r["code"], r["name"]) in have:
            continue                    # вещество идёт записью вкладки (корзины)
        items.append((Pollutant(name=r["name"], code=r["code"], medium=Medium.AIR,
                                mass_norm=r["t"],
                                k_ot=kot.get(r["code"], site_kot) if r["code"] else site_kot,
                                source=r["source"]), False))
    # порядок строк — по коду (как у сводки), записи одного кода — как в базе
    order = sorted(range(len(items)), key=lambda i: (
        not sanitize.norm_code(items[i][0].code), sanitize.norm_code(items[i][0].code),
        str(items[i][0].name or "").lower(), i))
    carried = set()
    for i in order:
        p, tab = items[i]
        if tab:
            carried.add(len(sub.pollutants))
            p = copy.copy(p)
        sub.pollutants.append(p)
    return calculate(sub), carried


def stage_air_pay(ctx: ReportContext, stage: str, pay: dict | None = None) -> dict:
    """Плата за выбросы стадии stage для табл. 10.1.1 («строительство») /
    10.1.2 («эксплуатация»): {'lines': [PayLine Р1 — от стационарных
    источников], 'codes': [код вещества для графы «код» — по строкам], 'air':
    итого Р1, 'done': плата рассчитана (есть строки; иначе в итоговой фразе
    раздела 10 — не число, ЗП-5 П4-3), 'need': пометка или «», 'notes':
    [пометки о записях ИЗАВ стадии, не взятых как есть], 'png': [PayLine
    Р2/Р3 — сжигание / рассеивание ПНГ, своя таблица и итог, docs-3],
    'png_codes', 'png_air', 'basis': «summary» (сводка отчётной стадии,
    costs) | «sources» (ИЗАВ стадии) | «oos» (extra.oos.construction) | «»,
    'png_only': в сводке одни строки ПНГ, а выбросов от стационарных
    источников вне факела у стадии нет (_stationary_air; ЗП-6 М5-18)}.

    Сводка отчётной стадии — эта стадия (_summary_is) — строки платы НВОС
    (costs), как в декларации. Иначе (Х-275, ЗП-5 П4-2): Σ т/год по ИЗАВ
    стадии по правилам сводки (_stage_air), плата — тем же расчётом
    декларации на подконтексте (_calc_rows). Раньше у стройки табл. 10.1.2
    «эксплуатация» печатала массы стройки («объект А»: 0301 — т/год стройки
    вместо т/год эксплуатации), при «все» — сумму стадий, а табл. 10.1.1 брала только
    extra.oos.construction.pollutants по ставке без индексации (_air_rate:
    138,8 вместо 183,22 руб./т за 2024) — у объектов проверки её не было, и абзац писал
    «на период строительства — 0 руб.». Стройка: ИЗАВ стадии
    «строительство» с т/год нет — extra.oos.construction.pollutants (тот же
    расчёт); нет и их — таблица пустая и пометка need. Эксплуатация: ИЗАВ
    нет (или у них нет т/год) — таблица пустая и пометка need. Эксплуатация
    при отчётной стадии «» / «все» (у площадки есть ИЗАВ стройки): вкладка
    ВЫБРОСЫ — сводка всех стадий, её корзины лимит / сверх, факел ПНГ и
    вещества без ИЗАВ идут в расчёт вместе с ИЗАВ эксплуатации (_tab_carry,
    ревью ЗП-5 DV № 1: раньше выпадали без следа); что взято не как
    записано, — пометки notes (_carry_notes)."""
    from ecodoc.core import sanitize_sources as ss
    report = _report_stage(ctx)
    build = stage == ss.STAGE_BUILD
    need0 = CONSTR_AIR_NEED if build else OPER_AIR_NEED
    out = {"lines": [], "codes": [], "air": Decimal(0), "done": False, "need": need0,
           "notes": [], "png": [], "png_codes": [], "png_air": Decimal(0), "basis": "",
           "png_only": False}
    if _summary_is(ctx, stage, report):
        pay = costs(ctx) if pay is None else pay
        air = [ln for ln in (pay.get("lines") or []) if ln.medium == "air"]
        lines = [ln for ln in air if ln.section == "Р1"]
        png = [ln for ln in air if ln.section != "Р1"]
        if lines or png or not build:
            recs = [(p.code, p.name) for p in ctx.pollutants if p.medium == Medium.AIR]
            # ЗП-6 М5-18: в сводке отчётной стадии одни строки ПНГ (факел) — от
            # стационарных источников (кроме ПНГ) выбросов нет: это не «нет
            # данных» (раньше абзац писал «не рассчитана» рядом с платой ПНГ,
            # в черновике — пометка «требуется: выбросы … т/год»)
            # ревью ЗП-6 DV: только если у стадии нет выбросов от стационарных
            # источников вне факела (_stationary_air) — иначе «выбросов нет»
            # противоречит табл. 5.2.2 / 5.2.1: «не рассчитана», need и пометки
            png_only = bool(png and not lines) and not _stationary_air(ctx, stage, report)
            out.update(lines=lines, codes=_line_codes(lines, recs), basis="summary",
                       air=pay.get("air") if lines else Decimal(0), done=bool(lines),
                       need="" if (lines or png_only) else need0, png=png,
                       png_codes=_line_codes(png, recs),
                       png_air=sum((ln.amount for ln in png), Decimal(0)),
                       png_only=png_only)
            if lines or png:
                out["notes"] = _left_out(ctx, stage, out, pay.get("excluded") or [], summary=True)
            return out
        # стройка: в сводке отчётной стадии строк платы нет (вкладка ВЫБРОСЫ не
        # заполнена) — по ИЗАВ стадии «строительство» / ООС, как ниже
    info = _stage_air(ctx, stage, report)
    rows, basis = info["rows"], "sources"
    out["notes"] = list(info["notes"])
    # ревью ЗП-5 DV № 1: отчётная стадия «» / «все» с ИЗАВ стройки — вкладка
    # ВЫБРОСЫ — сводка всех стадий: её корзины лимит / сверх, факел ПНГ и
    # вещества без ИЗАВ идут в табл. 10.1.2 / 10.1.3 вместе с ИЗАВ
    # эксплуатации (раньше выпадали без следа)
    carry = {"records": [], "left": []} if build else _tab_carry(ctx, report)
    if carry["left"]:
        out["notes"].append(
            OPER_TAB_NOTE + ": корзины лимит / сверх лимита у веществ только ИЗАВ стадии "
            "«строительство» (" + "; ".join(
                f"{_code(p.code) or p.name} — " + ", ".join(
                    f"{what} {_num(v)} т" for what, v in (("лимит", p.mass_limit),
                                                          ("сверх лимита", p.mass_over))
                    if (v or 0) > 0)
                for p in carry["left"][:8]) + ("; …" if len(carry["left"]) > 8 else "")
            + ") в плату не взяты: табл. 10.1.1 — по т/год ИЗАВ стройки без корзин, табл. 10.1.2 — "
              "выбросы эксплуатации; проверьте, к какой стадии относится лимит (разрешение)")
    if not rows and build:
        rows, basis = _oos_construction_rows(ctx), "oos"
    need = need0
    if not rows:
        if build:
            need = CONSTR_AIR_NEED_NO_T if info["stated"] else CONSTR_AIR_NEED
        elif report == ss.STAGE_BUILD:
            need = OPER_AIR_NEED_NO_T if info["stated"] else OPER_AIR_NEED_BUILD
        else:
            need = OPER_AIR_NEED_NONE_T if info["stated"] else OPER_AIR_NEED_NONE
        out["need"] = need
        if not carry["records"]:
            return out
    try:
        res, carried = _calc_rows(ctx, rows, carry["records"],
                                  _stage_sources(ctx, stage, report) if carry["records"] else None)
    except Exception:  # noqa: BLE001
        out["need"] = need0 + ": расчёт платы не выполнен"
        return out
    air = [ln for ln in res.lines if ln.medium == "air"]
    lines = [ln for ln in air if ln.section == "Р1"]
    png = [ln for ln in air if ln.section != "Р1"]
    recs = [(r["code"], r["name"]) for r in rows] + [(p.code, p.name) for p in carry["records"]]
    out.update(lines=lines, codes=_line_codes(lines, recs),
               air=res.total_air if lines else Decimal(0), done=bool(lines),
               need="" if lines else need, basis=basis, png=png, png_codes=_line_codes(png, recs),
               png_air=sum((ln.amount for ln in png), Decimal(0)))
    named = set()
    if carry["records"]:
        out["notes"] += _carry_notes(res, carried)
        # М6-28: запись вкладки, перенесённая в 10.1.2 и не взятая расчётом, уже
        # названа _carry_notes с настоящей причиной — _left_out её не повторяет
        # (раньше вторая строка «… в плату не вошло — в расчёт платы не взято»)
        named = {_air_key(e.get("code"), e.get("name")) for e in res.excluded
                 if e.get("medium") == "air" and e.get("index") in carried}
    if basis == "oos" and info["stated"]:
        # ЗП-6 М5-19: т/год табл. 5.1.1.3 и плата 10.1.1 — по вкладке ООС, не молча
        out["notes"].append(CONSTR_AIR_FROM_OOS.format(
            codes=", ".join(r["code"] or r["name"] for r in rows)))
    out["notes"] += _left_out(ctx, stage, out, [e for e in res.excluded
                                                if e.get("index") not in carried], skip=named)
    return out


def _stationary_air(ctx: ReportContext, stage: str, report: str | None = None) -> bool:
    """Ревью ЗП-6 DV (М5-18): у стадии есть выбросы от стационарных источников
    кроме факела ПНГ — тогда «от стационарных источников (кроме сжигания и
    рассеивания ПНГ) выбросов нет» (PNG_ONLY_TEXT) в чистовике ложно, даже
    если плата Р1 не рассчитана. Признаки (любой): запись вкладки ВЫБРОСЫ без
    признака факела с массой ≠ 0 в любой корзине — в т. ч. та, что расчёт
    платы не взял (нет кода, отрицательная корзина, признак испорченной
    записи): табл. 5.2.2 / 5.1.1.3 её печатает; такая запись с т/год 0, у
    которой т/год ИЗАВ проекта округлены до 0 при г/с > 0 (_zero_t: в графе
    прочерк — масса не определена), если массу не вписал пользователь;
    вещество ИЗАВ стадии (_stage_sources) с г/с или т/год > 0, которого нет
    среди записей факела (табл. 5.2.1 называет источник). Запись без факела с
    т/год 0 (табл. 5.2.2 печатает «0») — выбросов нет."""
    from ecodoc.core import num
    flare = set()
    zero = None
    for p in ctx.pollutants:
        if p.medium != Medium.AIR:
            continue
        if getattr(p, "is_flare", False):
            flare.add(_air_key(p.code, p.name))
            continue
        if any((num.to_decimal(getattr(p, a, None)) or 0) != 0
               for a in ("mass_norm", "mass_limit", "mass_over")):
            return True
        if zero is None:
            zero = _zero_t(ctx, stage, report)
        if _code(p.code) in zero and not _user_mass(ctx, p.code, p.name):
            return True
    for s in _stage_sources(ctx, stage, report):
        for x in s.get("pollutants") or []:
            if not isinstance(x, dict) or _air_key(x.get("code"), x.get("name")) in flare:
                continue
            if any((num.to_decimal(x.get(a)) or 0) > 0 for a in ("g_s", "t_year")):
                return True
    return False


def _left_out(ctx: ReportContext, stage: str, out: dict, excluded: list,
              summary: bool = False, skip: set | None = None) -> list[str]:
    """ЗП-6 F:docs-F6: вещества табл. 5.1.1.3 / 5.2.2 (rows_air стадии), не
    вошедшие в плату табл. 10.1.1 / 10.1.2 / 10.1.3 (строки out), — не
    молча: по пометке на вещество с причиной (запись не взята расчётом —
    PaymentResult.excluded; т/год не указан). Раньше ветка сводки
    отчётной стадии пометок не давала: 2704 вкладки без ИЗАВ стройки стоял
    в 5.1.1.3 (Σ 3,5 т) и молча отсутствовал в 10.1.1 (3 т). summary — плата
    по сводке (costs): и поля лимит / сверх, не взятые у оплаченного
    вещества. Вещество с прочерком т/год (_zero_rows) — своей пометкой.

    Пробела нет — пометки нет (М6-27): т/год = 0 без записи excluded —
    верный ноль, как у _zero_t (платить нечего); группа суммации
    (sanitize.is_sum_group) — не вещество, её масса учтена кодами веществ
    группы. Раньше обе давали «требуется: … в плату не вошло». skip — ключи
    (_air_key) веществ, уже названных своей пометкой (_carry_notes: запись
    вкладки, перенесённая в 10.1.2 и не взятая расчётом, — М6-28: раньше
    вторая пометка «в расчёт платы не взято» без настоящей причины)."""
    from ecodoc.core import sanitize
    from ecodoc.core import sanitize_sources as ss
    skip = set(skip or ())
    build = stage == ss.STAGE_BUILD
    tab, src_tab = ("табл. 10.1.1", "табл. 5.1.1.3") if build else ("табл. 10.1.2", "табл. 5.2.2")
    paid = set()
    for ln, c in zip(out["lines"] + out["png"], out["codes"] + out["png_codes"]):
        paid.add(_air_key(c, ln.name))
        paid.add(str(ln.name or "").strip().lower())
    why: dict[str, list] = {}
    for e in excluded or []:
        if e.get("medium") == "air":
            why.setdefault(_air_key(e.get("code"), e.get("name")), []).append(e)
    field_ru = {"mass_limit": " (лимит)", "mass_over": " (сверх лимита)"}
    notes = []

    def add(text):
        if text not in notes:
            notes.append(text)

    try:
        rows = rows_air(ctx, stage)
    except Exception:  # noqa: BLE001
        rows = []
    for r in rows:
        k = _air_key(r["code"], r["name"])
        if k in paid or str(r["name"] or "").strip().lower() in paid or r.get("zero_note"):
            continue
        if k in skip or sanitize.is_sum_group(r["code"]):
            continue                    # названо своей пометкой / группа суммации — не пробел
        label = " ".join(x for x in (r["code"], str(r["name"] or "")[:60]) if x) or "—"
        ex = why.pop(k, [])
        if ex:
            reason = "; ".join(dict.fromkeys(str(e.get("reason") or "") for e in ex))
        elif r["mass"] is None:
            # место ввода — словами окна (OOS_DATA), а не несуществующей вкладкой
            reason = ("т/год не указан ни у ИЗАВ стадии, ни в данных раздела ООС ("
                      + JSON_PLACE + ")"
                      if out.get("basis") == "oos" else "т/год не указан")
        elif not r["mass"]:
            continue                    # т/год = 0 — верный ноль (как _zero_t), платить нечего
        else:
            reason = "в расчёт платы не взято"
        mass = f" {_num(r['mass'])} т" if r["mass"] else ""
        add(f"{tab}: {label}{mass} (есть в {src_tab}) в плату не вошло — {reason}")
    for k, ex in why.items() if summary else ():
        if k not in paid:
            continue                  # вещества нет в таблице стадии — не её строка
        for e in ex:
            label = " ".join(x for x in (e.get("code"), str(e.get("name") or "")[:60]) if x) or "—"
            add(f"{tab}: {label} {_num(e.get('mass'))} т{field_ru.get(e.get('field'), '')} "
                f"в плату не вошло — {e.get('reason')}")
    return notes


def _carry_notes(res, carried: set) -> list[str]:
    """Что из записей вкладки ВЫБРОСЫ, перенесённых в табл. 10.1.2 / 10.1.3
    (_tab_carry), расчёт декларации взял не как записано (ревью ЗП-5 DV № 1:
    не молча): запись или её поле лимит / сверх не взяты (признак испорченной
    записи, отрицательная масса, нет кода, группа суммации, повтор с другой
    массой — res.excluded) и прочие причины по выбросам (масса в корзинах или
    на факеле больше массы ИЗАВ эксплуатации — res.draft_notes). Расхождение
    массы вкладки со сводкой ИЗАВ эксплуатации не пометка: вкладка — сводка
    всех стадий, в плату по правилу декларации взята масса ИЗАВ. Группа
    суммации — не пометка (М7-47: её масса учтена кодами веществ группы;
    справочно под табл. 5.2.2 — _air_groups)."""
    from ecodoc.core import sanitize
    from ecodoc.development import air_inventory as ai
    field_ru = {"mass_limit": " (лимит)", "mass_over": " (сверх лимита)"}
    out = []
    for e in res.excluded:
        if e.get("medium") != "air" or e.get("index") not in carried:
            continue
        if sanitize.is_sum_group(e.get("code")):
            continue
        label = " ".join(x for x in (e.get("code"), str(e.get("name") or "")[:60]) if x) or "—"
        text = (f"{OPER_TAB_NOTE}: {label} {_num(e.get('mass'))} т{field_ru.get(e.get('field'), '')} "
                f"в плату не взято — {e.get('reason')}")
        if text not in out:
            out.append(text)
    mism = str(getattr(ai, "MISMATCH_NOTE", "") or "")
    for n in res.draft_notes:
        text = str(n.get("text") or "")
        if n.get("medium") == "air" and text and not (mism and text.startswith(mism)):
            text = (f"{OPER_TAB_NOTE}: {text} (сводка выбросов здесь — ИЗАВ стадии "
                    f"«эксплуатация»)")
            if text not in out:
                out.append(text)
    return out


def oper_air_pay(ctx: ReportContext, pay: dict | None = None) -> dict:
    """Плата за выбросы периода эксплуатации для табл. 10.1.2 —
    stage_air_pay(ctx, «эксплуатация»): {'lines', 'codes', 'air', 'done'
    (рассчитано), 'need', 'notes', 'png', 'png_codes', 'png_air', 'basis'}.
    Отчётная стадия «эксплуатация» или без стадий у ИЗАВ — строки платы НВОС
    (costs), как раньше; отчётная «строительство», а также «все» / без
    фильтра при ИЗАВ стройки — по ИЗАВ стадии «эксплуатация» (Х-275, ЗП-5
    П4-3)."""
    from ecodoc.core import sanitize_sources as ss
    return stage_air_pay(ctx, ss.STAGE_OPER, pay)


def constr_air_pay(ctx: ReportContext, pay: dict | None = None) -> dict:
    """Плата за выбросы периода строительства для табл. 10.1.1 —
    stage_air_pay(ctx, «строительство») (ЗП-5 П4-2)."""
    from ecodoc.core import sanitize_sources as ss
    return stage_air_pay(ctx, ss.STAGE_BUILD, pay)


# ───────────────────────── пробелы ───────────────────────────────────────
def gaps(ctx: ReportContext) -> list[str]:
    """Чего не хватает для тома — тот же текст, что и пометки в документе."""
    out: list[str] = []
    # М8-28: дата тома задана, но не распознана / без числа — не молча
    day_gap = doc_day_info(ctx)["gap"]
    if day_gap:
        out.append(day_gap)
    # М8-30: года нет — год даты тома (если задана) или пробел о ставках 2018 года
    year_gap = _year_gap(ctx)
    if year_gap:
        out.append(year_gap)
    ctx = _with_doc_year(ctx)
    org = ctx.organization
    pr, c, op, iei = (_sub(ctx, "project"), _sub(ctx, "construction"),
                      _sub(ctx, "operation"), _sub(ctx, "iei"))
    if not (org.name or org.short_name):
        out.append("не заполнено наименование организации-заказчика")
    # ЗБ-59: должность в подписи — по данным; неизвестна — «Руководитель»
    from ecodoc.core import org_guard
    title_gap = org_guard.head_title_gap(ctx)
    if title_gap:
        out.append(title_gap + " — в подписи «Руководитель»")
    # GEN7-1 / H-R5: ФИО руководителя в карточке в родительном падеже — в
    # подписи краткая форма, здесь — строка о падеже (общее правило approver.head_fio)
    fio_gap = _head_fio_case(ctx)[1]
    if fio_gap:
        out.append(fio_gap)
    site, address, notes = document_site(ctx)
    out.extend(notes)
    if not ctx.objects:
        out.append("не заведён объект: нет кода НВОС, адреса и категории")
    else:
        for o in ctx.objects:
            if not o.address and (o is not site or not address):
                out.append(f"объект {o.code or o.name}: не указан адрес")
            if not o.category:
                out.append(f"объект {o.code or o.name}: не указана категория НВОС")
    have = media(ctx)
    # выбросы у ИЗАВ эксплуатации есть, сводки нет — свой пробел, а не
    # «нечем наполнять» (X9-14)
    no_summary = _izav_no_summary(ctx)
    if no_summary:
        out.append("требуется: " + no_summary)
    elif not have and not c:
        out.append("нет ни выбросов, ни сбросов, ни отходов — раздел ООС "
                   "нечем наполнять: загрузите исходные данные")
    if not pr.get("title"):
        # ключ базы — extra.oos.project (title, code); поля в окне нет (H-R6)
        out.append("требуется: наименование объекта и шифр проекта — " + OOS_DATA)
    if not pr.get("description"):
        out.append("требуется: описание проектных решений (раздел 3) — из ПЗ/АР/ИОС")
    if not iei.get("report"):
        out.append(f"требуется: технический отчёт об инженерно-экологических "
                   f"изысканиях ({NPA['sp502']}) — источник раздела 2")
    if not iei.get("background"):
        out.append("требуется: справка о фоновых концентрациях ЦГМС (табл. 2.5.1.1)")
    if not _sub(ctx, "climate"):
        out.append("требуется: справка о климатических характеристиках (табл. 2.2.1)")
    if not (pr.get("workers") and pr.get("months")):
        out.append("требуется: численность и продолжительность строительства (ПОС) — "
                   "расчёт ТКО, воды и отходов периода строительства")
    if not _lst(pr, "machinery"):
        out.append("требуется: перечень строительной техники (ПОС) — табл. 3.6/5.1.1.2")
    # ЗП-5 П4-2: выбросы и плата стройки — по ИЗАВ стадии «строительство»
    # (extra.oos.construction — только без них); не рассчитано — пометка, а
    # записи ИЗАВ стройки, взятые не как есть, — те же пометки, что в черновике
    from ecodoc.core import sanitize_sources as ss
    report = _report_stage(ctx)
    build = stage_air_pay(ctx, ss.STAGE_BUILD)
    out += ["требуется: " + t for t in ([build["need"]] if build["need"] else [])
            + list(build["notes"])]
    bsrc = _stage_sources(ctx, ss.STAGE_BUILD, report)
    unused = ([w for w, k in (("источники", "sources"),) if bsrc and _lst(c, k)]
              + [w for w, k in (("вещества", "pollutants"),)
                 if build["basis"] in ("summary", "sources") and _lst(c, k)])
    if unused:
        out.append(CONSTR_OOS_UNUSED.format(
            what=", ".join(unused),
            basis=(f"ИЗАВ стадии «строительство» ({len(bsrc)})" if bsrc else
                   "сводке выбросов отчётной стадии (вкладка ВЫБРОСЫ)")))
    for period, d in (("строительства", c), ("эксплуатации", op)):
        if not _lst(d, "concentrations"):
            out.append(f"требуется: результаты расчёта рассеивания (УПРЗА «Эколог», "
                       f"{NPA['mrr2017']}) на период {period} — концентрации в "
                       f"расчётных точках")
        if not _lst(d, "noise_results") and not _lst(d, "noise_bg"):
            out.append(f"требуется: акустический расчёт на период {period} "
                       f"({NPA['sp51']}) с учётом фона")
    oper = oper_air_pay(ctx)
    if "air" not in have and not (ctx.extra or {}).get("emission_sources"):
        out.append("требуется: инвентаризация источников выбросов периода эксплуатации "
                   f"({NPA['pr871']}) — табл. 5.2.1/5.2.2")
    elif not _summary_is(ctx, ss.STAGE_OPER, report):
        # Х-275: стройка без ИЗАВ эксплуатации (или без их т/год) — табл.
        # 10.1.2 пустая; записи ИЗАВ эксплуатации, взятые не как есть (повтор,
        # 0401-дубль, группа суммации…), — те же пометки, что в документе
        # (и при «все» / без фильтра с ИЗАВ стройки — ЗП-5 П4-3)
        out += ["требуется: " + t for t in ([oper["need"]] if oper["need"] else [])
                + list(oper["notes"])]
    else:
        # сводка отчётной стадии — эксплуатация: что из веществ табл. 5.2.2 в
        # плату 10.1.2 не вошло, — те же пометки, что в черновике (ЗП-6 F:docs-F6)
        out += ["требуется: " + t for t in oper["notes"]]
    # ЗП-6 SRC-4: т/год ИЗАВ проекта округлены до 0 при г/с > 0 — в графе т/год
    # табл. 5.1.1.3 / 5.2.2 прочерк, причина — здесь и в черновике
    for st in (ss.STAGE_BUILD, ss.STAGE_OPER):
        out += ["требуется: " + r["zero_note"] for r in rows_air(ctx, st) if r.get("zero_note")]
    # ЗП-6 F:docs-F7: нулевая ставка вещества не из перечня «ставка не
    # установлена» — ставки нет в справочнике программы за год
    # М9-62 / М9-63: акт о ставках и его редакция позже даты тома — не молча
    # редакция — по тем же строкам платы, что у абзаца раздела 10 (ревью ЗП-10 OS)
    rate_lines = _rate_lines(ctx, build=build, oper=oper) if _edition_matters(_rates_scheme(ctx)) else None
    out += [g for g in (rates_edition_gap(ctx, rate_lines), rates_late_gap(ctx, rate_lines)) if g]
    out += _no_rate_gaps(ctx, [("табл. 10.1.1", build["lines"], build["codes"]),
                               ("табл. 10.1.2", oper["lines"], oper["codes"]),
                               ("табл. 10.1.3", build["png"] + oper["png"],
                                build["png_codes"] + oper["png_codes"])])
    if not _lst(op, "water_balance") and not (ctx.extra or {}).get("water"):
        out.append("требуется: балансовая схема водопотребления и водоотведения "
                   "(ИОС3) — табл. 6.2.1")
    if not _lst(c, "materials"):
        out.append("требуется: ведомость потребности в строительных материалах "
                   "(Приложение 4) — расчёт строительных отходов")
    if "waste" not in have and not _lst(op, "wastes_norm"):
        out.append("требуется: перечень отходов периода эксплуатации с нормативами "
                   "накопления")
    if "waste" in have:
        from ecodoc.development.waste_inventory import gaps as waste_gaps
        out += waste_gaps(ctx)
    if not iei.get("oopt"):
        out.append("требуется: письма уполномоченных органов об ООПТ, Красной книге, "
                   "ЗСО, ОКН (Приложение 3)")
    # типовые абзацы и перечни мероприятий (разделы 4–9, 11) в чистовике идут
    # без пометки «(типовая формулировка — уточнить по проекту)» — она только
    # в черновике; здесь — чтобы эколог знал, что их надо выверить по проекту
    out.append("мероприятия разделов 4–9 и 11 (охрана почв, воздуха, вод, "
               "растительности и животного мира, отходы, ПЭК, аварийные ситуации) "
               "— типовые формулировки, уточнить по проекту (в черновике помечены "
               f"«{TYPICAL.strip('()')}»)")
    # срок действия СанПиН 1.2.3685-21 и 2.1.3684-21 (до 01.03.2027) на дату
    # тома — напоминание сверить ссылки и ПДК (core/refdata; только пробел, в
    # чистовик не печатается; сверку эколог отмечает extra.hygiene_norms_checked)
    try:
        from ecodoc.core import refdata
        hyg = refdata.hygiene_norms_gap_for(ctx, on=doc_day(ctx))
    except Exception:  # noqa: BLE001
        hyg = ""
    if hyg:
        out.append(hyg)
    return out


# ───────────────────────── docx-помощники ────────────────────────────────
class _Doc:
    """Обёртка над python-docx: нумерация заголовков, таблицы, пометки."""

    def __init__(self):
        from ecodoc.core import docx_base
        # А4 (раньше Letter), TNR 12, поля 2,5/1,5/2/2 — одна обёртка (Ф1)
        self.d = docx_base.new_document(margins=(2.5, 1.5, 2, 2))
        self.n1 = 0
        self.n2 = 0
        self.n3 = 0
        self.table_titles: list[str] = []
        self.headings: list[str] = []

    def p(self, text: str = "", bold=False, center=False, size=None, italic=False):
        from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
        from docx.shared import Pt
        para = self.d.add_paragraph()
        if center:
            para.alignment = AL.CENTER
        run = para.add_run(text)
        run.bold, run.italic = bold, italic
        if size:
            run.font.size = Pt(size)
        return para

    def h1(self, title: str, numbered=True):
        self.n1 += 1
        self.n2 = 0
        text = f"{self.n1}. {title}" if numbered else title
        self.headings.append(text)
        self.p(text, bold=True, size=14)

    def h2(self, title: str):
        self.n2 += 1
        self.n3 = 0
        text = f"{self.n1}.{self.n2}. {title}"
        self.headings.append(text)
        self.p(text, bold=True)

    def h3n(self, title: str):
        """Нумерованный третий уровень (2.5.1 … 2.5.4 — как в эталоне)."""
        self.n3 += 1
        text = f"{self.n1}.{self.n2}.{self.n3}. {title}"
        self.headings.append(text)
        self.p(text, bold=True, italic=True)

    def h3(self, title: str):
        self.p(title, bold=True, italic=True)

    def need(self, what: str):
        self.p(f"[требуется: {what}]", italic=True)

    def bullets(self, items, intro=None):
        if intro:
            self.p(intro)
        for it in items:
            self.p(f"– {it};")

    def table(self, key: str, rows: list[list], total: list | None = None,
              header: list[str] | None = None, title: str | None = None,
              number: str | None = None):
        num, ttl, head = TABLES[key]
        num = number or num             # своя таблица по шапке key (ПНГ — 10.1.3)
        head = header or head
        caption = f"Таблица {num} – {title or ttl}"
        self.table_titles.append(caption)
        self.p(caption, bold=True)
        t = self.d.add_table(rows=1, cols=len(head))
        t.style = "Table Grid"
        for i, h in enumerate(head):
            t.rows[0].cells[i].text = h
        if not rows:
            cells = t.add_row().cells
            cells[0].text = "[требуется: данные не заведены]"
        for r in rows:
            cells = t.add_row().cells
            for i, v in enumerate(r[:len(head)]):
                cells[i].text = "" if v is None else str(v)
        if total:
            cells = t.add_row().cells
            for i, v in enumerate(total[:len(head)]):
                cells[i].text = "" if v is None else str(v)
        self.d.add_paragraph()

    def page_break(self):
        self.d.add_page_break()


# ───────────────────────── генерация ─────────────────────────────────────
def generate(ctx: ReportContext, out_path: str | Path,
             stage: str = "эксплуатация", draft: bool | None = None) -> Path:
    """Том ООС (.docx) на А4: титул, состав, содержание, разделы 1–11,
    литература, перечень приложений. `stage` сохранён для совместимости с
    GUI: раздел всегда содержит оба периода (строительство и эксплуатация),
    как того требует п. 25 ПП 87 и практика экспертизы. draft=None →
    extra['oos']['draft'] (по умолчанию False): пометки «[требуется: …]» —
    только в черновике, в чистовике на их месте прочерк, перечень пропусков
    — gaps(ctx) (Ф1)."""
    from ecodoc.core import docx_base, refdata
    draft = docx_base.draft_flag(ctx, "oos", draft)
    # М8-28 / М8-30: пробелы о дате тома и годе ставок — пометками черновика
    # (те же строки, что в gaps()); года нет — год даты тома (_with_doc_year)
    head_needs = [g for g in (doc_day_info(ctx)["gap"], _year_gap(ctx)) if g]
    ctx = _with_doc_year(ctx)
    # служебная пометка «(типовая формулировка — уточнить по проекту)» у
    # типовых абзацев и перечней мероприятий — только в черновике (как
    # typical() в ndv_project; ревью F1 № 2); в чистовике — сам текст, а
    # что он типовой, говорит gaps()
    typical = f" {TYPICAL}" if draft else ""
    org = ctx.organization
    obj, address, site_notes = document_site(ctx)
    pr, iei, cl = _sub(ctx, "project"), _sub(ctx, "iei"), _sub(ctx, "climate")
    con, op, pek = _sub(ctx, "construction"), _sub(ctx, "operation"), _sub(ctx, "pek")
    # SEAM-1: «сегодня» программы одно — refdata.today (тесты его закрепляют)
    year = ctx.period.year or refdata.today().year
    # дата тома — редакции актов, сменившихся с даты (критерии категорий ПП №
    # 2398 / № 636, паспортизация, учёт отходов): раньше печатался ПП № 2398 и
    # после 01.09.2026
    day = doc_day(ctx)
    code = pr.get("code") or ("[требуется: шифр проекта]" if draft else "______")
    title_obj = pr.get("title") or (obj.name if obj and obj.name else "[требуется: наименование объекта]")
    address = address or "[требуется: адрес]"
    customer = org.name or org.short_name or "[требуется: заказчик]"
    have = media(ctx)

    doc = _Doc()

    # ── титульный лист (АК-01-25, лист 1) ──────────────────────────────
    doc.p(pr.get("designer") or customer, bold=True, center=True)
    for _ in range(6):
        doc.p()
    doc.p(STAMP, bold=True, center=True, size=14)
    doc.p(title_obj.upper(), bold=True, center=True, size=14)
    doc.p(address, center=True)
    doc.p()
    doc.p(TITLE, bold=True, center=True, size=14)
    doc.p(f"{code}-ООС", center=True)
    doc.p("Том 8", center=True)
    doc.p()
    doc.p(f"Заказчик: {customer}", center=True)
    doc.p(f"Стадия: {pr.get('stage') or 'П'}", center=True)
    doc.p(f"{year} г.", center=True)
    for g in head_needs if draft else []:      # в чистовике — без прочерка на титуле
        doc.need(g)
    doc.page_break()

    # ── состав тома ───────────────────────────────────────────────────
    doc.p("Содержание тома", bold=True, center=True)
    for obz, name in ((f"{code}-ООС", "Лист регистрации внесённых изменений"),
                      (f"{code}-ООС.С", "Содержание тома"),
                      (f"{code}-ООС", "Пояснительная записка"),
                      (f"{code}-ООС", "Приложения (текстовая часть)"),
                      (f"{code}-ООС.ГЧ", "Приложения (графическая часть)")):
        doc.p(f"{obz}\t{name}")
    doc.page_break()

    # ── аннотация ─────────────────────────────────────────────────────
    doc.p("Аннотация", bold=True, center=True)
    doc.p(f"Настоящий раздел «Перечень мероприятий по охране окружающей среды» "
          f"разработан в составе проектной документации по объекту «{title_obj}» "
          f"по адресу: {address}.")
    doc.p("В данном разделе выполнена оценка воздействия на окружающую среду выбросов "
          "и сбросов; определена качественная и количественная характеристика отходов "
          "производства и способы их утилизации, разработан перечень мероприятий по "
          "предотвращению и снижению возможного негативного воздействия намечаемой "
          "хозяйственной деятельности на окружающую среду и рациональному "
          "использованию природных ресурсов на период строительства и эксплуатации "
          "объекта.")
    doc.bullets(["техническое задание на проектирование", "смежная проектная "
                 "документация (ПЗУ, АР, ИОС, ПОС)",
                 f"технический отчёт об инженерно-экологических изысканиях"
                 + (f" ({iei['report']})" if iei.get("report") else
                    " [требуется: шифр отчёта ИЭИ]")],
                intro="Исходные данные:")
    doc.page_break()

    # ── оглавление ────────────────────────────────────────────────────
    doc.p("Оглавление", bold=True, center=True)
    n = 0
    for _key, title, subs in SECTIONS:
        if _key in ("refs", "appendices"):
            doc.p(title)
            continue
        n += 1
        doc.p(f"{n}. {title}")
        for j, (_sk, st) in enumerate(subs, start=1):
            doc.p(f"    {n}.{j}. {st}")
    doc.p("Приложения текстовая часть")
    for i, a in enumerate(APPENDICES_TEXT, start=1):
        doc.p(f"    Приложение {i}. {a}")
    doc.p("Приложения графическая часть")
    for i, a in enumerate(APPENDICES_GRAPHIC, start=1):
        doc.p(f"    Приложение {i}. {a}")
    doc.page_break()

    sec = {k: (t, subs) for k, t, subs in SECTIONS}

    # 1. Введение
    doc.h1(sec["intro"][0])
    doc.p(f"Раздел «Перечень мероприятий по охране окружающей среды» выполнен с целью "
          f"экологического обоснования проектируемого объекта: «{title_obj}».")
    doc.p(f"Раздел подготовлен на основании {NPA['pp87']}, в соответствии с "
          f"{NPA['grk']}, {NPA['fz7']}, {NPA['fz96']}, {NPA['fz89']}, {NPA['fz52']} "
          f"и другими нормативно-правовыми актами, действующими на территории "
          f"Российской Федерации. Раздел рассматривается в составе проектной "
          f"документации при государственной экспертизе ({NPA['pp145']}).")
    doc.p(f"Заказчик: {customer}, ИНН {org.inn or '[требуется]'}, ОГРН {org.ogrn or '—'}, "
          f"адрес: {org.address or '[требуется]'}.")
    if obj:
        doc.p(f"Объект негативного воздействия: код {obj.code or '[требуется: код НВОС]'}, "
              f"категория {obj.category or '[требуется]'} ({act_on('criteria', day)}).")

    # 2. Характеристика природных условий района — по отчёту ИЭИ
    doc.h1(sec["nature"][0])
    doc.p("Сведения раздела приведены по техническому отчёту об инженерно-"
          "экологических изысканиях"
          + (f" ({iei['report']})" if iei.get("report") else "")
          + f", выполненному по {NPA['sp502']}. Подробные результаты изысканий "
          "(описания, протоколы, карты) в настоящем разделе не воспроизводятся — "
          "см. отчёт ИЭИ.")
    sub_text = {
        "location": iei.get("location"), "geology": iei.get("geology"),
        "soils": iei.get("soils"), "state_soil": iei.get("soil_category") and
        f"Почвы участка по результатам ИЭИ относятся к категории загрязнения "
        f"«{iei['soil_category']}» ({NPA['sanpin3685']}).",
        "state_radio": iei.get("radiation") and
        f"Радиационная обстановка по результатам ИЭИ: {iei['radiation']}.",
        "flora_fauna": iei.get("flora_fauna"), "water_state": iei.get("water_bodies"),
        "oopt": iei.get("oopt") and f"Особо охраняемые природные территории, зоны с особыми "
        f"условиями использования по данным уполномоченных органов: {iei['oopt']}.",
    }
    for sk, st in sec["nature"][1]:
        # «Исследование …» — подпункты 2.5.1–2.5.4 раздела 2.5 (как в эталоне)
        (doc.h3n if sk.startswith("state_") else doc.h2)(st)
        if sk == "climate":
            if cl:
                wind = cl.get("wind") or {}
                doc.table("climate", [
                    ["Коэффициент, зависящий от стратификации атмосферы, А", _num(cl.get("A"))],
                    ["Средняя максимальная температура воздуха наиболее жаркого месяца, °С",
                     _num(cl.get("t_warm"))],
                    ["Средняя температура воздуха наиболее холодного месяца, °С",
                     _num(cl.get("t_cold"))],
                    ["Повторяемость направлений ветра и штилей за год, %",
                     ", ".join(f"{k} — {v}" for k, v in wind.items()) or "—"],
                    ["Скорость ветра, повторяемость превышения которой составляет 5 %, м/с",
                     _num(cl.get("u5"))]])
                doc.p("Справка о климатических характеристиках — Приложение 1.")
            else:
                doc.table("climate", [])
                doc.need("справка о климатических характеристиках (ЦГМС) — табл. 2.2.1")
        elif sk == "state":
            doc.p("Современное состояние компонентов окружающей среды оценено по "
                  "результатам ИЭИ (фон атмосферного воздуха, почвы, радиация, "
                  "физические факторы).")
        elif sk == "state_air":
            bg = _lst(iei, "background")
            if bg:
                doc.table("background", [[f"{b.get('name', '')}, {b.get('unit', 'мг/м3')}",
                                          _num(b.get("value"))] for b in bg])
                doc.p("Справка о фоновых концентрациях — Приложение 2.")
            else:
                doc.table("background", [])
                doc.need("справка о фоновых концентрациях ЦГМС — табл. 2.5.1.1")
            doc.table("air_study", [[i, a.get("place", ""), a.get("name", ""),
                                     _num(a.get("value")), a.get("method", ""),
                                     _num(a.get("pdk"))]
                                    for i, a in enumerate(_lst(iei, "air_study"), start=1)])
        elif sk == "state_phys":
            doc.table("noise_study", [[i, s.get("place", ""), _num(s.get("leq")),
                                       _num(s.get("lmax")), _num(s.get("minutes")),
                                       _num(s.get("pdu"))]
                                      for i, s in enumerate(_lst(iei, "noise"), start=1)])
        else:
            txt = sub_text.get(sk)
            if txt:
                doc.p(str(txt))
            else:
                doc.need(f"{st.lower()} — по отчёту ИЭИ")

    # 3. Проектные решения
    doc.h1(sec["design"][0])
    doc.p(f"В состав данного проекта входит разработка проектной документации на "
          f"объект «{title_obj}», расположенный по адресу: {address}"
          + (f", земельный участок с кадастровым номером {pr['cadastral']}" if pr.get("cadastral") else "")
          + ".")
    if pr.get("description"):
        for para in str(pr["description"]).split("\n"):
            if para.strip():
                doc.p(para.strip())
    else:
        doc.need("описание проектных решений (по разделам ПЗ, ПЗУ, АР, ИОС, ПОС)")
    doc.table("tep", [[i, t.get("name", ""), t.get("unit", ""), _num(t.get("value"))]
                      for i, t in enumerate(_lst(pr, "tep"), start=1)])
    doc.h3("Сведения о сотрудниках, занятых при строительстве")
    staff_rows = []
    if pr.get("workers"):
        staff_rows.append(["Рабочие", pr["workers"], pr.get("shifts", "—"), pr.get("months", "—")])
    if pr.get("itr"):
        staff_rows.append(["ИТР, МОП", pr["itr"], pr.get("shifts", "—"), pr.get("months", "—")])
    doc.table("staff", staff_rows)
    mach = [[m.get("area", ""), m.get("name", ""), m.get("brand", ""), m.get("spec", ""),
             _num(m.get("qty"))] for m in _lst(pr, "machinery")]
    doc.table("machinery", mach)

    # 4. Охрана земельных ресурсов
    doc.h1(sec["land"][0])
    doc.h2(sec["land"][1][0][1])
    doc.p("Эксплуатация объекта проектирования может сопровождаться следующими видами "
          "воздействия на почвенный покров: уничтожение естественного почвенного "
          "покрова при земляных работах; ухудшение физико-механических и химико-"
          "биологических свойств почвенного слоя при загрязнении ГСМ от работы и "
          "стоянки машин; захламление поверхности почвы отходами." + typical)
    if iei.get("soil_category"):
        doc.p(f"Почвы обследуемого района относятся к категории загрязнения "
              f"«{iei['soil_category']}» и могут использоваться в соответствии с "
              f"{NPA['sanpin3685']}.")
    else:
        doc.need("категория загрязнения почв по ИЭИ и рекомендации по использованию грунта")
    doc.h2(sec["land"][1][1][1])
    doc.bullets([
        "селективный сбор, временное накопление и размещение строительных отходов",
        "организация площадок с твёрдым покрытием для складирования материалов",
        "использование только исправной строительной техники, прошедшей осмотр и мойку",
        "запрет на заправку техники ГСМ в зоне строительных работ",
        "ликвидация проливов сорбентом/чистым песком с вывозом отхода",
        "снятие, складирование и сохранение плодородного слоя почвы с последующим "
        f"использованием при рекультивации ({NPA['gost59070']}, {NPA['pp800']})",
        "восстановление нарушенного благоустройства после окончания строительства: "
        "планировка основания, засев травами",
    ], intro=f"С целью предотвращения загрязнения почвы предусматриваются мероприятия{typical}:")

    # 5. Охрана атмосферного воздуха
    doc.h1(sec["air"][0])
    doc.h2(sec["air"][1][0][1])
    doc.h3("Инвентаризация источников выбросов в период строительства")
    doc.p("Источниками загрязнения атмосферного воздуха при строительстве объекта "
          "являются грузовой автотранспорт, строительная техника, сварочные работы, "
          "дизельный генератор. Выбросы непостоянны по составу и интенсивности; для "
          "оценки выделены наиболее продолжительные и интенсивные периоды работ."
          + typical)
    # ЗП-5 П4-2 / П4-R3: таблицы стройки — по ИЗАВ стадии «строительство»
    # (extra.emission_sources), extra.oos.construction — только если их нет
    from ecodoc.core import sanitize_sources as ss
    report = _report_stage(ctx)
    bsrc = _stage_sources(ctx, ss.STAGE_BUILD, report)
    csrc = _lst(con, "sources")
    if bsrc:
        src_rows = []
        for s in bsrc:
            kind = ss.number_kind(s.get("number")) or str(s.get("kind") or "")
            kind_ru = ("Неорганизованный" if "неорганиз" in kind.lower() else
                       "Организованный" if "организ" in kind.lower() else "")
            src_rows.append([str(s.get("number") or ""),
                             f"{s.get('name', '')}. "
                             + (f"{kind_ru} источник" if kind_ru else "Источник")
                             + (f" (Н={_num(s['height'])} м)" if s.get("height") not in (None, "")
                                else "")])
    else:
        src_rows = [[f"{s.get('number', '')} {s.get('kind', '')}".strip(),
                     f"{s.get('name', '')}. "
                     f"{'Организованный' if s.get('organized') else 'Неорганизованный'} "
                     f"источник (Н={_num(s.get('height'))} м)"] for s in csrc]
    doc.table("src_constr", src_rows)
    doc.p("*В качестве передвижного источника принята строительная техника, двигатель "
          "которой при работе является источником загрязнения; в качестве стационарного — "
          "техника, местоположение которой определено в единой системе координат.")
    doc.table("machinery_air", mach)
    doc.p(f"Расчёт выбросов от ДВС выполнен по программе «АТП-Эколог», от дизельной "
          f"установки — «Дизель», от сварки — «Сварка» (НИИ Атмосфера; {NPA['mp2012']}). "
          f"Результаты расчётов — Приложение 5.")
    cpol = _lst(con, "pollutants")
    # т/год — те же массы, что в табл. 10.1.1 (сводка отчётной стадии стройки или
    # Σ по ИЗАВ стройки), г/с — Σ по ИЗАВ стройки; их нет — extra.oos.construction
    from ecodoc.core import sanitize
    brows, bgroups = (_air_table(ctx, ss.STAGE_BUILD)
                      if (bsrc or _summary_is(ctx, ss.STAGE_BUILD, report)) else ([], []))
    if brows:
        zv_rows = [[r["code"], r["name"], r["criterion"], _num(r["value"]), _num(r["hazard"]),
                    _num(r["g_s"]), _num(r["mass"])] for r in brows]
        # М7-45: итог г/с — как т/год (_mass_total): г/с нет ни у одной строки — «—»
        zv_total = ["Всего веществ", len(brows), "", "", "",
                    _mass_total(brows, "g_s"), _mass_total(brows)]
    else:
        # DOCS7-1: группа суммации вкладки ООС — не строка-вещество (справочно ниже)
        bgroups = [{"code": _code(p.get("code")), "name": str(p.get("name") or "").strip(),
                    "g_s": p.get("g_s"), "mass": p.get("t_year"), "where": []}
                   for p in cpol if sanitize.is_sum_group(p.get("code"))]
        cpol_s = [p for p in cpol if not sanitize.is_sum_group(p.get("code"))]
        zv_rows = [[_code(p.get("code")), p.get("name", ""), p.get("criterion", ""),
                    _num(p.get("value")), _num(p.get("hazard")),
                    _num(p.get("g_s")), _num(p.get("t_year"))] for p in cpol_s]
        # М6-30: итог т/год — Σ строк с т/год; т/год нет ни у одной — «—», а
        # не выдуманный «0» (как _mass_total ветки ИЗАВ, ЗП-6 М5-19); г/с — так же
        zv_total = ["Всего веществ", len(cpol_s), "", "", "",
                    _mass_total([{"g_s": p.get("g_s")} for p in cpol_s], "g_s"),
                    _mass_total([{"mass": p.get("t_year")} for p in cpol_s])
                    ] if cpol_s else None
    doc.table("zv_constr", zv_rows, total=zv_total)
    _groups_note(doc, bgroups, draft)
    if not zv_rows:
        doc.need("расчёт выбросов периода строительства — табл. 5.1.1.3")
    for r in brows if draft else []:
        if r.get("zero_note"):
            doc.need(r["zero_note"])    # ЗП-6 SRC-4: прочерк т/год — причина (и в gaps())
    doc.h3("Расчёт рассеивания загрязняющих веществ в период строительства")
    _dispersion_block(doc, con, "constr")
    doc.h2(sec["air"][1][1][1])
    # ЗП-5 П4-2: источники эксплуатации — только ИЗАВ стадии «эксплуатация»
    # (раньше — все ИЗАВ обеих стадий: 6501–6504 стройки в табл. 5.2.1)
    osrc = _lst(op, "sources") or [
        {"number": s.get("number"), "name": s.get("name"), "kind": s.get("kind")}
        for s in _stage_sources(ctx, ss.STAGE_OPER, report)]
    doc.p("Источниками выбросов в период эксплуатации являются: "
          + ("; ".join(f"{s.get('number', '')} {s.get('name', '')}".strip() for s in osrc)
             if osrc else "[требуется: инвентаризация источников выбросов]") + ".")
    doc.table("src_oper", [[s.get("number", ""),
                            f"{s.get('name', '')}. "
                            f"{(s.get('kind') or 'источник').capitalize()} "
                            + (f"(Н={_num(s['height'])} м)" if s.get("height") else "")]
                           for s in osrc])
    arows, agroups = _air_table(ctx, ss.STAGE_OPER)
    doc.table("zv_oper", [[r["code"], r["name"], r["criterion"], _num(r["value"]),
                           _num(r["hazard"]), _num(r["g_s"]), _num(r["mass"])] for r in arows],
              total=["Всего веществ", len(arows), "", "", "",
                     _mass_total(arows, "g_s"), _mass_total(arows)] if arows else None)
    _groups_note(doc, agroups, draft)
    no_summary = _izav_no_summary(ctx, report) if not arows else ""
    if no_summary:
        doc.need(no_summary)            # та же строка, что в gaps()
    for r in arows if draft else []:
        if r.get("zero_note"):
            doc.need(r["zero_note"])
    doc.p("Результаты расчётов выбросов — Приложение 7.")
    doc.h3("Расчёт рассеивания загрязняющих веществ в период эксплуатации")
    _dispersion_block(doc, op, "oper")
    doc.h2(sec["air"][1][2][1])
    doc.bullets([
        "соблюдение технологического регламента работы оборудования, исключающее "
        "залповые и аварийные выбросы",
        "использование только исправной техники с отрегулированными двигателями, "
        "исключение работы двигателей на холостом ходу",
        "пылеподавление при земляных работах и перевозке сыпучих материалов "
        "(увлажнение, укрытие кузовов)",
        "оснащение источников выбросов пылегазоочистным оборудованием с проектной "
        "эффективностью и контроль его работы",
        f"мероприятия по уменьшению выбросов в периоды НМУ ({NPA['pr662']})",
        "контроль выбросов в рамках программы ПЭК",
    ], intro=f"Для снижения воздействия на атмосферный воздух предусматриваются мероприятия{typical}:")
    doc.h2(sec["air"][1][3][1])
    doc.p("Значения предлагаемых нормативов ПДВ на период эксплуатации приведены в "
          "таблице 5.2.2 (г/с, т/год по каждому веществу). Предложения разработаны на "
          "основании инвентаризации источников выбросов с учётом результатов расчётов "
          "рассеивания и могут быть пересмотрены при уточнении исходных данных.")

    # 6. Водные ресурсы
    doc.h1(sec["water"][0])
    doc.h2(sec["water"][1][0][1])
    w = con.get("water") or {}
    pw = _sub(ctx, "project")
    ws, wi = w.get("workers_shift") or pw.get("workers"), w.get("itr") or pw.get("itr")
    doc.p(f"Потребность строительства в воде определена в соответствии с {NPA['mds12_46']}.")
    if ws:
        q_l, k_h = wc._d(w.get("q_hoz_l"), "15"), wc._d(w.get("k_h"), "2")
        q_shower = wc._d(w.get("q_shower_l"), "30")
        people = wc._d(ws) + wc._d(wi)
        q_hoz = (q_l * people * k_h / (3600 * 8) + q_shower * wc._d(ws) / (60 * 45))
        q_fire = wc._d(w.get("q_fire_ls"), "5")
        q_prod = wc._d(w.get("q_prod_ls"))
        doc.table("water_constr", [
            ["Наибольшее количество рабочих в смену", "чел.", _num(ws)],
            ["Количество ИТР, МОП", "чел.", _num(wi)],
            ["Расход воды на хозяйственно-питьевые потребности работающего", "л/смену", _num(q_l)],
            ["Коэффициент неравномерности потребления воды", "-", _num(k_h)],
            ["Общий расход воды на санитарно-бытовые нужды", "л/с", _num(wc.r3(q_hoz))],
            ["Расход воды на противопожарные нужды", "л/с", _num(q_fire)],
            ["Расход воды на производственные нужды", "л/с", _num(q_prod) if q_prod else "[требуется]"],
            ["Общий расход воды для строительной площадки", "л/с",
             _num(wc.r3(q_hoz + q_prod))]])
        doc.p("Qхоз = (qх·Пр·Кч)/(3600·t) + (qд·Пд)/(60·t1), где qх = 15 л — удельный расход "
              "на хозяйственно-питьевые нужды; Кч = 2; qд = 30 л — расход на приём душа; "
              "t1 = 45 мин; t = 8 ч. Противопожарный расход — не менее 5 л/с.")
    else:
        doc.table("water_constr", [])
        doc.need("численность работающих в смену (ПОС) — расчёт потребности в воде")
    doc.p("Водоснабжение строительной площадки — привозной водой в цистернах; питьевое — "
          "бутилированная вода. Водоотведение хозяйственно-бытовых стоков — в накопительную "
          "ёмкость с вывозом ассенизационной машиной; санузлы — биотуалеты. На выезде — "
          "пост мойки колёс с оборотным водоснабжением типа «Мойдодыр». Поверхностный сток "
          "собирается во временные ёмкости и вывозится по договору." + typical)
    doc.h2(sec["water"][1][1][1])
    if op.get("water_text"):
        for para in str(op["water_text"]).split("\n"):
            if para.strip():
                doc.p(para.strip())
    bal = _lst(op, "water_balance")
    if not bal:
        wx = (ctx.extra or {}).get("water") or {}
        for s in wx.get("intake") or []:
            if isinstance(s, dict):
                bal.append({"consumer": s.get("name") or "Водопотребление",
                            "in_year": s.get("volume"), "to": ""})
        for s in wx.get("discharge") or []:
            if isinstance(s, dict):
                bal.append({"consumer": "Водоотведение", "out_year": s.get("volume"),
                            "to": s.get("receiver", "")})
    doc.table("water_balance", [[b.get("consumer", ""), _num(b.get("in_day")),
                                 _num(b.get("in_year")), _num(b.get("out_day")),
                                 _num(b.get("out_year")), b.get("to", "")] for b in bal])
    if not bal:
        doc.need("балансовая схема водопотребления и водоотведения (ИОС3) — табл. 6.2.1")
    wrows = rows_water(ctx)
    if wrows:
        doc.p("Сброс загрязняющих веществ со сточными водами (т/год):")
        doc.bullets([f"{r['name']} ({r['code']}) — {_num(r['mass'])}" for r in wrows])
    else:
        doc.p("Сброс сточных вод в водные объекты проектом не предусмотрен: "
              "хозяйственно-бытовые стоки отводятся в централизованную систему "
              "водоотведения / на КОС, поверхностные — на ЛОС." + typical)
    doc.h2(sec["water"][1][2][1])
    doc.bullets([
        "отвод поверхностного стока со стройплощадки в герметичные временные ёмкости "
        "с вывозом на очистные сооружения",
        "движение и стоянка техники только по дорогам и площадкам с твёрдым покрытием",
        "оборудование стационарных механизмов поддонами, заправка техники на АЗС",
        "складирование материалов и отходов только на площадках с твёрдым покрытием",
        "посты мойки колёс с оборотным водоснабжением, применение биотуалетов",
        "исключение сброса неочищенных сточных вод на рельеф и в водные объекты",
        "контроль качества сточных вод в контрольных точках в рамках ПЭК",
    ], intro=f"Для охраны поверхностных и подземных вод предусматриваются мероприятия{typical}:")
    doc.h2(sec["water"][1][3][1])
    doc.p(f"В соответствии с {NPA['vk']} в границах водоохранных зон запрещаются: "
          "использование сточных вод для регулирования плодородия почв; размещение "
          "кладбищ, скотомогильников, объектов размещения отходов; движение и стоянка "
          "транспортных средств вне дорог и оборудованных площадок; сброс сточных, в том "
          "числе дренажных, вод; разведка и добыча полезных ископаемых.")
    doc.p("Для предотвращения вторичного загрязнения воды системы хозяйственно-питьевого "
          "водоснабжения применяются трубы и материалы, имеющие санитарно-"
          "эпидемиологические заключения; предусматриваются промывка и дезинфекция "
          "сетей перед вводом в эксплуатацию; водомерный узел на границе балансовой "
          "принадлежности." + typical)

    # 7. Растительный и животный мир
    doc.h1(sec["bio"][0])
    doc.table("land_tep", [[i, t.get("name", ""), _num(t.get("m2"))]
                           for i, t in enumerate(_lst(pr, "land_tep"), start=1)])
    doc.p(iei.get("flora_fauna") or "[требуется: характеристика растительности и животного "
          "мира участка по ИЭИ, наличие краснокнижных видов по письмам уполномоченных органов]")
    doc.h2(sec["bio"][1][0][1])
    doc.bullets([
        "проведение строительных работ в максимально короткие сроки и исключительно в "
        "пределах полосы отвода",
        "компактное складирование и своевременный вывоз строительного мусора",
        "исключение доступа животных на площадки путём установки ограждений",
        "ограничение скорости движения транспорта, особенно в тёмное время суток",
        "исключение сброса загрязнённых сточных вод на почву и в водные объекты",
        "проведение работ вне периода массового размножения животных; компенсационное "
        "озеленение при вынужденном сносе зелёных насаждений",
    ], intro=f"Для смягчения воздействия на растительность и животный мир предусматриваются мероприятия{typical}:")

    # 8. Шум
    doc.h1(sec["noise"][0])
    for sk, st, d in (("noise_constr", sec["noise"][1][0][1], con),
                      ("noise_oper", sec["noise"][1][1][1], op)):
        doc.h2(st)
        suffix = "constr" if sk == "noise_constr" else "oper"
        ns = _lst(d, "noise_sources")
        doc.table(f"noise_src_{suffix}",
                  [[s.get("n", ""), s.get("name", ""), s.get("x", ""), s.get("y", ""),
                    s.get("h", ""), s.get("spectrum", ""), _num(s.get("leq")),
                    _num(s.get("lmax"))] if suffix == "constr" else
                   [s.get("n", ""), s.get("name", ""), s.get("spectrum", ""),
                    _num(s.get("leq")), _num(s.get("r"))] for s in ns])
        if suffix == "constr":
            nr = _lst(d, "noise_results")
            doc.table("noise_res_constr", [[r.get("n", ""), r.get("name", ""),
                                            _num(r.get("leq")), _num(r.get("lmax"))] for r in nr])
            nb = _lst(d, "noise_bg")
            doc.table("noise_bg_constr", [[r.get("n", ""), r.get("name", ""), _num(r.get("bg")),
                                           _num(r.get("leq")), _num(r.get("total"))] for r in nb])
        else:
            doc.table("noise_pdu", [[
                "Территории, непосредственно прилегающие к жилым зданиям (с 7 до 23 ч)",
                "90 75 66 59 54 50 47 45 44", "55", "70"],
                ["Территории, непосредственно прилегающие к жилым зданиям (с 23 до 7 ч)",
                 "83 67 57 49 44 40 37 35 33", "45", "60"]],
                title=f"Допустимые уровни шума ({NPA['sanpin3685']}, табл. 5.35)")
            nb = _lst(d, "noise_bg")
            doc.table("noise_bg_oper", [[r.get("n", ""), r.get("name", ""), _num(r.get("bg")),
                                         _num(r.get("const")), _num(r.get("var")),
                                         _num(r.get("total"))] for r in nb])
        if not (ns or _lst(d, "noise_bg")):
            doc.need(f"акустический расчёт на период {'строительства' if suffix == 'constr' else 'эксплуатации'} "
                     f"({NPA['sp51']}) — Приложение {9 if suffix == 'constr' else 10}")
        else:
            doc.p("Уровни шума в расчётных точках на границе жилой застройки не превышают "
                  f"допустимых по {NPA['sanpin3685']} (вывод подтверждается расчётом в приложении).")

    # 9. Отходы
    doc.h1(sec["waste"][0])
    doc.p("В разделе представлены сведения о проектируемом объекте как источнике "
          "образования отходов. Выполнена предварительная расчётная инвентаризация "
          "источников образования отходов и мест их накопления на период строительства "
          "и эксплуатации. Классификация отходов — по "
          f"{NPA['fkko']}; классы опасности — по {NPA['pr158']}.")
    doc.h2(sec["waste"][1][0][1])
    cw = construction_wastes(ctx)
    doc.p("Объём образования строительных отходов определён на основании ведомости "
          f"потребности в основных строительных материалах (Приложение 4) и удельных "
          f"нормативов ({NPA['sbornik_uo']}; {NPA['nicpuro']}).")
    doc.h3("Мусор от офисных и бытовых помещений организаций несортированный "
           "(исключая крупногабаритный) (7 33 100 01 72 4)")
    doc.p("М = p · n · c · ρ / 12, т/год, где p — численность сотрудников; n — норма "
          "накопления ТБО на 1 сотрудника; ρ — плотность отхода; c — период строительства, мес.")
    doc.table("tko_constr", [[r["months"], f"{r['label']}: {r['people']}", _num(r["norm"]),
                              _num(r["density"]), _num(r["m3"]), _num(r["t"])] for r in cw["tko"]],
              total=["Итого", "", "", "", _num(sum(r["m3"] for r in cw["tko"])),
                     _num(sum(r["t"] for r in cw["tko"]))] if cw["tko"] else None)
    doc.h3("Осадок (шлам) механической очистки нефтесодержащих сточных вод, содержащий "
           "нефтепродукты в количестве менее 15 %, обводненный (7 23 101 01 39 4)")
    doc.p("Qн/пр, взв = (С1 − С2) · Q · 10⁻⁶ · P / (1 − B/100), т, где Q — расход сточных "
          "вод, м3/сут; С1, С2 — концентрация до и после очистки, мг/л; B — влажность "
          "отхода, %; P — количество рабочих дней.")
    doc.table("wheel_wash", [[r["label"], _num(r["q"]), f"{_num(r['c1'])}/{_num(r['c2'])}",
                              _num(r["humidity"]), r["days"], _num(r["t"]), _num(r["m3"])]
                             for r in cw["wheel"]],
              total=["Итого", "", "", "", "", _num(sum(r["t"] for r in cw["wheel"])),
                     _num(sum(r["m3"] for r in cw["wheel"]))] if cw["wheel"] else None)
    doc.h3("Отходы строительных материалов")
    doc.p("Количество отходов определяется по формуле М = m · К / 100, где m — расход "
          "материала по ведомости (м3 или т); К — норма образования отхода, %; масса — "
          "через плотность отхода.")
    doc.table("material_waste", [[f"{r['n']}. {r['material']} → {r['waste_name']} "
                                  f"({_fkko(r['fkko'])})" if r["fkko"] else f"{r['n']}. {r['material']}",
                                  _num(r["qty"]), r["unit"], _num(r["pct"]), _num(r["density"]),
                                  _num(r["m3"]), _num(r["t"])] for r in cw["materials"]],
              total=["Итого", "", "", "", "", _num(sum(r["m3"] for r in cw["materials"])),
                     _num(sum(r["t"] for r in cw["materials"]))] if cw["materials"] else None)
    for r in cw["materials"]:
        if r["note"]:
            doc.p(r["note"], italic=True)
    doc.h3("Остатки и огарки стальных сварочных электродов (9 19 100 01 20 5)")
    e = cw["electrodes"]
    doc.table("electrodes", [[_num(e["total"]), _num(e["pct"]), _num(e["density"]),
                              _num(e["m3"]), _num(e["t"])]] if e else [])
    doc.h3("Грунт, образовавшийся при проведении землеройных работ, не загрязненный "
           "опасными веществами (8 11 100 01 49 5)")
    s = cw["soil"]
    doc.table("soil_excess", [["Избыток грунта по ведомости", _num(s["m3"]), _num(s["density"]),
                               _num(s["m3"]), _num(s["t"])]] if s else [])
    doc.h3("Отходы (осадки) из выгребных ям (7 32 100 01 30 4)")
    cp = cw["cesspool"]
    doc.table("wc_constr", [[cp["people"], cp["shifts"], _num(cp["norm"]), _num(cp["density"]),
                             _num(cp["m3"]), _num(cp["t"])]] if cp else [])
    _waste_summary(doc, "wastes_constr", cw["summary"])
    if not cw["summary"]:
        doc.need("ведомость материалов, численность и сроки строительства (ПОС) — "
                 "расчёт отходов периода строительства")
    doc.h2(sec["waste"][1][1][1])
    doc.bullets([
        "организовать контроль за обращением с отходами на объекте",
        "минимизировать потери строительных материалов при выполнении работ",
        "незагрязнённые отходы песка, щебня, лом асфальтобетона использовать в работах "
        "по благоустройству территории",
        "обеспечить своевременный централизованный вывоз строительных отходов",
        f"оборудовать места накопления отходов по {NPA['sanpin3684']}, соблюдать срок "
        "накопления не более 11 месяцев",
        "заключить договоры на передачу отходов I–IV класса с организациями, имеющими "
        "лицензию на соответствующий вид деятельности",
    ], intro=f"Для снижения воздействия строительных отходов предусматриваются мероприятия{typical}:")
    doc.h2(sec["waste"][1][2][1])
    ow = operation_wastes(ctx)
    doc.p("Основными источниками образования отходов в период эксплуатации являются: "
          "жизнедеятельность сотрудников и посетителей, уборка территории, замена ламп "
          "и фильтров, обслуживание очистных сооружений." + typical)
    doc.h3("Лампы, утратившие потребительские свойства")
    doc.p("Лотх = Л1 · Т / К, где Л1 — количество работающих ламп; Т — время работы "
          "лампы в год, ч; К — ресурс лампы, ч.")
    doc.table("lamps", [[r["n"], r["name"], _num(r["count"]), _num(r["life_h"]), _num(r["hours"]),
                         _num(r["replaced"]), _num(r["mass_kg"]), _num(r["t"]), _num(r["m3"]),
                         _num(r["density"])] for r in ow["lamps"]])
    doc.h3("Отходы, рассчитанные по нормативам накопления")
    doc.p("М = N · n · ρ, где N — расчётное количество (сотрудников, мест, м2 площади, "
          "машино-мест); n — норматив накопления, м3/год на единицу (по региональным "
          "нормативам накопления ТКО); ρ — плотность отхода, т/м3.")
    doc.table("tko_oper", [[r["n"], f"{r['name']} ({_fkko(r['fkko'])})" if r["fkko"] else r["name"],
                            f"{_num(r['norm'])} {r['norm_unit']}/{r['count_unit'] or 'ед.'}",
                            f"{_num(r['count'])} {r['count_unit']}", _num(r["density"]),
                            _num(r["t"]), _num(r["m3"])] for r in ow["norm"]])
    for r in ow["norm"]:
        if r["note"]:
            doc.p(r["note"], italic=True)
    _waste_summary(doc, "wastes_oper", ow["summary"])
    doc.h2(sec["waste"][1][3][1])
    doc.bullets([
        f"раздельное накопление отходов по видам и классам опасности в местах, "
        f"оборудованных по {NPA['sanpin3684']}",
        "передача ТКО региональному оператору по договору; отходов I–IV класса — "
        "лицензированным организациям",
        f"оформление паспортов отходов I–IV класса ({act_on('passport', day)}), ведение учёта "
        f"({act_on('accounting', day)})",
        "соблюдение предельных сроков накопления (не более 11 месяцев)",
        "контроль мест накопления в рамках ПЭК",
    ], intro=f"Для снижения воздействия отходов в период эксплуатации предусматриваются мероприятия{typical}:")

    # 10. Затраты
    doc.h1(sec["costs"][0])
    pay = costs(ctx)
    # ЗП-5 П4-2: табл. 10.1.1 — по ИЗАВ стадии «строительство» тем же расчётом
    # декларации (ставка года, индексация, доп. коэффициент, Кот площадки);
    # раньше — только extra.oos.construction по ставке без индексации
    build = stage_air_pay(ctx, ss.STAGE_BUILD, pay)
    # Х-275 / ЗП-5 П4-3: табл. 10.1.2 — по ИЗАВ стадии «эксплуатация», если
    # сводка отчётной стадии — не эксплуатация (стройка, «все» с ИЗАВ стройки)
    oper = stage_air_pay(ctx, ss.STAGE_OPER, pay)
    # ЗП-6 SRC-2: ставки — по году так же, как расчёт (2026+ — № 2409-р, 2025 —
    # № 1852-р × доп. коэффициент, раньше — ПП № 913 × индексация), коэффициент
    # — из строк платы (раньше за 2024 абзац называл ставки 2025 года × 1,045)
    scheme = _rates_scheme(ctx)
    # падеж: «по ставкам, утверждённым распоряжением …» (раньше «по ставкам
    # распоряжение …»); год вне справочника — «не рассчитан» без акта
    # строки платы абзаца — одни для абзаца, списка литературы и пробела о
    # редакции (_rate_lines; ревью ЗП-10 OS)
    rate_lines = _rate_lines(ctx, pay, build, oper)
    doc.p(_rates_sentence(scheme, rate_lines)
          + ("" if scheme.get("out") else
             " Расчёт является ориентировочным по данным проектной документации; в расчёт заложены "
             "максимально возможные выбросы и максимальное количество отходов, направляемых на "
             "размещение."))
    out_year = bool(scheme.get("out"))
    if out_year:
        doc.need("плата не рассчитана — " + scheme["out_text"])
    # М9-62 / М9-63: редакция или акт о ставках позже даты тома — пометка
    # черновика (та же строка, что в gaps())
    for g in (rates_edition_gap(ctx, rate_lines), rates_late_gap(ctx, rate_lines)):
        if g:
            doc.need(g)

    def pay_total(value) -> str:
        # М8-24: год вне справочника ставок — плата не рассчитана: в итоге «—»,
        # а не «0» как рассчитанный ноль
        return "—" if out_year else _num(value)

    doc.h2(sec["costs"][1][0][1])
    for key, info, label in (("pay_air_constr", build, "Всего"), ("pay_air_oper", oper, "Итого")):
        # графа «код» — код вещества, а не ключ ставки («имя:…», ревью ЗП-4 DV № 2);
        # в таблице «от стационарных источников» — только Р1 (ПНГ — своей
        # таблицей 10.1.3), сумма строк = «Итого» = абзац (docs-3)
        prow = _pay_rows(info["lines"], info["codes"], draft, out=out_year)
        if not prow and info.get("png_only"):
            # ЗП-6 М5-18: в сводке одни строки ПНГ — от стационарных источников
            # (кроме ПНГ) выбросов нет; это не пробел данных
            prow = [["", "", PNG_ONLY_TEXT + " (ПНГ — табл. 10.1.3)", "", "", "", ""]]
        doc.table(key, prow, total=[label, "", "", "", "", "", pay_total(info["air"])]
                  if info["lines"] else None)
        _pay_notes(doc, info["lines"], info["codes"], draft, scheme=scheme)
        if not info["lines"] and not info.get("png_only"):
            doc.need(info["need"] or (OPER_AIR_NEED if info is oper else CONSTR_AIR_NEED))
        for note in info["notes"] if draft else []:
            doc.need(note)          # служебная пометка — только в черновике (и в gaps())
    png = build["png"] + oper["png"]
    png_codes = build["png_codes"] + oper["png_codes"]
    png_air = build["png_air"] + oper["png_air"]
    if png:
        doc.table("pay_air_oper", _pay_rows(png, png_codes, draft, out=out_year),
                  total=["Итого", "", "", "", "", "", pay_total(png_air)], number="10.1.3",
                  title="Расчет затрат за выбросы загрязняющих веществ в атмосферный воздух при "
                        "сжигании и (или) рассеивании попутного нефтяного газа")
        _pay_notes(doc, png, png_codes, draft, scheme=scheme)
    doc.h2(sec["costs"][1][1][1])
    doc.p(f"В соответствии со ст. 23 {NPA['fz89']} плательщиками платы при размещении ТКО "
          "являются региональные операторы; за отходы, передаваемые на утилизацию и "
          "обезвреживание, плата не вносится. Плата рассчитана только по отходам, "
          "направляемым на размещение.")
    wlines = [l for l in (pay.get("lines") or []) if l.medium == "waste"]
    wcodes = [str(l.code or "") for l in wlines]
    # ЗП-5 П4-R2: класс опасности — из ctx.wastes по коду ФККО (раньше пусто),
    # графа ставки — с коэффициентами (масса × ставка = сумма)
    wrow = _pay_rows(wlines, wcodes, draft, waste=True, hazard=lambda c: _waste_hazard(ctx, c),
                     out=out_year)
    if wlines:
        doc.table("pay_waste", wrow,
                  total=["Итого всего", "", "", "", "", "", pay_total(pay.get("waste") or 0)])
        _pay_notes(doc, wlines, wcodes, draft, waste=True, scheme=scheme)
    else:
        for i, r in enumerate(ow["summary"], start=1):
            wrow.append([i, r["name"], _fkko(r["fkko"]), r["hazard"] or "", _num(r["t"]), "-",
                         "0 (передаётся на утилизацию/обезвреживание/региональному оператору)"])
        doc.table("pay_waste", wrow,
                  total=["Итого всего", "", "", "", "", "", _num(pay.get("waste") or 0)] if wrow else None)
    # ЗП-5 П4-3: плата не рассчитана — в чистовике не число («0 руб.» читалось как
    # рассчитанный ноль), что нужно — пометка у таблицы (черновик) и gaps()
    # ЗП-6 М5-18: одни строки ПНГ — «выбросов нет», а не «не рассчитана»
    parts = [f"на период строительства — {_num(build['air'])} руб." if build["done"] else
             f"на период строительства — {PNG_ONLY_TEXT}" if build.get("png_only") else
             "на период строительства — не рассчитана (нет данных о валовых выбросах периода "
             "строительства, т)",
             f"на период эксплуатации — {_num(oper['air'])} руб./год" if oper["done"] else
             f"на период эксплуатации — {PNG_ONLY_TEXT}" if oper.get("png_only") else
             "на период эксплуатации — не рассчитана (нет данных о валовых выбросах периода "
             "эксплуатации, т/год)"]
    if png:
        parts.append("при сжигании и (или) рассеивании попутного нефтяного газа — "
                     f"{_num(png_air)} руб./год")
    parts.append(f"за размещение отходов — {_num(pay.get('waste') or 0)} руб./год")
    if out_year:
        # год вне справочника ставок: ставки не применялись — не «0 руб.» как
        # рассчитанный ноль (причина — в абзаце выше, gaps и черновике); фраза
        # своя (М8-24: раньше склеивалась с «… за выбросы» — «Ориентировочная
        # сумма платы за выбросы ставок платы на 2031 год … нет»)
        doc.p(f"Ориентировочная сумма платы не рассчитана: ставок платы на {scheme['year']} год "
              f"в справочнике программы нет.")
    else:
        doc.p("Ориентировочная сумма платы за выбросы " + "; ".join(parts) + ".")
    doc.need("сметная стоимость природоохранных мероприятий (очистные сооружения, "
             "шумозащита, озеленение) по сводному сметному расчёту")

    # 11. ПЭК
    doc.h1(sec["pek"][0])
    doc.p(f"В целях обеспечения выполнения мероприятий по охране окружающей среды "
          f"природопользователь обязан организовать производственный экологический "
          f"контроль (ст. 67 {NPA['fz7']}). Требования к программе ПЭК утверждены "
          f"{NPA['pr109']}. Периодичность и контролируемые параметры зависят от "
          f"категории объекта ({act_on('criteria', day)}).")
    doc.h2(sec["pek"][1][0][1])
    cat = pek.get("category") or (obj.category if obj and obj.category else "[требуется: категория]")
    doc.p(f"В период строительства объект предварительно относится к {cat} категории по "
          "степени негативного воздействия (продолжительность строительства более 6 "
          "месяцев). Контроль выбросов — расчётным методом по веществам, для которых "
          "приземная концентрация на границе участка превышает 0,1 ПДК; контроль "
          "акустического воздействия — инструментальный на границе жилой застройки; "
          "контроль почв — визуальный и химико-аналитический; контроль отходов — учёт "
          "движения и мест накопления." + typical)
    per = pek.get("periodicity") or "1 раз в год"
    doc.h2(sec["pek"][1][1][1])
    # ЗП-5 П4-R3: план ПЭК стройки — ИЗАВ стадии «строительство»
    # (extra.oos.construction.sources — только если их нет)
    prow = [[s.get("number", ""), s.get("name", ""), _code(p.get("code")), p.get("name", ""),
             _num(p.get("g_s")), per, "Расчётный / инструментальный"]
            for s in (bsrc or csrc) for p in (s.get("pollutants") or [])
            if isinstance(p, dict) and not sanitize.is_sum_group(p.get("code"))]
    doc.table("pek_air", prow)
    mon = _lst(pek, "monitoring") or [
        {"area": "Почвы", "points": "в пределах зоны работ", "kind": "отбор проб, "
         "по завершении строительства", "sample": "точечная/объединённая",
         "method": "ГОСТ 17.4.3.01", "components": "нефтепродукты, тяжёлые металлы, "
         "бенз(а)пирен, рН", "org": "аккредитованная лаборатория"},
        {"area": "Атмосферный воздух", "points": "граница жилой застройки",
         "kind": "по жалобам / 1 раз за период", "sample": "разовая",
         "method": "РД 52.04.186-89", "components": "NO2, CO, взвешенные вещества",
         "org": "аккредитованная лаборатория"},
        {"area": "Шум", "points": "граница жилой застройки", "kind": "1 раз за период",
         "sample": "замер", "method": "ГОСТ 23337", "components": "Lэкв, Lмакс",
         "org": "аккредитованная лаборатория"}]
    doc.table("pek_monitor", [[m.get("area", ""), m.get("points", ""), m.get("kind", ""),
                               m.get("sample", ""), m.get("method", ""), m.get("components", ""),
                               m.get("org", "")] for m in mon])
    # план ПЭК эксплуатации — только ИЗАВ стадии «эксплуатация» (раньше все
    # ИЗАВ: 6501 «Строительная техника» в ПЭК эксплуатации, ЗП-5 П4-R3)
    orow = [[s.get("number", ""), s.get("name", ""), _code(p.get("code")), p.get("name", ""),
             _num(p.get("g_s")), per, "Инструментальный / расчётный"]
            for s in _stage_sources(ctx, ss.STAGE_OPER, report)
            for p in (s.get("pollutants") or [])
            if isinstance(p, dict) and not sanitize.is_sum_group(p.get("code"))]
    doc.table("pek_oper", orow)
    doc.p("Программа ПЭК на период эксплуатации выпускается отдельным документом "
          "(ЭкоДок: «Разработка → Программа ПЭК»).")

    # 12. Аварийные ситуации (Выборжец, п. 11.6)
    doc.h1(sec["accidents"][0])
    doc.bullets([
        "пролив топлива и масел при заправке и работе техники — локализация сорбентом, "
        "сбор загрязнённого грунта и передача на обезвреживание",
        "пожар на строительной площадке/объекте — первичные средства пожаротушения, "
        "план эвакуации, уведомление надзорных органов",
        "аварийный сброс сточных вод при отказе КОС/ЛОС — накопительные ёмкости на "
        "двухсуточный объём, вывоз по договору",
        "переполнение мест накопления отходов — внеплановый вывоз",
    ], intro=f"Возможные аварийные ситуации и меры по минимизации последствий{typical}:")

    # 13. Выводы
    doc.h1(sec["conclusion"][0])
    doc.bullets([
        "воздействие на атмосферный воздух в период строительства и эксплуатации "
        "допустимо: приземные концентрации в расчётных точках не превышают ПДК "
        "(при подтверждении расчётом рассеивания)",
        "уровни шума на границе жилой застройки не превышают допустимых (при "
        "подтверждении акустическим расчётом)",
        "сброс сточных вод в водные объекты не предусмотрен; водоотведение — в "
        "централизованные сети / на очистные сооружения с вывозом",
        f"отходы: период строительства — {len(cw['summary'])} вид(ов), "
        f"{_num(sum(r['t'] for r in cw['summary']))} т; период эксплуатации — "
        f"{len(ow['summary'])} вид(ов), {_num(sum(r['t'] for r in ow['summary']))} т/год; "
        "все отходы передаются лицензированным организациям / региональному оператору",
        "при выполнении предусмотренных мероприятий намечаемая деятельность не окажет "
        "существенного негативного влияния на окружающую среду",
    ], intro="По результатам оценки воздействия:")

    # Список литературы
    doc.h1(sec["refs"][0], numbered=False)
    # GEN6-1: акт о ставках — тот же, что в абзаце раздела 10 и в расчёте
    # (те же строки платы rate_lines — ревью ЗП-10 OS)
    for i, r in enumerate(_references(ctx, rate_lines), start=1):
        doc.p(f"{i}. {r}")
    # DOCS7-6: акт, принятый позже даты тома, не печатается; прежнего акта в
    # реестре нет — не выдумываем, справка только в черновике
    dropped = references_dropped(doc_day(ctx)) if draft else []
    if dropped:
        doc.p("Справка: в список не включены акты, принятые позже даты тома "
              f"({doc_day(ctx):%d.%m.%Y}): "
              + "; ".join(r.split(" «")[0].rstrip(".") for r in dropped)
              + " — при необходимости впишите акт, действовавший на дату тома.", italic=True)

    # Приложения
    doc.h1(sec["appendices"][0], numbered=False)
    doc.p("Приложения текстовая часть", bold=True)
    # перечень приложений: в черновике — что вложить, в чистовике — только
    # названия (без «— —» на месте снятой пометки, ревью F1 № 1)
    for i, a in enumerate(APPENDICES_TEXT, start=1):
        doc.p(f"Приложение {i}. {a}" + (" — [требуется: вложить документ]" if draft else ""))
    doc.p("Приложения графическая часть", bold=True)
    for i, a in enumerate(APPENDICES_GRAPHIC, start=1):
        doc.p(f"Приложение {i}. {a}" + (" — [требуется: чертёж из ПЗУ/УПРЗА]" if draft else ""))

    doc.p()
    # ЗБ-59: должность по данным (org_guard.head_title_for: у ИП —
    # «Индивидуальный предприниматель», не умолчание карточки «Генеральный
    # директор»); ФИО — head_fio (у ИП без руководителя — из наименования), в
    # родительном падеже — краткая форма в именительном (GEN7-1 / H-R5:
    # раньше «Кузнецова Ивана Сергеевича» как в карточке; пробел — в gaps())
    from ecodoc.core import org_guard
    fio, fio_gap = _head_fio_case(ctx)
    doc.p(f"{org_guard.head_title_for(ctx) or 'Руководитель'}\t\t_____________\t{fio}")
    if fio_gap and draft:
        doc.need(fio_gap)

    docx_base.strip_marks(doc.d, draft)        # чистовик — без «[требуется…]»
    out = Path(out_path)
    if site_notes and not draft and not out.name.startswith(docx_base.DRAFT_PREFIX):
        out = out.with_name(docx_base.DRAFT_PREFIX + out.name)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.d.save(out)
    if site_notes and not draft:
        docx_base.stamp_draft(out, " ".join(site_notes))
    return out


def _dispersion_block(doc: _Doc, d: dict, suffix: str) -> None:
    """Расчётные точки, исключённые вещества и концентрации (УПРЗА) — таблицы
    5.1.1.4–5.1.1.6 / 5.2.3–5.2.5. Считать рассеивание сами не беремся —
    экспертиза требует аттестованную УПРЗА."""
    period = "строительства" if suffix == "constr" else "эксплуатации"
    doc.p(f"Расчёт рассеивания выполнен по {NPA['mrr2017']} в УПРЗА «Эколог» с учётом "
          f"фоновых концентраций; расчётные точки приняты на границе ближайшей жилой "
          f"застройки. Результаты и карты рассеивания — Приложение {6 if suffix == 'constr' else 8}.")
    pts = _lst(d, "points")
    if suffix == "constr":
        doc.table("points_constr", [[p.get("code", ""), _num(p.get("x")), _num(p.get("y")),
                                     _num(p.get("h")), p.get("type", "")] for p in pts])
    else:
        doc.table("points_oper", [[_num(p.get("x")), _num(p.get("y")), _num(p.get("h")),
                                   p.get("type", ""), p.get("comment", "")] for p in pts])
    doc.table(f"skip_{suffix}", [[_code(s.get("code")), s.get("name", ""), _num(s.get("sum"))]
                                 for s in _lst(d, "skip")])
    conc = _lst(d, "concentrations")
    doc.table(f"conc_{suffix}", [[_code(c.get("code")), c.get("name", ""),
                                  ", ".join(_num(v) for v in (c.get("values") or []))]
                                 for c in conc])
    if conc:
        try:
            mx = max(Decimal(str(v).replace(",", ".")) for c in conc
                     for v in (c.get("values") or []))
            verdict = ("не превышают" if mx <= 1 else "ПРЕВЫШАЮТ")
            doc.p(f"Максимальные приземные концентрации в расчётных точках на период "
                  f"{period} {verdict} ПДК м.р. (максимум {_num(mx)} ПДК).")
        except Exception:
            pass
    else:
        doc.need(f"результаты расчёта рассеивания на период {period} "
                 f"(УПРЗА) — концентрации в расчётных точках")


# где печатается ФИО руководителя (слова пробела о падеже, approver.head_fio)
HEAD_FIO_WHERE = "в подписи раздела ООС"


def _head_fio_case(ctx: ReportContext) -> tuple[str, str]:
    """ФИО руководителя организации в подписи тома и пробел о падеже —
    общее правило approver.head_fio (GEN7-1 / H-R5: одно для всех
    документов с подписью руководителя): ФИО карточки
    (Organization.head_fio) в родительном падеже — краткая форма в
    именительном («Кузнецов И.С.») и строка «… приведено к …» для gaps();
    падеж неоднозначен — ФИО как в карточке и строка «проверьте падеж»; в
    именительном — как есть, без строки. Подпись тома — руководителя
    юрлица (как должность head_title_for): подписант филиала extra.approver
    сюда не подставляется."""
    from ecodoc.core import approver
    fio = str(getattr(ctx.organization, "head_fio", "") or "")
    if not fio.strip():
        return fio, ""
    printed, gap = approver.head_fio(None, HEAD_FIO_WHERE, fio)
    return (printed or fio), gap


GROUPS_NOTE = ("Группы суммации (справочно; в «Всего веществ» не входят — масса группы учтена "
               "кодами веществ группы): ")


def _groups_note(doc: _Doc, groups: list[dict], draft: bool) -> None:
    """DOCS7-1: группы суммации стадии (_air_groups) — после итога табл.
    5.1.1.3 / 5.2.2 справочно, без участия в «Всего веществ» по т/год и г/с;
    М7-47: группа, записанная у ИЗАВ как вещество, — в черновике справка
    (не «[требуется: …]» и не пробел gaps())."""
    from ecodoc.core import num
    if not groups:
        return
    items = []
    for g in groups:
        vals = [f"{_num(v)} {unit}" for v, unit in ((num.to_decimal(g.get("g_s")), "г/с"),
                                                     (num.to_decimal(g.get("mass")), "т/год"))
                if v is not None]
        items.append(" ".join(x for x in (g["code"], f"«{g['name']}»" if g.get("name") else "") if x)
                     + (f" ({'; '.join(vals)})" if vals else ""))
    doc.p(GROUPS_NOTE + "; ".join(items) + ".", italic=True)
    where = [f"{g['code']} — {w}" for g in groups for w in g.get("where") or []]
    if draft and where:
        doc.p("Справка: группа суммации записана у источника как вещество (" + "; ".join(where)
              + ") — в сводку выбросов и плату не включена; её можно удалить из веществ "
                "источника.", italic=True)


def _waste_summary(doc: _Doc, key: str, rows: list[dict]) -> None:
    body = [[i, r["name"], _fkko(r["fkko"]), r["hazard"] or "", _num(r["t"]), _num(r["m3"]),
             r.get("handling") or "[требуется: вид обращения/получатель]"]
            for i, r in enumerate(rows, start=1)]
    by_class: dict = {}
    for r in rows:
        by_class.setdefault(r["hazard"], [Decimal(0), Decimal(0)])
        by_class[r["hazard"]][0] += Decimal(str(r["t"]))
        by_class[r["hazard"]][1] += Decimal(str(r["m3"]))
    for cls in sorted(k for k in by_class if k):
        body.append(["", f"Итого {cls} класса", "", "", _num(by_class[cls][0]),
                     _num(by_class[cls][1]), ""])
    doc.table(key, body, total=["", "Итого всего", "", "",
                                _num(sum(Decimal(str(r["t"])) for r in rows)),
                                _num(sum(Decimal(str(r["m3"])) for r in rows)), ""] if rows else None)


def _waste_hazard(ctx: ReportContext, code) -> str:
    """Класс опасности отхода табл. 10.2.1 — из ctx.wastes по коду ФККО (ЗП-5
    П4-R2: графа была пустой); отхода с классом нет — последняя цифра кода
    ФККО (по построению ФККО — класс опасности, 1–5), иначе пусто."""
    digits = "".join(ch for ch in str(code or "") if ch.isdigit())
    for w in ctx.wastes:
        if "".join(ch for ch in str(w.fkko_code or "") if ch.isdigit()) == digits and digits:
            cls = getattr(w, "hazard_class", None)
            if cls not in (None, "", 0):
                return str(cls)
    return digits[-1] if len(digits) == 11 and digits[-1] in "12345" else ""


def _fkko(code: str) -> str:
    """«73310001724» → «7 33 100 01 72 4» — как печатают в томах
    (core/docx_base.fkko_fmt; не код — как есть)."""
    from ecodoc.core import docx_base
    return docx_base.fkko_fmt(code)


__all__ = ["TITLE", "SECTIONS", "TABLES", "generate", "gaps", "media", "rows_air",
           "rows_water", "rows_waste", "costs", "construction_wastes",
           "operation_wastes", "section_titles", "stage_air_pay", "oper_air_pay",
           "constr_air_pay", "oper_air_masses"]
