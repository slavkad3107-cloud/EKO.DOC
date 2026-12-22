"""Проверки рабочего пути. Данные всегда синтетические и изолированные."""
from __future__ import annotations

import base64
import hashlib
import json
import os

import pytest

from ecodoc.core import workspace as ws
from ecodoc.gui import server


@pytest.fixture
def company():
    ws.add_org("Клиент", inn="1234567890", address="Юридический адрес")
    for site in ("Север", "Юг"):
        ws.add_site("Клиент", site, address=site)
    return ws.org_dir("Клиент") / "org.json"


def opened(site="Север"):
    q = {"org": "Клиент", "site": site}
    return {**q, **server.api_context_get(q, {})}


def test_missing_requisites_are_not_an_instruction_to_clear(company):
    data = opened()
    before = company.read_bytes()
    del data["context"]["organization"]
    assert server.api_context_save({}, data)["conflict"]
    assert company.read_bytes() == before
    data["context"]["organization"] = {"phone": "123456"}
    assert server.api_context_save({}, data)["ok"]
    assert ws.read_org("Клиент").inn == "1234567890"
    assert ws.read_org("Клиент").phone == "123456"


def test_same_size_and_time_is_not_same_content_or_site(company):
    north, south = [company.parent / s / "context.json" for s in ("Север", "Юг")]
    north_data = north.read_bytes()
    south.write_bytes(north_data)
    stamp = north.stat().st_mtime_ns
    os.utime(south, ns=(stamp, stamp))
    data = opened()
    assert server.api_context_save({}, {**data, "site": "Юг"})["conflict"]
    north.write_bytes(north_data.replace(b"1234567890", b"2234567890"))
    assert north.read_bytes() != north_data
    os.utime(north, ns=(stamp, stamp))
    assert server.api_context_save({}, data)["conflict"]


def test_save_failure_rolls_back_org_card(company, monkeypatch):
    data = opened()
    before = company.read_bytes()
    site = company.parent / "Север" / "context.json"
    prev = site.read_bytes()
    data["context"]["organization"]["address"] = "Новый адрес"

    def full(*args):
        raise OSError("Диск заполнен")
    monkeypatch.setattr(ws.serialize, "to_json", full)
    with pytest.raises(OSError, match="Диск заполнен"):
        server.api_context_save({}, data)
    assert company.read_bytes() == before and site.read_bytes() == prev


@pytest.mark.parametrize("bad", ["[]", "null", "{", "{}"])
def test_bad_org_file_preserved_and_site_readable(company, bad):
    company.write_text(bad, encoding="utf-8")
    assert ws.load_context("Клиент", "Север").organization.inn == "1234567890"
    assert company.read_text(encoding="utf-8") == bad
    assert ws.list_tree()["Клиент"]


def test_corrupt_intake_registry_never_replaced(company):
    from ecodoc.intake import intake
    att = company.parent / "Север" / "attachments"
    registry = att / "intake.json"
    registry.write_bytes(b"[{")
    with pytest.raises(ValueError, match="реестр вложений"):
        intake._load_registry(att)
    assert registry.read_bytes() == b"[{"


def test_repair_only_org_from_server_side_backup(company):
    q = dict(org="Клиент", site="Север")
    data = opened()
    data["context"]["organization"]["address"] = "После правки"
    assert server.api_context_save({}, data)["ok"]
    good = server.api_org_history(q, {})
    assert good["copies"][0]["values"]["address"] == "Юридический адрес"
    req = dict(org="Клиент", id=good["copies"][0]["id"], version=good["version"])
    with pytest.raises(ValueError):
        server.api_org_repair({}, req)
    north = company.parent / "Север" / "context.json"
    before = north.read_bytes()
    company.write_bytes(b"null")
    assert server.api_context_get(q, {})["broken_org"]
    bad = server.api_org_history(q, {})
    assert bad["broken"]
    with pytest.raises(ValueError):
        server.api_org_repair({}, req)
    req["version"] = bad["version"]
    with pytest.raises(ValueError):
        server.api_org_repair({}, {**req, "id": "../org.json"})
    saved = server.api_org_repair({}, {**req, "values": {"inn": "foreign"}})
    assert (company.parent / saved["saved"]).read_bytes() == b"null"
    assert north.read_bytes() == before
    assert ws.read_org("Клиент").inn == "1234567890"
    assert ws.read_org("Клиент").address == "Юридический адрес"


def test_local_draft_out_of_order_tabs_and_separate_sites(company):
    q = dict(org="Клиент", site="Север")
    saved = opened()
    d = dict(**q, id="window-one", version=saved["version"], seq=1,
             fields={"organization.address": "Из окна 1", "period.year": "2027"})
    assert server.api_form_draft_save({}, d)["ok"]
    server.api_form_draft_save({}, {**d, "id": "window-two", "fields": {"extra.tp2_air.no_code": True}})
    assert server.api_form_drafts({**q, "site": "Юг"}, {})["drafts"] == []
    assert len(server.api_form_drafts(q, {})["drafts"]) == 2
    assert opened()["context"] == saved["context"]
    server.api_form_draft_save({}, {**d, "seq": 2, "fields": {}})
    server.api_form_draft_save({}, d)
    remaining = server.api_form_drafts(q, {})["drafts"]
    assert [r["id"] for r in remaining] == ["window-two"]
    assert not list(company.parent.rglob("*draft*"))


def test_local_draft_rejects_non_form_data(company):
    q = dict(org="Клиент", site="Север", version=opened()["version"], seq=1, id="window-1")
    for fields in ({"ai.api_key": "x"}, {"organization.inn": ["bad"]},
                   {"wastes[2].name": "Устаревший индекс"}):
        with pytest.raises(ValueError):
            server.api_form_draft_save({}, {**q, "fields": fields})
    assert server.api_form_drafts(q, {})["drafts"] == []


def test_review_does_not_promote_files_with_gaps_or_draft_names(tmp_path):
    p = tmp_path / "ЧЕРНОВИК_расчёт.xlsx"
    p.write_bytes(b"test")
    assert server._review_output({"print": str(p)})["review"]["state"] == "draft"
    assert server._review_output({"status": "чистовик", "gaps": ["нет результата"]})[
        "review"]["state"] == "review"
    assert server._review_output({"draft": True, "applicable": False})[
        "review"]["state"] == "not_required"


def test_generate_shows_actual_xml_destination_and_draft(company):
    q = opened()
    q["context"]["period"]["year"] = 2026
    assert server.api_context_save({}, q)["ok"]
    out = server.api_generate({}, dict(org="Клиент", site="Север", form="2tp-air", force=True))
    assert out["draft"] and out["review"]["state"] == "draft"
    assert out["destination"]["xml_import"] is False
    from pathlib import Path
    for k in ["xml", "print"]:
        assert Path(out[k]).name.count("ЧЕРНОВИК_") == 1


def test_conflicting_manual_and_registered_addresses_need_choice():
    from ecodoc.core.models import ReportContext, NVOSObject
    from ecodoc.core.site_profile import document_site
    ctx = ReportContext(objects=[
        NVOSObject(name="Офис", address="г. Москва, ул. Садовая, д. 4"),
        NVOSObject(code="40-0000-000001-П", name="Цех", address="г. Иваново, ул. Мира, д. 1")])
    ctx.extra["site_address"] = "г. Иваново, ул. Мира, д. 2"
    ob, address, notes = document_site(ctx)
    assert ob.name == "Цех" and notes
    for choice, house in [("object", "1"), ("manual", "2")]:
        ctx.extra["site_address_order"] = choice
        _, address, notes = document_site(ctx)
        assert address.endswith(house) and not notes
    assert ctx.objects[1].address.endswith("1")


def test_year_does_not_change_shared_card_even_with_legacy_copy(company):
    path = company.parent / "Север" / "context.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    d["organization"] = {"name": "Устаревшее"}
    path.write_text(json.dumps(d), encoding="utf-8")
    initial = company.read_bytes(), company.stat().st_mtime_ns
    body = opened()
    assert body["context"]["organization"]["inn"] == "1234567890"
    body["context"]["period"]["year"] = 2026
    assert server.api_context_save({}, body)["ok"]
    assert ws.load_context("Клиент", "Север").period.year == 2026
    assert initial == (company.read_bytes(), company.stat().st_mtime_ns)
    assert ws.load_context("Клиент", "Юг").organization.address == "Юридический адрес"


def test_new_site_uses_shared_card_from_first_save(company):
    body = opened("Юг")
    body["context"]["period"]["year"] = 2026
    assert server.api_context_save({}, body)["ok"]
    assert json.loads(company.read_text(encoding="utf-8"))["inn"] == "1234567890"


def test_old_window_cannot_overwrite_other_site(company):
    a, b = opened(), opened("Юг")
    a["context"]["organization"]["address"] = "Новый адрес"
    assert server.api_context_save({}, a)["ok"]
    b["context"]["period"]["year"] = 2025
    assert server.api_context_save({}, b).get("conflict")
    assert opened("Юг")["context"]["organization"]["address"] == "Новый адрес"
    assert ws.load_context("Клиент", "Юг").period.year != 2025


def test_background_save_keeps_changes_from_another_site(company):
    old = ws.load_context("Клиент", "Юг")
    other = ws.load_context("Клиент", "Север")
    other.organization.address = "Изменено вручную"
    ws.save_context("Клиент", "Север", other)
    old.period.year = 2024
    ws.save_context("Клиент", "Юг", old)
    assert ws.load_context("Клиент", "Юг").organization.address == "Изменено вручную"


def test_site_slug_conflict_cannot_reuse_database(company):
    ws.add_site("Клиент", "Цех 1/2", address="дом 1/2")
    with pytest.raises(FileExistsError):
        ws.add_site("Клиент", "Цех 12", address="дом 12")
    assert ws.load_context("Клиент", "Цех 1/2").extra["site_address"] == "дом 1/2"


def test_same_name_different_case_keeps_both_uploads(company):
    data = [("Акт.txt", b"first"), ("АКТ.TXT", b"second")]
    q = dict(org="Клиент", site="Север", files=[
        dict(name=name, b64=base64.b64encode(b).decode()) for name, b in data])
    out = server.api_intake_upload({}, q)
    assert len(set(s.casefold() for s in out["stored"])) == 2
    att = company.parent / "Север" / "attachments"
    reg = json.loads((att / "intake.json").read_text(encoding="utf8"))
    assert len(reg) == 2
    for row in reg:
        assert hashlib.sha1((att / row["file"]).read_bytes()).hexdigest() == row["sha1"]


def test_upload_belongs_to_single_site_and_original_bytes(company):
    q = dict(org="Клиент", site="Север", files=[
        dict(name="Акт.txt", b64=base64.b64encode(b"alpha").decode())])
    out = server.api_intake_upload({}, q)
    req = dict(org="Клиент", site="Юг", names=out["stored"], upload=out["upload"])
    assert "другой площадке" in server.api_intake_run({}, req)["error"]
    req["site"] = "Север"
    (company.parent / "Север" / "attachments" / "Акт.txt").write_bytes(b"beta")
    with pytest.raises(ValueError, match="изменился"):
        server.api_intake_run({}, req)


def test_calendar_one_payment_only(company):
    from ecodoc.core.models import NVOSObject
    c = ws.load_context("Клиент", "Север")
    c.objects = [NVOSObject(category="II", name="Производство")]
    c.extra["submitted"] = {"nvos-advance:2027": "оплачен I кв."}
    ws.save_context("Клиент", "Север", c)
    q = dict(org="Клиент", site="Север", year=2027)

    def rows():
        return [r for r in server.api_calendar(q, {})["rows"] if r["code"] == "nvos-advance"]

    assert [r["done"] for r in rows()] == ["", "", ""]
    mark = dict(q, code="nvos-advance", note="платёж")
    assert "error" in server.api_mark_submitted({}, mark)
    mark["period"] = rows()[1]["period"]
    assert server.api_mark_submitted({}, mark)["ok"]
    assert [r["done"] for r in rows()] == ["", "платёж", ""]
    assert server.api_mark_submitted({}, dict(mark, note=""))["ok"]
    assert not any(r["done"] for r in rows())


@pytest.mark.parametrize("bad", [None, "", "0.5x", "nan", "-1", 1_000_001, True])
def test_manual_concentration_rejects_bad_input(bad):
    res = server.api_hazard_class({}, {"components": [{"name": "Свинец", "ci": bad}]})
    assert "Ci" in res["error"] and "hazard_class" not in res
