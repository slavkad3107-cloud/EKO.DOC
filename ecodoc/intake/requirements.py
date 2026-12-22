"""Требования форм к данным и документам: что нужно, чтобы форма собралась.

Декларативный реестр. Для каждой формы:
  fields — какие поля контекста обязательны (путь + человекочитаемое имя);
  docs   — какие входящие документы обычно нужны (для подсказки «что донести»).

Используется командой `ecodoc intake` для отчёта о полноте.
"""
from __future__ import annotations

from decimal import Decimal

from ecodoc.core.models import ReportContext

# Общие реквизиты, без которых не собирается ни одна форма.
# Третий элемент (необязательный) — КОНКРЕТНЫЙ вопрос пользователю, если поля
# нет в документах: «только конкретно, что вводить надо запрашивать» (ТЗ).
_BASE_FIELDS = [
    ("organization.name", "наименование организации",
     "Введите полное наименование организации, как в ЕГРЮЛ"),
    ("organization.inn", "ИНН",
     "Введите ИНН: 10 цифр у юридического лица, 12 у ИП"),
    ("organization.oktmo", "ОКТМО",
     "Введите ОКТМО места внесения платы — 8 или 11 цифр "
     "(рядом есть кнопка «Определить по адресу»)"),
    ("period.year", "отчётный год", "Введите отчётный год, например 2025"),
]
_BASE_DOCS = ["карточка организации / выписка ЕГРЮЛ",
              "свидетельство о постановке объекта НВОС на учёт"]

REQUIREMENTS: dict[str, dict] = {
    "declaration-nvos": {
        "fields": _BASE_FIELDS + [("objects", "объект(ы) НВОС"),
                                  ("pollutants|wastes", "массы выбросов/сбросов/отходов")],
        "docs": _BASE_DOCS + [
            "разрешительные документы (НДВ/НДС/лимиты) или декларация о воздействии",
            "данные учёта выбросов/сбросов за год",
            "акты передачи отходов на размещение (полигон)",
            "платёжные поручения по авансовым платежам (для зачёта)",
        ],
    },
    "waste-movement": {
        "fields": _BASE_FIELDS + [("wastes", "позиции отходов (ФККО) с массами")],
        "docs": _BASE_DOCS + [
            "паспорта отходов I–IV класса",
            "акты/справки об утилизации, обезвреживании, размещении",
            "договоры с транспортировщиками и операторами",
        ],
    },
    "waste-report-iii": {
        "fields": _BASE_FIELDS + [("wastes", "позиции отходов (ФККО) с массами")],
        "docs": _BASE_DOCS + [
            "акты/справки о передаче отходов (с ИНН и лицензией получателя)",
        ],
    },
    "pek": {
        "fields": _BASE_FIELDS + [("objects", "объект(ы) НВОС"),
                                  ("extra.pek", "программа/результаты ПЭК")],
        "docs": _BASE_DOCS + [
            "программа ПЭК (утверждённая)",
            "протоколы КХА аккредитованной лаборатории за год",
        ],
    },
    # Любой из трёх видов затрат п. 4 Указаний: у организации, оказывающей
    # специализированные услуги, все затраты — в графах услуг (п. 11), а форму
    # сдают и при одной оплате услуг сторонним организациям. Нужна ли оплата
    # услуг для порога при затратах не больше 100 тыс. руб., а при одной
    # оплате услуг — текущие затраты и услуги: условные пункты в check()
    # (oos4.threshold_state, та же логика, что у применимости).
    "4-oos": {
        "fields": _BASE_FIELDS + [
            ("extra.oos4.costs|extra.oos4.services|extra.oos4.paid_services",
             "текущие затраты на ООС, специализированные услуги или оплата услуг "
             "сторонним организациям (вкладка «Отчётность» → «Общая»)")],
        # п. 10 Указаний к форме (одинаков в приказах Росстата № 346 и № 382):
        # данные — из первичного учёта, в том числе акты приёмки выполненных
        # работ (оказанных услуг) и данные бухгалтерского и кадрового учёта
        # по заработной плате. Строки платы за НВОС в форме нет, п. 17:
        # бюджетные платежи за НВОС в оплате услуг не отражаются. Номера граф
        # не пишутся — они зависят от редакции бланка (отчётного года).
        "docs": _BASE_DOCS + [
            "данные бухгалтерии о текущих затратах на ООС за год",
            "акты приёмки выполненных работ (оказанных услуг) сторонних "
            "организаций — для оплаты услуг природоохранного назначения",
            "данные бухгалтерского и кадрового учёта о зарплате работников, "
            "занятых охраной окружающей среды",
        ],
    },
    "2tp-waste": {
        "fields": _BASE_FIELDS + [("wastes", "движение отходов за год")],
        "docs": _BASE_DOCS + ["журнал учёта отходов (пр. №1028)",
                              "акты передачи отходов"],
    },
    "2tp-air": {
        "fields": _BASE_FIELDS + [("pollutants", "выбросы за год")],
        "docs": _BASE_DOCS + ["инвентаризация выбросов / том НДВ",
                              "данные учёта работы ГОУ"],
    },
    "2tp-water": {
        "fields": _BASE_FIELDS + [("extra.water", "блок водоучёта")],
        "docs": _BASE_DOCS + ["журналы учёта водопотребления/водоотведения",
                              "договор водопользования / решение"],
    },
    "cadastre-spb": {
        "fields": _BASE_FIELDS + [("wastes", "движение отходов за год")],
        "docs": _BASE_DOCS + ["акты передачи отходов (по каждому получателю)"],
    },
}


def _get_path(ctx: ReportContext, path: str):
    cur = ctx
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            cur = getattr(cur, part, None)
        if cur is None:
            return None
    return cur


def _filled(val) -> bool:
    if val is None:
        return False
    if isinstance(val, (list, dict, str)):
        return bool(val)
    if isinstance(val, (int, Decimal)):
        return val != 0
    return True


def check(ctx: ReportContext, form: str) -> tuple[list[str], list[str]]:
    """Вернуть (чего не хватает в данных, какие документы обычно нужны)."""
    req = REQUIREMENTS.get(form)
    if not req:
        # не молчим: пустой ответ читался как «данных достаточно», и опечатка
        # в коде формы выглядела как готовность к сдаче
        return [f"требования к форме «{form}» в программе не описаны — "
                f"проверьте комплектность вручную"], []
    missing = []
    # у части полей задан третий элемент — вопрос пользователю; старые
    # двухэлементные записи продолжают работать
    for path, label, *_q in req["fields"]:
        # "a|b" — достаточно любого из
        if any(_filled(_get_path(ctx, p)) for p in path.split("|")):
            continue
        missing.append(label)
    if form == "4-oos":
        missing += _oos4_missing(ctx)
    return missing, docs_needed(ctx, req["docs"])


OOS4_PAID_LABEL = ("оплата услуг природоохранного назначения сторонним организациям "
                   "(для порога п. 4)")


def _oos4_costs_label() -> str:
    """Пункт перечня «текущие затраты и специализированные услуги» с местом
    ввода словами окна (reports/oos4.INPUT_PLACE)."""
    from ecodoc.reports.oos4.report import INPUT_PLACE
    return ("текущие затраты на охрану окружающей среды и специализированные "
            f"услуги (тыс. руб.) — {INPUT_PLACE}")


def _oos4_missing(ctx: ReportContext) -> list[str]:
    """Условные пункты 4-ОС по порогу п. 4 (reports/oos4.threshold_state —
    одна логика с применимостью): порог не определён — либо суммы не
    разобраны как числа (исправить ввод; ячейки — местом в бланке, не ключом
    базы), либо при затратах не больше 100 тыс. руб. не задана оплата услуг
    сторонним организациям, либо задана одна оплата услуг (не больше 100), а
    текущие затраты и специализированные услуги не вводились — их и просим.
    Ничего не введено — о том уже говорит основной пункт перечня."""
    from ecodoc.reports.oos4.report import OOS4, threshold_state
    state, _reason = threshold_state(ctx)
    if state is not None:
        return []
    rep = OOS4(ctx)
    bad = rep.bad_fields()
    if bad:
        shown = ", ".join(f"{rep.where(p)} «{raw}»" for p, raw in bad)
        return [f"суммы 4-ОС цифрами в тыс. руб. (не разобраны: {shown})"]
    if rep.entered() and not rep.paid_services_given():
        return [OOS4_PAID_LABEL]
    if rep.paid_services_given() and not rep.entered():
        return [_oos4_costs_label()]
    return []


_DOC_EGRUL = "карточка организации / выписка ЕГРЮЛ"
_DOC_EMISSION_LOG = "данные учёта выбросов/сбросов за год"
_DOC_INVENTORY = "инвентаризация выбросов / том НДВ"


def _requisites_filled(ctx: ReportContext) -> bool:
    """ИНН, ОГРН(ИП), адрес и руководитель уже в базе — карточку/ЕГРЮЛ не просим."""
    o = ctx.organization
    return all(str(getattr(o, f, "") or "").strip()
               for f in ("inn", "ogrn", "address", "director_name"))


def _emissions_from_docs(ctx: ReportContext) -> bool:
    """Вещества с массами уже извлечены из ООС/инвентаризации/НДВ."""
    return any(_filled(getattr(p, "mass_norm", None)) or _filled(getattr(p, "mass_fact", None))
               for p in (ctx.pollutants or []))


def docs_needed(ctx: ReportContext, docs: list[str]) -> list[str]:
    """Список документов «что подготовить» с учётом того, что УЖЕ есть в базе:
    реквизиты заполнены → карточку/ЕГРЮЛ не требуем; массы выбросов взяты из
    ООС/инвентаризации → просим не документ, а подтверждение журналом учёта.
    Замечание эколога 08.09: «не требовать то, что уже заполнено»."""
    out: list[str] = []
    for d in docs:
        if d == _DOC_EGRUL and _requisites_filled(ctx):
            continue
        if d in (_DOC_EMISSION_LOG, _DOC_INVENTORY) and _emissions_from_docs(ctx):
            src = {str(getattr(p, "source", "") or "").strip() for p in ctx.pollutants}
            src.discard("")
            where = ", ".join(sorted(src)) if src else "ООС/инвентаризации"
            d = (f"учёт выбросов: массы взяты из {where} — подтвердите журналом "
                 f"учёта выбросов (пр. МПР № 871) за отчётный год")
            if d in out:
                continue
        out.append(d)
    return out


def check_all(ctx: ReportContext) -> dict[str, list[str]]:
    """{форма: [чего не хватает]} по всем формам сразу."""
    return {form: check(ctx, form)[0] for form in REQUIREMENTS}
