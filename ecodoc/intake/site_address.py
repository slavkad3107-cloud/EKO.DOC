"""Предложить адрес именно выбранной площадки, отдельно от реквизитов организации."""
import re

from ecodoc.core.waste_refdata import SITE_ADDRESS_KEY as KEY, _looks_like_address

_OWNER = re.compile(r"\bИНН(?:[^\d\n]{0,42})(\d{10}(?:\d{2})?)\b", re.I)
_ADDITIONAL = re.compile(r"^(?:наименование\s+)?(?:объекта?|площадк[аи])\s*(?:№|N\b|\d)", re.I | re.M)
_NAME = re.compile(r"^(?:наименование\s+)?(?:объекта?|площадк[аи])(?:\s+(?:НВОС|строительства))?[ \t]*[:\t][ \t]*([^\n\t]+)", re.I | re.M)
_PLACE = re.compile(r"^(?:фактический\s+)?адрес\s+(?:объекта|площадки)(?:\s+НВОС)?[ \t]*[:\t][ \t]*([^\n\t]+)", re.I | re.M)


def _same_format(value):
    return " ".join(str(value or "").casefold().split()).replace("ё", "е")


def collect(ctx, docs, sink):
    """Требовать на одном листе ИНН владельца и однозначное наименование объекта."""
    inn = str(ctx.organization.inn or "").strip()
    site = _same_format(ctx.extra.get("site_name"))
    if not site or not re.fullmatch(r"\d{10}(?:\d{2})?", inn):
        return
    for doc in docs:
        for page, block in enumerate(doc.pages or [], 1):
            text = "\n".join(line.strip() for line in (block or "").splitlines())
            if _ADDITIONAL.search(text) or set(_OWNER.findall(text)) != {inn}:
                continue
            if {_same_format(n) for n in _NAME.findall(text)} != {site}:
                continue
            for match in _PLACE.finditer(text):
                value = match[1].strip()
                if not _looks_like_address(value) or len(value) > 400:
                    continue
                sink.add(KEY, value, label="Адрес площадки", file=doc.path.name, page=page,
                         exact=True, quote=match[0], method="regex")
                ctx.provenance.setdefault("_pages", {}).setdefault(doc.path.name, {})[KEY] = {
                    "page": page, "exact": True}
