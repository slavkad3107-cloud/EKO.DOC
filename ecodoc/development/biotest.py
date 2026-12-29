"""Проверка оснований для вывода о V классе в справке и расчёте."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation


def verdict(bio: dict) -> str:
    """Распознаём только явно выраженное действие. «Не определено» не подходит."""
    result = " ".join(str(bio.get("result") or "").lower().split()).rstrip(".")
    match = re.fullmatch(r"(?:(не|he) )?оказывает(?: (?:остр(?:ое|ого) )?"
                         r"токсическ(?:ое|ого) действи[ея])?", result)
    if not match:
        return ""
    return "ok" if match.group(1) else "bad"


def _group(organism: str) -> str:
    """Близкие виды не считаем двумя независимыми группами."""
    for group, pattern in (
            ("ракообразные", r"daphnia|дафни|artemia|артеми"),
            ("водоросли", r"chlorella|хлорелл|scenedesmus|сценедесм|водоросл"),
            ("инфузории", r"paramecium|tetrahymena|инфузори|парамеци|тетрахимен"),
            ("бактерии", r"vibrio|бактерии|бактерий|escherichia|photobacterium")):
        if re.search(pattern, organism, re.I):
            return group
    return ""


def organisms(bio: dict) -> list[str]:
    """Единый формат перечня для проверки и печати протокола."""
    raw = bio.get("test_organisms")
    if isinstance(raw, str):
        raw = re.split("[,;\n]", raw)
    if not isinstance(raw, (tuple, list)):
        return []
    return [s.strip() for s in raw if isinstance(s, str) and s.strip()]


def _decimal(value) -> Decimal | None:
    raw = str(value).strip().replace(",", ".")
    if not re.fullmatch(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", raw):
        return None
    try:
        n = Decimal(raw)
    except InvalidOperation:
        return None
    return n if n.is_finite() else None


def class_by_dilution(value) -> int | None:
    """Шкала Кр по приложению № 5. Одна кратность ещё не подтверждает класс."""
    kr = _decimal(value)
    if kr is None or kr < 1:
        return None
    if kr == 1:
        return 5
    if kr <= 100:
        return 4
    if kr <= 1000:
        return 3
    return 2 if kr <= 10_000 else 1


def evidence_gap(bio: dict) -> str:
    """Пп. 14, 17 и прил. 5 приказа № 158. Неизвестное требует сверки."""
    reasons = []
    outcome = verdict(bio)
    if not outcome:
        reasons.append("результат биотестирования в протоколе не распознан")
    elif outcome == "bad":
        reasons.append("выявлено токсическое действие")
    if class_by_dilution(bio.get("safe_dilution")) != 5:
        reasons.append("для V класса нужна подтверждённая кратность разведения 1")
    if "dry_residue_g_dm3" in bio:
        residue = _decimal(bio["dry_residue_g_dm3"])
        if residue is None:
            reasons.append("сверьте содержание сухого остатка водной вытяжки, г/дм³")
        elif residue > 6 and bio.get("salt_tolerant") is not True:
            reasons.append("сухой остаток более 6 г/дм³ — подтвердите солеустойчивость "
                           "тест-объектов двух разных групп")
    if "safe_dilutions" in bio:
        values = bio["safe_dilutions"]
        if not isinstance(values, dict) or set(values) != set(organisms(bio)):
            reasons.append("сверьте кратности разведения для каждого тест-объекта")
        elif any(class_by_dilution(value) != 5 for value in values.values()):
            reasons.append("по наиболее чувствительному тест-объекту V класс не подтверждён")
    groups = {_group(org) for org in organisms(bio)
              if not re.search(r"\b(?:не|нет|без)\b|отсутств|исключ[её]н", org, re.I)} - {""}
    if len(groups) < 2:
        reasons.append("нужны результаты по тест-объектам из двух разных систематических групп")
    value = bio.get("hazard_class")
    if value is not None and str(value).strip().upper() not in ("", "5", "V"):
        reasons.append("в протоколе указан иной класс опасности")
    conclusion = " ".join(str(bio.get("conclusion") or "").lower().split()).rstrip(".")


    if conclusion and not (verdict({"result": conclusion}) == "ok" or re.fullmatch(
            r"(?:(?:отход\s+)?(?:отнес[её]н\s+к\s+|имеет\s+))?(?:v|5)(?:-?[йы])?\s+"
            r"класс(?:у|а)?(?:\s+опасности)?(?:\s+подтвержд[её]н)?"
            r"|(?:подтвержд[её]н\s+)?класс\s+опасности\s*[-–—:]?\s*(?:v|5)", conclusion)):
        reasons.append("заключение требует сверки с результатами биотеста")
    return "; ".join(reasons)
