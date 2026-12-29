"""Исправление дат по листу протокола. В JSON остаются исходная запись и отдельное решение."""
from __future__ import annotations

import copy
from datetime import datetime
import re

from .component_evidence import _clean, _leaf, _signature, _site_id, date_checks
from ecodoc.core.waste_agg import norm_fkko

KEY = "protocol_dates"
FIELDS = ("date", "sample_act", "sample_act_date", "work_start", "work_end")


def _problems(lab):
    return date_checks({k: str(lab.get(k) or "").strip() for k in FIELDS},
                       str(lab.get("sample_act_date") or "").strip(), True)


def _values(data):
    if not isinstance(data, dict):
        return None
    d = {k: _clean(data.get(k), 120) for k in FIELDS}
    if not re.search(r"\d", d["sample_act"]) or re.search(r"\d{2}\.\d{2}\.\d{4}", d["sample_act"]):
        return None
    dates = []
    for k in ("sample_act_date", "work_start", "work_end", "date"):
        try:
            day = datetime.strptime(d[k], "%d.%m.%Y")
        except ValueError:
            return None
        dates.append(day)
        d[k] = day.strftime("%d.%m.%Y")
    if dates != sorted(dates):
        return None
    d["sample_act"] = "№ " + d["sample_act"].lstrip("№# ").strip() + " от " + d["sample_act_date"]
    return d


def _initial(lab):
    d = {k: str(lab.get(k) or "").strip() for k in FIELDS}
    act = re.fullmatch(r"(.*?)\s+от\s+(\d{1,2}\.\d{1,2}\.\d{4})", d["sample_act"], re.I)
    if act:
        d["sample_act"] = act[1]
        d["sample_act_date"] = d["sample_act_date"] or act[2]
    return d


def _identity(ctx, lab):
    from .waste_passport import protocol_owner, unsure_protocol_no
    site = getattr(ctx, "_loaded_site_dir", None)
    if (not site or lab.get("kind") != "состав/КХА" or not lab.get("ocr")
            or not lab.get("protocol_no") or unsure_protocol_no(lab) or protocol_owner(ctx, lab)):
        return None, None
    leaf = _leaf(ctx, str(lab.get("_src") or ""))
    if not leaf or str(leaf["page"]) != str(lab.get("page")):
        return None, None
    return _signature([_site_id(site), ctx.organization.inn, ctx.organization.name,
                       ctx.extra.get("site_name"), leaf, lab]), leaf


def _untouched(lab, saved):
    if not isinstance(saved, dict) or _signature(lab) != saved.get("after"):
        return lab
    before = saved.get("before")
    if not isinstance(before, dict) or not set(before).issubset(FIELDS):
        return lab
    original = {k: v for k, v in lab.items() if k not in FIELDS}
    original.update(before)
    return original if _signature(original) == saved.get("original") else lab


def stored_context(ctx):
    """Обратное преобразование только точного результата нашей сверки при записи базы."""
    saved = ctx.extra.get(KEY)
    if not isinstance(saved, dict) or not saved:
        return ctx
    stored = copy.copy(ctx)
    stored.extra = dict(ctx.extra)
    stored.extra["lab_results"] = [
        _untouched(lab, saved.get(norm_fkko(lab.get("fkko")))) if isinstance(lab, dict) else lab
        for lab in ctx.extra.get("lab_results") or []]
    return stored


def _resolve(lab, saved, signature):
    if not signature or not isinstance(saved, dict) or signature != saved.get("signature"):
        return lab
    values = _values(saved.get("values"))
    if not values:
        return lab
    candidate = {**lab, **values}
    if (_signature(candidate) == saved.get("after")
            and _untouched(candidate, saved) == lab
            and _signature([signature, candidate]) == saved.get("check")):
        return candidate
    return lab


def apply(ctx):
    """Единственный снимок для всех модулей, в том числе расчётов, выдачи и повторной сверки."""
    saved = ctx.extra.get(KEY)
    if not isinstance(saved, dict):
        return
    for i, lab in enumerate(ctx.extra.get("lab_results") or []):
        if not isinstance(lab, dict):
            continue
        entry = saved.get(norm_fkko(lab.get("fkko")))
        if isinstance(entry, dict) and _signature(lab) == entry.get("original"):
            key, _ = _identity(ctx, lab)
            ctx.extra["lab_results"][i] = _resolve(lab, entry, key)


def _items(ctx):
    from .waste_passport import lab_result_for, _COMP_KINDS
    saved = ctx.extra.get(KEY) or {}
    for w in ctx.wastes:
        code = norm_fkko(w.fkko_code)
        record = lab_result_for(ctx, w, kinds=_COMP_KINDS)
        if not record or norm_fkko(record.get("fkko")) != code or not record.get("ocr"):
            continue
        entry = saved.get(code) if isinstance(saved, dict) else None
        lab = _untouched(record, entry)
        issues = _problems(lab)
        if not issues and not entry:
            continue
        signature, leaf = _identity(ctx, lab)
        current = _resolve(lab, entry, signature)
        yield record, lab, dict(fkko=code, name=w.name, number=str(lab.get("protocol_no") or ""),
                               signature=signature, leaf=leaf, source=lab.get("_src", ""),
                               issues=issues, values=_initial(current), original=_initial(lab),
                               confirmed=current is not lab, stale=bool(entry and current is lab))


def state(ctx):
    return [r for _, _, r in _items(ctx)]


def decide(ctx, requests):
    if not isinstance(requests, dict) or not requests:
        return ["Укажите даты протокола."], []
    updated = dict(ctx.extra.get(KEY) or {})
    pending = []
    items = list(_items(ctx))
    for code, request in requests.items():
        matches = [it for it in items if it[2]["fkko"] == code]
        if len(matches) != 1 or not isinstance(request, dict):
            return ["Выберите действующий протокол без дубликатов кода."], []
        record, lab, review = matches[0]
        key = review["signature"]
        if not key or request.get("signature") != key:
            return ["Проверьте оригинал и заказчика. Сведения изменились или лист недоступен."], []
        if request.get("undo") is True:
            updated.pop(code, None)
            pending.append((record, dict(lab)))
            continue
        values = _values(request.get("values"))
        if request.get("checked") is not True or not values:
            return ["Сверьте номер акта и даты по оригиналу. Укажите даты в порядке от приёмки "
                    "пробы до выдачи протокола в формате ДД.ММ.ГГГГ."], []
        corrected = {**lab, **values}
        updated[code] = dict(signature=key, original=_signature(lab), after=_signature(corrected),
                             before={k: lab[k] for k in FIELDS if k in lab},
                             values=_initial(corrected), check=_signature([key, corrected]))
        pending.append((record, corrected))
    for record, changes in pending:
        record.clear()
        record.update(changes)
    if updated:
        ctx.extra[KEY] = updated
    else:
        ctx.extra.pop(KEY, None)
    return [], ["protocol_dates:" + code for code in requests]
