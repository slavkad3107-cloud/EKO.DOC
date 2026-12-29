"""Границы табличных расчётов в кэше DOCX. Блоки текста не совпадают со страницами."""
from __future__ import annotations

from decimal import Decimal
import re


def _header(line: str, units: bool) -> bool:
    cells = [s.lower().strip() for s in line.split("\t")]
    if (len(cells) != 5 or "наименован" not in cells[1]
            or "источник информации" not in cells[4]):
        return False
    if units:
        return cells[2] == "%" and re.sub(r"\s+", "", cells[3]) == "мг/кг"
    return all("содержание" in s for s in cells[2:4])


def _measurement(line: str) -> bool:
    return "\t" in line and "результат измерени" in line.lower()


def _end(lines, start):
    for i in range(start, len(lines)):
        if re.fullmatch(r"итого\s*:?", lines[i].split("\t")[0].strip(), re.I):
            return i
        if _measurement(lines[i]) or _header(lines[i], False):
            break
    return None


def _decimal(value):
    text = value.strip().replace(",", ".")
    if len(text) <= 24 and re.fullmatch(r"\d+(?:\.\d+)?", text):
        return Decimal(text)
    return None


def _verified(lines, begin, end, split, previous):
    """Каждая строка ссылается на один полный номер. Единицы и сумма независимы."""
    from . import protocol_tables as pt

    prefix = "\n".join(lines[:begin])
    parent, issue = pt._protocol_no(prefix)
    if split and not parent:
        return None
    if previous:

        prior_no, prior_date = pt._protocol_no(previous)
        if (parent and prior_no != parent) or (prior_date and issue and prior_date != issue):
            return None
        parent, issue = prior_no, prior_date or issue
    if parent and any(no and no != parent for no, _ in map(pt._protocol_no, lines[:begin])):
        return None
    rows = [s.split("\t") for s in lines[begin:end + 1]]
    if len(rows) < 3 or len(rows[-1]) < 3:
        return None
    total = Decimal(0)
    for n, cells in enumerate(rows[1:-1], 1):
        index = cells[0].strip()
        if len(cells) < 5 or (index != str(n) and not (previous and re.fullmatch(r"[а-яА-Я]", index))):
            return None
        origin = " ".join(cells[4:])
        if not re.match(r"\s*протокол\b", origin, re.I) or origin.count("№") != 1:
            return None
        no, date = pt._protocol_no(origin)
        if not no or not pt.is_lab_mask_no(no) or not no.endswith("-Отх"):
            return None
        if (parent and parent != no) or (issue and date and date != issue):
            return None
        parent, issue = no, issue or date
        percent, mg_kg = _decimal(cells[2]), _decimal(cells[3])
        if percent is None or percent * 10000 != mg_kg:
            return None
        total += percent
    if total > 100 or total != _decimal(rows[-1][2]):
        return None
    result, unit, hint, unnamed = pt.parse_table(rows)
    if (unnamed or len(result) != len(rows) - 2 or unit != "%"
            or any(Decimal(str(v["value"])) != _decimal(row[2])
                   for v, row in zip(result, rows[1:-1]))):
        return None

    starts = [i for i, line in enumerate(lines[:begin]) if _measurement(line)]
    if len(starts) > 1:
        return None
    if starts:
        measured, _, method, missing = pt.parse_table(
            [s.split("\t") for s in lines[starts[0]:begin - 1]])
        if missing or len(measured) != len(result):
            return None
        for obs, calc in zip(measured, result):
            if (obs.get("unit") not in ("%", "") or obs["name"] != calc["name"]
                    or obs["value"] != calc["value"]):
                return None
            if obs.get("mi"):
                calc["mi"] = obs["mi"]
        hint = method or hint
    return result, unit, hint, unnamed


def _tail_table(text):
    """Только одно измерение с собственной шапкой. Без номера не дописывать к соседу."""
    from . import protocol_tables as pt

    if not pt._protocol_no(text)[0]:
        return None
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if _measurement(line)]
    if len(starts) != 1 or any(_header(line, False) for line in lines):
        return None
    rows = []
    for line in lines[starts[0]:]:
        if "\t" not in line:
            break
        rows.append(line.split("\t"))
    result = pt.parse_table(rows)
    return result if result[0] and not result[3] else None


def split_tables(pages: list[str]):
    """Сохранить номера блоков. Продолжение до «Итого» не принадлежит следующей шапке."""
    from . import protocol_tables as pt

    blocks = [(page or "").split("\n") for page in pages]
    verified = {}
    tails = {}
    for index, lines in enumerate(blocks):
        if not lines or not any("\t" in line for line in lines):
            continue
        split = False
        previous = ""
        if _header(lines[-1], False) and index + 1 < len(blocks):
            following = blocks[index + 1]
            if not following:
                continue
            end = _end(following, 1)
            if not _header(following[0], True) or end is None:


                boundary = next((i for i, s in enumerate(following) if _measurement(s)), None)
                if boundary:
                    owner = pt._protocol_no("\n".join(lines))[0]
                    other = pt._protocol_no("\n".join(following[boundary:]))[0]
                    if owner and other and owner != other and any(
                            pt._protocol_no(s)[0] == owner for s in following[:boundary]):
                        blocks[index + 1] = following[boundary:]
                continue
            begin = len(lines)
            joined = lines + following[:end + 1]
            end += begin
            split = True
        else:
            heads = [i for i in range(1, len(lines))
                     if _header(lines[i], True) and _header(lines[i - 1], False)]
            if len(heads) != 1:
                continue
            joined, begin = lines, heads[0]
            end = _end(lines, begin + 1)
            if end is None:
                continue
            if not any(_measurement(s) for s in lines[:begin]):


                previous = pages[index - 1] if index else ""
                if (not previous or not pt._protocol_no(previous)[0] or end + 1 >= len(lines)
                        or not re.match(r"регистрационн\w+\s+номер\b", lines[end + 1], re.I)):
                    continue
            elif any(s.strip() for s in lines[end + 1:]) and not _measurement(lines[end + 1]):
                continue
        values = _verified(joined, begin, end, split, previous)
        if split:


            if values or any(_measurement(s) for s in following[end - begin + 1:]):
                blocks[index + 1] = following[end - begin + 1:]
        if values:
            verified[index + 1] = values, split
            if not split and any(s.strip() for s in lines[end + 1:]):


                tail = "\n".join(lines[end + 1:])
                tails[index + 1] = tail, _tail_table(tail)
            blocks[index] = joined[:end + 1]
    return ["\n".join(lines) for lines in blocks], verified, tails
