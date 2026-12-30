"""Дополнительные чтения граф лабораторного протокола с одного скана."""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from decimal import Decimal
from difflib import SequenceMatcher



_CODE = re.compile(r"(?:\b[MМ]-\d+-\d{4}\b|\bПНД\s*Ф\s*[\d.:]+-\d{2}\b)", re.I)
_ED = re.compile(r"из[дл]\.?\s*(?:\S\s+)?((?:19|20)\d{2})\s*г", re.I)
_ROW = re.compile(r"^(.*?)%\s*\|?\s*(\d+(?:[,.]\d+)?)\s*(?:[+=±]|\s)(.*)$")
_LAB = re.compile(r"лабораторн\w*.*?(\d{1,2}\s+[а-яё]+\s+\d{4})\s*г?\.?\s*"
                  r"(?:деятельнос\w*\s*[:;.-]?\s*\d?\s*)?окончание\s+(\d{1,2}\s+[а-яё]+\s+\d{4})", re.I)


def _code(text):
    matches = list(_CODE.finditer(text))
    if len(matches) != 1:
        return ""
    m = matches[0]
    code = re.sub(r"^ПНД\s*Ф\s*", "ПНД Ф ", m[0].upper().replace("M", "М"))
    tail = text[m.end():]
    if re.search(r"\(\s*из", tail, re.I):
        ed = _ED.search(tail)
        return code + f" (изд. {ed[1]} г.)" if ed else ""
    return code


def _short_method(entry):
    """Когда OCR не прочёл название, проверяем границы и три ячейки этой строки."""
    prefix, _, suffix = entry
    code = _code(suffix)
    return code if code.startswith("М-") and not re.search("[а-яё]", prefix, re.I) else ""


def _cells(img, data, pt, entries=()):
    """Связать графы названия, значения и МИ по горизонтальным линиям одной строки."""
    gray = img.convert("L")
    mask = gray.point(lambda v: 255 if v < pt._GRID_DARK else 0)
    lines = pt._h_lines(mask)
    lang = pt._tess_lang()
    found = {}


    points = ((int(data["top"][i]) + int(data["height"][i]) // 2, int(data["left"][i]))
              for i, word in enumerate(data.get("text", [])) if word == "%")
    for y, x in sorted(points):
        borders = pt._v_lines_in_row(mask, x, img.width, y - 18, y + 17)
        if len(borders) != 3:
            continue
        unit_end, left, right = borders
        if not (0 < unit_end - x < left - unit_end < right - left):
            continue
        ys = [pt._line_y(h, left, img.width) for h in lines]
        a = max((v for v in ys if v < y), default=y)
        b = min((v for v in ys if v > y), default=y)
        if not 22 <= b-a <= 170 or (a, b) in found:
            continue
        index = len(found)
        found[a, b] = ""
        short = _short_method(entries[index]) if index < len(entries) else ""
        if b-a < 65 and not short:
            continue

        codes = Counter()
        boxes = ((6, 1), (4, 1)) if short else ((6, 1), (4, .80), (0, .80), (0, .75), (0, .81))
        for inset, ratio in boxes:
            box = (left+inset, a+inset, left+int((right-left)*ratio)-inset, b-inset)
            candidate = _code(pt._tess(gray.crop(box), lang, config="--psm 6"))
            if (short and candidate == short) or (
                    not short and candidate.startswith("ПНД Ф ") and "(изд." in candidate):
                codes[candidate] += 1
        repeated = [code for code, count in codes.items() if count >= 2]
        if len(repeated) == 1:
            cell = {"code": repeated[0]}


            prior = pt._v_lines_in_row(mask, 0, x, y - 18, y + 17)
            if len(prior) == 3:
                def reread(x1, x2):
                    if x2 - x1 <= 16:
                        return ""
                    ys_local = [pt._line_y(h, x1, img.width) for h in lines]
                    top = max((v for v in ys_local if v < y), default=y)
                    bottom = min((v for v in ys_local if v > y), default=y)
                    if bottom - top < 18:
                        return ""
                    inset = 6 if short else 5
                    part = gray.crop((x1+inset, top+inset, x2-inset, bottom-inset))
                    if short:
                        part = pt._trim_dark_borders(part)
                    return pt._tess(part, lang, config="--psm 6").strip()
                title = reread(prior[-2], prior[-1])
                value = re.match(r"^(\d{1,3}[.,]\d+)\s*(?:±|\+|=)", reread(unit_end, left))
                if title and value:
                    cell.update(name=title, raw=value[1])


            if short and (not cell.get("raw") or Decimal(cell["raw"].replace(",", ".")) !=
                          Decimal(entries[index][1].replace(",", "."))):
                continue
            found[a, b] = cell
    return [found[key] for key in sorted(found)]


def _dates(rows, img, data, pt):
    start, end = pt._work_dates("\n".join(rows))
    if not start and end:

        pair = _LAB.search(" ".join(rows))
        if pair and pt._norm_date(pair[2]) == end:
            start = pt._norm_date(pair[1])
    if start and not end and data:
        for i, t in enumerate(data["text"]):
            if not re.fullmatch(r"окон?чание|оковчание", t, re.I):
                continue

            for j in range(i+1, min(i+6, len(data["text"]))):
                if not re.fullmatch(r"(?:19|20)\d{2}", data["text"][j]):
                    continue
                x, y, w, h = [int(data[k][j]) for k in ("left", "top", "width", "height")]
                if h < 8 or abs(y-int(data["top"][i])) > h:
                    continue
                part = img.crop((x-16*h, y-h//2, x+w+3*h, y+h+h//2)).convert("L")
                line = pt._tess(part, pt._tess_lang(), config="--psm 7")
                m = re.search(r"окончание\s+(\d{1,2})\s+(\w+)\s+(\d{4})", line, re.I)
                if (m and m[2].lower() in pt._MONTHS_FULL and m[3] == data["text"][j]
                        and m[1] in data["text"][i+1:j]):
                    end = pt._norm_date(f"{m[1]} {m[2]} {m[3]}")
    return start, end


def evidence(img, data, rows, page_text):
    from . import protocol_tables as pt

    if not rows:
        return None
    own = "\n".join(rows)
    no, date = pt._protocol_no(own)
    if (not pt.is_lab_mask_no(no) or pt._BIO_HEAD.search(own)
            or not re.search(r"лабораторн|окончание|начало", own, re.I)
            or re.search(r"результат.{0,6}расч[её]та|источник информации", own, re.I)):
        return None
    start, end = _dates(rows, img, data, pt)
    entries = [m.groups() for line in rows if (m := _ROW.match(line))]
    extra = []
    if len(entries) > 1 and (re.search(r"массов|пнд", own, re.I) or any(map(_short_method, entries))):
        extra = _cells(img, data, pt, entries)
    return {"no": no, "date": date, "start": start, "end": end, "entries": entries,
            "cells": extra if len(extra) == len(entries) else [], "text": page_text}


def _key(name):
    return re.sub(r"[^а-яa-z0-9]", "", str(name).lower().replace("ё", "е"))


def _cell_title_matches(row, cell, ambiguous):
    title = _key(cell.get("name", ""))
    name = _key(row["name"])
    if title == name:
        return bool(name)


    if ambiguous or not cell.get("raw") or not name.startswith("массоваядоля"):
        return False
    suffix = name[len("массоваядоля"):]
    return len(suffix) >= 3 and bool(re.fullmatch(r"массовая[дл]о[лп]я" + re.escape(suffix), title))


def _matches(item, prefix, raw, index):
    name = _key(item["name"])
    token = _key(re.sub(r"^[^а-яa-z]+", "", prefix, flags=re.I))
    similar = bool(token and SequenceMatcher(None, token, name).ratio() >= .75)
    if not similar and re.match(rf"^\s*{index}\b", prefix):
        similar = bool(len(token) >= 8 and len(name) >= 8 and token[-8:] == name[-8:])
    if not similar and not re.match(rf"^\s*{index}\b", prefix):
        return False
    value = Decimal(str(item["value"]))
    if value == Decimal(raw.replace(",", ".")):

        return similar

    return (similar and raw.isdigit() and int(raw) > 100 and
            any(value * 10**k == int(raw) for k in (1, 2, 3)))


def _as_date(value):
    try:
        return datetime.strptime(value or "", "%d.%m.%Y")
    except (ValueError, TypeError):
        return None


def apply(rec, by_page):
    """Не изменять доли, даты акта или ручную правку, заполнять только пустые поля."""
    if not rec.get("ocr") or rec.get("ocr_no_unsure") or rec.get("incomplete"):
        return
    selected = {rec.get("page"), *(s.get("page") for s in rec.get("readings") or [])}
    candidates = [(page, ev) for page in selected if (ev := by_page.get(page))
                  and ev["no"] == rec.get("protocol_no")
                  and (not ev["date"] or not rec.get("date") or ev["date"] == rec["date"])]
    if len(candidates) != 1:
        return
    page, ev = candidates[0]
    start, end = _as_date(ev["start"]), _as_date(ev["end"])
    act, issue = _as_date(rec.get("sample_act_date")), _as_date(rec.get("date"))
    if (start and end and start <= end and (not act or act <= start) and (not issue or issue >= end)
            and (not rec.get("work_start") or rec["work_start"] == ev["start"])
            and (not rec.get("work_end") or rec["work_end"] == ev["end"])
            and not (rec.get("work_start") and rec.get("work_end"))):
        rec.update(work_start=ev["start"], work_end=ev["end"], work_dates_confirmed_page=page)
    rows = rec.get("substances") or []
    if (rec.get("source_review") or len(rows) < 2 or not ev["entries"]
            or len(ev["entries"]) != len(rows)):
        return
    alternates = [m.groups() for line in ev["text"].splitlines() if (m := _ROW.match(line))]
    for i, row in enumerate(rows):
        if (row.get("mi") or row.get("unit") != "%" or not row.get("name")
                or not isinstance(row.get("value"), (float, int))):
            continue
        codes = set()
        ambiguous = sum(s.get("value") == row["value"] for s in rows) > 1
        matched = False
        for entries in (ev["entries"], alternates):
            if len(entries) == len(rows):
                prefix, val, suffix = entries[i]
            else:
                found = [e for e in entries if re.match(rf"^\s*{i+1}\b", e[0])]
                if len(found) != 1:
                    continue
                prefix, val, suffix = found[0]
            if ambiguous and _key(re.sub(r"^\s*\d+[.\s|]*", "", prefix)) != _key(row["name"]):
                continue
            if _matches(row, prefix, val, i+1):
                matched = True
                codes.add(_code(suffix))
        cell = ev["cells"][i] if ev["cells"] else None
        if cell:
            same_title = _cell_title_matches(row, cell, ambiguous)
            if cell.get("raw") and same_title:
                if Decimal(cell["raw"].replace(",", ".")) != Decimal(str(row["value"])):
                    continue
                matched = True


            if same_title or (not ambiguous and not cell.get("name")):
                codes.add(cell["code"])
        if not matched:
            continue
        codes.discard("")
        if len(codes) == 1:
            row.update(mi=codes.pop(), mi_confirmed_page=page)
