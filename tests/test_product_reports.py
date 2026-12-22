"""Независимые проверки редакций форм и граничных значений на синтетических данных."""
from decimal import Decimal as D

import pytest

from ecodoc.core import registry
from ecodoc.core.applicability import check
from ecodoc.core.models import NVOSObject, ReportContext, ReportPeriod, WasteAct, WasteFlow
from ecodoc.core.waste_agg import apply_acts
from ecodoc.reports.declaration_nvos import calc
from ecodoc.reports.declaration_nvos.report import DeclarationNVOS
from ecodoc.reports.tp2_waste.report import TP2Waste
from ecodoc.reports.waste_movement.report import WasteMovement, tmpl, xlsx
from ecodoc.submit.package import _destination


CODE = "12345678904"
WASTE = dict(name="Контрольный образец", fkko_code=CODE, hazard_class=4)


def _ctx(category="II", **extra):
    return ReportContext(objects=[NVOSObject(code="40-0178-001234-П", category=category)],
                         period=ReportPeriod(year=2026), extra=extra)


@pytest.mark.parametrize("category,data,expected", [
    ("I", {}, True), ("II", {}, True),
    ("III", {"actual_mass_t": 12}, None),
    ("III", {"registry_mass_t": 5}, None),
    ("III", {"registry_mass_t": 5, "mass_year": 2026}, False),
    ("III", {"registry_mass_t": "5,00001", "mass_year": "2026"}, True),
    ("III", {"registry_mass_t": 6, "mass_year": 2025}, None),
    ("IV", {"actual_mass_t": "5.0001"}, None),
    ("IV", {"actual_mass_t": "5.0001", "mass_year": 2026}, True),
    ("IV", {"actual_mass_t": 5, "mass_year": 2026}, False),
    ("IV", {"actual_mass_t": "NaN", "mass_year": 2026}, None),
    ("IV", {"actual_mass_t": "Infinity", "mass_year": 2026}, None),
    ("IV", {"actual_mass_t": "-10", "mass_year": 2026}, None),
    ("IV", {"registry_mass_t": 12}, None),
])
def test_air_order_589(category, data, expected):
    ctx = _ctx(category, tp2_air=data)
    assert check(ctx, "2tp-air")["applicable"] is expected
    ctx.objects.append(NVOSObject(category="I"))
    assert check(ctx, "2tp-air")["applicable"] is None


def test_air_draft_and_recipients(tmp_path):
    registry.load_all()
    report = registry.get("2tp-air")(_ctx())
    assert any("589" in reason for reason in report.draft_reasons())
    assert report.render_print(tmp_path / "2tp-air_2026.xlsx").name.startswith("ЧЕРНОВИК_")
    assert report.render_xml(tmp_path / "2tp-air_2026.xml").name.startswith("ЧЕРНОВИК_")
    assert "Росприроднадзор" in _destination("2tp-air")["where"]
    assert "водное управление" in _destination("2tp-water")["where"].lower()


@pytest.mark.parametrize("key,threshold", [
    ("intake_m3_day", 50), ("supply_m3_day", 300),
    ("agricultural_m3_day", 150), ("circulation_capacity_m3_day", 5000)])
def test_water_daily(key, threshold):
    params = dict(intake_m3_day=0, supply_m3_day=0, agricultural_m3_day=0,
                  circulation_capacity_m3_day=0, discharge_to_water_bodies=False)
    params[key] = threshold
    assert check(_ctx(water=params), "2tp-water")["applicable"] is True
    params[key] = threshold - 0.001
    assert check(_ctx(water=params), "2tp-water")["applicable"] is None
    params["regional_limits_checked"] = True
    assert check(_ctx(water=params), "2tp-water")["applicable"] is False
    params["discharge_to_water_bodies"] = True
    assert check(_ctx(water=params), "2tp-water")["applicable"] is True


@pytest.mark.parametrize("placed,expected", [
    ("2026-02-28", "27207.50"), ("2026-03-01", "56591.60"),
    ("2025-11-05", None), ("", None)])
def test_byproduct_eleven_months(placed, expected):
    dates = {CODE: {"formed": "2025-03-31", "placed": placed, "basis": "placement"}}
    ctx = _ctx(declaration={"byproduct_dates": dates})
    ctx.wastes = [WasteFlow(**WASTE, generated=D(1), placed_over=D(1), waste_kind="byproduct")]
    res = calc.calculate(ctx)
    if expected is None:
        assert res.total_waste == 0 and res.draft_notes
    else:
        assert res.total_waste == D(expected)


def test_accumulation_in_end_stock():
    ctx = _ctx()
    w = WasteFlow(**WASTE, generated=D(1), accumulated_end_nakopl=D(1))
    ctx.wastes = [w]
    assert TP2Waste(ctx)._row_values(w)[28] == 1


def test_monthly_journal_isolated():
    ctx = _ctx(period_month=1)
    ctx.waste_acts = [WasteAct(**WASTE, operation="утилизация", mass=D(m),
                               date=f"15.0{m}.2026") for m in (1, 2)]
    apply_acts(ctx)
    rep = WasteMovement(ctx)
    assert len(rep.ctx.waste_acts) == 1
    assert rep.ctx.waste_acts[0].mass == 1
    assert len(ctx.waste_acts) == 2
    assert tmpl.edition(rep.ctx) != tmpl.edition(_ctx(period_month=9))


def _journal_sheet(rep):
    rep.ed = tmpl.edition(rep.ctx)
    rep.ref = tmpl.ref_text(rep.ed)
    book = xlsx.new_workbook()
    rep._sheet_app2(book)
    return book.worksheets[-1]


@pytest.mark.parametrize("flow,expected", [
    ({"transferred": 1, "transferred_burial": 1, "placed_norm": 1}, [1, 0, 0, 0]),
    ({"accumulated_end_nakopl": 1}, [0, 0, 0, 1]),
    ({"placed_burial": 1}, [0, 1, 1, 0]),
])
def test_journal_own_placement_is_not_payment(flow, expected):
    ctx = _ctx()
    ctx.wastes = [WasteFlow(**WASTE, generated=D(1), **flow)]
    rep = WasteMovement(ctx)
    assert not [i for i in rep.validate() if i.field.startswith("баланс/")]
    ws = _journal_sheet(rep)
    assert [ws[col + "15"].value for col in "EGIK"] == expected


def test_monthly_acts_check_workbook_and_no_side_effects():
    ctx = _ctx(period_month=1)
    ctx.waste_acts = [WasteAct(**WASTE, operation="утилизация", mass=D(m),
                               date=f"15.0{m}.2026") for m in (1, 2)]
    apply_acts(ctx)
    assert ctx.wastes[0].generated == 3
    assert _journal_sheet(WasteMovement(ctx))["G8"].value == 1
    ctx.extra["period_month"] = 2
    assert _journal_sheet(WasteMovement(ctx))["G8"].value == 2
    ctx.extra["period_month"] = 3
    assert _journal_sheet(WasteMovement(ctx))["G8"].value == 0
    assert ctx.wastes[0].generated == 3


def test_byproduct_workbook_groups_limit_without_moving_date():
    dates = {CODE: {"formed": "2025-03-31", "placed": "2026-02-28", "basis": "placement"}}
    ctx = _ctx(declaration={"byproduct_dates": dates})
    ctx.wastes = [WasteFlow(**WASTE, generated=D(2), placed_norm=D(1),
                            placed_over=D(1), waste_kind="byproduct")]
    rep = DeclarationNVOS(ctx)
    book = xlsx.new_workbook()
    rep._sheet_section7(book)
    rows = [r for r in book.worksheets[-1].values if r[2] == CODE]
    assert len(rows) == 2 and rep.calc.total_waste == D("28295.80")
    assert [(r[3], r[4], r[6]) for r in rows] == [(4, 1, 1), (4, 1, 25)]
    for row in rows:
        assert row[10] == row[12] and row[10] != row[11]


@pytest.mark.parametrize("basis", [None, "storage", ""])
def test_byproduct_dates_alone_are_not_enough(basis):
    dates = {CODE: {"formed": "2025-03-31", "placed": "2026-03-01"}}
    if basis is not None:
        dates[CODE]["basis"] = basis
    ctx = _ctx(declaration={"byproduct_dates": dates})
    ctx.wastes = [WasteFlow(**WASTE, generated=D(1), placed_over=D(1), waste_kind="byproduct")]
    rep = DeclarationNVOS(ctx)
    assert rep.calc.total_waste == 0
    assert any("51.1" in reason for reason in rep.draft_reasons())
