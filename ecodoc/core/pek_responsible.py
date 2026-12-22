"""Ответственный за ПЭК: сверка «запись приёма договора ↔ строка базы».

extra.pek.responsible — строка «инженер-эколог Дубовик В.А.» (или запись
{position, name}): её правит пользователь, её читают документы (программа и
отчёт ПЭК, инвентаризация, проект НДВ, приложения программы, письмо НМУ).
Приём договора на экологическое сопровождение (intake._merge_ecology_contract)
кладёт рядом запись extra.pek.responsible_record {position, name, full_name,
inn, contract, _method: «text»}; до волны ЗБ он писал ещё и пару
responsible_position / responsible_name.

Запись и пара приёма — не ручной ввод. Когда пользователь правит строку, они
остаются описывать прежнее лицо до следующего приёма договора, и читатель,
который берёт их раньше строки, печатает прежнего ответственного (ЗБ-72:
отчёт ПЭК — по паре, письмо НМУ — по записи). Сверка здесь одна на всех
читателей и на сам приём, чтобы они не расходились:

  * person_position — строка называет то же лицо, что и одно из имён?
  * pair_from_intake — пара — копия записи приёма (а не ручной ввод)?
  * current_record — запись приёма, если она о том, кто назван строкой.

Модуль ничего не пишет в базу."""
from __future__ import annotations

import re


def person_norm(s) -> str:
    """Запись лица для сравнения: без регистра, ё → е, «В. А.» ≡ «В.А.»,
    пробелы сжаты."""
    t = re.sub(r"\s+", " ", str(s or "").replace("ё", "е").replace("Ё", "Е")).strip().lower()
    return re.sub(r"\.\s+(?=\w\.)", ".", t).strip(" ,;")


def person_position(text: str, names) -> tuple[bool, str]:
    """Строка базы «должность ФИО» называет то же лицо (оканчивается одним из
    имён names — инициалы / полное ФИО исполнителя)? → (да/нет, должность из
    строки как записана; пусто — строка из одного ФИО)."""
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    t = person_norm(raw)
    for n in names:
        n = person_norm(n)
        if not n:
            continue
        if t == n:
            return True, ""
        if t.endswith(" " + n):
            # должность — начало строки до ФИО; длина хвоста в исходной записи
            # считается с конца по словам (нормализация длину не сохраняет)
            words = len(n.replace(".", ". ").split())
            parts = re.sub(r"\.(?=\S)", ". ", raw).split()
            return True, " ".join(parts[:len(parts) - words]).strip(" ,;—–")
    return False, ""


def responsible_text(pek: dict) -> str:
    """Ответственный, как он задан в базе: строка extra.pek.responsible либо
    запись {position, name} одной строкой. Пусто — не задан."""
    cur = pek.get("responsible") if isinstance(pek, dict) else None
    if isinstance(cur, dict):
        return " ".join(str(cur.get(k) or "").strip() for k in ("position", "name")).strip()
    return str(cur or "").strip()


def pair_from_intake(pek: dict) -> bool:
    """Пара extra.pek.responsible_position / responsible_name — копия, которую
    приём договора писал до волны ЗБ (ЗБ-72): дословно совпадает с
    responsible_record приёма (_method «text»). Это не ручной ввод."""
    rec = pek.get("responsible_record")
    pos = str(pek.get("responsible_position") or "").strip()
    name = str(pek.get("responsible_name") or "").strip()
    return bool((pos or name) and isinstance(rec, dict) and rec.get("_method") == "text"
                and pos == str(rec.get("position") or "").strip()
                and name == str(rec.get("name") or "").strip())


def current_record(pek: dict) -> dict:
    """extra.pek.responsible_record, если запись описывает действующего
    ответственного: строка (запись) extra.pek.responsible пуста либо называет
    то же лицо — оканчивается name / full_name записи. Иначе {} — строку
    правили после приёма договора, запись осталась о прежнем лице: читатель
    берёт ФИО из строки."""
    rec = pek.get("responsible_record") if isinstance(pek, dict) else None
    if not isinstance(rec, dict):
        return {}
    text = responsible_text(pek)
    if not text:
        return rec
    same, _pos = person_position(text, [rec.get("name"), rec.get("full_name")])
    return rec if same else {}
