"""Независимые карточки нескольких объектов для документов по воздуху и заявки."""

import copy

import pytest
from docx import Document

from ecodoc.core import site_profile as SP
from ecodoc.core.models import NVOSObject, ReportContext
from ecodoc.development import air_inventory as inv
from ecodoc.development import air_inventory_docx as doc
from ecodoc.development import ndv_project as ndv
from ecodoc.development import nvos_application as app
from ecodoc.development import pek_program as pek


def _two():
    ctx = ReportContext()
    ctx.organization.name = "ООО Учебные цеха"
    ctx.organization.address = "г. Москва, ул. Садовая, дом 78"
    ctx.objects = [
        NVOSObject(name="Цех керамики", code="40-0178-000935-П", category="I",
                   cadastral="78:01:1234567:9"),
        NVOSObject(name="Компрессорная станция", code="40-0178-000018-П", category="III",
                   address="г. Санкт-Петербург, ул. Луговая, дом 17", cadastral="78:01:1234567:7"),
    ]
    return ctx


def test_primary_has_address_both_registered_objects_are_preserved(tmp_path, monkeypatch):
    monkeypatch.setenv("ECODOC_TOC_PAGES", "off")
    ctx = _two()
    first, primary = ctx.objects
    ctx.extra.update(site_address="г. Санкт-Петербург, ул. Луговая, дом 21",
                     site_address_order="manual")
    before = copy.deepcopy(ctx.objects)
    assert SP.site_object(ctx) is primary
    assert inv.document_objects(ctx) == [primary, first]
    assert app.application_object(ctx) is primary
    assert ndv.general_forecast(ctx) is True
    assert pek.worst_category(ctx) == "I"
    title = doc._site_title(ctx)
    assert primary.name in title and primary.cadastral in title
    assert ctx.extra["site_address"] in title and first.cadastral not in title
    assert primary.address not in title
    path = pek.generate(ctx, tmp_path / "Программа.docx", draft=True)
    data = [cell.text for table in Document(path).tables for row in table.rows for cell in row.cells]
    for obj in ctx.objects:
        assert obj.code in data
        assert any(obj.name in text for text in data)
    assert any(primary.cadastral in text and ctx.extra["site_address"] in text for text in data)
    assert not any(first.cadastral in text and ctx.extra["site_address"] in text for text in data)
    assert ctx.objects == before


@pytest.mark.parametrize("pick", ["Цех керамики", "40-0178-000935-П", 1])
def test_explicit_application_cannot_take_address_of_other_site(pick):
    ctx = _two()
    first, other = ctx.objects
    ctx.extra["nvos_application"] = {"object": pick}
    assert app.application_object(ctx) is first
    assert not app._site_address(ctx, first)
    info = str(app._model(ctx)["p1"])
    assert first.cadastral in info and first.name in info
    assert other.address not in info and other.cadastral not in info
    assert ctx.organization.address not in info


def test_pending_construction_at_same_plot_with_different_permit():
    ctx = _two()
    primary = ctx.objects[1]
    primary.permit_number = "78-001-0001-2026"
    new = NVOSObject(name="Новая теплица", address="г. Санкт-Петербург, ул. Луговая, дом 17, корпус 2",
                     cadastral=primary.cadastral, permit_number="78-001-0002-2026")
    ctx.objects.insert(0, new)
    assert app.application_object(ctx) is new
    assert inv.document_objects(ctx) == [primary, new, ctx.objects[1]]
    assert app._site_address(ctx, new, cadastral=False) == new.address
    assert doc._site_title(ctx).startswith(primary.name)
