"""Подписант грифа «УТВЕРЖДЕНО» / «УТВЕРЖДАЮ» и подписей документа — общий
помощник для всех генераторов (проект НДВ, отчёт по инвентаризации выбросов,
документы по отходам, ПЭК, НМУ, ПЛАРН).

Документ филиала или структурного подразделения утверждает и подписывает его
руководитель, а не руководитель юридического лица (образцы проектов ПДВ и
отчётов по инвентаризации филиала ОАО: гриф «Начальник … склада … – филиала
ОАО «…»», И.О. Фамилия; вопрос В-015 п. 1, умолчание «б», подтверждено
пользователем 26.11.2026). Ввод — extra['approver'], общий для всех
документов объекта:

    {"position": "Начальник склада\\nдирекции снабжения – филиала ОАО «…»",
     "fio": "И.О. Фамилия",
     "basis": "доверенности от 01.01.2026 № 1"}          # необязательно

position — должность полностью, как в грифе образца (строки — через перевод
строки или списком); наименование организации к ней не дописывается. fio —
как подписывается (печатается как введено; ФИО в родительном падеже —
по общему правилу head_fio, с пробелом). basis — основание полномочий,
печатается строкой «(на основании …)» под должностью.

Руководитель юрлица в карточке организации при этом не подменяется:
реквизитные таблицы («Руководитель», раздел 1) — по-прежнему из карточки.
Без extra['approver'] генераторы печатают прежнего подписанта (руководитель
юрлица). Подписант — ввод пользователя: страж реквизитов (org_guard) его не
проверяет как «чужое»; незаполненные должность или ФИО — пробел в gaps()
(approver_gaps), в черновике — «[требуется: …]».

Как подключить в генераторе:

    s = approver.signer(ctx, [должность, организация], фио_руководителя)
    гриф:    [«УТВЕРЖДЕНО»] + s["lines"] + ([s["basis_line"]] if s["basis_line"] else [])
             + [f"____________ {s['fio']}"]
    подпись: f"{' '.join(s['lines'])}   ____________   {s['fio']}"
    gaps:    out += approver.approver_gaps(ctx)

ФИО в грифе и подписях — одним правилом падежа для всех генераторов и форм
(head_fio): fio, gap = approver.head_fio(ctx, «в грифе …»[, фио_руководителя]);
ФИО карточки в родительном падеже печатается краткой формой в именительном
(«Кузнецов И.С.»), пробел о падеже — в gaps() документа разработки или
предупреждением validate() формы отчётности; ФИО в именительном падеже — как
есть, пробела нет.
"""
from __future__ import annotations

import re

from ecodoc.core import places

KEY = "approver"
# ключи ввода: основной → допустимые синонимы
_ALIASES = {"position": ("position", "title", "post"),
            "fio": ("fio", "name"),
            "basis": ("basis",)}
_KNOWN = frozenset(k for keys in _ALIASES.values() for k in keys)
# первое слово основания → родительный падеж («на основании доверенности …»)
_GENITIVE = {"доверенность": "доверенности", "приказ": "приказа", "положение": "положения",
             "устав": "устава", "распоряжение": "распоряжения", "решение": "решения"}


def _raw(ctx):
    extra = getattr(ctx, "extra", None)
    return extra.get(KEY) if isinstance(extra, dict) else None


def _pick(data: dict, field: str):
    for k in _ALIASES[field]:
        v = data.get(k)
        if v not in (None, "") and v != []:
            return v
    return None


def _lines(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        parts = [str(x) for x in value if x not in (None, "")]
    else:
        parts = str(value or "").splitlines()
    return [re.sub(r"\s+", " ", x).strip() for x in parts if str(x).strip()]


def basis_line(basis: str) -> str:
    """«доверенность № 5 от 01.01.2026» → «(на основании доверенности № 5 от
    01.01.2026)»; уже начатое «на основании …» или текст в скобках — как
    введено (в скобках)."""
    b = re.sub(r"\s+", " ", str(basis or "")).strip()
    if not b:
        return ""
    if b.startswith("(") and b.endswith(")"):
        return b
    if not b.casefold().startswith("на основании"):
        first, _, rest = b.partition(" ")
        gen = _GENITIVE.get(first.casefold())
        if gen:
            b = (gen if first[:1].islower() else gen.capitalize()) + (" " + rest if rest else "")
        b = "на основании " + b
    return f"({b})"


def approver(ctx) -> dict | None:
    """Подписант из extra['approver']: {'lines': [строки должности], 'fio',
    'basis', 'basis_line'}; None — подписант не задан (нет словаря или все
    поля пусты)."""
    data = _raw(ctx)
    if not isinstance(data, dict):
        return None
    pos, fio, basis = (_pick(data, f) for f in ("position", "fio", "basis"))
    if pos is None and fio is None and basis is None:
        return None
    b = re.sub(r"\s+", " ", str(basis or "")).strip()
    return {"lines": _lines(pos), "fio": re.sub(r"\s+", " ", str(fio or "")).strip(),
            "basis": b, "basis_line": basis_line(b)}


def is_set(ctx) -> bool:
    """Подписант филиала / подразделения задан (extra['approver'])."""
    return approver(ctx) is not None


def signer(ctx, default_lines: list[str] | tuple = (), default_fio: str = "") -> dict:
    """Подписант грифа и подписей: заданный в extra['approver'] либо
    руководитель юрлица, которого генератор передал (default_lines — строки
    должности/организации под «УТВЕРЖДЕНО», default_fio — ФИО). Возвращает
    {'lines', 'fio', 'basis_line', 'approver': True/False}. У заданного
    подписанта пустые поля остаются пустыми — с руководителем юрлица не
    смешиваются (должность одного лица и ФИО другого)."""
    ap = approver(ctx)
    if ap is not None:
        return {"lines": list(ap["lines"]), "fio": ap["fio"], "basis_line": ap["basis_line"],
                "approver": True}
    return {"lines": [str(x) for x in default_lines if x], "fio": str(default_fio or ""),
            "basis_line": "", "approver": False}


# места ввода подписанта — словами окна (core/places: поля «Карточки
# площадки»; ключи базы extra.approver.position / fio / basis в тексты для
# пользователя не печатаются)
POSITION_PLACE = places.site_card_field(places.APPROVER_POSITION_SHORT)
FIO_PLACE = places.site_card_field(places.APPROVER_FIO_SHORT)
FIELDS_WORDS = (f"«{places.APPROVER_POSITION_SHORT}», «{places.APPROVER_FIO_SHORT}», "
                f"«{places.APPROVER_BASIS_SHORT}»")

# пробел о падеже waste_passport.fio_case_gap говорит о карточке организации;
# у подписанта филиала ФИО введено в поле «ФИО подписанта» карточки площадки
# (extra.approver.fio) — слова о месте ввода
_APPROVER_CASE_WORDS = (("ФИО руководителя в карточке", "ФИО подписанта грифа"),
                        ("оставлено как в карточке", "оставлено как введено"),
                        ("впишите ФИО в карточку организации", f"впишите ФИО ({FIO_PLACE})"),
                        ("впишите его в карточку организации", f"впишите его ({FIO_PLACE})"))


def _is_placeholder(value) -> bool:
    """Заглушка вместо ФИО в карточке («не указано», «[Ф.И.О.]», «—»): то же
    правило, что у стража карточки (sanitize_records.placeholder_problem)."""
    if not str(value or "").strip():
        return False
    try:
        from ecodoc.core.sanitize_records import placeholder_problem
        return bool(placeholder_problem("director_name", value, []))
    except Exception:                      # pragma: no cover — разбор не должен ронять гриф
        return False


def _card_fio_without_placeholder(org) -> str:
    """ФИО карточки, когда в director_name заглушка: как при пустом поле —
    у ИП из наименования (Organization.head_fio), иначе «»."""
    if org is None or not getattr(org, "is_individual", False):
        return ""
    try:
        from dataclasses import is_dataclass, replace
        fio = replace(org, director_name="").head_fio if is_dataclass(org) else ""
    except Exception:                      # pragma: no cover
        return ""
    return "" if _is_placeholder(fio) else str(fio or "")


def head_fio(ctx, where: str, fio: str | None = None, card: bool = False) -> tuple[str, str]:
    """ФИО руководителя для грифа и подписей документа — одно правило падежа
    для всех генераторов и форм: (печатное ФИО, пробел о падеже).

    ФИО — fio, если генератор его передал (поле, снятое стражем реквизитов,
    генератор передаёт через fio пустой строкой: тогда и печатать нечего),
    иначе руководитель из карточки (Organization.head_fio: director_name, у
    ИП без него — из наименования); заглушка карточки вместо ФИО («не
    указано», «[Ф.И.О.]», «—» — sanitize_records.placeholder_problem) — не
    ФИО: как пустое поле (у ИП — из наименования, иначе ('', ''); пробел о
    пустом ФИО даёт генератор); при заданном подписанте филиала
    (extra.approver) — его ФИО (signer).
    Карточка в родительном падеже (waste_passport.fio_case_gap непуст:
    «Кузнецова Ивана Сергеевича», приём из «в лице … Кузнецова И.С.») —
    печатается краткая форма waste_passport.short_fio («Кузнецов И.С.»; падеж
    фамилии однозначно не определяется — фамилия как в карточке:
    «Петровского И.П.»), а пробел fio_case_gap(ФИО, where) — вторым элементом
    (where — где ФИО печатается: «в грифе», «в грифе и подписях проекта
    НДВ»). Полного имени и отчества в именительном падеже программа не строит
    и не выдумывает. ФИО в именительном падеже и пустое — как есть, пробел
    ''. Разбор падежа — в документах разработки (waste_passport); модуль
    импортируется здесь, а не при загрузке core.

    card=True — формы отчётности (декларация НВОС, 2-ТП, отчёт ПЭК, кадастр,
    журнал учёта, справка; ЗП-9, GEN7-1): ФИО печатается как в карточке
    организации (fio или Organization.head_fio; подписанта филиала
    extra.approver формы не печатают — он не берётся) и молча не меняется —
    первый элемент — ФИО как есть, пробел — тем же разбором падежа, но словами
    «<where> оставлено как в карточке» (краткая форма в именительном падеже
    названа как подсказка)."""
    if fio is None:
        org = getattr(ctx, "organization", None)
        fio = getattr(org, "head_fio", None) if org is not None else ""
        if fio is None:
            fio = getattr(org, "director_name", "") if org is not None else ""
        if _is_placeholder(fio):
            fio = _card_fio_without_placeholder(org)
    s = ({"fio": str(fio or ""), "approver": False} if card
         else signer(ctx, (), str(fio or "")))
    name = re.sub(r"\s+", " ", str(s.get("fio") or "")).strip()
    if not name:
        return "", ""
    try:
        from ecodoc.development.waste_passport import fio_case_gap, short_fio
        gap = fio_case_gap(name, where)
        short = short_fio(name) if gap else ""
    except Exception:                      # pragma: no cover — разбор не должен ронять гриф
        return name, ""
    if not gap:
        return name, ""
    if card:
        # форма ФИО не меняет: «<where> приведено к «X»» — неправда о форме
        gap = (gap.replace(f"{where} приведено к «{short}»",
                           f"{where} оставлено как в карточке (в именительном падеже — «{short}»)")
               .replace(f"{where} оставлено как в карточке («{short}»)",
                        f"{where} оставлено как в карточке"))
        return name, gap
    if s.get("approver"):
        for old, new in _APPROVER_CASE_WORDS:
            gap = gap.replace(old, new)
    return (short or name), gap


def _shown(value, limit: int = 80) -> str:
    """Введённое значение для текста пробела: строкой, список — через «; »,
    длинное — с многоточием."""
    s = "; ".join(str(x) for x in value) if isinstance(value, (list, tuple)) else str(value)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def approver_gaps(ctx) -> list[str]:
    """Пробелы ввода подписанта (для gaps(), в чистовик не печатаются):
    задан, но без должности или ФИО; не словарь; неизвестный ключ. Место
    ввода — словами окна (поля «Карточки площадки» вкладки ОБЪЕКТ, core/places),
    без ключей базы (extra.approver.position / fio / basis): запись не по
    полям и лишний ключ правятся в «Расширенно: все поля в формате JSON» —
    окно их по полям не показывает."""
    data = _raw(ctx)
    if data in (None, "", {}, []):
        return []
    if not isinstance(data, dict):
        return [f"подписант грифа записан в данных площадки не по полям («{_shown(data)}») — не "
                "используется: в грифе и подписях — руководитель из реквизитов организации "
                f"(вкладка ОРГАНИЗАЦИЯ); уберите эту запись ({places.JSON_PLACE}) и заполните поля "
                f"{FIELDS_WORDS} ({places.SITE_CARD})"]
    out = []
    ap = approver(ctx)
    if ap is not None:
        if not ap["lines"]:
            out.append(f"подписант грифа: не указана должность — {POSITION_PLACE} "
                       "(полностью, как в грифе; строки — с новой строки)")
        if not ap["fio"]:
            out.append(f"подписант грифа: не указаны инициалы и фамилия — {FIO_PLACE} («И.О. Фамилия»)")
    for key in data:
        if str(key) not in _KNOWN:
            out.append(f"подписант грифа: в данных подписанта лишняя запись «{key}» — значение не "
                       f"используется; уберите её ({places.JSON_PLACE}), поля подписанта — "
                       f"{FIELDS_WORDS} ({places.SITE_CARD})")
    return out
