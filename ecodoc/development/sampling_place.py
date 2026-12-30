"""Подтверждённое по оригиналу место отбора для конкретного протокола и отхода."""
from __future__ import annotations

import re

from .component_evidence import _leaf, _signature, _site_id
from ecodoc.core import waste_refdata as ref
from ecodoc.core.site_profile import distinct_codes
from ecodoc.core.waste_agg import norm_fkko

KEY = "sampling_decisions"


def _valid(value):
    return (isinstance(value, str) and 6 <= len(value.strip()) <= 600
            and not re.search(r"[\x00-\x1f\x7f]", value)
            and len(re.findall(r"[а-яёa-z]", value, re.I)) >= 3)


def _identity(ctx, code, lab):
    from .waste_passport import protocol_owner, unsure_protocol_no
    site = getattr(ctx, "_loaded_site_dir", None)
    if (not site or not code or not lab or not lab.get("protocol_no") or not lab.get("substances")
            or unsure_protocol_no(lab) or protocol_owner(ctx, lab) != 0
            or norm_fkko(lab.get("fkko") or "") != code):
        return None
    src = str(lab.get("_src") or "")
    leaf = _leaf(ctx, src)
    if not leaf or (lab.get("page") and str(leaf["page"]) != str(lab["page"])):
        return None
    current = ref.site_address_for(ctx)
    org = ctx.organization
    raw = str(lab.get("sample_place") or "")


    signature = _signature([_site_id(site), org.inn, org.name, org.address, ctx.extra.get("site_name"),
                            current, code, src, leaf, lab["protocol_no"], lab.get("sample_id"),
                            lab.get("customer_inn"), raw])



    binding = _signature([_site_id(site), org.inn, org.name, ctx.extra.get("site_name"),
                          sorted(distinct_codes(ctx)), code, src, leaf, lab["protocol_no"],
                          lab.get("sample_id"), lab.get("customer_inn"), raw])
    details = ctx.extra.get("waste_details")
    stored = [c.get("site_address") for k, c in (details.items() if isinstance(details, dict) else ())
              if norm_fkko(k) == code and isinstance(c, dict) and c.get("site_address")]
    free = not any(addr != org.address for addr in stored)
    return dict(fkko=code, signature=signature, binding=binding, number=str(lab["protocol_no"]),
                source=src, leaf=leaf, place=raw[:600], site=current,
                can_use_both=free and (not current or ref.site_address_source(ctx) == "org"))


def _choice(row, saved):
    if (not row or not isinstance(saved, dict) or not _valid(saved.get("address"))
            or saved.get("use") not in ("sample", "both")):
        return {}


    key = "binding" if "binding" in saved else "signature"
    if row[key] != saved.get(key):
        return {}
    if saved["use"] == "both" and not row["can_use_both"]:


        return dict(saved, use="sample")
    return saved


def confirmed(ctx, code, lab):
    choices = ctx.extra.get(KEY)
    if not isinstance(choices, dict) or not choices.get(code):
        return {}
    if sum(norm_fkko(w.fkko_code) == code for w in ctx.wastes) != 1:
        return {}
    return _choice(_identity(ctx, code, lab), choices.get(code))


def state(ctx):
    from .waste_composition import _lab_with_composition
    from .waste_passport import _details
    rows = []
    saved = ctx.extra.get(KEY)
    codes = [norm_fkko(w.fkko_code) for w in ctx.wastes]
    for code, w in zip(codes, ctx.wastes):
        if not code or codes.count(code) != 1:
            continue
        lab = _lab_with_composition(ctx, w)
        row = _identity(ctx, code, lab)
        if not row:
            continue
        basis = _details(ctx, w, composition_record=lab)
        if code.endswith("5"):
            row["can_use_both"] = False
        elif basis.get("_comp_kind") == "manual" or basis.get("_protocol_conflict") or not basis.get("_lab_record"):
            row["blocked"] = "Сначала выберите протокол как основание состава и устраните расхождения в карточке отхода."
        if basis.get("_place_review"):
            row["can_use_both"] = False
        previous = saved.get(code) if isinstance(saved, dict) else None
        choice = {} if row.get("blocked") else _choice(row, previous)
        rows.append(dict(row, name=w.name, address=choice.get("address", ""), use=choice.get("use", ""),
                         stale=bool(previous and not choice)))
    return rows


def decide(ctx, requests):
    if not isinstance(requests, dict) or not requests:
        return ["Укажите протокол для сверки места отбора."], []
    rows = {r["fkko"]: r for r in state(ctx)}
    updated = dict(ctx.extra.get(KEY) or {})
    for code, req in requests.items():
        row = rows.get(code)
        if not row or not isinstance(req, dict) or row["signature"] != req.get("signature"):
            return ["Протокол или площадка изменились. Перечитайте данные и повторите сверку."], []
        if req.get("undo") is True:
            updated.pop(code, None)
            continue
        if row.get("blocked"):
            return [row["blocked"]], []
        address, use = req.get("address"), req.get("use")
        if req.get("checked") is not True or not _valid(address):
            return ["Проверьте место отбора по оригиналу и подтвердите введённый адрес."], []
        if use not in ("sample", "both") or (use == "both" and not row["can_use_both"]):
            return ["Место образования уже задано. Измените его в карточке отхода или площадки."], []
        updated[code] = dict(address=address.strip(), signature=row["signature"],
                             binding=row["binding"], use=use)
    if updated:
        ctx.extra[KEY] = updated
    else:
        ctx.extra.pop(KEY, None)
    return [], ["sampling_place:" + code for code in requests]
