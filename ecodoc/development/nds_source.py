"""Водные выпуски и арифметическая сверка формулы 2 по п. 21 Методики № 1118.

Программа не определяет допустимую концентрацию по условиям в створе. Она
должна быть обоснована специалистом для конкретного выпуска в водоток.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import localcontext
import re

from ecodoc.core import num
from ecodoc.development.nvos_application import receiver_kind
from ecodoc.reports.tp2_water.values import number


CARD_HEADER = ["№ выпуска", "Приёмник сточных вод", "Категория качества", "Объём, тыс. м³/год"]
SHEET_HEADER = ["Выпуск", "Водоток", "Вещество", "qмакс, м³/ч", "Сндс, г/м³", "Основание"]


def _text(v):
    return "" if v is None or isinstance(v, bool) else str(v).strip()


def _key(v):
    return " ".join(_text(v).casefold().replace("ё", "е").split())


def _head(v):
    return _key(v).replace("³", "3").replace(" ", "").replace("cндс", "сндс")


def _water(ctx):
    water = (ctx.extra or {}).get("water")
    return water if isinstance(water, dict) else {}


def card(ctx):
    """Пустая ячейка не равна нулю. Номер из карточки сохраняет ведущие нули."""
    rows, issues = [], []
    source = _water(ctx).get("discharge") or []
    if not isinstance(source, list):
        return [], ["Проверьте записи таблицы «Водоотведение»"]
    for i, row in enumerate(source, 1):
        where = f"Водоотведение, строка {i}"
        if not isinstance(row, dict):
            issues.append(where + " — повреждена запись выпуска")
            continue
        receiver = _text(row.get("receiver")) or _text(row.get("name"))
        code = _text(row.get("number"))
        quality = _text(row.get("quality"))
        volume = row.get("volume")
        if not (receiver or code or quality or row.get("pollutants") or volume not in (None, "")):
            continue
        if not code:
            issues.append(where + " — не указан номер выпуска")
        if not receiver:
            issues.append(where + " — не указан приёмник")
        if number(volume) is None:
            issues.append(where + " — проверьте годовой объём, тыс. м³")
            volume = ""
        rows.append([code, receiver, quality, _text(volume)])
    return rows, issues


def _reject_receiver(receiver):


    name = _key(receiver)
    flowing = re.search(
        r"\bр\.\s*\w|\b(?:река|реки|реку|речк\w*|ручей|ручья|водоток\w*|канал|протока)\b",
        name)
    excluded = re.search(
        r"\b(?:озер\w*|водохран\w*|пруд\w*|море|моря|залив\w*|болот\w*|канализац\w*|"
        r"коллектор\w*|подземн\w*|водоносн\w*|рельеф\w*|бухт\w*)\b", name)
    return not flowing or bool(excluded) or receiver_kind(receiver) == "sewer"


def _card_match(row, existing, direct):
    code, name = row[:2]
    if not code or code in ("—", "-") or not name or _reject_receiver(name):
        return "нужны номер выпуска и водоток"
    found = [r for r in existing if _key(r[0]) == _key(code)]
    if not found:
        return "номер выпуска не найден в карточке"
    if len(found) != 1:
        return "несколько записей с одним номером выпуска"
    receiver = found[0][1]
    if _key(receiver) != _key(name):
        return "приёмник не совпадает с карточкой"
    if direct is False or receiver_kind(receiver, direct) != "body" or _reject_receiver(receiver):
        return "сверьте прямой сброс именно в водоток"
    return ""


def _data_sets(src):
    if not src:
        return []
    sets = list(src.nds_inputs)
    for part in ("sources", "dispersion"):
        rows = getattr(src, part + "_table")
        if rows:
            sets.append(("Загруженная таблица", getattr(src, part + "_header"), rows))
    return sets


def _is_water_table(header):
    """Прежняя четырёхколоночная таблица выпусков, в том числе из окна 0.72."""
    if len(header) != 4:
        return False
    a, b, c, d = map(_head, header)
    return (a in {"№", "выпуск", "№выпуска", "номервыпуска"} and b.startswith("приемник")
            and c.startswith("категория") and d in {"объем,тыс.м3/год", "объем,тысм3/год"})


def prepare(ctx, src):
    """Единые таблицы и замечания для окна и для Word. Не меняет карточку."""
    card_rows, issues = card(ctx)
    source_rows = list(card_rows)
    direct = _water(ctx).get("discharge_to_water_bodies")
    proposals = []
    matches = Counter()
    flows = defaultdict(set)
    for sheet, header, rows in _data_sets(src):
        if _is_water_table(header):
            if rows == card_rows:
                continue
            for i, r in enumerate(rows, 2):
                if all(x in (None, "") for x in r):
                    continue
                if len(r) != 4 or not _text(r[0]) or not _text(r[1]) or number(r[3]) is None:
                    issues.append(f"{sheet}, строка {i} — проверьте номер, приёмник и объём выпуска в тыс. м³/год")
                    continue
                row = [_text(col) for col in r]
                if row in source_rows:
                    continue
                if any(_key(row[0]) == _key(o[0]) for o in source_rows):
                    issues.append(f"{sheet}, строка {i} — выпуск с этим номером уже есть, сверьте значения")
                    continue
                source_rows.append(row)
            continue
        if list(map(_head, header)) != list(map(_head, SHEET_HEADER)):
            issues.append(f"{sheet} — пропущен лист с другими графами. "
                          "Заголовки расчёта для водотока — " + " | ".join(SHEET_HEADER))
            continue
        for i, raw in enumerate(rows, 2):
            if all(x in (None, "") for x in raw):
                continue
            where = f"{sheet}, строка {i}"
            if len(raw) != 6:
                issues.append(where + " — требуется шесть граф")
                continue
            row = list(map(_text, raw))
            code, receiver, pollutant, _, _, basis = row
            q, c = number(raw[3]), number(raw[4])
            error = _card_match(row, card_rows, direct)
            if error:
                issues.append(where + " — " + error)
                continue
            key = (_key(code), _key(pollutant))
            matches[key] += 1
            if q is not None and q > 0:
                flows[key[0]].add(q)
            if pollutant in ("", "-", "—") or basis in ("", "-", "—", "0"):
                issues.append(where + " — нужны вещество и основание допустимой концентрации")
            elif q is None or q <= 0 or c is None:
                issues.append(where + " — нужен положительный максимальный часовой расход и "
                              "неотрицательная допустимая концентрация")
            else:
                proposals.append((where, key, code, receiver, pollutant, q, c, basis))
    results = []
    for where, key, code, receiver, pollutant, q, c, basis in proposals:
        if matches[key] > 1:
            issues.append(where + " — повтор вещества в одном выпуске, уточните запись")
            continue
        if len(flows[key[0]]) > 1:
            issues.append(where + " — разные максимальные расходы одного выпуска")
            continue
        with localcontext() as context:
            context.prec = max(28, len(q.as_tuple().digits) + len(c.as_tuple().digits))
            mass = q * c
        formula = f"{num.doc(q)} × {num.doc(c)} = {num.doc(mass)} г/ч"
        results.append([f"{code} · {receiver}", pollutant, formula, basis + "\n" + where])
    if not source_rows:
        issues.append("нет таблицы источников")
    if not results:
        issues.append("нет результатов расчёта/обоснования")
    else:
        issues.append("Сверьте основание допустимой концентрации, максимальный расход, "
                      "условия в контрольном створе и полноту перечня веществ каждого выпуска")
    return source_rows, results, issues


def describe(ctx, rows):
    """Сеть водоотведения не подтверждает самостоятельный сброс в водоток."""
    direct = _water(ctx).get("discharge_to_water_bodies")
    notes = []
    for code, receiver, *_ in rows:
        kind = receiver_kind(receiver, direct)
        if kind == "sewer":
            notes.append(f"{code or 'Без номера'} · {receiver} — отведение в сеть. "
                         "Расчёт для выпуска в водоток не выполнялся.")
        elif not kind:
            notes.append(f"{code or 'Без номера'} · {receiver or 'нет приёмника'} — "
                         "уточните тип приёмника.")
    return notes
