"""Проверка контрагента (получателя отходов) по ИНН.

Открытого бесплатного API «ИНН → лицензия на отходы» нет: реестр лицензий
Росприроднадзора живёт в закрытом портале ГИС ТОР КНД. Поэтому проверяем
то, что доступно без ключей — статус юрлица через ЕГРЮЛ — и даём прямую
ссылку на реестр КНД для ручной проверки лицензии на обращение с отходами.
"""
from __future__ import annotations

from ecodoc.parsers.egrul import EgrulError, lookup

KND_REGISTRY = "https://knd.gov.ru/licenses-registry"
FOUND_STATUS = "найден в ЕГРЮЛ/ЕГРИП"


def termination_note(r: dict) -> str:
    """Оговорка о прекращении юрлица / ИП по ответу поиска ЕГРЮЛ (egrul.lookup):
    дата прекращения деятельности (поле e ответа ФНС) — «деятельность
    прекращена <дата> (ЕГРЮЛ)», дата признания регистрации недействительной
    (поле v) — «регистрация признана недействительной <дата> (ЕГРЮЛ)»; обе —
    через «; »; «» — дат в ответе нет. Отсутствие ключа (в том числе в кэше,
    записанном до того, как lookup стал отдавать эти поля) — не «действует»:
    оговорки нет, и ничего не утверждается. Общая строка для проверки
    контрагента и окна сверки с ЕГРЮЛ (gui/server.api_org_verify)."""
    if not isinstance(r, dict):
        return ""
    reg = "ЕГРИП" if len("".join(ch for ch in str(r.get("inn") or "") if ch.isdigit())) == 12 else "ЕГРЮЛ"
    out = []
    term = str(r.get("termination_date") or "").strip()
    if term:
        out.append(f"деятельность прекращена {term} ({reg})")
    inval = str(r.get("invalidation_date") or "").strip()
    if inval:
        out.append(f"регистрация признана недействительной {inval} ({reg})")
    return "; ".join(out)


def check(inn: str) -> dict:
    """Вернуть {'inn','name','ogrn','status','license_check_url','note',
    'termination_note'}.

    status — «найден в ЕГРЮЛ/ЕГРИП» или, если в ответе ФНС есть дата
    прекращения деятельности / признания регистрации недействительной, —
    оговорка termination_note («деятельность прекращена 01.03.2024 (ЕГРЮЛ)»):
    прочитанная дата не теряется молча (ревью ЗП-8). Она же — в начале note.
    Никогда не бросает: недоступность ЕГРЮЛ отражается в note.
    """
    out = {"inn": inn, "name": "", "ogrn": "", "status": "",
           "license_check_url": KND_REGISTRY, "note": "", "termination_note": ""}
    try:
        r = lookup(inn)
        out["name"] = r.get("short_name") or r.get("name", "")
        out["ogrn"] = r.get("ogrn", "")
        out["termination_note"] = termination_note(r)
        out["status"] = out["termination_note"] or FOUND_STATUS
        if out["termination_note"]:
            out["note"] = f"ЕГРЮЛ: {out['termination_note']} — проверьте контрагента."
    except EgrulError as e:
        out["note"] = f"ЕГРЮЛ: {e}"
    out["note"] = (out["note"] + " " if out["note"] else "") + (
        "Лицензию на обращение с отходами I–IV класса проверьте в реестре "
        "ГИС ТОР КНД по ИНН: " + KND_REGISTRY)
    return out


def render(inn: str) -> str:
    c = check(inn)
    lines = [f"── Контрагент ИНН {inn} ──"]
    if c["name"]:
        status = FOUND_STATUS if c.get("termination_note") else c["status"]
        lines.append(f"  {c['name']}   ОГРН {c['ogrn']}   ({status})")
    if c.get("termination_note"):
        lines.append(f"  ⚠ {c['termination_note']} — проверьте контрагента")
    lines.append(f"  Лицензия на отходы (проверка вручную): {c['license_check_url']}")
    if c["note"] and "ЕГРЮЛ:" in c["note"] and not c.get("termination_note"):
        lines.append("  " + c["note"].split("Лицензию")[0].strip())
    return "\n".join(lines)
