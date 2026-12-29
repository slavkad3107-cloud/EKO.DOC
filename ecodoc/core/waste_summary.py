"""Сводная таблица по отходам из справок-актов — как сводная «Справки» эколога.

Форма эталона (сводная справок по актам, лист на площадку): строки — отходы
(Наименование | Код ФККО | Класс | плотность), колонки — периоды парами
«т | м3», хвост — Вид обращения | Перевозчик | Приёмщик. Здесь периоды —
месяцы, кварталы и итог за год (в эталоне были годы).

Акт-двойник перевозчика, не включённый в суммы, назван примечанием под
таблицей каждого листа («Примечание: не включено в сумму — …») — масса не
пропадает молча.
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from ecodoc.core.models import ReportContext
from ecodoc.core.waste_agg import (carrier_duplicates,
                                   carrier_rule, norm_fkko, period_label)

_MONTHS = ["Янв", "Фев", "Мар", "Апр", "Май", "Июн",
           "Июл", "Авг", "Сен", "Окт", "Ноя", "Дек"]


def _fmt_fkko(digits: str) -> str:
    """ЭКО.DOC."""
    d = norm_fkko(digits)
    if len(d) != 11:
        return digits
    return f"{d[0]} {d[1:3]} {d[3:6]} {d[6:8]} {d[8:10]} {d[10]}"


def act_calculations(ctx: ReportContext, year=None, quarter=None) -> list[dict]:
    """Решения по актам. Не дописывает измеренные количества в исходные документы.

    Если период передан, включение такое же, как при расчёте движения
    (в т. ч. правило дублей перевозчика). Без периода показаны все годы.
    Объём акта важнее пересчёта по плотности. Масса по объёму — только
    оценка для контроля норматива, в графу первичной массы не попадает.
    """
    from ecodoc.core import act_decisions, num, waste_agg
    from ecodoc.core.waste_periods import _d, oos_norm, norm_values
    from ecodoc.core.waste_table import density_level

    matched = waste_agg.act_code_map(ctx)
    dups = carrier_duplicates(ctx.waste_acts) if carrier_rule(ctx) != "sum" else {}
    sources = {}
    for rec in (ctx.extra or {}).get("disposal_acts") or []:
        if isinstance(rec, dict) and rec.get("_src"):
            sources.setdefault(act_decisions.source_key(rec), set()).add(str(rec["_src"]))
    norms, rows = {}, []
    for index, act in enumerate(ctx.waste_acts, 1):
        actual = norm_fkko(act.fkko_code)
        project = matched.get(actual, actual)
        if project not in norms:
            norms[project] = oos_norm(ctx, project) or {}
        norm = norms[project]
        t, v, rho = norm_values(norm)


        given = _d(0) if getattr(act, "volume_auto", False) is True else _d(act.volume_m3)
        m, own = _d(act.mass), _d(act.density)
        ay, aq, am = waste_agg.act_period(act)
        valid_period = waste_agg.act_in_period(act, year, quarter)
        twin = dups.get(id(act))
        included = valid_period and twin is None and bool(actual or str(act.name or "").strip())
        notes = []
        if not valid_period:
            notes.append("В выбранный период не входит")
        elif not ay:
            notes.append("Нет года, уточните период акта")
        if twin is not None:
            notes.append("Возможный дубль акта перевозчика, из суммы исключён")
        if not actual and not str(act.name or "").strip():
            notes.append("Нет наименования и кода отхода")
        if actual != project:
            notes.append(f"В акте {actual}, в проекте {project}. Сверьте коды")
        if own < 0 or given < 0 or m < 0:
            notes.append("Отрицательное значение, проверьте акт")
        files = sources.get(act_decisions.key(act), set())
        if len(files) > 1:
            notes.append("Несколько подходящих источников, сверьте акт")
        source = next(iter(files)) if len(files) == 1 else ""
        volume = given or None
        density = own if own > 0 else None
        estimate = None
        by_oos = False
        if given > 0 and m > 0:
            basis = "Масса и объём акта"
            density = m / given
            formula = f"{num.doc(m)} т / {num.doc(given)} м³ = {num.doc(density)} т/м³"
            if density_level(density, own):
                notes.append("Указанная плотность расходится с отношением массы к объёму")
        elif m > 0 and not given and own >= 0 and (own or rho):
            density = own or rho
            by_oos = not own
            basis = "Плотность ООС" if by_oos else "Плотность акта"
            volume = m / density
            formula = f"{num.doc(m)} т / {num.doc(density)} т/м³ = {num.doc(volume)} м³"
        elif not m and given > 0:

            basis = "Объём акта, оценка по ООС" if rho else "Только объём акта"
            density = rho or None
            estimate = given * rho if rho else None
            formula = (f"{num.doc(given)} м³ × {num.doc(rho)} т/м³ = {num.doc(estimate)} т"
                       if rho else "Для оценки массы нужна плотность ООС")
            notes.append("Нет массы в акте. Оценка не входит в итог фактических тонн")
        elif m > 0 and given >= 0:
            basis, formula = "Только масса акта", "Для расчёта объёма нужна плотность"
            notes.append("Объём не определён")
        else:
            basis, formula = "Проверить акт", "Недостаточно данных для пересчёта"
            if not m and not given:
                notes.append("Нет положительной массы или объёма")
        if rho and density and not by_oos and m and density_level(density, rho):
            notes.append("Плотность по акту отличается от ООС")
            if given > 0 and m > 0:
                control = given * rho
                notes.append(f"По ООС {num.doc(given)} м³ × {num.doc(rho)} т/м³ = {num.doc(control)} т, "
                             f"по акту {num.doc(m)} т, разница (акт минус расчёт) {num.doc(m - control)} т")
        if (given > 0 and not source and m > 0
                and (density_level(density, own) or density_level(density, rho))):
            notes.append("Происхождение объёма не подтверждено. Сверьте его с первичным актом")
        rows.append(dict(index=index, fkko=actual, project_fkko=project,
                         name=act.name or "", period=period_label(act),
                         year=ay, quarter=aq, month=am, mass=m if m or not given else None,
                         reported_volume=given or None, calculated_mass=estimate,
                         volume=volume, density=density, by_oos=by_oos, basis=basis,
                         formula=formula, note=". ".join(notes), source=source,
                         included=included, in_period=valid_period,
                         twin=(twin.receiver or "").strip() if twin else None,
                         oos_mass=t or None, oos_volume=v or None, oos_density=rho or None,
                         oos_stage=str(norm.get("stage") or ""),
                         oos_source=str(norm.get("src") or norm.get("_src") or ""),
                         oos_page=norm.get("page")))
    return rows


def build_rows(ctx: ReportContext, year=None, quarter=None) -> list[dict]:
    """Свернуть акты в строки сводной: по отходу — массы/объёмы по месяцам.

    year — фильтр по году из дат актов (акты без даты включаются всегда,
    их массы попадают в колонку «без даты» и в итог за год).

    Акт с кварталом без месяца («за 2 квартал 2026» полями или текстом даты —
    waste_agg.act_year_quarter) идёт в свой квартал, как в матрице периодов
    (waste_periods) и в движении отходов: его масса и объём — в
    mass_qonly / vol_qonly по кварталу, mass_q[q] = месяцы квартала +
    mass_qonly[q] (vol_q так же), в итог за год тоже; mass_nodate /
    vol_nodate — только акты без месяца и без квартала (было: такой акт
    ложился в «без даты», а во 2 кв. сводной стоял 0 — две сводные таблицы
    одной базы расходились по кварталам).

    Акт-двойник перевозчика (waste_agg.carrier_duplicates: без конечного вида
    обращения, совпадает по коду, массе и периоду с актом полигона) при
    правиле базы «skip» (waste_agg.carrier_rule) в массы, объёмы и графы
    обращения/перевозчика/приёмщика не идёт — его масса в carrier_skipped_t
    строки, сам акт (t, receiver, date, period — waste_agg.period_label, пусто
    у акта без периода, twin — получатель парного акта) — в carrier_skipped
    (сомнение «возможно, акт перевозчика», примечание под таблицей сводной)."""
    year = int(year) if year else None
    rows: dict[str, dict] = {}
    decisions = act_calculations(ctx, year, quarter)
    skipped: dict[str, Decimal] = {}
    skipped_acts: dict[str, list] = {}
    for a, calc in zip(ctx.waste_acts, decisions):
        fkko = calc["project_fkko"]
        key = fkko or (a.name or "").strip().lower()
        if not key:
            continue
        if not calc["in_period"]:
            continue
        mon = calc["month"] if calc["year"] else 0
        qtr = calc["quarter"] if calc["year"] else 0
        if calc["twin"] is not None:
            skipped[key] = skipped.get(key, Decimal("0")) + (a.mass or Decimal("0"))
            per = period_label(a)
            skipped_acts.setdefault(key, []).append({
                "t": a.mass or Decimal("0"), "receiver": (a.receiver or "").strip(),
                "date": str(a.date or "").strip(),
                "period": "" if per == "без периода" else per,
                "twin": calc["twin"]})
            continue
        r = rows.setdefault(key, {
            "name": "", "fkko": fkko, "hazard_class": 0,
            "density": Decimal("0"), "calculations": [], "notes": [],
            "volume_missing": False, "mass_missing": False,
            "oos_mass": calc["oos_mass"], "oos_volume": calc["oos_volume"],
            "oos_density": calc["oos_density"], "oos_stage": calc["oos_stage"],
            "mass_m": {}, "vol_m": {},
            "mass_qonly": {}, "vol_qonly": {},
            "mass_nodate": Decimal("0"), "vol_nodate": Decimal("0"),
            "operations": [], "carriers": [], "receivers": [],
            "carrier_skipped_t": Decimal("0"), "carrier_skipped": [],
        })
        if len(a.name or "") > len(r["name"]):
            r["name"] = a.name.strip()
        r["hazard_class"] = r["hazard_class"] or a.hazard_class
        r["calculations"].append(calc)
        if calc["note"] and calc["note"] not in r["notes"]:
            r["notes"].append(calc["note"])
        mass = calc["mass"] or Decimal("0")
        vol = calc["volume"] or Decimal("0")
        if mass and not vol:
            r["volume_missing"] = True
        if vol and not mass:
            r["mass_missing"] = True
        if mon:
            r["mass_m"][mon] = r["mass_m"].get(mon, Decimal("0")) + mass
            r["vol_m"][mon] = r["vol_m"].get(mon, Decimal("0")) + vol
        elif qtr:
            r["mass_qonly"][qtr] = r["mass_qonly"].get(qtr, Decimal("0")) + mass
            r["vol_qonly"][qtr] = r["vol_qonly"].get(qtr, Decimal("0")) + vol
        else:
            r["mass_nodate"] += mass
            r["vol_nodate"] += vol
        for fld, val in (("operations", a.operation), ("carriers", a.carrier),
                         ("receivers", a.receiver)):
            v = (val or "").strip()
            if v and v not in r[fld]:
                r[fld].append(v)
    for key, m in skipped.items():
        if key in rows:
            rows[key]["carrier_skipped_t"] += m
            rows[key]["carrier_skipped"] += skipped_acts.get(key, [])
    out = sorted(rows.values(), key=lambda r: (r["hazard_class"] or 9,
                                               r["fkko"], r["name"]))
    for r in out:
        r["mass_q"] = {q: sum((r["mass_m"].get(m, Decimal("0"))
                               for m in range(q * 3 - 2, q * 3 + 1)),
                              r["mass_qonly"].get(q, Decimal("0"))) for q in (1, 2, 3, 4)}
        r["vol_q"] = {q: sum((r["vol_m"].get(m, Decimal("0"))
                              for m in range(q * 3 - 2, q * 3 + 1)),
                             r["vol_qonly"].get(q, Decimal("0"))) for q in (1, 2, 3, 4)}
        r["mass_y"] = (sum(r["mass_m"].values(), Decimal("0"))
                       + sum(r["mass_qonly"].values(), Decimal("0")) + r["mass_nodate"])
        r["vol_y"] = (sum(r["vol_m"].values(), Decimal("0"))
                      + sum(r["vol_qonly"].values(), Decimal("0")) + r["vol_nodate"])
        if not r["volume_missing"] and not r["mass_missing"] and r["vol_y"] > 0 and r["mass_y"] > 0:

            r["density"] = r["mass_y"] / r["vol_y"]
    return out


def _num(v: Decimal):
    """Decimal → float для ячейки; ноль оставляем пустым (как в эталоне)."""
    return float(v) if v else None


def _skipped_notes(rows: list[dict]) -> list[str]:
    """Строки-примечания под таблицей сводной: по каждой строке с актом-
    двойником перевозчика (carrier_skipped_t > 0) — что не включено в сумму и
    почему («Примечание: не включено в сумму — «отход» (код): акт перевозчика
    … 0,35 т — совпадает по коду, массе и периоду с актом полигона …»).
    Период акта — «от ДД.ММ.ГГГГ» у полной даты, иначе «за сентябрь 2026» /
    «за 3 кв 2026» / «за 2026 г.» (waste_agg.period_label); у акта без периода
    — ничего (было: печаталась только дата, у акта с периодом без даты
    периода в примечании не было)."""
    from ecodoc.core import num

    def when(a: dict) -> str:
        per, date = a.get("period") or "", a.get("date") or ""
        if per and per == date:
            return f" от {per}"
        if per:
            return f" за {per} г." if per.isdigit() else f" за {per}"
        return f" от {date}" if date and "period" not in a else ""
    out = []
    for r in rows:
        if not r.get("carrier_skipped_t"):
            continue
        what = f"«{r['name']}»" + (f" ({_fmt_fkko(r['fkko'])})" if r.get("fkko") else "")
        acts = r.get("carrier_skipped") or []
        if acts:
            for a in acts:
                out.append(
                    f"Примечание: не включено в сумму — {what}: акт перевозчика"
                    + (f" «{a['receiver']}»" if a.get("receiver") else "")
                    + when(a)
                    + f" {num.doc(a['t'])} т — совпадает по коду, массе и периоду с актом "
                    + (f"полигона «{a['twin']}»" if a.get("twin") else "полигона")
                    + "; если это отдельная передача — укажите вид обращения в акте")
        else:
            out.append(f"Примечание: не включено в сумму — {what}: акт перевозчика "
                       f"{num.doc(r['carrier_skipped_t'])} т — совпадает по коду, массе и "
                       "периоду с актом полигона")
    return out


def build_xlsx(ctx: ReportContext, out_path: str | Path, year=None) -> Path:
    """Сводная xlsx: листы «По месяцам», «По кварталам», «За год»."""
    from ecodoc.render import xlsx
    year = int(year) if year else (int(ctx.period.year)
                                   if getattr(ctx.period, "year", 0) else None)
    quarter = ctx.period.quarter if year and year == ctx.period.year else None
    rows = build_rows(ctx, year, quarter)
    wb = xlsx.new_workbook()
    org = ctx.organization
    title = f"{org.short_name or org.name} — сводная по отходам из справок-актов" \
            + (f" за {year} г." if year else "")
    if quarter:
        title += f" · только {quarter} кв."
    base = ["Наименование отхода", "Код отхода (по ФККО)", "Класс опасности",
            "Плотность, т/м³"]
    tail = ["Вид обращения", "Перевозчик", "Приёмщик/полигон",
            "Масса по ООС (т)", "Объём по ООС (м³)", "Плотность по ООС (т/м³)",
            "Стадия ООС", "Из них по плотности ООС (м³)", "Основание и замечания",
            "Контроль плотности (т/м³)"]



    has_nodate = any(r["mass_nodate"] or r["vol_nodate"] for r in rows)
    has_qonly = any(any(r["mass_qonly"].values()) or any(r["vol_qonly"].values())
                    for r in rows)

    def _sheet(name: str, periods: list, mkey: str, vkey: str, qonly: bool = False):
        qonly = qonly and has_qonly
        ws = wb.create_sheet(name)
        xlsx.merge(ws, "A1:F1", title, bold=True, align="left")
        head = base[:]
        for p_label in periods:
            head += [f"{p_label}, т", f"{p_label}, м³"]
        if qonly:
            head += ["квартал без месяца, т", "квартал без месяца, м³"]
        if has_nodate:
            head += ["без даты, т", "без даты, м³"]
        head += ["ИТОГО, т", "ИТОГО, м³"] + tail
        xlsx.header_row(ws, 3, head)
        ws.column_dimensions["A"].width = 42
        ws.column_dimensions["B"].width = 18
        from openpyxl.utils import get_column_letter
        ws.freeze_panes = "E4"
        ws.row_dimensions[3].height = 48
        for i, width in enumerate((24, 24, 24, 14, 14, 16, 18, 16, 52, 18), len(head) - len(tail) + 1):
            ws.column_dimensions[get_column_letter(i)].width = width
        tmass = get_column_letter(head.index("ИТОГО, т") + 1)
        tvol = get_column_letter(head.index("ИТОГО, м³") + 1)
        for r_i, r in enumerate(rows, start=4):
            vals = [r["name"], _fmt_fkko(r["fkko"]),
                    r["hazard_class"] or "", _num(r["density"])]
            for p_i in range(len(periods)):
                vals += [_num(r[mkey].get(p_i + 1, Decimal("0"))),
                         _num(r[vkey].get(p_i + 1, Decimal("0")))]
            if qonly:
                vals += [_num(sum(r["mass_qonly"].values(), Decimal("0"))),
                         _num(sum(r["vol_qonly"].values(), Decimal("0")))]
            if has_nodate:
                vals += [_num(r["mass_nodate"]), _num(r["vol_nodate"])]
            vals += [_num(r["mass_y"]), _num(r["vol_y"]),
                     ", ".join(r["operations"]), ", ".join(r["carriers"]),
                     ", ".join(r["receivers"])]
            estimated = sum((c["volume"] for c in r["calculations"] if c["by_oos"]), Decimal(0))
            notes = list(dict.fromkeys(c["basis"] for c in r["calculations"])) + r["notes"]
            if r["volume_missing"]:
                notes.append("Итог объёма неполный")
            if r["mass_missing"]:
                notes.append("Итог массы неполный")
            vals += [r["oos_mass"], r["oos_volume"], r["oos_density"], r["oos_stage"],
                     _num(estimated), ". ".join(notes),
                     f'=IF(AND(D{r_i}>0,{tvol}{r_i}>0),{tmass}{r_i}/{tvol}{r_i},"")']
            xlsx.data_row(ws, r_i, vals)
            for cell in ws[r_i][:-1]:
                if cell.data_type == "f":
                    cell.data_type = "s"


        for n_i, text in enumerate(_skipped_notes(rows), start=len(rows) + 5):
            xlsx.cell(ws, f"A{n_i}", text, align="left", border=False, wrap=False)

    _sheet("По месяцам", _MONTHS, "mass_m", "vol_m", qonly=True)
    _sheet("По кварталам", ["1 кв", "2 кв", "3 кв", "4 кв"], "mass_q", "vol_q")
    _sheet("За год", [], "mass_m", "vol_m")
    return xlsx.save(wb, Path(out_path))
