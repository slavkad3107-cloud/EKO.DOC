"""Сериализация ReportContext в JSON и обратно.

JSON — это «форма для ручной доводки»: после парсинга документов контекст
выгружается в .json, эколог правит его в любом редакторе, затем по нему
генерируются XML и печатная форма.
"""
from __future__ import annotations

from ecodoc.core import num
from ecodoc.core.atomic import write_text_atomic

import json
from dataclasses import fields, is_dataclass
from decimal import Decimal
from enum import Enum
from pathlib import Path

from ecodoc.core.models import (Medium, NVOSObject, Organization, Pollutant,
                                ReportContext, ReportPeriod, WasteAct, WasteFlow)


def _enc(obj):
    if is_dataclass(obj):
        return {f.name: _enc(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Decimal):



        return num.plain(obj)
    if isinstance(obj, list):
        return [_enc(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _enc(v) for k, v in obj.items()}
    return obj


def context_text(ctx: ReportContext) -> str:
    return json.dumps(_enc(ctx), ensure_ascii=False, indent=2)


def to_json(ctx: ReportContext, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)




    write_text_atomic(path, context_text(ctx))
    return path


_SPACES = str.maketrans("", "", " \xa0\u202f")


def _dec(v) -> Decimal:
    """Decimal из значения формы: терпит запятую («1,5»), пробелы и пустоту."""
    s = str(v if v not in (None, "") else 0).replace(",", ".").translate(_SPACES)
    try:
        amount = Decimal(s)
    except Exception:
        return Decimal(0)
    if not amount.is_finite():
        raise ValueError("Недопустимое числовое значение. Проверьте массы и коэффициенты.")
    return amount


def _build(cls, data: dict):
    kwargs = {}
    for f in fields(cls):
        if f.name not in data:
            continue
        kwargs[f.name] = data[f.name]
    return cls(**kwargs)


def _to_int(v):
    """Число из строки/None (формы шлют строки). Мусор -> 0."""
    if v in (None, ""):
        return 0
    try:
        return int(float(str(v).replace(",", ".")))
    except (ValueError, TypeError):
        return 0


def check_card(data: dict) -> None:
    """Сохранённые величины не должны превращаться в 0 или V класс из-за опечатки."""
    import re
    if not isinstance(data, dict) or not data.keys() & ReportContext.__dataclass_fields__.keys():
        raise ValueError("В карточке нет данных площадки.")
    for key in ("organization", "period", "extra", "provenance"):
        if key in data and not isinstance(data[key], dict):
            raise ValueError(f"В карточке повреждён раздел {key}.")
    for key, label in (("year", "год"), ("quarter", "квартал")):
        v = data.get("period", {}).get(key)
        if v is not None and str(v).strip() and (
                not re.fullmatch(r"[0-9]{1,4}(?:[.,]0+)?", str(v).strip()) or
                (key == "quarter" and _to_int(v) not in range(5))):
            raise ValueError(f"Отчётный период. Проверьте {label}.")
    for group, model, label in (("pollutants", Pollutant, "Выбросы и сбросы"),
                                ("wastes", WasteFlow, "Отходы"), ("waste_acts", WasteAct, "Акты")):
        fields_to_check = [f.name for f in fields(model) if "Decimal" in str(f.type) or f.name == "hazard_class"]
        if not isinstance(data.get(group, []), list):
            raise ValueError(f"{label}. Ожидается список записей.")
        for i, row in enumerate(data.get(group, []), 1):
            if not isinstance(row, dict):
                raise ValueError(f"{label}, строка {i}. Проверьте структуру записи.")
            for key in fields_to_check:
                value = row.get(key)
                if value is None or not str(value).strip():
                    continue
                text = str(value).strip().replace(",", ".").replace("\xa0", " ").replace("\u202f", " ")
                if not re.fullmatch(r"[+-]?(?:(?:[0-9]+|[0-9]{1,3}(?: [0-9]{3})+)(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", text):
                    raise ValueError(f"{label}, строка {i}. Проверьте число в поле «{key}».")
                if key == "hazard_class" and _dec(text) not in range(1, 6):
                    raise ValueError(f"{label}, строка {i}. Укажите класс опасности от I до V.")


def from_json(path: str | Path) -> ReportContext:

    return from_dict(json.loads(Path(path).read_text(encoding="utf-8-sig")))


def from_dict(data: dict) -> ReportContext:
    """Контекст из уже разобранного JSON (файл, форма GUI, ответ ИИ).

    Единственное место, где сырые строки приводятся к типам модели (Decimal,
    Medium, int) — поэтому любой внешний источник данных должен проходить
    через него, а не собирать dataclass'ы напрямую."""
    ctx = ReportContext()
    ctx.organization = _build(Organization, data.get("organization", {}))


    if ctx.organization.is_individual and ctx.organization.kpp:
        ctx.organization.kpp = ""
    ctx.period = _build(ReportPeriod, data.get("period", {}))

    ctx.period.year = _to_int(ctx.period.year)
    ctx.period.quarter = _to_int(ctx.period.quarter) or None
    ctx.objects = [_build(NVOSObject, o) for o in data.get("objects", [])]
    ctx.extra = data.get("extra", {})
    ctx.provenance = data.get("provenance", {})

    for pd in data.get("pollutants", []):
        p = _build(Pollutant, pd)
        p.medium = Medium(pd.get("medium", "air"))
        for a in ("mass_norm", "mass_limit", "mass_over"):
            setattr(p, a, _dec(pd.get(a)))
        p.k_ot = _dec(pd["k_ot"]) if pd.get("k_ot") not in (None, "") else None
        ctx.pollutants.append(p)

    dec_fields = ("accumulated_start", "accumulated_start_nakopl", "generated",
                  "received", "processed", "used", "neutralized", "transferred",
                  "transferred_processing", "transferred_util", "transferred_neutral",
                  "transferred_storage", "transferred_burial", "placed_norm",
                  "placed_over", "placed_storage", "placed_burial", "accumulated_end",
                  "accumulated_end_nakopl")
    for wd in data.get("wastes", []):
        w = _build(WasteFlow, wd)
        for a in dec_fields:
            setattr(w, a, _dec(wd.get(a)))

        w.k_st = _dec(wd["k_st"]) if wd.get("k_st") not in (None, "") else None
        w.hazard_class = _to_int(w.hazard_class) or 5
        ctx.wastes.append(w)


    for ad in data.get("waste_acts", []):
        a = _build(WasteAct, ad)
        for fld in ("mass", "volume_m3", "density"):
            setattr(a, fld, _dec(ad.get(fld)))
        a.hazard_class = _to_int(a.hazard_class) or 5
        ctx.waste_acts.append(a)


    from ecodoc.core.waste_agg import apply_acts
    apply_acts(ctx)
    return ctx
