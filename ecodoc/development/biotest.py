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


def evidence_gap(bio: dict) -> str:
    """Пп. 14, 17 и прил. 5 приказа № 158. Неизвестное требует сверки."""
    reasons = []
    outcome = verdict(bio)
    if not outcome:
        reasons.append("результат биотестирования в протоколе не распознан")
    elif outcome == "bad":
        reasons.append("выявлено токсическое действие")
    try:
        dilution = Decimal(str(bio.get("safe_dilution") or "").replace(",", "."))
    except InvalidOperation:
        dilution = None
    if dilution is None or not dilution.is_finite() or dilution != 1:
        reasons.append("для V класса нужна подтверждённая кратность разведения 1")
    groups = {_group(org) for org in organisms(bio)
              if not re.search(r"\b(?:не|нет|без)\b|отсутств|исключ[её]н", org, re.I)} - {""}
    if len(groups) < 2:
        reasons.append("нужны результаты по тест-объектам из двух разных систематических групп")
    value = bio.get("hazard_class")
    if value is not None and str(value).strip().upper() not in ("", "5", "V"):
        reasons.append("в протоколе указан иной класс опасности")
    conclusion = " ".join(str(bio.get("conclusion") or "").lower().split()).rstrip(".")
    # Свободный текст не разрешает подтверждение по умолчанию. В частности,
    # порядок слов «класс опасности IV» противоположен записи «IV класс».
    if conclusion and not (verdict({"result": conclusion}) == "ok" or re.fullmatch(
            r"(?:(?:отход\s+)?(?:отнес[её]н\s+к\s+|имеет\s+))?(?:v|5)(?:-?[йы])?\s+"
            r"класс(?:у|а)?(?:\s+опасности)?(?:\s+подтвержд[её]н)?"
            r"|(?:подтвержд[её]н\s+)?класс\s+опасности\s*[-–—:]?\s*(?:v|5)", conclusion)):
        reasons.append("заключение требует сверки с результатами биотеста")
    return "; ".join(reasons)
