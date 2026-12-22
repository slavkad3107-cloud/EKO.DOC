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
        # обычная десятичная запись (ПЛ-226, Х-60): str(Decimal) малой массы —
        # «9E-7» (так она лежала в context.json и показывалась в поле формы),
        # «круглой нормализованной» — «3.5E+2»; хвостовые нули — как записаны
        return num.plain(obj)
    if isinstance(obj, list):
        return [_enc(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _enc(v) for k, v in obj.items()}
    return obj


def to_json(ctx: ReportContext, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # атомарная запись: context.json — единственная база площадки; сбой на
    # середине записи не должен оставить битый файл. Временный файл — с
    # уникальным именем (core/atomic, P9-24): общее «context.json.tmp» давало
    # отказы при одновременном сохранении из двух потоков
    write_text_atomic(path, json.dumps(_enc(ctx), ensure_ascii=False, indent=2))
    return path


def _dec(v) -> Decimal:
    """Decimal из значения формы: терпит запятую («1,5»), пробелы и пустоту."""
    s = str(v if v not in (None, "") else 0).replace(",", ".").replace(" ", "")
    try:
        return Decimal(s)
    except Exception:
        return Decimal(0)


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


def from_json(path: str | Path) -> ReportContext:
    # utf-8-sig: терпим BOM от Блокнота и прочих Windows-редакторов
    return from_dict(json.loads(Path(path).read_text(encoding="utf-8-sig")))


def from_dict(data: dict) -> ReportContext:
    """Контекст из уже разобранного JSON (файл, форма GUI, ответ ИИ).

    Единственное место, где сырые строки приводятся к типам модели (Decimal,
    Medium, int) — поэтому любой внешний источник данных должен проходить
    через него, а не собирать dataclass'ы напрямую."""
    ctx = ReportContext()
    ctx.organization = _build(Organization, data.get("organization", {}))
    # у ИП КПП не бывает — вычищаем мусор, попавший из счетов контрагентов
    # в старых версиях (иначе он навсегда остаётся в сохранённой базе)
    if ctx.organization.is_individual and ctx.organization.kpp:
        ctx.organization.kpp = ""
    ctx.period = _build(ReportPeriod, data.get("period", {}))
    # год/квартал из формы приходят строками — приводим к int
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
                  "placed_over", "accumulated_end")
    for wd in data.get("wastes", []):
        w = _build(WasteFlow, wd)
        for a in dec_fields:
            setattr(w, a, _dec(wd.get(a)))
        # Кст: пусто = не применяется (None => 1 в расчёте)
        w.k_st = _dec(wd["k_st"]) if wd.get("k_st") not in (None, "") else None
        w.hazard_class = _to_int(w.hazard_class) or 5   # из формы приходит строкой
        ctx.wastes.append(w)

    # первичный ввод по отходам — справки-акты
    for ad in data.get("waste_acts", []):
        a = _build(WasteAct, ad)
        for fld in ("mass", "volume_m3", "density"):
            setattr(a, fld, _dec(ad.get(fld)))
        a.hazard_class = _to_int(a.hazard_class) or 5
        ctx.waste_acts.append(a)

    # если движение не задано вручную — рассчитать из актов
    from ecodoc.core.waste_agg import apply_acts
    apply_acts(ctx)
    return ctx
