"""ЭКО.DOC."""
from __future__ import annotations

import re
from contextvars import ContextVar
from functools import wraps
from decimal import Decimal
from pathlib import Path

from ecodoc.core import num as core_num
from ecodoc.core import refdata, places, org_guard
from ecodoc.core.places import JSON_PLACE
from ecodoc.core import site_profile as SP
from ecodoc.core.models import Medium, ReportContext
from ecodoc.render import xlsx

TITLE = "Отчёт по инвентаризации стационарных источников и выбросов загрязняющих веществ в атмосферный воздух"
SHORT_TITLE = "Инвентаризация стационарных источников выбросов"
NPA = ("приказ Минприроды России от 19.11.2021 № 871 «Об утверждении Порядка "
       "проведения инвентаризации стационарных источников и выбросов "
       "загрязняющих веществ в атмосферный воздух, корректировки ее данных, "
       "документирования и хранения данных, полученных в результате проведения "
       "таких инвентаризации и корректировки»")
NPA_SHORT = "приказ Минприроды России от 19.11.2021 № 871"




SECTIONS = [
    ("1", "Сведения о хозяйствующем субъекте, объекте ОНВ, его отдельных "
          "территориях и производственной деятельности, включая сведения о "
          "количестве, характеристиках и эффективности ГОУ"),
    ("2", "Описание проведенных работ по инвентаризации выбросов с указанием "
          "нормативно-методических документов, перечня использованных методик "
          "выполнения измерений ЗВ и расчетного определения выбросов ЗВ"),
    ("3", "Карта-схема территории объекта ОНВ"),
    ("4", "Характеристики ИЗАВ, показатели работы ГОУ, суммарные выбросы по "
          "объекту ОНВ"),
    ("5", "Результаты определения выбросов ЗВ расчетными (балансовыми) "
          "методами, включающие, при необходимости, данные о расходах и "
          "составах сырья и топлива"),
    ("6", "Результаты инструментального определения показателей выбросов с "
          "приложением соответствующих расчетов, актов отборов проб и "
          "протоколов анализов, в том числе сведений об отборе проб и о "
          "количественном определении массовой концентрации ЗВ и параметров "
          "газовоздушной смеси, расчетов показателей выбросов на основе "
          "значений, полученных в результате измерений"),
    ("7", "Документирование характеристик нестационарности выбросов"),
]
SUBSECTIONS = {
    "1": [("1.1", "Реквизиты объекта ОНВ"),
          ("1.2", "Краткое описание видов деятельности на объекте ОНВ"),
          ("1.2.1", "Краткая характеристика технологии производства и "
                    "технологического оборудования объекта ОНВ"),
          ("1.2.2", "Сведения о сырье, материалах, топливе и выпускаемой продукции"),
          ("1.2.3", "Сведения о количестве, характеристиках и эффективности ГОУ"),
          ("1.2.4", "Мероприятия по охране атмосферного воздуха"),
          ("1.3", "Сведения о результатах предыдущей инвентаризации"),
          ("1.4", "Краткая характеристика прилегающей к объекту ОНВ местности"),
          ("1.5", "Размеры и границы санитарно-защитной зоны объекта ОНВ")],
    "4": [("4.1", "Источники выделения загрязняющих веществ"),
          ("4.2", "Источники выбросов загрязняющих веществ"),
          ("4.3", "Результаты обследования ГОУ и условий их эксплуатации"),
          ("4.4", "Суммарные выбросы по объекту ОНВ")],
}


LAB_SECTION = ("Копия аттестата аккредитации привлекаемой аналитической "
               "лаборатории с приложением области аккредитации, копии "
               "материалов, использованных в ходе инвентаризации выбросов и "
               "составления отчета")



APPENDICES = [
    "Приложение 1. Исходные данные по предприятию",
    "Приложение 2. Справка по климатическим характеристикам и фоновым концентрациям",
    "Приложение 3. Расчет выбросов ЗВ",
    "Приложение 4. Расчет рассеивания ЗВ",
    "Приложение 5. Паспорта на оборудование (ГОУ)",
    "Приложение 6. Паспорт качества газа и режимные карты",
    "Приложение 7. Сан-эпид заключение на проект СЗЗ и письмо об установлении СЗЗ",
    "Приложение 8. Выписка из ЕГРН на здания, земельный участок",
    "Приложение 9. Протоколы замеров (акты отбора проб, протоколы анализов)",
    "Приложение 10. Копия аттестата аккредитации аналитической лаборатории",
    "Приложение 11. Карта-схема территории объекта ОНВ с нанесёнными ИЗАВ",
]

APPENDICES_CONSTRUCTION = [
    "Приложение 1. Расчет выбросов загрязняющих веществ",
    "Приложение 2. Сертификаты соответствия программ расчёта выбросов",
    "Приложение 3. Приказ о проведении инвентаризации выбросов и назначении "
    "должностного лица, ответственного за проведение инвентаризации выбросов",
    "Графическая часть. Лист 1. Стройгенплан с нанесёнными ИЗАВ",
]



LAB_ATTEST_APPENDIX = "Копия аттестата аккредитации аналитической лаборатории"




APP_REF = {"calc": {True: 1, False: 3}, "order": {True: 3, False: None},
           "map": {True: "графической части (лист 1)", False: "Приложении 11"},
           "protocols": {True: None, False: 9}, "certs": {True: 2, False: None},
           "lab_attest": {True: None, False: 10}}










T1_HEADER = ["Код", "Наименование загрязняющего вещества",
             "ПДК м.р., мг/м3", "ПДК с.г., мг/м3", "ПДК с.с., мг/м3", "ОБУВ, мг/м3",
             "Класс опасности",
             "Выброс вещества за год строительства: г/с",
             "Выброс вещества за год строительства: т/год",
             "Суммарный выброс вещества: г/с",
             "Суммарный выброс вещества: т/период"]



T31_TITLE = "Таблица 3.1. Источники выделения загрязняющих веществ"
T31_HEADER = [
    "№ цеха", "Наименование цеха", "№ участка", "Наименование участка",
    "Номер источника выделения (ИВ)", "Наименование источника выделения (ИВ)",
    "Характеристика нестационарности работы ИВ (№ режима нестационарности)",
    "Время работы ИВ с учетом нестационарности: в сутки, час/сутки",
    "Время работы ИВ с учетом нестационарности: всего за год, часов",
    "Количество ИВ под одним номером",
    "Загрязняющее вещество: код", "Загрязняющее вещество: наименование",
    "Количество ЗВ, отходящих от ИВ при учете нестационарности: г/сек",
    "Количество ЗВ, отходящих от ИВ при учете нестационарности: т/год",
    "Количество ЗВ, отходящих от ИВ: всего (тонн в год)",
    "Инвентарный № газоочистного оборудования",
    "Номер ИЗАВ, в который поступают загрязняющие вещества от источника выделения",
    "Примечание"]




T32_TITLE = "Таблица 3.2. Стационарные источники выбросов загрязняющих веществ"
T32_HEADER = [
    "№ ИЗАВ", "Тип ИЗАВ", "Наименование ИЗАВ",
    "Число ИЗАВ, объединенных под одним номером", "Высота источника, м",
    "Размеры устья источника: круглое устье — диаметр, м",
    "Размеры устья источника: прямоугольное устье — длина, м",
    "Размеры устья источника: прямоугольное устье — ширина, м",
    "Координаты источника на карте-схеме: X1", "Координаты источника на карте-схеме: Y1",
    "Координаты источника на карте-схеме: X2", "Координаты источника на карте-схеме: Y2",
    "Ширина площадного источника, м", "Номер режима (стадии) выброса",
    "Скорость выхода ГВС, м/с", "Вертикальная составляющая скорости, м/с",
    "Объем (расход) ГВС, м3/с", "Температура ГВС, град. С", "Плотность ГВС, кг/м3",
    "Выбрасываемые в атмосферу вещества: код",
    "Выбрасываемые в атмосферу вещества: наименование",
    "Выбрасываемые в атмосферу вещества: концентрация, мг/м3",
    "Выбрасываемые в атмосферу вещества: мощность выброса, г/с",
    "Выбрасываемые в атмосферу вещества: валовый выброс режима (стадии) ИЗА, т/год",
    "Итого за год выброс вещества источником, т/год", "Примечание"]



T36_TITLE = ("Таблица 3.6. Результаты обследования установок очистки газа и "
             "условий их эксплуатации")
T36_HEADER = [
    "№ цеха", "Наименование цеха", "№ участка",
    "Наименование источника выделения (выброса), его номер",
    "Наименование установки очистки газа, её тип и марка (номер в реестре)",
    "Номер ИЗАВ (после очистки)",
    "Эффективность установки очистки газа, %: проектная",
    "Эффективность установки очистки газа, %: фактическая",
    "Наименование и код загрязняющего вещества",
    "Коэффициент обеспеченности, %: нормативный",
    "Коэффициент обеспеченности, %: фактический"]



T37_TITLE = ("Таблица 3.7. Суммарные выбросы ЗВ в атмосферный воздух, их очистка "
             "и утилизация (в целом по объекту ОНВ), т/год")
T37_HEADER = [
    "Загрязняющее вещество: код", "Загрязняющее вещество: наименование",
    "Количество загрязняющих веществ, отходящих от источников выделения",
    "Выбрасывается без очистки: всего",
    "Выбрасывается без очистки: в т.ч. от организованных источников загрязнения",
    "Поступает на очистку",
    "Из поступивших на очистку: уловлено и обезврежено — фактически",
    "Из поступивших на очистку: уловлено и обезврежено — из них утилизировано",
    "Из поступивших на очистку: выброшено в атмосферный воздух",
    "Всего выброшено в атмосферный воздух"]
T37_GROUP_SOLID = "Загрязняющие вещества – твердые:"
T37_GROUP_GAS = "Загрязняющие вещества – жидкие и газообразные:"


T38_TITLE = "Таблица 3.8. Выбросы от передвижных ИЗАВ"
T38_HEADER = ["№ п/п", "Вид передвижного ИЗАВ", "Количество, ед.",
              "Скорость движения по территории объекта, км/ч", "Вид топлива",
              "Время работы за сезон, ч", "Время работы за год, ч",
              "Наименование и код ЗВ", "Выброс ЗВ максимальный, г/с",
              "Выброс ЗВ, т/год", "Ссылка на расчетную методику"]



T11_TITLE = ("Таблица 1.1. Режимы работы ИЗАВ и их временные характеристики при "
             "нестационарности выбросов")
T11_HEADER = ["№ ИЗАВ", "Источник выделения (ИВ): номер ИВ",
              "Источник выделения (ИВ): наименование ИВ",
              "Источник выделения (ИВ): описание режима работы ИВ",
              "Источник выделения (ИВ): время работы ИВ на конкретном режиме за период времени",
              "№ (код) режима ИЗАВ (присваивается в зависимости от времени работы "
              "ИВ, одинаков для одновременно работающих ИЗАВ)"]
T12_TITLE = ("Таблица 1.2. Характеристика одновременности работы оборудования "
             "при нестационарных выбросах")
T12_HEADER = ["Наименование цеха", "Источники выделения (выброса): №",
              "Источники выделения (выброса): наименование",
              "Количество: всего", "Количество: в том числе одновременно работающих",
              "Коэффициент одновременности загрузки оборудования К0 (графа 5 / графа 4)",
              "Номер ИЗАВ"]
T13_TITLE = "Таблица 1.3. Учет нестационарности выбросов"
T13_HEADER = ["№ п/п", "№ ИЗАВ", "Источник выделения",
              "Характеристики технологических стадий: наименование характеристики",
              "Характеристики технологических стадий: значения характеристик "
              "технологических стадий"]


T21_TITLE = ("Таблица 2.1. Результаты инструментального определения показателей "
             "выбросов")
T21_HEADER = ["№ п/п", "Дата",
              "Наименование цеха, участка, наименование источника выделения, режим работы",
              "ИЗАВ, его номер",
              "Показатели отходящих газов в месте измерений: диаметр (размер сечения), м",
              "Показатели отходящих газов в месте измерений: скорость, м/с",
              "Показатели отходящих газов в месте измерений: объемный расход, м3/с",
              "Показатели отходящих газов в месте измерений: температура, °C",
              "Показатели отходящих газов в месте измерений: давление/разряжение, кПа",
              "Показатели отходящих газов в месте измерений: концентрация паров воды, г/м3",
              "Наименование и код загрязняющего вещества",
              "Методика выполнения измерений",
              "Массовая концентрация ЗВ, мг/м3",
              "Выброс ЗВ средний, г/с", "Выброс ЗВ максимальный, г/с"]





MACH_TITLE = ("Ведомость потребности в основных строительных машинах, механизмах "
              "и оборудовании, являющихся источниками загрязнения атмосферы")
MACH_HEADER = ["Область применения (этап строительства)",
               "Наименование машины, механизма", "Марка (мощность)", "Назначение",
               "Кол-во", "Время работы: месяц в году", "Время работы: дней в месяц",
               "Время работы: час в сутки"]
MACH_IZAV_HEADER = ["№ и наименование ИЗА", "Наименование машины, механизма",
                    "Марка (мощность)", "Кол-во", "Время работы: месяц в году",
                    "Время работы: дней в месяц", "Время работы: час в сутки"]


SOLID_CODES = refdata.AIR_SOLID

MONTHS = ("январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август",
          "сентябр", "октябр", "ноябр", "декабр")




def document_objects(ctx: ReportContext) -> list:
    """Общий порядок и отбор для документов на площадку."""
    return SP.document_objects(ctx)


def _num(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        d = Decimal(str(value).replace(",", ".").replace(" ", ""))
    except Exception:
        return None
    return float(d)


def fmt(value, digits: int = 6) -> str:
    """Число → строка как в «Экологе» (6 знаков, без экспоненты для мелких).

    Малое число (|v| < 10^(1−digits): при округлении до digits знаков от него
    осталось бы меньше двух значащих цифр) — полной обычной записью, без
    округления и без экспоненты (ПЛ-226: 0,0000009 т печаталось «0.000001»,
    4,12·10⁻⁸ т — «0», а «9.00e-07» — с экспонентой)."""
    v = _num(value)
    if v is None:
        return ""
    if v == 0:
        return "0"
    if abs(v) < 10.0 ** (1 - digits):
        return core_num.plain_decimal(core_num.to_decimal(format(v, ".15g")))
    text = f"{v:.{digits}f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else core_num.plain_decimal(format(v, ".15g"))


def fmt_ru(value, digits: int = 6) -> str:
    """Число для docx: запятая, фиксированное число знаков («0,0127924»,
    «0,018425», «0,000000») — как в выгрузках «Эколога» в эталоне
    (core/docx_base.num, Ф1)."""
    from ecodoc.core import docx_base
    return docx_base.num(value, digits, fixed=True, empty="")


def _n(value, digits: int, ru: bool, fixed: bool = False) -> str:
    """Число таблицы: ru — запятая (fixed — фиксированные знаки, иначе без
    хвостовых нулей; docx_base.num), не ru — как в xlsx (точка, нули
    обрезаны)."""
    if not ru:
        return fmt(value, digits)
    from ecodoc.core import docx_base
    return docx_base.num(value, digits, fixed=fixed, empty="")


def _first(d: dict, *keys, default=""):
    """Первый непустой ключ из списка синонимов (ИИ и парсеры именуют по-разному)."""
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return v
    return default


def _zero(value) -> bool:
    v = _num(value)
    return v is None or v == 0


def _sort_key(number: str) -> tuple:
    """Сортировка ИЗАВ по номеру: числовые по значению, остальные после."""
    s = str(number or "")
    m = re.search(r"\d+", s)
    return (0, int(m.group()), s) if m else (1, 0, s)




def cfg(ctx: ReportContext) -> dict:
    """«Паспорт» отчёта: extra['air_inventory'] (разработчик, исполнители, ГОУ…)."""
    c = (ctx.extra or {}).get("air_inventory")
    return c if isinstance(c, dict) else {}


def _extra(ctx: ReportContext) -> dict:
    return ctx.extra if isinstance(ctx.extra, dict) else {}


def is_construction(ctx: ReportContext) -> bool:
    """Отчётная стадия площадки — строительство (умолчания стройплощадки)."""
    from ecodoc.core import sanitize_sources as ss
    return ss.site_stage(ctx) == ss.STAGE_BUILD


def period_unit(ctx: ReportContext) -> str:
    """Подпись графы валового выброса: у стройки — «т/период», иначе «т/год»."""
    return "т/период" if is_construction(ctx) else "т/год"


def t1_header(ctx: ReportContext) -> list[str]:
    """Шапка таблицы 1 по стадии: «за год строительства / т/период» или
    «за год / т/год»."""
    if is_construction(ctx):
        header = list(T1_HEADER)
        if _project_period(ctx):

            header[7:9] = ["Выброс вещества по проекту: г/с", "Выброс вещества по проекту: т/период"]
        return header
    return [h.replace("за год строительства", "за год").replace("т/период", "т/год")
            for h in T1_HEADER]


def construction_period(ctx: ReportContext) -> dict:
    """Период инвентаризации стройплощадки: {start, months, end}.

    start — extra.air_inventory.period_start → extra.construction.start →
    дата начала работ по выписке НВОС (nvos_extract.start_date) → дата
    внесения в реестр (objects[0].registry_date) → дата РНС; months —
    extra.construction.months → sanitize_sources.construction_months (РНС).
    Ничего не выдумывается: пустые поля остаются пустыми (gaps)."""
    from ecodoc.core import sanitize_sources as ss
    e, c = _extra(ctx), cfg(ctx)
    con = e.get("construction") if isinstance(e.get("construction"), dict) else {}
    nv = e.get("nvos_extract") if isinstance(e.get("nvos_extract"), dict) else {}
    obj = SP.document_site(ctx)[0]


    start, start_src = "", ""
    for value, src in ((c.get("period_start"), "air_inventory"), (con.get("start"), "construction"),
                       (nv.get("start_date"), "nvos_extract"),
                       (obj.registry_date if obj else "", "registry"),
                       (obj.permit_date if obj else "", "permit")):
        if str(value or "").strip():
            start, start_src = str(value).strip(), src
            break
    months, months_src = _num(con.get("months")), "construction"
    if not months:
        months = ss.construction_months(ctx)
        months_src = ("construction" if _num(e.get("construction_months")) else
                      "permit" if months else "")
    end = str(con.get("end") or c.get("period_end") or "").strip()
    permit = {"number": str(obj.permit_number or ""), "date": str(obj.permit_date or ""),
              "valid_until": str(obj.permit_valid_until or "")} if obj else {}
    return {"start": start, "months": int(months) if months else None, "end": end,
            "start_src": start_src, "months_src": months_src if months else "",
            "permit": permit}


def construction_period_text(ctx: ReportContext) -> list[str]:
    """Абзацы о сроке строительства для разд. 1.2.1 — только из согласованных
    данных: срок и даты из одного источника (extra.construction / air_inventory)
    — «в течение N месяцев (с … по …)», как в эталоне; срок по РНС — отдельной
    фразой о сроке действия разрешения; дата из выписки НВОС — отдельной
    фразой с её же названием поля («дата ввода объекта в эксплуатацию»).
    Раньше печаталось «в течение 8 месяцев (с 02.03.2026)» — срок РНС
    (10.12.2025–10.08.2026) с датой выписки (В13). Пусто — данных нет."""
    per = construction_period(ctx)
    out = []
    months, m_src, s_src = per["months"], per["months_src"], per["start_src"]
    same_src = s_src in ("construction", "air_inventory") and m_src == "construction"
    if months and m_src == "construction":
        span = ""
        if same_src and per["start"]:
            span = f" (с {per['start']}" + (f" по {per['end']}" if per["end"] else "") + ")"
        out.append(f"Строительство объекта осуществляется в течение {months} месяцев{span}.")
    elif months and m_src == "permit":
        p = per["permit"]
        out.append("Срок действия разрешения на строительство"
                   + (f" № {p['number']}" if p.get("number") else "")
                   + (f" от {p['date']}" if p.get("date") else "")
                   + (f" — до {p['valid_until']}" if p.get("valid_until") else "")
                   + f" ({months} месяцев).")
    if per["start"] and not same_src:
        if s_src == "nvos_extract":
            out.append("Дата ввода объекта в эксплуатацию (начала деятельности на объекте) по "
                       f"выписке из реестра объектов ОНВ — {per['start']}.")
        elif s_src == "registry":
            out.append(f"Дата внесения объекта в реестр объектов ОНВ — {per['start']}.")
        elif s_src == "permit":
            out.append(f"Дата выдачи разрешения на строительство — {per['start']}.")
        elif per["start"]:
            out.append(f"Начало периода инвентаризации — {per['start']}.")
    return out


def machinery(ctx: ReportContext) -> list[dict]:
    """Реестр техники: extra.machinery (ПОС п. 11.1 + график работы), а при
    его отсутствии — техника из распечаток ООС (extra.oos_machinery, без
    графика). Строка: {stage, name, brand, category, count, months, days,
    hours, izav, emits, engine, src}.

    emits — ТРИ состояния, как тип ИЗАВ (source_org; ПЛ-22, P4-8а): True —
    источник выбросов, False — не источник (электрооборудование, башенный
    кран), None — НЕ ОПРЕДЕЛЕНО. Запись с ключом engine (её заводит парсер
    ПОС, parsers/pos_equipment) читается по правилу парсера
    pos_equipment.emits_rule: привод не определён («») — None, сварочное
    оборудование — источник и на электроприводе; признак, выведенный парсером
    (pos_equipment.parser_emits), пересчитывается по тому же правилу — база,
    принятая до правки, печатает то же, что дал бы повторный приём; ручной
    emits — как записан. Раньше None превращался в «источник, если в названии
    нет слова электр»: бетононасос, компрессор, трамбовка и мойка колёс с
    неопределённым приводом стояли в ведомости «…являющихся источниками
    загрязнения атмосферы», а сварочный аппарат на электроприводе — в перечне
    «не являющееся источником». Прежняя догадка по слову «электр» осталась
    только для записей без ключа engine (ручной ввод старого вида) и для
    техники из распечаток ООС (from_oos — она там посчитана как источник)."""
    e = _extra(ctx)
    rows = []
    items = e.get("machinery")
    fallback = False
    if not isinstance(items, list) or not items:
        items = _oos_machinery_for_stage(ctx)
        fallback = True
    for m in items:
        if not isinstance(m, dict):
            continue
        name = str(_first(m, "name", "machine", "type"))
        if not name:
            continue
        cat = str(_first(m, "category", "purpose", "kind"))
        if fallback and cat.lower() in ("колесная", "колёсная", "гусеничная"):
            cat = ""
        emits = m.get("emits", m.get("is_source"))
        engine = str(m.get("engine") or "").strip() if "engine" in m else None
        if engine is not None and not fallback:
            from ecodoc.parsers import pos_equipment
            if emits is None or pos_equipment.parser_emits(m):
                emits = pos_equipment.emits_rule(name, engine)[0]
        elif emits is None:
            emits = not re.search(r"электр", (name + " " + cat).lower())
        rows.append({
            "stage": str(_first(m, "stage", "etap", "area")),
            "name": name, "brand": str(_first(m, "brand", "model", "mark")),
            "power": str(_first(m, "power")),
            "category": cat, "count": str(_first(m, "count", "qty", default="1")),
            "months": str(_first(m, "months", "month")),
            "days": str(_first(m, "days", "days_month")),
            "hours": str(_first(m, "hours", "hours_day")),
            "izav": str(_first(m, "izav", "source_number", "number")),
            "emits": None if emits is None else bool(emits),


            "engine": engine,
            "src": str(_first(m, "src", "source")),
            "from_oos": fallback,
        })
    return rows


def _oos_machinery_for_stage(ctx: ReportContext) -> list:
    """Техника из распечаток расчёта выбросов ООС (extra.oos_machinery) —
    техника СТРОЙКИ: в отчёт идёт только при отчётной стадии «строительство»
    (или «все»); у действующего объекта («эксплуатация» или без признаков
    стройки) она не печатается — у котельной нет «основных строительных
    машин» (ревизия 28.10.2026, волна 2, К5). Запись с собственной стадией
    берётся, когда её стадия совпадает с отчётной."""
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.parsers import oos_tables




    items = [oos_tables.machinery_record(m) for m in (_extra(ctx).get("oos_machinery") or [])
             if isinstance(m, dict)]
    if not items:
        return []
    stage = ss.site_stage(ctx)
    if stage == ss.STAGE_ALL:
        return items
    out = []
    for m in items:
        own = ss.norm_stage(m.get("stage"))
        if stage == ss.STAGE_BUILD:
            if own in ("", ss.STAGE_BUILD):
                out.append(m)
        elif stage and own == stage:
            out.append(m)
    return out


def _months_count(text: str) -> int:
    """«март» → 1, «апрель-октябрь» → 7, «март- октябрь» → 8; неразборчиво → 1."""
    low = str(text or "").lower()
    words = re.findall(r"[а-яё]+", low)
    found = []
    for w in words:
        for i, m in enumerate(MONTHS):

            ok = w in ("май", "мая", "мае") if m == "ма" else w.startswith(m)
            if ok:
                found.append(i)
                break
    if not found:
        return 1
    if len(found) >= 2 and re.search(r"[-–—]", low):
        a, b = found[0], found[-1]
        return b - a + 1 if b >= a else 1
    return len(set(found))


def machinery_hours(ctx: ReportContext) -> dict[str, dict]:
    """Часы работы ИЗАВ из графика техники: час/сут — максимум по машинам
    участка, часов за период — Σ (месяцев × дней/мес × час/сут) по строкам
    (эталон: 6501 — 6 ч/сут, 258 ч; 6503 — 2 ч/сут, 1440 ч)."""
    out: dict[str, dict] = {}
    for m in machinery(ctx):


        if not m["izav"] or m["emits"] is not True:
            continue
        h, d = _num(m["hours"]), _num(m["days"])
        rec = out.setdefault(m["izav"], {"hours_day": 0.0, "hours_year": 0.0})
        if h:
            rec["hours_day"] = max(rec["hours_day"], h)
        if h and d:
            rec["hours_year"] += _months_count(m["months"]) * d * h
    return {k: {"hours_day": fmt(v["hours_day"], 2) if v["hours_day"] else "",
                "hours_year": fmt(v["hours_year"], 1) if v["hours_year"] else ""}
            for k, v in out.items()}


def sources(ctx: ReportContext) -> list[dict]:
    """Источники выбросов из разобранных документов + параметры ИЗАВ.

    Ключи параметров читаются с синонимами: программа получает их и от ИИ
    (analyzer), и из выгрузок «Эколога», и из ручного ввода в GUI.
    У неорганизованного (площадного) источника «ширина» из ООС прил. 7 — это
    ширина площадного источника (area_width), а не устья (ЭКОДОК-4: «50»
    попадало в графу 8 табл. 4.2.1). Перечень отсортирован по номеру ИЗАВ.
    """




    from ecodoc.core import sanitize
    from ecodoc.core import sanitize_sources as ss
    hours = machinery_hours(ctx)
    out = []
    for s in ss.report_sources(ctx):
        subs = []
        groups = []
        seen: dict[str, dict] = {}


        repeats: dict[str, dict] = {}
        for p in (s.get("pollutants") or []):
            if not isinstance(p, dict):
                continue
            code = sanitize.norm_code(_first(p, "code")) or str(_first(p, "code"))
            row = {"code": code, "name": str(_first(p, "name")),
                   "g_s": _first(p, "g_s", "gs", "max_g_s"),
                   "t_year": _first(p, "t_year", "t_god", "year"),
                   "conc": _first(p, "conc", "concentration", "mg_m3")}
            if sanitize.is_sum_group(code):



                groups.append(row)
                continue
            key = code or row["name"].lower()
            if key and key in seen:




                rep = repeats.setdefault(key, {"code": code or row["name"], "name": row["name"],
                                               "count": 1, "diffs": []})
                rep["count"] += 1
                rep["diffs"] += _value_diffs(seen[key], row, _POLL_FIELDS)
                continue
            if key:
                seen[key] = row
            subs.append(row)
        kind = str(s.get("kind") or "")
        num = str(s.get("number") or "")





        kind = ss.number_kind(num) or kind
        org = source_org({"kind": kind, "type_code": _first(s, "type_code"),
                          "type": _first(s, "type", "izav_type")})
        if not kind.strip() and org is not None:

            kind = "организованный" if org else "неорганизованный"
        unorg = org is False
        width = _first(s, "width")
        area_width = _first(s, "area_width")
        if unorg and not area_width and not _zero(width):
            area_width, width = width, ""
        h = hours.get(num, {})
        out.append({
            "number": num, "name": str(s.get("name") or ""), "kind": kind,



            "org": org,
            "stage": ss.norm_stage(s.get("stage")),
            "source": str(s.get("source") or ""),
            "type": str(_first(s, "type", "izav_type",
                               default=("площадной" if unorg
                                        else "точечный" if org else ""))),



            "type_code": str(_first(s, "type_code")),
            "count": _first(s, "count", "number_of", default="1"),
            "height": _first(s, "height", "h"),
            "diameter": _first(s, "diameter", "d"),
            "length": _first(s, "length"), "width": width,
            "x1": _first(s, "x1", "x"), "y1": _first(s, "y1", "y"),
            "x2": _first(s, "x2"), "y2": _first(s, "y2"),
            "area_width": area_width,


            "mode": _first(s, "mode", "regime"),
            "speed": _first(s, "speed", "velocity", "w0"),
            "speed_v": _first(s, "speed_v", "vertical_speed"),
            "volume": _first(s, "volume", "flow", "v1"),
            "temperature": _first(s, "temperature", "temp", "t"),
            "density": _first(s, "density"),
            "workshop": _first(s, "workshop", "ceh"), "site": _first(s, "site", "uchastok"),
            "emitters": [e for e in (s.get("emitters") or []) if isinstance(e, dict)],
            "gou": _first(s, "gou", "cleaning"),
            "hours_day": _first(s, "hours_day", default=h.get("hours_day", "")),
            "hours_year": _first(s, "hours_year", default=h.get("hours_year", "")),
            "method": _first(s, "method", "methodology"),



            "program": str(_first(s, "program", "software", "calc_program")),
            "measured": bool(s.get("measured")),
            "note": str(_first(s, "note", "comment")),
            "src": str(s.get("_src") or ""),
            "pollutants": subs,

            "sum_groups": groups,



            "records": 1, "repeats": list(repeats.values()), "dup_diffs": [],
            "dup_added": []})
    out = _merge_duplicate_sources(out)
    out.sort(key=lambda s: _sort_key(s["number"]))
    return out















_POLL_FIELDS = (("g_s", "г/с"), ("t_year", "т/год"), ("conc", "мг/м3"))


_PARAM_FIELDS = (("height", "высота, м"), ("diameter", "диаметр, м"), ("length", "длина, м"),
                 ("width", "ширина, м"), ("area_width", "ширина площадного, м"),
                 ("x1", "X1"), ("y1", "Y1"), ("x2", "X2"), ("y2", "Y2"),
                 ("speed", "скорость ГВС, м/с"), ("volume", "объём ГВС, м3/с"),
                 ("temperature", "температура ГВС, °C"), ("density", "плотность ГВС, кг/м3"))


def _same_value(a, b) -> bool:
    """Одно и то же значение: числа — по величине («0,018425» ≡ «0.018425»),
    прочее — текст без регистра и краевых пробелов."""
    x, y = _num(a), _num(b)
    if x is not None and y is not None:
        return abs(x - y) <= 1e-12 * max(abs(x), abs(y), 1e-30)
    return str(a).strip().lower() == str(b).strip().lower()


def _value_diffs(first: dict, other: dict, fields) -> list[str]:
    """Расхождения other с first по полям fields [(ключ, подпись)]: «т/год
    0,018425 и 0,02». Пустое в first дополняется из other (не расхождение)."""
    out = []
    for k, label in fields:
        a, b = first.get(k), other.get(k)
        if b in (None, ""):
            continue
        if a in (None, ""):
            first[k] = b
            continue
        if not _same_value(a, b):
            out.append(f"{label} {_ru_value(a)} и {_ru_value(b)}")
    return out


def _ru_value(value) -> str:
    """Значение в тексте замечания — с запятой, как записано (без округления
    и без экспоненты: «9E-7» → «0,0000009», ПЛ-226)."""
    if _num(value) is None:
        return str(value).strip()
    return core_num.plain(value).strip().replace(".", ",")


def _norm_text(value) -> str:
    """Текст для сравнения записей источника: без регистра, ё ≡ е, без знаков
    препинания и лишних пробелов («Котёл.» ≡ «котел»)."""
    t = str(value or "").lower().replace("ё", "е")
    return " ".join(re.sub(r"[^\w]+", " ", t).split())


def _differ(a, b) -> bool:
    """Оба значения заданы и после нормализации разные (пустое — не довод)."""
    x, y = _norm_text(a), _norm_text(b)
    return bool(x and y and x != y)





_IDENTITY_FIELDS = (("site", "площадка"), ("workshop", "цех"), ("name", "наименование"))


def _same_source(a: dict, b: dict) -> bool:
    """Две записи одного № и стадии — один источник: площадка, цех и
    наименование совпадают или в одной из записей пусты."""
    return not any(_differ(a.get(k), b.get(k)) for k, _ in _IDENTITY_FIELDS)


def _merge_duplicate_sources(items: list[dict]) -> list[dict]:
    """Слить записи sources() одного ИЗАВ (тот же № — «0002» ≡ «2» —, та же
    стадия, а площадка, цех и наименование совпадают или в одной из записей
    пусты) в одну строку; источник без номера не сливается (не опознать).
    Тот же номер у источника другой площадки / цеха или с другим
    наименованием — РАЗНЫЕ источники: не сливаются (раньше сливались только
    по номеру и стадии — массы второго источника по общим веществам выпадали
    из сводки, ПЭК и НДВ, его прочие вещества приписывались чужому источнику,
    а пробел советовал «оставьте одну запись»); совпадение номеров называют
    number_clashes() / gaps(), документ — ЧЕРНОВИК_ (number_clash_conflicts)."""
    from ecodoc.core import sanitize
    index: dict[tuple, list[dict]] = {}
    out: list[dict] = []
    for s in items:
        num = _izav_no(s["number"])
        key = (num, s["stage"]) if num else None
        first = next((c for c in index.get(key, []) if _same_source(c, s)), None) if key else None
        if first is None:
            if key:
                index.setdefault(key, []).append(s)
            out.append(s)
            continue
        first["records"] += 1
        for k in ("site", "workshop"):
            if not str(first.get(k) or "").strip() and str(s.get(k) or "").strip():
                first[k] = s[k]
        diffs = _value_diffs(first, s, _PARAM_FIELDS)
        by = {sanitize.norm_code(p["code"]) or p["code"] or p["name"].lower(): p
              for p in first["pollutants"]}
        for p in s["pollutants"]:
            k = sanitize.norm_code(p["code"]) or p["code"] or p["name"].lower()
            q = by.get(k)
            if q is None:
                first["pollutants"].append(p)
                by[k] = p
                first["dup_added"].append(p["code"] or p["name"])
                continue
            d = _value_diffs(q, p, _POLL_FIELDS)
            if d:
                diffs.append(f"{p['code'] or p['name']} — {', '.join(d)}")
        have = {g["code"] for g in first["sum_groups"]}
        first["sum_groups"] += [g for g in s["sum_groups"] if g["code"] not in have]
        first["repeats"] += s["repeats"]
        if not first["emitters"]:
            first["emitters"] = s["emitters"]
        if not first["name"] and s["name"]:
            first["name"] = s["name"]
        if s["src"] and s["src"] not in first["src"].split("; "):
            first["src"] = "; ".join(x for x in (first["src"], s["src"]) if x)
        first["dup_diffs"] += diffs
    return out


def source_duplicates(ctx: ReportContext) -> list[dict]:
    """Источники отчётной стадии с дублями (ПЛ-214, Х-93 п. 2): [{number,
    name, records (записей базы слито в строку), diffs (расхождения
    повторной записи), added (вещества из повторной записи), repeats
    (вещество повторено внутри записи: {code, name, count, diffs})}]."""
    out = []
    for s in sources(ctx):
        if s["records"] > 1 or s["repeats"]:
            out.append({"number": s["number"], "name": s["name"], "records": s["records"],
                        "diffs": list(s["dup_diffs"]), "added": list(s["dup_added"]),
                        "repeats": list(s["repeats"])})
    return out


def duplicate_conflicts(ctx: ReportContext) -> list[str]:
    """Дубли с РАЗНЫМИ числами — документ ЧЕРНОВИК_ до решения: «ИЗАВ 6501»
    (источник записан дважды) / «ИЗАВ 6501: 0301» (вещество у источника)."""
    out = []
    for d in source_duplicates(ctx):
        if d["records"] > 1 and d["diffs"]:
            out.append(f"ИЗАВ {d['number']}")
        out += [f"ИЗАВ {d['number']}: {r['code']}" for r in d["repeats"] if r["diffs"]]
    return out


def numbering_by_site_confirmed(ctx: ReportContext) -> bool:
    """Пользователь подтвердил нумерацию ИЗАВ в пределах площадки / цеха
    (extra.air_inventory.izav_numbering_by_site = true): одинаковые номера у
    источников РАЗНЫХ площадок / цехов — не повод для черновика. Умолчание —
    не подтверждено (ревью ЗП-1 B3)."""
    v = cfg(ctx).get("izav_numbering_by_site")
    return v is True or str(v).strip().lower() in ("true", "1", "да")


def number_clashes(ctx: ReportContext) -> list[dict]:
    """Под одним № ИЗАВ (и стадией) записаны РАЗНЫЕ источники — другая
    площадка, цех или наименование (_same_source): [{number, stage, items:
    [{name, site, workshop}], by_site (все пары различаются площадкой или
    цехом — нумерация в пределах площадки / цеха), confirmed (такая
    нумерация подтверждена пользователем)}]. Записи не слиты: каждый
    источник — своей строкой со своими выбросами."""
    groups: dict[tuple, list[dict]] = {}
    for s in sources(ctx):
        num = _izav_no(s["number"])
        if num:
            groups.setdefault((num, s["stage"]), []).append(s)
    confirmed = numbering_by_site_confirmed(ctx)
    out = []
    for (_, stage), rows in groups.items():
        if len(rows) < 2:
            continue
        by_site = all(_differ(a["site"], b["site"]) or _differ(a["workshop"], b["workshop"])
                      for i, a in enumerate(rows) for b in rows[i + 1:])
        out.append({"number": rows[0]["number"], "stage": stage,
                    "items": [{"name": r["name"], "site": str(r["site"] or ""),
                               "workshop": str(r["workshop"] or "")} for r in rows],
                    "by_site": by_site, "confirmed": by_site and confirmed})
    return out


def number_clash_conflicts(ctx: ReportContext) -> list[str]:
    """Номера ИЗАВ, под которыми записаны разные источники, — документ
    ЧЕРНОВИК_ до решения (перенумеровать или подтвердить нумерацию по
    площадкам / цехам): «ИЗАВ 0001»."""
    return [f"ИЗАВ {c['number']}" for c in number_clashes(ctx) if not c["confirmed"]]


def number_clash_gaps(ctx: ReportContext) -> list[str]:
    """Строки gaps() о совпадении номеров разных источников."""
    out = []
    for c in number_clashes(ctx):
        if c["confirmed"]:
            continue
        what = "; ".join(
            (f"«{i['name']}»" if i["name"] else "без наименования")
            + (" (" + ", ".join(x for x in (f"площадка «{i['site']}»" if i["site"] else "",
                                            f"цех «{i['workshop']}»" if i["workshop"] else "") if x) + ")"
               if i["site"] or i["workshop"] else "")
            for i in c["items"])
        line = (f"под номером {c['number']} записаны разные источники: {what} — записи не слиты, каждый "
                "источник в отчёте своей строкой со своими выбросами; проверьте нумерацию ИЗАВ "
                f"(номера в записях источников выбросов — {JSON_PLACE}): номер должен указывать "
                "один источник")
        if c["by_site"]:
            line += ("; если ИЗАВ нумеруются в пределах площадки / цеха, подтвердите это: "
                     + places.json_place("отдельная нумерация",
                                         '"air_inventory": {"izav_numbering_by_site": true}'))
        out.append(line + "; до решения отчёт выпускается как ЧЕРНОВИК_")
    return out


def _times(n: int) -> str:
    return "дважды" if n == 2 else f"{n} раза" if 2 < n < 5 else f"{n} раз"


def duplicate_gaps(ctx: ReportContext) -> list[str]:
    """Строки gaps() о дублях источников и веществ (ПЛ-214, Х-93 п. 2)."""
    out = []
    for d in source_duplicates(ctx):
        head = f"источник {d['number']}" + (f" «{d['name']}»" if d["name"] else "")
        if d["records"] > 1 and d["diffs"]:
            out.append(f"{head} записан в базе {_times(d['records'])} с разными значениями: "
                       + "; ".join(d["diffs"])
                       + " — значения не складывались, в отчёт взята первая запись; оставьте одну "
                         "запись (" + SOURCES_WORDS + "); до решения отчёт выпускается как ЧЕРНОВИК_")
        elif d["records"] > 1:
            out.append(f"{head} записан в базе {_times(d['records'])} — записи слиты в одну строку, "
                       "итоги не удвоены"
                       + (f"; вещества {', '.join(d['added'])} — из повторной записи" if d["added"] else "")
                       + "; удалите повтор из базы (" + SOURCES_WORDS + ")")
        for r in d["repeats"]:
            what = f"у источника {d['number']} вещество {r['code']}" + \
                (f" «{r['name']}»" if r["name"] and r["name"] != r["code"] else "") + \
                f" записано {_times(r['count'])}"
            if r["diffs"]:
                out.append(what + " с разными значениями: " + "; ".join(r["diffs"])
                           + " — значения не складывались, в отчёт взято первое; оставьте одну "
                             "запись (вещества источника — " + SOURCES_WORDS + "); до решения отчёт "
                             "выпускается как ЧЕРНОВИК_")
            else:
                out.append(what + " с одинаковыми значениями — взята одна запись; удалите повтор "
                                  "(вещества источника — " + SOURCES_WORDS + ")")
    return out + number_clash_gaps(ctx)


def source_org(s: dict) -> bool | None:
    """Тип ИЗАВ — ОДНО правило для инвентаризации и 2-ТП (воздух)
    (reports/tp2_air/report._src_org вызывает эту функцию; Х-47): True —
    организованный, False — неорганизованный, None — тип НЕ ОПРЕДЕЛЁН. По
    умолчанию организованным источник не считается: раньше ИЗАВ «В1» с пустым
    kind молча шёл в «организованные» (число ИЗАВ, графа «в т.ч. от
    организованных» табл. 3.7, текст «Организованный источник»). Запись
    sources() несёт готовый ответ в ключе org — остальным генераторам
    (НДВ, ПЭК) читать его, а не слово в kind.

    sources() уже выставил kind по номеру (0001–5999 — организованные,
    6001–9999 — неорганизованные), иначе — как записано в базе
    («организованный» / «неорганизованный»; вид «точечный» / «площадной» в том
    же поле читается так же). Иное или пустое значение: записанный код типа
    ИЗАВ (классификация УПРЗА, parsers/oos_air_tables: 1 точечный,
    3 неорганизованный … — то же правило, каким приём ставит kind) и, при
    пустом kind, записанный вид источника; иначе тип неизвестен."""
    kind = str(s.get("kind") or "").strip().lower()
    if "неорг" in kind or "площад" in kind:
        return False
    if kind.startswith(("орг", "точечн")):
        return True
    code = str(s.get("type_code") or "").strip()
    if code.isdigit():
        try:
            from ecodoc.parsers.oos_air_tables import _ORGANIZED_TYPES, TYPES
        except Exception:
            TYPES, _ORGANIZED_TYPES = {1: "точечный", 3: "неорганизованный"}, {1}
        if int(code) in TYPES:
            return int(code) in _ORGANIZED_TYPES
    if not kind:


        typ = str(s.get("type") or "").strip().lower()
        if "неорг" in typ or "площад" in typ:
            return False
        if typ.startswith("точечн"):
            return True
    return None


def _org_of(s: dict) -> bool | None:
    """Тип источника из записи sources() (ключ org) либо по правилу source_org."""
    return s["org"] if "org" in s else source_org(s)


def izav_label(s: dict) -> str:
    """ИЗАВ в тексте замечания: «ИЗАВ В1 «Труба котельной»»."""
    num = str(s.get("number") or "").strip()
    name = str(s.get("name") or "").strip()
    return ("ИЗАВ " + num if num else "ИЗАВ без номера") + (f" «{name}»" if name else "")


def untyped_sources(ctx: ReportContext) -> list[dict]:
    """ИЗАВ отчётной стадии, тип которых не определён (source_org → None)."""
    return [s for s in sources(ctx) if s["org"] is None]


def air_pollutants(ctx: ReportContext) -> list[dict]:
    """Вещества-выбросы с массами (валовые за год) из ctx.pollutants."""
    out = []
    for p in ctx.pollutants:
        if p.medium != Medium.AIR:
            continue
        total = sum(x for x in (_num(p.mass_norm), _num(p.mass_limit),
                                _num(p.mass_over)) if x)
        out.append({"code": p.code or "", "name": p.name or "",
                    "norm": _num(p.mass_norm), "limit": _num(p.mass_limit),
                    "over": _num(p.mass_over), "total": total or None,
                    "source": p.source or ""})
    return out
















SUBSTANCE_FIELDS = ("pdk_mr", "pdk_ss", "pdk_sg", "obuv", "hazard")
SUBSTANCE_LABELS = {"pdk_mr": "ПДК м.р.", "pdk_ss": "ПДК с.с.", "pdk_sg": "ПДК с.г.",
                    "obuv": "ОБУВ", "hazard": "класс опасности",
                    "state": "агрегатное состояние"}
_SUBSTANCE_ALIASES = {"pdk_mr": ("pdk_mr", "pdkmr", "pdk_max"),
                      "pdk_ss": ("pdk_ss", "pdkss"), "pdk_sg": ("pdk_sg", "pdksg", "pdk_year"),
                      "obuv": ("obuv", "ОБУВ"),
                      "hazard": ("hazard", "hazard_class", "class", "klass")}
_NUM_TEXT_RX = re.compile(r"^-?\d+(?:[.,]\d+)?$")


def _state_of(value) -> str:
    """Агрегатное состояние из ручной записи: «solid» (твёрдое, пыль,
    аэрозоль), «gas» (жидкое / газообразное / пары), «» — не распознано."""
    low = str(value or "").strip().lower().replace("ё", "е")
    if not low:
        return ""
    if re.search(r"тверд|solid|пыл|аэрозол|взвеш", low):
        return "solid"
    if re.search(r"газ|жидк|пар|gas|liquid", low):
        return "gas"
    return ""


def _ref_text(value) -> str:
    """Ручное значение справки → текст документа: число — с запятой («0.5» →
    «0,5»), прочее — как записано."""
    s = str(value if value is not None else "").strip()
    return s.replace(".", ",") if _NUM_TEXT_RX.match(s) else s


def manual_substances(ctx: ReportContext) -> dict[str, dict]:
    """Ручные сведения о веществах объекта: {код (4 цифры): {pdk_mr, pdk_ss,
    pdk_sg, obuv, hazard, state, state_raw, basis}} — только заданные поля.
    Источники: extra.air_inventory.substances (словарь по коду или список
    записей с code) и прежний extra.air_inventory.hazard_classes ({код: класс})."""
    from ecodoc.core import sanitize
    c = cfg(ctx)
    out: dict[str, dict] = {}

    def key(code) -> str:
        return sanitize.norm_code(code) or str(code or "").strip()

    raw = c.get("substances")
    items = []
    if isinstance(raw, dict):
        items = [(k, v) for k, v in raw.items() if isinstance(v, dict)]
    elif isinstance(raw, list):
        items = [(v.get("code"), v) for v in raw if isinstance(v, dict)]
    for code, rec in items:
        k = key(code)
        if not k:
            continue
        m = out.setdefault(k, {})
        for field, aliases in _SUBSTANCE_ALIASES.items():
            v = _first(rec, *aliases)
            if v not in (None, ""):
                m[field] = _ref_text(v)
        st = _first(rec, "state", "aggregate", "agg_state", "состояние")
        if st not in (None, ""):
            m["state_raw"] = str(st).strip()
            if _state_of(st):
                m["state"] = _state_of(st)
        if rec.get("solid") is True and "state" not in m:
            m["state"] = "solid"
        basis = _first(rec, "basis", "source", "src")
        if basis:
            m["basis"] = str(basis).strip()
    classes = c.get("hazard_classes")
    if isinstance(classes, dict):
        for code, cls in classes.items():
            k = key(code)
            if k and cls not in (None, "") and "hazard" not in out.get(k, {}):
                out.setdefault(k, {})["hazard"] = _ref_text(cls)
    return out


def substance_ref(ctx: ReportContext, code) -> dict:
    """Справка по веществу для документов объекта: общий справочник
    (refdata.air_substance / air_state) с наложением ручных сведений объекта
    (manual_substances). Ключи: code, name, pdk_mr, pdk_ss, pdk_sg, obuv,
    hazard, state («solid» / «gas» / «»), solid, manual ({поле: ручное
    значение} — что взято из ручного ввода), given (поля, заданные вручную, —
    и те, что совпали со справочником: их текст печатается как записан),
    conflicts ([(поле, ручное, справочник)] — ручное значение отличается от
    справочника; печатается ручное, расхождение — в gaps()), basis.

    ОБЩИЙ ВХОД для документов одной базы (второй заход зоны B3, замечание
    ревьюера 2): по нему печатают ПДК / класс и раскладывают «твёрдые /
    жидкие и газообразные» инвентаризация (табл. 1, 4.4.1), проект НДВ
    (ndv_project.substances), программа ПЭК (pek_program.air_summary) и —
    через сводку substance_totals — 2-ТП (воздух). Читать справочник в
    обход (refdata.air_substance) в этих местах нельзя: документы разойдутся
    в числе и массе твёрдых (tests/test_air_inventory.
    test_manual_substance_same_in_all_documents)."""
    from ecodoc.core import sanitize
    ref = refdata.air_substance(code)
    out = {k: ref.get(k, "") for k in ("code", "name") + SUBSTANCE_FIELDS}
    out["state"] = refdata.air_state(code)
    man = manual_substances(ctx).get(sanitize.norm_code(code) or str(code or "").strip(), {})
    manual: dict[str, str] = {}
    conflicts: list[tuple[str, str, str]] = []

    def same(a: str, b: str) -> bool:
        na, nb = _num(a), _num(b)
        if na is not None and nb is not None:
            return na == nb
        a, b = (re.sub(r"[–—−]", "-", str(x).strip().lower()) for x in (a, b))
        return a == b

    for field in SUBSTANCE_FIELDS + ("state",):
        v = man.get(field)
        if v in (None, ""):
            continue
        if out[field] and not same(out[field], v):
            conflicts.append((field, v, out[field]))
        if not out[field] or not same(out[field], v):
            manual[field] = v
        out[field] = v
    out["solid"] = out["state"] == "solid"
    out["manual"], out["conflicts"] = manual, conflicts
    out["given"] = tuple(f for f in SUBSTANCE_FIELDS + ("state",) if man.get(f) not in (None, ""))
    out["state_raw"] = man.get("state_raw", "")
    out["basis"] = man.get("basis", "")
    return out


def _aggregate(ctx: ReportContext) -> tuple[list[dict], dict]:
    """Сводка по веществам + заметки о том, что в сводку не взято.

    В отчёте «Полный перечень ЗВ» и табл. 3.7 строятся от источников (как в
    «Экологе»). Вещество вкладки ВЫБРОСЫ без разбивки по источникам берётся
    с валовой массой только у действующего предприятия без стадий; при
    заданной стадии площадки (стройка) вещества, которых нет у источников
    отчётной стадии, в сводку не идут (СР-ИНВ № 2: 2704 трубы эксплуатации
    и 0401 попадали в таблицу 1 стройки) — они перечисляются в gaps().

    Заметки (второй элемент; «принято + отклонено + сомнения = пришло»):
    foreign — вещества вкладки без источника отчётной стадии; dropped —
    0401-дубль; groups — группы суммации 6xxx, записанные как вещества (у
    источника или во вкладке ВЫБРОСЫ): в сводку и итоги не идут — их масса
    уже учтена кодами веществ группы (Х-45: раньше 6204 шла отдельной строкой
    — двойной счёт в табл. 1 и 4.4.1); duplicates — вещество записано во
    вкладке ВЫБРОСЫ несколько раз: правило сводки прежнее (Σ по источникам, а
    без них — одна запись, первая с массой), но не молча — все массы
    называет gaps() (Х-44); untyped — ИЗАВ, тип которого не определён
    (source_org → None): их выброс в «организованные» не относится (Х-47);
    negative — отрицательная масса (у источника или во вкладке ВЫБРОСЫ;
    Х-93 п. 1): раньше она уменьшала сводку и порог 2-ТП (Х-43); теперь в
    сводку не берётся (масса источника — 0 в сумме, запись вкладки — целиком
    мимо), запись {code, name, where, unit, value} называет gaps(), документ —
    ЧЕРНОВИК_ (draft_reasons). Если у источников вещества в сумме 0 и сводка
    взяла массу вкладки ВЫБРОСЫ, запись о массе т/год у ИЗАВ несёт tab_used —
    эту массу вкладки (Х-196: раньше подстановка шла молча).

    tab_t строки — масса вкладки ВЫБРОСЫ, взятая без источника (вещество без
    источников — вся масса; у источников 0 — масса вкладки): таблицы «источник
    × вещество» печатают её строкой «по вкладке ВЫБРОСЫ (источник не указан)»,
    иначе итог вещества не равен сумме его строк (Х-198, объект Б: 0143 у
    ИЗАВ 6504 — 0 т, во вкладке 0,000026 т).

    Строка сводки несёт и раскладку для табл. 3.7 — по ИЗАВ, на которых стоит
    ГОУ (Х-46): t_raw — выброс минуя ГОУ, t_org — его часть от организованных
    ИЗАВ, org_known — известна ли она (False — масса вкладки без разбивки по
    источникам либо часть выброса идёт от ИЗАВ без типа: untyped {ИЗАВ: т};
    масса вкладки у вещества, записанного только у неорганизованных ИЗАВ, —
    известна: ноль), t_out — выброс после ГОУ, t_in — поступило на очистку,
    t_caught — уловлено, gou / gou_no_eff — установки вещества (без
    эффективности), carriers — типы ИЗАВ, у которых записано вещество.

    0401 «углеводороды» — сумма составляющих распечатки АТП: «Эколог»
    распределяет её в 2704 (бензин) / 2732 (керосин), в документы 0401 не
    попадает (план 1.13). Отбрасывается как дубль при совпадении массы
    (допуск 0,5 %) с 2732, 2704 или их суммой — по сводке и по каждому
    источнику (ревью зоны A № 5: бензиновая техника даёт 0401 → 2704).
    """
    from ecodoc.core import sanitize
    from ecodoc.core import sanitize_sources as ss
    agg: dict[str, dict] = {}
    notes = {"foreign": [], "dropped": [], "groups": [], "duplicates": [], "untyped": [],
             "negative": []}
    srcs = sources(ctx)
    by_izav, whole = _gou_index(ctx)

    def positive(value, where: str, p: dict, unit: str) -> float:
        """Масса для сводки: отрицательная (Х-93 п. 1) — не принимается
        (0 в сумме) и не молча: notes['negative'] → gaps(), ЧЕРНОВИК_."""
        v = _num(value) or 0.0
        if v < 0:
            notes["negative"].append({"code": p["code"], "name": p["name"], "where": where,
                                      "unit": unit, "value": v})
            return 0.0
        return v

    def blank(code: str, name: str, from_sources: bool) -> dict:
        return {"code": code, "name": name, "g_s": 0.0, "t_year": 0.0, "t_org": 0.0,
                "from_sources": from_sources,





                "tab_t": 0.0,

                "src_t": 0.0, "t_out": 0.0, "t_in": 0.0, "t_caught": 0.0,
                "gou": [], "gou_no_eff": [], "untyped": {},


                "carriers": []}

    for s in srcs:
        org = s["org"]
        if org is None:
            notes["untyped"].append(s)
        gous = by_izav.get(_izav_no(s["number"]), []) + whole
        for g in s["sum_groups"]:
            notes["groups"].append({"code": g["code"], "name": g["name"],
                                    "t_year": _num(g["t_year"]) or 0.0,
                                    "g_s": _num(g["g_s"]) or 0.0,
                                    "where": f"ИЗАВ № {s['number'] or '—'}"})
        for p in s["pollutants"]:
            key = sanitize.norm_code(p["code"]) or p["code"] or p["name"].lower()
            if not key:
                continue
            a = agg.setdefault(key, blank(p["code"], p["name"], True))
            a["name"] = a["name"] or p["name"]
            if org not in a["carriers"]:
                a["carriers"].append(org)
            where = f"ИЗАВ № {s['number'] or '—'}"
            a["g_s"] += positive(p["g_s"], where, p, "г/с")
            t = positive(p["t_year"], where, p, "т/год")
            a["t_year"] += t
            a["src_t"] += t
            g = _gou_for(gous, p["code"])
            if g is not None:
                _account_gou(a, t, g)
            elif org:
                a["t_org"] += t
            elif org is None and t:


                label = izav_label(s)
                a["untyped"][label] = a["untyped"].get(label, 0.0) + t
    stage = ss.site_stage(ctx)
    strict = bool(stage) and stage != ss.STAGE_ALL and any(s["pollutants"] for s in srcs)
    tab: dict[str, list[dict]] = {}
    for p in air_pollutants(ctx):
        key = sanitize.norm_code(p["code"]) or p["code"] or p["name"].lower()
        if not key:
            continue
        if sanitize.is_sum_group(p["code"]):

            notes["groups"].append({"code": sanitize.norm_code(p["code"]), "name": p["name"],
                                    "t_year": p["total"] or 0.0, "g_s": 0.0,
                                    "where": "вкладка ВЫБРОСЫ"})
            continue
        neg = [x for x in (p["norm"], p["limit"], p["over"]) if x is not None and x < 0]
        if neg:


            notes["negative"].append({"code": p["code"], "name": p["name"], "where": "вкладка ВЫБРОСЫ",
                                      "unit": "т/год", "value": neg[0]})
            continue
        a = agg.get(key)
        if a is None:
            if strict:
                notes["foreign"].append(p)
                continue
            a = agg[key] = blank(p["code"], p["name"], False)
            a["t_year"] = a["tab_t"] = p["total"] or 0.0
        elif not a["t_year"] and p["total"]:
            a["t_year"] = a["tab_t"] = p["total"]
        tab.setdefault(key, []).append(p)



    for n in notes["negative"]:
        if n["unit"] != "т/год" or not str(n["where"]).startswith("ИЗАВ"):
            continue
        key = sanitize.norm_code(n["code"]) or n["code"] or str(n["name"] or "").lower()
        a = agg.get(key)
        if a is not None and a["from_sources"] and a["tab_t"]:
            n["tab_used"] = a["tab_t"]



    for key, recs in tab.items():
        masses = [p["total"] for p in recs if p["total"]]
        if len(masses) > 1:
            a = agg[key]
            notes["duplicates"].append({
                "code": sanitize.norm_code(a["code"]) or a["code"], "name": a["name"],
                "masses": masses, "used": a["t_year"], "from_sources": a["from_sources"]})


    twin = _hydrocarbon_twin(agg, srcs)
    if twin:
        dropped = agg.pop("0401")
        dropped["twin"] = twin
        notes["dropped"].append(dropped)
    rows = list(agg.values())
    for r in rows:




        r["state"] = substance_ref(ctx, r["code"])["state"]
        r["solid"] = r["state"] == "solid"



        t = r["t_year"]
        if r["from_sources"] and r["src_t"] > 0:
            raw = t - r["t_out"]
            r["t_raw"] = 0.0 if abs(raw) < 1e-9 else raw
            r["org_known"] = not r["untyped"]
        else:
            r.update(t_org=0.0, t_out=0.0, t_in=0.0, t_caught=0.0, gou=[], gou_no_eff=[],
                     untyped={})
            g = _gou_for(whole, r["code"])
            if g is not None:
                _account_gou(r, t, g)
            r["t_raw"] = 0.0 if g is not None else t





            r["org_known"] = r["carriers"] == [False]
    rows.sort(key=lambda r: (not r["solid"], r["code"] or "9999", r["name"]))
    return rows, notes









def _izav_no(value) -> str:
    """№ ИЗАВ для сопоставления ГОУ с источником: «0002» ≡ «2»."""
    s = str(value or "").strip()
    return s.lstrip("0") or ("0" if s else "")


def _gou_codes(g: dict) -> set[str]:
    """Коды веществ, которые очищает ГОУ (pollutants: [{code, name}])."""
    from ecodoc.core import sanitize
    return {sanitize.norm_code(sub.get("code")) or str(sub.get("code"))
            for sub in (g.get("pollutants") or [])
            if isinstance(sub, dict) and sub.get("code")}


def gou_label(g: dict) -> str:
    """ГОУ в тексте замечания: «Циклон ЦН-15» (ИЗАВ 0002)."""
    name = str(_first(g, "name", "type", default="ГОУ")).strip()
    izav = str(g.get("izav") or "").strip()
    return f"«{name}»" + (f" (ИЗАВ {izav})" if izav else "")


def _gou_index(ctx: ReportContext) -> tuple[dict[str, list[dict]], list[dict]]:
    """(ГОУ по № ИЗАВ, ГОУ без № ИЗАВ — «на весь объект») из gou_list()."""
    by_izav: dict[str, list[dict]] = {}
    whole: list[dict] = []
    for g in gou_list(ctx):
        num = _izav_no(g.get("izav"))
        (by_izav.setdefault(num, []) if num else whole).append(g)
    return by_izav, whole


def _gou_for(gous: list[dict], code) -> dict | None:
    """Первая ГОУ из списка, очищающая вещество с этим кодом."""
    from ecodoc.core import sanitize
    c = sanitize.norm_code(code) or str(code or "")
    if not c:
        return None
    return next((g for g in gous if c in _gou_codes(g)), None)


def _account_gou(a: dict, t: float, g: dict) -> None:
    """Учесть выброс t, прошедший ГОУ g, в строке сводки a: «после ГОУ»,
    «поступило» = t / (1 − эффективность) (refdata.gou_efficiency_value:
    фактическая, иначе проектная, %); эффективность не задана или вне
    (0; 100) — поступило = выброс, уловленное не считается (gaps() просит
    эффективность)."""
    eff = refdata.gou_efficiency_value(g)
    e = float(eff) if eff is not None else 0.0
    known = 0.0 < e < 100.0
    inc = t * 100.0 / (100.0 - e) if known else t
    a["t_out"] += t
    a["t_in"] += inc
    a["t_caught"] += inc - t
    label = gou_label(g)
    if label not in a["gou"]:
        a["gou"].append(label)
    if not known and label not in a["gou_no_eff"]:
        a["gou_no_eff"].append(label)


def gou_unused(ctx: ReportContext) -> list[str]:
    """ГОУ базы, не отнесённые ни к одному выбросу (в табл. 3.7 их очистка не
    показана), — с причиной по каждой: не указаны очищаемые вещества
    (pollutants с кодами); ИЗАВ установки нет среди источников отчётной
    стадии; у её ИЗАВ нет веществ из её перечня либо не указана их масса в
    т/год; у установки без № ИЗАВ нет её веществ в сводке. Причины и слова —
    те же, что у формы 2-ТП (reports/tp2_air/report.gou_unused)."""
    from ecodoc.core import sanitize
    srcs = sources(ctx)
    in_summary = {sanitize.norm_code(r["code"]) or r["code"] for r in substance_totals(ctx)}
    out: list[str] = []
    for g in gou_list(ctx):
        label, codes, num = gou_label(g), _gou_codes(g), _izav_no(g.get("izav"))
        if not codes:
            out.append(f"{label} — не указаны очищаемые вещества (pollutants с кодами)")
            continue
        listed = ", ".join(sorted(codes))
        if not num:
            if not codes & in_summary:
                out.append(f"{label} — её веществ ({listed}) в сводке выбросов нет")
            continue
        own = [s for s in srcs if _izav_no(s["number"]) == num]
        if not own:
            out.append(f"{label} — этого ИЗАВ нет среди источников отчётной стадии")
        elif not any(codes & {sanitize.norm_code(p["code"]) or p["code"] for p in s["pollutants"]}
                     for s in own):
            out.append(f"{label} — у этого ИЗАВ нет её веществ ({listed})")
        elif not sum(_num(p["t_year"]) or 0.0 for s in own for p in s["pollutants"]
                     if (sanitize.norm_code(p["code"]) or p["code"]) in codes):


            out.append(f"{label} — у этого ИЗАВ не указана масса её веществ ({listed}) в т/год, "
                       "очистка не рассчитана")
    return out


HC_TWINS = ("2732", "2704")


def _hydrocarbon_twin(agg: dict, srcs: list[dict]) -> str:
    """Чему равен 0401 в сводке: «2732», «2704», «2704+2732» (масса совпадает
    с допуском 0,5 % по сводке или по одному источнику) или «» — не дубль."""
    from ecodoc.core import sanitize
    a401 = agg.get("0401")
    t401 = a401["t_year"] if a401 else 0.0
    if not t401:
        return ""

    def same(t: float) -> bool:
        return bool(t) and abs(t - t401) <= 0.005 * max(t, t401)

    groups = [{c: agg[c]["t_year"] for c in HC_TWINS if c in agg}]
    for s in srcs:
        by: dict[str, float] = {}
        for p in s["pollutants"]:
            c = sanitize.norm_code(p["code"])
            if c in HC_TWINS:
                by[c] = by.get(c, 0.0) + (_num(p["t_year"]) or 0.0)
        groups.append(by)
    for by in groups:
        for c in HC_TWINS:
            if c in by and same(by[c]):
                return c
        if len(by) == 2 and same(sum(by.values())):
            return "2704+2732"
    return ""


def substance_totals(ctx: ReportContext) -> list[dict]:
    """Сводка по веществам: г/с и т/год суммой по источникам (см. _aggregate)."""
    return _aggregate(ctx)[0]


def summary_notes(ctx: ReportContext) -> dict:
    """Что не вошло в сводку: {'foreign': [вещества вкладки ВЫБРОСЫ без
    источника отчётной стадии], 'dropped': [0401-дубль керосина], 'groups':
    [группы суммации 6xxx, записанные как вещества: {code, name, t_year, g_s,
    where}], 'duplicates': [вещество записано во вкладке несколько раз:
    {code, name, masses, used, from_sources}], 'untyped': [ИЗАВ без типа],
    'negative': [отрицательные массы: {code, name, where, unit, value} и
    tab_used — масса вкладки ВЫБРОСЫ, взятая в сводку вместо них]} — см.
    _aggregate."""
    return _aggregate(ctx)[1]


def negative_masses(ctx: ReportContext) -> list[dict]:
    """Отрицательные массы, не взятые в сводку (Х-93 п. 1) — summary_notes."""
    return summary_notes(ctx)["negative"]





TAB_ROW_LABEL = "по вкладке ВЫБРОСЫ (источник не указан)"



TAB_ROW_LABEL_CLEAN = "источник не указан"


def tab_row_label(draft: bool) -> str:
    """Подпись строки массы без источника: черновик — TAB_ROW_LABEL,
    чистовик — TAB_ROW_LABEL_CLEAN."""
    return TAB_ROW_LABEL if draft else TAB_ROW_LABEL_CLEAN


def tab_mass_rows(ctx: ReportContext) -> list[dict]:
    """Вещества сводки, масса которых (вся или часть) взята из вкладки
    ВЫБРОСЫ без источника (tab_t > 0), — при инвентаризации ПО ИСТОЧНИКАМ
    (у ИЗАВ отчётной стадии есть вещества; завод без источников — нет: там
    вся сводка — вкладка). Вещество, у которого вкладка подставлена вместо
    отрицательной массы источника (tab_used), не повторяется — его называет
    пробел об отрицательной массе (negative_tab_text)."""
    if not any(s.get("pollutants") for s in sources(ctx)):
        return []
    rows, notes = _aggregate(ctx)
    from ecodoc.core import sanitize
    told = {sanitize.norm_code(n.get("code")) or str(n.get("code") or "")
            for n in notes["negative"] if isinstance(n, dict) and n.get("tab_used")}
    return [r for r in rows if (r.get("tab_t") or 0) > 0
            and (sanitize.norm_code(r["code"]) or r["code"]) not in told]


def tab_mass_gap(ctx: ReportContext, where: str = "") -> str:
    """Пробел о массе вещества без источника (Х-198; ревью ЗП-2 NUM № 2: до
    этого о ней молчали, а в чистовик шла строка с нормативом) — одни слова у
    инвентаризации, НДВ и программы ПЭК; where — что с массой в таблицах
    документа («, в табл. 3.7 / 3.8 — …»). Нет таких веществ — «»."""
    rows = tab_mass_rows(ctx)
    if not rows:
        return ""
    return ("масса выброса без источника: "
            + "; ".join(f"{r['code'] or r['name'] or '—'} — {_ru_value(fmt(r['tab_t'], 10))} т"
                        for r in rows)
            + " — во вкладке ВЫБРОСЫ, у ИЗАВ отчётной стадии этого вещества нет или масса 0; "
              "в сводку выбросов масса вкладки взята" + where
            + "; укажите ИЗАВ и массу у источника (вкладка ВЫБРОСЫ / "
              "состав выбросов источника)")


def negative_tab_text(negative: list[dict]) -> str:
    """Хвост пробела об отрицательной массе — у каких веществ сводка взяла
    вместо неё значение вкладки ВЫБРОСЫ (tab_used, Х-196): «; 0703: у ИЗАВ №
    0002 масса -0,0015 т не взята; в сводке — значение вкладки ВЫБРОСЫ 0,002
    т». Одни слова у инвентаризации, НДВ, программы и отчёта ПЭК; нет таких
    записей — пусто."""
    parts = []
    for n in negative or []:
        if not isinstance(n, dict) or not n.get("tab_used"):
            continue
        where = str(n.get("where") or "").replace("ИЗАВ", "у ИЗАВ", 1)
        parts.append(f"{n.get('code') or n.get('name') or '—'}: {where} масса "
                     f"{_ru_value(fmt(n.get('value'), 10))} т не взята; в сводке — значение "
                     f"вкладки ВЫБРОСЫ {_ru_value(fmt(n['tab_used'], 10))} т")
    return ("; " + "; ".join(parts)) if parts else ""


def mass_cell(value, digits: int, ru: bool, fixed: bool = False) -> str:
    """Масса выброса в строке «источник × вещество» (табл. 4.1.1, 4.2.1):
    отрицательная — прочерк «-» (в сводку она не взята, Х-93 п. 1; печать
    «-0,0015» расходилась с итогами — Х-196), иначе как _n."""
    v = _num(value)
    if v is not None and v < 0:
        return "-"
    return _n(value, digits, ru, fixed=fixed)


def solid_split(ctx: ReportContext) -> tuple[int, int]:
    """(число твёрдых, число жидких и газообразных) веществ сводки."""
    rows = substance_totals(ctx)
    solid = sum(1 for r in rows if r["solid"])
    return solid, len(rows) - solid


MISMATCH_NOTE = ("суммы выбросов по источникам расходятся с массами во вкладке "
                 "ВЫБРОСЫ больше чем на 5 %")


def mass_mismatch(ctx: ReportContext) -> list[dict]:
    """Вещества, у которых Σ т/год по источникам отчётной стадии и масса во
    вкладке ВЫБРОСЫ (ctx.pollutants) расходятся > 5 %: [{code, name, t_src,
    t_base}]. Пустой список — таблицы отчёта согласованы.

    Вещество, записанное во вкладке несколько раз (Х-44), сверяется один раз:
    расхождения нет, если Σ по источникам сходится хотя бы с одним прочтением
    вкладки — с одной из записей (повтор) либо с суммой записей (части одной
    массы: «0301» 1,2 т и «301» 0,3 т при 1,5 т по источникам раньше давали
    два ложных расхождения и ЧЕРНОВИК без табл. 4.4.1); иначе — одна строка с
    ближайшим к Σ источников прочтением (сами записи называет gaps())."""
    from ecodoc.core import sanitize
    by_src = {r["code"]: r for r in substance_totals(ctx) if r["from_sources"]}
    tab: dict[str, list[dict]] = {}
    for p in air_pollutants(ctx):
        code = sanitize.norm_code(p["code"]) or p["code"]


        if any(x is not None and x < 0 for x in (p["norm"], p["limit"], p["over"])):
            continue
        if code in by_src and p["total"]:
            tab.setdefault(code, []).append(p)

    def far(a: float, b: float) -> bool:
        return abs(a - b) > 0.05 * max(a, b)

    out = []
    for code, recs in tab.items():
        r = by_src[code]
        t_src = r["t_year"]
        if not t_src:
            continue
        masses = [p["total"] for p in recs]
        readings = masses + ([sum(masses)] if len(masses) > 1 else [])
        if not all(far(t_src, m) for m in readings):
            continue
        out.append({"code": r["code"], "name": r["name"] or recs[0]["name"], "t_src": t_src,
                    "t_base": min(readings, key=lambda m: abs(m - t_src))})
    return out


def draft_reasons(ctx: ReportContext) -> list[str]:
    """Почему отчёт выходит как ЧЕРНОВИК_: несовместимые таблицы (Σ по
    источникам ≠ вкладка ВЫБРОСЫ > 5 %), дубль источника или вещества с
    разными числами (ПЛ-214, Х-93 п. 2), отрицательная масса выброса (Х-93
    п. 1) и неподтверждённые реквизиты
    организации (core/org_guard: чужое значение из документа другого лица,
    расхождение с выпиской НВОС / карточкой реквизитов — К1 ревизии
    28.10.2026, волна 2). Пусто — чистовик допустим."""
    out = []
    mism = mass_mismatch(ctx)
    if mism:
        out.append(MISMATCH_NOTE + " (" + ", ".join(m["code"] for m in mism) + ")")



    dup = duplicate_conflicts(ctx)
    if dup:
        out.append("один и тот же источник / вещество записан в базе несколько раз с разными "
                   "значениями (" + "; ".join(dup) + ")")


    clash = number_clash_conflicts(ctx)
    if clash:
        out.append("под одним номером ИЗАВ записаны разные источники (" + "; ".join(clash) + ")")
    neg = negative_masses(ctx)
    if neg:
        out.append("отрицательная масса выброса в базе не взята в сводку ("
                   + "; ".join(f"{n['code'] or n['name']} — {n['where']}" for n in neg) + ")")
    out.extend("реквизиты организации не подтверждены — " + r for r in requisite_block_reasons(ctx))
    return out


def draft_reason(ctx: ReportContext) -> str:
    """Причины черновика одной строкой (пусто — чистовик допустим)."""
    return "; ".join(draft_reasons(ctx))




_check_context: ContextVar[tuple | None] = ContextVar("air_inventory_org_check", default=None)


def with_requisite_check(build):
    """Одна проверка реквизитов на комплект или отдельный документ.

    Вложенные вызовы (отчёт, приказ, таблицы и пробелы) получают одну
    выборку. После возврата или ошибки результат не используется повторно.
    """
    @wraps(build)
    def checked(ctx, *args, **kwargs):
        current = _check_context.get()
        if current is not None and current[0] is ctx:
            return build(ctx, *args, **kwargs)
        problems = org_guard.checked_problems(ctx)
        token = _check_context.set((ctx, problems, org_guard.checked_channels(ctx, problems=problems)))
        try:
            return build(ctx, *args, **kwargs)
        finally:
            _check_context.reset(token)
    return checked


def requisite_problems(ctx: ReportContext) -> list[dict]:
    """Проблемы карточки организации по org_guard.requisites_problems
    (тексты площадки страж находит сам — workspace.site_dir_of). Сбой стража
    генератор не рушит, но и в «проблем нет» не превращается (ЗБ-55: чистовик
    уходил с непроверенными реквизитами) — одна блокирующая запись
    check='error' (org_guard.checked_problems): отчёт только ЧЕРНОВИК_,
    причина в draft_reasons() / gaps(); реквизиты печатаются как в карточке
    (запись о сбое — не поле, requisite_view её не прячет)."""
    current = _check_context.get()
    if current is not None and current[0] is ctx:
        return current[1]
    return org_guard.checked_problems(ctx)


def requisite_block_reasons(ctx: ReportContext) -> list[str]:
    """Причины, по которым чистовик не выпускается (org_guard.is_ready_for_clean);
    сбой стража — причина «страж реквизитов: проверка не выполнена (…)» (ЗБ-55)."""
    return org_guard.blocking_reasons(requisite_problems(ctx))


def requisite_gaps(ctx: ReportContext) -> list[str]:
    """Строки для gaps() — org_guard.requisite_gaps без напоминаний «не
    сверено» (они — в notes(), В-043: одно правило с заявкой НВОС, планом НМУ и
    письмом ТУ); сбой стража — строка «реквизиты организации: страж
    реквизитов — сомнение: проверка не выполнена (…)» (ЗБ-55). В режиме
    org_guard.unverified_mode = 'draft' «не сверено» блокирующее — оно здесь."""
    return _guard_channels(ctx)[0]


def _guard_channels(ctx: ReportContext):
    current = _check_context.get()
    if current is not None and current[0] is ctx:
        return current[2]
    return org_guard.checked_channels(ctx)


@with_requisite_check
def channels(ctx: ReportContext) -> tuple[list[str], list[str]]:
    """Пробелы и напоминания по одному состоянию исходных данных."""
    return gaps(ctx), notes(ctx)


def notes(ctx: ReportContext) -> list[str]:
    """Напоминания к отчёту, которые его черновиком не делают (В-043,
    умолчание «чистовик с напоминанием «не сверено»»): реквизит организации
    не удалось сверить с документом-источником (запись стража check =
    'unverified', blocking False — org_guard.checked_notes). В gaps() и на
    служебный лист такие строки не входят; окно показывает их отдельно (ответ
    'notes'). В режиме unverified = 'draft' запись блокирующая — она в gaps()."""
    return _guard_channels(ctx)[1]


_REQ_FIELDS = ("name", "short_name", "inn", "kpp", "ogrn", "okpo", "okved", "oktmo",
               "address", "director_name", "phone", "email")


def requisite_view(ctx: ReportContext) -> dict:
    """Реквизиты организации для печати: значения карточки, у которых страж
    нашёл «чужое» (документ другого лица / рядом с чужим ИНН), блокирующее
    расхождение с выпиской НВОС или карточкой реквизитов либо заглушку
    («[Ф.И.О.]»), заменены пустой строкой — документ печатает прочерк, а
    gaps() объясняет (К1: неподтверждённые поля не печатаются на бланке
    приказа и в чистовике). Ключи: поля _REQ_FIELDS, hidden {поле: причина},
    hidden_kind {поле: «чужое» / «расходится» / «не сверено» / «заглушка»},
    hidden_label / hidden_value {поле: «ИНН» / значение карточки}, head_title (должность подписанта по данным — org_guard.head_title_for,
    В4) и head_fio (ФИО подписанта; у ИП без руководителя — из наименования).

    Правило прочерка — то же, что у программы ПЭК (pek_program.blocked_fields
    по записям тех же org_guard.checked_problems; ПЛ-215, Х-87 п. 2): не
    печатается поле с БЛОКИРУЮЩЕЙ записью стража — «чужое», расхождение с
    выпиской НВОС / карточкой реквизитов и «не сверено» в режиме
    org_guard.unverified_mode = «draft» (тогда запись check='unverified'
    блокирует чистовик), — плюс заглушка вместо значения. Раньше «не
    сверенное» поле в режиме черновика печаталось как есть: программа ПЭК,
    отчёт ПЭК, НДВ и 2-ТП (воздух) ставили прочерк, а инвентаризация —
    значение."""
    org = ctx.organization
    view = {f: str(getattr(org, f, "") or "").strip() for f in _REQ_FIELDS}
    hidden: dict[str, str] = {}
    kinds: dict[str, str] = {}
    labels: dict[str, str] = {}
    values: dict[str, str] = {}
    for p in requisite_problems(ctx):
        f = p.get("field")
        sev, check = p.get("severity"), p.get("check")
        placeholder = sev == "пусто" and check == "placeholder"
        if (p.get("blocking") or placeholder) and f in view and view[f]:
            hidden[f] = str(p.get("reason") or "")
            kinds[f] = ("заглушка" if placeholder else "не сверено" if check == "unverified"
                        else str(sev or ""))
            labels[f] = str(p.get("label") or f)
            values[f] = view[f]
            view[f] = ""
    view["hidden"] = hidden
    view["hidden_kind"] = kinds
    view["hidden_label"] = labels
    view["hidden_value"] = values
    view["head_title"] = head_title(ctx)
    fio = view["director_name"]
    if not fio and not str(org.director_name or "").strip() and getattr(org, "is_individual", False):
        fio = str(getattr(org, "head_fio", "") or "").strip()
    view["head_fio"] = fio
    return view


_HIDDEN_WORDS = {"чужое": "чужое значение (документ другого лица)",
                 "расходится": "расходится с выпиской НВОС / карточкой реквизитов",
                 "не сверено": "не сверено с выпиской / документом организации",
                 "заглушка": "заглушка вместо значения"}


def hidden_requisites_gap(ctx: ReportContext) -> str:
    """ЭКО.DOC."""
    view = requisite_view(ctx)
    parts = []
    for field, kind in view["hidden_kind"].items():
        label = view["hidden_label"].get(field) or field
        value = view["hidden_value"].get(field, "")
        parts.append(f"{label} — {_HIDDEN_WORDS.get(kind, kind)}"
                     + (f" (в карточке {value})" if value and kind != "заглушка" else ""))
    if not parts:
        return ""
    return ("реквизиты организации в документе не напечатаны (прочерк): " + "; ".join(parts)
            + " — подтвердите значения документом организации (выписка НВОС с реквизитами "
              "заявителя, карточка реквизитов, выписка ЕГРЮЛ) либо исправьте карточку организации")


HEAD_FIO_PLACES = "во всём отчёте и приказе (гриф, реквизиты, ответственный, подписи)"


def _fio_case_gap(fio: str, where: str = HEAD_FIO_PLACES) -> str:
    """waste_passport.fio_case_gap без падения: пусто — ФИО в именительном
    падеже / пусто."""
    if not fio:
        return ""
    try:
        from ecodoc.development.waste_passport import fio_case_gap
        return fio_case_gap(fio, where)
    except Exception:
        return ""


def head_fio_line(fio: str) -> str:
    """ФИО руководителя (requisite_view()['head_fio']) для строк, где оно
    печаталось полностью: «Руководитель» титула xlsx и ответственный при
    responsible_is_director (разд. 1.1, приказ, «С приказом ознакомлен»).
    Именительный падеж — полностью, как в карточке; родительный
    (waste_passport.fio_case_gap непуст) — форма грифа и подписи
    (waste_passport.short_fio: «Кузнецов И.С.»; неоднозначная фамилия —
    «Петровского И.П.»): полного имени и отчества в именительном падеже
    программа не строит и не выдумывает, а отчёт не расходится сам с собой
    (было: гриф «Кузнецов И.С.», приказ — «Генеральный директор Кузнецова Ивана
    Сергеевича»; ревью ЗП-7, зона PK)."""
    fio = str(fio or "").strip()
    if fio and _fio_case_gap(fio):
        try:
            from ecodoc.development.waste_passport import short_fio
            return short_fio(fio) or fio
        except Exception:
            return fio
    return fio


def head_fio_case_gap(ctx: ReportContext) -> str:
    """Строка gaps() о падеже ФИО руководителя (waste_passport.fio_case_gap
    по requisite_view()['head_fio']): ФИО в карточке в родительном падеже —
    во всём отчёте и приказе (гриф, разд. 1.1, титул xlsx, ответственный при
    responsible_is_director, подписи) одна форма «Фамилия И.О.» по общему
    правилу (air_inventory_docx._short_fio, head_fio_line →
    waste_passport.short_fio); однозначный падеж приведён («…приведено к …;
    сверьте…»), неоднозначный — как в карточке («…проверьте падеж ФИО и
    впишите его в карточку организации в именительном падеже»). Пусто —
    падеж именительный или ФИО нет."""
    return _fio_case_gap(requisite_view(ctx).get("head_fio") or "")


def head_title(ctx: ReportContext) -> str:
    """Должность подписанта по данным базы: org_guard.head_title_for (ИП —
    «Индивидуальный предприниматель»; «Генеральный директор» только у
    хозяйственных обществ по ОПФ наименования или когда записан по
    документу; иначе пусто → прочерк + gap, В4)."""
    try:
        from ecodoc.core import org_guard
        return str(org_guard.head_title_for(ctx) or "")
    except Exception:
        org = ctx.organization
        return str(getattr(org, "head_title", None) or org.official_title or "")


def grif_signer(ctx: ReportContext) -> dict:
    """Подписант грифа «УТВЕРЖДЕНО» титула и подписи приказа: подписант
    филиала / подразделения extra.approver (core/approver: должность
    построчно, без дописывания организации, ФИО как введено, строка «(на
    основании …)») либо руководитель юрлица по requisite_view (должность по
    данным, организация — кроме ИП, ФИО карточки). {'lines', 'fio',
    'basis_line', 'approver'}; у руководителя юрлица fio — как в карточке
    (форму «Фамилия И.О.» строит air_inventory_docx._short_fio). Реквизиты
    раздела 1.1 и титула xlsx («Руководитель») — всегда руководитель юрлица."""
    from ecodoc.core import approver
    rq = requisite_view(ctx)
    is_ip = bool(getattr(ctx.organization, "is_individual", False))
    lines = [rq["head_title"]] + ([] if is_ip else [rq["short_name"] or rq["name"]])
    signer = approver.signer(ctx, [x for x in lines if x], rq["head_fio"])
    where = "в грифе и приказе" if signer["approver"] else HEAD_FIO_PLACES
    signer["fio"], signer["case_gap"] = approver.head_fio(ctx, where, fio=rq["head_fio"])
    return signer




def _izav_type_names() -> dict[int, str]:
    """Коды типов ИЗАВ по классификации УПРЗА (parsers/oos_air_tables.TYPES —
    те же коды, что в таблицах ООС прил. 7 и в выгрузках «Эколога»)."""
    try:
        from ecodoc.parsers.oos_air_tables import TYPES
        return dict(TYPES)
    except Exception:
        return {1: "точечный", 2: "линейный", 3: "неорганизованный"}


def izav_type_code(s: dict) -> str:
    """Графа 2 табл. 3.2 «Тип ИЗАВ» кодом: записанный type_code (таблицы ООС /
    УПРЗА), иначе по виду: точечный — 1, линейный — 2, неорганизованный
    (площадной) — 3; пусто — не определить. Эталон (объект А, табл.
    4.2.1): «3» у неорганизованных, в ООС прил. 7 — тип 3 (В13)."""
    code = str(s.get("type_code") or "").strip()
    if code.isdigit():
        return code
    t = str(s.get("type") or "").strip().lower()
    kind = str(s.get("kind") or "").strip().lower()
    for num, name in _izav_type_names().items():
        if t and t == name.lower():
            return str(num)
    if "площад" in t or "неорг" in t or "неорг" in kind:
        return "3"
    if "линейн" in t:
        return "2"



    if "точечн" in t or source_org(s) is True:
        return "1"
    return ""


def izav_type_legend(srcs: list[dict]) -> str:
    """Подпись под табл. 4.2.1: «Тип ИЗАВ (графа 2): 3 — неорганизованный»
    — только коды, встречающиеся в таблице."""
    names = _izav_type_names()
    used = sorted({int(izav_type_code(s)) for s in srcs if izav_type_code(s).isdigit()})
    if not used:
        return ""
    return "Тип ИЗАВ (графа 2): " + "; ".join(
        f"{n} — {names[n]}" if names.get(n) else str(n) for n in used) + "."


def programs(ctx: ReportContext) -> list[str]:
    """Программы расчёта выбросов (АТП-Эколог, «Сварка»…): extra.air_inventory.
    programs / calc_programs, иначе поле program у источников. Пусто —
    программ в базе нет: приложение «Сертификаты соответствия программ
    расчёта выбросов» в перечень не включается (В13)."""
    c = cfg(ctx)
    raw = c.get("programs") or c.get("calc_programs") or []
    if isinstance(raw, str):
        raw = [raw]
    out: list[str] = []
    for x in list(raw) + [s["program"] for s in sources(ctx)]:
        v = str(x or "").strip()
        if v and v not in out:
            out.append(v)
    return out


def measured_sources(ctx: ReportContext) -> list[str]:
    """Номера ИЗАВ с инструментальным определением выбросов (поле measured у
    источника) — разд. 6, табл. 2.1, перечень приложений."""
    return [s["number"] for s in sources(ctx) if s["measured"]]


def labs(ctx: ReportContext) -> list[dict]:
    """Привлечённые аккредитованные лаборатории: extra.air_inventory.labs,
    иначе extra.labs — только записи-словари ({name, attestation})."""
    raw = cfg(ctx).get("labs") or _extra(ctx).get("labs") or []
    return [l for l in raw if isinstance(l, dict)]


def _lab_attest_in_appendices(ctx: ReportContext) -> bool:
    """У стройплощадки копия аттестата лаборатории идёт в приложения, только
    когда есть измерения и записана лаборатория (иначе прикладывать нечего —
    фраза без номера + gap)."""
    return bool(measured_sources(ctx)) and bool(labs(ctx))


def appendices(ctx: ReportContext) -> list[str]:
    """Перечень приложений по стадии: действующее предприятие — APPENDICES;
    стройплощадка — расчёт выбросов, сертификаты программ (только при
    programs(ctx)), приказ о проведении инвентаризации (номер сдвигается),
    копия аттестата лаборатории (только при измерениях и записанной
    лаборатории), графическая часть."""
    if not is_construction(ctx):
        return list(APPENDICES)
    out = [APPENDICES_CONSTRUCTION[0]]
    n = 2
    if programs(ctx):
        out.append(APPENDICES_CONSTRUCTION[1])
        n = 3
    out.append(APPENDICES_CONSTRUCTION[2].replace("Приложение 3.", f"Приложение {n}.", 1))
    if _lab_attest_in_appendices(ctx):
        out.append(f"Приложение {n + 1}. {LAB_ATTEST_APPENDIX}")
    out.append(APPENDICES_CONSTRUCTION[3])
    return out


def app_refs(ctx: ReportContext) -> dict:
    """Номера приложений, на которые ссылается текст: {calc, order, map,
    protocols, certs, lab_attest} — по стадии и по фактическому перечню
    appendices(). certs — сертификаты соответствия программ расчёта (разд. 2),
    lab_attest — копия аттестата аккредитации лаборатории (разд. 6 и раздел
    «Копия аттестата…»); None — такого приложения в перечне нет."""
    build = is_construction(ctx)
    refs = {k: v[build] for k, v in APP_REF.items()}
    if build:
        has_prog = bool(programs(ctx))
        refs["certs"] = 2 if has_prog else None
        refs["order"] = 3 if has_prog else 2
        refs["lab_attest"] = refs["order"] + 1 if _lab_attest_in_appendices(ctx) else None
    return refs






GOU_NOT_GIVEN = ("Сведения о ГОУ (тип, марка, № ИЗАВ, эффективность очистки) в "
                 "исходных данных не представлены.")




INV_DATA_WORDS = "сведения инвентаризации выбросов в данных площадки (" + JSON_PLACE + ")"
SOURCES_WORDS = "записи источников выбросов в данных площадки (" + JSON_PLACE + ")"
APPROVER_WORDS = places.site_card_field(places.APPROVER_POSITION_SHORT)
SUBSTANCE_PLACE = places.json_place(
    "сведения о веществе по его коду",
    '"air_inventory": {"substances": {"<код>": {"state": "<состояние>", "hazard": "<класс>", '
    '"pdk_mr": "<ПДК м.р.>", "pdk_ss": "<ПДК с.с.>", "pdk_sg": "<ПДК с.г.>", '
    '"obuv": "<ОБУВ>", "basis": "<источник>"}}}')
TENANTS_PLACE = places.json_place("список арендаторов", '"air_inventory": {"tenants": "<перечень>"}')
PREVIOUS_PLACE = places.json_place("сведения о предыдущей инвентаризации",
                                   '"air_inventory": {"previous": "<текст>"}')
MEASURES_PLACE = places.json_place("мероприятия по охране атмосферного воздуха",
                                   '"air_inventory": {"measures": "<текст>"}')
NO_GOU_PLACE = places.json_place("отсутствие ГОУ", '"air_inventory": {"has_gou": false}')
DEVELOPER_PLACE = places.json_place("разработчик отчёта", '"air_inventory": {"developer": {"name": "<название>"}}')
RESPONSIBLE_PLACE = places.json_place("ответственный за инвентаризацию",
                                       '"air_inventory": {"responsible": "<должность и ФИО>"}')
MACHINERY_PLACE = places.json_place("реестр техники",
                                    '"machinery": [{"name": "<наименование>", "engine": "<тип привода>"}]')

KIND_NEED = ("укажите в данных источника его тип — «организованный» или «неорганизованный» ("
             + JSON_PLACE + ")")
GOU_DATA_WORDS = "реестр ГОУ — " + INV_DATA_WORDS
GOU_NEED = ("сведения о ГОУ: тип, марка, № ИЗАВ, эффективность проектная и "
            "фактическая, вещества — " + GOU_DATA_WORDS)


def has_gou(ctx: ReportContext) -> bool | None:
    """Есть ли ГОУ: air_inventory.has_gou (None — не указано, в том числе у
    стройплощадки: умолчания «ГОУ нет» по стадии больше нет — без данных в
    базе отсутствие ГОУ не утверждается, ни в инвентаризации, ни в проекте
    НДВ; пробел — gaps() / ndv_project.gou_gaps). Значение приводится к bool:
    строки «нет»/«false»/«0» — False, иные непустые — True, чтобы «ГОУ есть»
    без описания не пропадало из документа и gaps() (ревью волны 2 A3 № 1)."""
    v = cfg(ctx).get("has_gou")
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, str):
        s = v.strip().lower()
        if not s:
            return None
        return s not in ("нет", "false", "0", "no", "отсутствуют", "отсутствует")
    return bool(v)


def gou_list(ctx: ReportContext) -> list[dict]:
    """Установки очистки газа: extra['air_inventory']['gou'] + поле gou у источников."""
    out = []
    for g in cfg(ctx).get("gou") or []:
        if isinstance(g, dict):
            out.append(dict(g))
    for s in sources(ctx):
        g = s["gou"]
        if isinstance(g, dict) and not any(
                str(x.get("izav") or "") == s["number"] for x in out):
            out.append({"izav": s["number"], "emitter": s["name"], **g})
        elif isinstance(g, str) and g:
            out.append({"izav": s["number"], "emitter": s["name"], "name": g})
    return out


def measurements(ctx: ReportContext) -> list[dict]:
    """Строки инструментальных измерений (табл. 2.1) из extra['air_inventory']."""
    return [m for m in (cfg(ctx).get("measurements") or []) if isinstance(m, dict)]


def developer(ctx: ReportContext) -> dict:
    """Разработчик отчёта: профиль программы (refdata.developer_profile) с
    наложением extra.air_inventory.developer (строка — наименование) по общему
    правилу refdata.merge_developer: пустые значения профиль не затирают,
    строка реквизитов (requisites) сохраняется, другая организация (ИНН /
    наименование) не получает ИНН, ОГРН, адреса и руководителя профиля
    (ЗП-8, N-developer-3)."""
    dev = refdata.developer_profile()
    own = cfg(ctx).get("developer")
    if isinstance(own, (dict, str)):
        dev = refdata.merge_developer(dev, own)
    return dev


def developer_warnings(ctx: ReportContext) -> list[str]:
    """Предупреждения о реквизитах разработчика для gaps() (не для
    чистовика): нечитаемые файлы и неизвестные ключи слоёв профиля
    (data/developer.json, ui.json — refdata.developer_profile_warnings) и слоя
    объекта extra.air_inventory.developer («OGRN», «legal_address» молча не
    работали)."""
    out = list(refdata.developer_profile_warnings())
    out += refdata.developer_layer_warnings(cfg(ctx).get("developer"), DEVELOPER_PLACE)
    return out


def developer_requisites_printed(dev) -> bool:
    """Печатается ли строка реквизитов разработчика requisites как записана
    (developer_cells): только когда ИНН не задан. При заданном ИНН коды
    печатаются отдельными полями (ИНН, КПП, ОГРН, ОКПО), строка — нет."""
    dev = dev if isinstance(dev, dict) else {}
    return bool(str(dev.get("requisites") or "").strip()) and not str(dev.get("inn") or "").strip()


def developer_as_printed(dev) -> dict:
    """Профиль разработчика так, как его печатает developer_cells, — для
    пробелов refdata.developer_gaps в отчёте и в проекте НДВ: строка
    реквизитов, которая не печатается (задан ИНН), пробелов кодов не
    закрывает — иначе в документе «ОГРН —», а в gaps пусто."""
    dev = dev if isinstance(dev, dict) else {}
    if "requisites" in dev and not developer_requisites_printed(dev):
        return {k: v for k, v in dev.items() if k != "requisites"}
    return dev



DEVELOPER_REQUISITES_UNPRINTED = (
    "строка реквизитов разработчика не печатается, если задан ИНН: коды печатаются отдельными "
    "полями профиля разработчика (ИНН, КПП, ОГРН, ОКПО) — впишите недостающие коды полями")


def developer_gaps(dev, where: str = "", keys=None) -> list[str]:
    """Пробелы реквизитов разработчика по общему правилу refdata.developer_gaps
    для профиля, как он печатается (developer_as_printed), и пояснение
    DEVELOPER_REQUISITES_UNPRINTED, если пробел кода есть только потому, что
    строка реквизитов при заданном ИНН не печатается. Одно правило для
    отчёта по инвентаризации и проекта НДВ."""
    dev = dev if isinstance(dev, dict) else {}
    shown = refdata.developer_gaps(developer_as_printed(dev), where, keys)
    if len(shown) > len(refdata.developer_gaps(dev, where, keys)):
        shown = shown + [DEVELOPER_REQUISITES_UNPRINTED]
    return shown



DEVELOPER_NEEDS = {"name": "наименование разработчика", "address": "юридический адрес разработчика",
                   "postal": "почтовый адрес разработчика", "director": "руководитель разработчика",
                   "okved": "ОКВЭД разработчика"}


def developer_cells(dev: dict, draft: bool = False, sep: str = ": ") -> dict:
    """Значения таблицы «Сведения о разработчике» — одно правило для отчёта по
    инвентаризации и проекта НДВ: пустое наименование, юридический и почтовый
    адрес, руководитель, ОКВЭД — «—» в чистовике, «[требуется: … разработчика]»
    в черновике; коды — все четыре (ИНН, КПП, ОГРН, ОКПО), пустой — «—»
    (sep — разделитель «код: значение»: «: » в отчёте, « » в проекте НДВ);
    строка реквизитов requisites без ИНН — как записана. Руководитель —
    должность и ФИО профиля как есть: должность по умолчанию («Генеральный
    директор») не подставляется — её нет у ИП и у чужого разработчика без
    должности. Почтовый адрес не задан — юридический."""
    dev = dev if isinstance(dev, dict) else {}

    def val(v, key):
        s = str(v).strip() if v not in (None, "") else ""
        return s or (f"[требуется: {DEVELOPER_NEEDS[key]}]" if draft else "—")

    name = str(dev.get("name") or "").strip()
    short = str(dev.get("short_name") or "").strip()
    if short and short != name:
        name = f"{name} ({short})" if name else short
    codes = "; ".join(f"{k}{sep}{str(dev.get(key) or '').strip() or '—'}" for k, key in
                      (("ИНН", "inn"), ("КПП", "kpp"), ("ОГРН", "ogrn"), ("ОКПО", "okpo")))
    if developer_requisites_printed(dev):
        codes = str(dev["requisites"]).strip()
    director = (" ".join(str(x).strip() for x in (dev.get("director_position"), dev.get("director"))
                         if x and str(x).strip())
                if dev.get("director") else "")
    return {"name": val(name, "name"), "address": val(dev.get("address"), "address"),
            "postal": val(dev.get("postal") or dev.get("address"), "postal"),
            "director": val(director, "director"), "codes": codes,
            "okved": val(dev.get("okved"), "okved")}


def _responsible_base(ctx: ReportContext) -> str:
    """Ответственный из базы: air_inventory.responsible → extra.pek.responsible
    (инженер-эколог по приказу / исполнитель по договору) → пусто."""
    c = cfg(ctx)
    if c.get("responsible"):
        return str(c["responsible"])
    pek = _extra(ctx).get("pek")
    if isinstance(pek, dict) and pek.get("responsible"):
        return str(pek["responsible"])
    return ""


def responsible(ctx: ReportContext) -> str:
    """Ответственный за проведение инвентаризации (разд. 1.1, приказ):
    air_inventory.responsible → extra.pek.responsible → руководитель ТОЛЬКО
    при явном air_inventory.responsible_is_director=true → пусто (gap).
    Директор по умолчанию не подставляется: в эталоне ответственный —
    инженер-эколог по приказу, а приказ в том же отчёте оставлял ФИО пустым
    (ревью зоны A № 6 — противоречие внутри документа)."""
    base = _responsible_base(ctx)
    if base:
        return base
    if cfg(ctx).get("responsible_is_director"):






        rq = requisite_view(ctx)
        if rq["head_fio"]:
            return " ".join(x for x in (rq["head_title"], head_fio_line(rq["head_fio"])) if x)
    return ""


def executors(ctx: ReportContext) -> list[dict]:
    """Исполнители: air_inventory.executors → ответственный эколог → профиль."""
    ex = cfg(ctx).get("executors")
    out = []
    for e in ex or []:
        if isinstance(e, dict):
            out.append(e)
        elif isinstance(e, str) and e.strip():
            out.append({"name": e.strip()})
    if out:
        return out
    resp = _responsible_base(ctx)
    if resp:
        return [{"name": resp}]
    return [e for e in (developer(ctx).get("executors") or []) if isinstance(e, dict)]




DEFAULT_METHODS = (
    (r"техник|автотранс|автотех|проезд|мусор|автомоб|машин",
     "Методика проведения инвентаризации выбросов загрязняющих веществ в атмосферу "
     "для автотранспортных предприятий (расчетным методом). М., 1998 г.; Методика "
     "проведения инвентаризации выбросов загрязняющих веществ в атмосферу для баз "
     "дорожной техники (расчетным методом). М., 1998 г."),
    (r"сварк|сварочн",
     "Методика расчета выделений (выбросов) загрязняющих веществ в атмосферу при "
     "сварочных работах (на основе удельных показателей), НИИ Атмосфера, "
     "Санкт-Петербург, 1997"),
)


def method_for(s: dict, construction: bool) -> str:
    """Методика источника: записанная, иначе у стройплощадки — по типу ИЗАВ."""
    if s.get("method"):
        return str(s["method"])
    if not construction:
        return ""
    low = str(s.get("name") or "").lower()
    for rx, m in DEFAULT_METHODS:
        if re.search(rx, low):
            return m
    return ""











TENANTS_ABSENT_BY_DEFAULT = False
TENANTS_NEED = ("сведения об арендаторах и субарендаторах на территории объекта — "
                + TENANTS_PLACE + ". Если их нет, вместо текста укажите false.")


def tenants(ctx: ReportContext) -> dict:
    """Сведения об арендаторах: {'known': bool, 'absent': bool, 'text': str}.
    known=False — данных нет (документ ничего не утверждает); absent=True —
    арендаторов нет (явно записано либо умолчание TENANTS_ABSENT_BY_DEFAULT);
    text — перечень как записан."""
    v = cfg(ctx).get("tenants")
    if isinstance(v, (list, tuple)):
        v = "; ".join(str(x).strip() for x in v if str(x or "").strip())
    if v is False:
        return {"known": True, "absent": True, "text": ""}
    if v in (None, "", True):
        absent = bool(TENANTS_ABSENT_BY_DEFAULT) and v is not True
        return {"known": absent, "absent": absent, "text": ""}
    text = str(v).strip()
    if text.lower().rstrip(".") in ("нет", "отсутствуют", "отсутствует", "не имеется",
                                    "false", "no", "0", "-", "—"):
        return {"known": True, "absent": True, "text": ""}
    return {"known": bool(text), "absent": False, "text": text}









def _src_refs(group: list[dict]) -> str:
    """Откуда записи группы: «ООС.pdf, листы 165–166» — файлы из поля
    src источников («ООС.pdf (лист 165)»); листы одного файла
    объединяются. Пусто — происхождение не записано (ручной ввод)."""
    files: dict[str, list[str]] = {}
    for s in group:
        src = str(s.get("src") or "").strip()
        if not src:
            continue
        m = re.match(r"^(.*?)\s*\((?:лист[ыа]?|стр\.?|с\.)\s*([^)]*)\)\s*$", src)
        name, pages = (m.group(1).strip(), m.group(2).strip()) if m else (src, "")
        rec = files.setdefault(name, [])
        if pages and pages not in rec:
            rec.append(pages)
    parts = []
    for name, pages in files.items():
        nums = sorted({int(p) for p in pages if p.isdigit()})
        if nums and len(nums) == len(pages):

            runs, start, prev = [], nums[0], nums[0]
            for n in nums[1:] + [None]:
                if n is not None and n == prev + 1:
                    prev = n
                    continue
                runs.append(str(start) if start == prev else f"{start}–{prev}")
                if n is not None:
                    start = prev = n
            text = ", ".join(runs)
            many = len(nums) > 1
        else:
            text = ", ".join(pages)
            many = len(pages) > 1 or bool(re.search(r"[–—,-]", text))
        parts.append(name + (f", {'листы' if many else 'лист'} {text}" if text else ""))
    return "; ".join(parts)


def shared_geometry(srcs: list[dict]) -> list[dict]:
    """Группы площадных (неорганизованных) ИЗАВ с ОДНИМ И ТЕМ ЖЕ прямоугольником
    — совпадают X1, Y1, X2, Y2 и ширина (все пять записаны) у двух и более
    источников: [{numbers, x1, y1, x2, y2, area_width, heights ([(высота,
    [номера])] по порядку источников; у источника без высоты — нет записи),
    origin (откуда — _src_refs), label («ООС» / «НДВ» / «проект» / «» —
    происхождение записей, если у всей группы одно)}]. Про высоту говорится
    только здесь, внутри группы: у одного общего прямоугольника высота выброса
    у источников может быть своя (6504 — 2 м при 5 м у остальных)."""
    groups: dict[tuple, list[dict]] = {}
    for s in srcs:
        if _org_of(s) is not False:
            continue
        vals = [_num(s.get(k)) for k in ("x1", "y1", "x2", "y2", "area_width")]
        if any(v is None for v in vals):
            continue
        groups.setdefault(tuple(vals), []).append(s)
    out = []
    for key, group in groups.items():
        if len(group) < 2:
            continue
        heights: list[tuple[str, list[str]]] = []
        for s in group:
            h = _num(s.get("height"))
            if h is None:
                continue
            text = fmt(h, 2)
            rec = next((x for x in heights if x[0] == text), None)
            if rec is None:
                heights.append((text, [s["number"]]))
            else:
                rec[1].append(s["number"])
        labels = {str(s.get("source") or "").strip() for s in group}
        out.append({"numbers": [s["number"] for s in group],
                    "x1": key[0], "y1": key[1], "x2": key[2], "y2": key[3],
                    "area_width": key[4], "heights": heights, "origin": _src_refs(group),
                    "label": labels.pop() if len(labels) == 1 else ""})
    return out


def shared_geometry_notes(srcs: list[dict], ru: bool = True) -> list[str]:
    """Пояснения под табл. 4.2.1 отчёта и табл. 2.6 проекта НДВ (обе —
    rows_t32): по абзацу на каждую группу ИЗАВ с общим прямоугольником
    (shared_geometry). Только факты записей: что совпадает, у каких ИЗАВ,
    откуда взято; высота — у кого какая. Пусто — совпадений нет."""
    def n(v, digits=2):
        return _n(v, digits, ru)

    def kind_of(label: str) -> str:
        """Вид исходного документа по полю source источников («ООС», «ООС
        (строительство)», «НДВ», «проект»); иное — не называем."""
        low = label.strip().lower()
        if low.startswith("оос"):
            return "раздел ООС"
        if low.startswith(("ндв", "проект ндв")):
            return "проект НДВ"
        if low.startswith("проект"):
            return "проектная документация"
        return ""

    notes = []
    for g in shared_geometry(srcs):
        nums = ", ".join(g["numbers"])
        origin = ": ".join(x for x in (kind_of(g["label"]), g["origin"]) if x)
        text = (f"ИЗАВ № {nums} заданы"
                + (f" в исходных данных ({origin})" if origin else "")
                + " одним общим прямоугольником: координаты X1 = " + n(g["x1"])
                + "; Y1 = " + n(g["y1"]) + "; X2 = " + n(g["x2"]) + "; Y2 = " + n(g["y2"])
                + f" и ширина площадного источника {n(g['area_width'])} м у них одинаковы"
                + (" (система координат — как в исходном документе)" if origin else ""))
        hs = g["heights"]
        if len(hs) == 1 and len(hs[0][1]) == len(g["numbers"]):
            text += f"; высота источников — {n(hs[0][0])} м"
        elif hs:
            text += "; высота у источников своя: " + "; ".join(
                f"№ {', '.join(who)} — {n(h)} м" for h, who in hs)
        notes.append(text + ".")
    return notes


def _project_period(ctx: ReportContext) -> bool:
    """Только однородная выборка по стройке. Проект не задаёт длительность года."""
    from ecodoc.core import sanitize_sources as ss
    if not is_construction(ctx):
        return False
    rows = sources(ctx)
    return bool(rows) and all(ss.is_project_mass(s.get("source")) for s in rows)


def source_header(ctx: ReportContext, columns: list[str]) -> list[str]:
    """Шапки обеих выдач учитывают тот же период, что сводка; часы не меняются."""
    if not _project_period(ctx):
        return columns
    return [s.replace("т/год", "т/период").replace("тонн в год", "тонн за период")
            .replace("Итого за год выброс", "Итого за период выброс") for s in columns]


def project_notice(srcs: list[dict]) -> str:
    """Происхождение данных на титуле обеих форм и в замечаниях окна."""
    from ecodoc.core import sanitize_sources as ss
    if srcs and all(ss.is_project_mass(s.get("source")) for s in srcs):
        return "Источники по проектной документации. Требуется подтверждение."
    if any(ss.is_project_mass(s.get("source")) for s in srcs):
        return "Часть источников по проекту. Проверьте происхождение и сопоставимость периодов."
    return ""


@with_requisite_check
def gaps(ctx: ReportContext) -> list[str]:
    """Чего не хватает для полного отчёта по № 871."""
    out = []
    srcs, subs, c = sources(ctx), air_pollutants(ctx), cfg(ctx)
    org = ctx.organization
    build = is_construction(ctx)
    if not srcs:
        out.append("не найдены источники выбросов — загрузите раздел ООС, проект "
                   "НДВ или отчёт по инвентаризации (вкладка ЗАГРУЗКА, "
                   "категория «воздух»)")
    from ecodoc.core import sanitize_sources as ss
    other = ss.other_stage_sources(ctx)
    if other:
        stage = ss.site_stage(ctx)
        nums = ", ".join("№" + str(s.get("number") or "—") for s in other[:6])
        more = "…" if len(other) > 6 else ""
        out.append(f"в отчёт взяты источники стадии «{stage}» ({len(srcs)} ИЗАВ); "
                   f"{len(other)} источников другой стадии ({nums}{more}) не "
                   "включены — выберите значение в поле «Стадия площадки»: "
                   "«эксплуатация» или «все»")


    out += [g for g in ss.stage_gaps(ctx) if g not in out]
    if project_notice(srcs) and not all(ss.is_project_mass(s.get("source")) for s in srcs):
        out.append(project_notice(srcs))
    elif project_notice(srcs):
        out.append("источники и выбросы взяты из проектной документации "
                   f"({srcs[0].get('source')}): инвентаризация по № 871 требует "
                   "подтверждения расчётом/измерениями по действующим методикам")
    if not subs and not any(s["pollutants"] for s in srcs):
        out.append("не заданы вещества и массы выбросов — заполните вкладку ВЫБРОСЫ")
    notes = summary_notes(ctx)
    if notes["foreign"]:
        out.append("вещества вкладки ВЫБРОСЫ без источника отчётной стадии в сводку "
                   "(табл. 1, 4.4.1) не включены: "
                   + ", ".join(f"{p['code'] or p['name']} ({fmt(p['total'])} т)"
                               for p in notes["foreign"])
                   + " — это вещества другой стадии или сводной таблицы; привяжите "
                     "их к источнику или удалите из вкладки ВЫБРОСЫ"
                   + ("; 0401 «углеводороды» — сумма распечатки АТП, в отчёт идут её "
                      "составляющие 2704/2732" if any(
                          str(p["code"]) == "0401" for p in notes["foreign"]) else ""))
    if notes["dropped"]:
        out.append("0401 «углеводороды» (" + ", ".join(fmt(p["t_year"]) for p in notes["dropped"])
                   + " т) — сумма составляющих распечатки АТП, совпадает с "
                   + "/".join(sorted({p.get("twin") or "2732" for p in notes["dropped"]}))
                   + " той же массы: в сводку не включён (план 1.13)")

    by_group: dict[str, dict] = {}
    for g in notes["groups"]:
        rec = by_group.setdefault(g["code"], {"name": "", "where": []})
        rec["name"] = rec["name"] or g["name"]
        rec["where"].append(f"{g['where']} — {fmt(g['t_year']) or '0'} т")
    if by_group:
        out.append("группа суммации записана как вещество: "
                   + "; ".join(f"{code}" + (f" «{rec['name']}»" if rec["name"] else "")
                               + f" ({', '.join(rec['where'])})" for code, rec in by_group.items())
                   + " — это не вещество, а сочетание веществ, их массы уже учтены своими "
                     "кодами: в таблицы и итоги отчёта (табл. 1, 4.1.1, 4.2.1, 4.4.1) группа "
                     "не включена (иначе двойной счёт); удалите её из вкладки ВЫБРОСЫ и из "
                     "веществ источников")

    for d in notes["duplicates"]:
        masses = " и ".join(f"{fmt(m)} т" for m in d["masses"])
        head = (f"вещество {d['code']}" + (f" «{d['name']}»" if d["name"] else "")
                + f" записано во вкладке ВЫБРОСЫ несколько раз (записей {len(d['masses'])}: "
                f"{masses}; Σ {fmt(sum(d['masses']))} т): ")
        if d["from_sources"]:
            out.append(head + "в сводку (табл. 1, 4.4.1) идёт Σ по источникам отчётной стадии — "
                       f"{fmt(d['used'])} т; объедините строки вкладки ВЫБРОСЫ в одну")
        else:
            out.append(head + "в сводку (табл. 1, 4.4.1) взята одна запись — первая с массой, "
                       f"{fmt(d['used'])} т, остальные не учтены; объедините строки вкладки "
                       "ВЫБРОСЫ в одну (если это выбросы разных источников — внесите источники "
                       "с массами во вкладке ВЫБРОСЫ)")

    out.extend(duplicate_gaps(ctx))

    if notes["negative"]:
        out.append("отрицательная масса выброса: "
                   + "; ".join(f"{n['code'] or n['name'] or '—'} — {n['where']}, "
                               f"{_ru_value(fmt(n['value'], 10))} {n['unit']}" for n in notes["negative"])
                   + " — масса выброса не бывает отрицательной; в сводку (табл. 1, 4.4.1) и итоги "
                     "она не взята, в табл. 4.1.1 и 4.2.1 у источника — прочерк, отчёт выпускается "
                     "как ЧЕРНОВИК_; исправьте значение (вкладка ВЫБРОСЫ / "
                     "состав выбросов источника) или удалите запись"
                   + negative_tab_text(notes["negative"]))

    tab_gap = tab_mass_gap(ctx, " (табл. 1, 4.4.1), в табл. 4.1.1 и 4.2.1 её нет")
    if tab_gap:
        out.append(tab_gap)
    if not org.ogrn:
        out.append("не указан ОГРН/ОГРНИП хозяйствующего субъекта (п. 35 «а» Порядка № 871)")
    if not org.kpp and not getattr(org, "is_individual", False):
        out.append("не указан КПП (реквизиты объекта, разд. 1.1)")
    if not org.okved:
        out.append("не указан ОКВЭД / основной вид деятельности (разд. 1.1; выписка НВОС)")
    site_obj, site_addr, site_gaps = SP.document_site(ctx)
    out.extend(site_gaps)
    if len(document_objects(ctx)) < len(ctx.objects or []):
        out.append("Не все записи карточки выделены в самостоятельные объекты. "
                   "Проверьте перечень площадок и реквизиты объектов.")
    if not site_addr:
        out.append("не указан адрес места нахождения объекта ОНВ (п. 35 Порядка № 871)")
    if not site_obj or not site_obj.code:
        out.append("не указан код объекта ОНВ (реквизиты объекта, разд. 1.1)")
    if site_obj and not site_obj.oktmo:
        out.append("не указан ОКТМО площадки (разд. 1.1)")
    hours_missing, untyped = [], []
    for s in srcs:
        if not s["number"]:
            out.append(f"источник «{s['name'] or '—'}»: не указан номер ИЗАВ")
        if not s["pollutants"]:
            out.append(f"источник №{s['number'] or '—'}: не указаны вещества и объёмы")
        missing = [lbl for key, lbl in (("height", "высота"), ("x1", "координаты X1/Y1"),
                                        ("speed", "скорость ГВС"), ("volume", "объём ГВС"),
                                        ("temperature", "температура ГВС"))
                   if not s[key]]
        if s["org"] is True and missing:
            out.append(f"источник №{s['number'] or '—'} «{s['name']}»: нет параметров "
                       f"ИЗАВ для табл. 3.2 — {', '.join(missing)}")
        if s["org"] is False and not (s["x1"] and s["x2"] and s["area_width"]):
            out.append(f"источник №{s['number'] or '—'} «{s['name']}»: для площадного "
                       "ИЗАВ нужны координаты X1/Y1/X2/Y2 и ширина площадки")
        if s["org"] is False and not s["height"]:
            out.append(f"источник №{s['number'] or '—'} «{s['name']}»: не указана высота")
        if s["org"] is None:


            subs_t = [f"{p['code'] or p['name']} {fmt(p['t_year'])} т" for p in s["pollutants"]
                      if _num(p["t_year"])]
            untyped.append(izav_label(s) + (f" — {', '.join(subs_t[:8])}"
                                            + (" …" if len(subs_t) > 8 else "") if subs_t else ""))
        if not (s["hours_day"] and s["hours_year"]):
            hours_missing.append(s["number"] or "—")
        if build and not method_for(s, True):
            out.append(f"источник №{s['number'] or '—'} «{s['name']}»: не указана методика "
                       "расчёта выбросов (перечень № 35-р). Укажите её в записи источника. "
                       + places.json_place("Методика расчёта",
                                           '"emission_sources": [{"number": "<номер ИЗАВ>", "method": "<методика>"}]'))
        for p in s["pollutants"]:
            if not p["code"]:
                out.append(f"источник №{s['number']}: у вещества «{p['name']}» нет кода")
            if not p["g_s"]:
                out.append(f"источник №{s['number']}: у {p['code'] or p['name']} нет "
                           "мощности выброса, г/с (п. 38 Порядка № 871)")
            if not p["t_year"]:
                out.append(f"источник №{s['number']}: у {p['code'] or p['name']} нет "
                           "валового выброса, т/год")
    if untyped:

        more = f"; … и ещё {len(untyped) - 6} ИЗАВ" if len(untyped) > 6 else ""
        out.append("тип источника выбросов не определён — в базе не сказано, организованный он "
                   "или неорганизованный, а номер не из диапазонов 0001–5999 (организованные) / "
                   "6001–9999 (неорганизованные): " + "; ".join(untyped[:6]) + more
                   + " — в графу «в т. ч. от организованных источников» табл. 4.4.1 этот выброс "
                     "не отнесён (прочерк), в числе организованных ИЗАВ источник не считается, "
                     "графа «Тип ИЗАВ» табл. 4.2.1 пуста; " + KIND_NEED)

    for note in shared_geometry_notes(srcs):
        out.append(note[:-1] + " — пояснение напечатано под табл. 4.2.1 отчёта (и под табл. 2.6 "
                   "проекта НДВ); если у источников есть собственные координаты и размеры, "
                   "внесите их в данные источников (координаты концов X1, Y1, X2, Y2 и ширина "
                   "площадного источника — " + SOURCES_WORDS + ")")
    if hours_missing:
        out.append("нет времени работы источников выделения (час/сут, часов за период) "
                   f"для табл. 4.1.1: №{', №'.join(hours_missing)} — задайте "
                   "часы работы в сутки и за период у источника или график работы техники "
                   "(реестр техники по ПОС: № ИЗАВ, месяцы, дни и часы работы — загрузите ПОС "
                   "(вкладка ЗАГРУЗКА) или впишите в данных площадки, " + JSON_PLACE + ")")
    for p in subs:
        if not p["code"]:
            out.append(f"вещество «{p['name'] or '—'}»: не указан код")
        if not p["total"]:
            out.append(f"вещество {p['name'] or p['code']}: не указана масса, т/год")




    mism = mass_mismatch(ctx)
    if mism:
        out.append(MISMATCH_NOTE + ": " + "; ".join(
            f"{m['code']} — по источникам {fmt(m['t_src'])} т/год, во вкладке "
            f"ВЫБРОСЫ {fmt(m['t_base'])} т/год" for m in mism)
            + ". Отчёт выпущен как ЧЕРНОВИК_ без таблицы 4.4.1; приведите "
              "вкладку ВЫБРОСЫ к сумме по источникам отчётной стадии "
              "(ОЧИСТКА базы пересчитывает массы от источников) или исправьте "
              "источники")







    unknown, missing, differs, bad_state = [], [], [], []
    no_state = False
    for r in substance_totals(ctx):
        if not r["code"]:
            continue
        ref = substance_ref(ctx, r["code"])
        lack = []
        if not (ref["pdk_mr"] or ref["pdk_ss"] or ref["pdk_sg"] or ref["obuv"]):
            lack.append("ПДК/ОБУВ")
        if not ref["hazard"]:
            lack.append("класс опасности")
            unknown.append(r["code"])
        if not ref["state"]:
            lack.append("агрегатное состояние (твёрдое / жидкое и газообразное)")
            no_state = True
            if ref["state_raw"]:
                bad_state.append(f"{r['code']} — «{ref['state_raw']}»")
        if lack:
            missing.append(f"{r['code']} — {', '.join(lack)}")
        for field, own, base in ref["conflicts"]:
            words = {"solid": "твёрдое", "gas": "жидкое / газообразное"}
            differs.append(f"{r['code']} — {SUBSTANCE_LABELS[field]}: вручную "
                           f"{words.get(own, own)}, в справочнике {words.get(base, base)}")
    if unknown:
        out.append("класс опасности не найден в справочнике для кодов "
                   + ", ".join(unknown) + " — сверьте с СанПиН 1.2.3685-21 "
                   "(класс опасности в ручных сведениях о веществах — " + INV_DATA_WORDS + "; "
                   "если класс для вещества не установлен — запишите «-»)")
    if missing:
        out.append("нет в справочнике веществ программы: "
                   + "; ".join(missing) + " — в табл. 1 стоит «-»"
                   + ("; вещество без агрегатного состояния для раскладки табл. 4.4.1 "
                      "отнесено к жидким и газообразным" if no_state else "")
                   + "; задайте недостающее для объекта вручную по СанПиН "
                   "1.2.3685-21 и перечню № 2909-р — " + SUBSTANCE_PLACE
                   + ". Состояние укажите словами «твёрдое», «жидкое» или «газообразное».")
    if bad_state:
        out.append("агрегатное состояние вещества в ручных сведениях не распознано: "
                   + "; ".join(bad_state) + " — укажите «твёрдое», «жидкое» или "
                   "«газообразное» (агрегатное состояние в ручных сведениях о веществах — "
                   + INV_DATA_WORDS + ")")
    if differs:
        out.append("ручные сведения о веществах отличаются от справочника программы — в "
                   "документе напечатано ручное значение: " + "; ".join(differs)
                   + " — проверьте по СанПиН 1.2.3685-21 и оставьте верное")

    for g in gou_list(ctx):
        if not refdata.gou_efficiency(g)["known"]:
            out.append(f"ГОУ «{_first(g, 'name', 'type', default='—')}» (ИЗАВ № "
                       f"{_first(g, 'izav', default='—')}): не указана эффективность "
                       "очистки, % — проектная и фактическая: "
                       "разд. 1.2.3, табл. 4.3.1 и расчёт очистки в табл. 4.4.1")


    unused = gou_unused(ctx)
    if unused:
        out.append("ГОУ не вошли в графы очистки табл. 4.4.1 — выброс их веществ показан без "
                   "очистки: " + "; ".join(unused) + " — проверьте № ИЗАВ и коды очищаемых "
                   "веществ (" + GOU_DATA_WORDS + ")")

    og = t37_org_gaps(ctx)
    if og["no_split"] and srcs:
        out.append("графа «в т. ч. от организованных источников» табл. 4.4.1 не заполнена "
                   "(прочерк) у веществ " + ", ".join(og["no_split"]) + " — их масса взята из "
                   "вкладки ВЫБРОСЫ, разбивки по источникам отчётной стадии нет; привяжите "
                   "вещества к источникам (вещества источника — " + SOURCES_WORDS + ")")
    if og["partial"]:
        out.append("итог графы «в т. ч. от организованных источников» табл. 4.4.1 — НЕПОЛНАЯ "
                   "сумма: у веществ " + ", ".join(og["untyped"] + og["no_split"])
                   + " графа не определена (прочерк), итог сложен только из заполненных строк")

    if c.get("previous") in (None, ""):
        out.append("нет сведений о результатах предыдущей инвентаризации (разд. 1.3) — "
                   + PREVIOUS_PLACE + ". Если инвентаризация проводится впервые, вместо текста укажите false.")
    if c.get("measures") in (None, ""):
        out.append("нет сведений о мероприятиях по охране атмосферного воздуха (разд. 1.2.4) — "
                   + MEASURES_PLACE + ". Если мероприятия ранее не разрабатывались, вместо текста укажите false.")



    from ecodoc.core import approver
    if not head_title(ctx):
        where = (f"разд. 1.1; гриф и приказ — подписант филиала, {APPROVER_WORDS}" if approver.is_set(ctx)
                 else "гриф «УТВЕРЖДЕНО», разд. 1.1, приказ")
        out.append(f"не определена должность руководителя ({where}): ОПФ по наименованию не "
                   "распознана — укажите должность в поле «Должность» карточки организации на вкладке ОРГАНИЗАЦИЯ")
    out.extend(approver.approver_gaps(ctx))

    out.extend(requisite_gaps(ctx))
    hidden = hidden_requisites_gap(ctx)
    if hidden:
        out.append(hidden)




    signer = grif_signer(ctx)
    if signer["case_gap"]:
        out.append(signer["case_gap"])
    if signer["approver"]:
        case_gap = _fio_case_gap(requisite_view(ctx).get("head_fio") or "", "в реквизитах организации")
        if case_gap and case_gap not in out:
            out.append(case_gap)
    if build and not programs(ctx):
        out.append("не указаны программы расчёта выбросов (перечень программ — " + INV_DATA_WORDS
                   + ") — приложение «Сертификаты соответствия программ расчёта выбросов» в "
                   "перечень не включено")
    dev = developer(ctx)
    if not dev.get("name"):
        out.append("не указан разработчик отчёта (профиль разработчика в настройках "
                   "программы или " + DEVELOPER_PLACE + ")")
    else:





        shown = developer_as_printed(dev)
        miss = [lbl for key, lbl in refdata.DEVELOPER_REQUIRED
                if key != "name" and refdata.developer_gaps(shown, keys=((key, lbl),))]
        if miss:
            own = c.get("developer")
            out.append("в профиле разработчика нет: " + ", ".join(miss)
                       + " (лист «Сведения о разработчике») — настройки программы, профиль разработчика"
                       + (" либо " + DEVELOPER_PLACE if own else ""))
            if DEVELOPER_REQUISITES_UNPRINTED in developer_gaps(dev):
                out.append(DEVELOPER_REQUISITES_UNPRINTED)
    out.extend(developer_warnings(ctx))
    if not executors(ctx):
        out.append("не указаны исполнители (лист «Сведения о разработчике») — "
                   + places.json_place("исполнители отчёта", '"air_inventory": {"executors": ["<ФИО>"]}')
                   + " или ответственный эколог программы ПЭК")
    if not c.get("production"):
        out.append("нет описания технологии производства и оборудования "
                   "(разд. 1.2.1; п. 35 «б» Порядка № 871)"
                   + (" — для стройплощадки: этапы работ по ПОС/календарному плану"
                      if build else ""))

    if not tenants(ctx)["known"]:
        out.append("нет сведений об арендаторах и субарендаторах на территории объекта "
                   "(разд. 1.1 и 1.2.1) — " + TENANTS_PLACE
                   + ". Если арендаторов нет, вместо текста укажите false.")


    if build and not any(m["emits"] is not False and not m["from_oos"] for m in machinery(ctx)):
        out.append("нет реестра техники с графиком работы (ПОС п. 11.1: наименование, "
                   "марка, назначение, кол-во, месяцы, дней/мес, час/сут, ИЗАВ) — "
                   + MACHINERY_PLACE + ". Таблицы 2.1 и 5.1 отчёта.")


    und = undetermined_machinery(ctx)
    no_drive = [m for m in und if not m["engine"]]
    process = [m for m in und if m["engine"]]
    if no_drive:
        out.append("привод не определён: " + "; ".join(machinery_label(m) for m in no_drive)
                   + " — укажите привод (ДВС — источник выбросов, электрический — нет) в реестре "
                     "техники («ДВС» / «электро»): " + MACHINERY_PLACE + ". "
                     "до этого машины не включены ни в ведомость техники-источников (табл. 2.1, "
                     "5.1), ни в перечень оборудования, не являющегося источником")
    if process:
        out.append("не определено, является ли оборудование источником выбросов: "
                   + "; ".join(machinery_label(m) + (f", привод «{m['engine']}»" if m["engine"] else "")
                               for m in process)
                   + " — окрасочные / малярные / битумные работы, резка металла дают выброс и без ДВС; "
                     "укажите, даёт ли оборудование выброс: "
                   + places.json_place("признак выброса", '"machinery": [{"name": "<наименование>", "emits": true}]')
                   + " (true или false). До "
                     "этого оно не включено ни в ведомость техники-источников, ни в перечень "
                     "оборудования, не являющегося источником")
    if not c.get("surroundings"):
        out.append("нет характеристики прилегающей местности (разд. 1.4; п. 35 «г»)")
    if not c.get("szz") and not build:
        out.append("нет сведений о размерах и границах СЗЗ (разд. 1.5; п. 35 «д»)")
    if not responsible(ctx):
        out.append("не указано ответственное за инвентаризацию должностное лицо (п. 35 «е»; "
                   "разд. 1.1 и приказ в приложении) — ответственный эколог программы ПЭК "
                   "или " + RESPONSIBLE_PLACE + ". Если отвечает руководитель, укажите "
                   '"air_inventory": {"responsible_is_director": true}')
    if not c.get("map") and not build:
        out.append("нет карты-схемы территории объекта ОНВ с ИЗАВ (разд. 3; п. 37 Порядка)")
    if not gou_list(ctx) and has_gou(ctx) is None:
        out.append("не указано, есть ли ГОУ (табл. 3.6). Если их нет, подтвердите " + NO_GOU_PLACE)
    elif has_gou(ctx) and not gou_list(ctx):


        out.append("в базе отмечено, что ГОУ есть, но ГОУ не описаны (" + GOU_DATA_WORDS + ": "
                   "тип, марка, № ИЗАВ, эффективность проектная и фактическая, вещества) "
                   "— разд. 1.2.3, табл. 4.3.1 и расчёт очистки в табл. 4.4.1")
    measured = measured_sources(ctx)
    if measured and not measurements(ctx):
        out.append("есть источники с инструментальным определением, но нет протоколов "
                   "измерений для табл. 2.1 (разд. 6; приложение 2 Порядка)")
    if measured and not labs(ctx):
        out.append("есть источники с инструментальным определением (№"
                   + ", №".join(measured) + "), но не указана аккредитованная лаборатория "
                   "(наименование и аттестат аккредитации лаборатории — " + INV_DATA_WORDS
                   + ") — раздел «Копия аттестата "
                   "аккредитации…» без сведений" + ("; приложение с копией аттестата в "
                                                    "перечень не включено" if build else ""))
    if not c.get("methods") and not any(method_for(s, build) for s in srcs):
        out.append("не указаны методики расчёта выбросов по источникам (разд. 2 и 5; "
                   "перечень методик — распоряжение Минприроды от 14.12.2020 № 35-р)")
    if build:
        per = construction_period(ctx)
        if not per["start"]:
            out.append("не указана дата начала периода инвентаризации (дата начала работ "
                       "по выписке НВОС / РНС) — "
                       + places.json_place("начало строительства", '"construction": {"start": "ДД.ММ.ГГГГ"}'))
        if not (c.get("order_no") and c.get("order_date")):
            out.append("не указаны номер и дата приказа о проведении инвентаризации "
                       "(приложение 3) — " + places.json_place(
                           "приказ", '"air_inventory": {"order_no": "<номер>", "order_date": "ДД.ММ.ГГГГ"}'))
    elif not c.get("date"):
        out.append("не указана дата проведения/утверждения инвентаризации (п. 34 Порядка)")






    hyg = refdata.hygiene_norms_gap_for(ctx, c.get("date"), project=True)
    if hyg:
        out.append(hyg)
    return out




def rows_t1(ctx: ReportContext, ru: bool = False, draft: bool = False) -> list[list[str]]:
    """Таблица 1 введения: полный перечень ЗВ — 11 граф (ПДК м.р./с.г./с.с.,
    ОБУВ, класс из общего справочника, а чего в нём нет — из ручных сведений
    объекта, substance_ref (ЗБ-29); г/с и т за год и суммарно). Нет значения —
    «-» во всех графах справки, включая класс (ЗБ-30: раньше класс оставался
    пустым рядом с «-» в ПДК); в черновике у класса — «[требуется]»."""
    req = "[требуется]" if draft else ""
    dash = "-"
    rows = []



    for r in sorted(substance_totals(ctx), key=lambda x: _code_key(x["code"], x["name"])):
        ref = substance_ref(ctx, r["code"])
        cls = str(ref["hazard"] or req or dash)
        g = _n(r["g_s"], 7, ru, fixed=True) if r["g_s"] else req
        t = _n(r["t_year"], 7, ru, fixed=True) if r["t_year"] else req
        rows.append([r["code"], r["name"] or ref["name"],
                     ref["pdk_mr"] or dash, ref["pdk_sg"] or dash,
                     ref["pdk_ss"] or dash, ref["obuv"] or dash, cls,
                     g, t, g, t])
    return rows


def _code_key(code: str, name: str = "") -> tuple:
    """Ключ сортировки по коду вещества: числовые коды по значению, остальные
    (без кода) — в конце по наименованию."""
    c = str(code or "").strip()
    return (0, int(c), "") if c.isdigit() else (1, 0, str(name or "").lower())


def totals_t1(ctx: ReportContext, ru: bool = False) -> list[list[str]]:
    """Итоги таблицы 1: «Всего веществ N», «в том числе твердых n»,
    «жидких и газообразных m» с суммами г/с и т (эталон, табл. 1)."""
    rows = substance_totals(ctx)
    solid, gas = solid_split(ctx)

    def sums(items):
        g = sum(x["g_s"] for x in items)
        t = sum(x["t_year"] for x in items)
        return [_n(g, 7, ru, fixed=True), _n(t, 7, ru, fixed=True)] * 2

    return [[f"Всего веществ {len(rows)}"] + [""] * 6 + sums(rows),
            [f"в том числе твердых {solid}"] + [""] * 6 + sums([x for x in rows if x["solid"]]),
            [f"жидких и газообразных {gas}"] + [""] * 6 + sums([x for x in rows if not x["solid"]])]


def rows_t31(ctx: ReportContext, ru: bool = False, draft: bool = False) -> list[list[str]]:
    """Табл. 3.1 (4.1.1): источники выделения — 18 граф. Если ИВ не заданы
    отдельно — ИВ = «{ИЗАВ}01» (как в выгрузке «Эколога»: 650101); у
    стройплощадки участки 01, 02… «Территория площадки строительства»."""
    from ecodoc.core import sanitize
    build = is_construction(ctx)
    req = "[требуется]" if draft else ""
    c = cfg(ctx)
    rows = []
    for idx, s in enumerate(sources(ctx), start=1):
        emitters = s["emitters"] or [{"number": f"{s['number']}01" if s["number"] else "",
                                      "name": s["name"]}]
        if build:
            workshop = str(s["workshop"] or "")
            workshop_name = str(c.get("workshop_name") or "") if workshop else ""
            site = str(s["site"] or f"{idx:02d}")
            site_name = str(c.get("site_name") or "Территория площадки строительства")
        else:
            workshop = str(s["workshop"] or "1")
            workshop_name = str(c.get("workshop_name", "Площадка"))
            site = str(s["site"] or "")
            site_name = ""
        for e in emitters:


            subs = [p for p in (e.get("pollutants") or []) if isinstance(p, dict)
                    and not sanitize.is_sum_group(_first(p, "code"))] or s["pollutants"]
            for i, p in enumerate(subs or [{}]):
                t = _first(p, "t_year")
                first = i == 0
                h_day = (_n(_first(e, "hours_day", default=s["hours_day"]), 2, ru) or req) if first else ""
                h_year = (_n(_first(e, "hours_year", default=s["hours_year"]), 1, ru) or req) if first else ""
                rows.append([
                    workshop if first else "",
                    str(_first(e, "workshop_name", default=workshop_name)) if first else "",
                    site if first else "",
                    str(_first(e, "site_name", default=site_name)) if first else "",
                    str(_first(e, "number", default=s["number"])) if first else "",
                    str(_first(e, "name", default=s["name"])) if first else "",



                    (str(_first(e, "mode", default=s["mode"]) or "") or "-") if first else "",
                    h_day, h_year,
                    str(_first(e, "count", default=s["count"])) if first else "",
                    str(_first(p, "code")), str(_first(p, "name")),

                    mass_cell(_first(p, "g_s", "gs"), 7, ru, fixed=True),
                    mass_cell(t, 6, ru, fixed=True), mass_cell(t, 6, ru, fixed=True),
                    str(_first(e, "gou", default=(s["gou"].get("inv_no", "") if isinstance(s["gou"], dict) else ""))),
                    s["number"], s["note"] if first else ""])
    return rows


def t32_group_rows(ctx: ReportContext) -> list[list[str]]:
    """Групповые строки табл. 4.2.1 (как в выгрузке «Эколога»): объект ОНВ
    с адресом и площадка «001, …»."""
    obj, site_addr, _ = SP.document_site(ctx)
    if not obj:
        return []
    head = obj.name or ""
    if site_addr:
        head += f" по адресу: {site_addr}"
    if obj.cadastral:
        head += f", кадастровый номер: {obj.cadastral}"


    name = requisite_view(ctx)["name"]
    if name:
        head += f" — {name}"
    site = str(cfg(ctx).get("site_title") or
               ("Строительная площадка" if is_construction(ctx) else "Промплощадка"))
    return [[head] + [""] * (len(T32_HEADER) - 1),
            [f"001, {site}"] + [""] * (len(T32_HEADER) - 1)]


def rows_t32(ctx: ReportContext, ru: bool = False, draft: bool = False,
             groups: bool = False) -> list[list[str]]:
    """Табл. 3.2 (4.2.1): стационарные ИЗАВ — строка на каждое вещество
    источника. У неорганизованных устье/скорость/объём/температура — «-»
    (как в «Экологе»), ширина площадного источника — графа 13."""
    req = "[требуется]" if draft else ""
    rows = t32_group_rows(ctx) if groups else []
    for s in sources(ctx):
        unorg = s["org"] is False
        dash = "-" if unorg else ""


        zero = "0" if s["org"] is True else req

        def par(value, digits, zero_dash=True):
            if unorg and (_zero(value) if zero_dash else not value):
                return dash
            return _n(value, digits, ru) or (req if not unorg else dash)

        circle = s["diameter"] or ("" if s["length"] else req)
        for i, p in enumerate(s["pollutants"] or [{}]):




            head = [s["number"] or req, izav_type_code(s) or s["type"] or req, s["name"] or req,
                    str(s["count"]), _n(s["height"], 2, ru) or req,
                    par(circle, 2) if unorg else (_n(circle, 2, ru) or circle),
                    par(s["length"], 2), par(s["width"], 2),
                    _n(s["x1"], 2, ru) or req, _n(s["y1"], 2, ru) or req,
                    _n(s["x2"], 2, ru) or zero,
                    _n(s["y2"], 2, ru) or zero,
                    _n(s["area_width"], 2, ru) or zero,
                    str(s["mode"] or "-"),
                    par(s["speed"], 2), _n(s["speed_v"], 2, ru),
                    par(s["volume"], 6), par(s["temperature"], 1),
                    dash if unorg else _n(s["density"], 3, ru)]
            if i:
                head = [""] * len(head)
            t = p.get("t_year")
            rows.append(head + [
                str(p.get("code", "")), str(p.get("name", "")),
                _n(p.get("conc"), 5, ru) or (dash if unorg else ""),

                mass_cell(p.get("g_s"), 7, ru, fixed=True), mass_cell(t, 6, ru, fixed=True),
                mass_cell(t, 6, ru, fixed=True), s["note"] if i == 0 else ""])
    return rows


def rows_t36(ctx: ReportContext, draft: bool = True) -> list[list[str]]:
    """Табл. 3.6: ГОУ."""
    req = "[требуется]" if draft else ""
    rows = []
    for i, g in enumerate(gou_list(ctx), start=1):
        subs = g.get("pollutants") or g.get("substances") or [""]
        for j, sub in enumerate(subs if isinstance(subs, list) else [subs]):
            rows.append([
                str(_first(g, "workshop", default="1")) if j == 0 else "",
                str(_first(g, "workshop_name", default="Площадка")) if j == 0 else "",
                str(_first(g, "site", default=str(i))) if j == 0 else "",
                str(_first(g, "emitter", "source")) if j == 0 else "",
                str(_first(g, "name", "type", default=("[требуется: тип, марка, № в реестре]" if draft else ""))) if j == 0 else "",
                str(_first(g, "izav")) if j == 0 else "",



                refdata.gou_efficiency(g)["design"] or req,
                refdata.gou_efficiency(g)["actual"] or req,
                str(sub) if isinstance(sub, str) else f"{sub.get('name', '')} ({sub.get('code', '')})",
                str(_first(g, "coef_norm", default=req)),
                str(_first(g, "coef_actual", default=req))])
    return rows


def rows_t37(ctx: ReportContext, ru: bool = False) -> tuple[list[list[str]], list[list[str]]]:
    """Табл. 3.7 (4.4.1): суммарные выбросы; возвращает (строки, итоги).
    Строки сгруппированы заголовками «твердые» / «жидкие и газообразные»
    (как в выгрузке «Эколога»), формат docx — 6 знаков с запятой.

    Очистка — по ИЗАВ, на которых стоит ГОУ (Х-46; _aggregate: ГОУ ↔ ИЗАВ по
    номеру, вещество по коду, ГОУ без № ИЗАВ — ко всему выбросу вещества):
    «поступает на очистку» = выброс этих ИЗАВ / (1 − эффективность), выброс
    того же вещества от ИЗАВ без установки остаётся «без очистки». Раньше
    очистка относилась ко всему выбросу вещества — при двух источниках одного
    вещества, один с ГОУ, графы «поступило / уловлено» были завышены (завод
    с циклоном на аспирации и складом без очистки: 5 т вместо 4 т); числа
    те же, что в разделе 1 формы 2-ТП (воздух).

    Графа «в т. ч. от организованных источников» — только выброс
    организованных ИЗАВ минуя ГОУ; у вещества, часть выброса которого идёт от
    ИЗАВ с неопределённым типом (Х-47) или масса которого взята из вкладки
    ВЫБРОСЫ без разбивки по источникам, графа неизвестна — «-» (не ноль и не
    «организованные» по умолчанию); в итоговой строке тогда сумма только
    известных значений (ничего не известно — «-»), а gaps() это называет.
    """
    rows, tot = [], {"all": [0.0] * 8, "solid": [0.0] * 8, "gas": [0.0] * 8}
    org_unknown = {"all": False, "solid": False, "gas": False}
    org_known = {"all": False, "solid": False, "gas": False}
    group = None
    for r in substance_totals(ctx):
        g_name = "solid" if r["solid"] else "gas"
        if g_name != group:
            group = g_name
            rows.append([T37_GROUP_SOLID if r["solid"] else T37_GROUP_GAS] + [""] * 9)
        raw, inc, caught, out_t = r["t_raw"], r["t_in"], r["t_caught"], r["t_out"]

        org = r["t_org"] if (r["org_known"] or not raw) else None
        vals = [raw + inc, raw, org, inc, caught, 0.0, out_t, r["t_year"]]
        rows.append([r["code"], r["name"]]
                    + ["-" if v is None else _n(v, 6, ru, fixed=True) for v in vals])
        for key in ("all", g_name):
            tot[key] = [a + (b or 0.0) for a, b in zip(tot[key], vals)]
            if org is None:
                org_unknown[key] = True
            elif org:
                org_known[key] = True

    def total_row(label: str, key: str) -> list[str]:
        cells = [_n(v, 6, ru, fixed=True) for v in tot[key]]
        if org_unknown[key] and not org_known[key]:
            cells[2] = "-"
        return [label, ""] + cells

    totals = [total_row("Всего:", "all"), total_row("в т. ч. твердых:", "solid"),
              total_row("в т. ч. жидких и газообразных:", "gas")]
    return rows, totals


def t37_org_gaps(ctx: ReportContext) -> dict:
    """Где графа «в т. ч. от организованных источников» табл. 3.7 (4.4.1) не
    определена: no_split — вещества с массой вкладки ВЫБРОСЫ без разбивки по
    источникам; untyped — вещества, идущие (минуя ГОУ) от ИЗАВ без типа;
    partial — в итоговой строке при этом напечатано число (сумма неполная)."""
    no_split, untyped, known = [], [], False
    for r in substance_totals(ctx):
        if not r["t_raw"]:
            continue
        if r["untyped"]:
            untyped.append(r["code"] or r["name"])
        elif not r["org_known"]:
            no_split.append(r["code"] or r["name"])
        elif r["t_org"]:
            known = True
    return {"no_split": no_split, "untyped": untyped,
            "partial": bool(known and (no_split or untyped))}


def rows_machinery(ctx: ReportContext) -> list[list[str]]:
    """Табл. 2.1 / 5.1: техника-источники (8 граф) — только emits is True;
    техника с неопределённым признаком (undetermined_machinery) в ведомость
    «…являющихся источниками загрязнения атмосферы» не идёт (ПЛ-22)."""
    rows = []
    for m in machinery(ctx):
        if m["emits"] is not True:
            continue
        brand = m["brand"] + (f" ({m['power']})" if m["power"] else "")
        rows.append([m["stage"], m["name"], brand, m["category"], m["count"],
                     m["months"] or "—", m["days"] or "—", m["hours"] or "—"])
    return rows


def rows_machinery_izav(ctx: ReportContext) -> list[list[str]]:
    """Таблица «№ и наименование ИЗА — машина» (7 граф), по ИЗАВ."""
    names = {s["number"]: s["name"] for s in sources(ctx)}
    rows = []
    for m in sorted((m for m in machinery(ctx) if m["emits"] is True and m["izav"]),
                    key=lambda m: _sort_key(m["izav"])):
        label = m["izav"] + (f" – {names[m['izav']]}" if names.get(m["izav"]) else "")
        brand = m["brand"] + (f" ({m['power']})" if m["power"] else "")
        rows.append([label, m["name"], brand, m["count"],
                     m["months"] or "—", m["days"] or "—", m["hours"] or "—"])
    return rows


def non_source_machinery(ctx: ReportContext) -> list[dict]:
    """Техника, не являющаяся источником выбросов (электрооборудование и т.п.)
    — только emits is False; «не определено» сюда не относится (ПЛ-22)."""
    return [m for m in machinery(ctx) if m["emits"] is False]


def undetermined_machinery(ctx: ReportContext) -> list[dict]:
    """Техника, о которой не определено, источник ли она выбросов (emits is
    None, ПЛ-22): привод в ПОС не указан (engine «» — бетононасос, компрессор,
    трамбовка, мойка колёс на объекте А) либо привод известен, а выброс от
    процесса не определить (окрасочное / малярное / битумное оборудование).
    Чистовик не печатает её ни в ведомости источников, ни в перечне «не
    являющееся источником» — только констатацию о составе исходных данных
    (machinery_note); gaps() просит указать привод."""
    return [m for m in machinery(ctx) if m["emits"] is None]


def machinery_label(m: dict) -> str:
    """Машина в тексте: «Трамбовка ручного типа TSS HCD70 (2,2 кВт)»."""
    return (m["name"] + (f" {m['brand']}" if m["brand"] else "")
            + (f" ({m['power']})" if m.get("power") else ""))


def machinery_note(ctx: ReportContext, draft: bool = False) -> list[str]:
    """Констатации о технике с неопределённым признаком источника (ПЛ-22) —
    о составе исходных данных, без утверждения «источник / не источник»:
    «Для оборудования <перечень> тип привода в проекте организации
    строительства не указан.»; для оборудования с известным приводом, у
    которого выброс зависит от процесса, — «…в проекте организации
    строительства не указано, является ли оно источником выброса
    загрязняющих веществ.». В черновике — с пометкой «[требуется: …]»."""
    und = undetermined_machinery(ctx)
    no_drive = [m for m in und if not m["engine"]]
    process = [m for m in und if m["engine"]]
    out = []
    if no_drive:
        out.append("Для оборудования " + "; ".join(machinery_label(m) for m in no_drive)
                   + " тип привода в проекте организации строительства не указан."
                   + (" [требуется: привод — ДВС или электрический]" if draft else ""))
    if process:
        out.append("Для оборудования " + "; ".join(machinery_label(m) for m in process)
                   + " в проекте организации строительства не указано, является ли оно "
                   "источником выброса загрязняющих веществ."
                   + (" [требуется: даёт ли оборудование выброс загрязняющих веществ]"
                      if draft else ""))
    return out


def rows_t21(ctx: ReportContext, draft: bool = True) -> list[list[str]]:
    rows = []
    for i, m in enumerate(measurements(ctx), start=1):
        rows.append([str(i), str(_first(m, "date")), str(_first(m, "place", "source_name")),
                     str(_first(m, "izav", "number")), fmt(_first(m, "diameter"), 2),
                     fmt(_first(m, "speed"), 2), fmt(_first(m, "volume"), 4),
                     fmt(_first(m, "temperature"), 1), fmt(_first(m, "pressure"), 2),
                     fmt(_first(m, "humidity"), 2),
                     f"{_first(m, 'name')} ({_first(m, 'code')})",
                     str(_first(m, "method", default=("[требуется: методика измерений]" if draft else ""))),
                     fmt(_first(m, "conc"), 5), fmt(_first(m, "g_s_avg", "g_s"), 7),
                     fmt(_first(m, "g_s_max", "g_s"), 7)])
    return rows


NONSTATIONARY_NOTES = {
    "11": ("Нестационарность режимов работы ИЗАВ и их временных характеристик "
           "отсутствует. Выброс ЗВ от ИЗАВ осуществляется одновременно."),
    "12": "Одновременность выбросов отсутствует.",
    "13": "Нестационарность выбросов отсутствует.",
}


def nonstationary_notes(ctx: ReportContext) -> dict[str, str]:
    """Подписи под табл. 7.1–7.3 при отсутствии нестационарности (эталон:
    констатация под таблицей, не в ячейке — СР-ИНВ № 25); при записанных
    режимах (air_inventory.nonstationary) — пусто."""
    if cfg(ctx).get("nonstationary"):
        return {}
    return dict(NONSTATIONARY_NOTES)


def nonstationary_rows(ctx: ReportContext) -> dict[str, list[list[str]]]:
    """Табл. 1.1–1.3: если режимов нет — по одной строке-констатации (как в
    отчёте; для xlsx). Для docx констатация идёт подписью под таблицей —
    nonstationary_notes()."""
    c = cfg(ctx)
    if c.get("nonstationary"):
        ns = c["nonstationary"]
        return {"11": [[str(x) for x in r] for r in ns.get("modes", [])],
                "12": [[str(x) for x in r] for r in ns.get("simultaneity", [])],
                "13": [[str(x) for x in r] for r in ns.get("stages", [])]}
    return {"11": [["Нестационарность режимов работы ИЗАВ и их временных характеристик "
                    "отсутствует. Выброс ЗВ от ИЗАВ осуществляется одновременно."] + [""] * 5],
            "12": [["Одновременность выбросов отсутствует"] + [""] * 6],
            "13": [["Нестационарность выбросов отсутствует"] + [""] * 4]}











_NUM_COL_RX = re.compile(
    r"г/с|г/сек|т/год|т/период|тонн|, м\b|мг/м3|м/с|м3/с|град|кг/м3|%|час|Высота|Ширина|"
    r"Координат|Число ИЗАВ|Количество ИВ|Количество, ед|Кол-во|Количество загрязняющих|"
    r"Выбрасывается|Поступает|Из поступивших|Всего выброшено|мощность выброса|валов|"
    r"Итого за год|концентрация|Коэффициент|Эффективность|Выброс|Скорость|Объем|"
    r"Температура|Плотность|диаметр|длина|ширина|давление|паров воды", re.I)
_TEXT_COL_RX = re.compile(r"код|^№|\bНомер\b|ПДК|ОБУВ|Класс|(?:№|номер|описание)\s+режима|"
                          r"режим работы|на конкретном режиме|наименование|Инвентарный|"
                          r"Примечание|Дата|методик|п/п|Вид |Ссылка", re.I)
_XL_NUM_RX = re.compile(r"^-?\d+(?:[.,]\d+)?$")


def _numeric_columns(header: list[str]) -> list[bool]:
    return [bool(_NUM_COL_RX.search(str(h))) and not _TEXT_COL_RX.search(str(h)) for h in header]


def _xl_number(value):
    """«0.0051996» / «0,018425» / «37» → число для ячейки xlsx; прочее — как есть."""
    if not isinstance(value, str):
        return value
    s = value.strip().replace("\xa0", "").replace(" ", "")
    if not _XL_NUM_RX.match(s):
        return value
    s = s.replace(",", ".")
    try:
        d = Decimal(s)
    except Exception:
        return value
    return int(d) if "." not in s else float(d)


def _sheet(wb, name: str, title: str, header: list[str], rows: list[list[str]],
           totals: list[list[str]] | None = None, width: int = 18,
           draft: bool = True, empty: str = ""):
    """Лист таблицы № 871. Пустая таблица: в черновике «[требуется: данные не
    заведены]», в чистовике — `empty` (типовая констатация) или «—».
    Числа в графах выбросов/параметров — числовые ячейки с фиксированным
    форматом (г/с — 7 знаков, т — 6), а не текст с точкой (В14)."""
    ws = wb.create_sheet(name)
    xlsx.merge(ws, f"A1:{chr(64 + min(len(header), 26))}1", title, bold=True, align="left")
    xlsx.header_row(ws, 2, header)
    xlsx.data_row(ws, 3, [str(i) for i in range(1, len(header) + 1)])
    numeric = _numeric_columns(header)
    fmts = []
    for i, h in enumerate(header):
        h = str(h)
        fmts.append(("0.0000000" if re.search(r"г/с|г/сек", h) else
                     "0.000000" if re.search(r"т/год|т/период|тонн|валов|Итого за год", h, re.I)
                     else "") if numeric[i] else "")

    def put(rnum: int, row: list) -> None:
        vals = [(_xl_number(v) if numeric[i] else v) for i, v in enumerate(list(row)[:len(header)])]
        xlsx.data_row(ws, rnum, vals)
        for i, v in enumerate(vals):
            if fmts[i] and isinstance(v, (int, float)) and not isinstance(v, bool):


                ws.cell(row=rnum, column=i + 1).number_format = \
                    core_num.xlsx_fixed_format(v, fmts[i])

    r = 4


    stub = empty or ("[требуется: данные не заведены]" if draft else "—")
    for row in rows or [[stub] + [""] * (len(header) - 1)]:
        put(r, row)
        r += 1
    for t in totals or []:
        put(r, t)
        r += 1
    for i in range(len(header)):
        ws.column_dimensions[ws.cell(row=2, column=i + 1).column_letter].width = width
    return ws


ORDER_FILENAME = "приказ_об_инвентаризации_выбросов.docx"
DRAFT_PREFIX = "ЧЕРНОВИК_"


def order_filename(draft: bool = False) -> str:
    """Имя файла приказа рядом с отчётом: в черновике — с префиксом ЧЕРНОВИК_
    (в теле приказа тогда пометки «[требуется: …]»)."""
    return (DRAFT_PREFIX if draft else "") + ORDER_FILENAME



GAPS_SHEET = "Чего не хватает"


def is_draft(ctx: ReportContext, draft: bool | None = None) -> bool:
    """Черновик: явный флаг, extra.air_inventory.draft, несовместимые таблицы
    (mass_mismatch) или отсутствие источников. В черновике пометки
    «[требуется: …]» печатаются в теле документа, в чистовике — только gaps()."""
    if draft is not None:
        return bool(draft)
    if cfg(ctx).get("draft") is not None:
        return bool(cfg(ctx).get("draft"))
    return bool(draft_reason(ctx)) or not sources(ctx)


@with_requisite_check
def generate(ctx: ReportContext, out_path: str | Path, draft: bool | None = None) -> Path:
    """Собрать отчёт об инвентаризации: .xlsx (таблицы) + .docx (текст) рядом
    + приказ о проведении инвентаризации (ORDER_FILENAME) в той же папке.

    Возвращает путь к .xlsx (как раньше — GUI и тесты ждут его); .docx лежит
    рядом с тем же именем. Если передан путь .docx — наоборот.
    """
    out_path = Path(out_path)
    drafting = is_draft(ctx, draft)





    as_draft = bool(drafting or draft_reason(ctx))
    if as_draft and not out_path.name.startswith(DRAFT_PREFIX):
        out_path = out_path.with_name(DRAFT_PREFIX + out_path.name)



    gaps_ref = f" — см. лист «{GAPS_SHEET}»" if as_draft else ""
    xlsx_path = out_path.with_suffix(".xlsx")
    docx_path = out_path.with_suffix(".docx")
    org = ctx.organization
    srcs, subs = sources(ctx), air_pollutants(ctx)
    wb = xlsx.new_workbook()


    ws = wb.create_sheet("Титул")
    xlsx.merge(ws, "A1:F1", TITLE.upper(), bold=True, align="center")
    xlsx.merge(ws, "A2:F2", f"({NPA_SHORT}) за {ctx.period.year or '____'} год",
               align="center")
    if note := project_notice(srcs):
        xlsx.merge(ws, "A3:F3", note, bold=True, align="center")
    obj, site_addr, _ = SP.document_site(ctx)
    dev = developer(ctx)
    rq = requisite_view(ctx)
    info = [("Организация", rq["name"] or rq["short_name"]), ("ИНН", rq["inn"]),
            ("ОГРН", rq["ogrn"]), ("ОКВЭД", rq["okved"]), ("ОКПО", rq["okpo"]),
            ("ОКТМО", (obj.oktmo if obj else "") or rq["oktmo"]),
            ("Руководитель", " ".join(x for x in (rq["head_title"], head_fio_line(rq["head_fio"]))
                                      if x)),
            ("Объект НВОС", ", ".join(o.code for o in document_objects(ctx) if o.code) or "—"),
            ("Адрес объекта", "; ".join(a for a in [site_addr] + [
                o.address for o in document_objects(ctx) if o is not obj] if a) or "—"),
            ("Категория объекта", obj.category if obj else ""),
            ("Источников выбросов", str(len(srcs))),


            ("в т.ч. организованных", str(sum(1 for s in srcs if s["org"] is True)))]
    n_untyped = sum(1 for s in srcs if s["org"] is None)
    if n_untyped:
        info.append(("в т.ч. тип не определён", str(n_untyped)))
    info += [
            ("Веществ", str(len(substance_totals(ctx)))),
            ("Разработчик", str(dev.get("short_name") or dev.get("name") or "")),
            ("Дата инвентаризации", str(cfg(ctx).get("date") or
                                        (construction_period(ctx)["start"] + " — до окончания работ"
                                         if is_construction(ctx) and construction_period(ctx)["start"] else "")))]
    for i, (label, value) in enumerate(info, start=4):
        xlsx.cell(ws, f"A{i}", label, bold=True)
        xlsx.merge(ws, f"B{i}:F{i}", value or "—", align="left")
    if as_draft:
        xlsx.merge(ws, f"A{i + 2}:F{i + 2}", "ЧЕРНОВИК — не для утверждения. См. лист «Чего не хватает».",
                   bold=True, align="left")
    xlsx.widths(ws, {"A": 26, "B": 26, "C": 18, "D": 18, "E": 18, "F": 18})


    ws2 = wb.create_sheet("Источники")
    unit = "т/период" if _project_period(ctx) else "т/год"
    xlsx.header_row(ws2, 1, ["№ источника", "Наименование", "Тип",
                             f"Вещества (код, наименование, г/с, {unit})",
                             "Откуда взято"])
    xlsx.widths(ws2, {"A": 14, "B": 38, "C": 18, "D": 56, "E": 26})
    for i, s in enumerate(srcs, start=2):
        subs_text = "; ".join(
            f"{p['code']} {p['name']}"

            f"{' — ' + core_num.plain(p['g_s']) + ' г/с' if p['g_s'] else ''}"
            f"{', ' + core_num.plain(p['t_year']) + ' ' + unit if p['t_year'] else ''}"
            for p in s["pollutants"]) or "нет данных"
        xlsx.data_row(ws2, i, [s["number"] or "—", s["name"] or "—",
                               s["kind"] or "—", subs_text, s["src"] or "—"])


    ws3 = wb.create_sheet("Вещества")
    from ecodoc.core import sanitize_sources as ss
    sub_unit = ("т/период" if is_construction(ctx) and subs and
                all(ss.is_project_mass(p["source"]) for p in subs) else "т/год")
    xlsx.header_row(ws3, 1, ["Код", "Вещество", f"В пределах норматива, {sub_unit}",
                             f"В пределах лимита, {sub_unit}", f"Сверх лимита, {sub_unit}",
                             f"Всего, {sub_unit}", "Источник данных"])
    xlsx.widths(ws3, {"A": 10, "B": 40, "C": 16, "D": 16, "E": 16, "F": 14, "G": 20})
    for i, p in enumerate(subs, start=2):
        xlsx.data_row(ws3, i, [p["code"] or "—", p["name"] or "—", p["norm"],
                               p["limit"], p["over"], p["total"], p["source"] or "—"])



    _sheet(wb, "Перечень ЗВ (табл.1)", "Таблица 1. Полный перечень загрязняющих "
           "веществ, выбрасываемых в атмосферу", t1_header(ctx),
           rows_t1(ctx, draft=drafting), totals_t1(ctx), width=22, draft=drafting)
    _sheet(wb, "Табл.3.1 ИВ", T31_TITLE, source_header(ctx, T31_HEADER), rows_t31(ctx, draft=drafting),
           draft=drafting)
    _sheet(wb, "Табл.3.2 ИЗАВ", T32_TITLE, source_header(ctx, T32_HEADER), rows_t32(ctx, draft=drafting),
           width=14, draft=drafting)


    gou_flag = has_gou(ctx)
    _sheet(wb, "Табл.3.6 ГОУ", T36_TITLE, T36_HEADER, rows_t36(ctx, draft=drafting), width=20,
           draft=drafting,
           empty=("Газоочистные установки (ГОУ) отсутствуют." if gou_flag is False else
                  GOU_NOT_GIVEN[:-1] + gaps_ref + "."
                  if gou_flag and not drafting else ""))


    t37_title = T37_TITLE.replace("т/год", period_unit(ctx))
    mism = mass_mismatch(ctx)
    if mism:
        _sheet(wb, "Табл.3.7 Суммарные", t37_title, T37_HEADER,
               [["Таблица 3.7 не выпущена: " + MISMATCH_NOTE + " ("
                 + ", ".join(m["code"] for m in mism) + ")" + gaps_ref]
                + [""] * (len(T37_HEADER) - 1)], None, width=20, draft=drafting)
    else:
        t37, tot = rows_t37(ctx)
        _sheet(wb, "Табл.3.7 Суммарные", t37_title, T37_HEADER, t37, tot, width=20, draft=drafting)
    _sheet(wb, "Табл.2.1 Измерения", T21_TITLE, T21_HEADER, rows_t21(ctx, draft=drafting),
           width=16, draft=drafting,
           empty=("" if any(s["measured"] for s in srcs) else
                  "Инструментальные измерения показателей выбросов не проводились."))
    if rows_machinery(ctx):
        _sheet(wb, "Табл.2.1 Техника", "Таблица 2.1. " + MACH_TITLE, MACH_HEADER,
               rows_machinery(ctx), width=22, draft=drafting)
    ns = nonstationary_rows(ctx)
    _sheet(wb, "Табл.1.1-1.3 Нестац", T11_TITLE, T11_HEADER, ns["11"], width=22, draft=drafting)
    ws_ns = wb["Табл.1.1-1.3 Нестац"]
    r = ws_ns.max_row + 2
    xlsx.merge(ws_ns, f"A{r}:G{r}", T12_TITLE, bold=True, align="left")
    xlsx.header_row(ws_ns, r + 1, T12_HEADER)
    for i, row in enumerate(ns["12"], start=r + 2):
        xlsx.data_row(ws_ns, i, row)
    r = ws_ns.max_row + 2
    xlsx.merge(ws_ns, f"A{r}:E{r}", T13_TITLE, bold=True, align="left")
    xlsx.header_row(ws_ns, r + 1, T13_HEADER)
    for i, row in enumerate(ns["13"], start=r + 2):
        xlsx.data_row(ws_ns, i, row)

    if as_draft:
        ws4 = wb.create_sheet(GAPS_SHEET)
        xlsx.header_row(ws4, 1, ["Замечание"])
        xlsx.widths(ws4, {"A": 110})
        problems = gaps(ctx) or ["замечаний нет"]
        for i, text in enumerate(problems, start=2):
            xlsx.data_row(ws4, i, [text])

    xlsx.save(wb, xlsx_path)


    from ecodoc.development import air_inventory_docx
    air_inventory_docx.build(ctx, docx_path, draft=drafting)
    air_inventory_docx.build_order(ctx, docx_path.with_name(order_filename(drafting)),
                                   draft=drafting)
    return docx_path if out_path.suffix.lower() == ".docx" else xlsx_path


@with_requisite_check
def generate_all(ctx: ReportContext, out_dir: str | Path, stem: str,
                 draft: bool | None = None) -> dict:
    """Единый статус для таблиц, отчёта, приказа и окна программы."""
    from ecodoc.core import docx_base
    srcs = sources(ctx)
    required = draft_reasons(ctx)
    if not srcs:
        required.append("не найдены источники выбросов")
    elif notice := project_notice(srcs):
        required.append(notice)
    if any(not s["pollutants"] or any(_num(p["t_year"]) is None or _num(p["g_s"]) is None
                                     for p in s["pollutants"]) for s in srcs):
        required.append("не заполнены г/с или масса по источникам выбросов")
    gaps_list, reminders = channels(ctx)

    if gaps_list and not required:
        required.append(f"проверьте исходные данные инвентаризации ({len(gaps_list)})")
    flag = bool(required) or docx_base.draft_flag(ctx, "air_inventory", draft)
    path = generate(ctx, Path(out_dir) / (stem + ".xlsx"), draft=flag)
    flag = path.name.startswith(DRAFT_PREFIX)
    report = path.with_suffix(".docx")
    order = path.with_name(order_filename(flag))
    if flag:
        if not required:
            required = ["выпущен черновиком по запросу"]
        for file in (report, order):
            if not docx_base.stamp_draft(file, required[0]):
                raise OSError(f"Не удалось обозначить черновик в файле {file.name}")
    review = list(dict.fromkeys(required + gaps_list))
    status = "черновик: " + "; ".join(required) if flag else "чистовик"
    return {"path": str(path), "docx": str(report), "order": str(order),
            "draft": flag, "status": status, "draft_reasons": required,
            "approval_ready": not (flag or review), "review_reasons": review,
            "review_status": status if flag or not review else "для сверки — не для утверждения",
            "gaps": gaps_list, "notes": reminders}
