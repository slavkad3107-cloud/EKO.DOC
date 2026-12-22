"""Предпросмотр использует сохранённый снимок и не изменяет общий адрес предприятия."""
from copy import deepcopy

import pytest

from ecodoc.core import site_profile as sp, workspace
from ecodoc.core.models import ReportContext, NVOSObject
from ecodoc.gui import server


ORG = "г. Москва, ул. Садовая, д. 4"
OBJ = "г. Иваново, ул. Мира, д. 1"
SITE = "г. Иваново, ул. Мира, д. 2"
CODE = "40-0000-000001-П"


def ctx_for_preview():
    ctx = ReportContext()
    ctx.organization.address = ORG
    ctx.objects = [NVOSObject(name="Офис", address=ORG),
                   NVOSObject(code=CODE, name="Мастерская", address=OBJ)]
    ctx.extra["site_address"] = SITE
    return ctx


@pytest.mark.parametrize("order,source,target,warning", [
    ("", "site", SITE, True),
    ("object", "object", OBJ, False),
    ("manual", "site", SITE, False),
    ("чужое значение", "site", SITE, True),
])
def test_preview_matches_document(order, source, target, warning):
    ctx = ctx_for_preview()
    ctx.extra["site_address_order"] = order
    before = deepcopy(ctx)
    p = sp.document_preview(ctx)
    assert p["code"] == CODE and p["codes"] == [CODE]
    assert p["name"] == "Мастерская"
    assert p["manual"] == SITE and p["object_address"] == OBJ
    assert p["source"] == source and p["address"] == target == sp.document_site(ctx)[1]
    assert bool(p["issues"]) == warning
    assert before == ctx


def test_construction_address_without_number_does_not_hide_fallback():
    ctx = ctx_for_preview()
    ctx.objects[1].permit_number = "Учебное разрешение"
    ctx.extra.update(site_address="г. Иваново, ул. Мира", site_address_order="manual")
    p = sp.document_preview(ctx)
    assert p["source"] == "object" and p["address"] == OBJ
    assert any("номер дома" in s for s in p["issues"])


def test_selected_object_missing_address():
    ctx = ctx_for_preview()
    ctx.objects = [NVOSObject(name="Цех", code=CODE)]
    ctx.extra["site_address_order"] = "object"
    p = sp.document_preview(ctx)
    assert p["address"] == SITE and any("Выбран адрес объекта" in s for s in p["issues"])
    ctx.extra.clear()
    p = sp.document_preview(ctx)
    assert p["source"] == "org" and p["address"] == ORG
    assert any("подставлен юридический" in s for s in p["issues"])
    ctx.objects.append(NVOSObject(address=OBJ, permit_number="Проба"))
    p = sp.document_preview(ctx)
    assert p["source"] == "borrowed" and p["address"] == OBJ and p["issues"]


def test_all_registered_objects_remain_visible():
    ctx = ctx_for_preview()
    ctx.objects += [NVOSObject(name="Склад", code="40-0000-000002-П", address=SITE)]
    p = sp.document_preview(ctx)
    assert p["codes"] == [CODE, "40-0000-000002-П"]
    assert any("несколько объектов" in s for s in p["issues"])


@pytest.mark.parametrize("reason", ["office", "other_land", "two_permits", "uncertain_code"])
def test_refuse_address_from_unrelated_or_ambiguous_record(reason):
    ctx = ctx_for_preview()
    ctx.extra.clear()
    target = NVOSObject(code=CODE, name="Мастерская", cadastral="78:12:0000000:1")
    other = NVOSObject(name="Другая запись", address=ORG)
    ctx.objects = [other, target]
    if reason != "office":
        other.permit_number = "Документ А"
    if reason == "other_land":
        other.cadastral = "78:12:0000000:2"
    if reason == "two_permits":
        ctx.objects.append(NVOSObject(address=OBJ, permit_number="Документ Б"))
    if reason == "uncertain_code":
        other.code = "не проверен"
    assert sp.address_donor(ctx) is None
    chosen, address, notes = sp.document_site(ctx)
    assert chosen is target and not address and sp.GAP_ADDRESS_REJECTED in notes
    assert sp.document_preview(ctx)["address"] == ""
    ctx.extra["site_address"] = SITE
    assert sp.document_site(ctx)[1] == SITE


def test_matching_parcel_precedes_uncertain_permit():
    ctx = ReportContext()
    cad = "78:12:0000000:1"
    match = NVOSObject(permit_number="Б", address=OBJ, cadastral=cad)
    ctx.objects = [NVOSObject(code=CODE, cadastral=cad),
                   NVOSObject(permit_number="А", address=ORG), match]
    assert sp.address_donor(ctx) is match
    assert sp.document_preview(ctx)["address"] == OBJ


def test_office_does_not_assert_an_obligation_for_a_registered_site():
    from ecodoc.core import applicability
    ctx = ctx_for_preview()
    result = applicability.check(ctx, "nvos-application")
    assert result["applicable"] is None and not result["objects"]
    assert sp.document_objects(ctx) == [ctx.objects[1]]


def test_distinct_permits_on_same_parcel_do_not_merge():
    from ecodoc.core import applicability
    cad = "78:12:0000000:1"
    first = NVOSObject(code=CODE, name="Старый", permit_number="А", cadastral=cad)
    new = NVOSObject(name="Новая стройка", permit_number="Б", address=SITE, cadastral=cad)
    ctx = ReportContext(objects=[new, first])
    assert sp.document_objects(ctx) == [first, new] and sp.address_donor(ctx) is None
    result = applicability.check(ctx, "nvos-application")
    assert result["applicable"] is True and result["objects"] == ["Новая стройка"]


def test_existing_permit_alone_does_not_make_a_second_project():
    from ecodoc.core import applicability
    first = NVOSObject(code=CODE, name="Старый", permit_number="А")
    copy = NVOSObject(name="Выписка", permit_number="А", address=OBJ)
    ctx = ReportContext(objects=[first, copy])
    assert sp.document_objects(ctx) == [first] and sp.address_donor(ctx) is copy
    assert applicability.check(ctx, "nvos-application")["applicable"] is None
    assert not sp.has_mixed_objects(ctx)


def test_mixed_site_warning_reaches_project_and_address_preview():
    from ecodoc.development import dvos, pnoolr, waste_passport
    registered = NVOSObject(code=CODE, category="II", address=OBJ, permit_number="П1")
    pending = NVOSObject(name="Строительство", address=SITE, permit_number="П2")
    ctx = ReportContext(objects=[registered, pending])
    assert sp.GAP_MIXED_OBJECTS in sp.document_preview(ctx)["issues"]
    assert sp.GAP_MIXED_OBJECTS in dvos._declaration_site(ctx)[1]
    assert sp.GAP_MIXED_OBJECTS in pnoolr._site_notes(ctx)
    assert sp.GAP_MIXED_OBJECTS in waste_passport.certificate_site(ctx)[2]


def test_api_keeps_preview_out_of_saved_context():
    workspace.add_org("Учебный", address=ORG)
    workspace.add_site("Учебный", "Цех", address=SITE)
    key = dict(org="Учебный", site="Цех")
    first = server.api_context_get(key, {})
    assert first["site_preview"]["address"] == SITE
    data = first["context"]
    data["objects"] = [{"name":"Цех", "code":CODE, "address":OBJ}]
    data["extra"]["site_address_order"] = "object"
    assert server.api_context_save({}, dict(key, version=first["version"], context=data))["ok"]
    second = server.api_context_get(key, {})
    assert second["site_preview"]["address"] == OBJ and "site_preview" not in second["context"]
    assert second["context"]["organization"]["address"] == ORG
    assert second["context"]["extra"]["site_address"] == SITE
    assert second["version"] != first["version"]
