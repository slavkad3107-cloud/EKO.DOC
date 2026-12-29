"""Агрегация справок-актов на отходы в движение (WasteFlow) + получателей.

Первичный ввод по отходам — список WasteAct (справки-акты): наименование,
ФККО, класс, масса, вид обращения (утилизация/обезвреживание/размещение/
хранение), перевозчик, приёмщик. Отсюда СЧИТАЮТСЯ все отходные формы: журнал
№1028, 2-ТП (отходы), кадастр, раздел отходов декларации.

Семантика для отходообразователя (акты — это ПЕРЕДАЧА отходов другим лицам):
образовано = сумма масс; всё передано; вид обращения задаёт, для чего передано
(утилизация/обезвреживание/захоронение/хранение); собственных размещения/
утилизации/обезвреживания нет (их делает получатель). Плату за размещение
эколог задаёт отдельно (placed_*), т.к. она зависит от договора/статуса ТКО.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP

from ecodoc.core.models import WasteAct, WasteFlow
from ecodoc.core.money import D


def _op(act: WasteAct) -> str:
    return (act.operation or "").strip().lower()


def norm_fkko(code) -> str:
    """ЭКО.DOC."""
    return re.sub(r"\D", "", str(code or ""))


def is_tko(fkko) -> bool:
    """ТКО — блок ФККО «7 3…» (единое определение для декларации/2-ТП/кадастра)."""
    return norm_fkko(fkko).startswith("73")










_RE_REGOP = re.compile(r"региональн\w*\s+оператор|\bрег(?:\.\s*|ионал\w*\s*)?оператор"
                       r"|оператор\w*\s+по\s+обращени[юя]\s+с\s+(?:тко|тв[её]рдыми\s+"
                       r"коммунальными)|оператор\w*\s+тко", re.I)


def is_regional_operator(act: WasteAct, role: str = "") -> bool:
    """Получатель по акту — региональный оператор (оператор ТКО)? role —
    роль контрагента по договору (parsers/waste_contracts._role); если она
    известна, решает она: «региональный оператор» — да, другая — нет."""
    if str(role or "").strip():
        return bool(re.search(r"региональн\w*\s+оператор", str(role), re.I))
    return bool(_RE_REGOP.search(f"{act.receiver or ''} {act.operation or ''}"))


def transfer_kind(op: str) -> str:
    """Назначение передачи по тексту операции акта: burial/storage/util/
    neutral/processing или '' — не распознано (тогда масса остаётся только
    в transferred, а форма 2-ТП не может разнести её по графам 15–23)."""
    op = (op or "").lower()
    if "захорон" in op or "размещ" in op:
        return "burial"
    if "хранени" in op:
        return "storage"
    if "утилиз" in op or "рецикл" in op:
        return "util"
    if "обезвреж" in op:
        return "neutral"
    if "обработ" in op or "сортиров" in op:
        return "processing"
    return ""


_RE_DATE = re.compile(r"\b(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{2,4})\b")
_RE_DATE_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")


_MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма[йяею]": 5, "июн": 6,
           "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11,
           "декабр": 12}
_RE_QUARTER = re.compile(r"\b(\d)\s*[-–]?\s*(?:й\s*)?кв(?:\.|артал)?\w*\s*(\d{2,4})?", re.I)
_RE_MONTH_YEAR = re.compile(r"\b(\d{1,2})[./](\d{4})\b")
_RE_YEAR = re.compile(r"\b(20\d{2})\b")
_ROMAN_Q = {"i": 1, "ii": 2, "iii": 3, "iv": 4}


def parse_period(text) -> tuple[int, int, int]:
    """(год, квартал, месяц) из даты ИЛИ текста периода; 0 — неизвестно.

    В справках операторов период пишут как угодно: «15.03.2025», «2025-03-15»,
    «3 кв 25», «III квартал 2024», «март 2025», «03.2025», «2025». Всё это —
    один и тот же смысл «к какому периоду отнести массу», поэтому разбор
    единый, и разбивка по годам/кварталам/месяцам строится из него."""
    s = str(text or "").strip().lower().replace("ё", "е")
    if not s:
        return 0, 0, 0
    m = _RE_DATE_ISO.search(s) or _RE_DATE.search(s)
    if m:
        from datetime import date
        y, mo, day = map(int, m.groups())
        if m.re is _RE_DATE:
            day, y = y, day
        if y < 100:
            y += 2000
        try:
            date(y, mo, day)
        except ValueError:
            return 0, 0, 0
        return y, (mo - 1) // 3 + 1, mo
    m = _RE_QUARTER.search(s)
    if m and 1 <= int(m.group(1)) <= 4:
        q = int(m.group(1))
        y = int(m.group(2)) if m.group(2) else 0
        if 0 < y < 100:
            y += 2000
        return y, q, 0
    rm = re.search(r"\b(iv|iii|ii|i)\s*кв", s)
    if rm:
        y = _RE_YEAR.search(s)
        return (int(y.group(1)) if y else 0), _ROMAN_Q[rm.group(1)], 0
    m = _RE_MONTH_YEAR.search(s)
    if m and 1 <= int(m.group(1)) <= 12:
        mo, y = int(m.group(1)), int(m.group(2))
        return y, (mo - 1) // 3 + 1, mo
    for stem, mo in _MONTHS.items():
        if re.search(r"\b" + stem + r"[а-я]*\b", s):
            y = _RE_YEAR.search(s)
            return (int(y.group(1)) if y else 0), (mo - 1) // 3 + 1, mo
    y = _RE_YEAR.search(s)
    return (int(y.group(1)) if y else 0), 0, 0


def act_period(act: WasteAct) -> tuple[int, int, int]:
    """(год, квартал, месяц) акта: явные поля главнее, иначе разбор даты."""
    y, q, mo = int(act.year or 0), int(act.quarter or 0), int(act.month or 0)
    if y or q or mo:
        if not 1 <= mo <= 12:
            mo = 0
        if not 1 <= q <= 4:
            q = 0
        if mo:
            q = (mo - 1) // 3 + 1
        return y, q, mo
    return parse_period(act.date)


def period_label(act: WasteAct) -> str:
    """«15.03.2025» / «март 2025» / «3 кв 2025» / «2025» / «без периода»."""
    y, q, mo = act_period(act)
    d = str(act.date or "").strip()
    if _RE_DATE.search(d) or _RE_DATE_ISO.search(d):
        return d
    names = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль",
             "август", "сентябрь", "октябрь", "ноябрь", "декабрь"]
    if mo:
        return f"{names[mo - 1]} {y or ''}".strip()
    if q:
        return f"{q} кв {y or ''}".strip()
    if y:
        return str(y)
    return "без периода"


def act_year_month(act: WasteAct):
    """(год, месяц) акта — из полей периода или даты; None — если нет."""
    y, _q, mo = act_period(act)
    return (y or None), (mo or None)


def act_year_quarter(act: WasteAct):
    """(год, квартал) акта — из полей периода или даты (act_period); (None,
    None) — если года нет. Квартал — и у акта «за 2 квартал 2026» без месяца
    (волна ЗП-1, ревью ПЛ-16: квартал брался только из месяца, такой акт
    попадал в aggregate_acts за КАЖДЫЙ квартал года и ни в один квартал
    period_breakdown — грунт 350 т за 2 кв. ложился в движение 3 кв.)."""
    yr, q, mon = act_period(act)
    if not yr:
        return None, None
    if mon and not q:
        q = (mon - 1) // 3 + 1
    return yr, (q or None)


def _in_period(act: WasteAct, year, quarter) -> bool:
    """Попадает ли акт в отчётный период — ОДИН отбор для движения отходов
    (aggregate_acts → журнал, 2-ТП (отходы), отчёт ПЭК) и факта по актам
    перечня отходов (waste_inventory.collect → fact_year: программа ПЭК, ТУ,
    инвентаризация) — ПЛ-221 (Х-57, Х-67 п. 2).

    Годовой период: акт своего года; акт без года — акт отчётного периода
    (ЗБ-3: так его считают и движение, и факт перечня). Квартальный период:
    квартал акта — из даты, а без даты — из периода акта (act_year_quarter:
    «2 квартал 2026» — только во 2-й квартал, а не в каждый); акт без даты и
    без квартала (нет года или только год) в квартальный отчёт не попадает —
    aggregate_acts называет его в предупреждениях (unassigned_quarter)."""
    if not year:
        return True
    ay, aq = act_year_quarter(act)
    if ay is None:


        return not quarter
    if ay != int(year):
        return False
    if quarter:
        return bool(aq) and int(aq) == int(quarter)
    return True


def _plain(v) -> str:
    """Масса обычной записью, без экспоненты и хвостовых нулей («350», «0,0000009»
    печаталось бы как 9e-07) — обёртка общего формата core.num.doc (ПЛ-226)."""
    from ecodoc.core import num
    return num.doc(D(v))


def act_in_period(act: WasteAct, year, quarter=None) -> bool:
    """Публичное имя отбора актов отчётного периода (_in_period) — для факта
    по актам вне движения (waste_inventory.collect: fact_year)."""
    return _in_period(act, year, quarter)


def report_period(ctx) -> tuple:
    """(год, квартал) отчётного периода базы: ctx.period.year / quarter;
    None — не задан."""
    per = getattr(ctx, "period", None)
    return (getattr(per, "year", None) or None), (getattr(per, "quarter", None) or None)


def unassigned_quarter(act: WasteAct, year, quarter) -> bool:
    """Акт не попал в квартальный отчёт только потому, что его квартал не
    определён (нет даты и квартала; год — отчётный или не указан)."""
    if not (year and quarter):
        return False
    ay, aq = act_year_quarter(act)
    return (ay is None or ay == int(year)) and not aq











CARRIER_RULE_KEY = "waste_carrier_acts"
_FINAL_KINDS = ("burial", "storage", "util", "neutral", "processing")


def carrier_rule(ctx) -> str:
    """Правило актов перевозчика для базы: «skip» (умолчание (б)) или «sum»
    (ctx.extra[CARRIER_RULE_KEY] = «sum» / «в» / false — ответ (в): как
    раньше, каждый акт в сумме)."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    v = extra.get(CARRIER_RULE_KEY)
    if v is False or str(v or "").strip().lower() in ("sum", "в", "(в)", "false", "0", "нет"):
        return "sum"
    return "skip"


def _receiver_key(a: WasteAct) -> str:
    return re.sub(r"\s+", " ", str(a.receiver or "")).strip().lower().replace("ё", "е")


def carrier_duplicates(acts: list[WasteAct]) -> dict[int, WasteAct]:
    """Акты, похожие на акт перевозчика при акте полигона на тот же отход:
    {id(акт без конечного вида обращения): парный акт}. Пара — один период
    (act_year_quarter: год и квартал, без квартала — год), один norm_fkko,
    равная масса (|Δ| ≤ _ACT_EPS), разные получатели; у одного акта
    transfer_kind пусто (нет конечного вида: «транспортирование» или пусто;
    ТКО региональному оператору — не перевозчик), у другого — захоронение /
    размещение, хранение, утилизация, обезвреживание или обработка. Один
    акт с видом обращения закрывает один акт перевозчика."""
    groups: dict[tuple, list] = {}
    for a in acts:
        code = norm_fkko(a.fkko_code)
        if not code or not D(a.mass):
            continue
        groups.setdefault((code,) + tuple(act_year_quarter(a)), []).append(a)
    out: dict[int, WasteAct] = {}
    for (code, *_per), items in groups.items():
        if len(items) < 2:
            continue
        finals = [a for a in items if transfer_kind(_op(a)) in _FINAL_KINDS]
        carriers = [a for a in items if not transfer_kind(_op(a))
                    and not (is_tko(code) and is_regional_operator(a))]
        used: set = set()
        for c in carriers:
            for f in finals:
                if id(f) in used or _receiver_key(c) == _receiver_key(f):
                    continue
                if abs(D(c.mass) - D(f.mass)) <= _ACT_EPS:
                    out[id(c)] = f
                    used.add(id(f))
                    break
    return out


def aggregate_acts(acts: list[WasteAct], year=None, quarter=None,
                   warnings: list[str] | None = None,
                   carrier: str = "skip") -> tuple[list[WasteFlow], list[dict]]:
    """Свернуть акты по ФККО в список WasteFlow + список получателей (для
    Приложения 3 журнала №1028, кадастра, формы III кат.).

    Если задан year (и quarter) — учитываются только акты этого периода
    (_in_period: в годовой отчёт акт без года входит, в квартальный — нет).
    В warnings (если передан список) дописываются предупреждения — напр. акт
    без распознанного назначения передачи или акт, квартал которого не
    определён (в квартальный отчёт не включён), чтобы масса не терялась
    молча.

    Х-204: акт без конечного вида обращения, совпадающий по коду, массе и
    периоду с актом другого получателя (carrier_duplicates — возможно, акт
    перевозчика), в сумму и получателей не идёт, в warnings — сомнение;
    carrier=«sum» (carrier_rule базы, ответ (в)) — каждый акт в сумме."""
    by_code: dict[str, WasteFlow] = {}
    order: list[str] = []
    receivers: list[dict] = []
    seen_recv: set = set()
    dups = carrier_duplicates(acts) if carrier != "sum" else {}

    for a in acts:
        if not _in_period(a, year, quarter):
            if warnings is not None and unassigned_quarter(a, year, quarter):
                code = norm_fkko(a.fkko_code)
                warnings.append(
                    f"акт {period_label(a)} «{a.name or ''}» ({code or 'без кода'}), "
                    f"{_plain(a.mass)} т: квартал не определён (нет даты и квартала) — "
                    f"в отчёт за {quarter} кв. {year} не включён; укажите дату или период акта")
            continue
        twin = dups.get(id(a))
        if twin is not None:
            if warnings is not None:
                warnings.append(
                    f"акт {period_label(a)} «{a.receiver or 'получатель не указан'}» "
                    f"({norm_fkko(a.fkko_code)}), {_plain(a.mass)} т совпадает по коду, массе и "
                    f"периоду с актом «{twin.receiver or 'получатель не указан'}» — возможно, акт "
                    "перевозчика; в сумму не включён; если это отдельная передача — укажите вид "
                    "обращения в акте")
            continue
        code = norm_fkko(a.fkko_code)
        if not code and not a.name:
            continue


        key = code or (a.name or "").strip().lower()
        w = by_code.get(key)
        if w is None:
            w = WasteFlow(fkko_code=code, name=a.name, hazard_class=a.hazard_class)
            by_code[key] = w
            order.append(key)
        m = D(a.mass)
        op = _op(a)
        w.generated += m
        w.transferred += m
        regop = is_tko(code) and is_regional_operator(a)
        kind = transfer_kind(op)
        if regop:



            pass
        elif kind == "burial":
            w.transferred_burial += m
        elif kind == "storage":
            w.transferred_storage += m
        elif kind == "util":
            w.transferred_util += m
        elif kind == "neutral":
            w.transferred_neutral += m
        elif kind == "processing":
            w.transferred_processing += m
        elif warnings is not None:



            warnings.append(
                f"акт {a.date or 'без даты'} «{a.name}» ({code or 'без кода'}), "
                f"{_plain(m)} т: не указано назначение передачи "
                f"(операция «{a.operation or ''}» — ожидается утилизация/"
                "обезвреживание/захоронение/хранение/обработка); в 2-ТП "
                "масса не разнесена по графам 15–23")


        if a.receiver:
            rk = (code, a.receiver)
            if rk not in seen_recv:
                seen_recv.add(rk)
                receivers.append({
                    "fkko": code, "receiver": a.receiver, "inn": a.receiver_inn,
                    "license": a.license, "carrier": a.carrier,
                    "operation": a.operation, "mass": 0.0,
                    "regional_operator": bool(is_regional_operator(a))})
            rec = next(r for r in receivers
                       if r["fkko"] == code and r["receiver"] == a.receiver)
            rec["mass"] = float(D(rec.get("mass") or 0) + m)

    wastes = [by_code[k] for k in order]
    return wastes, receivers


def period_breakdown(acts: list[WasteAct], year=None, carrier: str = "skip") -> dict:
    """Распределение массы актов по кварталам/месяцам за год + всего.
    Возвращает {'quarters': {1..4: т}, 'months': {1..12: т}, 'total': т,
    'no_date': т, 'carrier_skipped': т}. Для отображения в отчёте приёма
    («разнести по периодам»).

    Акт-двойник перевозчика (carrier_duplicates) — как в aggregate_acts: при
    carrier ≠ «sum» (carrier_rule базы) в разбивку не входит, его масса
    (за год year или без года) — в 'carrier_skipped'."""
    quarters = {q: D(0) for q in (1, 2, 3, 4)}
    months = {mn: D(0) for mn in range(1, 13)}
    total = D(0)
    no_date = D(0)
    skipped = D(0)
    dups = carrier_duplicates(acts) if carrier != "sum" else {}
    for a in acts:
        ay, aq = act_year_quarter(a)
        m = D(a.mass)
        if id(a) in dups:
            if ay is None or not year or ay == int(year):
                skipped += m
            continue
        if ay is None:
            no_date += m
            continue
        if year and ay != int(year):
            continue
        total += m
        if aq:
            quarters[aq] += m
        mo = _RE_DATE.search(str(a.date or ""))
        if mo:
            mon = int(mo.group(2))
            if 1 <= mon <= 12:
                months[mon] += m
    return {"quarters": {q: float(v) for q, v in quarters.items()},
            "months": {mn: float(v) for mn, v in months.items() if v},
            "total": float(total), "no_date": float(no_date),
            "carrier_skipped": float(skipped)}



_ACT_FIELDS = ("generated", "transferred", "transferred_util",
               "transferred_neutral", "transferred_storage",
               "transferred_burial", "transferred_processing")


def _flow_key(w: WasteFlow) -> str:
    """Ключ слияния: нормализованный ФККО, а для позиций без кода — имя
    (тот же ключ, что в aggregate_acts — иначе безкодовые позиции дублируются)."""
    return norm_fkko(w.fkko_code) or (w.name or "").strip().lower()


def _project_flows(wastes, mapping, project):
    """Сложить направления только у рассчитанных актов после замены их кодов.

    Разные исходные коды могут соответствовать одному проектному. Два прохода
    _merge_flows с тем же ключом записывали в обе строки последний акт.
    Движение пользователя и первичные коды актов здесь не меняются.
    """
    totals = {}
    for flow in wastes:
        target = mapping.get(norm_fkko(flow.fkko_code))
        if target:
            flow.fkko_code = target
        key = _flow_key(flow)
        if key not in totals:
            totals[key] = flow
        else:
            total = totals[key]
            for field in _ACT_FIELDS:
                setattr(total, field, D(getattr(total, field)) + D(getattr(flow, field)))
    for code in set(mapping.values()).intersection(totals):
        totals[code].name = project.get(code) or totals[code].name
    return list(totals.values())


def _refresh_act_volumes(ctx, mapping, warnings):
    """Восстановить производное поле формы, не выводя его происхождение из чисел."""
    from ecodoc.core.waste_periods import norm_values, oos_norm

    densities = {}
    for i, act in enumerate(ctx.waste_acts, 1):
        if getattr(act, "volume_auto", False) is not True:
            continue
        code = norm_fkko(act.fkko_code)
        project = mapping.get(code, code)
        if project not in densities:
            densities[project] = norm_values(oos_norm(ctx, project) or {})[2]
        rho = D(act.density) or densities[project]
        if D(act.mass) > 0 and rho > 0:
            act.volume_m3 = (D(act.mass) / rho).quantize(D("0.001"), rounding=ROUND_HALF_UP)
        else:
            act.volume_m3 = D(0)
            warnings.append(f"Акт {i} ({code}). Объём не рассчитан. Проверьте массу и плотность.")


def _manual_act_fields(ctx) -> dict[int, set[str]]:
    """Источник привязан к позиции до сортировки. Одинаковый ФККО не означает одну строку."""
    prov = getattr(ctx, "provenance", None)
    if not isinstance(prov, dict) or not any(str(k).startswith("wastes[") for k in prov):
        return {}
    from ecodoc.intake.candidates import parse_key
    from ecodoc.intake.insight import _user_rec_for_position
    rows = {}
    for w in ctx.wastes:
        rows.setdefault(norm_fkko(w.fkko_code), []).append(w)
    result = {}
    for key, rec in prov.items():
        if not isinstance(rec, dict) or rec.get("by") not in ("user", "user-accepted"):
            continue
        coll, sel, field = parse_key(str(key))
        if coll != "wastes" or field not in _ACT_FIELDS:
            continue
        for i, w in enumerate(rows.get(norm_fkko(sel.get("fkko")), [])):
            if not _user_rec_for_position(rec, i, w.name):
                continue
            if "value" in rec:
                try:
                    if D(rec["value"]) != D(getattr(w, field)):
                        continue
                except ValueError:
                    continue
            result.setdefault(id(w), set()).add(field)
    return result


def _merge_flows(existing: list[WasteFlow], computed: list[WasteFlow],
                 fold: dict, manual: dict, warnings: list[str]) -> list[WasteFlow]:
    """Слить рассчитанное из актов движение с существующим (ручным/из журналов).

    Из актов берутся только их поля (_ACT_FIELDS); остальное — остатки на
    начало/конец, размещено (лимит/сверх), принято, обработано, утилизировано
    собственными силами, описательные поля — сохраняется из существующей
    позиции с тем же ФККО (иначе ручной ввод стирался бы при каждой загрузке).
    Ручные позиции без актов остаются как есть."""
    by_key = {}
    for w in existing:
        key = _flow_key(w)


        rec = (fold or {}).get(key)
        if key not in by_key or (_equals_fold(w, rec) and not _equals_fold(by_key[key], rec)):
            by_key[key] = w
    out: list[WasteFlow] = []
    seen: set = set()
    for c in computed:
        k = _flow_key(c)
        prev = by_key.get(k)
        if prev is not None:
            for f in _ACT_FIELDS:
                if f in manual.get(id(prev), ()) and D(getattr(prev, f)) != D(getattr(c, f)):
                    label = {"generated": "образовано", "transferred": "передано",
                             "transferred_util": "передано на утилизацию",
                             "transferred_processing": "передано на обработку",
                             "transferred_storage": "передано на хранение",
                             "transferred_burial": "передано на захоронение",
                             "transferred_neutral": "передано на обезвреживание"}[f]
                    warnings.append(f"«{prev.name}» ({k}), {label}: вручную указано "
                                    f"{_plain(getattr(prev, f))} т, по актам {_plain(getattr(c, f))} т. "
                                    "Сохранено ручное значение. Сверьте движение с актами.")
                    continue
                setattr(prev, f, getattr(c, f))
            if not prev.name and c.name:
                prev.name = c.name
            if not norm_fkko(prev.fkko_code) and c.fkko_code:
                prev.fkko_code = c.fkko_code
            out.append(prev)
        else:
            out.append(c)
        seen.add(k)




    out.extend(w for w in existing
               if _flow_key(w) not in seen and (_has_data(w) or _described(w)))


    for w in existing:
        key = _flow_key(w)
        if key in seen and w is not by_key[key] and (id(w) in manual or not _act_only(w)):
            out.append(w)
    return out


def _described(w: WasteFlow) -> bool:
    """У позиции есть содержательное описание, а не пустая строка-заготовка."""
    return bool(norm_fkko(w.fkko_code) or (w.name or "").strip())


_DATA_FIELDS = ("accumulated_start", "accumulated_start_nakopl", "generated",
                "received", "processed", "used", "neutralized", "transferred",
                "transferred_processing", "transferred_util", "transferred_neutral",
                "transferred_storage", "transferred_burial", "placed_norm",
                "placed_over", "placed_storage", "placed_burial", "accumulated_end", "accumulated_end_nakopl")


def _has_data(w: WasteFlow) -> bool:
    """Есть ли в позиции хоть одна ненулевая масса."""
    return any(D(getattr(w, f, 0)) != 0 for f in _DATA_FIELDS)


RECEIVER_FOLD_KEY = "waste_receivers_fold"


def _update_receivers(extra: dict, computed: list) -> None:
    """Снять прежние значения из актов и дописать новые, сохранив ручные поля."""
    def key(r):


        fields = r.get("fields") if isinstance(r.get("fields"), dict) else {}
        original = r.get("act_fkko") or fields.get("act_fkko")
        return norm_fkko(r.get("fkko")), (r.get("receiver") or "").strip(), norm_fkko(original)

    previous = {key(r): r for r in extra.get(RECEIVER_FOLD_KEY) or [] if isinstance(r, dict)}
    incoming = {key(r): r for r in computed}
    old: dict[tuple, list] = {}
    for r in extra.get("waste_receivers") or []:
        if not isinstance(r, dict):
            continue
        k = key(r)
        prior = previous.pop(k, None)



        current = incoming.get(k)
        if (not prior and RECEIVER_FOLD_KEY not in extra and current
                and current.keys() <= r.keys() and r["mass"] == current["mass"]):
            prior = {"created": True, "fields": current}
        row = dict(r)
        if prior and isinstance(prior.get("fields"), dict):
            for f, v in prior["fields"].items():
                if f not in ("fkko", "receiver") and row.get(f) == v:
                    row.pop(f, None)
            if prior.get("created") and not row.keys() - {"fkko", "receiver"}:
                continue
        old.setdefault(k, []).append(row)

    result, trace = [], []
    for r in computed:
        matches = old.get(key(r))
        created = not matches
        row = {"fkko": r["fkko"], "receiver": r["receiver"]} if created else matches.pop(0)
        fields = {f: v for f, v in r.items() if f not in ("fkko", "receiver")
                  and row.get(f) in (None, "")}
        row.update(fields)
        result.append(row)
        trace.append({"fkko": r["fkko"], "receiver": r["receiver"], "fields": fields, "created": created})
    result.extend(r for rows in old.values() for r in rows)
    if result or "waste_receivers" in extra:
        extra["waste_receivers"] = result
    if trace:
        extra[RECEIVER_FOLD_KEY] = trace
    else:
        extra.pop(RECEIVER_FOLD_KEY, None)













_STOP_WORDS = {"отходы", "отход", "прочие", "прочий", "прочая", "при", "для",
               "или", "его", "её", "ими", "ином", "ее", "них", "виде", "практически",
               "неопасные", "неопасный", "незагрязненные", "незагрязненный",
               "загрязненный", "загрязненные", "опасными", "веществами",
               "малоопасные", "малоопасный", "образовавшийся", "образовавшиеся",
               "проведении", "проведения"}


_DISPUTED_MIN = 0.5


def _stems4(name: str) -> set[str]:
    """Основы слов (4 буквы) наименования без служебных слов."""
    words = re.findall(r"[а-яё]{4,}", str(name or "").lower().replace("ё", "е"))
    return {w[:4] for w in words if w not in _STOP_WORDS}


def _head_stem(name: str) -> str:
    """Основа первого содержательного слова («Грунт, образовавшийся…» → «грун»)."""
    for w in re.findall(r"[а-яё]{4,}", str(name or "").lower().replace("ё", "е")):
        if w not in _STOP_WORDS:
            return w[:4]
    return ""


def _same_group(a: str, b: str) -> bool:
    return (len(a) == 11 and len(b) == 11 and a != b
            and a[:4] == b[:4] and a[8:] == b[8:])


def _overlap(name_a: str, name_b: str) -> tuple[float, float]:
    """(доля общих основ в A, доля общих основ в B); (-1, -1) — имени нет."""
    sa, sb = _stems4(name_a), _stems4(name_b)
    if not sa or not sb:
        return -1.0, -1.0
    common = len(sa & sb)
    return common / len(sa), common / len(sb)


def fkko_group_match(code_a, name_a: str, code_b, name_b: str) -> bool:
    """Два разных кода ФККО описывают один отход площадки: одна группа
    (первые 4 знака — блок, тип, подтип: 8 11 1…), тот же класс (11-й знак)
    и то же агрегатное состояние (9–10 знаки), а наименование одного целиком
    «вложено» в другое — все содержательные основы меньшего имени есть в
    большем, большее делит с ним ≥ 60 % своих основ и первое содержательное
    слово общее («Грунт…землеройных работ» ⊂ «…грунта…открытых земляных работ»).
    При совпадении первых 6 знаков хватает одной общей основы. Одинаковые
    коды — не «совпадение по группе» (это один код).

    Прежнее «≥ 50 % общих основ без служебных слов» склеивало бумагу
    канцелярскую с упаковочным картоном, смет предприятия со сметом гаража,
    лом бетонных изделий с бетоном при ремонте (ревью зоны P № 3) — такие
    пары теперь лишь спорные (fkko_group_disputed): пометка без переноса массы."""
    a, b = norm_fkko(code_a), norm_fkko(code_b)
    if not _same_group(a, b):
        return False
    ra, rb = _overlap(name_a, name_b)
    if ra < 0:
        return a[:6] == b[:6]
    if a[:6] == b[:6]:
        return ra > 0
    return (max(ra, rb) == 1.0 and min(ra, rb) >= 0.6
            and _head_stem(name_a) == _head_stem(name_b))


def fkko_group_disputed(code_a, name_a: str, code_b, name_b: str) -> bool:
    """Та же группа ФККО и похожие, но не вложенные наименования (≥ 50 %
    общих основ меньшего имени): кандидат «проверьте, не один ли это отход»
    без переноса массы."""
    a, b = norm_fkko(code_a), norm_fkko(code_b)
    if not _same_group(a, b) or fkko_group_match(a, name_a, b, name_b):
        return False
    ra, rb = _overlap(name_a, name_b)
    return max(ra, rb) >= _DISPUTED_MIN


def active_oos_rows(ctx) -> list[dict]:
    """Решение «не добавлять» относится к строке, а не ко всему коду."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    return [x for x in extra.get("oos_wastes") or []
            if isinstance(x, dict) and x.get("decision") != "skip"]


def _oos_codes(ctx) -> dict[str, str]:
    """Коды отходов проектного документа (extra.oos_wastes) → наименование:
    только в них акт с другим кодом той же группы может быть свёрнут (ручные
    позиции ctx.wastes завода без ООС — не проект, по ним масса акта не
    переписывается; ревью зоны P № 3)."""
    out: dict[str, str] = {}
    for x in active_oos_rows(ctx):
        if len(norm_fkko(x.get("fkko"))) == 11:
            out.setdefault(norm_fkko(x.get("fkko")), str(x.get("name") or ""))
    return out


def _project_codes(ctx) -> dict[str, str]:
    """Коды отходов площадки → наименование: перечень ООС (extra.oos_wastes)
    и позиции ctx.wastes, которых нет среди кодов актов. Акт с кодом из этого
    перечня — свой отход, не переназначается."""
    act_codes = {norm_fkko(a.fkko_code) for a in (getattr(ctx, "waste_acts", None) or [])}
    out = _oos_codes(ctx)
    for w in getattr(ctx, "wastes", None) or []:
        c = norm_fkko(w.fkko_code)
        if len(c) == 11 and c not in act_codes:
            out.setdefault(c, str(w.name or ""))
    return out


def _foreign_acts(ctx) -> list:
    """Акты, чей код в перечне площадки (ООС + позиции не из актов)
    отсутствует — кандидаты на сверку с проектным кодом."""
    acts = getattr(ctx, "waste_acts", None) or []
    if not acts:
        return []
    project = _project_codes(ctx)
    keep = {norm_fkko(w.fkko_code) for w in (getattr(ctx, "wastes", None) or [])
            if not _act_only(w)}
    seen: set[str] = set()
    out = []
    for a in acts:
        code = norm_fkko(a.fkko_code)
        if len(code) != 11 or code in project or code in keep or code in seen:
            continue
        seen.add(code)
        out.append(a)
    return out


def act_code_map(ctx) -> dict[str, str]:
    """{код акта: код проектного отхода} для актов, чей код в перечне площадки
    отсутствует, но совпадает с отходом ПРОЕКТНОГО ДОКУМЕНТА (extra.oos_wastes)
    по группе ФККО и наименованию (fkko_group_match). Акт с кодом, который сам
    есть в ООС/перечне, не переназначается; без ООС (завод, ИП — ручной
    перечень) ничего не переназначается. Пусто — совпадений нет."""
    targets = _oos_codes(ctx)
    out: dict[str, str] = {}
    if not targets:
        return out
    for a in _foreign_acts(ctx):
        code = norm_fkko(a.fkko_code)
        hits = [(p, n) for p, n in targets.items()
                if fkko_group_match(code, a.name or "", p, n)]
        if len(hits) == 1:
            out[code] = hits[0][0]
    return out


def disputed_code_pairs(ctx, mapping: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """[(код акта, код проекта)] — пары одной группы ФККО с похожими, но не
    вложенными наименованиями (fkko_group_disputed): масса остаётся по коду
    акта, в сверке отходов — только пометка."""
    mapping = act_code_map(ctx) if mapping is None else mapping
    project = _project_codes(ctx)
    out = []
    for a in _foreign_acts(ctx):
        code = norm_fkko(a.fkko_code)
        if code in mapping:
            continue
        for p, n in project.items():
            if fkko_group_disputed(code, a.name or "", p, n):
                out.append((code, p))
    return out


_NOTE_FOLDED = ("код в акте отличается от кода в проекте (одна группа ФККО, то же "
                "наименование) — масса акта учтена по проектному отходу; сверьте код "
                "в акте и в проекте")
_NOTE_DISPUTED = ("код в акте и код в перечне одной группы ФККО, наименования похожи — "
                  "проверьте, не один ли это отход; масса учтена по коду акта (ничего "
                  "не переназначено)")


def code_candidates(ctx, mapping: dict[str, str] | None = None) -> list[dict]:
    """Пометки для сверки отходов: [{fkko, act_fkko, name, act_name, note,
    disputed}] — свёрнутые акты (act_code_map, масса по проектному коду) и
    спорные пары (disputed_code_pairs, масса по коду акта)."""
    mapping = act_code_map(ctx) if mapping is None else mapping
    project = _project_codes(ctx)
    names = {norm_fkko(a.fkko_code): str(a.name or "")
             for a in (getattr(ctx, "waste_acts", None) or [])}
    out = []
    for act_code, p in mapping.items():
        out.append({"fkko": p, "act_fkko": act_code, "name": project.get(p, ""),
                    "act_name": names.get(act_code, ""), "note": _NOTE_FOLDED,
                    "disputed": False})
    for act_code, p in disputed_code_pairs(ctx, mapping):
        out.append({"fkko": p, "act_fkko": act_code, "name": project.get(p, ""),
                    "act_name": names.get(act_code, ""), "note": _NOTE_DISPUTED,
                    "disputed": True})
    return out


def _act_only(w: WasteFlow) -> bool:
    """Позиция — только свёртка актов: ни одного поля, которого акт не даёт
    (остатки, размещение, описание)."""
    for f in _DATA_FIELDS:
        if f in _ACT_FIELDS:
            continue
        if D(getattr(w, f, 0)) != 0:
            return False
    return not any(str(getattr(w, f, "") or "").strip()
                    for f in ("origin", "aggregate_state", "composition", "payment_object",
                              "payment_source", "payment_oktmo", "payment_doc", "payment_file",
                              "payment_site_id", "payment_page", "payment_page_hash",
                              "industry", "waste_kind", "is_mining", "k_st"))


_ACT_EPS = D("0.000001")


def _act_totals(acts: list, year=None, quarter=None) -> list[dict]:
    """Значения полей актов (_ACT_FIELDS), которые записал бы пересчёт этих
    актов за период (year, quarter): сумма по всем свёрткам и каждая свёртка
    отдельно (акт с кодом акта и акт с проектным кодом — две свёртки)."""
    flows, _ = aggregate_acts(acts, year=year, quarter=quarter)
    if not flows:
        return []
    out = [{f: sum((D(getattr(w, f, 0)) for w in flows), D(0)) for f in _ACT_FIELDS}]
    if len(flows) > 1:
        out += [{f: D(getattr(w, f, 0)) for f in _ACT_FIELDS} for w in flows]
    return out


def _other_period_match(w: WasteFlow, acts: list) -> tuple | None:
    """Период (год, квартал), свёртке актов которого равны поля актов
    позиции (все _ACT_FIELDS): квартал акта, год акта или все периоды
    (None, None) — сначала самый узкий; None — не совпадает ни с одной
    (ЭКОДОК: грунт 350 т = акт «2 квартал 2026», записанный годовым
    пересчётом)."""
    cur = {f: D(getattr(w, f, 0)) for f in _ACT_FIELDS}
    quarters: list[tuple] = []
    years: list[tuple] = []
    for a in acts:
        ay, aq = act_year_quarter(a)
        if not ay:
            continue
        if aq and (ay, aq) not in quarters:
            quarters.append((ay, aq))
        if (ay, None) not in years:
            years.append((ay, None))
    for y, q in quarters + years + [(None, None)]:
        for tot in _act_totals(acts, y, q):
            if all(abs(cur[f] - tot[f]) <= _ACT_EPS for f in _ACT_FIELDS):
                return y, q
    return None


def _from_other_period(w: WasteFlow, acts: list) -> bool:
    """Поля актов позиции совпадают со свёрткой ЭТИХ актов за какой-либо
    период (_other_period_match)."""
    return _other_period_match(w, acts) is not None






FOLD_KEY = "waste_acts_fold"


def period_key(year, quarter=None) -> str:
    """Период свёртки для записи FOLD_KEY: «2026» (год), «2026-2» (квартал),
    «» — период не задан."""
    if not year:
        return ""
    return f"{int(year)}-{int(quarter)}" if quarter else str(int(year))


def _period_text(y, q) -> str:
    """«2 кв. 2026» / «2025 г.» / «все периоды» — период в предупреждении."""
    if y and q:
        return f"{q} кв. {y}"
    if y:
        return f"{y} г."
    return "все периоды"


def _fold_value(v) -> str:
    """Поле свёртки строкой — обычная десятичная запись, точка, без
    экспоненты («0.0000009», «350»)."""
    return format(D(v).normalize(), "f")


def _equals_fold(w: WasteFlow, rec) -> bool:
    """Поля актов позиции равны записи FOLD_KEY (все _ACT_FIELDS)."""
    if not isinstance(rec, dict):
        return False
    return all(abs(D(getattr(w, f, 0)) - D(rec.get(f) or 0)) <= _ACT_EPS for f in _ACT_FIELDS)


def _reset_out_of_period(flows: list[WasteFlow], computed: list[WasteFlow], acts: list,
                         mapping: dict, year, quarter, warnings: list,
                         fold: dict, manual: dict, resets: set) -> None:
    """Позиция, по которой акты есть, но не за отчётный период (ПЛ-221, Х-67
    п. 2; Х-100): _merge_flows переписывает только позиции, посчитанные за
    период, — масса прошлого пересчёта других актов оставалась в движении
    (при 3 кв. грунт 350 т по акту «за 2 квартал 2026»; при годовом 2026 —
    масса актов 2025 года) и уходила в журнал, 2-ТП (отходы) и декларацию.

    Поля актов (_ACT_FIELDS) — 0 ТОЛЬКО если они равны записи fold
    (ctx.extra[FOLD_KEY] — что apply_acts сам положил в позицию) и период
    записи — не отчётный; о снятой массе — предупреждение. Совпадение со
    свёрткой актов другого периода без такой записи (ручной ввод, база до
    этой правки) — значение остаётся, предупреждение-сомнение «… совпадает
    с актами за <период>; если это не ручной ввод — обнулите» (раньше в
    квартале обнулялось и ручное значение, случайно равное свёртке, — у
    движения нет признака «введено вручную»). Квартальный период: значение,
    ни с одной свёрткой не совпадающее, остаётся с предупреждением о
    расхождении (при каждом пересчёте); годовой — молча, как раньше (ревью
    ПЛ-221: ручное движение завода при акте прошлого года)."""
    if not year:
        return
    fold = fold if isinstance(fold, dict) else {}
    cur_period = period_key(year, quarter)
    done = {_flow_key(w) for w in computed}
    keys: dict[str, list] = {}
    for a in acts:
        code = norm_fkko(a.fkko_code)
        code = mapping.get(code, code)
        keys.setdefault(code or (a.name or "").strip().lower(), []).append(a)
    per = f"{quarter} кв. {year}" if quarter else f"{year} г."
    for w in flows:
        k = _flow_key(w)
        if k not in keys or k in done:
            continue
        was = {f: D(getattr(w, f, 0)) for f in _ACT_FIELDS if D(getattr(w, f, 0)) != 0}
        if not was:
            continue
        head = f"«{w.name or ''}» ({norm_fkko(w.fkko_code) or 'без кода'}): актов за {per} нет"
        mass = _plain(was.get("generated") or max(was.values()))
        rec = fold.get(k)
        if (isinstance(rec, dict) and str(rec.get("period") or "") != cur_period
                and id(w) not in manual and _equals_fold(w, rec)):
            for f in was:
                setattr(w, f, D(0))
                resets.add((id(w), f))
            fold.pop(k, None)
            if not any(unassigned_quarter(a, year, quarter) for a in keys[k]):
                warnings.append(
                    f"{head} — образовано/передано по актам за период 0 (было {mass} т "
                    "по актам другого периода)")
            continue
        match = _other_period_match(w, keys[k])
        if match is not None:
            warnings.append(
                f"{head}, а в движении {mass} т совпадает с актами за "
                f"{_period_text(*match)}; если это не ручной ввод — обнулите")
        elif quarter:
            warnings.append(
                f"{head}, а в движении {mass} т — это не масса актов другого периода "
                "(ручной ввод или журнал), значение оставлено; сверьте движение с актами "
                "за период")


def _retire_folds(ctx, computed: list[WasteFlow], fold: dict, manual: dict, warnings: list[str]) -> None:
    """Последний акт кода удалён, перенесён или исключён из расчёта.

    Код сам по себе не доказывает происхождение массы. Снимаем лишь поля,
    которые записал расчёт и которые с тех пор не менялись вручную.
    """
    stale = fold.keys() - {_flow_key(w) for w in computed}
    if not stale:
        return



    ai_values = set()
    prov = getattr(ctx, "provenance", None)
    if isinstance(prov, dict) and prov.get("ai_values"):
        from ecodoc.intake.insight import _AI_WASTE_FIELD, _dec_or_none
        for item in prov["ai_values"]:
            if not isinstance(item, dict) or not item.get("src"):
                continue
            match = _AI_WASTE_FIELD.match(str(item.get("field") or ""))
            if match:
                ai_values.add((norm_fkko(match[1]), match[2].lower(), _dec_or_none(item.get("value"))))
    by_code: dict[str, list] = {}
    for w in ctx.wastes:
        k = _flow_key(w)
        if k in stale:
            by_code.setdefault(k, []).append(w)
    for code, rows in by_code.items():
        rec = fold.get(code)
        if not isinstance(rec, dict):
            continue

        matches = [w for w in rows if len(rows) == 1 or _equals_fold(w, rec)]
        if len(matches) != 1:
            warnings.append(f"Код {code}: несколько строк, проверьте прежние массы по удалённым актам.")
            continue
        w = matches[0]
        for field in _ACT_FIELDS:
            value = D(getattr(w, field))
            if not value or field not in rec or value != D(rec[field]):
                continue
            if field not in manual.get(id(w), ()) and (code, field, value) not in ai_values:
                setattr(w, field, D(0))
                ctx._act_resets.add((id(w), field))
    for code in stale:
        fold.pop(code)


def apply_acts(ctx) -> bool:
    """Если заданы справки-акты — рассчитать из них движение (образовано/
    передано по видам) и слить с существующим движением, сохранив ручные поля
    (остатки, размещение, принято и т.п.). После удаления актов снимается
    только прежний результат расчёта. Возвращает True, если применено.

    Акт с ДРУГИМ кодом той же группы ФККО и тем же наименованием, что у
    проектного отхода (act_code_map), сворачивается
    в строку проектного отхода (одна строка «норматив/факт»); прежняя позиция
    перечня, заведённая только из этого акта, убирается, код акта — в
    extra.waste_code_candidates с флагом «сверьте код в акте и в проекте».

    Отбор актов периода — _in_period (тот же, что у факта перечня отходов
    waste_inventory.collect); у позиции, по которой акты есть, но не за
    отчётный период (квартал или год), масса, которую пересчёт сам положил
    за другой период (запись ctx.extra[FOLD_KEY]), — 0, а ручное значение
    остаётся с предупреждением (_reset_out_of_period, ПЛ-221, Х-100)."""
    acts = getattr(ctx, "waste_acts", None) or []


    ctx._act_resets = set()
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    if not acts and not any(extra.get(k) for k in (FOLD_KEY, RECEIVER_FOLD_KEY,
                                                  "waste_code_candidates", "waste_agg_warnings")):
        return False
    if not acts:


        extra = dict(extra)
    year, quarter = report_period(ctx)
    warnings: list[str] = []
    wastes, receivers = aggregate_acts(acts, year=year, quarter=quarter,
                                       warnings=warnings, carrier=carrier_rule(ctx))
    mapping = act_code_map(ctx)
    _refresh_act_volumes(ctx, mapping, warnings)
    existing = list(ctx.wastes or [])
    manual = _manual_act_fields(ctx)
    if mapping:
        wastes = _project_flows(wastes, mapping, _project_codes(ctx))


        existing = [w for w in existing
                    if not (norm_fkko(w.fkko_code) in mapping and id(w) not in manual and _act_only(w))]
        for r in receivers:
            if r.get("fkko") in mapping:
                r["act_fkko"] = r["fkko"]
                r["fkko"] = mapping[r["fkko"]]
    ctx.extra = extra
    fold = extra.get(FOLD_KEY)
    fold = dict(fold) if isinstance(fold, dict) else {}
    ctx.wastes = _merge_flows(existing, wastes, fold, manual, warnings) if acts else existing
    _reset_out_of_period(ctx.wastes, wastes, acts, mapping, year, quarter, warnings, fold, manual,
                         ctx._act_resets)
    _retire_folds(ctx, wastes, fold, manual, warnings)



    cur_period = period_key(year, quarter)
    for w in wastes:
        fold[_flow_key(w)] = dict({"period": cur_period},
                                  **{f: _fold_value(getattr(w, f, 0)) for f in _ACT_FIELDS})
    alive = {_flow_key(w) for w in ctx.wastes}
    fold = {k: v for k, v in fold.items() if k in alive}
    if fold:
        ctx.extra[FOLD_KEY] = fold
    else:
        ctx.extra.pop(FOLD_KEY, None)
    if receivers or extra.get(RECEIVER_FOLD_KEY):
        _update_receivers(extra, receivers)


    if isinstance(ctx.extra, dict):
        cands = code_candidates(ctx, mapping)
        for c in cands:
            warnings.append(f"акт «{c['act_name']}» ({c['act_fkko']}): {c['note']} "
                            f"({c['fkko']} «{c['name'][:40]}»)")
        if cands:
            ctx.extra["waste_code_candidates"] = cands
        else:
            ctx.extra.pop("waste_code_candidates", None)
        if warnings:
            ctx.extra["waste_agg_warnings"] = warnings
        else:
            ctx.extra.pop("waste_agg_warnings", None)
    return True















DRAFT_PREFIX = "ЧЕРНОВИК_"



SUM_FIELDS = ("accumulated_start", "accumulated_start_nakopl", "generated", "received",
              "processed", "used", "neutralized", "transferred", "transferred_processing",
              "transferred_util", "transferred_neutral", "transferred_storage",
              "transferred_burial", "placed_norm", "placed_over", "placed_storage",
              "placed_burial", "accumulated_end", "accumulated_end_nakopl")








SAME_ATTRS = ("k_st", "industry", "is_mining", "waste_kind")





WASTE_KINDS = ("prod", "tko", "byproduct", "overburden", "livestock", "soil")


def effective_waste_kind(w) -> str:
    """Действующий вид отхода записи (раздел декларации): waste_kind из
    WASTE_KINDS (без учёта регистра и пробелов); пустой или нераспознанный —
    «авто», как в models.WasteFlow: «tko» у кода блока ФККО «7 3…» (is_tko),
    иначе «prod». Пустой вид и «prod» у кода не из блока 7 3 — одно и то же
    (одна запись в Р5), «prod» и «byproduct» — разные разделы."""
    kind = str(getattr(w, "waste_kind", "") or "").strip().lower()
    if kind in WASTE_KINDS:
        return kind
    return "tko" if is_tko(getattr(w, "fkko_code", "")) else "prod"


def industry_rate_key(w) -> str:
    """Отрасль записи — ключ ставки за размещение отхода V класса, как в
    declaration_nvos.calc._waste_entry: признак is_mining или отрасль на
    «добыв…» → «mining»; «перераб…» / «обрабат…» → «processing»; иначе
    «other» (пустая отрасль = «прочие»; is_mining None = нет). is_mining и
    industry — один признак: is_mining=True и отрасль «добывающая» — одна
    ставка."""
    kind = str(getattr(w, "industry", "") or "").strip().lower()
    if getattr(w, "is_mining", False) or kind.startswith("добыв"):
        return "mining"
    if kind.startswith("перераб") or kind.startswith("обрабат"):
        return "processing"
    return "other"


_ROMAN_CLASS = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}


def hazard_class_of(v) -> int | None:
    """Класс опасности записи 1..5 (цифрой или римской, «IV класс») или None —
    не задан или не распознан."""
    s = str(v if v is not None else "").strip().upper().replace("КЛАСС", "").strip(" .")
    if s in _ROMAN_CLASS:
        return _ROMAN_CLASS[s]
    try:
        n = int(s)
    except ValueError:
        return None
    return n if 1 <= n <= 5 else None


def _record_attrs(w) -> tuple:
    """Действующие значения признаков SAME_ATTRS записи: (Кст — не задан =
    1 (models.WasteFlow), ключ ставки V класса — industry_rate_key, вид
    отхода — effective_waste_kind)."""
    k = getattr(w, "k_st", None)
    return (D(1) if k in (None, "") else D(k), industry_rate_key(w), effective_waste_kind(w))


def same_record_data(a, b) -> bool:
    """Записи a и b — дубль: все графы движения (SUM_FIELDS) и признаки
    SAME_ATTRS совпадают по действующему значению, а не по тексту (ЗП-10,
    RF9-2): пустой вид отхода и «prod» у кода не из блока 7 3, отрасль «» и
    «прочие», is_mining=True и отрасль «добывающая», is_mining None и False —
    одно и то же (_record_attrs). Класс опасности не сравнивается — см.
    SAME_ATTRS."""
    return (all(D(getattr(a, f)) == D(getattr(b, f)) for f in SUM_FIELDS)
            and _record_attrs(a) == _record_attrs(b))


def _has_movement(w) -> bool:
    """У записи есть движение: хоть одна графа SUM_FIELDS не ноль."""
    return any(D(getattr(w, f)) != 0 for f in SUM_FIELDS)


def placed_kind_unknown(w) -> bool:
    """У записи размещение на своём объекте без вида: масса «для платы»
    placed_norm + placed_over > 0, а placed_storage = placed_burial = 0
    (models.WasteFlow: вид размещения задаётся отдельно). Каждая форма решает
    сама, что печатать (2-ТП — tp2_waste._placed, журнал — захоронение, отчёт
    ПЭК — прочерк); при сведении записей одного кода (merge_same_code) вид
    оценивается по каждой записи, а не по сумме: у записи с видом и записи без
    вида сумма граф вида меньше размещённого (ЗП-9, ревью)."""
    return (D(getattr(w, "placed_norm", 0)) + D(getattr(w, "placed_over", 0)) > 0
            and D(getattr(w, "placed_storage", 0)) == 0
            and D(getattr(w, "placed_burial", 0)) == 0)


def _name_key(name) -> str:
    """Наименование записи для сравнения записей без кода ФККО: без учёта
    регистра и пробелов (merge_same_code, X9-6)."""
    return re.sub(r"\s+", "", str(name or "")).lower()


def issue_code(code, name: str = "") -> str:
    """Код отхода в поле замечания формы («размещение/…», «повтор/…»,
    «баланс/…», «передача/…»): 11 цифр (norm_fkko), как в «повтор/…» —
    один код в соседних замечаниях выглядит одинаково (ЗП-10, X9-5); код не
    из 11 цифр — как записан; кода нет — наименование в ёлочках."""
    digits = norm_fkko(code)
    if len(digits) == 11:
        return digits
    raw = str(code or "").strip()
    if raw:
        return raw
    name = str(name or "").strip()
    return f"«{name}»" if name else ""


def times_text(n: int) -> str:
    """«дважды», «3 раза», «5 раз» — сколько раз код записан в перечне."""
    if n == 2:
        return "дважды"
    tail = "раза" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "раз"
    return f"{n} {tail}"


def merge_same_code(wastes, placed=None) -> tuple[list, list[dict]]:
    """Записи перечня отходов → строки формы, где строка — вид отхода (код
    ФККО): 2-ТП (отходы), отчёт ПЭК (табл. 4.2), справка о движении отходов,
    кадастр отходов (Форма 3), журнал учёта — одно правило для всех форм.

    Один код ФККО (11 цифр) в нескольких записях перечня:
      * записи с разными данными (например, в одной — образование, в другой —
        передача; или две сбалансированные части с разным Кст) — одна строка
        формы с суммами по графам SUM_FIELDS, баланс считается по коду;
        сведения — в notes («summed» — сколько разных записей сложено), форма
        остаётся чистовиком, validate() предупреждает (same_code_warnings);
      * записи-дубли (все графы движения и признаки совпадают —
        same_record_data; в том числе записи, различающиеся только классом
        опасности или наименованием) — в строку идёт одна из них (без удвоения
        массы), в notes «same» — сколько записей снято. Дубли с движением —
        причина ЧЕРНОВИК_ (двойной ввод одной записи или две разные партии —
        решает пользователь, объединив записи); дубли без движения (все графы
        0: удваивать нечего — код записан из ООС и из паспорта без факта за
        год) — одна строка с предупреждением, без черновика (ЗП-9);
      * разные классы опасности в записях кода (у кода ФККО класс один —
        11-я цифра) — класс строки по 11-й цифре кода (1–5), иначе самый
        опасный из записей; если самый опасный класс записей I–III, а класс
        строки IV–V, у строки атрибут _tp2_mass_class (точность массы по
        самому опасному классу — масса записи I–III класса не округляется до 1
        знака); в notes «classes» — классы записей; это причина ЧЕРНОВИК_
        (same_code_draft_reasons).
    Записи без кода и с кодом не из 11 цифр по наименованию не суммируются
    (каждая — своя строка), но записи-дубли среди них — с одинаковым
    наименованием (без учёта регистра и пробелов), одинаковым кодом как
    записан и одинаковыми данными (same_record_data) — то же правило, что у
    кода: одна строка без удвоения, дубль с движением — причина ЧЕРНОВИК_
    теми же словами (ЗП-10, X9-6; вопрос ACC7, умолчание). Сведения о таких
    группах — в notes с "nocode": True, "name", "raw_code" (код как записан).

    placed — размещение на своём объекте записи для строки-суммы: функция
    запись → (на хранение, на захоронение, …) (2-ТП: tp2_waste._placed,
    журнал учёта: вид не указан → захоронение — вид размещения выводится по
    каждой записи, «для платы» одной записи не подменяет вид размещения
    другой); None — placed_storage / placed_burial складываются как прочие
    графы (форма, где вид без записи не выводится, смотрит записи кода сама —
    placed_kind_unknown по notes["sources"]: отчёт ПЭК).

    Возвращает (rows, notes): rows — по строке на код в порядке первого
    появления (одна запись — сам объект перечня; несколько — сама запись, если
    менять нечего, иначе копия первой с суммами и классом кода); notes — по
    коду с повтором: {"code": 11 цифр, "row": строка, "sources": все записи
    кода, "distinct": разные записи кода (по одной из каждой группы
    одинаковых — те, что вошли в строку), "count": записей кода, "summed":
    сложено записей с разными данными (0 — сложения не было), "same": снято
    записей-дублей, "dup_sizes":
    размеры групп одинаковых записей с движением, "zero_dup_sizes": то же без
    движения, "dup_groups": [{"record": запись группы, "size", "class_only"}]
    по группам с движением, "dup_class_only": в группе одинаковых записей с
    движением различается класс опасности, "classes": разные классы записей
    (пусто — класс один), "class": класс строки}. Перечень не меняется."""
    import copy as _copy
    from ecodoc.core import fkko as _fkko
    groups: dict[str, list] = {}
    order: list = []
    nocode: list[dict] = []
    for w in wastes or []:
        code = _fkko.norm(getattr(w, "fkko_code", ""))
        if len(code) == 11:
            if code not in groups:
                groups[code] = []
                order.append(code)
            groups[code].append(w)
        else:
            raw = str(getattr(w, "fkko_code", "") or "").strip()
            key = (code or raw.lower(), _name_key(getattr(w, "name", "")))
            g = next((g for g in nocode
                      if g["key"] == key and same_record_data(w, g["recs"][0])), None)
            if g is None:
                g = {"key": key, "raw": raw, "recs": [w]}
                nocode.append(g)
                order.append(g)
            else:
                g["recs"].append(w)
    rows: list = []
    notes: list[dict] = []
    for item in order:
        if isinstance(item, dict):
            recs = item["recs"]
            row = recs[0]
            rows.append(row)
            if len(recs) > 1:
                moving = _has_movement(row)
                cls_set = {hazard_class_of(w.hazard_class) for w in recs} - {None}
                notes.append({"code": _fkko.norm(item["raw"]), "nocode": True,
                              "name": str(getattr(row, "name", "") or "").strip(),
                              "raw_code": item["raw"], "row": row, "sources": list(recs),
                              "distinct": [row], "count": len(recs), "summed": 0,
                              "same": len(recs) - 1,
                              "dup_sizes": [len(recs)] if moving else [],
                              "zero_dup_sizes": [] if moving else [len(recs)],
                              "dup_groups": ([{"record": row, "size": len(recs),
                                               "class_only": len(cls_set) > 1}]
                                             if moving else []),
                              "dup_class_only": bool(moving and len(cls_set) > 1),
                              "classes": [], "class": row.hazard_class})
            continue
        recs = groups[item]
        if len(recs) == 1:
            rows.append(recs[0])
            continue
        distinct: list = []
        sizes: list[int] = []
        dup_classes: list[set] = []
        for w in recs:
            k = next((i for i, x in enumerate(distinct) if same_record_data(w, x)), None)
            if k is None:
                distinct.append(w)
                sizes.append(1)
                dup_classes.append({hazard_class_of(w.hazard_class)} - {None})
            else:
                sizes[k] += 1
                dup_classes[k] |= {hazard_class_of(w.hazard_class)} - {None}
        if len(distinct) == 1:
            row = distinct[0]
        else:
            row = _copy.copy(distinct[0])
            for f in SUM_FIELDS:
                setattr(row, f, sum((D(getattr(x, f)) for x in distinct), D(0)))
            if placed is not None:
                split = [placed(x) for x in distinct]
                row.placed_storage = sum((p[0] for p in split), D(0))
                row.placed_burial = sum((p[1] for p in split), D(0))



        known = sorted({c for c in (hazard_class_of(w.hazard_class) for w in recs) if c})
        digit = int(item[-1]) if item[-1] in "12345" else None
        cls = (digit or known[0]) if len(known) > 1 else (known[0] if known else None)
        mass_cls = (known[0] if len(known) > 1 and known[0] <= 3 and (cls is None or cls > 3)
                    else None)
        if ((cls is not None and hazard_class_of(row.hazard_class) != cls) or mass_cls) \
                and any(row is x for x in recs):
            row = _copy.copy(row)
        if cls is not None and hazard_class_of(row.hazard_class) != cls:
            row.hazard_class = cls
        if mass_cls:
            row._tp2_mass_class = mass_cls
        rows.append(row)
        moving = [i for i, s in enumerate(sizes) if s > 1 and _has_movement(distinct[i])]
        notes.append({"code": item, "row": row, "sources": list(recs),
                      "distinct": list(distinct), "count": len(recs),
                      "summed": len(distinct) if len(distinct) > 1 else 0,
                      "same": len(recs) - len(distinct),
                      "dup_sizes": [sizes[i] for i in moving],
                      "zero_dup_sizes": [s for i, s in enumerate(sizes)
                                         if s > 1 and i not in moving],
                      "dup_groups": [{"record": distinct[i], "size": sizes[i],
                                      "class_only": len(dup_classes[i]) > 1} for i in moving],
                      "dup_class_only": any(len(dup_classes[i]) > 1 for i in moving),
                      "classes": known if len(known) > 1 else [],
                      "class": cls if cls is not None else row.hazard_class})
    return rows, notes


def _note_subject(n: dict) -> str:
    """ЭКО.DOC."""
    from ecodoc.core import fkko as _fkko
    if n.get("nocode"):
        name = n.get("name") or "без наименования"
        raw = n.get("raw_code") or ""
        return (f"отход «{name}» с кодом «{raw}» (не 11 цифр)" if raw
                else f"отход «{name}» без кода ФККО")
    return f"код {_fkko.fmt(n['code'])}"


def same_code_draft_reasons(notes) -> list[str]:
    """Причины ЧЕРНОВИК_ по записям одного кода (merge_same_code): записи-дубли
    с движением (в том числе различающиеся только классом опасности; записи
    без кода — с одинаковым наименованием) и разные классы опасности в
    записях кода. Одни слова во всех формах."""
    from ecodoc.core import fkko as _fkko
    out = []
    for n in notes:
        code = _fkko.fmt(n["code"])
        if "dup_sizes" in n:
            sizes = list(n["dup_sizes"] or [])
        else:
            sizes = [n["same"] + 1] if n.get("same") else []
        if sizes:
            times = (times_text(sizes[0]) if len(sizes) == 1
                     else f"{times_text(sum(sizes))} (группами одинаковых записей)")
            only = " (различается только класс опасности)" if n.get("dup_class_only") else ""
            out.append(f"{_note_subject(n)} записан в перечне {times} с одинаковыми "
                       f"данными{only} — объедините записи (вкладка ОТХОДЫ)")
        classes = n.get("classes") or []
        if len(classes) > 1:
            cls = n.get("class")
            by = (f"по коду — {cls}" if str(n["code"])[-1:] == str(cls)
                  else f"в форме — самый опасный ({cls})")
            out.append(f"у кода {code} в записях разные классы опасности "
                       f"({', '.join(str(c) for c in classes)}), {by}: исправьте класс во "
                       "вкладке ОТХОДЫ")
    return out


def same_code_warning(note: dict) -> str:
    """Предупреждение о сведённых записях одного кода (merge_same_code) —
    пусто, если сказать нечего: разные записи сложены — «записан N раз — в
    форме одной строкой (сумма)», N — число записей кода (count: у записей A,
    B и дубля A — «3 раза», а не по числу разных записей); только дубли без
    движения — «… без движения (все графы 0) — в форме одной строкой». Дубли
    с движением — причина черновика (same_code_draft_reasons), не здесь."""
    subject = _note_subject(note)
    times = times_text(note.get("count") or 0)
    if note.get("summed"):
        return f"{subject} записан в перечне {times} — в форме одной строкой (сумма)"
    if note.get("zero_dup_sizes") and not note.get("dup_sizes"):
        return (f"{subject} записан в перечне {times} без движения (все графы 0) — в форме "
                "одной строкой")
    return ""


def same_code_warnings(notes) -> list[str]:
    """Предупреждения о сведённых записях одного кода (same_code_warning)."""
    return [w for w in (same_code_warning(n) for n in notes) if w]


def same_code_issues(notes, what: str = "форма") -> list:
    """Строки validate() формы по записям одного кода (merge_same_code) — одни
    для всех форм: причина ЧЕРНОВИК_ — Issue «черновик» («…; <what>
    выпускается только как ЧЕРНОВИК_»), сведённые записи — Issue
    «повтор/<код>» (same_code_warning)."""
    from ecodoc.core.models import Issue
    out = [Issue("warning", "черновик", f"{why}; {what} выпускается только как {DRAFT_PREFIX}")
           for why in same_code_draft_reasons(notes)]
    for n in notes:
        msg = same_code_warning(n)
        if msg:
            code = (issue_code(n.get("raw_code"), n.get("name")) if n.get("nocode")
                    else issue_code(n["code"]))
            out.append(Issue("warning", f"повтор/{code}", msg))
    return out













PLACED_STORAGE_LABEL = "Размещено: хранение, т"
PLACED_BURIAL_LABEL = "Размещено: захоронение, т"


MOVE_TABLE_PLACE = "таблицы движения отходов (вкладка ОТЧЁТНОСТЬ → Отходы)"

PLACED_KIND_PLACE = (f"в графах «{PLACED_STORAGE_LABEL}» / «{PLACED_BURIAL_LABEL}» "
                     f"{MOVE_TABLE_PLACE}")

PLACED_SHOWN_III = "вошло в гр. 17 «Всего», но не в гр. 18–19 (хранение / захоронение)"


def placed_unknown_text(mass, shown: str = PLACED_SHOWN_III) -> str:
    """Предупреждение «вид размещения не указан» — одна формулировка для
    форм: «вид размещения не указан: <масса> т размещено на собственном
    объекте — <shown>; укажите, хранение это или захоронение, в графах
    «Размещено: хранение, т» / «Размещено: захоронение, т» таблицы движения
    отходов (вкладка ОТЧЁТНОСТЬ → Отходы)». shown — что форма напечатала
    (справка: «вошло в гр. 17 «Всего», но не в гр. 18–19 …», 2-ТП: «показано
    как захоронение (гр. 28)»)."""
    from ecodoc.core.num import doc as _doc
    return (f"вид размещения не указан: {_doc(D(mass))} т размещено на собственном объекте — "
            f"{shown}; укажите, хранение это или захоронение, {PLACED_KIND_PLACE}")


def records_by_row(wastes) -> list[tuple]:
    """Строки формы merge_same_code и записи перечня, вошедшие в каждую:
    [(строка, разные записи)] — записи-дубли (same_record_data) по одному
    разу, как в строке формы."""
    rows, notes = merge_same_code(wastes)
    by_row = {id(n["row"]): n.get("distinct") or [n["row"]] for n in notes}
    return [(r, by_row.get(id(r), [r])) for r in rows]


def _placed_unknown_mass(w) -> D:
    """Масса записи «для платы», размещённая без вида (placed_kind_unknown)."""
    if not placed_kind_unknown(w):
        return D(0)
    return D(getattr(w, "placed_norm", 0)) + D(getattr(w, "placed_over", 0))


def placed_unknown_by_row(wastes, mass=None) -> list[tuple[str, D]]:
    """Размещение без вида по строкам формы: [(код, масса)] — по строке
    merge_same_code (код ФККО; запись без кода из 11 цифр — своя строка), масса
    — сумма по разным записям строки (дубль один раз), строки без такой массы
    не входят. Код — issue_code (11 цифр; не код — как записан; нет кода —
    «наименование»). mass — масса записи без вида (по умолчанию placed_norm +
    placed_over записи без вида, placed_kind_unknown; 2-ТП передаёт свою —
    массу, показанную захоронением)."""
    fn = mass or _placed_unknown_mass
    out: list[tuple[str, D]] = []
    for row, recs in records_by_row(wastes):
        m = sum((D(fn(x)) for x in recs), D(0))
        if m > 0:
            out.append((issue_code(getattr(row, "fkko_code", ""), getattr(row, "name", "")), m))
    return out


def placed_dup_notes(notes) -> list[dict]:
    """Сведения merge_same_code только о дублях записей с размещением (масса
    «для платы» placed_norm + placed_over > 0): декларация о плате начисляет
    плату по каждой записи, и дубль удвоил бы плату. Разные классы в записях
    кода сюда не входят (у декларации — своё предупреждение
    class_digit_issues). Для same_code_draft_reasons."""
    out = []
    for n in notes:
        groups = [g for g in n.get("dup_groups") or []
                  if D(getattr(g["record"], "placed_norm", 0)) + D(getattr(g["record"], "placed_over", 0)) > 0]
        if groups:
            out.append({**n, "dup_sizes": [g["size"] for g in groups],
                        "dup_class_only": any(g["class_only"] for g in groups), "classes": []})
    return out


def class_digit_issues(wastes, rate_note: bool = False) -> list:
    """Класс опасности записи против 11-й цифры кода ФККО (она и есть класс
    по каталогу) — одно правило для декларации, 2-ТП (отходы), отчёта ПЭК и
    справки о движении отходов: расхождение — ошибка ввода (у одного кода
    двух классов не бывает), ручной класс не меняется молча — предупреждение
    с кодом, по одному на (код, класс записи). rate_note — декларация:
    у записи с размещением дописать «ставка взята по классу записи»."""
    from ecodoc.core import fkko as _fkko
    from ecodoc.core.models import Issue
    out: list = []
    seen: set = set()
    for w in wastes or []:
        code = _fkko.norm(getattr(w, "fkko_code", ""))
        if len(code) != 11 or code[-1] not in "12345":
            continue
        cls = hazard_class_of(getattr(w, "hazard_class", None))
        if cls is None or cls == int(code[-1]) or (code, cls) in seen:
            continue
        seen.add((code, cls))
        placed = D(getattr(w, "placed_norm", 0)) + D(getattr(w, "placed_over", 0)) > 0
        out.append(Issue(
            "warning", "класс опасности",
            f"у отхода {_fkko.fmt(code)} класс опасности записи ({cls}) не совпадает с "
            f"11-й цифрой кода ФККО ({code[-1]})"
            + (" — ставка взята по классу записи" if rate_note and placed else "")
            + "; проверьте класс или код во вкладке ОТХОДЫ"))
    return out
