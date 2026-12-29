"""Проверка полей расчёта до распределения платы и построения сводок."""
from __future__ import annotations

import re
from copy import copy
from decimal import Decimal

from ecodoc.core.money import D


def number(value):
    """Отличаем действительно числовой ноль от пропуска, логического значения и NaN."""
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        x = D(value)
    except (ValueError, TypeError, ArithmeticError):
        return None
    return x if x.is_finite() else None


def rate(entry) -> Decimal:
    """Отсутствующую или некорректную ставку вызывающий код отмечает как пропуск."""
    value = number(entry.get("rate")) if isinstance(entry, dict) else None
    return value if value is not None and value > 0 else Decimal(0)


def source_line(item, fallback: str) -> str:
    """Ссылка берётся из той же записи, что и масса, до объединения по веществу."""
    def field(name):
        return str(getattr(item, name, "") or "").strip()

    ref = field("payment_source") or field("payment_file") or field("payment_doc") or field("source")
    page = field("payment_page")
    if page and ref:
        ref += f", лист {page}"
    obj = field("payment_object")
    point = field("payment_point")
    return " · ".join(t for t in (obj, ("№ " + point) if point else "", ref or fallback) if t)


_FIELDS = {
    "pollutants": {"mass_norm": "масса в пределах норматива", "mass_limit": "масса в пределах лимита",
                   "mass_over": "масса сверх норматива", "k_ot": "коэффициент территории",
                   "ss_background": "фон взвешенных веществ",
                   "ss_allowed_increase": "допустимое увеличение концентрации"},
    "wastes": {"placed_norm": "размещение в пределах лимита", "placed_over": "сверхлимитное размещение",
               "k_st": "стимулирующий коэффициент"},
}


def checked_context(ctx):
    """Не допускаем вычитания платы и расчёта с NaN в том числе в старой базе.

    Корректные поля остаются исходными. Исключения перечисляются в причинах
    черновика. Копируются только затронутые записи, исходный контекст не меняется.
    """
    notes = []
    safe = ctx
    year = ctx.period.year
    if year and not (isinstance(year, int) and not isinstance(year, bool) and year > 0):
        raw = str(year).strip()
        safe = copy(ctx)
        safe.period = copy(ctx.period)
        if len(raw) == 4 and raw.isdecimal() and int(raw):
            safe.period.year = int(raw)
        else:
            safe.period.year = 0
            notes.append(f"Проверьте отчётный год «{raw}». Укажите четыре цифры.")
    for collection, fields in _FIELDS.items():
        rows = getattr(ctx, collection)
        clean = None
        for i, row in enumerate(rows):
            edits = {}
            for key, label in fields.items():
                value = getattr(row, key, None)
                if value is None or value == "":
                    continue
                x = number(value)

                if x is not None and key != "k_ot":
                    if key == "k_st" or x >= 0:
                        continue
                    if collection == "pollutants" and getattr(row, "medium", "") == "air":
                        continue
                if key == "k_ot" and x in (1, 2):
                    continue
                reason = "значение исключено из предварительного расчёта"
                if key in ("k_ot", "k_st"):
                    reason = "для предварительного расчёта применён 1, проверьте основание"
                    edits[key] = Decimal(1)
                elif key.startswith("ss_"):
                    edits[key] = None
                else:
                    edits[key] = Decimal(0)
                tag = getattr(row, "code", "") or getattr(row, "fkko_code", "") or f"строка {i+1}"
                notes.append(f"{tag} {row.name} — {label} «{value}» некорректно, {reason}.")
            if edits:
                if clean is None:
                    clean = list(rows)
                clean[i] = copy(row)
                for key, value in edits.items():
                    setattr(clean[i], key, value)
        if clean is not None:
            if safe is ctx:
                safe = copy(ctx)
            setattr(safe, collection, clean)

    extra = ctx.extra or {}
    decl = extra.get("declaration") if isinstance(extra, dict) else None
    if isinstance(decl, dict):
        bad = [k for k in ("kbk", "oktmo") if decl.get(k) is not None
               and not isinstance(decl.get(k), dict)]
        if bad:
            if safe is ctx:
                safe = copy(ctx)
            safe.extra = {**extra, "declaration": {**decl, **{k: {} for k in bad}}}
            for k in bad:
                label = "КБК" if k == "kbk" else "ОКТМО"
                notes.append(f"{label} не распределён по видам платы. Проверьте подстановку в декларации.")
    return safe, notes


def requisite_errors(org, obj_oktmo, decl):
    """Формат указанных реквизитов. Принадлежность к субъекту проверяют отдельно."""
    from ecodoc.core.validators import inn_valid

    def digits(value, lengths):
        return len(value) in lengths and value.isascii() and value.isdecimal() and value.strip("0")

    issues = []
    inn = str(org.inn or "")
    if inn and (not digits(inn, (10, 12)) or not inn_valid(inn)):
        issues.append(("ИНН", "проверьте длину и контрольную сумму ИНН плательщика"))
    kpp = str(org.kpp or "")
    if kpp and (not re.fullmatch(r"[0-9]{4}[A-Z0-9]{2}[0-9]{3}", kpp) or not kpp.strip("0")):
        issues.append(("КПП", "КПП должен содержать 9 знаков, в позициях 5 и 6 допустимы также A–Z"))
    oktmo = {"плательщик": org.oktmo}
    if obj_oktmo != org.oktmo:
        oktmo["объект"] = obj_oktmo
    oktmo.update(decl.get("oktmo") or {})
    for place, val in oktmo.items():
        if val not in (None, "") and not digits(str(val), (8, 11)):
            issues.append(("ОКТМО", f"проверьте ОКТМО ({place}), нужны 8 или 11 цифр"))
    for kind, val in (decl.get("kbk") or {}).items():
        if val not in (None, "") and not digits(str(val).replace(" ", ""), (20,)):
            issues.append(("КБК", f"проверьте КБК ({kind}), нужны 20 цифр"))
    return issues
