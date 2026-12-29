"""Ручные решения по актам переживают сохранение и повторный разбор источников."""

from dataclasses import fields

from ecodoc.intake.candidates import act_key

_FIELD = "waste_act_decisions"


def key(act) -> str:
    return act_key(act.fkko_code, act.date, act.receiver, act.mass)


def source_key(rec: dict, fkko=None) -> str:
    return act_key(rec.get("fkko") if fkko is None else fkko,
                   rec.get("date") or rec.get("period"), rec.get("counterparty"), rec.get("mass_t"))


def protected(ctx, identity: str) -> bool:
    saved = (ctx.extra or {}).get(_FIELD)
    return isinstance(saved, dict) and saved.get(identity) in ("removed", "manual")


def _rows(ctx):


    result = {}
    for act in ctx.waste_acts:
        values = tuple(getattr(act, f.name) for f in fields(act)
                       if f.name not in ("year", "quarter", "month"))
        result.setdefault(key(act), []).append(values)
    return result


def record_edits(prev, ctx) -> None:
    if prev is None:
        return
    before, after = _rows(prev), _rows(ctx)
    old = (prev.extra or {}).get(_FIELD)
    saved = dict(old) if isinstance(old, dict) else {}
    for identity in before.keys() - after.keys():
        saved[identity] = "removed"
    for identity, rows in after.items():
        if rows != before.get(identity):
            saved[identity] = "manual"
    if saved:
        ctx.extra[_FIELD] = saved
    else:
        ctx.extra.pop(_FIELD, None)
