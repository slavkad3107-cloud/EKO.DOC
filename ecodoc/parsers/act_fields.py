"""Чтение явно размеченных граф акта и дат периода оказания услуг."""
from __future__ import annotations

import calendar
from datetime import datetime
from decimal import Decimal
import re


_RANGE = re.compile(
    r"\b(?:за\s+период|(?:отч[её]тный\s+)?период\s*:)\s*:?\s*(?:с\s+)?"
    r"(\d{1,2}\.\d{2}\.\d{4})\s*(?:по|до|[-–—])\s*(\d{1,2}\.\d{2}\.\d{4})\b", re.I)


def service_period(text: str, month_names) -> str | None:
    """None — нет диапазона. Пустая строка — он есть, но не сводится к одному периоду."""
    match = _RANGE.search(text)
    if not match:
        return None
    try:
        start, end = [datetime.strptime(s, "%d.%m.%Y").date() for s in match.groups()]
    except ValueError:
        return ""
    if end < start or end.year != start.year:
        return ""
    if start == end:
        return start.strftime("%d.%m.%Y")
    if start.month == end.month:
        return f"{month_names[start.month]} {end.year}"
    if start.day != 1 or end.day != calendar.monthrange(end.year, end.month)[1]:
        return ""
    if end.month - start.month == 2 and end.month % 3 == 0:
        return f"{end.month // 3} квартал {end.year}"
    if end.month - start.month == 5 and end.month in (6, 12):
        return f"{end.month // 6} полугодие {end.year}"
    if (start.month, end.month) == (1, 12):
        return f"{end.year} год"
    return ""


_T = r"(?:т\.?|тонн(?:а|ы|ах)?|t)"
_VOLUME = r"(?:м\s*[³3]|куб\.?\s*м\.?)"
_WEIGHT = rf"(?:{_T}|кг\.?|kg)"
_VALUE = re.compile(r"([-–−+]?(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[,.]\d+)?)"
                    rf"\s*({_WEIGHT}|{_VOLUME})?", re.I)
_FIELD = r"(?:масс[аы]|вес|объ[её]м)"
_LABEL = re.compile(rf"^({_FIELD})(?:\s+нетто)?(?:\s+отход(?:а|ов))?"
                    r"(?:\s*[:=–—]\s*|\s+(?=[+\d−–-]))(.+)$", re.I)
_SPLIT = re.compile(rf"[.;,]?\s+(?={_FIELD}\b)", re.I)


def _unit(text):
    if re.fullmatch(_T, text, re.I):
        return "t"
    if re.fullmatch(_VOLUME, text, re.I):
        return "v"
    if re.fullmatch(r"кг\.?|kg", text, re.I):
        return "kg"
    return ""


def _value(cell, unit):
    m = _VALUE.fullmatch(cell.strip())
    if not m or (m[2] and _unit(m[2]) != unit):
        return ""
    value = "".join(m[1].split()).replace(",", ".").replace("−", "-").replace("–", "-")
    if unit == "kg":
        return format(Decimal(value) / 1000, "f")
    return value


def _field(title):
    t = " ".join(title.casefold().split())
    if "фкко" in t:
        return "code"
    if t.startswith(("наименование", "вид отход", "название")):
        return "name"
    unit = re.fullmatch(
        rf"(?:масса|вес|объ[её]м|количество|кол[-. ]*во)(?:\s+нетто)?(?:\s+отход(?:а|ов))?"
        rf"\s*[,(/]?\s*(?:в\s+)?({_WEIGHT}|{_VOLUME})\s*\)?", t)
    if unit:
        k = _unit(unit[1])
        if (t.startswith(("масса", "вес")) and k == "v") or (t.startswith("об") and k != "v"):
            return "unsupported"
        return k
    if re.match(r"^(?:масса|вес|объ[её]м)\b.+", t):
        return "unsupported"
    return ""


def columns(line):
    """Табуляция сохраняет границы граф в DOCX, в том числе пустых."""
    if "\t" not in line or "фкко" not in line.lower():
        return None
    fields = [_field(c) for c in line.split("\t")]
    return fields if "code" in fields and set(fields).intersection(("t", "kg", "v", "unsupported")) else None


def read_row(fields, line, code):
    """При известной шапке не угадывать массу по последнему числу строки."""
    if not fields:
        return None
    values = line.split("\t")
    if (len(values) != len(fields) or fields.count("code") != 1
            or re.sub(r"\D", "", values[fields.index("code")]) != code):
        return {"mass_t": "", "_reject": "Графы не совпадают с шапкой акта. Проверьте массу."}
    pairs = list(zip(fields, values))
    masses = [_value(v, k) for k, v in pairs if k in ("t", "kg")]
    volumes = [_value(v, k) for k, v in pairs if k == "v"]
    name = next((v.strip() for k, v in pairs if k == "name"), "")
    result = {"waste_name": name, "mass_t": ""}
    if len(masses) == 1 and masses[0]:
        result["mass_t"] = masses[0]
    else:
        result["_reject"] = "Нет однозначной массы по графе акта. Проверьте число и единицу."
    if len(volumes) == 1 and volumes[0] and not volumes[0].startswith("-"):
        result["volume_m3"] = volumes[0]
    if ("unsupported" in fields or (volumes and "volume_m3" not in result
                                    and any(v.strip() for k, v in pairs if k == "v"))):
        result["_doubts"] = ["Проверьте величины в графах акта и единицы измерения."]
    return result


def labeled_values(lines, i):
    """Поля под кодом в справке. Ограничиваем поиск соседними явными подписями."""
    values = {}
    last = i
    for j in range(i + 1, min(i + 6, len(lines))):
        if not lines[j]:
            continue
        labels = [_LABEL.fullmatch(s) for s in _SPLIT.split(lines[j].strip())]
        if not any(labels):
            break
        last = j
        for label in labels:
            if not label:
                continue
            key = "volume_m3" if label[1].lower().startswith("об") else "mass_t"
            cell = label[2].rstrip(".; ")
            m = _VALUE.fullmatch(cell)
            unit = _unit(m[2]) if m and m[2] else ""
            allowed = ("v",) if key == "volume_m3" else ("t", "kg")
            value = _value(cell, unit) if unit in allowed else ""
            if key == "volume_m3" and value.startswith("-"):
                value = ""
            if key in values and values[key] != value:
                value = ""
            values[key] = value
    if not values:
        return None, i
    if not values.get("mass_t"):
        values["mass_t"] = ""
        values["_reject"] = "Проверьте массу и единицы в справке."
    if "volume_m3" in values and not values["volume_m3"]:
        values["_doubts"] = ["Объём по подписи в справке не распознан."]
    return values, last
