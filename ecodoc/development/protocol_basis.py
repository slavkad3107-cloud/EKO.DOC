"""Основание паспорта и справки. Решение привязано к двум сверенным записям."""
from __future__ import annotations

from copy import deepcopy

from ecodoc.core import waste_refdata as R
from ecodoc.core.waste_agg import norm_fkko


def detail_key(details: dict, code: str) -> str:
    """Используем существующий ключ даже при разной группировке цифр."""
    if isinstance(details.get(code), dict):
        return code
    digits = norm_fkko(code)
    return next((k for k, v in details.items() if isinstance(v, dict)
                 and digits and norm_fkko(k) == digits), code)


def _text(x) -> str:
    return str(x or "").strip()


def document(lab: dict) -> dict:
    from .waste_composition import protocol_mis
    from .waste_passport import unsure_protocol_no

    return {"number": unsure_protocol_no(lab) or _text(lab.get("protocol_no")),
            "date": _text(lab.get("date")), "lab": _text(lab.get("lab")),
            "lab_attestation": _text(lab.get("lab_attestation")),
            "method_doc": "; ".join(protocol_mis(lab)),
            "source": _text(lab.get("_src")), "pages": list(lab.get("pages") or []),
            "sample_id": _text(lab.get("sample_id") or lab.get("sample_act")),
            "customer_inn": _text(lab.get("customer_inn"))}


def _key(s) -> str:
    return " ".join(_text(s).casefold().split())


def _differences(card, doc):
    from ecodoc.parsers.protocol_tables import src_file
    from .waste_passport import _parse_date

    def day(s):
        return _parse_date(s) or _key(s)

    def lab(s):
        return R.lab_key(s) or _key(s)

    def att(s):
        return R.norm_attestation(str(s), "")

    def methods(s):
        return {_key(m) for m in _text(s).split(";") if _key(m)}

    differences = []
    if not _text(card.get("number")) or _key(card["number"]) != _key(doc["number"]):
        differences.append("номер")
    for k, label, normalize in (
            ("date", "дата", day), ("lab", "лаборатория", lab),
            ("sample_id", "проба", _key), ("customer_inn", "заказчик", _key),
            ("source", "файл", src_file), ("lab_attestation", "аттестат", att)):
        a, b = _text(card.get(k)), _text(doc.get(k))
        if k == "lab_attestation" and not (R.attestation_complete(a) and R.attestation_complete(b)):
            continue
        if a and b and normalize(a) != normalize(b):
            differences.append(label)
    old, new = methods(card.get("method_doc")), methods(doc.get("method_doc"))
    if old and new and not old.issubset(new):
        differences.append("методика")
    return differences


def _foreign_card(ctx, card):
    """Только явно чужой кэш. Отсутствие источника не доказывает, что он чужой."""
    from .waste_passport import protocol_owner

    inn = _text(card.get("customer_inn"))
    if inn and ctx.organization.inn and inn != _text(ctx.organization.inn):
        return True
    if not card.get("number"):
        return False
    matches = [x for x in ctx.extra.get("lab_results") or [] if isinstance(x, dict)
               and _key(x.get("protocol_no")) == _key(card["number"])]
    return bool(matches) and all(protocol_owner(ctx, x) == 2 for x in matches)


def describe(p):
    where = p.get("source") or ""
    if p.get("pages"):
        where += " (листы " + ", ".join(map(str, p["pages"])) + ")"
    return ", ".join(x for x in (
        "№ " + (_text(p.get("number")) or "не прочитан"), _text(p.get("date")),
        _text(p.get("lab")), _text(p.get("lab_attestation")), _text(p.get("method_doc")),
        "проба " + _text(p["sample_id"]) if p.get("sample_id") else "",
        "ИНН " + _text(p["customer_inn"]) if p.get("customer_inn") else "",
        where or "источник не указан") if x)


def _composition(rows):

    norm, _ = R.normalize_components(rows, rescale=False)
    return sorted([_key(r.get("name")), str(R.parse_value(r.get("percent")))] for r in norm)


def describe_rows(review, side):
    rows = (_composition(review["manual_components"]) if review.get("manual_components")
            else review.get("manual_rows")) if side == "card" else review.get("rows")
    if side == "lab" and not review.get("document"):
        return ""
    return ", ".join(f"{name} {value.replace('.', ',')}%" if value != "None" else f"{name} — уточните долю"
                     for name, value in (rows or []))


def _lab_rows(lab):
    from .waste_passport import protocol_rows
    return [{"name": s.get("name", ""), "percent": s.get("value", s.get("percent", "")),
             "unit": s.get("unit", "")} for s in protocol_rows(lab)[0]]


def resolve(ctx, rec, lab, owner, manual):
    """Не изменяет карточку. Не соединяет состав и реквизиты разных протоколов."""
    saved = rec.get("protocol")
    card = dict(saved) if isinstance(saved, dict) else {}
    previous = rec.get("protocol_review")
    review = previous if isinstance(previous, dict) and previous.get("selected") == card else {}
    if not lab:
        if review:
            return card, {**review, "document": {}, "choice": "", "allow_card": False, "allow_lab": False,
                          "undo": True, "reason": "Выбранный протокол больше не найден. "
                          "Загрузите его повторно или отмените выбор."}, ""
        if _foreign_card(ctx, card):
            return card, {"reason": "Сохранённый протокол другого заказчика. Проверьте первичный документ.",
                          "card": card, "document": {}, "choice": "", "allow_card": False, "allow_lab": False}, ""
        return card, {}, ""
    doc = document(lab)
    if not any(_text(card.get(k)) for k in ("number", "date", "lab", "lab_attestation", "method_doc")):
        if manual and owner != 0:
            return {}, {}, ""
        if not manual or not lab.get("substances") or _composition(rec["components"]) == _composition(_lab_rows(lab)):
            return doc, {}, ""

        card = {}

    if _key(card.get("number")) != _key(doc["number"]) and card.get("source") == doc["source"]:
        for key in ("source", "pages", "sample_id", "customer_inn"):
            if card.get(key) == doc[key]:
                card.pop(key, None)
    if manual and lab.get("substances"):
        rows = _composition(rec["components"])
    else:
        rows = []
    own = owner == 0 and not lab.get("ocr_no_unsure") and bool(doc["number"]) and bool(lab.get("substances"))
    foreign = _foreign_card(ctx, card)
    allow_card = manual and bool(_text(card.get("number"))) and not foreign
    lab_rows = _lab_rows(lab)
    source_rows = _composition(lab_rows)
    differences = _differences(card, doc)
    if manual and lab_rows and rows != source_rows:
        differences.append("компоненты или доли")
        if _key(card.get("number")) == _key(doc["number"]):
            allow_card = False
    if manual and foreign:
        differences.append("протокол другого заказчика")
    if review:
        chosen = review.get("choice")
        original = review.get("card")
        valid = isinstance(original, dict) and review.get("document") == doc and (
            review.get("rows") == source_rows and review.get("manual_rows") == rows)
        if valid and ((chosen == "card" and allow_card) or (chosen == "lab" and own and not manual)):
            return card, {**review, "reason": "", "allow_card": allow_card,
                          "allow_lab": own, "rows": source_rows}, ""
        differences.append("данные изменились после выбора")
        if chosen == "lab" and not manual and isinstance(original, dict):


            card = dict(original)
            if review.get("manual_components"):
                rows = _composition(review["manual_components"])
    if not differences:
        if not own:
            return (card if manual else doc), {}, ""
        merged = dict(card)
        for k, value in doc.items():
            if value and (not merged.get(k) or k in ("method_doc", "source", "pages")):
                merged[k] = value
        return merged, {}, ""
    if ("номер" in differences and own and not manual and foreign
            and rec.get("composition_source") == "protocol" and not review):
        return doc, {}, ("Обнаружен сохранённый протокол другого заказчика. "
                         f"Для печати выбран № {doc['number']} по документу {doc['source']}.")
    if foreign and not manual:
        differences.append("протокол другого заказчика")
    reason = ("Различаются реквизиты протокола (" + ", ".join(differences) + "). "
              "Карточка — " + describe(card) + ". Документ — " + describe(doc) +
              ". Сверьте основание в настройках паспортов.")
    undo = bool(review)
    original_components = rec.get("components") if manual else review.get("manual_components")
    review = {"card": card, "document": doc, "choice": "", "reason": reason, "undo": undo,
              "rows": source_rows, "manual_rows": rows,
              "allow_card": allow_card, "allow_lab": own}
    if undo and previous.get("original_fields") is not None and not manual:
        review["original_fields"] = previous["original_fields"]
    if original_components:
        review["manual_components"] = deepcopy(original_components)
    return (card if manual and card and not foreign else doc), review, ""


def decide(ctx, changes: dict) -> tuple[list[str], list[str]]:
    """Явное решение специалиста. Сохраняем обе версии и даём отменить выбор."""
    from . import waste_passport as wp

    if not isinstance(changes, dict):
        return ["Укажите решение по каждому коду ФККО."], []
    targets = {norm_fkko(w.fkko_code): w for w, _, skip in wp.passport_targets(ctx) if not skip}
    details = ctx.extra.get("waste_details") or {}
    pending = []
    for key, choice in changes.items():
        code = norm_fkko(key)
        w = targets.get(code)
        review = wp._details(ctx, w).get("_protocol_review") if w else None
        if not review or choice not in ("lab", "card", "") or (choice and not review["allow_" + choice]):
            return [f"Проверьте основание для {code} заново. Выбор недоступен."], []
        keys = [k for k, v in details.items() if isinstance(v, dict) and norm_fkko(k) == code]
        if len(keys) != 1 or any(p[0] == code for p in pending):
            return [f"Для {code} нужна одна карточка. Проверьте повторяющиеся коды ФККО."], []
        selected = review["document" if choice == "lab" else "card"]
        lab = wp.lab_result_for(ctx, w, kinds=wp._COMP_KINDS)
        components = None
        if choice == "lab":
            components, _ = R.normalize_components(_lab_rows(lab), rescale=False)
            if not components:
                return [f"В документе для {code} нет читаемого состава."], []
        pending.append((code, choice, review, selected, components))
    for code, choice, review, selected, components in pending:
        for key, rec in details.items():
            if norm_fkko(key) != code or not isinstance(rec, dict):
                continue
            fields = ("composition_source", "components", "composition_note", "protocol")
            saved = review.get("original_fields")
            if saved is None:
                saved = {k: deepcopy(rec[k]) for k in fields if k in rec}
            rec["protocol"] = dict(selected)
            original = review.get("manual_components")
            if choice == "lab":
                rec.update(composition_source="protocol", components=deepcopy(components))
                rec.pop("composition_note", None)
            elif original:
                rec.update(composition_source="manual", components=deepcopy(original))
            if choice:
                rec["protocol_review"] = {
                    "choice": choice, "selected": dict(selected),
                    "card": review["card"], "document": review["document"], "rows": review["rows"],
                    "manual_rows": review["manual_rows"] if choice == "card" else [],
                    "manual_components": original, "original_fields": saved}
            else:
                rec.pop("protocol_review", None)
                if "original_fields" in review:
                    for k in fields:
                        if k in saved:
                            rec[k] = deepcopy(saved[k])
                        else:
                            rec.pop(k, None)
            rec.pop("passport_generated_at", None)
    return [], ["protocol_choice:" + p[0] for p in pending]
