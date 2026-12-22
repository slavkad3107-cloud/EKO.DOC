"""Проверка формы № 589 по значениям повторно открытых XLSX и XML."""
from decimal import Decimal as D

import openpyxl
import pytest
from lxml import etree

from ecodoc.core.models import NVOSObject, Organization, Pollutant, ReportContext, ReportPeriod
from ecodoc.reports.tp2_air.edition589 import SPECIFIC, VOC, rounded
from ecodoc.reports.tp2_air.report import TP2Air


def _context(**kwargs):
    extra = dict(mass_year="2026", primary_confirmed=True, previous_total_t=12,
                 sources={"total": "3", "organized": "3", "gou": "0"},
                 energy={"401": "0", "402": "0,25", "403": "2",
                         "404": "1,53", "405": "1,25"})
    extra.update(kwargs)
    org = Organization(name="Учебное предприятие", short_name="УП", inn="1234567890",
                       ogrn="1151234567890", address="190000, Санкт-Петербург, ул. Тестовая, д. 4",
                       okpo="00001234", okved="35.1", oktmo="11111111",
                       director_name="Ответственный А. Б.", phone="+70000000000",
                       email="office@example.invalid")
    obj = NVOSObject(category="II", code="40-0178-001234-П", oktmo="40343000",
                     address="190000, Санкт-Петербург, ул. Тестовая, д. 5")
    substances = [
        ("0301", "Азота диоксид", 1), ("0304", "Азота оксид", 1),
        ("0330", "Серы диоксид", 1), ("0337", "Углерода оксид", 2),
        ("0410", "Метан", 3), ("2732", "Керосин", 2), ("2754", "Алканы C12-C19", 2),
        ("2902", "Взвешенные вещества", 1), ("0380", "Углерода диоксид", 400),
        ("0326", "Озон", 200)]
    return ReportContext(period=ReportPeriod(year=2026), organization=org, objects=[obj],
                         extra={"tp2_air": extra},
                         pollutants=[Pollutant(code=c, name=n, mass_norm=D(t), source="журнал")
                                     for c, n, t in substances])


def test_structure_controls_and_identity(tmp_path):
    ctx = _context()
    rep = TP2Air(ctx)
    xml = etree.parse(str(rep.render_xml(tmp_path / "report.xml"))).getroot()
    wb = openpyxl.load_workbook(rep.render_print(tmp_path / "report.xlsx"), data_only=True)
    assert wb.sheetnames == ["Титул", "Раздел 1", "Раздел 2", "Раздел 3", "Раздел 4", "Сверка"]
    assert all("ЧЕРНОВИК" in sheet["A1"].value and "589" in sheet["A1"].value for sheet in wb)
    assert wb["Титул"]["C8"].value == "Учебное предприятие (УП)"
    assert wb["Титул"]["C10"].value == ctx.objects[0].code
    assert wb["Титул"]["C11"].value == ctx.objects[0].address
    assert [c.value for c in wb["Титул"][15]] == [
        "0609012", "1234567890", "1151234567890", "00001234", "35.1", "40343000"]
    assert xml.get("приказ") == "589" and xml.find("Черновик") is not None
    assert xml.findtext("ОНВ/ОКТМО") == "40343000" and xml.find("Раздел5") is None
    assert wb["Раздел 4"]["D16"].value == ctx.organization.email
    # Счёт вручную: 1 + 1,53 = 2,53 NOx. Метан не входит в 405.
    # CO2 и O3 исключены. Строки 107 и 108 раздельны.
    expected = [13.53, 1, 12.53, 1, 2, 2.53, 3, 4, 0]
    for i, t in enumerate(expected, 8):
        line = wb["Раздел 1"][i]
        assert line[8].value == (t or "—"), (i, line[8].value)
        assert [x.value for x in line[5:8]] == ["—", "—", "—"]
        assert line[4].value == line[3].value == line[8].value
        mass = xml.findtext(f"Раздел1/Строка[@код='{101 + i - 8}']/Выброшено")
        assert (D(mass) if mass != "-" else 0) == D(str(t))
    assert {r[1]: r[3] for r in list(wb["Раздел 2"].values)[5:]} == {
        "0410": 3, "2732": 2, "2754": 2, "2902": 1}
    assert [r[2] for r in list(wb["Раздел 3"].values)[5:]] == [3, 3, 0]
    assert [r.findtext("Количество") for r in xml.findall("Раздел3/Строка")] == ["3", "3", "0"]
    assert [r[3:5] for r in list(wb["Раздел 4"].values)[6:11]] == [
        ("—", 1), (0.25, 0.75), (2, "—"), (1.53, 1), (1.25, 2.75)]
    assert xml.findtext("Раздел4/Строка[@код='405']/ПрочиеПроцессы") == "2.750"
    assert sum(r[4] == "Сходится" for r in wb["Сверка"].values) == 20
    assert len(SPECIFIC) == 162 and len(VOC) == 65 and VOC < SPECIFIC
    assert "2732" in VOC and "0410" in SPECIFIC - VOC and "1508" in SPECIFIC - VOC


@pytest.mark.parametrize("original,shown", [
    ("1.2345", "1.235"), ("0.001", "0.001"), ("0.00094", "0.0009"),
    ("0.00095", "0.001"), ("0.0000000069", "0.000000007"),
    ("0.0000000004", "0"), ("0.0000000005", "0.000000001")])
def test_precision(original, shown):
    assert rounded(D(original)) == D(shown)


@pytest.mark.parametrize("year", [None, "", 2025, 2027])
def test_no_stale_primary_values(year):
    ctx = _context(mass_year=year)
    rep = TP2Air(ctx)
    assert any(i.field == "период" for i in rep.validate())
    assert all(v is None for v in rep._form589().s3.values())
    assert rep._form589().s4[405] == (None, None)


def test_no_site_merging_or_blanket_code():
    ctx = _context()
    ctx.objects.append(NVOSObject(category="III"))
    rep = TP2Air(ctx)
    assert rep.has_errors()
    assert not rep._form589().s2 and rep._form589().title["КодОНВ"] == ""
    ctx.objects.pop()
    ctx.objects[0].code = ""
    assert not TP2Air(ctx)._form589().title["КодОНВ"]
    ctx.extra["tp2_air"]["no_code"] = True
    assert TP2Air(ctx)._form589().title["КодОНВ"] == "АА-0000-000000-П"


def test_office_does_not_replace_registered_site_or_authorize_totals():
    ctx = _context()
    site = ctx.objects[0]
    ctx.objects.insert(0, NVOSObject(name="Офис", address="Другой адрес"))
    rep = TP2Air(ctx)
    title = rep._form589().title
    assert title["КодОНВ"] == site.code and title["АдресОбъекта"] == site.address
    assert rep.has_errors() and not rep._form589().s2
    ctx.objects[0].category = "IV"
    assert not TP2Air(ctx)._form589().title["КодОНВ"]


def test_invalid_sources_and_excess_energy():
    ctx = _context(sources={"total": "2.5", "organized": "NaN", "gou": "Infinity"},
                   energy={"402": "-1", "404": "1e999", "405": 5})
    f = TP2Air(ctx)._form589()
    assert all(v is None for v in f.s3.values())
    assert all(v == (None, None) for v in f.s4.values())
    assert not f.controls[19][1]


def test_year_explanation_is_literal_text(tmp_path):
    ctx = _context(previous_total_t="1")
    assert any(i.field == "год" and "30%" in i.message for i in TP2Air(ctx).validate())
    ctx.extra["tp2_air"]["change_explanation"] = "=пояснение"
    path = TP2Air(ctx).render_print(tmp_path / "explanation.xlsx")
    ws = openpyxl.load_workbook(path)["Пояснение"]
    assert ws["A4"].data_type == "s" and ws["A4"].value == "=пояснение"
