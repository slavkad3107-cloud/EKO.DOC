"""Форма № 4-ОС «Сведения о текущих затратах на охрану окружающей среды».

Статистическая форма Росстата (ОКУД 0609030). С отчёта за 2026 год — по
приказу Росстата от 13.07.2026 № 382 (раздел в конце); отчёт за 2025 год —
по бланку, утверждённому приказом Росстата от 22.07.2025 № 346
(приложение № 2; вводится с отчёта за 2025 год);
изменения в Указания по заполнению — приказы Росстата от 10.10.2025 № 566
и от 19.12.2025 № 734 (оба указаны на титуле бланка альбома форм 2026 г.).
Годовая, сдаётся с 1-го рабочего дня по 25 января после отчётного периода
в территориальный орган Росстата по месту фактического осуществления
деятельности (п. 2, п. 4 Указаний). Данные здесь **денежные** — программа
берёт их из ``ctx.extra['oos4']``, куда их вносит эколог по данным
бухгалтерии (вкладка «Отчётность» → «Общая»).

Что поменяли приказы-изменения:

* № 566 (10.10.2025) — п. 4 Указаний изложен заново + сноска 2: круг
  респондентов. Форму сдают юрлица без ОП, каждое обособленное подразделение
  (ОП — по ст. 11 НК РФ, стационарные рабочие места на срок > 1 мес) и ИП,
  имеющие природоохранные фонды/мероприятия/объекты НВОС, **при наличии
  текущих затрат на ООС и (или) оплаты услуг природоохранного назначения
  более 100 тыс. руб. в год независимо от категории объекта НВОС; виды
  затрат при этом не суммируются**. ОП за пределами РФ не отчитываются;
  филиалы иностранных организаций — как юрлица.
* № 734 (19.12.2025) — п. 12 Указаний: по строке 04 не учитываются затраты
  (оплата услуг) и выручка по кодам ОКВЭД 2 38.21.1, 38.31, 38.32.x
  (т.е. у самих операторов по обработке/утилизации отходов), по строке 07 —
  по кодам 01.70.3–01.70.7, 02.10.1/02.10.2, 02.40.1, 03.21, 03.22
  (охотхозяйства, лесопитомники, рыбоводство).

Структура бланка: одна таблица «Выполнение работ по охране окружающей
среды, тысяча рублей», строки 01…10 (01 — «Охрана окружающей среды – всего»
= сумма строк 02–10 по всем графам, далее отдельная строка «в том числе:»),
графы А/Б, затем два блока по 8 граф: «Для собственных нужд (кроме
предоставления специализированных природоохранных услуг)» (гр. 3–10)
и «Специализированные природоохранные услуги» (гр. 11–18). По XML-шаблону
системы сбора (4-ОС_01.xml, version 22-12-2025) все числовые ячейки строк
01–10 имеют формат N(18,0) — целые тысячи рублей; данные без НДС (п. 10).

Программа заполняет графы «всего» (гр. 3 и 11); расшифровочные графы
(за счёт собственных средств, материальные затраты, оплата труда, оплата
услуг, капремонт, выручка от побочной продукции, амортизация) остаются
пустыми — их эколог заполняет вручную, если ведёт такой учёт. Оплата услуг
сторонним организациям, введённая одной суммой по стр. 01 (для порога п. 4),
в таблицу не ставится (без строк 02–10 это нарушило бы контроль 1) — она
печатается справочной строкой под таблицей, а validate() при сумме больше
100 тыс. руб. (при любых текущих затратах) говорит «форма сдаётся,
распределите по строкам гр. 7», добавляя, что без распределения не
выполняется контроль 11, если иначе гр. 3 и первая графа услуг стр. 01 меньше
100; меньшая сумма при форме, сдаваемой по затратам, — «не перенесена,
распределите». Ручной ввод,
который не разбирается как число, не становится нулём: OOS4.bad_fields() и
ошибка в validate(); порог (threshold_state) по таким суммам не решается.

Платы за НВОС в действующей форме НЕТ (она в декларации о плате).

Редакция по приказу Росстата от 13.07.2026 № 382 (приложение № 2)
------------------------------------------------------------------

Приказ № 382 утверждает новую форму 4-ОС (ОКУД 0609030) «начиная с отчетного
периода за 2026 год» (п. 2 приказа) и вступает в силу 01.01.2027 (п. 5);
по приложению № 5 с этой даты утрачивают силу абз. 2–4 п. 1 приказа № 346,
приказы № 566 и № 734. Поэтому редакция бланка выбирается по отчётному году
(``edition_for``): отчёт за 2025 год и ранее — бланк № 346 (как выше), за
2026 год и далее (и при неизвестном годе) — бланк № 382. Источники (сверено
26.11.2026): https://www.consultant.ru/document/cons_doc_LAW_539773/ (таблица,
контроли, Указания) и https://pravo.ppt.ru/prikaz/rosstat/n-382-344891.

Что изменилось в № 382:

* графы амортизационных отчислений нет: два блока по 7 граф — «Для
  собственных нужд» (гр. 3–9) и «Специализированные природоохранные услуги»
  (гр. 10–16); программа заполняет графы «всего» (гр. 3 и 10);
* «Оплата услуг природоохранного назначения сторонним организациям»,
  «Выручка (поступления) от продажи побочной продукции, полученной в ходе
  природоохранной деятельности»;
* 22 контроля вместо 23 (контроль 11: гр. 3 или гр. 7 или гр. 10 или
  гр. 14 по стр. 01 ≥ 100);
* п. 12 Указаний: из перечня ОКВЭД 2 по строке 04 исключён код 38.32.1;
  перечень по строке 07 прежний;
* титул: «Об утверждении формы от 13.07.2026 № 382», изменений нет.

Строки 01–10 и порог п. 4 (более 100 тыс. руб., виды затрат не суммируются)
не изменились. Подзаголовок второго блока в тексте приказа — «Из гр. 11
состав текущих затрат по основным видам» (остаток бланка № 346, хотя «всего»
услуг теперь гр. 10) — печатается дословно. Формат N(18,0) взят из
XML-шаблона 22-12-2025 (редакция № 346); для № 382 шаблона ещё нет — целые
тысячи рублей по п. 10 Указаний. Официального бланка и XML-шаблона по № 382
в альбоме форм Росстата на 26.11.2026 нет: когда альбом на 2027 г. появится —
сверить бланк, шаблон и подзаголовок «Из гр. 11/10».
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from ecodoc.core.forms_norms import NORMS
from ecodoc.core.models import Issue
from ecodoc.core.registry import register
from ecodoc.render import xlsx
from ecodoc.reports.base import Report

ORDER_346 = "№ 346"
ORDER_APPROVED = "от 22.07.2025 № 346"
ORDERS_CHANGES = ("от 10.10.2025 № 566", "от 19.12.2025 № 734")
DEADLINE = "с 1-го рабочего дня по 25 января после отчетного периода"


THRESHOLD_THOUSANDS = Decimal("100")





LINES = [
    ("02", "охрана атмосферного воздуха и предотвращение изменения климата",
     "air"),
    ("03", "обращение со сточными водами", "water"),
    ("04", "обращение с отходами", "waste"),
    ("05", "защита и экологическая реабилитация земель, поверхностных "
           "и подземных водных объектов", "land"),
    ("06", "снижение шумового и вибрационного воздействия", "noise"),
    ("07", "сохранение биоразнообразия и охрана природных территорий", "bio"),
    ("08", "радиационная безопасность окружающей среды (за исключением мер "
           "по предотвращению аварий и катастроф)", "radiation"),
    ("09", "научно-исследовательская деятельность и разработки в области "
           "охраны окружающей среды", "science"),
    ("10", "другие направления деятельности в области охраны окружающей "
           "среды", "other"),
]
LINE_TOTAL_NAME = "Охрана окружающей среды – всего"



OKVED_EXCLUDED = {
    "04": ("38.21.1", "38.31", "38.32.1", "38.32.2", "38.32.3", "38.32.4",
           "38.32.5"),
    "07": ("01.70.3", "01.70.4", "01.70.5", "01.70.6", "01.70.7", "02.10.1",
           "02.10.2", "02.40.1", "03.21", "03.22"),
}





COLS_OWN = [
    ("3", "Текущие (эксплуатационные) затраты за год: всего"),
    ("4", "Текущие (эксплуатационные) затраты за год: из них за счет "
          "собственных средств"),
    ("5", "Из гр. 3 состав текущих затрат по основным видам: материальные "
          "затраты"),
    ("6", "Из гр. 3 состав текущих затрат по основным видам: затраты на "
          "оплату труда и отчисления на социальные нужды"),
    ("7", "Оплата услуг природоохранного назначения"),
    ("8", "Затраты на капитальный ремонт основных фондов по охране "
          "окружающей среды"),
    ("9", "Выручка (поступления) от продажи побочной продукции"),
    ("10", "Амортизационные отчисления на восстановление основных фондов "
           "по охране окружающей среды"),
]
COLS_SERVICES = [
    ("11", "Текущие (эксплуатационные) затраты за год: всего"),
    ("12", "Текущие (эксплуатационные) затраты за год: из них за счет "
           "собственных средств"),
    ("13", "Из гр. 11 состав текущих затрат по основным видам: материальные "
           "затраты"),
    ("14", "Из гр. 11 состав текущих затрат по основным видам: затраты на "
           "оплату труда и отчисления на социальные нужды"),
    ("15", "Оплата услуг природоохранного назначения"),
    ("16", "Затраты на капитальный ремонт основных фондов по охране "
           "окружающей среды"),
    ("17", "Выручка (поступления) от продажи побочной продукции"),
    ("18", "Амортизационные отчисления на восстановление основных фондов "
           "по охране окружающей среды"),
]



CONTROLS = [
    "1. стр. 01 = стр. 02 + … + стр. 10 для всех граф",
    "2–5. гр. 4 ≤ гр. 3; гр. 5 ≤ гр. 3; гр. 6 ≤ гр. 3; гр. 5 + гр. 6 ≤ гр. 3 "
    "по всем строкам",
    "6–9. гр. 12 ≤ гр. 11; гр. 13 ≤ гр. 11; гр. 14 ≤ гр. 11; "
    "гр. 13 + гр. 14 ≤ гр. 11 по всем строкам",
    "10. ∑ граф 3, 7, 8, 9, 10, 11, 15, 16, 17, 18 по стр. 01 ≠ 0",
    "11. гр. 3 или гр. 7 или гр. 11 или гр. 15 по стр. 01 ≥ 100",
    "12–15 (предупредительные). гр. 3 ≠ гр. 7; гр. 11 ≠ гр. 15; "
    "гр. 3 – (гр. 5 + гр. 6) ≠ гр. 7; гр. 11 – (гр. 13 + гр. 14) ≠ гр. 15",
    "16–23 (предупредительные). гр. 3…10 ≠ гр. 11…18 попарно по всем строкам",
]










def approved_act(npa: str) -> tuple[str, str]:
    """(дата «ДД.ММ.ГГГГ», номер) первого акта «от ДД.ММ.ГГГГ № N» в строке
    реестра норм; не разобрать — ('', '')."""
    m = re.search(r"от\s+(\d{2}\.\d{2}\.\d{4})\s+№\s*(\d+)",
                  re.sub(r"\s+", " ", str(npa or "")))
    return (m.group(1), m.group(2)) if m else ("", "")


_DATE_382, _NUM_382 = approved_act(NORMS["4-oos"]["npa"])
ORDER_382 = f"№ {_NUM_382}"
ORDER_APPROVED_382 = f"от {_DATE_382} {ORDER_382}"
COLS_OWN_382 = [
    ("3", "Текущие (эксплуатационные) затраты за год: всего"),
    ("4", "Текущие (эксплуатационные) затраты за год: из них за счет "
          "собственных средств"),
    ("5", "Из гр. 3 состав текущих затрат по основным видам: материальные "
          "затраты"),
    ("6", "Из гр. 3 состав текущих затрат по основным видам: затраты на "
          "оплату труда и отчисления на социальные нужды"),
    ("7", "Оплата услуг природоохранного назначения сторонним организациям"),
    ("8", "Затраты на капитальный ремонт основных фондов по охране "
          "окружающей среды"),
    ("9", "Выручка (поступления) от продажи побочной продукции, полученной "
          "в ходе природоохранной деятельности"),
]




COLS_SERVICES_382 = [
    ("10", "Текущие (эксплуатационные) затраты за год: всего"),
    ("11", "Текущие (эксплуатационные) затраты за год: из них за счет "
           "собственных средств"),
    ("12", "Из гр. 11 состав текущих затрат по основным видам: материальные "
           "затраты"),
    ("13", "Из гр. 11 состав текущих затрат по основным видам: затраты на "
           "оплату труда и отчисления на социальные нужды"),
    ("14", "Оплата услуг природоохранного назначения сторонним организациям"),
    ("15", "Затраты на капитальный ремонт основных фондов по охране "
           "окружающей среды"),
    ("16", "Выручка (поступления) от продажи побочной продукции, полученной "
           "в ходе природоохранной деятельности"),
]



CONTROLS_382 = [
    "1. стр. 01 = стр. 02 + … + стр. 10 для всех граф",
    "2–5. гр. 4 ≤ гр. 3; гр. 5 ≤ гр. 3; гр. 6 ≤ гр. 3; гр. 5 + гр. 6 ≤ гр. 3 "
    "по всем строкам",
    "6–9. гр. 11 ≤ гр. 10; гр. 12 ≤ гр. 10; гр. 13 ≤ гр. 10; "
    "гр. 12 + гр. 13 ≤ гр. 10 по всем строкам",
    "10. ∑ граф 3, 7, 8, 9, 10, 14, 15, 16 по стр. 01 ≠ 0",
    "11. гр. 3 или гр. 7 или гр. 10 или гр. 14 по стр. 01 ≥ 100",
    "12–15 (предупредительные). гр. 3 ≠ гр. 7; гр. 10 ≠ гр. 14; "
    "гр. 3 – (гр. 5 + гр. 6) ≠ гр. 7; гр. 10 – (гр. 12 + гр. 13) ≠ гр. 14",
    "16–22 (предупредительные). гр. 3…9 ≠ гр. 10…16 попарно по всем строкам",
]




OKVED_EXCLUDED_382 = {
    "04": ("38.21.1", "38.31", "38.32.2", "38.32.3", "38.32.4", "38.32.5"),
    "07": OKVED_EXCLUDED["07"],
}




EDITIONS: dict[int, dict] = {
    2025: {
        "order": ORDER_346,
        "order_approved": ORDER_APPROVED,
        "orders_changes": ORDERS_CHANGES,
        "respondents": "Предоставляют: юридические лица и физические "
                       "лица, занимающиеся предпринимательской "
                       "деятельностью без образования юридического "
                       "лица (индивидуальные предприниматели), "
                       "осуществляющие природоохранную деятельность "
                       "— территориальному органу Росстата в субъекте "
                       "Российской Федерации",
        "cols_own": COLS_OWN,
        "cols_services": COLS_SERVICES,
        "controls": CONTROLS,
        "okved_excluded": OKVED_EXCLUDED,
        "threshold_cite": "п. 4 Указаний (ред. приказа Росстата от "
                          "10.10.2025 № 566)",
        "okved_cite": "п. 12 Указаний в ред. приказа Росстата от "
                      "19.12.2025 № 734",
        "control11": "гр. 3 или 7 или 11 или 15 по стр. 01 ≥ 100",
        "threshold_note": "Порог респондента (п. 4 Указаний, ред. приказа "
                          "№ 566): текущие затраты и (или) оплата услуг "
                          "природоохранного назначения более 100 тыс. руб. "
                          "в год, виды затрат не суммируются. Данные без "
                          "НДС (п. 10).",
    },
    2026: {
        "order": ORDER_382,
        "order_approved": ORDER_APPROVED_382,
        "orders_changes": (),




        "respondents": "Предоставляют: юридические лица и физические "
                       "лица, занимающиеся предпринимательской "
                       "деятельностью без образования юридического "
                       "лица (индивидуальные предприниматели), "
                       "осуществляющие природоохранную деятельность "
                       "(полный перечень категорий респондентов приведен "
                       "в указаниях по заполнению формы федерального "
                       "статистического наблюдения) — территориальному "
                       "органу Росстата в субъекте Российской Федерации",
        "cols_own": COLS_OWN_382,
        "cols_services": COLS_SERVICES_382,
        "controls": CONTROLS_382,
        "okved_excluded": OKVED_EXCLUDED_382,
        "threshold_cite": f"п. 4 Указаний (приказ Росстата {ORDER_APPROVED_382})",
        "okved_cite": f"п. 12 Указаний (приказ Росстата {ORDER_APPROVED_382})",
        "control11": "гр. 3 или 7 или 10 или 14 по стр. 01 ≥ 100",
        "threshold_note": "Порог респондента (п. 4 Указаний к форме, утв. "
                          f"приказом Росстата {ORDER_APPROVED_382}): текущие "
                          "затраты и (или) оплата услуг природоохранного "
                          "назначения более 100 тыс. руб. в год, виды "
                          "затрат не суммируются. Данные без НДС (п. 10).",
    },
}





UNIT_KEY = "unit"
UNIT_THOUSANDS = "тыс. руб."

FIO_WHERE = "в форме 4-ОС"



INPUT_PLACE = ("вкладка «Отчётность» → модуль «Общая» → «Программа ПЭК и "
               "затраты на ООС»")



TOTAL_ONLY_NOTE = "итог затрат задан без разбивки по строкам 02–10"


def edition_for(year) -> dict:
    """Редакция бланка 4-ОС для отчётного года: последняя из ``EDITIONS``,
    действующая с этого года или раньше. Год не задан (или не число) —
    текущая редакция (№ 382); год раньше первой редакции — первая (№ 346)."""
    try:
        y = int(str(year).strip()) if year not in (None, "") else 0
    except (TypeError, ValueError):
        y = 0
    if not y:
        return EDITIONS[max(EDITIONS)]
    fitting = [k for k in EDITIONS if k <= y]
    return EDITIONS[max(fitting) if fitting else min(EDITIONS)]


class _NotANumber:
    """Маркер ручного ввода, который не разобран как число («150 тыс.»,
    «сто», «нет данных»): такая сумма не становится нулём молча."""
    __slots__ = ()

    def __repr__(self) -> str:
        return "<не число>"


NOT_A_NUMBER = _NotANumber()



_SPACES_RX = re.compile(
    r"[\s" + "".join(map(chr, (0xA0, 0x202F, 0x2009, 0x2007, 0x200B, 0xFEFF))) + "]+")


def _dec_or_none(value):
    """Сумма ручного ввода: None и пустая строка — None (не задано); число
    («1 500», «1 500» с неразрывным пробелом, «120,5», 340) — Decimal;
    остальное («150 тыс.», «сто», «NaN», True) — NOT_A_NUMBER."""
    if value is None:
        return None
    if isinstance(value, bool):
        return NOT_A_NUMBER
    if isinstance(value, Decimal):
        return value if value.is_finite() else NOT_A_NUMBER
    if isinstance(value, (int, float)):
        d = Decimal(str(value))
        return d if d.is_finite() else NOT_A_NUMBER
    if not isinstance(value, str):
        return NOT_A_NUMBER
    s = _SPACES_RX.sub("", value)
    if not s:
        return None
    try:
        d = Decimal(s.replace(",", "."))
    except (InvalidOperation, ValueError):
        return NOT_A_NUMBER
    return d if d.is_finite() else NOT_A_NUMBER


def _dec(value) -> Decimal:
    """Число для сумм формы: не задано и не число — 0 (нечисло видно в
    OOS4.bad_fields() и ошибкой в validate(), не молча)."""
    d = _dec_or_none(value)
    return d if isinstance(d, Decimal) else Decimal("0")


def _fmt(value: Decimal) -> str:
    """Сумма для текста: «250», «150,5» (без хвостовых нулей)."""
    s = format(value, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def _paid_cols(ed: dict) -> tuple[str, str]:
    """Графы «Оплата услуг природоохранного назначения» по редакции бланка:
    (для собственных нужд, специализированные услуги) — гр. 7 и 15 по № 346,
    гр. 7 и 14 по № 382."""
    def pick(cols):
        return next((c for c, n in cols
                     if n.startswith("Оплата услуг природоохранного назначения")), "")
    return pick(ed["cols_own"]), pick(ed["cols_services"])


def _whole(value: Decimal) -> int:
    """Целые тысячи рублей — формат N(18,0) всех ячеек XML-шаблона 4-ОС."""
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _okved_hits(okved: str, prefixes: tuple[str, ...]) -> bool:
    """Код ОКВЭД 2 респондента попадает в перечень (с подкодами:
    38.21.1 → 38.21.11…38.21.19, 03.21 → 03.21.1…03.21.9)."""
    code = (okved or "").strip()
    return bool(code) and any(code.startswith(p) for p in prefixes)


@register
class OOS4(Report):
    code = "4-oos"
    title = "4-ОС — сведения о текущих затратах на охрану окружающей среды"
    domain = "reporting"
    has_xml = False


    @property
    def data(self) -> dict:
        extra = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        data = extra.get("oos4")
        return data if isinstance(data, dict) else {}

    def _src(self, block: str) -> dict:
        """Блок ввода extra.oos4.costs / .services (не словарь — пусто; такой
        ввод показывает bad_fields())."""
        src = self.data.get(block)
        return src if isinstance(src, dict) else {}

    @property
    def edition(self) -> dict:
        """Редакция бланка по отчётному году (№ 346 — по 2025 г., № 382 —
        с отчёта за 2026 г.)."""
        return edition_for(self.ctx.period.year)

    @staticmethod
    def _pick(src: dict, code: str, key: str) -> Decimal:
        """Значение строки: по ключу («air») или по коду строки («02»)."""
        if key in src:
            return _dec(src.get(key))
        return _dec(src.get(code))

    def costs(self) -> list[tuple]:
        """(код строки, наименование, сумма гр. 3) по направлениям затрат."""
        src = self._src("costs")
        return [(code, name, self._pick(src, code, key))
                for code, name, key in LINES]

    def total(self) -> Decimal:
        """Строка 01 гр. 3 — контрольная сумма строк 02–10."""
        return sum((v for _c, _n, v in self.costs()), Decimal("0"))

    def services(self) -> list[tuple]:
        """(код строки, наименование, сумма гр. 11 по № 346 / гр. 10 по
        № 382) — специализированные природоохранные услуги (блок граф 11–18
        по № 346, 10–16 по № 382)."""
        src = self._src("services")
        return [(code, name, self._pick(src, code, key))
                for code, name, key in LINES]

    def services_total(self) -> Decimal:
        """Строка 01 первой графы блока услуг (гр. 11 по № 346, гр. 10 по
        № 382) — сумма строк 02–10 (контроль 1 бланка)."""
        return sum((v for _c, _n, v in self.services()), Decimal("0"))

    def paid_services(self) -> Decimal:
        """Оплата услуг природоохранного назначения сторонним организациям
        по стр. 01 (гр. 7 / 15 по № 346, гр. 7 / 14 по № 382), если эколог
        ведёт её отдельно — для порога 100 тыс. руб. (п. 4). В таблицу формы
        одной суммой не переносится (по строкам 02–10 её распределяет эколог),
        печатается справочной строкой под таблицей. Не задана или не число —
        0 (нечисло — в bad_fields())."""
        return _dec(self.data.get("paid_services"))

    def paid_services_given(self) -> bool:
        """Оплата услуг сторонним организациям задана числом (в том числе
        нулём); пусто и нечисло («сто», «нет данных») — не задана."""
        return isinstance(_dec_or_none(self.data.get("paid_services")), Decimal)

    def _entries(self):
        """(путь в extra.oos4, введённое значение, разобранное) — ячейки
        ввода, которые читает форма: строки 02–10 затрат и услуг (по ключу
        «air» или коду «02», как _pick), итоги «total» и оплата услуг."""
        for block in ("costs", "services"):
            src = self._src(block)
            for code, _n, key in LINES:
                k = key if key in src else code
                if k in src:
                    yield f"{block}.{k}", src[k], _dec_or_none(src[k])
            if "total" in src:
                yield f"{block}.total", src["total"], _dec_or_none(src["total"])
        if "paid_services" in self.data:
            value = self.data.get("paid_services")
            yield "paid_services", value, _dec_or_none(value)

    def bad_fields(self) -> list[tuple[str, str]]:
        """Ручной ввод, не разобранный как число: [(путь, введённый текст)],
        путь — как в extra.oos4 ('costs.air', 'services.03', 'costs.total',
        'paid_services'; блок затрат не словарём — 'costs'). Такая сумма в
        форму не попадает и не считается нулём: validate() даёт ошибку по
        каждой, порог 100 тыс. руб. по ней не проверяется (threshold_state)."""
        out: list[tuple[str, str]] = []
        for block in ("costs", "services"):
            raw = self.data.get(block)
            if raw and not isinstance(raw, dict):
                out.append((block, str(raw)))
        out += [(path, str(raw)) for path, raw, val in self._entries()
                if val is NOT_A_NUMBER]
        return out

    def negative_fields(self) -> list[tuple[str, Decimal]]:
        """Отрицательные суммы ввода: [(путь, сумма)] — в строке 01 они
        уменьшают итог, validate() предупреждает."""
        return [(path, val) for path, _raw, val in self._entries()
                if isinstance(val, Decimal) and val < 0]

    def entered(self) -> bool:
        """В блоках затрат или услуг есть хоть одно непустое значение (в том
        числе нечисло) — как признак «данные вносились» у применимости."""
        return any(v is not None and str(v).strip()
                   for block in ("costs", "services")
                   for v in self._src(block).values())

    def unit_confirmed(self) -> bool:
        """Единицы сумм подтверждены окном: extra.oos4.unit = «тыс. руб.»."""
        unit = re.sub(r"\s+", " ", str(self.data.get(UNIT_KEY) or "")).strip()
        return unit == UNIT_THOUSANDS

    def head_fio(self) -> tuple[str, str]:
        """(ФИО в блоке подписи формы, пробел о падеже) — правило форм
        отчётности (approver.head_fio, card=True — как декларация НВОС, 2-ТП,
        ПЭК, кадастр, журнал и справка): ФИО печатается как в карточке и молча
        не меняется; карточка в родительном падеже («Петрова Ивана
        Сергеевича») — предупреждение в validate() «в форме 4-ОС оставлено как
        в карточке (в именительном падеже — «Петров И.С.»)», в именительном —
        без пробела. ФИО — руководителя из карточки (director_name): должность
        в блоке — его (org_guard.head_title_for), подписант филиала
        extra.approver в режиме card не берётся."""
        fio = str(self.ctx.organization.director_name or "")
        from ecodoc.core import approver
        fn = getattr(approver, "head_fio", None)
        if not callable(fn) or not fio.strip():
            return fio, ""
        return fio, fn(self.ctx, FIO_WHERE, fio, card=True)[1]

    def where(self, path: str) -> str:
        """Место ячейки ввода в бланке для текстов пользователю (проверка,
        порог, перечень «чего не хватает»): путь ввода «costs.air» →
        «стр. 02 гр. 3», «services.total» → «стр. 01 гр. 10», «paid_services»
        → «оплата услуг сторонним организациям (стр. 01)». Путь ввода
        (ключ базы) в тексты не печатается."""
        own_col = self.edition["cols_own"][0][0]
        svc_col = self.edition["cols_services"][0][0]
        block, _, key = path.partition(".")
        if block == "paid_services":
            return "оплата услуг сторонним организациям (стр. 01)"
        col = own_col if block == "costs" else svc_col
        whole = f"{'затраты' if block == 'costs' else 'услуги'} (гр. {col})"
        if not key:
            return whole
        code = "01" if key == "total" else next(
            (c for c, _n, k in LINES if key in (k, c)), "")
        return f"стр. {code} гр. {col}" if code else whole

    _where = where

    def given_total(self, block: str) -> Decimal | None:
        """Числовой итог «total» блока ввода (costs / services), если он
        задан и БОЛЬШЕ суммы строк 02–10 — итог без (полной) разбивки по
        строкам; иначе None. В бланк итог не печатается (стр. 01 — сумма
        строк, контроль 1), но порог п. 4 по нему проверяется (решение по
        умолчанию: названный итог больше 100 тыс. руб. — форма сдаётся)."""
        raw = self._src(block).get("total")
        val = _dec_or_none(raw)
        if not isinstance(val, Decimal):
            return None
        lines = self.total() if block == "costs" else self.services_total()
        return val if val > lines else None

    def threshold_totals(self) -> tuple[Decimal, Decimal]:
        """(текущие затраты, специализированные услуги) для порога п. 4:
        сумма строк 02–10, а если числовой итог «total» больше неё — итог
        (given_total)."""
        own, svc = self.given_total("costs"), self.given_total("services")
        return (self.total() if own is None else own,
                self.services_total() if svc is None else svc)


    def validate(self) -> list[Issue]:
        issues: list[Issue] = []
        org = self.ctx.organization
        if not org.okpo:
            issues.append(Issue(
                "warning", "ОКПО",
                "в кодовой части бланка нужен код ОКПО (для обособленного "
                "и головного подразделения — идентификационный номер, "
                "п. 3 Указаний)"))
        if not self.ctx.period.year:
            issues.append(Issue("error", "period.year", "не указан отчётный год"))

        from ecodoc.core import org_guard
        title_gap = org_guard.head_title_gap(self.ctx)
        if title_gap:
            issues.append(Issue("warning", "должность руководителя",
                                title_gap + " — в блоке подписи графа «(должность)» пуста"))



        _fio, fio_gap = self.head_fio()
        if fio_gap:
            issues.append(Issue("warning", "ФИО руководителя", fio_gap))
        ed = self.edition
        own_col = ed["cols_own"][0][0]
        svc_col = ed["cols_services"][0][0]
        own_paid, svc_paid = _paid_cols(ed)

        bad = self.bad_fields()
        for path, raw in bad:
            issues.append(Issue(
                "error", path,
                f"{self._where(path)}: «{raw}» — не число, сумма не учтена: "
                "введите её цифрами в тыс. руб. (например, 150 или 1 500,5)"))
        for path, value in self.negative_fields():
            in_line = path.partition(".")[2] not in ("", "total")
            issues.append(Issue(
                "warning", path,
                f"{self._where(path)}: {_fmt(value)} — отрицательная сумма"
                + (" уменьшает итог строки 01" if in_line else "")
                + "; проверьте ввод (суммы вносятся без знака «минус»)"))
        if self.entered() and not self.unit_confirmed():
            issues.append(Issue(
                "warning", "единицы сумм",
                "единицы сумм не подтверждены: суммы формы — в тыс. руб. "
                "(п. 10 Указаний), а внесённые раньше могли быть в рублях — "
                "проверьте единицы и сохраните блок 4-ОС в окне (вкладка "
                "«Отчётность» → «Общая»)"))
        total, svc_total = self.total(), self.services_total()


        thr_own, thr_svc = self.threshold_totals()
        paid = self.paid_services() if self.paid_services_given() else Decimal("0")
        paid_over = paid > THRESHOLD_THOUSANDS

        own_01 = sum(_whole(v) for _c, _n, v in self.costs())
        svc_01 = sum(_whole(v) for _c, _n, v in self.services())
        if paid > 0 and (paid_over or thr_own > THRESHOLD_THOUSANDS
                         or thr_svc > THRESHOLD_THOUSANDS):






            text = ("оплата услуг природоохранного назначения сторонним "
                    f"организациям {_fmt(paid)} тыс. руб.")
            if paid_over:
                text += (f" — форма сдаётся ({ed['threshold_cite']}); в "
                         "печатную форму сумма не перенесена")
            else:
                text += " в печатную форму не перенесена"
            text += (": распределите её по строкам 02–10 "
                     f"гр. {own_paid} (услуги — гр. {svc_paid}) вручную")
            if paid_over and own_01 < THRESHOLD_THOUSANDS \
                    and svc_01 < THRESHOLD_THOUSANDS:

                cells = [(c, v) for c, v in ((own_col, own_01), (svc_col, svc_01),
                                             (own_paid, 0), (svc_paid, 0)) if c]
                filled = [f"гр. {c} — {v}" for c, v in cells if v]
                empty = sorted((c for c, v in cells if not v),
                               key=lambda c: int(c) if c.isdigit() else 0)
                if len(empty) > 1:
                    filled.append(f"гр. {', '.join(empty[:-1])} и {empty[-1]} пусты")
                elif empty:
                    filled.append(f"гр. {empty[0]} пуста")
                text += ("; пока она не распределена, не выполняется "
                         f"контроль 11 бланка ({ed['control11']}): по стр. 01 "
                         + "; ".join(filled))
            issues.append(Issue("warning", "оплата услуг сторонним организациям",
                                text))
        if paid_over:


            pass
        elif bad:



            if not (thr_own > THRESHOLD_THOUSANDS or thr_svc > THRESHOLD_THOUSANDS):
                issues.append(Issue(
                    "warning", "порог 100 тыс. руб.",
                    f"порог {ed['threshold_cite']} не проверен: суммы "
                    f"{', '.join(self.where(p) for p, _r in bad)} не разобраны "
                    "как числа — исправьте ввод"))
        elif not thr_own and not thr_svc:
            issues.append(Issue(
                "warning", "затраты на ООС",
                "не заданы текущие затраты на охрану окружающей среды — "
                f"заполните их ({INPUT_PLACE})"))
        elif thr_own <= THRESHOLD_THOUSANDS and thr_svc <= THRESHOLD_THOUSANDS:



            if not self.paid_services_given():
                issues.append(Issue(
                    "warning", "оплата услуг сторонним организациям",
                    "оплата услуг природоохранного назначения сторонним "
                    "организациям не задана — порог не проверен: текущие "
                    f"затраты (гр. 3 и гр. {svc_col}) не больше 100 тыс. руб., "
                    f"а по {ed['threshold_cite']} форму предоставляют и при "
                    "одной оплате услуг (вывоз отходов, приём сточных вод и "
                    "др.) более 100 тысяч рублей в год; укажите её вместе "
                    "с затратами на ООС"))
            elif self.paid_services() <= THRESHOLD_THOUSANDS:
                issues.append(Issue(
                    "warning", "порог 100 тыс. руб.",
                    f"по {ed['threshold_cite']} форму предоставляют при "
                    "текущих затратах на ООС и (или) оплате услуг "
                    "природоохранного назначения более 100 тысяч рублей в "
                    "год (виды затрат не суммируются); контроль 11 бланка: "
                    f"{ed['control11']} — текущие затраты и оплата услуг "
                    "сторонним организациям не больше 100 тыс. руб., при "
                    "таких суммах отчёт не сдаётся (п. 7: нет явления — "
                    "нет отчёта)"))


        for block, col, what, field, line_total in (
                ("costs", ed["cols_own"][0][0], "текущих затрат",
                 "затраты: строка 01", total),
                ("services", svc_col, "по специализированным услугам",
                 "услуги: строка 01", svc_total)):
            src = self._src(block)
            given_total = _dec_or_none(src.get("total"))
            if "total" in src and isinstance(given_total, Decimal) \
                    and given_total != line_total:
                text = (f"итог {what} (гр. {col}) берётся как сумма строк 02–10 "
                        "(контроль 1 бланка), заданный итог "
                        f"{src.get('total')} не совпадает с суммой {_fmt(line_total)}")
                if given_total > line_total:


                    text += (f"; {TOTAL_ONLY_NOTE}: порог {ed['threshold_cite']} "
                             f"проверен по итогу {_fmt(given_total)} тыс. руб., "
                             "в печатной форме стр. 01 — сумма строк: распределите "
                             "итог по строкам 02–10")
                issues.append(Issue("warning", field, text))


        own_w = {c: _whole(v) for c, _n, v in self.costs()}
        svc_w = {c: _whole(v) for c, _n, v in self.services()}
        own_w = {"01": sum(own_w.values()), **own_w}
        svc_w = {"01": sum(svc_w.values()), **svc_w}
        same = [c for c, v in own_w.items() if v and v == svc_w[c]]
        if same:
            svc_last = ed["cols_services"][-1][0]
            issues.append(Issue(
                "warning", "контроль 16",
                f"контроль 16 (предупредительный): гр. 3 = гр. {svc_col} по "
                f"строк{'е' if len(same) == 1 else 'ам'} {', '.join(same)} — "
                "проверьте задвоение (п. 11 Указаний: если специализированные "
                "природоохранные услуги совпадают с основным видом "
                "природоохранной деятельности, все затраты отражаются только "
                f"в графах {svc_col}–{svc_last})"))


        by_code = {c: v for c, _n, v in self.costs()}
        by_code_svc = {c: v for c, _n, v in self.services()}
        for line, prefixes in ed["okved_excluded"].items():
            if not ((by_code.get(line) or by_code_svc.get(line))
                    and _okved_hits(org.okved, prefixes)):
                continue
            if ed["order"] == ORDER_346:
                text = (f"ОКВЭД {org.okved}: по строке {line} не учитываются "
                        "текущие затраты (оплата услуг природоохранного "
                        "назначения) и выручка от продажи побочной продукции "
                        f"по кодам {', '.join(prefixes)} ОКВЭД 2 "
                        f"({ed['okved_cite']})")
            else:
                text = (f"ОКВЭД {org.okved}: по {ed['okved_cite']} по строке "
                        f"{line} не учитываются текущие (эксплуатационные) "
                        "затраты (оплата услуг) на осуществление деятельности "
                        f"по кодам {', '.join(prefixes)} ОКВЭД 2, а также "
                        "выручка от продажи побочной продукции")
            issues.append(Issue(
                "warning", f"строка {line}",
                text + " — проверьте, что это затраты на собственную "
                "природоохранную деятельность, а не основное производство"))
        return issues

    def render_xml(self, out_path: Path) -> Path:


        raise NotImplementedError(
            "4-ОС не выгружается в XML: форма сдаётся через систему сбора "
            "отчётности Росстата (websbor), используйте печатную форму")


    def render_print(self, out_path: Path) -> Path:
        out_path = self._ensure_dir(out_path)
        org, per = self.ctx.organization, self.ctx.period
        ed = self.edition
        cols_own, cols_svc = ed["cols_own"], ed["cols_services"]
        wb = xlsx.new_workbook()

        ws = wb.create_sheet("Титул")
        xlsx.merge(ws, "A1:E1", "ФЕДЕРАЛЬНОЕ СТАТИСТИЧЕСКОЕ НАБЛЮДЕНИЕ",
                   bold=True, align="center")
        xlsx.merge(ws, "A2:E2", "КОНФИДЕНЦИАЛЬНОСТЬ ГАРАНТИРУЕТСЯ ПОЛУЧАТЕЛЕМ "
                                "ИНФОРМАЦИИ", align="center")
        xlsx.merge(ws, "A3:E3", "СВЕДЕНИЯ О ТЕКУЩИХ ЗАТРАТАХ НА ОХРАНУ "
                                "ОКРУЖАЮЩЕЙ СРЕДЫ", bold=True, align="center")
        xlsx.merge(ws, "A4:E4", f"за {per.year or '20___'} г.", align="center")
        xlsx.merge(ws, "A5:E5", ed["respondents"], align="left")
        xlsx.merge(ws, "A6:E6", f"Сроки предоставления: {DEADLINE}. "
                                "Форма № 4-ОС. Годовая", align="left")


        orders = f"Приказ Росстата: Об утверждении формы {ed['order_approved']}"
        if ed["orders_changes"]:
            orders += f"; О внесении изменений {'; '.join(ed['orders_changes'])}"
        xlsx.merge(ws, "A7:E7", orders, align="left")
        xlsx.cell(ws, "A8", "Код формы по ОКУД", bold=True)
        xlsx.merge(ws, "B8:E8", "0609030")
        info = [("Наименование отчитывающейся организации",
                 org.name or org.short_name),
                ("Почтовый адрес", org.address),
                ("Код отчитывающейся организации (индивидуального "
                 "предпринимателя) по ОКПО (для обособленного подразделения "
                 "и головного подразделения юридического лица – "
                 "идентификационный номер)", org.okpo),
                ("Справочно: ИНН / ОКТМО / ОКВЭД 2 (в бланке не печатаются)",
                 f"{org.inn or '—'} / {org.oktmo or '—'} / {org.okved or '—'}")]
        for i, (label, value) in enumerate(info, start=10):
            xlsx.cell(ws, f"A{i}", label, bold=True, align="left")
            xlsx.merge(ws, f"B{i}:E{i}", value or "—", align="left")
        xlsx.widths(ws, {"A": 48, "B": 26, "C": 18, "D": 18, "E": 18})


        ws1 = wb.create_sheet("Форма")
        ncols = 2 + len(cols_own) + len(cols_svc)

        def L(n: int) -> str:
            return chr(ord("A") + n - 1)

        xlsx.merge(ws1, f"A1:{L(ncols)}1",
                   "Выполнение работ по охране окружающей среды, "
                   "тысяча рублей", bold=True, align="left")

        own_from, own_to = 3, 2 + len(cols_own)
        svc_from, svc_to = own_to + 1, own_to + len(cols_svc)
        xlsx.merge(ws1, f"{L(own_from)}2:{L(own_to)}2",
                   "Для собственных нужд (кроме предоставления "
                   "специализированных природоохранных услуг)", bold=True)
        xlsx.merge(ws1, f"{L(svc_from)}2:{L(svc_to)}2",
                   "Специализированные природоохранные услуги", bold=True)
        headers = ["Наименование направлений природоохранной деятельности",
                   "№ строки"] \
            + [n for _c, n in cols_own] + [n for _c, n in cols_svc]
        xlsx.header_row(ws1, 3, headers)


        xlsx.data_row(ws1, 4, ["А", "Б"] + [c for c, _n in cols_own]
                      + [c for c, _n in cols_svc])

        blanks_own = [None] * (len(cols_own) - 1)
        blanks_svc = [None] * (len(cols_svc) - 1)


        own = [(c, n, _whole(v)) for c, n, v in self.costs()]
        svc = [(c, n, _whole(v)) for c, n, v in self.services()]
        own_total = sum(v for _c, _n, v in own)
        svc_total = sum(v for _c, _n, v in svc)
        xlsx.data_row(ws1, 5, [LINE_TOTAL_NAME, "01", own_total or None,
                               *blanks_own, svc_total or None, *blanks_svc])
        xlsx.data_row(ws1, 6, ["в том числе:"] + [None] * (ncols - 1))
        row = 7
        for (code, name, value), (_c, _n, svalue) in zip(own, svc):
            xlsx.data_row(ws1, row, [name, code, value or None, *blanks_own,
                                     svalue or None, *blanks_svc])
            row += 1
        widths = {"A": 55, "B": 9}
        for i in range(3, ncols + 1):
            widths[L(i)] = 15
        xlsx.widths(ws1, widths)




        paid = self.paid_services()
        if paid > 0:
            own_paid, svc_paid = _paid_cols(ed)
            row += 1
            xlsx.merge(ws1, f"A{row}:{L(ncols)}{row}",
                       "Оплата услуг природоохранного назначения сторонним "
                       "организациям (стр. 01, ввод эколога): "
                       f"{_fmt(paid)} тыс. руб. — в таблицу не перенесена, "
                       f"распределите по строкам 02–10 гр. {own_paid} "
                       f"(услуги — гр. {svc_paid})", border=False, align="left")


        row += 1
        xlsx.merge(ws1, f"A{row}:D{row}",
                   "Должностное лицо, ответственное за предоставление "
                   "первичных статистических данных (лицо, уполномоченное "
                   "предоставлять первичные статистические данные от имени "
                   "юридического лица или от имени физического лица, "
                   "осуществляющего предпринимательскую деятельность без "
                   "образования юридического лица)", border=False, align="left")
        row += 1





        from ecodoc.core import org_guard
        xlsx.data_row(ws1, row, [org_guard.head_title_for(self.ctx),
                                 self.head_fio()[0], "", ""])
        row += 1
        xlsx.data_row(ws1, row, ["(должность)", "(Ф.И.О.)", "(подпись)", ""])
        row += 1
        xlsx.data_row(ws1, row, [org.phone or "", org.email or "",
                                 "«____» _________ 20__ год", ""])
        row += 1
        xlsx.data_row(ws1, row, ["(номер контактного телефона)", "(E-mail)",
                                 "(дата составления документа)", ""])


        row += 2
        xlsx.cell(ws1, f"A{row}", "Контроль при заполнении первичных "
                  "статистических показателей (по бланку):", bold=True,
                  border=False, align="left")
        for line in ed["controls"]:
            row += 1
            xlsx.cell(ws1, f"A{row}", line, border=False, align="left")
        row += 1
        xlsx.cell(ws1, f"A{row}", ed["threshold_note"], border=False,
                  align="left")
        from ecodoc.reports._print_layout import prepare
        prepare(wb, self.code)
        return xlsx.save(wb, out_path)


def threshold_state(ctx) -> tuple[bool | None, str]:
    """Порог респондента 4-ОС (п. 4 Указаний, № 346 и № 382): форму сдают
    при текущих затратах на охрану окружающей среды и (или) оплате услуг
    природоохранного назначения более 100 тыс. руб. в год — независимо от
    категории объекта, виды затрат не суммируются. Одна логика для
    применимости (core/applicability._oos4) и перечня «чего не хватает»
    (intake/requirements); суммы — те же, что у отчёта (OOS4).

    Возвращает (состояние, причина): True — хоть одна величина (текущие
    затраты, специализированные услуги, оплата услуг сторонним организациям)
    более 100 тыс. руб.: форма сдаётся; False — все три не больше 100, оплата
    услуг задана числом явно, текущие затраты или услуги введены
    (OOS4.entered()), нечисел во вводе нет: не сдаётся (п. 4, п. 7);
    None — не определено: ничего не введено; суммы не разобраны как числа
    («150 тыс.» — не ноль, поэтому никогда не False); оплата услуг не задана
    при затратах не больше 100 (вывоз отходов и приём стоков одни могут дать
    обязанность); задана одна оплата услуг (в том числе 0) не больше 100, а
    текущие затраты и услуги не вводились — незаданные суммы нулём не
    считаются, форма могла бы сдаваться по ним. Вызывающие (применимость,
    перечень «чего не хватает») берут ответ как есть, без своих поправок.

    Текущие затраты и услуги — сумма строк 02–10, а если числовой итог
    «total» блока больше неё — итог (OOS4.threshold_totals: итог без
    разбивки по строкам, решение по умолчанию), к причине добавляется
    предупреждение TOTAL_ONLY_NOTE. Ячейки ввода в причине — местом в бланке
    (OOS4.where), не ключом базы."""
    rep = OOS4(ctx)
    lim = THRESHOLD_THOUSANDS
    bad = rep.bad_fields()
    own, svc = rep.threshold_totals()
    given = rep.paid_services_given()
    paid = rep.paid_services()
    entered = rep.entered()
    if not (given or bad or entered):
        return None, ("затраты на ООС в базе не заданы — 4-ОС сдают при текущих затратах на "
                      "охрану окружающей среды и (или) оплате услуг природоохранного назначения "
                      "более 100 тыс. руб. в год (п. 4 Указаний)")
    note = ""
    if rep.given_total("costs") is not None or rep.given_total("services") is not None:
        note = (f"; {TOTAL_ONLY_NOTE}: порог проверен по итогу, распределите его по "
                f"строкам ({INPUT_PLACE})")
    over = [what for what, v in (("текущие затраты на охрану окружающей среды", own),
                                 ("затраты на специализированные природоохранные услуги", svc),
                                 ("оплата услуг природоохранного назначения сторонним "
                                  "организациям", paid if given else Decimal("0")))
            if v > lim]
    if over:
        return True, ("; ".join(over) + " — более 100 тыс. руб. в год: форма сдаётся (п. 4 "
                                        "Указаний, независимо от категории объекта)" + note)
    if bad:
        shown = ", ".join(f"{rep.where(path)} «{raw}»" for path, raw in bad)
        return None, (f"суммы 4-ОС не разобраны как числа ({shown}) — порог 100 тыс. руб. "
                      "не проверен: исправьте ввод (тыс. руб., цифрами)")
    if given and entered:
        return False, ("затраты не превышают 100 тыс. руб. ни по одному виду — форма не "
                       "сдаётся (п. 4, п. 7 Указаний)" + note)
    if given:


        return None, ("текущие затраты на ООС и специализированные услуги не заданы — укажите "
                      "их (тыс. руб. в год): 4-ОС сдают при текущих затратах на охрану "
                      "окружающей среды и (или) оплате услуг природоохранного назначения более "
                      "100 тыс. руб. в год (п. 4 Указаний); оплата услуг сторонним организациям "
                      "одна этого не решает")
    return None, ("текущие затраты на ООС не больше 100 тыс. руб., а оплата услуг не задана — "
                  "укажите оплату услуг природоохранного назначения сторонним организациям "
                  "(вывоз отходов, приём стоков): форма сдаётся и при ней одной более 100 тыс. "
                  "руб.")
