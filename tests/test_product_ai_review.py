"""Независимые пробы полного пути приёма акта, без сети и распознавания."""
from decimal import Decimal

import pytest

from ecodoc.ai import analyzer
from ecodoc.core import workspace
from ecodoc.intake import candidates, intake
from tests.test_product_ai_evidence import ACT, analyze, stored

HEAD = ("Акт приёма-передачи отходов № 350 от 30.06.2026. Получатель "
        "ООО Переработка принял грунт для утилизации.\n")


def _answer(tons, quote=None, date=ACT["date"]):
    data = {"doc_type": "акт", "disposal_acts": [dict(ACT, mass_t=tons, date=date)]}
    if quote is not None:
        data["quotes"] = {"disposal_acts[0].mass_t": quote}
    return data


@pytest.mark.parametrize("line,tons", [
    ("Отходы грунта 7 т/год", "7"),
    ("Отходы грунта 7 т./год", "7"),
    ("Отходы грунта 7 тн ./ год", "7"),
    ("Отходы грунта — нет; стеклобой 7 т", "7"),
    ("Грунт не передавался. Передано стекло 7 т", "7"),
    ("Отходы грунта | стеклобой 7 т", "7"),
    ("Грунт масса 7 т. Не передавался.", "7"),
    ("Нормативная масса грунта 7 т", "7"),
    ("Норма образования грунта — масса 7 т", "7"),
    ("Грунт 8 м³ лом 7 т", "7"),
    ("Грунт 8 м³ | Лом | 7 т", "7"),
    ("Песок 7 т и грунт 8 м³", "7"),
    ("Код | Масса в год, т | Цена\n81111112495 | 7 | 35", "7"),
    ("Отходы грунта 7 тонн за год", "7"),
    ("Отходы грунта 7 т в год", "7"),
    ("Отходы грунта 7000 кг. / год", "7"),
    ("Отходы грунта, общая сумма составила 7 т. рублей", "7"),
    ("Отходы грунта, норма образования 7 т", "7"),
    ("Отходы грунта 7 т (план). Передача не состоялась.", "7"),
    ("Отходы грунта исполнителем не принято 7 т", "7"),
    ("Грунт 7 м³, лом металлов 8 т", "8"),
    ("Бой стекла 7 кг, грунт 800 м³", "0.007"),
    ("Грунт\nПередано стекло 7 т", "7"),
    ("Код | Масса, т./год | Объём\n81111112495 | 7 | 35", "7"),
    ("Код Масса, т Цена\n81111112495 7,5 м³", "7.5"),
    ("Код | Масса, т | Объём\nКод | Объём | Стоимость\n81111112495 | 7 | 35", "7"),
])
@pytest.mark.parametrize("scope", ["all", "other"])
def test_periods_money_and_adjacent_items(monkeypatch, tmp_path, line, tons, scope):
    ctx, rep, items = analyze(monkeypatch, tmp_path, HEAD + line, _answer(tons), scope=scope)
    assert not ctx.waste_acts and not ctx.extra.get("disposal_acts")
    assert not any(w.generated or w.transferred for w in ctx.wastes)
    assert items and all(item.state == candidates.REJECTED for item in items)
    assert any(d.reason == analyzer.MASS_NOT_IN_TEXT for d in rep.doubts)


@pytest.mark.parametrize("line,tons,quote", [
    ("Грунт 7 кг", "0.007", "350"),
    ("Грунт 7 кг", "0.007", "Получатель ООО Переработка"),
    ("Грунт 7 кг\nБой стекла 7 кг", "0.007", "Бой стекла 7 кг"),
    ("Грунт 17 кг", "0.017", "7 кг"),
])
def test_quote_must_be_about_this_mass(monkeypatch, tmp_path, line, tons, quote):
    ctx, rep, items = analyze(monkeypatch, tmp_path, HEAD + line, _answer(tons, quote))
    assert not ctx.waste_acts and not ctx.extra.get("disposal_acts")
    assert items and all(item.state == candidates.REJECTED for item in items)
    assert any(d.reason == analyzer.ACT_QUOTE_MISMATCH for d in rep.doubts)


@pytest.mark.parametrize("line,tons,quote", [
    ("Грунт 7 кг", "0.007", "7 кг"),
    ("Грунт 7 кг", "0.007", "7"),
    ("Грунт 10,0 м³, 0,25 т, цена 7 тыс. руб.", "0.25", "0,25 т"),
    ("Грунт 7 т, оплачено 8 тыс. руб.", "7", None),
    ("Грунт, объём 8 м³, масса 7 т", "7", None),
    ("Грунт | т | 7 | 7000 руб.", "7", None),
])
def test_confirmed_transfer(monkeypatch, tmp_path, line, tons, quote):
    ctx, _, _ = analyze(monkeypatch, tmp_path, HEAD + line, _answer(tons, quote))
    assert [w.mass for w in ctx.waste_acts] == [Decimal(tons)]
    assert [w.transferred for w in ctx.wastes] == [Decimal(tons)]


@pytest.mark.parametrize("date,changed", [("30.06.2026", False), ("01.07.2026", True)])
def test_reload_mass_revision_or_new_date(monkeypatch, tmp_path, date, changed):
    name = "Акт.txt"
    ctx, _ = stored(tmp_path, monkeypatch, name, HEAD + "Масса грунта 7 кг.", _answer("0.007"))
    assert [w.mass for w in ctx.waste_acts] == [Decimal("0.007")]
    path = tmp_path / name
    path.write_text(HEAD.replace(ACT["date"], date) + "Масса грунта 11 кг.", encoding="utf-8")
    monkeypatch.setattr(analyzer, "chat_json", lambda *a, **k: (
        _answer("0.011", date=date), "test/fixture", []))
    names, _ = intake.store([str(path)], "Фирма", "Цех")
    report = intake.analyze_stored(names, "Фирма", "Цех", use_ai=True, ocr=False)
    ctx = workspace.load_context("Фирма", "Цех")
    assert (analyzer.ACT_REVISION in report) is not changed
    expected = [Decimal("0.007")] + ([Decimal("0.011")] if changed else [])
    assert [w.mass for w in ctx.waste_acts] == expected
    assert [Decimal(str(w["mass_t"])) for w in ctx.extra["disposal_acts"]] == expected
    assert [w.transferred for w in ctx.wastes] == [sum(expected)]
    assert not intake.store([str(path)], "Фирма", "Цех")[0]
