"""Пять форм. Проверки реквизитов в файлах на синтетических площадках."""
from copy import deepcopy

import openpyxl
import pytest
from lxml import etree

from ecodoc.core.models import NVOSObject, Organization, ReportContext, ReportPeriod
from ecodoc.reports.cadastre_spb.report import CadastreSPB
from ecodoc.reports.declaration_nvos.report import DeclarationNVOS
from ecodoc.reports.pek.report import PEKReport
from ecodoc.reports.tp2_waste.report import TP2Waste
from ecodoc.reports.waste_report_iii.report import WasteReportIII


MANUAL = "Санкт-Петербург, Невский район, ул. Ручная, д. 24"
OWN = "Санкт-Петербург, Невский район, ул. Своя, д. 17"
LEGAL = "Санкт-Петербург, ул. Юридическая, д. 5"


def _ctx():
    return ReportContext(
        organization=Organization(name="ООО Условное", inn="7800000000",
                                  address=LEGAL, oktmo="40394000"),
        period=ReportPeriod(year=2026),
        objects=[
            NVOSObject(code="40-0000-000001-П", name="Старый цех", category="II", oktmo="40300001"),
            NVOSObject(code="40-0000-000002-П", name="Новый цех", category="III",
                       address=OWN, oktmo="40382000"),
            NVOSObject(code="40-0000-000003-П", name="Третий цех", category="II",
                       address="Санкт-Петербург, ул. Соседняя, д. 19", oktmo="40300003"),
        ],
        extra={"site_address": MANUAL, "site_address_order": "manual"})


def _xml_pairs(report, path):
    root = etree.parse(str(report.render_xml(path)))
    if isinstance(report, TP2Waste):
        return [(x.findtext("REG_NUMBER"), x.findtext("ADDR_EO"))
                for x in root.iter("EMISS_OBJECT")]
    if isinstance(report, WasteReportIII):
        return [(x.get("код"), x.findtext("Адрес")) for x in root.iter("ОбъектНВОС")]
    return [(x.findtext("Код"), x.findtext("Адрес")) for x in root.findall(".//ОбъектыНВОС/Объект")]


@pytest.mark.parametrize("cls", [PEKReport, TP2Waste, WasteReportIII, DeclarationNVOS])
@pytest.mark.parametrize("order, expected", [("manual", MANUAL), ("object", OWN)])
def test_xml_keeps_other_sites_and_does_not_spread_primary_address(tmp_path, cls, order, expected):
    ctx = _ctx()
    ctx.extra["site_address_order"] = order
    old, chosen, other = ctx.objects
    snapshot = deepcopy(ctx.objects)
    report = cls(ctx)
    assert _xml_pairs(report, tmp_path / "report.xml") == [
        (chosen.code, expected), (old.code, ""), (other.code, other.address)]
    assert any("несколько" in i.message and chosen.code in i.message for i in report.validate())
    assert ctx.objects == snapshot


def test_cadastre_header_and_district_belong_to_chosen_object(tmp_path):
    ctx = _ctx()
    old, chosen, other = ctx.objects
    report = CadastreSPB(ctx)
    path = report.render_print(tmp_path / "cadastre.xlsx")
    assert path.name.startswith("ЧЕРНОВИК_")
    ws = openpyxl.load_workbook(path)["Форма 1"]
    assert [ws[k].value for k in ("D21", "D22", "D23")] == [chosen.code, MANUAL, chosen.oktmo]
    assert any(old.code in m and other.code in m and chosen.code in m for m in report.draft_reasons())
    assert chosen.address == OWN


def test_waste_iii_excel_keeps_all_three_sites(tmp_path):
    ctx = _ctx()
    path = WasteReportIII(ctx).render_print(tmp_path / "iii.xlsx")
    ws = openpyxl.load_workbook(path)["Общие сведения"]
    codes = [v for k, v in ws.values if k == "Объект НВОС (код / категория)"]
    assert len(codes) == 3 and all(any(o.code in v for v in codes) for o in ctx.objects)
    addresses = [v for k, v in ws.values if k == "Адрес объекта / ОКТМО"]
    assert MANUAL in addresses[0] and MANUAL not in addresses[1] and ctx.objects[2].address in addresses[2]


def test_waste_titular_oktmo_not_taken_from_neighbour(tmp_path):
    ctx = _ctx()
    ctx.extra["tp2_waste"] = {"title_oktmo": "object"}
    ctx.objects[1].oktmo = ""
    report = TP2Waste(ctx)
    assert report._title_oktmo() == ""
    assert any(i.level == "error" and i.field == "ОКТМО" for i in report.validate())


@pytest.mark.parametrize("cls", [PEKReport, TP2Waste, WasteReportIII, DeclarationNVOS])
def test_unrelated_office_is_not_an_object_address(tmp_path, cls):
    ctx = _ctx()
    ctx.extra = {}
    ctx.objects[1:] = [NVOSObject(name="Офис", address=LEGAL)]
    report = cls(ctx)
    assert _xml_pairs(report, tmp_path / "office.xml") == [(ctx.objects[0].code, "")]
    assert any("нет подтверждённого адреса" in i.message for i in report.validate())


def test_pek_blocked_legal_address_cannot_return_as_site_address(tmp_path, monkeypatch):
    ctx = _ctx()
    ctx.extra = {}
    ctx.objects = ctx.objects[:1]
    report = PEKReport(ctx)
    monkeypatch.setattr(report, "_hidden", lambda: {"address"})
    assert _xml_pairs(report, tmp_path / "pek.xml") == [(ctx.objects[0].code, "")]
    ws = openpyxl.load_workbook(report.render_print(tmp_path / "pek.xlsx"))["Раздел 1"]
    assert all(LEGAL not in str(cell.value) for row in ws for cell in row)


def test_declaration_territory_follows_site_when_only_the_address_is_known(monkeypatch):
    monkeypatch.setenv("ECODOC_OFFLINE", "1")
    ctx = _ctx()
    ctx.objects = [NVOSObject(name="Стройка", address="г. Москва, ул. Тверская, д. 17")]
    assert "Северо-Западное" in DeclarationNVOS(ctx)._rospr_name()
    ctx.extra["site_address_order"] = "object"
    assert "Москве" in DeclarationNVOS(ctx)._rospr_name()
