"""Применимость форм и документов к объекту: нужно ли это вообще делать.

Сквозная проверка на реальных объектах (19.09.2026): для стройплощадки III
категории программа без единого слова выпустила ПНООЛР, ДВОС, ПЛАРН, раздел
ООС, 2-ТП (воздух/водхоз), 4-ОС — документы, которые ей не нужны. Здесь —
единое правило «кому что положено» с причиной и нормой; оно подключено к
«Чего не хватает» (form_gaps) и к ответам генераторов (предупреждение, а не
запрет: решение остаётся за экологом).

Результат по форме: {"applicable": True | False | None, "reason": str,
"norm": str}; None — данных для вывода недостаточно (скажем, чего именно).
У документов «по объектам» (заявка о постановке на учёт, декларация о плате)
ещё "objects" — метки объектов, к которым вывод относится: заявка нужна по
КАЖДОМУ объекту без кода НВОС, даже если сосед уже на учёте (ревью Opus В2,
аудит плана 28.10 В10); декларация — по объектам на учёте, и категория для неё
— только их собственная (с объекта без кода не переносится).

Регион объекта (кадастр отходов СПб, М9): адрес площадки — главный признак,
ОКТМО и код НВОС — подтверждение; регион адреса определяет классификатор
ОКТМО (ecodoc.parsers.oktmo), а не подстрока «Санкт-Петербург»: Колпино,
Пушкин, Петергоф — Санкт-Петербург, «Санкт-Петербургское шоссе» в Ломоносовском
районе — Ленинградская область, адрес без региона — не признак вовсе.

2-ТП (воздух) с отчёта за 2026 г. — решение по объекту по № 589.
До 2026 г. порог 5/10 т/год (_tp2_air): по итогу той же сводки выбросов,
что в самой форме и остальных документах базы (Х-43). Массы, которые сводка
не взяла как сомнительные (повтор вещества во вкладке ВЫБРОСЫ, строки без
наименования), и ручная стр. 101 формы по другую сторону порога дают «не
определено» с обоими числами (ревью Х-43); переключатель
extra['tp2_air']['threshold'] = «summary» — вывод по одной сводке.
"""
from __future__ import annotations

import functools
import re
from decimal import Decimal

# Пункты ст. 18 ФЗ-89 «Об отходах производства и потребления» (ред. от
# 23.03.2026, https://www.consultant.ru/document/cons_doc_LAW_19109/
# 045da20151618e92b798fd880774e924001b70bb/; сверено проверяющим 26.11.2026):
# п. 2 — нормативы образования отходов и лимиты на их размещение разрабатывают
# на объектах I и II категорий; п. 3 — для I категории (и II при КЭР) — в
# составе КЭР; п. 4 — II категория — сведения в ДВОС; п. 5 — III категория —
# отчётность об отходах в составе отчёта о ПЭК (так с 01.01.2020, № 450-ФЗ от
# 27.12.2019); п. 6 — IV категория — не требуется. Нумерации «п. 7» для III
# категории в законе не было — одно место для документов и календаря.
FZ89_ST18: dict[str, str] = {
    "develop": "п. 2", "ker": "п. 3", "dvos": "п. 4", "iii": "п. 5", "iv": "п. 6",
    "edition": "ред. от 23.03.2026", "iii_since": "01.01.2020",
}
FZ89 = "ФЗ-89"

# стройка дольше 6 месяцев — III категория: подпункт 3 пункта 6 раздела III
# критериев и в ПП № 2398, и в ПП № 636 (официальное опубликование, скан:
# publication.pravo.gov.ru, eoNumber 0001202101040010 стр. 12–13 и
# 0001202605290064; сверено 27.11.2026)
CONSTRUCTION_CRITERION = "подпункт 3 пункта 6 раздела III"


def criteria_note(day=None) -> str:
    """«подпункт 3 пункта 6 раздела III критериев, ПП РФ от … № …» — акт
    критериев категорий на дату (nvos_application.criteria_npa: ПП № 2398 до
    01.09.2026, ПП № 636 с 01.09.2026); day None — сегодня (refdata.today)."""
    from ecodoc.core import refdata
    from ecodoc.development.nvos_application import criteria_npa
    return f"{CONSTRUCTION_CRITERION} критериев, {criteria_npa(day or refdata.today())}"


def _categories(ctx) -> set[str]:
    from ecodoc.calendar.engine import category_of
    cats = {c for c in (category_of(o) for o in ctx.objects) if c}
    if not cats:
        # стройплощадка объекта А: категория не задана, но это стройка дольше
        # 6 месяцев (ООС/ПОС, объект «подлежит постановке на учёт») — III
        try:
            from ecodoc.development.nvos_application import category
            cat, _why = category(ctx)
            if cat:
                cats = {cat}
        except Exception:
            pass
    return cats


def _object_label(o) -> str:
    """Метка объекта для причин и перечней: код НВОС → имя → имя ОКС → адрес.

    Кодом считается только настоящий код объекта НВОС (nvos.is_valid): кадастровый
    номер или иной мусор в поле кода (ЗА-38: кадастровый номер вида
    «NN:NN:NNNNNNN:NNNN» в поле кода при имени «Корпус Б») метку не даёт — он идёт
    последним, когда ни имени, ни ОКС, ни адреса нет."""
    from ecodoc.core import nvos
    code = re.sub(r"\s+", " ", str(getattr(o, "code", "") or "")).strip()
    order = [code] if code and nvos.is_valid(nvos.normalize(code)) else []
    order += [re.sub(r"\s+", " ", str(getattr(o, a, "") or "")).strip() for a in ("name", "oks_name", "address")]
    if code and code not in order:
        order.append(code)
    for v in order:
        if v:
            return v if len(v) <= 80 else v[:80].rstrip() + "…"
    return "объект без кода и имени"


def _labels(objs) -> list[str]:
    return [_object_label(o) for o in objs]


# поля строки таблицы объектов, по которым она — объект, а не пустая строка
# ввода: наименование, адрес, имя ОКС и реквизиты стройки (кадастровый номер
# участка, номер РНС)
_OBJECT_FIELDS = ("name", "oks_name", "address", "cadastral", "permit_number")


def _blank_kind(o) -> str:
    """Строка таблицы объектов, которая объектом не является: «empty» —
    пустая строка ввода («+ строка» без заполнения: нет кода, наименования,
    адреса, имени ОКС, реквизитов стройки и категории); «trash» — заполнен
    только код, и он не по формату кода объекта НВОС (кадастровый номер, ИНН
    из распознавания — тот же признак, что раздел «Мусор» окна, isTrashObj);
    «» — объект. Такая строка не мешает выводу о категории: применимость
    просит её удалить, а не указать её категорию."""
    from ecodoc.calendar.engine import category_of
    from ecodoc.core import nvos
    if category_of(o):
        return ""
    if any(re.sub(r"\s+", " ", str(getattr(o, a, "") or "")).strip() for a in _OBJECT_FIELDS):
        return ""
    code = re.sub(r"\s+", " ", str(getattr(o, "code", "") or "")).strip()
    if not code:
        return "empty"
    return "" if nvos.is_valid(nvos.normalize(code)) else "trash"


def _blank_rows(ctx) -> list:
    """Строки таблицы объектов, которые объектом не являются (_blank_kind)."""
    return [o for o in (getattr(ctx, "objects", None) or []) if _blank_kind(o)]


def _blank_note(ctx) -> str:
    """Просьба удалить пустую строку / строку с кодом не по формату из таблицы
    объектов («» — таких строк нет)."""
    rows = _blank_rows(ctx)
    if not rows:
        return ""
    parts = []
    empty = sum(1 for o in rows if _blank_kind(o) == "empty")
    if empty:
        parts.append("пустая строка" if empty == 1 else f"пустые строки ({empty})")
    trash = [re.sub(r"\s+", " ", str(o.code)).strip() for o in rows if _blank_kind(o) == "trash"]
    if trash:
        parts.append(("строка" if len(trash) == 1 else "строки") + " с кодом не по формату кода "
                     "объекта НВОС: " + ", ".join(f"«{c}»" for c in trash[:5])
                     + ("…" if len(trash) > 5 else ""))
    one = len(rows) == 1
    return ("в таблице объектов есть " + " и ".join(parts) + " — удалите "
            + ("её" if one else "их") + " (настоящий объект — заполните "
            + ("его" if one else "их") + " код, наименование или адрес)")


def _without_category(ctx) -> list:
    """Объекты базы без собственной категории (calendar.engine.category_of
    пуст): рядом с объектами IV категории такой объект не даёт вывода «только
    IV» — его категория может оказаться I–III.

    Не объект (_blank_kind: пустая строка ввода, строка с одним кодом не по
    формату) — не в перечне: категорию у неё не просят, применимость просит
    её удалить (_blank_note). Категория, выведенная по фактам площадки, когда
    своей нет ни у одного объекта (стройка дольше 6 месяцев — III, _categories),
    принадлежит объекту, для которого её считает nvos_application.category
    (первый с кодом, иначе первый) — он тоже не в перечне, как в
    _registered_categories."""
    from ecodoc.calendar.engine import category_of
    every = list(getattr(ctx, "objects", None) or [])
    out = [o for o in every if not category_of(o) and not _blank_kind(o)]
    if out and not any(category_of(o) for o in every) and _categories(ctx):
        coded = [o for o in every if str(getattr(o, "code", "") or "").strip()]
        target = (coded or every)[0]          # тот же, что nvos_application._obj
        out = [o for o in out if o is not target]
    return out


# что нельзя сказать без категории объекта (_by_category)
_NEEDS_CATEGORY = {
    "pek": "нужны ли программа и отчёт ПЭК",
    "pek-program": "нужны ли программа и отчёт ПЭК",
    "ndv": "нужны ли нормативы допустимых выбросов (НДВ)",
    "nmu": "нужен ли план мероприятий при НМУ",
    "air-inventory": "нужна ли инвентаризация выбросов",
    "pnoolr": "нужны ли нормативы образования отходов и лимиты на их размещение "
              "(разрабатываются для объектов I–II категорий)",
    "dvos": "нужна ли декларация о воздействии на окружающую среду (подаётся по объектам "
            "II категории)",
}


def _by_category(ctx, code: str, negative: dict, norm: str) -> dict:
    """Вывод «не требуется по категории» (negative: только IV у ПЭК, НДВ, НМУ,
    инвентаризации; ни одного I–II у ПНООЛР; ни одного II у ДВОС) допустим,
    лишь когда категория задана у всех объектов базы: объект без категории
    (_without_category) может оказаться I–II (III) категории — тогда
    «не определено» с просьбой указать его категорию (как у декларации о
    плате, вопрос В-021 п. 2 — умолчание «не определено»). Вызывается только
    там, где ни один объект с известной категорией вывода «требуется» не
    даёт. Пустая строка / строка с кодом не по формату (_blank_note) вывод
    не меняет — к причине дописывается просьба её удалить."""
    blank = _blank_note(ctx)
    unknown = _without_category(ctx)
    if unknown:
        return _r(None, "категория объекта " + ", ".join(f"«{x}»" for x in _labels(unknown))
                        + " не задана — укажите её (по выписке из реестра объектов НВОС; "
                          f"стройплощадка дольше 6 месяцев — III категория, {criteria_note()}): "
                          f"без категории не сказать, {_NEEDS_CATEGORY.get(code, 'нужен ли документ')}"
                        + (f"; {blank}" if blank else ""), norm)
    if blank:
        negative = dict(negative, reason=negative["reason"] + f"; {blank}")
    return negative


def _registered_objects(ctx) -> list:
    """Объекты с кодом НВОС — поставлены на учёт."""
    from ecodoc.core import nvos
    return [o for o in ctx.objects if nvos.is_valid(nvos.normalize(o.code))]


def _unregistered_objects(ctx) -> list:
    """Объекты без кода НВОС — по каждому из них нужна заявка о постановке на учёт."""
    from ecodoc.core import nvos
    return [o for o in ctx.objects if not nvos.is_valid(nvos.normalize(o.code))]


def _decl_no_code_mode(ctx) -> str:
    """Решение пользователя для декларации объекта без кода НВОС —
    extra['declaration']['no_code']: «draft» (умолчание, ЧЕРНОВИК_) или
    «not_required» (форма не нужна); иное — умолчание. То же чтение, что
    reports/declaration_nvos/report.DeclarationNVOS._no_code_mode (там —
    префикс имени, здесь — применимость, по ней штамп и «не подавайте»)."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    decl = extra.get("declaration") if isinstance(extra.get("declaration"), dict) else {}
    mode = str(decl.get("no_code") or "").strip().lower()
    return mode if mode in ("draft", "not_required") else "draft"


def _registered(ctx) -> bool:
    """Все объекты базы на учёте. Раньше — any() по объектам: у завода с
    учтённым цехом и новой стройкой без кода заявка выходила «не требуется»
    для всех, а декларация — «требуется» без оговорки (ревью Opus В2, В10)."""
    return bool(ctx.objects) and not _unregistered_objects(ctx)


def _registered_categories(ctx, done: list, cats: set[str]) -> tuple[set[str], list]:
    """(категории объектов на учёте, учтённые объекты без категории).

    Категория — только собственная (поле объекта; по букве кода НВОС она не
    определяется). Категория, выведенная по фактам площадки (стройка дольше
    6 месяцев — III, см. _categories), принадлежит объекту, для которого её
    считает nvos_application.category — первому объекту с кодом — и только
    когда своей категории нет ни у одного объекта базы; на соседей не
    переносится. Раньше при пустых категориях учтённых брались категории ВСЕХ
    объектов: учтённый без категории + новая стройка IV без кода давали
    «плата не вносится» (ревью второго захода, класс Opus К5)."""
    from ecodoc.calendar.engine import category_of
    own = {id(o): category_of(o) for o in ctx.objects}
    done_cats = {own[id(o)] for o in done if own[id(o)]}
    no_cat = [o for o in done if not own[id(o)]]
    if no_cat and cats and not any(own.values()):
        coded = [o for o in ctx.objects if str(getattr(o, "code", "") or "").strip()]
        target = (coded or list(ctx.objects))[0]
        if any(o is target for o in no_cat):
            done_cats |= set(cats)
            no_cat = [o for o in no_cat if o is not target]
    return done_cats, no_cat


def report_objects(ctx, site_address: bool = False) -> list:
    """Объекты формы по объекту НВОС (ЗП-6, H-2 / H-R2: отчёт ПЭК, 2-ТП,
    справка III категории): на учёте НВОС (core/nvos.registered_objects — как
    у декларации после П4-15), ни одного на учёте — все объекты базы, как
    раньше (форма и так ЧЕРНОВИК_ / «не определено»). Объект без кода рядом с
    объектом на учёте в форму не идёт.

    site_address=True — у объекта площадки на учёте нет своего адреса, а
    site_profile взял адрес площадки у объекта той же площадки без кода (РНС;
    донор адреса, пробел «адрес взят у объекта …»): в списке — копия объекта
    с этим адресом (база не меняется). Раньше такой адрес попадал в форму сам
    — перечнем всех объектов базы."""
    from ecodoc.core import nvos
    reg = nvos.registered_objects(ctx)
    if not reg:
        return list(getattr(ctx, "objects", None) or [])
    if not site_address or all(str(getattr(o, "address", "") or "").strip() for o in reg):
        return reg
    try:
        from ecodoc.core import site_profile as SP
        prof = SP.site_profile(ctx)
    except Exception:                               # noqa: BLE001 — без профиля — объекты как есть
        return reg
    if not (prof.get("borrowed") and prof.get("address_source") == "object" and prof.get("address")):
        return reg
    import copy
    out = []
    for o in reg:
        if o is prof.get("object") and not str(getattr(o, "address", "") or "").strip():
            o = copy.copy(o)
            o.address = prof["address"]
        out.append(o)
    return out


def _pek_objects(ctx) -> tuple[list, set[str], list, list]:
    """Отчёт ПЭК по объектам на учёте (ЗП-6, H-2 / OBJUI-6 / М5-21):
    (объекты на учёте, их категории — _registered_categories, учтённые без
    категории, объекты без кода I–III категории при том, что на учёте нет ни
    одного объекта I–III, а категория учтённых известна — только IV).
    Последний перечень не пуст — отчёт ПЭК не «не требуется» по учётным IV
    и не чистовик: объект без кода I–III категории сначала ставится на учёт
    (умолчание В-068 — ЧЕРНОВИК_). Категория учтённых не задана вовсе — не
    «только IV»: перечень пуст, применимость «не определено» по категории.

    М6-34: известные категории учтённых — только IV, но у части учтённых
    категории нет — это не «только IV» (только _pek_only_low): перечень
    ожидающих тот же (отчёт — ЧЕРНОВИК_, а не «не требуется»), а причина
    (pek_unregistered_reason) называет учтённые без категории — «категория
    «…» не задана — укажите её по выписке из реестра», без утверждения
    «объекта I–III категории на учёте нет»."""
    from ecodoc.calendar.engine import category_of
    done = _registered_objects(ctx)
    if not done:
        return [], set(), [], []
    done_cats, no_cat = _registered_categories(ctx, done, _categories(ctx))
    low_known = bool(done_cats) and not (done_cats - {"IV"})
    waiting = [o for o in _unregistered_objects(ctx)
               if category_of(o) in ("I", "II", "III")] if low_known else []
    return done, done_cats, no_cat, waiting


def _pek_only_low(done_cats: set[str], no_cat: list) -> bool:
    """На учёте известны только объекты IV категории и учтённых без категории
    нет (М6-34): только тогда «объекта I–III категории на учёте нет» —
    утверждение, а не догадка."""
    return bool(done_cats) and not (done_cats - {"IV"}) and not no_cat


def _with_category(objs) -> str:
    from ecodoc.calendar.engine import category_of
    return ", ".join(f"«{_object_label(o)}»" + (f" ({category_of(o)} категория)" if category_of(o) else "")
                     for o in objs)


def pek_unregistered_reason(ctx) -> str:
    """Причина ЧЕРНОВИК_ отчёта ПЭК в смешанной базе (ЗП-6, OBJUI-6): объект
    I–III категории без кода НВОС, а у объектов на учёте категория известна
    и только IV — «объект не поставлен на учёт НВОС (нет кода объекта)», как
    у базы без кода (core/nvos.no_code_reason). Известные категории учтённых
    — только IV, но у части учтённых категории нет (М6-34) — причина та же, а
    вместо «объекта I–III категории на учёте нет» — «категория «…» не задана
    — укажите её по выписке из реестра объектов НВОС». Пусто — на учёте нет ни одного
    объекта (там причина nvos.no_code_reason), на учёте есть объект I–III
    категории (отчёт по нему — чистовик), категория учтённых не задана вовсе
    (применимость «не определено» по категории) или все объекты без кода —
    IV категории / без категории."""
    done, cats, no_cat, waiting = _pek_objects(ctx)
    if not waiting:
        return ""
    # М6-34: у учтённого объекта категории нет — I–III он или IV, неизвестно:
    # называем его и что сделать, а не «объекта I–III категории на учёте нет»
    tail = (" — объекта I–III категории на учёте нет" if _pek_only_low(cats, no_cat) else
            "; категория " + ", ".join(f"«{_object_label(o)}»" for o in no_cat)
            + " не задана — укажите её по выписке из реестра объектов НВОС")
    return ("объект не поставлен на учёт НВОС (нет кода объекта): " + _with_category(waiting)
            + " — отчёт ПЭК по нему подаёт лицо, поставившее объект на учёт; сначала заявка о "
            "постановке на учёт; на учёте: " + _with_category(done) + tail)


def _air_total(ctx) -> Decimal | None:
    """Σ валовых выбросов (т), с которой сравнивается порог 5/10 т 2-ТП
    (воздух), — итог ТОЙ ЖЕ сводки, из которой строятся документы базы
    (air_inventory.substance_totals: инвентаризация, НДВ, программа и отчёт
    ПЭК, сама форма 2-ТП — инвариант Σ, tests/test_emissions_invariant):
    вещества источников отчётной стадии (у площадки без стадии — масса
    вкладки ВЫБРОСЫ), без групп суммации 6xxx и 0401-дубля; масса вещества —
    как в строке формы (reports/tp2_air._t: до 10 знаков, без шума float).

    Раньше — вся вкладка ВЫБРОСЫ (Х-43): у одной площадки сумма вкладки
    больше, чем в форме (вещество трубы эксплуатации и 0401-дубль), у другой —
    вдвое больше (записи обеих стадий): у порога 5/10 т вывод мог
    разойтись с самой формой. None — в сводке нет ни одного вещества (данных о
    выбросах нет). Сбой расчёта сводки не подменяется суммой вкладки —
    исключение идёт вызывающему (check называет его)."""
    from ecodoc.core import sanitize
    from ecodoc.development import air_inventory as ai
    rows = [r for r in ai.substance_totals(ctx) if not sanitize.is_sum_group(r.get("code"))]
    if not rows:
        return None
    return sum((_mass(r.get("t_year")) for r in rows), Decimal("0"))


def _mass(value) -> Decimal:
    """Масса строки сводки (float air_inventory) → Decimal без шума float —
    то же правило, что у строки формы 2-ТП (reports/tp2_air._t)."""
    from ecodoc.development.air_inventory import fmt
    s = fmt(value, 10)
    try:
        return Decimal(s) if s else Decimal("0")
    except Exception:
        return Decimal("0")


#: пороги 2-ТП (воздух), т/год (приказ Росстата № 661)
_AIR_LIMITS = (Decimal("5"), Decimal("10"))


def _t_text(value: Decimal, digits: int) -> str:
    """Масса для основания применимости — с запятой (docx_base.num), не
    больше digits знаков (хвостовые нули обрезаны). Округление не прячет, по
    какую сторону порога 5/10 т масса: если округлённое число стало ровно
    5 или 10, а масса — нет, она печатается целиком («5,0000004»)."""
    from ecodoc.core import docx_base
    s = docx_base.num(value, digits)
    if value not in _AIR_LIMITS and docx_base.to_decimal(s.replace(",", ".")) in _AIR_LIMITS:
        s = docx_base.num(value)
    return s


def _zone(value: Decimal) -> int:
    """Сторона порога 2-ТП (воздух) по № 661: 0 — < 5, 1 — 5–10, 2 — > 10."""
    low, high = _AIR_LIMITS
    return 0 if value < low else (1 if value <= high else 2)


def _and(items: list[str]) -> str:
    """«a», «a и b», «a, b и c»."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " и " + items[-1]


def _air_doubts(ctx) -> tuple[Decimal, list[str], list[str]]:
    """(масса, что это — словами документа, что сделать) — выбросы, которые
    сводка (_air_total) не взяла, но и законно не отбросила (ревью Х-43):
      * вещество без разбивки по источникам записано во вкладке ВЫБРОСЫ
        несколько раз («0301» и «301», две строки одного кода) — сводка берёт
        одну запись, первую с массой (Х-44, air_inventory._aggregate); остальные
        записи — либо повтор того же выброса, либо выброс другого источника;
      * строки без кода и наименования вещества — у источников отчётной стадии
        и во вкладке, когда сводка берёт массы вкладки (площадка без стадии
        либо без источников отчётной стадии с веществами; при строгой стадии
        строки вкладки без источника в сводку не идут вовсе — как вещества
        другой стадии, законно).
    Законно отброшенное сюда не входит: группы суммации 6xxx (их масса уже в
    составляющих), вещества другой стадии (foreign), 0401-дубль, повтор
    вещества с Σ по источникам (масса — по источникам; расхождение вкладки с
    ними называет validate() формы). Массы — как в строке формы (_mass)."""
    from ecodoc.core import sanitize
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.development import air_inventory as ai
    mass, what, todo = Decimal("0"), [], []
    reps = []
    for d in ai.summary_notes(ctx).get("duplicates") or []:
        if d.get("from_sources"):
            continue
        masses = [_mass(m) for m in d.get("masses") or []]
        used = _mass(d.get("used"))
        rest = sum(masses, Decimal("0")) - used
        if rest <= 0:
            continue
        mass += rest
        reps.append(f"{d.get('code') or '—'} «{d.get('name') or ''}» — "
                    f"{_and([_t_text(m, 6) for m in masses])} т, в сводке {_t_text(used, 6)} т")
    if reps:
        what.append("повторные записи вещества: " + "; ".join(reps))
        todo.append("объедините повторные записи вещества в одну, а если это выбросы разных "
                    "источников — внесите источники с массами")

    def key(code, name) -> str:              # ключ вещества — как в _aggregate
        code = str(code or "")
        return sanitize.norm_code(code) or code or str(name or "").lower()

    srcs = ai.sources(ctx)
    stage = ss.site_stage(ctx)
    tab_in_summary = not (bool(stage) and stage != ss.STAGE_ALL
                          and any(s["pollutants"] for s in srcs))
    nameless = sum((_mass(q.get("t_year")) for s in srcs for q in s["pollutants"]
                    if not key(q.get("code"), q.get("name"))), Decimal("0"))
    if tab_in_summary:
        nameless += sum((_mass(p["total"]) for p in ai.air_pollutants(ctx)
                         if not key(p["code"], p["name"])), Decimal("0"))
    if nameless > 0:
        mass += nameless
        what.append(f"строки без кода и наименования вещества — {_t_text(nameless, 6)} т")
        todo.append("строкам без вещества укажите вещество или удалите их")
    return mass, what, todo


def _form_line101(ctx) -> Decimal | None:
    """Стр. 101 гр. 7 формы 2-ТП (воздух), если графа 7 какой-то строки внесена
    вручную (extra.tp2_air.cleaning[строка].g6, ручные данные главнее сводки —
    reports/tp2_air._section1). Для № 661 исключаем прибавку от пересчёта
    NO в NO₂: она не является новой массой исходной сводки. Без ручной
    корректировки здесь нет альтернативного значения для проверки порога."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    tp2 = extra.get("tp2_air") if isinstance(extra.get("tp2_air"), dict) else {}
    cleaning = tp2.get("cleaning")
    if not isinstance(cleaning, dict) or not any(isinstance(v, dict) and "g6" in v
                                                 for v in cleaning.values()):
        return None
    from ecodoc.reports.tp2_air.report import TP2Air
    report = TP2Air(ctx)
    line = report._section1()[101]["g6"] or Decimal(0)
    if report._no_661():
        # Ранее введённая та же графа 7 не должна менять решение о пороге,
        # даже когда строка 101 после пересчёта оказалась по другую сторону.
        from ecodoc.reports.tp2_air.report import _r3
        correction = line - _r3(report._form_total_661())
        if not correction:
            return None
        # Сопоставима только поправка исходных веществ, а не изменённая
        # вручную смесь NOx: в ней неизвестно соотношение NO и NO₂.
        row = cleaning.get("106", cleaning.get(106))
        calculated = next((r["p_t"] for r in report._form_rows_661() if r["row"] == 106), None)
        if (not isinstance(row, dict) or "g6" not in row
                or report._section1()[106]["g6"] == calculated):
            return report._total() + correction
    return Decimal(line)


#: допуск сверки стр. 101 (три знака, п. 18 Указаний) с итогом сводки — как
#: reports/tp2_air._TOL: без ручных данных стр. 101 = итог с тремя знаками
_LINE_TOL = Decimal("0.0005")

#: значения переключателя extra['tp2_air']['threshold'] — вывод только по сводке
_BY_SUMMARY = ("summary", "сводка", "по сводке")


def _threshold_by_summary(ctx) -> bool:
    """Спорное (ревью Х-43): числа по разные стороны порога 5/10 т — сводка
    против сводки с сомнительными массами или против ручной стр. 101 формы.
    Умолчание — «не определено» с обоими числами; extra['tp2_air']['threshold']
    = «summary» («по сводке») — вывод по сводке, остальные числа названы в
    основании."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    tp2 = extra.get("tp2_air") if isinstance(extra.get("tp2_air"), dict) else {}
    return str(tp2.get("threshold") or "").strip().lower().replace("ё", "е") in _BY_SUMMARY


def _tp2_air_589(ctx) -> dict:
    """П. 1 указаний № 589. Для III категории факт не заменяет госреестр.

    https://rpn.gov.ru/upload/iblock/997/osh9hjacim5zm3f531y5w3s2w7dcmdw2/Novaya_forma_2_TP_vozdukh.pdf
    Сводка ООС может содержать проектные массы за несколько лет.
    """
    from ecodoc.calendar.engine import category_of
    from ecodoc.core import num
    norm = "п. 1 указаний к форме 2-ТП (воздух), приказ Росстата от 02.10.2026 № 589"
    objects = ctx.objects or []
    if len(objects) != 1:
        return _r(None, "выберите один объект НВОС и его категорию — отчёт составляется "
                         "отдельно по каждому объекту", norm)
    obj = objects[0]
    cat = category_of(obj)
    if not cat:
        return _r(None, "укажите категорию объекта НВОС, чтобы определить обязанность", norm)
    if re.search(r"донецкая народная|луганская народная|запорожская обл|херсонская обл|\b(днр|лнр)\b",
                 str(obj.address or ""), re.I) and not _registered_objects(ctx):
        return _r(None, "сверьте включение объекта в реестр и переходные правила для региона", norm)
    if cat in ("I", "II"):
        return _r(True, f"объект {cat} категории — сдаётся независимо от объёма выбросов", norm)
    tp = (ctx.extra or {}).get("tp2_air")
    tp = tp if isinstance(tp, dict) else {}
    year = ctx.period.year
    source, key = ((f"объём выбросов по госреестру НВОС на 31.12.{year}", "registry_mass_t")
                   if cat == "III" else (f"фактический выброс за {year} год", "actual_mass_t"))
    value = num.to_decimal(tp.get(key))
    if (value is None or not value.is_finite() or value < 0 or value >= Decimal("1e16")
            or str(tp.get("mass_year") or "").strip() != str(year)):
        return _r(None, f"объект {cat} категории — укажите отчётный год {year} и {source} в тоннах. "
                        "Форма требуется при превышении 5 т/год", norm)
    return _r(value > 5, f"объект {cat} категории, {source} {num.doc(value)} т "
              + ("> 5 т/год" if value > 5 else "≤ 5 т/год"), norm)


def _tp2_air(ctx) -> dict:
    """2-ТП (воздух): порог 5/10 т/год по итогу сводки выбросов (_air_total)
    — того же числа, что стоит в стр. 101 формы; в основании оно и напечатано
    (с запятой, как в документе: текст основания идёт в штамп «не требуется»
    и на титул), у стройки — ещё и пересчёт на год по сроку строительства.

    Сводка — не всё, что пришло (ревью Х-43): массы, которые она не взяла как
    сомнительные (_air_doubts: повторные записи вещества, строки без
    наименования), и стр. 101 с графой 7, внесённой вручную (_form_line101),
    могут лежать по другую сторону порога. Тогда вывод «не определено» с
    обоими числами — а не молчаливое «не требуется» по сводке (штамп и
    НЕ_ТРЕБУЕТСЯ_ на форме, которой объект, возможно, обязан); переключатель
    extra['tp2_air']['threshold'] = «summary» — вывод по сводке, остальные числа
    названы в основании. По одну сторону порога — основание прежнее (о
    повторах — validate() формы, о ручной стр. 101 — пометка формы)."""
    if int(ctx.period.year or 0) >= 2026:
        return _tp2_air_589(ctx)
    norm = "приказ Росстата № 661"
    try:
        total = _air_total(ctx)
    except Exception as e:  # noqa: BLE001 — сбой сводки называется, а не «нет данных»
        what = " ".join(str(e).split())[:160]
        return _r(None, f"сводка выбросов не посчитана ({type(e).__name__}: {what}) — порог "
                        "5/10 т/год не проверен", norm)
    try:
        doubt, doubt_what, todo = _air_doubts(ctx)
        manual = _form_line101(ctx)
    except Exception as e:  # noqa: BLE001 — сверка не молча
        what = " ".join(str(e).split())[:160]
        return _r(None, "массы выбросов вне сводки и строка 101 формы не сверены с порогом "
                        f"({type(e).__name__}: {what}) — порог 5/10 т/год не проверен", norm)
    # у стройки проектная масса — «за период», не за год (ревью Opus В5):
    # к году приводим только по известному сроку строительства
    try:
        from ecodoc.core import sanitize_sources as ss
        unit = ss.project_mass_unit(ctx)
    except Exception:  # noqa: BLE001
        ss, unit = None, "т/год"
    period = ss is not None and "период" in unit
    manual_hint = "сверьте данные, внесённые в форму вручную, со сводкой выбросов"
    doubt_label = f"с сомнительными массами, не вошедшими в сводку ({'; '.join(doubt_what)})"
    manual_label = "в строке 101 формы с учётом данных, внесённых вручную,"
    if total is None:
        found = []
        if doubt > 0:
            found.append("; ".join(doubt_what))
        if manual is not None and manual:
            found.append(f"{manual_label} — {_t_text(manual, 6)} {unit}")
            todo = todo + [manual_hint]
        if found:
            return _r(None, "в сводке выбросов нет ни одного вещества, но есть данные о выбросах: "
                            + "; ".join(found) + " — вывод о 2-ТП (воздух) не определён ("
                            + "; ".join(todo) + ")", norm)
        return _r(None, "нет данных о валовых выбросах — 2-ТП (воздух) сдают при выбросах "
                        "более 10 т/год либо 5–10 т/год при веществах I–II класса", norm)

    def per_year(value: Decimal) -> Decimal | None:
        return ss.annualized(ctx, value) if period else value

    def mass_text(value: Decimal, term: bool = True) -> str:
        s = f"{_t_text(value, 6)} {unit}"
        if period:
            s += f", в пересчёте на год ≈ {_t_text(per_year(value), 3)} т/год"
            if term:
                s += f" (срок строительства {ss.construction_months(ctx)} мес.)"
        return s

    if period and per_year(total) is None:
        return _r(None, f"валовый выброс {_t_text(total, 6)} {unit} — срок строительства "
                        "неизвестен, к году не приведено, с порогом 5/10 т/год не сравнивается "
                        "(укажите срок строительства в месяцах или даты разрешения на "
                        "строительство)", norm)
    year = per_year(total)
    others = []                     # (подпись, масса, что сделать) по другую сторону порога
    if doubt > 0 and _zone(per_year(total + doubt)) != _zone(year):
        others.append((doubt_label, total + doubt, todo))
    if manual is not None and abs(manual - total) > _LINE_TOL \
            and _zone(per_year(manual)) != _zone(year):
        others.append((manual_label, manual, [manual_hint]))
    split = "; ".join(f"{label} — {mass_text(v, term=False)}" for label, v, _todo in others)
    if others and not _threshold_by_summary(ctx):
        hints = [h for _label, _v, hs in others for h in hs]
        return _r(None, f"валовый выброс по сводке выбросов {mass_text(total)}; {split}: числа по "
                        "разные стороны порога 5/10 т/год — вывод о 2-ТП (воздух) не определён ("
                        + "; ".join(hints) + ")", norm)
    shown = f"валовый выброс {mass_text(total)}"
    tail = (f"; {split} — порог считается по сводке выбросов (так задано в настройках формы)"
            if others else "")
    if year < 5:
        return _r(False, f"{shown} < 5 т/год — 2-ТП (воздух) не сдаётся{tail}",
                  "указания к форме 2-ТП (воздух), " + norm)
    return _r(True if year > 10 else None,
              shown + ("" if year > 10 else
                       " — 5–10 т/год: сдаётся, если есть вещества I–II класса опасности") + tail,
              norm)


def _tp2_water(ctx) -> dict:
    """П. 1.1 указаний № 445. Суточные показатели задаются самостоятельно.

    Годовые объёмы в тыс. м³ не равны м³/сут. Сезон работы неизвестен.
    Отсутствие собственной скважины не исключает других оснований.
    """
    from ecodoc.core import num
    from ecodoc.calendar.engine import _to_water_body
    norm = "приказ Росстата от 02.10.2024 № 445 (ред. 06.08.2026), п. 1.1"
    w = (ctx.extra or {}).get("water")
    if not isinstance(w, dict) or not w:
        return _r(None, "заполните сведения о водопользовании на вкладке «Сбросы»", norm)
    discharge = num.flag(w.get("discharge_to_water_bodies"))
    if discharge is True or any(
        _to_water_body(row.get("receiver"), discharge)
        for row in w.get("discharge") or [] if isinstance(row, dict)
    ):
        return _r(True, "есть сброс в водный объект", norm)
    limits = (("intake_m3_day", "забор из водных объектов вне сельского хозяйства", 50),
              ("supply_m3_day", "получение от поставщиков-респондентов вне сельского хозяйства", 300),
              ("agricultural_m3_day", "забор или получение для сельхозпроизводства", 150),
              ("circulation_capacity_m3_day", "мощность оборотного водоснабжения", 5000))
    unknown = []
    for key, name, threshold in limits:
        amount = num.to_decimal(w.get(key))
        if amount is None or amount < 0:
            unknown.append(f"{name} (порог {threshold})")
        elif amount >= threshold:
            return _r(True, f"{name} {num.doc(amount)} м³/сут ≥ {threshold} м³/сут", norm)
    if num.flag(w.get("regional_limit_met")) is True:
        return _r(True, "достигнут пониженный региональный порог по сведениям пользователя", norm)
    if unknown:
        return _r(None, "уточните показатели в м³/сут, включая нулевые — " + ", ".join(unknown), norm)
    if discharge is None or w.get("discharge"):
        return _r(None, "проверьте наличие сброса и вид приёмника сточных вод", norm)
    if num.flag(w.get("regional_limits_checked")) is not True:
        return _r(None, "федеральные пороги не достигнуты, сверьте пониженные "
                        "региональные пороги с территориальным органом Росводресурсов", norm)
    return _r(False, "сбросов нет, пороги не достигнуты, региональные условия проверены", norm)


def _has_water_use(ctx) -> bool:
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    w = extra.get("water") or {}
    return bool(w.get("intake") or w.get("discharge"))


@functools.lru_cache(maxsize=512)
def _addr_region_detail(addr) -> tuple[str, str]:
    """(«78» — Санкт-Петербург / «другой» — иной регион / «» — регион по адресу
    не распознан, название региона).

    Регион адреса определяется детерминированно классификатором ОКТМО, а не
    подстрокой «санкт-петербург»/«спб» (ревью второго захода, М9): по подстроке
    Колпино, Пушкин, Кронштадт, Петергоф при ОКТМО 40… выходили «признаки
    расходятся», а «Санкт-Петербургское шоссе» в Ломоносовском районе — СПб.
    1) регион назван в адресе («Ленинградская область», «СПб», «С.-Петербург»,
       «г. Петербург») — улицы и дома перед этим отброшены (_split_address);
    2) региона нет — город/округ, единственный по всей стране (resolve,
       уверенность региона ≥ 0.9: Колпино → Санкт-Петербург, Великий Новгород →
       Новгородская область); один найденный район без поселения — не
       признак («Всеволожский район, ул. Ленина, 1» → Ленинградская область
       лишь с 0,6 — честное «регион не распознан», а не «другой»); район с
       тёзками resolve регионом не угадывает вовсе, только кандидаты («Пушкинский
       район, ул. Ленина, 1» — Московская и Оренбургская области и МО
       Пушкинского района Санкт-Петербурга; «Выборгский район, пр. Просвещения,
       1» — район Ленинградской области и МО Выборгского района
       Санкт-Петербурга, ЗБ-130): объект может стоять в одноимённом
       административном районе Санкт-Петербурга — тоже «регион не распознан»;
    3) иначе адрес регион не называет — «» (нейтрален, решают ОКТМО и код), а не
       «другой»; два региона в одном адресе — тоже не признак.
    Поиск по классификатору стоит ~0,3 с на адрес без названного региона —
    результат по строке адреса кэшируется."""
    a = re.sub(r"\s+", " ", str(addr or "")).strip()
    if not a:
        return "", ""
    try:
        from ecodoc.parsers import oktmo
        parts = oktmo._split_address(a)
        found = oktmo._region_of(", ".join(parts)) if parts else []
        prefix = ""
        if len(found) == 1:
            prefix = found[0]
        elif not found:
            # регион по названию, единственному по стране: resolve помечает его
            # region_guessed (детерминированно, по классификатору) и отдаёт
            # region_confidence — уверенность совпадения ДО среза режима «только
            # кандидаты»/голого названия (ECODOC_OKTMO_GUESSED_REGION=candidates,
            # ЗА-35: там confidence ≤ 0,55 при том же регионе Колпино/Великого
            # Новгорода). Порог прежний, ≥ 0,9 (5082f49): по флагу без порога
            # один найденный район («Выборгский район» → ЛО, 0,6) становился
            # твёрдым «другой регион» для объекта в одноимённом районе
            # Санкт-Петербурга (ревью второго захода ЗА-35)
            res = oktmo.resolve(a)
            sure = float(res.get("region_confidence") or res.get("confidence") or 0)
            if res.get("region") and sure >= 0.9:
                prefix = str(res["region"])
        if not prefix:
            return "", ""
        name = oktmo.REGION_NAME_BY_PREFIX.get(prefix, "")
    except Exception:
        # классификатора нет — хотя бы явное «Санкт-Петербург»/«СПб»; без него
        # адрес не признак (а не «другой регион»)
        if re.search(r"санкт[\s\-]*петербург|\bспб\b", a.lower()):
            return "78", "Санкт-Петербург"
        return "", ""
    return ("78" if prefix == "40" else "другой"), name


def _addr_region(addr) -> str:
    """«78» — адрес в Санкт-Петербурге, «другой» — иной регион, «» — регион по
    адресу не распознан (или адреса нет); подробности — _addr_region_detail."""
    return _addr_region_detail(str(addr or ""))[0]


def _oktmo_problem(okt) -> str:
    """«» — ОКТМО пуст или правильной длины (8 цифр — МО, 11 — населённый
    пункт); иначе почему он не признак региона («4038» — усечённый, ЗА-39)."""
    raw = str(okt or "").strip()
    s = re.sub(r"\D", "", raw)
    if not raw or len(s) in (8, 11):
        return ""
    return (f"ОКТМО «{raw}» некорректен (длина {len(s)} вместо 8 или 11 цифр) — "
            "регион по нему не определяется, исправьте ОКТМО объекта")


def _oktmo_region(okt) -> str:
    """«78» — ОКТМО 40… (Санкт-Петербург), «другой» — иной префикс, «» — нет
    или некорректной длины (не 8 и не 11 цифр: усечённый «4038» раньше считался
    твёрдым признаком Санкт-Петербурга при адресе Москвы, ЗА-39)."""
    s = re.sub(r"\D", "", str(okt or ""))
    if len(s) not in (8, 11):
        return ""
    return "78" if s.startswith("40") else "другой"


def _oktmo_name(okt) -> str:
    """Название региона по префиксу ОКТМО («45375000» → «Москва»); «» — неизвестен."""
    try:
        from ecodoc.parsers import oktmo
        return oktmo.REGION_NAME_BY_PREFIX.get(oktmo.prefix_of_oktmo(okt), "")
    except Exception:
        return ""


_CADASTRE_RX = re.compile(r"^\d{2}:\d{2}:\d{6,7}:\d+$")


def _subject_mark(subject: str) -> tuple[str, str]:
    """(«78» / «другой» / «», название субъекта) по коду субъекта РФ («78», «47»)."""
    if not subject:
        return "", ""
    try:
        from ecodoc.parsers import oktmo
        name = oktmo.REGION_NAME_BY_SUBJECT.get(str(subject), "")
    except Exception:
        name = ""
    return ("78" if str(subject) == "78" else "другой"), name


def _code_sign(o) -> tuple[str, str, str, str]:
    """Признак региона по полю кода объекта: (метка «78»/«другой»/«», подпись
    признака, название региона, замечание).

    Настоящий код НВОС («40-0000-000001-П» → 78) подписывается «код НВОС …»;
    кадастровый номер в поле кода (вида «78:NN:NNNNNNN:NNNN») — «кадастровый
    номер … (в поле кода НВОС)»: первые
    две цифры — кадастровый округ, он совпадает с субъектом РФ, но это не код
    НВОС, и писать «код НВОС» нельзя (ЗА-40); иной мусор в поле кода признаком
    не считается (раньше «Г005-…» давал «другой регион»), о нём — замечание;
    без кода — region_code объекта («код региона 40»)."""
    from ecodoc.core import nvos
    code = str(getattr(o, "code", "") or "").strip()
    rc = str(getattr(o, "region_code", "") or "").strip()
    if code and nvos.is_valid(nvos.normalize(code)):
        mark, name = _subject_mark(nvos.subject_code(code))
        return mark, f"код НВОС {code}", name, ""
    if code and _CADASTRE_RX.match(code):
        mark, name = _subject_mark(code[:2])
        return mark, f"кадастровый номер {code} (в поле кода НВОС)", name, ""
    note = (f"в поле кода НВОС объекта «{_object_label(o)}» не код объекта («{code[:40]}») — "
            "регион по нему не определяется") if code else ""
    if rc:
        mark, name = _subject_mark(nvos.subject_code(rc))
        return mark, f"код региона {rc}", name, note
    return "", "", "", note


def _site_address(ctx) -> str:
    """extra.site_address, если это адрес, а не имя площадки («Промплощадка»)."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    site = str(extra.get("site_address") or "").strip()
    try:
        from ecodoc.core.waste_refdata import _looks_like_address
        return site if _looks_like_address(site) else ""
    except Exception:
        return site


def _object_region(o, site_addr: str) -> tuple[str, str, list[str]]:
    """(регион объекта «78» / «другой» / «», текст сомнения, замечания).

    Главный признак — адрес площадки (адрес объекта, иначе extra.site_address);
    ОКТМО и код НВОС — подтверждение. Расходятся — сомнение, а не «СПб»:
    адрес не-СПб при ОКТМО 40… давал True (аудит плана 28.10, М9). В тексте
    сомнения видно происхождение адреса — свой или адрес площадки (ЗА-40), а
    кадастровый номер в поле кода не зовётся кодом НВОС (_code_sign).
    Замечания (ОКТМО некорректной длины, мусор в поле кода — ЗА-39) вердикт не
    меняют и не блокируют: такой признак просто не учитывается, а слова о нём
    идут в причину."""
    own = str(getattr(o, "address", "") or "").strip()
    addr = own or site_addr
    addr_key = "адрес" if own or not addr else "адрес площадки"
    okt = str(getattr(o, "oktmo", "") or "").strip()
    okt_key = f"ОКТМО {okt}"
    code_mark, code_key, code_name, code_note = _code_sign(o)
    notes = [x for x in (_oktmo_problem(okt), code_note) if x]
    addr_mark, addr_name = _addr_region_detail(str(addr or ""))
    signs = {addr_key: addr_mark, okt_key: _oktmo_region(okt), code_key or "код": code_mark}
    signs = {k: v for k, v in signs.items() if v}
    if len(set(signs.values())) > 1:
        word = {"78": "Санкт-Петербург", "другой": "другой регион"}
        names = {addr_key: addr_name, okt_key: _oktmo_name(okt), code_key: code_name}
        parts = ", ".join(f"{k} — {word[v]}" + (f" ({names[k]})" if names.get(k) and names[k] != word[v] else "")
                          for k, v in signs.items())
        origin = "адрес" if own else "адрес площадки, у объекта своего адреса нет"
        return "", (f"у объекта «{_object_label(o)}» признаки региона расходятся: {parts} "
                    f"({origin}: {addr[:70]}); проверьте адрес и ОКТМО объекта"), notes
    return (next(iter(signs.values())) if signs else ""), "", notes


def _region_detail(ctx) -> tuple[bool | None, str]:
    """(объект в Санкт-Петербурге?, пояснение). None — регион не определён или
    признаки противоречат; пояснение говорит, что именно. У твёрдого вердикта
    пояснение — замечания о неучтённых признаках (некорректный ОКТМО, мусор в
    поле кода; ЗА-39), иначе пусто."""
    site_addr = _site_address(ctx)
    regs, doubts, notes = set(), [], []
    for o in ctx.objects:
        reg, doubt, obj_notes = _object_region(o, site_addr)
        notes += [n for n in obj_notes if n not in notes]
        if doubt:
            doubts.append(doubt)
        elif reg:
            regs.add(reg)
    if doubts:
        return None, "; ".join(doubts + notes)
    if not regs:
        # объектов с адресом/ОКТМО/кодом нет — по адресу площадки; юридический
        # адрес организации регион площадки не задаёт (ревью Opus В1)
        reg = _addr_region(site_addr)
        if not reg:
            # адрес есть, но региона в нём нет («Условная наб., участок N»,
            # «Котельная № 2») — это не «другой регион», а нехватка данных
            seen = [a for a in [str(getattr(o, "address", "") or "").strip() for o in ctx.objects]
                    + [site_addr] if a]
            if seen:
                why = (f"по адресу «{seen[0][:70]}» регион не распознан (субъект РФ или "
                       "город не назван) — допишите его в адрес или укажите ОКТМО объекта")
            else:
                why = ("нет ни адреса объекта/площадки, ни ОКТМО, ни кода НВОС — "
                       "укажите адрес площадки или ОКТМО объекта")
            return None, "; ".join([why] + notes)
        regs.add(reg)
    return "78" in regs, "; ".join(notes)


def _region_is_spb(ctx) -> bool | None:
    return _region_detail(ctx)[0]


def _r(applicable, reason, norm="", **extra):
    out = {"applicable": applicable, "reason": reason, "norm": norm}
    out.update(extra)
    return out


def _oos4(ctx) -> dict:
    """4-ОС (п. 4 Указаний, № 346 и № 382): форму сдают при текущих затратах
    на охрану окружающей среды и (или) оплате услуг природоохранного
    назначения более 100 тыс. руб. в год — независимо от категории объекта,
    виды затрат не суммируются. Данные — ввод эколога extra['oos4'] (costs,
    services, paid_services — тыс. руб.), суммы — тем же кодом, что у отчёта
    (reports/oos4: OOS4.total / services_total / paid_services). Раньше
    читались ключи extra.oos_costs / extra.costs, которых ввод не пишет, —
    ответ всегда «не определено», и в причине стояло условие «очистные
    сооружения», которого в п. 4 нет. «Не требуется» — только когда оплата
    услуг сторонним организациям задана явно, задана хотя бы одна сумма
    текущих затрат или специализированных услуг и все три величины ≤ 100: без
    оплаты услуг предприятие с вывозом отходов больше 100 тыс. получило бы
    ложное НЕ_ТРЕБУЕТСЯ_, а одна оплата услуг ничего не говорит о текущих
    затратах — незаданные суммы нулём не считаются (ЗП-9). Порог — одной
    логикой с перечнем «чего не хватает» (reports/oos4.threshold_state):
    суммы, не разобранные как числа, — «не определено», не ноль. Основание —
    по отчётному году (№ 346 за 2025, № 382 с отчёта за 2026;
    reports/oos4.edition_for)."""
    from ecodoc.reports.oos4.report import edition_for, threshold_state
    ed = edition_for(getattr(getattr(ctx, "period", None), "year", None))
    norm = f"приказ Росстата {ed['order_approved']}"
    norm += (", п. 4 Указаний" if ed["order"] in ed["threshold_cite"]
             else f", {ed['threshold_cite']}")
    # ответ порога — как есть: своя подмена False → None (одна оплата услуг
    # без затрат) расходилась с threshold_state и перечнем «чего не хватает»;
    # этот случай решает сам threshold_state (reports/oos4)
    return _r(*threshold_state(ctx), norm)


def _ww_declaration(ctx) -> dict:
    """Декларация о составе и свойствах сточных вод (п. 124 Правил холодного
    водоснабжения и водоотведения, утв. ПП РФ от 29.07.2013 № 644): обязанность
    АБОНЕНТА централизованной системы водоотведения со среднесуточным сбросом
    30 м³/сут и более (за период с 1 июля прошлого по 30 июня текущего года),
    иные абоненты — вправе; без контрольного колодца — не допускается; на ТСЖ,
    ЖСК, УК МКД и собственников жилых помещений не распространяется. Категория
    объекта НВОС не проверяется. Объём и исключения — как в календаре
    (calendar.engine.sewer_avg_m3_day / ww_declaration_excluded), порог —
    calendar.obligations.WW_MANDATORY_M3_DAY (core/ww_norms).

    Среднесуточный сброс не задан — «не определено», причина по данным
    водоотведения базы (_ww_discharge_facts): записи-сети с объёмом или
    введённый объём в ЦСВ — назван годовой объём (на 365 не делится, период
    п. 124 другой); только водные объекты — «сброса в ЦСВ в данных нет»
    (список выпусков не доказывает, что сброса в сеть нет, поэтому не «не
    требуется»). Введённый, но не распознанный сброс («-5», «1,234.5») —
    «не распознан», а не число ниже порога. Слово ТСЖ / ЖСК в наименовании
    при коммерческой ОПФ в полном или сокращённом наименовании («ООО «ЖСК
    Строй»») и «ЖК» в начале наименования декларацию не исключают, а при
    обязанности — «не определено» с просьбой отметить признак housing
    (calendar.engine.housing_name_note, та же оговорка в записи календаря)."""
    from ecodoc.calendar.engine import (SEWER_AVG_FALLBACK_KEY, SEWER_AVG_LABEL, SEWER_AVG_P124_KEYS,
                                        housing_name_note, sewer_avg_source, sewer_avg_unparsed,
                                        ww_declaration_excluded)
    from ecodoc.calendar.obligations import WW_MANDATORY_M3_DAY as lim
    norm = "п. 124 Правил холодного водоснабжения и водоотведения (ПП РФ от 29.07.2013 № 644)"
    why = ww_declaration_excluded(ctx)
    if why:
        return _r(False, why, norm)
    avg, src = sewer_avg_source(ctx)
    order = list(SEWER_AVG_LABEL)
    bad = [(k, raw) for k, raw in sewer_avg_unparsed(ctx)
           if not src or (k in order and src in order and order.index(k) < order.index(src))]
    bad_txt = ", ".join(f"«{raw}» ({SEWER_AVG_LABEL.get(k, k)})" for k, raw in bad)
    rule = (f"при {lim} м³/сут и более декларация обязательна (подаётся до 1 ноября на следующий "
            "год), при меньшем — по желанию абонента")
    if avg is None and bad:
        return _r(None, f"среднесуточный сброс в централизованную систему водоотведения не распознан: "
                        f"{bad_txt} — укажите его неотрицательным числом, м³/сут (дробная часть — "
                        "запятой, тысячи — пробелом), за период с 1 июля прошлого по 30 июня текущего "
                        f"года: {rule}", norm)
    # вывод по запасному значению сам называет нераспознанный сброс за
    # 1 июля – 30 июня («не распознан: «…»», а не «не указан») при любом
    # исходе — в хвост «не распознано и не учтено» он второй раз не идёт
    named = ({k for k, _raw in bad if k in SEWER_AVG_P124_KEYS}
             if src == SEWER_AVG_FALLBACK_KEY else set())
    rest = [(k, raw) for k, raw in bad if k not in named]
    rest_txt = ", ".join(f"«{raw}» ({SEWER_AVG_LABEL.get(k, k)})" for k, raw in rest)
    skipped = (f"; не распознано и не учтено: {rest_txt} — исправьте ввод" if rest else "")
    result = _ww_by_average(ctx, avg, src, lim, rule, SEWER_AVG_FALLBACK_KEY, norm,
                            unparsed=[(k, raw) for k, raw in bad if k in named])
    if skipped and result["applicable"] is not None:
        result["reason"] += skipped
    note = housing_name_note(ctx)
    if result["applicable"] is True and note:
        return _r(None, result["reason"] + f"; {note}", norm)
    return result


def _ww_discharge_facts(ctx) -> tuple[list[str], list[str], int]:
    """Данные водоотведения базы для причины «сброс не указан»: (сбросы не в
    водный объект с объёмом — записи extra.water.discharge, приёмник которых
    не водный объект по nvos_application.receiver_kind (то же правило, что в
    заявке и календаре), «тыс. м³/год», и введённый объём в ЦСВ
    extra.water.sewer_volume, «м³/год»; приёмники-водные объекты; число
    записей не в водный объект без объёма)."""
    from ecodoc.core.num import doc, flag, to_decimal
    from ecodoc.development.nvos_application import receiver_kind
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    water = extra.get("water") if isinstance(extra.get("water"), dict) else {}
    to_bodies = flag(water.get("discharge_to_water_bodies"))
    recs = water.get("discharge") if isinstance(water.get("discharge"), list) else []
    sewer, bodies, other = [], [], 0
    for x in recs:
        if not isinstance(x, dict):
            continue
        rec = re.sub(r"\s+", " ", str(x.get("receiver") or "")).strip()
        kind = receiver_kind(rec, to_bodies)
        if kind == "body":
            bodies.append(rec)
            continue
        v = to_decimal(x.get("volume"))
        if v is not None and v > 0:
            sewer.append(f"«{rec or 'приёмник не указан'}»"
                         + ("" if kind == "sewer" else " (приёмник не распознан как водный объект "
                                                       "или сеть)")
                         + f" — {doc(v)} тыс. м³/год")
        else:
            other += 1
    sv = to_decimal(water.get("sewer_volume"))
    if sv is not None and sv > 0:
        sewer.append(f"введённый объём сброса в централизованную систему водоотведения — "
                     f"{doc(sv)} м³/год")
    return sewer, bodies, other


def _ww_by_average(ctx, avg, src, lim, rule, fallback_key, norm, unparsed=()) -> dict:
    """Вывод по среднесуточному сбросу (avg, источник src — sewer_avg_source).

    unparsed — введённые, но не распознанные значения сброса за 1 июля –
    30 июня [(ключ, текст)]: при выводе по запасному значению (сброс за
    истекший календарный год) причина начинается «… не распознан: «…»» при
    любом исходе; «не указан» — только когда поле пусто."""
    if avg is not None and src == fallback_key:
        # за 1 июля – 30 июня не указан: есть только средний сброс за истекший
        # календарный год (примечание 6) — величина другого периода; от порога —
        # обязанность с пометкой (календарь её показывает), меньше — не «не
        # обязательна», а «уточните» (ревью ЗП-8)
        from ecodoc.calendar.engine import SEWER_AVG_LABEL
        shown = f"{avg:g}".replace(".", ",")
        head = ("среднесуточный сброс за 1 июля – 30 июня не распознан: "
                + ", ".join(f"«{raw}» ({SEWER_AVG_LABEL.get(k, k)})" for k, raw in unparsed)
                + " — исправьте ввод (неотрицательное число, м³/сут; дробная часть — запятой, "
                  "тысячи — пробелом)") if unparsed else \
            "среднесуточный сброс за 1 июля – 30 июня не указан"
        mark = (f"{head}; по объёму за истекший "
                f"календарный год (примечание 6 формы декларации) — {shown} м³/сут, а не за 1 июля – "
                f"30 июня (период п. 124): укажите сброс за 1 июля – 30 июня")
        if avg >= lim:
            return _r(True, f"{mark}; при {lim} м³/сут и более декларация обязательна (подаётся до 1 "
                            "ноября на следующий год, пп. 124, 127)", norm)
        return _r(None, f"{mark}: при {lim} м³/сут и более декларация обязательна, при меньшем — "
                        "по желанию абонента", norm)
    if avg is None:
        sewer, bodies, other = _ww_discharge_facts(ctx)
        if sewer:
            return _r(None, "среднесуточный сброс в централизованную систему водоотведения не указан; "
                            "по данным водоотведения есть сброс не в водный объект: " + "; ".join(sewer)
                            + " — это годовой объём, а не среднесуточный сброс за 1 июля – 30 июня "
                              "(период п. 124), на 365 он не делится: укажите среднесуточный сброс за "
                              f"период с 1 июля прошлого по 30 июня текущего года: {rule}", norm)
        extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
        if bodies and not other and not extra.get("ww_declaration"):
            return _r(None, "в данных водоотведения сброса в централизованную систему водоотведения "
                            "нет — только водные объекты: " + ", ".join(f"«{b}»" for b in bodies[:5])
                            + ("…" if len(bodies) > 5 else "")
                            + "; если сточные воды отводятся и в сеть водоканала (абонент ЦСВ), "
                              "укажите среднесуточный сброс за период с 1 июля прошлого по 30 июня "
                              f"текущего года: {rule}; не абонент ЦСВ — декларация не подаётся", norm)
        return _r(None, "среднесуточный сброс в централизованную систему водоотведения не указан — "
                        "укажите его за период с 1 июля прошлого по 30 июня текущего года: "
                        f"{rule}", norm)
    shown = f"{avg:g}".replace(".", ",")
    if avg >= lim:
        return _r(True, f"среднесуточный сброс {shown} м³/сут — не менее {lim}: декларация "
                        "обязательна, подаётся в водоканал до 1 ноября на следующий год "
                        "(пп. 124, 127)", norm)
    return _r(False, f"среднесуточный сброс {shown} м³/сут — менее {lim}: декларация не "
                     "обязательна (абонент вправе подать её по желанию)", norm)


def check(ctx, code: str) -> dict:
    """Применимость одной формы/документа (code — как в реестре форм и devdoc)."""
    cats = _categories(ctx)
    # акт критериев — по дате (ПП № 2398 не действует с 01.09.2026; раньше
    # печатался всегда)
    no_cat = ("категория объекта не задана — укажите её (стройплощадка дольше 6 месяцев "
              f"— III категория, {criteria_note()})")
    low = cats and cats <= {"IV"}
    only = lambda *allowed: bool(cats) and not (cats & set(allowed))      # noqa: E731

    if code == "nvos-application":
        # по КАЖДОМУ объекту без кода: учтённый сосед заявку по новой стройке
        # не отменяет (завод с цехом на учёте + новый объект; ревью Opus В2).
        # Пустая база → None, а не True «заявка нужна», как было до волны A
        # (9b2d813): нет данных ≠ «нужна» — решение зоны Z2 (ЗА-36), вопрос
        # пользователю — ВОПРОСЫ.md В-021 п. 1 (умолчание: «не определено»);
        # выход для пользователя — завести объект
        if not ctx.objects:
            return _r(None, "в базе нет объектов — заведите объект (код НВОС, если он есть; для новой "
                            "стройки — РНС/проект), иначе не сказать, нужна ли заявка",
                      "ст. 69.2 ФЗ-7", objects=[])
        pending, done = _unregistered_objects(ctx), _registered_objects(ctx)
        if not pending:
            return _r(False, "объект уже поставлен на учёт (есть код НВОС) — нужна актуализация сведений, а не заявка",
                      "ст. 69.2 ФЗ-7", objects=[])
        uncertain = []
        if done:
            from ecodoc.core import site_profile
            included = {id(o) for o in site_profile.document_objects(ctx)}
            uncertain = [o for o in pending if id(o) not in included]
            pending = [o for o in pending if id(o) in included]
            if not pending:
                return _r(None, "В базе есть объект на учёте и записи без кода. Проверьте, относятся ли "
                          "они к отдельной площадке или к уже учтённому объекту. Для отдельной площадки "
                          "укажите её реквизиты до подготовки заявки.",
                          "ст. 69.2 ФЗ-7", objects=[])
        reason = "объект не поставлен на учёт — заявка в течение 6 месяцев с начала деятельности"
        if done or len(ctx.objects) > 1:
            reason = ("не поставлены на учёт: " + ", ".join(f"«{x}»" for x in _labels(pending))
                      + " — заявка по каждому такому объекту в течение 6 месяцев с начала деятельности")
            if done:
                reason += ("; уже на учёте: " + ", ".join(_labels(done))
                           + " — по ним заявка не нужна (актуализация сведений)")
        if uncertain:
            reason += ". Дополнительно проверьте, относятся ли к самостоятельным площадкам записи без кода — " + ", ".join(_labels(uncertain))
        return _r(True, reason, "п. 2 ст. 69.2 ФЗ-7, приказ МПР № 633", objects=_labels(pending))
    if code in ("declaration-nvos",):
        done = _registered_objects(ctx)
        if not done:
            # пользователь сам отметил «декларация не требуется» (extra.declaration.
            # no_code = «not_required», вопрос ACC2 / В-068; переключатель в окне и
            # CLI не выведен до ответа): «не требуется» — тогда сервер и CLI ставят
            # штамп, НЕ_ТРЕБУЕТСЯ_ и «не подавайте» в ЧЕКЛИСТ, как у прочих ненужных
            # форм (ЗП-5, П4-17: было None — файлы НЕ_ТРЕБУЕТСЯ_ без штампа, итог
            # «подпишите УКЭП»). Только объектам, которые в базе есть (как в
            # declaration_nvos._out_path): база без объектов — по-прежнему None
            if ctx.objects and _decl_no_code_mode(ctx) == "not_required":
                return _r(False, "объект не поставлен на учёт НВОС; пользователь отметил: "
                                 "декларация не требуется", "ст. 16.4, ст. 69.2 ФЗ-7", objects=[])
            return _r(None, "объект не поставлен на учёт НВОС — сначала заявка о постановке "
                            "на учёт (код объекта), затем декларация", "ст. 69.2 ФЗ-7", objects=[])
        # пообъектно: категория и плата — только по объектам на учёте и только
        # их собственная категория; без неё — «не определено», а не «не требуется»
        # и не «требуется» (до волны A учтённый без категории давал True «объект
        # I–III категории» — у завода с кодом, введённым вручную, и IV категорией
        # плата не вносится; решение зоны Z2 (ЗА-37), вопрос пользователю —
        # ВОПРОСЫ.md В-021 п. 2 (умолчание: «не определено»); выход для
        # пользователя — указать категорию объекта)
        done_cats, no_cat = _registered_categories(ctx, done, cats)
        pending = _unregistered_objects(ctx)
        tail = ("; без кода НВОС: " + ", ".join(f"«{x}»" for x in _labels(pending))
                + " — в декларацию только после постановки на учёт (сначала заявка)") if pending else ""
        if no_cat:
            return _r(None, "категория объекта на учёте " + ", ".join(f"«{x}»" for x in _labels(no_cat))
                            + " не задана — укажите её (по выписке из реестра объектов НВОС): без категории "
                            "не сказать, вносится ли плата" + tail,
                      "ст. 16.4 ФЗ-7", objects=_labels(done))
        if done_cats <= {"IV"}:
            return _r(False, "плата не вносится по объектам только IV категории"
                             + (": " + ", ".join(_labels(done)) if pending else "") + tail,
                      "п. 1 ст. 16.1 ФЗ-7", objects=[])
        reason = "объект I–III категории на учёте — декларация о плате до 10 марта"
        if pending:
            reason = "декларация о плате до 10 марта по объектам на учёте: " + ", ".join(_labels(done)) + tail
        return _r(True, reason, "ст. 16.4 ФЗ-7", objects=_labels(done))
    if code == "pek" and _registered_objects(ctx):
        # отчёт ПЭК — по объектам на учёте и их собственной категории (ЗП-6,
        # H-2 / OBJUI-6 / М5-21): раньше категория объекта без кода (стройка
        # III рядом с офисом IV на учёте) давала True «объект I–III категории»,
        # а отчёт выходил чистовиком с пустым <Код/>. Объект I–III без кода при
        # учётных только IV — «не определено» с причиной «не поставлен на
        # учёт» (отчёт — ЧЕРНОВИК_, умолчание В-068), а не «не требуется».
        # Учтённый объект без категории — «не определено» с просьбой указать
        # категорию, в том числе рядом с учтённым IV: его категория может
        # оказаться I–III (ЗП-9; раньше — «не требуется» и файлы НЕ_ТРЕБУЕТСЯ_).
        # «Не требуется» — только когда категория известна у всех учтённых и
        # это IV (_pek_only_low), как у декларации о плате.
        done, done_cats, no_cat_objs, _waiting = _pek_objects(ctx)
        # пустая строка / строка с одним кодом не по формату — не объект без
        # кода: в хвост не идёт, к причине — просьба удалить её (_blank_note)
        pending = [o for o in _unregistered_objects(ctx) if not _blank_kind(o)]
        blank = _blank_note(ctx)
        tail = ("; без кода НВОС: " + ", ".join(f"«{x}»" for x in _labels(pending))
                + " — в отчёт ПЭК только после постановки на учёт (сначала заявка)") if pending else ""
        tail += f"; {blank}" if blank else ""
        norm = "п. 1 ст. 67 ФЗ-7, приказы МПР № 109, № 173"
        if done_cats - {"IV"}:
            reason = "объект I–III категории — программа ПЭК и ежегодный отчёт (до 25 марта)"
            if pending:
                reason = ("ежегодный отчёт ПЭК (до 25 марта) по объектам на учёте: "
                          + ", ".join(_labels(done)) + tail)
            return _r(True, reason, norm, objects=_labels(done))
        why = pek_unregistered_reason(ctx)
        if why:
            return _r(None, why + "; после постановки на учёт объекта I–III категории — "
                                  "ежегодный отчёт ПЭК (до 25 марта)",
                      "п. 1 ст. 67, ст. 69.2 ФЗ-7", objects=_labels(done))
        if not _pek_only_low(done_cats, no_cat_objs):
            return _r(None, "категория объекта на учёте "
                            + ", ".join(f"«{x}»" for x in _labels(no_cat_objs or done))
                            + " не задана — укажите её (по выписке из реестра объектов НВОС): без "
                              "категории не сказать, нужен ли отчёт ПЭК" + tail,
                      "ст. 67 ФЗ-7", objects=_labels(done))
        # отчёт ПЭК подаётся по объектам на учёте — они IV категории; о
        # программе ПЭК здесь утверждается, только когда категория известна у
        # всех объектов базы (иначе применимость программы — «не определено»,
        # и текст отчёта ей не противоречит: «зависит от категории «…»»)
        unknown = _without_category(ctx)
        if not unknown:
            return _r(False, "для объектов IV категории программа и отчёт ПЭК не требуются" + tail,
                      "п. 2 ст. 67 ФЗ-7", objects=[])
        return _r(False, "для объектов IV категории на учёте отчёт ПЭК не требуется" + tail
                         + "; нужна ли программа ПЭК — зависит от категории "
                         + ", ".join(f"«{x}»" for x in _labels(unknown))
                         + (" (не задана — укажите её)" if len(unknown) == 1
                            else " (не заданы — укажите их)"),
                  "п. 2 ст. 67 ФЗ-7", objects=[])
    if code in ("pek", "pek-program"):
        if not cats:
            return _r(None, no_cat, "ст. 67 ФЗ-7")
        if low:
            # «не требуется» — только когда категория задана у каждого объекта
            # и это IV: объект без категории рядом с объектом IV может
            # оказаться I–III (ЗП-9; раньше — «не требуется» по одному IV);
            # общее правило — _by_category (так же НДВ, НМУ, ПНООЛР, ДВОС)
            return _by_category(ctx, code, _r(False, "для объектов IV категории программа и отчёт ПЭК "
                                                     "не требуются", "п. 2 ст. 67 ФЗ-7"),
                                "ст. 67 ФЗ-7")
        # отчёт ПЭК подаётся в ЛКПП по объекту НВОС, поставленному на учёт (как
        # декларация): ни одного объекта с кодом — «не определено» до постановки
        # на учёт (ЗП-5, П4-R4: две стройплощадки без кода давали True, и
        # отчёт без кода выходил чистовиком; умолчание — вопрос В-068). Причина —
        # core/nvos.no_code_reason, та же, что у ЧЕРНОВИК_ отчёта. Программа ПЭК
        # (pek-program) разрабатывается и до постановки на учёт — как была
        if code == "pek":
            from ecodoc.core import nvos
            why = nvos.no_code_reason(ctx, "pek")
            if why:
                return _r(None, why + "; после постановки на учёт объекта I–III категории — "
                                      "ежегодный отчёт ПЭК (до 25 марта)",
                          "п. 1 ст. 67, ст. 69.2 ФЗ-7")
        return _r(True, "объект I–III категории — программа ПЭК и ежегодный отчёт (до 25 марта)",
                  "п. 1 ст. 67 ФЗ-7, приказы МПР № 109, № 173")
    if code == "pnoolr":
        if not cats:
            return _r(None, no_cat, "ст. 18 ФЗ-89")
        if only("I", "II"):
            st = FZ89_ST18
            if "III" in cats:
                return _by_category(ctx, code, _r(
                    False, "нормативы образования отходов и лимиты разрабатываются только для "
                           "объектов I–II категорий; для III категории — отчётность об отходах в "
                           "составе отчёта ПЭК (документ можно выпустить как расчётно-справочный)",
                    f"пп. {st['develop'][3:]}, {st['iii'][3:]} ст. 18 {FZ89}"), "ст. 18 ФЗ-89")
            # IV категория — п. 6 ст. 18 (раньше «пп. 2, 5» — пункт III категории)
            return _by_category(ctx, code, _r(
                False, "нормативы образования отходов и лимиты разрабатываются только для "
                       "объектов I–II категорий; для объектов IV категории нормативы и "
                       "отчётность об отходах не требуются (документ можно выпустить как "
                       "расчётно-справочный)",
                f"пп. {st['develop'][3:]}, {st['iv'][3:]} ст. 18 {FZ89}"), "ст. 18 ФЗ-89")
        return _r(True, "объект I/II категории — НООЛР (для I — в составе КЭР, для II — в ДВОС)", "ст. 18 ФЗ-89")
    if code == "dvos":
        if not cats:
            return _r(None, no_cat, "ст. 31.2 ФЗ-7")
        if only("II"):
            return _by_category(ctx, code, _r(False, "декларация о воздействии подаётся только по "
                                                     "объектам II категории",
                                              "ст. 31.2 ФЗ-7, приказ МПР № 117"), "ст. 31.2 ФЗ-7")
        return _r(True, "объект II категории — ДВОС", "ст. 31.2 ФЗ-7")
    if code == "plarn":
        extra = ctx.extra if isinstance(ctx.extra, dict) else {}
        prof = extra.get("profile") if isinstance(extra.get("profile"), dict) else {}
        if extra.get("plarn") or prof.get("has_oil"):
            return _r(True, "на объекте обращаются нефть/нефтепродукты", "ПП РФ № 2451")
        if extra.get("plarn") is False or prof.get("has_oil") is False:
            return _r(False, "нефть и нефтепродукты на объекте не обращаются (по данным площадки)",
                      "ПП РФ № 2451")
        # «данных нет» — не «не требуется»: котельная на мазуте, АЗС, склад ГСМ
        return _r(None, "план ЛАРН нужен при добыче, хранении, перевалке, транспортировке нефти и "
                        "нефтепродуктов выше порогов — сведений об этом в базе нет, проверьте",
                  "ПП РФ № 2451")
    if code in ("ndv", "nmu", "air-inventory", "2tp-air"):
        if code == "2tp-air":
            return _tp2_air(ctx)
        if not cats:
            return _r(None, no_cat, "ст. 22 ФЗ-96")
        if low:
            return _by_category(ctx, code, _r(False, "для объектов IV категории инвентаризация, НДВ и "
                                                     "план НМУ не требуются", "ст. 22 ФЗ-96"),
                                "ст. 22 ФЗ-96")
        if code == "ndv" and cats <= {"III"}:
            return _r(True, "объект III категории — НДВ только для радиоактивных, высокотоксичных, "
                            "канцерогенных, мутагенных веществ (I–II класс опасности)", "п. 4 ст. 22 ФЗ-7")
        return _r(True, "объект I–III категории со стационарными источниками", "ст. 22 ФЗ-96, приказ МПР № 871")
    if code == "2tp-water":
        return _tp2_water(ctx)
    if code == "nds":
        extra = ctx.extra if isinstance(ctx.extra, dict) else {}
        water = extra.get("water") if isinstance(extra.get("water"), dict) else None
        if _has_water_use(ctx):
            return _r(True, "есть водопользование", "приказ Росстата № 445")
        if water is not None:
            return _r(False, "нет забора воды из водных объектов и сбросов в них (водоснабжение и "
                             "канализация по договору) — не требуется",
                      "приказ Росстата № 445; ст. 22 ФЗ-7")
        return _r(None, "сведений о водопользовании в базе нет — при собственной скважине или выпуске "
                        "в водный объект нужны НДС и 2-ТП (водхоз); заполните вкладку «Сбросы»",
                  "приказ Росстата № 445")
    if code == "4-oos":
        return _oos4(ctx)
    if code == "cadastre-spb":
        spb, why = _region_detail(ctx)
        if spb is None:
            return _r(None, "регион объекта не определён" + (f": {why}" if why else ""),
                      "распоряжение КПООС СПб № 87-р")
        tail = f" ({why})" if why else ""          # неучтённые признаки — не молча (ЗА-39)
        if not spb:
            return _r(False, "объект не в Санкт-Петербурге" + tail, "распоряжение КПООС СПб № 87-р")
        return _r(True, "объект в Санкт-Петербурге — сведения в кадастр отходов до 31 марта" + tail,
                  "распоряжение КПООС СПб № 87-р")
    if code == "waste-report-iii":
        return _r(False, "отдельная отчётность для объектов III категории/МСП отменена — сведения об "
                         "отходах входят в отчёт ПЭК", f"{FZ89_ST18['iii']} ст. 18 {FZ89}")
    if code == "ww-declaration":
        return _ww_declaration(ctx)
    if code == "waste-passport":
        if any(1 <= int(w.hazard_class or 5) <= 4 for w in ctx.wastes):
            return _r(True, "есть отходы I–IV класса — паспорта обязательны", "ст. 14 ФЗ-89, приказ МПР № 286")
        return _r(False, "отходов I–IV класса нет — паспорта не требуются (для V класса — подтверждение класса)",
                  "ст. 14 ФЗ-89")
    if code == "oos":
        return _r(None, "раздел ООС — проектный документ; выпускается по заказу на проектирование, "
                        "для действующей стройки с готовым ООС не нужен", "ПП РФ № 87")
    if code in ("waste-movement", "2tp-waste", "waste-inventory", "tu-waste", "hazard-class",
                "waste-composition"):
        if not ctx.wastes:
            return _r(None, "в базе нет отходов", "ФЗ-89")
        return _r(True, "на объекте образуются отходы", "ФЗ-89")
    return _r(None, "", "")


def check_all(ctx) -> dict:
    from ecodoc.core import registry
    registry.load_all()
    codes = list(registry.all_reports()) + ["waste-composition"]
    return {c: check(ctx, c) for c in codes}


def warning_for(ctx, code: str) -> str:
    """Строка-предупреждение для ответа генератора («» — документ уместен)."""
    r = check(ctx, code)
    if r["applicable"] is False:
        return f"для этого объекта документ не требуется: {r['reason']} ({r['norm']})"
    if r["applicable"] is None and r["reason"]:
        return f"применимость не определена: {r['reason']}"
    return ""
