"""Проверки приёма до и после автоматического выбора кандидатов. Без сети."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest

from ecodoc.ai import analyzer
from ecodoc.ai.config import AIConfig
from ecodoc.core import workspace
from ecodoc.core.models import ReportContext
from ecodoc.intake import candidates, crosscheck, intake
from ecodoc.parsers.text_extract import ExtractedDoc


ACT = {"date": "30.06.2026", "counterparty": "ООО Переработка", "fkko": "81111112495",
       "waste_name": "Отходы грунта при проведении открытых земляных работ",
       "operation": "утилизация", "hazard_class": 5}
ACT_TEXT = ("Акт приёма-передачи отходов № 350 от 30.06.2026. Получатель ООО Переработка "
            "принял грунт для утилизации. Масса грунта 7 кг.")
CODE = "78-1234-123456-П"


def analyze(monkeypatch, tmp_path, content, data, name="Акт.txt", scope="all"):
    monkeypatch.setattr(analyzer, "chat_json", lambda *a, **k: (deepcopy(data), "test/fixture", []))
    doc = ExtractedDoc(Path(name), content, [content], "txt")
    ctx = ReportContext()
    ctx.period.year = 2026
    sink = candidates.Sink(tmp_path / "site")
    rep = analyzer.analyze_docs([doc], ctx, AIConfig(provider="test", model="fixture"), scope=scope, sink=sink)
    assert not rep.errors
    crosscheck.auto_apply(ctx, sink.store, crosscheck.group(sink.store.items, ctx))
    return ctx, rep, sink.store.items


@pytest.mark.parametrize("value", ["350", "7", "7000", "351", "0.007"])
@pytest.mark.parametrize("scope", ["all", "other"])
def test_act_kg_vs_number(monkeypatch, tmp_path, value, scope):
    ctx, rep, items = analyze(monkeypatch, tmp_path, ACT_TEXT,
                              {"doc_type": "акт", "disposal_acts": [dict(ACT, mass_t=value)]}, scope=scope)
    if value == "0.007":
        assert ctx.extra["disposal_acts"][0]["mass_t"] == value
        if scope == "all":
            assert [w.mass for w in ctx.waste_acts] == [Decimal(value)]
            assert [w.transferred for w in ctx.wastes] == [Decimal(value)]
    else:
        assert not ctx.waste_acts and not ctx.extra.get("disposal_acts")
        assert not any(w.generated or w.transferred for w in ctx.wastes)
        assert any(d.reason == analyzer.MASS_NOT_IN_TEXT for d in rep.doubts)
        assert items and all(c.state == candidates.REJECTED for c in items)


@pytest.mark.parametrize("fragment,tons,valid", [
    ("Отходы грунта 1\u00a0234,5 кг", "1.2345", True),
    ("Отходы грунта 1,234 т", "1234", False),
    ("Отходы грунта 1,234 т", "1.234", True),
    ("Отходы грунта — 0,25 т.", "0.25", True),
    ("Отходы грунта, плотность 1,2 т/м³", "1.2", False),
    ("Отходы грунта 250 м³", "250", False),
    ("Отходы грунта, цена 700 руб./т", "700", False),
    ("Отходы грунта, масса −7 кг", "0.007", False),
    ("Отходы грунта 350", "350", False),
    ("Отходы грунта № 350 т.", "350", False),
    ("Отходы грунта 10 м³ / 4,45т", "4.45", True),
    ("Отходы грунта 1 / 4 т", "4", False),
    ("Отходы грунта образовано 15 т передано 14 т", "14", True),
    ("Отходы грунта образовано 15 т передано 14 т", "15", False),
    ("Отходы грунта остаток 8 кг", "0.008", False),
    ("ФККО | Масса, кг | Цена\n81111112495 | 350 | 100", "0.35", True),
    ("ФККО | Масса, кг | Цена\n81111112495 | 350 | 100", "0.1", False),
    ("Код\tМасса (т)\n81111112495\t7\n73310001724\t9", "9", False),
    ("81111112495 7 т\n73310001724 9 т", "7", True),
    ("81111112495 7 т\n73310001724 9 т", "9", False),
    ("73310001724 9 т", "9", False),
])
def test_act_units(fragment, tons, valid):
    assert analyzer._act_mass_confirmed(dict(ACT, mass_t=tons), fragment) is valid


def test_act_without_code_and_name_is_not_stored(tmp_path, monkeypatch):
    row = dict(ACT, fkko="", waste_name="", mass_t="0.007")
    ctx, _, _ = analyze(monkeypatch, tmp_path, ACT_TEXT, {"doc_type": "акт", "disposal_acts": [row]})
    assert not ctx.waste_acts and not ctx.extra.get("disposal_acts")


@pytest.mark.parametrize("key", ["disposal_acts[0].mass_t", "disposal_acts[].mass_t"])
def test_act_fabricated_quote_is_not_silently_accepted(tmp_path, monkeypatch, key):
    ctx, rep, items = analyze(monkeypatch, tmp_path, ACT_TEXT,
                              {"doc_type": "акт", "disposal_acts": [dict(ACT, mass_t="0.007")],
                               "quotes": {key: "подложная цитата 7 кг"}})
    assert not ctx.waste_acts and not ctx.extra.get("disposal_acts")
    assert items and all(c.state == candidates.REJECTED for c in items)
    assert any(d.reason == analyzer.UNVERIFIED_REASON for d in rep.doubts)


@pytest.mark.parametrize("quotes", [{}, {"objects[].code": CODE}, {"objects[0].code": "Том ООС"}])
def test_unconfirmed_object_and_water_cannot_return_via_candidates(tmp_path, monkeypatch, quotes):
    ctx, rep, items = analyze(monkeypatch, tmp_path, "Том ООС. На предприятии ведутся земельные работы.",
                              {"objects": [{"code": CODE, "name": "Завод Чужой", "category": "III",
                                            "address": "г. Город, ул. Сторонняя, д. 2"}],
                               "water": {"discharge_to_water_bodies": False, "wheel_wash": True,
                                         "evidence": [{"page": 42, "quote": "выдумано"}]},
                               "quotes": quotes}, "Проект ООС.txt")
    assert not ctx.objects and not ctx.extra.get("water")
    assert items and all(c.state == candidates.REJECTED and c.reason for c in items)
    assert any(d.field == "water.discharge_to_water_bodies" for d in rep.doubts)


def test_confirmed_code_does_not_confirm_unrelated_attributes(tmp_path, monkeypatch):
    text = f"Выписка. Код объекта НВОС {CODE}. Завод № 5. Раздел III."
    ctx, rep, _ = analyze(monkeypatch, tmp_path, text,
                          {"objects": [{"code": CODE, "name": "Завод № 5", "category": "III",
                                        "address": "г. Город, дом 7"}]}, "Выписка НВОС.txt")
    assert [(o.code, o.name, o.address, o.category) for o in ctx.objects] == [(CODE, "Завод № 5", "", "")]
    assert len(rep.doubts) >= 2


@pytest.mark.parametrize("text,quote", [(f"Номер 1{CODE}", CODE), (f"Код {CODE}", "ложная цитата")])
def test_code_in_truncated_or_missing_quote(tmp_path, monkeypatch, text, quote):
    ctx, rep, items = analyze(monkeypatch, tmp_path, text,
                              {"objects": [{"code": CODE}], "quotes": {"objects[].code": quote}})
    assert not ctx.objects and rep.doubts
    assert items and all(c.state == candidates.REJECTED for c in items)


@pytest.mark.parametrize("category,quote,expected", [
    ("II", f"{CODE} Категория II", "II"),
    ("III", f"Раздел III. Код {CODE}", ""),
    ("III", "78-1234-123457-П Категория III", ""),
    ("III", "", ""),
])
def test_two_objects_on_one_page(tmp_path, monkeypatch, category, quote, expected):
    text = f"Раздел III. Код {CODE} Категория II. Код 78-1234-123457-П Категория III."
    ctx, rep, _ = analyze(monkeypatch, tmp_path, text,
                          {"objects": [{"code": CODE, "category": category}],
                           "quotes": {"objects[0].category": quote}}, "Выписка НВОС.txt")
    assert [(o.code, o.category) for o in ctx.objects] == [(CODE, expected)]
    assert any(d.field == "objects[0].category" for d in rep.doubts) == (not expected)


@pytest.mark.parametrize("value", [True, 0, "нет"])
def test_water_requires_exact_value_and_type(tmp_path, monkeypatch, value):
    text = "Сброс сточных вод в водные объекты не предусмотрен."
    ctx, rep, _ = analyze(monkeypatch, tmp_path, text, {"water": {"discharge_to_water_bodies": value}})
    assert not ctx.extra.get("water") and any(d.field == "water.discharge_to_water_bodies" for d in rep.doubts)


def test_confirmed_water_rebuilds_evidence(tmp_path, monkeypatch):
    text = "Сброс сточных вод в водные объекты не предусмотрен."
    data = {"water": {"discharge_to_water_bodies": False, "evidence": [{"page": 42, "quote": "выдумано"}]}}
    ctx, _, _ = analyze(monkeypatch, tmp_path, text, data, "Проект ООС.txt")
    assert ctx.extra["water"]["discharge_to_water_bodies"] is False
    assert [(e["page"], e["quote"]) for e in ctx.extra["water"]["evidence"]] == [(1, text)]


def test_previous_unverified_candidates_cannot_be_applied(tmp_path, monkeypatch):
    sink = candidates.Sink(tmp_path / "site")
    key = candidates.act_key(ACT["fkko"], ACT["date"], ACT["counterparty"], "350") + ".mass"
    sink.add(key, "350", file="Акт.txt", unit="т")
    sink.add(f"objects[code={CODE}].code", CODE, file="Акт.txt")
    sink.flush()
    ctx, _, items = analyze(monkeypatch, tmp_path, ACT_TEXT,
                            {"doc_type": "акт", "disposal_acts": [dict(ACT, mass_t="350")],
                             "objects": [{"code": CODE}]})
    assert len(items) == 2 and all(c.state == candidates.REJECTED and c.seen == 2 for c in items)
    assert not ctx.objects and not ctx.waste_acts


def stored(tmp_path, monkeypatch, filename, content, answer):
    from ecodoc.ai import detect
    monkeypatch.setattr(detect, "ensure_configured", lambda: AIConfig(provider="test", model="fixture"))
    monkeypatch.setattr(analyzer, "chat_json", lambda *args: (deepcopy(answer), "test/fixture", []))
    workspace.add_org("Фирма")
    workspace.add_site("Фирма", "Цех")
    path = tmp_path / filename
    path.write_text(content, encoding="utf-8")
    names, _ = intake.store([str(path)], "Фирма", "Цех")
    report = intake.analyze_stored(names, "Фирма", "Цех", use_ai=True, ocr=False)
    return workspace.load_context("Фирма", "Цех"), report


def test_ai_act_after_storage_and_reload(tmp_path, monkeypatch):
    ctx, report = stored(tmp_path, monkeypatch, "Акт.txt", ACT_TEXT,
                         {"doc_type": "акт", "disposal_acts": [dict(ACT, mass_t="350")]})
    assert analyzer.MASS_NOT_IN_TEXT in report
    assert not ctx.waste_acts and not ctx.extra.get("disposal_acts")
    assert not any(w.generated or w.transferred for w in ctx.wastes)


def test_ai_object_and_discharge_after_storage_and_reload(tmp_path, monkeypatch):
    ctx, report = stored(tmp_path, monkeypatch, "ООС.txt", "Том ООС. На предприятии ведутся земельные работы.",
                         {"objects": [{"code": CODE, "name": "Завод Чужой", "category": "III",
                                       "address": "г. Город, ул. Сторонняя, д. 2"}],
                          "water": {"discharge_to_water_bodies": False},
                          "quotes": {"objects[].code": CODE, "water.discharge_to_water_bodies": "Сброса нет."}})
    assert analyzer.UNVERIFIED_REASON in report
    assert not ctx.objects and not ctx.extra.get("water")
