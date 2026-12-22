"""Независимые числа для строки 106 по п. 18 № 661 и п. 16 № 589."""
from copy import deepcopy
from decimal import Decimal as D

import pytest
from lxml import etree
from openpyxl import load_workbook

from ecodoc.core import applicability, registry
from ecodoc.core.models import NVOSObject, Organization, ReportContext, ReportPeriod
from ecodoc.reports.tp2_air.report import TP2Air, summary_rows


def _source(number, *pollutants):
    return {"number": number, "name": f"Труба {number}", "kind": "организованный",
            "pollutants": [{"code": c, "name": n, "t_year": t, "g_s": "0.5"}
                           for c, n, t in pollutants]}


def _context(year, *sources):
    ctx = ReportContext(
        organization=Organization(name="Учебный цех", inn="7801234564", okpo="12345678"),
        period=ReportPeriod(year=year),
        objects=[NVOSObject(name="Производство", code="78-0001-001234-П", category="III")])
    ctx.extra["emission_sources"] = list(sources)
    return ctx


def _xml(report, path):
    return etree.parse(str(report.render_xml(path))).getroot()


def _get(root, row, name="Выброшено"):
    return D(root.findtext(f"Раздел1/Строка[@код='{row}']/{name}"))


@pytest.mark.parametrize("year", [2018, 2019, 2024, 2025, 2026])
def test_same_input_nox_both_forms_and_pek_unchanged(year, tmp_path):
    registry.load_all()
    ctx = _context(year, _source("0001", ("0301", "Азота диоксид", "1"),
                                 ("0304", "Азота оксид", "0.75")),
                   _source("0002", ("0304", "Азота оксид", "1.25"),
                           ("0337", "Углерода оксид", "3")))
    rows_before = deepcopy(summary_rows(ctx))
    rep = TP2Air(ctx)
    xml = _xml(rep, tmp_path / "air.xml")
    pek = _xml(registry.get("pek")(ctx), tmp_path / "pek.xml")
    raw = {x.get("код"): D(x.findtext("МассаВсего")) for x in pek.findall("Выбросы/Вещество")}
    assert raw == {"0301": D(1), "0304": D(2), "0337": D(3)}
    assert rep._total() == sum(raw.values()) == 6
    for name in ("БезОчистки", "ОтОрганизованных", "Выброшено"):
        assert _get(xml, 106, name) == D("4.060")
        assert _get(xml, 101, name) == _get(xml, 103, name) == D("7.060")
    assert _get(xml, 101) == _get(xml, 106) + _get(xml, 105)
    assert not xml.findall("Раздел2/Вещество")
    if year < 2026:
        assert D(xml.findtext("ИтогВыбросов")) == 6
        assert D(xml.findtext("РасчётныйИтогФормы")) == D("7.06")
        assert D(xml.findtext("Раздел3/Строка[@код='301']/ФактическиВыброшено")) == D("7.060")
    else:
        assert D(xml.findtext("ИтогВыбросов")) == D("7.060")
        assert xml.find("Раздел5") is None
    book = load_workbook(rep.render_print(tmp_path / "air.xlsx"), read_only=True)
    by_row = {str(r[0]): r[8] for r in book["Раздел 1"].values}
    assert by_row["101"] == 7.06 and by_row["106"] == 4.06
    book.close()
    assert rep._air() == rows_before == summary_rows(ctx)


@pytest.mark.parametrize("year", [2025, 2026])
@pytest.mark.parametrize(("no2", "no", "expected"), [
    ("0.0014", "0.0014", "0.004"),  # 0,003542. Преждевременное округление даёт 0,003.
    ("1.1", "0", "1.100"), ("0", "2", "3.060"),
])
def test_conversion_precedes_rounding(tmp_path, year, no2, no, expected):
    ctx = _context(year, _source("0001", ("0301", "Азота диоксид", no2),
                                 ("0304", "Азота оксид", no)))
    root = _xml(TP2Air(ctx), tmp_path / "az.xml")
    assert _get(root, 106) == _get(root, 101) == D(expected)


@pytest.mark.parametrize(("year", "expected"), [(2025, "0.000"), (2026, "0.00006")])
def test_precision_for_trace_amounts(tmp_path, year, expected):
    ctx = _context(year, _source("0001", ("0301", "Азота диоксид", "0.000024"),
                                 ("0304", "Азота оксид", "0.000025")))
    assert _get(_xml(TP2Air(ctx), tmp_path / "trace.xml"), 106) == D(expected)


@pytest.mark.parametrize("year", [2025, 2026])
def test_nox_abatement_converts_streams_once(year, tmp_path):
    # До ГОУ — 2 т NO. Уловлена 1 т, остаток 1 т.
    # Минуя ГОУ — 0,4 т NO и 0,2 т NO₂ с другой трубы.
    ctx = _context(year, _source("0001", ("0304", "Азота оксид", "1")),
                   _source("0002", ("0301", "Азота диоксид", "0.2"),
                           ("0304", "Азота оксид", "0.4")))
    ctx.extra["air_inventory"] = {"has_gou": True, "gou": [
        {"izav": "0001", "name": "Установка", "eff_actual": "50",
         "pollutants": [{"code": "0304", "name": "Азота оксид"}]}]}
    root = _xml(TP2Air(ctx), tmp_path / "go.xml")
    for n in (106, 103, 101):
        raw = _get(root, n, "БезОчистки")
        entered = _get(root, n, "НаОчистные")
        captured = _get(root, n, "УловленоОбезврежено")
        assert raw == _get(root, n, "ОтОрганизованных") == D("0.812")
        assert entered == D("3.060") and captured == D("1.530")
        assert raw + entered - captured == _get(root, n) == D("2.342")


@pytest.mark.parametrize(("no", "decision"), [("4.9", False), ("5", None), ("10", None), ("10.1", True)])
def test_legacy_threshold_uses_original_mass_without_adjustment(no, decision):
    ctx = _context(2025, _source("0001", ("0304", "Азота оксид", no)))
    initial = applicability.check(ctx, "2tp-air")
    assert initial["applicable"] is decision
    form = TP2Air(ctx)
    calculated = D(no) * D("1.53")
    assert form._section1()[106]["g6"] == calculated
    assert "внесёнными вручную" not in form._threshold_note()
    ctx.extra["tp2_air"] = {"cleaning": {"106": {"g2": str(calculated), "g6": str(calculated)}}}
    assert applicability.check(ctx, "2tp-air") == initial
    assert TP2Air(ctx)._section1()[106]["g6"] == calculated


def test_manual_change_to_non_nox_is_checked_independently():
    ctx = _context(2025, _source("0001", ("0304", "Азота оксид", "4"),
                                 ("0337", "Углерода оксид", "0.1")))
    ctx.extra["tp2_air"] = {"cleaning": {"105": {"g6": "0.2"}}}
    assert applicability.check(ctx, "2tp-air")["applicable"] is False
    # Даже если вручную продублировали NOx в эквиваленте, масса для
    # порога равна 4,2 т, а не 6,32 т, показанным в самой форме.
    ctx.extra["tp2_air"]["cleaning"]["106"] = {"g6": "6.12"}
    assert applicability.check(ctx, "2tp-air")["applicable"] is False
    ctx.extra["tp2_air"]["cleaning"]["105"]["g6"] = "1.1"
    assert applicability.check(ctx, "2tp-air")["applicable"] is None


@pytest.mark.parametrize(("value", "decision"), [("5", False), ("5.0001", True)])
def test_2026_category_iii_registry_controls_threshold(value, decision):
    ctx = _context(2026, _source("0001", ("0304", "Азота оксид", "4")))
    ctx.extra["tp2_air"] = {"mass_year": "2026", "registry_mass_t": value}
    assert applicability.check(ctx, "2tp-air")["applicable"] is decision
