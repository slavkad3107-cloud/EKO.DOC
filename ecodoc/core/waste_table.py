"""«Табличка по отходам» — по бланку пользователя «форма таблички по отходам.xls».

Лист «расчет» бланка: наименование | код ФККО | т | м³ | плотность | примечание,
позиции сгруппированы по классам опасности со строками «ИТОГО N класса
опасности» и общим итогом. Такую табличку пользователь прикладывает к ТУ и КП
по строительным отходам.

Бланк — старый .xls (openpyxl его не пишет), поэтому файл собирается заново
в той же раскладке, а не правится поверх. Масса берётся из перечня отходов
объекта, объём считается из плотности: м³ = т / ρ. Плотность ищем в
справках-актах (там она есть у строительных отходов); если её нет — графа
остаётся пустой, ничего не выдумываем.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from ecodoc.core.models import ReportContext

TITLE = "Табличка по отходам (т / м³, по классам опасности)"







DENSITY_STEP = Decimal("0.01")


DENSITY_GROSS_SHARE = Decimal("0.3")
DENSITY_DOUBT = "doubt"
DENSITY_GROSS = "gross"


def _dec(v) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        d = Decimal(str(v).replace(",", ".").replace(" ", "").replace(" ", ""))
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def density_round(v) -> Decimal | None:
    """Плотность на точности формы АКТЫ (0,01 т/м³, округление как в Excel —
    половина вверх); None — не число."""
    d = _dec(v)
    return d.quantize(DENSITY_STEP, rounding=ROUND_HALF_UP) if d is not None else None


def density_level(act_rho, oos_rho) -> str:
    """Расхождение плотности акта с ООС: '' — нет (или сравнить нечего:
    плотности нет / не больше нуля), DENSITY_DOUBT — плотности, округлённые до
    DENSITY_STEP, различаются, DENSITY_GROSS — к тому же доля расхождения
    |акт − ООС| / ООС больше DENSITY_GROSS_SHARE."""
    a, o = _dec(act_rho), _dec(oos_rho)
    if a is None or o is None or a <= 0 or o <= 0:
        return ""
    if density_round(a) == density_round(o):
        return ""
    return DENSITY_GROSS if abs(a - o) / o > DENSITY_GROSS_SHARE else DENSITY_DOUBT

HEADS = ["Наименование отхода", "Код ФККО", "т", "м³",
         "Плотность, т/м³", "Примечание", "№",
         "Масса по ООС, т", "Объём по ООС, м³", "Плотность по ООС, т/м³",
         "Стадия ООС", "Контроль массы, т", "Контроль объёма, м³",
         "Контроль плотности, т/м³"]


def _fkko_spaced(code: str) -> str:
    """ЭКО.DOC."""
    d = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(d) != 11:
        return str(code or "")
    return f"{d[0]} {d[1:3]} {d[3:6]} {d[6:8]} {d[8:10]} {d[10]}"


def densities(ctx: ReportContext) -> dict[str, float]:
    """Плотность по актам периода, для кодов без актов — из выбранной строки ООС."""
    from ecodoc.core.waste_agg import report_period
    from ecodoc.core.waste_summary import build_rows

    out = oos_densities(ctx)
    for r in build_rows(ctx, *report_period(ctx)):
        if not r["fkko"]:
            continue
        if r["density"]:
            out[r["fkko"]] = float(r["density"])
        else:
            out.pop(r["fkko"], None)
    return out


def oos_densities(ctx: ReportContext) -> dict[str, float]:
    """Одна и та же стадия в матрице периодов, сводной и перечне."""
    from ecodoc.core.waste_agg import active_oos_rows, norm_fkko
    from ecodoc.core.waste_periods import norm_values, oos_norm

    out = {}
    for code in {norm_fkko(it.get("fkko")) for it in active_oos_rows(ctx)}:
        _, _, rho = norm_values(oos_norm(ctx, code) or {})
        if rho:
            out[code] = float(rho)
    return out


def rows(ctx: ReportContext) -> list[dict]:
    """Факт из движения, объём из одних и тех же актов и той же стадии ООС."""
    from ecodoc.core.waste_agg import report_period, norm_fkko
    from ecodoc.core.waste_summary import build_rows
    from ecodoc.core.waste_periods import norm_values, oos_norm
    from ecodoc.development.waste_inventory import collect

    grouped = {r["fkko"] or r["name"].strip().lower(): r
               for r in build_rows(ctx, *report_period(ctx))}
    recorded = {norm_fkko(w.fkko_code) or (w.name or "").strip().lower()
                for w in ctx.wastes}
    out = []
    for r in collect(ctx):
        code = r["fkko"]
        key = code or r["name"].strip().lower()
        group = grouped.get(key)
        mass = Decimal(str(r.get("generated") or 0))
        norm = oos_norm(ctx, code) or {}
        plan_t, plan_m3, plan_rho = norm_values(norm)
        notes = []
        if r.get("passport"):
            notes.append("паспорт есть")
        elif 0 < int(r.get("hazard") or 0) <= 4:
            notes.append("делаем паспорт")
        volume = rho = Decimal(0)
        incomplete = False
        if group:
            notes.extend(group["notes"])
            fact = group["mass_y"]
            if key not in recorded:
                mass = fact
            if abs(mass - fact) <= Decimal("0.000000001") and bool(mass) == bool(fact):
                volume, rho = group["vol_y"], group["density"]
                incomplete = group["volume_missing"]
                if any(c["by_oos"] for c in group["calculations"]):
                    notes.append("Объём полностью или частично рассчитан по плотности ООС")
            else:
                notes.append("Масса движения отличается от актов. Проверьте период и ручные правки")
                if mass > 0 and plan_rho:
                    rho, volume = plan_rho, mass / plan_rho
                    notes.append("Объём рассчитан по массе движения и плотности ООС")
                else:
                    incomplete = bool(mass)
        elif mass > 0 and plan_rho:
            rho, volume = plan_rho, mass / plan_rho
            notes.append("Объём по плотности ООС")
        elif mass:
            incomplete = True
        out.append({"name": r["name"], "fkko": code,
                    "hazard": int(r.get("hazard") or 0), "mass": float(mass),
                    "volume": float(volume), "density": float(rho),
                    "volume_missing": incomplete, "note": ". ".join(notes),
                    "oos_mass": plan_t or None, "oos_volume": plan_m3 or None,
                    "oos_density": plan_rho or None, "oos_stage": str(norm.get("stage") or "")})
    out.sort(key=lambda r: (r["hazard"] or 9, r["fkko"]))
    return out


def build_xlsx(ctx: ReportContext, out_path: str | Path,
               source_label: str = "") -> Path:
    """Собрать табличку в раскладке бланка пользователя."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, Side

    data = rows(ctx)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "расчет"

    thin = Side(style="thin")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    bold = Font(bold=True)
    wrap = Alignment(wrap_text=True, vertical="top")

    from ecodoc.core.site_profile import document_site
    obj, address, notes = document_site(ctx)
    ws["A1"] = (ctx.organization.short_name or ctx.organization.name or "")
    ws["A1"].font = bold
    if obj or address:
        name = (obj.name or "") if obj else ""
        ws["A2"] = f"Объект: {name} {address}".strip()
    if notes:
        ws["A2"] = (ws["A2"].value or "") + " · Требуется проверка. " + " ".join(notes)
        ws["A2"].alignment = wrap
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(HEADS))
        ws.row_dimensions[2].height = 70
    ws["A3"] = source_label or "По данным учёта отходов"

    head_row = 4
    for col, text in enumerate(HEADS, start=1):
        c = ws.cell(row=head_row, column=col, value=text)
        c.font = bold
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center",
                                wrap_text=True)

    ws.freeze_panes = "C5"
    ws.row_dimensions[head_row].height = 42
    widths = [46, 18, 15, 15, 14, 44, 5, 14, 14, 16, 18, 16, 16, 17]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    r = head_row + 1
    n = 0
    cls_mass = cls_vol = total_mass = total_vol = Decimal(0)
    missing = any_missing = False
    prev_cls: int | None = None
    start_row = r
    subtotals = []

    def subtotal(cls: int | None):
        nonlocal r, start_row, cls_mass, cls_vol, missing
        total = cls is None
        mass, volume = (total_mass, total_vol) if total else (cls_mass, cls_vol)
        label = "ВСЕГО" if total else f"ИТОГО {cls} класс опасности"
        ws.cell(row=r, column=1, value=label).font = bold
        ws.cell(row=r, column=3, value=mass).font = bold
        if volume:
            ws.cell(row=r, column=4, value=volume).font = bold
        if (any_missing if total else missing):
            ws.cell(row=r, column=6, value="Объём известен не по всем актам").alignment = wrap


        for col, field in ((12, "C"), (13, "D")):
            if total:
                refs = ",".join(f"{ws.cell(i, col).column_letter}{i}" for i in subtotals)
            else:
                refs = f"{field}{start_row}:{field}{r-1}"
            if refs:
                ws.cell(r, col, f'=IF(COUNT({refs}),SUM({refs}),"")').font = bold
        for col in range(1, len(HEADS) + 1):
            ws.cell(row=r, column=col).border = border
        subtotals.append(r)
        r += 1
        start_row = r
        missing = False
        cls_mass = cls_vol = Decimal(0)

    for item in data:
        if prev_cls is not None and item["hazard"] != prev_cls:
            subtotal(prev_cls)
        prev_cls = item["hazard"]
        n += 1
        note = item["note"]
        if item["volume_missing"]:
            missing = any_missing = True
            note = (note + ". " if note else "") + "Объём известен не полностью"
        vals = [item["name"], _fkko_spaced(item["fkko"]),
                item["mass"] or None, item["volume"] or None, item["density"] or None,
                note, n, item["oos_mass"], item["oos_volume"], item["oos_density"],
                item["oos_stage"], None, None,
                f'=IF(AND(C{r}>0,D{r}>0,E{r}>0),C{r}/D{r},"")']
        for col, v in enumerate(vals, start=1):
            c = ws.cell(row=r, column=col, value=v)
            c.border = border
            if col in (1, 6, 11):
                c.data_type = "s"
                c.alignment = wrap
        cls_mass += Decimal(str(item["mass"]))
        cls_vol += Decimal(str(item["volume"]))
        total_mass += Decimal(str(item["mass"]))
        total_vol += Decimal(str(item["volume"]))
        r += 1
    if prev_cls is not None:
        subtotal(prev_cls)
    subtotal(None)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    from ecodoc.core import num
    num.xlsx_plain(wb)
    wb.save(out)
    return out
