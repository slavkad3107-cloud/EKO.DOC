"""Адрес места образования для паспорта и справки. Сравнение старой карточки с площадкой."""
from __future__ import annotations

from ecodoc.core import waste_refdata as ref
from ecodoc.core.waste_agg import norm_fkko
from .component_evidence import _signature, _site_id

KEY = "waste_place_choices"


def text(value):
    if isinstance(value, (list, tuple)):
        return "; ".join(str(item).strip() for item in value if str(item or "").strip())
    return str(value or "").strip()


def inspect(ctx, code, stored):
    """Точное совпадение не даёт оснований переписывать исходную карточку."""
    card = text(stored)
    if not card or isinstance(stored, (list, tuple)):
        return None
    current = ref.site_address_for(ctx)
    org_address = text(ctx.organization.address)
    if not current or current == card or ref.site_address_source(ctx) == "org" or card == org_address:
        return None
    if not ref._has_number(card) or card in current:
        return None
    site = getattr(ctx, "_loaded_site_dir", None)
    signature = _signature([code, card, current, ctx.organization.inn, ctx.extra.get("site_name"),
                            _site_id(site) if site else ""])
    saved = ctx.extra.get(KEY)
    entry = saved.get(code) if isinstance(saved, dict) else None
    choice = ""
    if isinstance(entry, dict) and entry.get("signature") == signature and entry.get("choice") in ("site", "card"):
        choice = entry["choice"]
    return dict(fkko=code, card=card, current=current, signature=signature, choice=choice,
                reason="" if choice else "Адрес в карточке отхода отличается от площадки. "
                "Выберите место образования в настройках паспортов.")


def decide(ctx, requests):
    from .waste_passport import _details, passport_targets
    if not isinstance(requests, dict) or not requests:
        return ["Укажите адрес места образования."], []
    saved = dict(ctx.extra.get(KEY) or {})
    for code, req in requests.items():
        matches = [w for w, _, skip in passport_targets(ctx) if not skip and norm_fkko(w.fkko_code) == code]
        check = _details(ctx, matches[0]).get("_place_review") if len(matches) == 1 else None
        if not check or not isinstance(req, dict) or check["signature"] != req.get("signature"):
            return ["Адрес или карточка изменились. Перечитайте площадку и повторите сверку."], []
        choice = req.get("choice")
        if choice in ("site", "card"):
            saved[code] = {"choice": choice, "signature": check["signature"]}
        elif choice == "":
            saved.pop(code, None)
        else:
            return ["Выберите площадку либо адрес из карточки отхода."], []
    if saved:
        ctx.extra[KEY] = saved
    else:
        ctx.extra.pop(KEY, None)
    return [], ["waste_place:" + code for code in requests]
