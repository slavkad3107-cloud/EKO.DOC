"""Разбивка отходов по периодам (год → квартал → месяц) в тоннах И м³.

Для вкладки ОТХОДЫ: таблица как в бланке пользователя «форма таблички по
отходам» — строки-отходы по классам опасности, столбцы-периоды, в ячейке
т и м³. Периоды берутся из справок-актов (waste_agg.act_period: дата или
текст «3 кв 2025»); объём — из акта, иначе из плотности; ничего не
выдумывается — без плотности м³ остаётся пустым.

Масса за период — факт акта. У строки с нормативом ООС (тот же выбор, что
analyzer.oos_norm_for: строительство главнее эксплуатации) — oos {t, m3,
density, stage} и остаток remain {t: норматив − Σ факт актов, m3: остаток /
ρ ООС, no_period_t: масса вошедших в факт актов без периода, в т. ч. актов
только в м³ — массой по плотности ООС; без плотности ООС объём таких актов —
no_period_m3_only}; в ячейке периода с объёмом акта — масса по плотности ООС
t_by_density = м³ × ρ ООС и признак расхождения плотности акта с ООС
(density_mismatch / density_level — правило waste_table.density_level).

Плотность актов ячейки (density_act) и масса по плотности ООС (t_by_density)
— только по актам, у которых есть и масса, и объём (t_with_volume — их масса,
с ней и сравнивается t_by_density); уровень расхождения ячейки — наибольший
из уровня по сумме и уровней каждого такого акта (взаимно гасящиеся акты
1,75 и 1,45 при ООС 1,60 видны). Акт только в м³ (масса не указана) в
плотность не входит: его объём — m3_only ячейки, масса по плотности ООС —
m3_only_t; в остаток по нормативу ООС он входит этой массой (remain.m3_only,
remain.m3_only_t); без плотности ООС остаток не определён (remain.t None и
причина reason). Счёт — в Decimal (как «Проверка данных», intake/insight):
float делением давал 8,1 / 20 = 0,40499… и другой уровень на значениях «…5».
Плотность акта без объёма (объём = масса / плотность акта) — плотность акта
как есть, а отношения масса / объём — до 12 значащих цифр (_ratio): иначе
0,7 / (0,7 / 0,405) = 0,40499…9 в 28 знаках, и сомнение 0,41 ≠ 0,40 терялось
(ревью ЗП-9).

Акт-двойник перевозчика (waste_agg.carrier_duplicates: акт без конечного вида
обращения, совпадающий по коду, массе и периоду с актом полигона) при правиле
базы «skip» (waste_agg.carrier_rule) в суммы не входит — он в carrier_skipped.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation

from ecodoc.core import fkko
from ecodoc.core.waste_agg import (act_period, carrier_duplicates, carrier_rule,
                                   norm_fkko, period_label)

# норматив эксплуатации — т/год; основа слова, как sanitize_sources.norm_stage
# («Эксплуатация», «эксплуатация » — та же стадия)
_STAGE_ANNUAL = "эксплуат"
_D0 = Decimal("0")
# порядок уровней расхождения плотности (waste_table.density_level)
_LEVEL_RANK = {"": 0, "doubt": 1, "gross": 2}
# отношение масса / объём — до 12 значащих цифр (как _d для float): хвост
# деления на объём, сам полученный делением (масса / плотность акта), не
# должен сдвигать плотность через границу округления формы 0,00
_RATIO_CTX = Context(prec=12, rounding=ROUND_HALF_UP)


def _ratio(t: Decimal, m3: Decimal) -> Decimal:
    """Плотность t / m3 (m3 > 0) до 12 значащих цифр: 0,7 / (0,7 / 0,405) —
    0,405, а не 0,40499…9."""
    return _RATIO_CTX.divide(t, m3)


def _d(v) -> Decimal:
    """Число акта или записи ООС в Decimal («12,5», «112», 1.6, Decimal);
    float — через 12 значащих цифр (8.1 → 8.1, а не 8.0999…); 0 — нет числа."""
    if isinstance(v, bool) or v is None:
        return _D0
    if isinstance(v, Decimal):
        return v if v.is_finite() else _D0
    s = format(v, ".12g") if isinstance(v, float) else \
        str(v).replace(",", ".").replace(" ", "").replace(" ", "")
    if not s:
        return _D0
    try:
        d = Decimal(s)
    except (InvalidOperation, ValueError):
        return _D0
    return d if d.is_finite() else _D0


def oos_norm(ctx, code: str) -> dict | None:
    """Норматив ООС по коду — тот же выбор, что analyzer.oos_norm_for
    (строительство главнее эксплуатации, дальше — порядок таблицы ООС), код
    сравнивается без пробелов с обеих сторон."""
    code = norm_fkko(code)
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    if not code:
        return None
    rows = [x for x in (extra.get("oos_wastes") or [])
            if isinstance(x, dict) and norm_fkko(x.get("fkko")) == code]
    rows.sort(key=lambda x: 0 if x.get("stage") == "строительство" else 1)
    return rows[0] if rows else None


def _cell() -> dict:
    # служебное (в выдачу не идёт): _tv / _vv — масса и объём актов ячейки, у
    # которых есть и масса, и объём (из акта или по плотности акта): плотность
    # актов ячейки = _tv / _vv; _pairs — плотность каждого такого акта для
    # уровня расхождения по актам; _m3o — объём актов без массы (только м³)
    return {"t": _D0, "m3": _D0, "_tv": _D0, "_vv": _D0, "_m3o": _D0, "_pairs": []}


def _add(c: dict, t: Decimal, m3: Decimal, rho_act: Decimal = _D0) -> None:
    """Акт в ячейку; rho_act — плотность из акта, если объём получен из неё
    (масса / плотность): для уровня по акту берётся она как есть."""
    c["t"] += t
    c["m3"] += m3
    if t > 0 and m3 > 0:
        c["_tv"] += t
        c["_vv"] += m3
        c["_pairs"].append(rho_act if rho_act > 0 else _ratio(t, m3))
    elif m3 > 0 and not t:
        c["_m3o"] += m3                   # акт только в м³ — масса не указана


def _worst(levels) -> str:
    """Наибольший уровень расхождения плотности ('' < doubt < gross)."""
    return max(levels, key=lambda lv: _LEVEL_RANK.get(lv, 0), default="")


def _density_cell(c: dict, rho: Decimal) -> None:
    """Ячейка периода и плотность ООС. По актам, у которых есть и масса, и
    объём: их масса t_with_volume, масса по плотности ООС t_by_density (их м³ ×
    ρ ООС — сравнивается с t_with_volume: акты без объёма и акты без массы в
    этот расчёт не входят), плотность актов density_act (их масса / их объём)
    и признак расхождения с ООС density_level — наибольший из уровня по сумме
    и уровней каждого акта (density_mismatch — есть ли расхождение). Акты
    только в м³: их объём m3_only и масса по плотности ООС m3_only_t."""
    from ecodoc.core.waste_table import density_level
    tv, vv = c.pop("_tv", _D0), c.pop("_vv", _D0)
    pairs, m3o = c.pop("_pairs", []), c.pop("_m3o", _D0)
    if m3o > 0:
        c["m3_only"] = m3o
        if rho:
            c["m3_only_t"] = m3o * rho
    if not (rho and vv > 0):
        return
    act_rho = _ratio(tv, vv)
    level = _worst([density_level(act_rho, rho)]
                   + [density_level(r_act, rho) for r_act in pairs])
    c["t_by_density"] = vv * rho
    c["t_with_volume"] = tv
    c["density_act"] = act_rho
    c["density_mismatch"] = bool(level)
    c["density_level"] = level


def build(ctx) -> dict:
    """Структура для GUI: rows × periods, итоги по годам, «без периода»,
    нормативы и остаток по ООС, исключённые акты-двойники перевозчика."""
    rows: dict[str, dict] = {}
    years: set[int] = set()
    no_period = {"t": _D0, "m3": _D0, "count": 0}
    dups = carrier_duplicates(ctx.waste_acts) if carrier_rule(ctx) != "sum" else {}
    skipped: list[dict] = []
    for a in ctx.waste_acts:
        code = norm_fkko(a.fkko_code)
        key = code or (a.name or "").strip().lower()
        if not key:
            continue
        t = _d(a.mass)
        m3 = _d(a.volume_m3)
        rho_act = _D0                     # плотность акта, если объём — из неё
        if not m3 and _d(a.density) > 0 and t:
            rho_act = _d(a.density)
            m3 = t / rho_act
        twin = dups.get(id(a))
        if twin is not None:
            # возможно, акт перевозчика при акте полигона — в суммы не входит,
            # показывается сомнением
            skipped.append({"fkko": code, "fkko_fmt": fkko.fmt(code) if code else "",
                            "name": (a.name or "").strip(), "t": t, "m3": m3,
                            "period": period_label(a), "receiver": (a.receiver or "").strip(),
                            "twin": (twin.receiver or "").strip()})
            continue
        r = rows.setdefault(key, {
            "fkko": code, "fkko_fmt": fkko.fmt(code) if code else "",
            "name": "", "hazard": int(a.hazard_class or 0) or (int(code[-1]) if code else 0),
            "periods": {}, "t_total": _D0, "m3_total": _D0, "_np_t": _D0,
            "_m3o": _D0, "_np_m3o": _D0})
        if len(a.name or "") > len(r["name"]):
            r["name"] = (a.name or "").strip()
        y, q, mo = act_period(a)
        r["t_total"] += t
        r["m3_total"] += m3
        m3_only = m3 if (m3 > 0 and not t) else _D0   # акт только в м³
        r["_m3o"] += m3_only
        if not y:
            no_period["t"] += t
            no_period["m3"] += m3
            no_period["count"] += 1
            r["_np_t"] += t               # для остатка по нормативу т/год
            r["_np_m3o"] += m3_only
            continue
        years.add(y)
        py = r["periods"].setdefault(str(y), {**_cell(), "q": {}, "m": {}})
        _add(py, t, m3, rho_act)
        if q:
            _add(py["q"].setdefault(str(q), _cell()), t, m3, rho_act)
        if mo:
            _add(py["m"].setdefault(str(mo), _cell()), t, m3, rho_act)
    report_year = int(getattr(getattr(ctx, "period", None), "year", 0) or 0)
    for r in rows.values():
        _oos_and_remain(ctx, r, report_year)
    out_rows = sorted(rows.values(), key=lambda r: (r["hazard"] or 9, r["fkko"], r["name"]))
    totals = {}
    for r in out_rows:
        for y, p in r["periods"].items():
            ty = totals.setdefault(y, {"t": _D0, "m3": _D0})
            ty["t"] += p["t"]
            ty["m3"] += p["m3"]
    # округление и float — только в выдаче (счёт в Decimal; хвосты вида
    # 469.022089211970074 не нужны)
    def rnd(d: dict):
        for k, v in list(d.items()):
            if isinstance(v, Decimal):
                d[k] = round(float(v), 4)
            elif isinstance(v, float):
                d[k] = round(v, 4)
            elif isinstance(v, dict):
                rnd(v)
    for r in out_rows:
        rnd(r)
    rnd(totals)
    rnd(no_period)
    for s in skipped:
        rnd(s)
    return {"years": sorted(years), "rows": out_rows,
            "no_period": no_period, "totals": totals, "carrier_skipped": skipped}


def _oos_and_remain(ctx, r: dict, report_year: int) -> None:
    """Норматив ООС строки, остаток и масса по плотности ООС в ячейках.

    Остаток — прямое вычитание факта актов из норматива ООС: у норматива
    строительства — за всё время (все акты строки), у норматива эксплуатации
    (т/год) — за год: отчётный год базы, иначе последний год актов строки
    (и по каждому году в periods[год]['remain']). м³ остатка — остаток / ρ ООС;
    без плотности ООС — None (ничего не выдумываем).

    Акт без периода (нет года) в факт года норматива т/год входит так же, как
    в движение и факт перечня (waste_agg.act_in_period, ЗБ-3: в годовом отчёте
    акт без года — акт отчётного периода): его масса — в факте отчётного года
    (только этого года, не каждого), и названа в no_period_t остатка, чтобы
    окно показало сомнение (ревью ЗП-7: остаток завышался на массу таких
    актов, превышение норматива скрывалось).

    Акт только в м³ (масса не указана, у грунта так бывает часто) входит в
    факт остатка массой по плотности ООС (м³ × ρ ООС — то же правило «факт
    акта + плотность ООС»): в остатке m3_only (его м³) и m3_only_t (масса по
    плотности ООС). Без плотности ООС массу такого акта не получить —
    остаток не определён: t и m3 None, причина в reason (ничего не
    выдумываем). Было: такой акт в остаток не входил вовсе — остаток
    оставался полным при объёме актов больше норматива.

    Акт без периода только в м³ — то и другое сразу: его масса по плотности
    ООС вошла в факт и названа в no_period_t (пометка «в факт вошли акты без
    даты»); без плотности ООС остаток не определён, а объём таких актов —
    в no_period_m3_only. Так же и в годовой ячейке отчётного года (ЗП-10:
    no_period_t такого акта был 0 — пометки не было)."""
    from ecodoc.core import num
    np_t = r.pop("_np_t", _D0)
    m3o_all, np_m3o = r.pop("_m3o", _D0), r.pop("_np_m3o", _D0)
    norm = oos_norm(ctx, r["fkko"]) if r["fkko"] else None
    rho = _D0
    if norm is None:
        r["oos"] = r["remain"] = None
    else:
        t, m3 = _d(norm.get("mass_t")), _d(norm.get("volume_m3"))
        rho = _d(norm.get("density")) or ((t / m3) if (t > 0 and m3 > 0) else _D0)
        if rho < 0:
            rho = _D0
        stage = str(norm.get("stage") or "")
        r["oos"] = {"t": t or None, "m3": m3 or None, "density": rho or None, "stage": stage}
        if not t:
            r["remain"] = None
        else:
            def remain(fact: Decimal, np: Decimal = _D0, m3o: Decimal = _D0,
                       np_m3o: Decimal = _D0) -> dict:
                # np — масса актов без периода, вошедшая в fact; m3o — объём
                # актов без массы (их масса — по плотности ООС); np_m3o — та
                # часть m3o, что у актов без периода: их масса по плотности
                # ООС тоже вошла в факт — и в no_period_t (ЗП-10: акт без
                # даты только в м³ входил в факт, а пометки об актах без даты
                # не было); без плотности ООС — их объём в no_period_m3_only
                extra: dict = {}
                if m3o > 0:
                    if not rho:
                        out = {"t": None, "m3": None, "no_period_t": np, "m3_only": m3o,
                               "reason": f"остаток не определён: {num.doc(m3o)} м³ по актам "
                                         "без массы, а плотности отхода в ООС нет"}
                        if np_m3o > 0:
                            out["no_period_m3_only"] = np_m3o
                        return out
                    fact = fact + m3o * rho
                    extra = {"m3_only": m3o, "m3_only_t": m3o * rho}
                    np = np + np_m3o * rho
                rest = t - fact
                return {"t": rest, "m3": (rest / rho) if rho else None, "no_period_t": np, **extra}
            if _STAGE_ANNUAL in stage.lower():
                ys = [int(y) for y in r["periods"]]
                y = report_year or (max(ys) if ys else 0)
                if y:
                    py_y = r["periods"].get(str(y), {})
                    fact = py_y.get("t", _D0) + np_t
                    m3o = py_y.get("_m3o", _D0) + np_m3o
                else:
                    fact, m3o = r["t_total"], m3o_all     # все акты строки без периода
                r["remain"] = {**remain(fact, np_t, m3o, np_m3o), "year": y or None}
                for ys_, py in r["periods"].items():
                    if int(ys_) == y:
                        py["remain"] = remain(py["t"] + np_t, np_t, py["_m3o"] + np_m3o, np_m3o)
                    else:
                        py["remain"] = remain(py["t"], _D0, py["_m3o"])
            else:
                r["remain"] = {**remain(r["t_total"], np_t, m3o_all, np_m3o), "year": None}
    for py in r["periods"].values():
        _density_cell(py, rho)
        for c in list(py["q"].values()) + list(py["m"].values()):
            _density_cell(c, rho)
