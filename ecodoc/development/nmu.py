"""План мероприятий по снижению выбросов ЗВ в атмосферный воздух в периоды НМУ.

Действующая нормативная база (проверена на август 2026):
  * пп. 2 п. 12 ст. 19 Федерального закона от 04.05.1999 № 96-ФЗ «Об охране
    атмосферного воздуха» — обязанность разработки Плана мероприятий;
  * приказ Минприроды России от 28.11.2025 № 662 «Об утверждении требований
    к содержанию, составу, форме, порядку разработки, согласования
    и утверждения плана мероприятий по снижению выбросов загрязняющих веществ
    в атмосферный воздух в периоды неблагоприятных метеорологических условий»
    (Минюст 28.11.2025 № 84375; действует с 01.03.2026 до 01.03.2032).
    Форма — рекомендуемый образец-приложение к № 662: РОВНО 9 пунктов
    (пп. 1–6 — лицо, объект ОНВОС, вид прогноза; п. 7 — таблица на 6 граф
    со строкой номеров граф «1…6»; п. 8 — результаты расчётов рассеивания
    (приказ № 273, п. 35 Методики № 581); п. 9 — метод контроля (п. 18
    Порядка инвентаризации № 871)). Названия пунктов и заголовки граф
    взяты из образца дословно (константы ниже) — чтобы согласующий орган
    видел знакомую форму;
  * приказ Минприроды России от 26.11.2025 № 651 (Минюст 28.11.2025 № 84372;
    01.03.2026–01.03.2032) — требования к самим мероприятиям:
      - п. 3: мероприятия разрабатываются только для КОНТРОЛИРУЕМЫХ веществ —
        веществ из перечня Расп. Правительства РФ от 20.10.2023 № 2909-р,
        расчётные приземные концентрации которых при увеличении на проценты
        пп. 10/12/13 превысят ПДК в контрольных точках; определяются анализом
        расчётов рассеивания, там же считаются вклады источников (%);
      - п. 4: только на источниках, содержащих контролируемые вещества;
      - п. 5: если источник с непрерывным циклом снизить нельзя — снижение
        обеспечивается на других источниках объекта;
      - пп. 10/12/13: проценты (общий прогноз 20/15; степени НМУ 15/20/40,
        для регулируемых видов деятельности 5/10/20) — это снижение ВКЛАДОВ
        в приземные концентрации контролируемых веществ в контрольной точке,
        а НЕ доля выброса г/с. Поэтому графа 6 «выброс после мероприятия»
        НИКОГДА не вычисляется по этим процентам;
      - п. 8: ответственные — в каждом структурном подразделении;
      - п. 9: перечень запретов при НМУ (в документ — дословно);
  * приказ Минприроды России от 26.11.2025 № 652 — специализированные
    прогнозы НМУ (для объектов I категории, кроме регулируемых видов).

Приказ Минприроды России от 28.11.2019 № 811 УТРАТИЛ СИЛУ с 01.03.2026
(старые «режимы 1/2/3» и «продувка и чистка» — история); ссылаться на него
в новых планах нельзя.

Откуда данные (ничего не выдумываем):
  * пп. 1–5 формы — ctx.organization и ctx.objects (код, категория, адрес);
  * источники и их вещества (г/с) — ctx.extra['emission_sources'];
  * всё, что знает только эколог/технолог, — ctx.extra['nmu']:
      forecast_kind:   «общий» | «специализированный» (п. 6 формы);
      regulated:       True для регулируемых видов деятельности (ТЭК/ЖКХ);
      controlled_substances: [код, …] — контролируемые вещества по расчёту
                       рассеивания (п. 3 № 651). Без них таблица п. 7
                       не строится — печатается «[требуется: …]»;
      control_points:  [{name, code, sources: [{number, contribution_pct}]}]
                       — контрольные точки и вклады источников, % (п. 3);
      measures:        [{mode: 1|2|3, text, source, substance,
                         reduction_pct, after}] — мероприятия технолога;
                       графа 6 берётся ТОЛЬКО из after (г/с после) или
                       reduction_pct (снижение выброса именно этим
                       мероприятием, задано технологом); иначе — пометка;
      dispersion:      текст о выполненных расчётах рассеивания (п. 8 формы);
      control_method:  «инструментальный» | «расчетный» (п. 9 формы);
      responsible:     строка «должность ФИО» или список
                       [{unit, position, name}] по подразделениям (п. 8 № 651);
      no_measures_required: True — по п. 5 требований № 662 (превышений ПДК
                       в периоды НМУ по расчётам нет, мероприятия не нужны).
Если своих мероприятий нет — по каждому источнику с контролируемыми
веществами подставляются типовые формулировки (по виду источника), это явно
помечается, а графа 6 остаётся «[требуется: …]». Всё, что машина взять не
может, помечено «[требуется: …]», и тот же список возвращает gaps(ctx).
Пояснения (требование о снижении вкладов, запреты п. 9 № 651,
ответственные, журнал) печатаются ПОСЛЕ формы как пояснительная записка —
без продолжения нумерации образца.

Региональные варианты (ecodoc.development.nmu_regions, сверены с ПРИНЯТЫМИ
планами из Формы/Разработка/НМУ): регион объекта 77 — Москва (таблица п. 7
на 8 граф как в планах МГТУ им. Н.Э. Баумана — согласованном ДПиООС
24.04.2026 и в пакете «НМУ готовый Баумана СМЭ»; приложения по Порядку
231-ПП — пояснительная записка п. 17, журнал прил. 1, план-график контроля
прил. 3, состав заявления п. 16), 78 — Санкт-Петербург (таблица на 9 граф
с «экологическим эффектом, %» и блок «Должностное лицо, ответственное…»,
как в принятом перечне; согласует Комитет по природопользованию), иначе —
федеральный образец № 662. Ядро (пп. 1–9 формы № 662) одинаково во всех
вариантах.

Пакет на согласование (волна C, зона W4; ИНВ-Ф §4.8, §7 п. 3; В-006 п. 24):
  * cover_letter — сопроводительное письмо в уполномоченный орган по образцу
    МГТУ (Формы/…/Сопроводительное письмо к плану мероприятий СМиЭ.docx):
    «Прошу рассмотреть и согласовать …», таблицы — реквизиты заявителя и
    руководитель, контактное лицо, объект, код и категория, адрес, способ
    уведомления, приложения, подпись; адресат — орган региона
    (nmu_regions: ДПиООС, Комитет СПб), иначе пробел; только данные базы;
  * attorney — шаблон доверенности на представителя (по образцу
    доверенности № 297 МГТУ): реквизиты доверителя и руководителя из базы,
    представитель — extra['nmu']['representative'] или профиль разработчика
    (В-006 п. 23); номер, дата и срок — поля бланка;
  * package — план + письмо (+ доверенность только по
    extra['nmu']['power_of_attorney'] / with_attorney: решение пользователя
    26.11.2026 по В-006 п. 24 «шаблон письма, доверенность — нет»; что
    доверенность не включена и как её включить — ATTORNEY_NOTE в notes
    ответа) с перечнем файлов и тем, что приложить
    (расчёты рассеивания, отчёт по инвентаризации); «не требуется» по
    применимости — штамп и префикс НЕ_ТРЕБУЕТСЯ_ на все файлы пакета.
Реквизиты организации — через страж core/org_guard (чужое / расходится с
выпиской → прочерк, чистовик сохраняется ЧЕРНОВИК_ со штампом); подпись —
должность по данным (org_guard.head_title_for) и «Фамилия И.О.».
Дополнительно из extra['nmu']:
      below_0_1_pdk:   True — приземные концентрации при штатном режиме
                       < 0,1 ПДК на границе СЗЗ/жилой застройки (п. 14/17
                       Порядка 231-ПП — достаточно мероприятий общего
                       характера, пояснительная записка из 3 разделов);
      processes:       характеристика производственных процессов (текст
                       для пояснительной записки, п. 17 Порядка 231-ПП);
      control_schedule:[{source, unit, substance, periodicity, method,
                       norm, org}] — план-график контроля (прил. 3 231-ПП);
      contact:         контактное лицо письма — {name, phone, email} или
                       строка (иначе ответственный за ПЭК extra.pek);
      notify:          способ уведомления о результатах — «email» / «post» /
                       «hand» (галочка в письме); notify_email — адрес;
      representative:  представитель в доверенности — {name, ogrn, inn, kpp,
                       address} или строка (иначе профиль разработчика);
      power_of_attorney: True — доверенность в пакете; attorney_until —
                       срок действия доверенности;
      head_genitive:   ФИО руководителя в родительном падеже для доверенности —
                       когда программа не склоняет его однозначно (-их, фамилия
                       на -а/-я, двойная фамилия, нет отчества): склонение —
                       только по однозначным правилам (Павел — Павла, Пётр —
                       Петра, Лев — Льва; -ых, -ко, -ово — без окончания),
                       «действующего» / «действующей» — по отчеству.
"""
from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from ecodoc.core import approver as _approver
from ecodoc.core.models import Medium, ReportContext
from ecodoc.core.places import JSON_PLACE
from ecodoc.core.site_profile import document_site

TITLE = ("План мероприятий по снижению выбросов загрязняющих веществ "
         "в атмосферный воздух в периоды неблагоприятных метеорологических "
         "условий")

NPA = ("приказ Минприроды России от 26.11.2025 № 651, приказ Минприроды "
       "России от 28.11.2025 № 662; пп. 2 п. 12 ст. 19 Федерального закона "
       "от 04.05.1999 № 96-ФЗ «Об охране атмосферного воздуха»")



P1 = ("1. Наименование юридического лица или фамилия, имя, отчество "
      "(при наличии) индивидуального предпринимателя, осуществляющего "
      "хозяйственную и (или) иную деятельность")
P2 = ("2. Наименование объекта, оказывающего негативное воздействие "
      "на окружающую среду")
P3 = ("3. Сведения о фактическом месте нахождения объекта, оказывающего "
      "негативное воздействие на окружающую среду")
P4 = ("4. Категория объекта, оказывающего негативное воздействие "
      "на окружающую среду")
P5 = "5. Код объекта, оказывающего негативное воздействие на окружающую среду"
P6 = ("6. Вид прогноза неблагоприятных метеорологических условий (далее - "
      "НМУ), по которому работает объект, оказывающий негативное воздействие "
      "на окружающую среду (общий или специализированный)")
P7 = "7. Перечень мероприятий по снижению выбросов в периоды НМУ:"
P8 = ("8. Результаты расчетов рассеивания выбросов, выполненных в соответствии "
      "с методами расчетов рассеивания выбросов вредных (загрязняющих) "
      "веществ в атмосферном воздухе, утвержденных приказом Минприроды "
      "России 6 июня 2017 г. N 273 (далее - расчеты рассеивания), при "
      "проведении мероприятий по снижению выбросов в периоды НМУ, "
      "обосновывающие эффективность мероприятий при НМУ, включенных в план "
      "мероприятий по снижению выбросов загрязняющих веществ в атмосферный "
      "воздух в периоды неблагоприятных метеорологических условий "
      "с приложением документарного подтверждения проведенных расчетов "
      "рассеивания, в соответствии с требованиями пункта 35 Методики "
      "разработки (расчета) и установления нормативов допустимых выбросов "
      "загрязняющих веществ в атмосферный воздух, утвержденной приказом "
      "Минприроды России от 11 августа 2020 г. N 581")
P9 = ("9. Информация о методе контроля (инструментальный или расчетный), "
      "определенном при проведении инвентаризации стационарных источников "
      "и выбросов в соответствии с пунктом 18 Порядка проведения "
      "инвентаризации стационарных источников и выбросов загрязняющих "
      "веществ в атмосферный воздух, корректировки ее данных, "
      "документирования и хранения данных, полученных в результате "
      "проведения таких инвентаризации и корректировки, утвержденного "
      "приказом Минприроды России от 19 ноября 2021 г. N 871")


HEADER = ["N п/п",
          "Номер источника (источников) выбросов загрязняющих веществ "
          "в атмосферный воздух",
          "Наименование мероприятия по уменьшению выбросов загрязняющих "
          "веществ в атмосферный воздух в периоды НМУ (далее - мероприятие)",
          "Наименование загрязняющего вещества",
          "Величины выбросов до мероприятия г/с",
          "Величины выбросов после мероприятия г/с"]


AFTER_REQUIRED = ("[требуется: величина выброса после мероприятия "
                  "по данным технолога]")

CONTROLLED_REQUIRED = ("требуется: перечень контролируемых веществ и вклады "
                       "источников по расчёту рассеивания (пп. 3–5 приказа "
                       "№ 651)")





NMU_DATA = f"данные плана НМУ ({JSON_PLACE})"
NMU_DATA_IN = f"данных плана НМУ ({JSON_PLACE})"




SAMPLE_HINT = ("подсказка: образец плана в папке Формы/Разработка/НМУ не найден — "
               "положите туда официальный образец приказа № 662 или принятый "
               "план (как пакет МГТУ для Москвы, перечень для СПб), сверка "
               "форм будет идти по нему")


def _user_sample_exists() -> bool:
    """Есть ли у пользователя свой образец плана НМУ в папке бланков."""
    try:
        from ecodoc.core.forms_registry import sample_for
        return sample_for("nmu") is not None
    except Exception:
        return False



PROHIBITIONS_651 = (
    "При проведении мероприятий в периоды НМУ на объектах ОНВОС соблюдаются "
    "технологические регламенты работ всех производств, оборудования "
    "и установок, а также запрещаются остановки газопылеулавливающих "
    "сооружений для выполнения профилактических работ, залповые выбросы "
    "вредных веществ в атмосферный воздух (кроме случаев, когда уже "
    "проводятся технологические операции по подготовке к проведению "
    "залповых выбросов), запрещается проведение пусконаладочных работ "
    "и испытаний оборудования (п. 9 требований, утв. приказом Минприроды "
    "России от 26.11.2025 № 651).")



MODES = {
    0: "Мероприятия при поступлении общего прогноза НМУ",
    1: "Мероприятия при НМУ 1 степени",
    2: "Мероприятия при НМУ 2 степени",
    3: "Мероприятия при НМУ 3 степени",
}




TARGETS: dict[int, tuple[int, int]] = {
    0: (20, 15),
    1: (15, 5),
    2: (20, 10),
    3: (40, 20),
}






_TYPICAL: list[tuple[tuple[str, ...], dict[int, str]]] = [
    (("котел", "котель", "печь", "тэц", "теплогенератор", "сушил"), {
        1: "усиление контроля топочного режима и герметичности газоходов",
        2: "перевод котлоагрегатов на резервное газообразное/малосернистое "
           "топливо, снижение нагрузки котлоагрегатов",
        3: "снижение нагрузки котлоагрегатов до технологического минимума, "
           "остановка резервных котлоагрегатов"}),
    (("сварк", "свароч", "резк", "металлообраб"), {
        1: "усиление контроля режимов сварки, работа только на исправном "
           "оборудовании с местной вытяжкой",
        2: "ограничение объёма сварочных и газорезательных работ",
        3: "запрет сварочных и газорезательных работ, кроме аварийных"}),
    (("окрас", "покрас", "лакокрас", "грунтов"), {
        1: "запрет окрасочных работ на открытых площадках",
        2: "ограничение окрасочных работ, перенос на период после отмены НМУ",
        3: "полное прекращение окрасочных работ"}),
    (("пыл", "дроб", "пересып", "сыпуч", "щебен", "цемент", "бетон",
      "грунт", "склад"), {
        1: "интенсификация орошения (гидрообеспыливания) мест пересыпки "
           "и открытых складов пылящих материалов",
        2: "ограничение погрузочно-разгрузочных работ с пылящими материалами",
        3: "прекращение погрузочно-разгрузочных работ с пылящими материалами"}),
    (("транспорт", "автотранспорт", "стоянк", "двигател", "техник",
      "дорог", "дэс", "дизель"), {
        1: "запрет работы двигателей автотранспорта и спецтехники "
           "на холостом ходу",
        2: "ограничение движения и работы автотранспорта и спецтехники "
           "на территории объекта",
        3: "остановка работы техники, не занятой в непрерывном цикле"}),
]

_TYPICAL_DEFAULT = {
    1: "усиление контроля за соблюдением технологического регламента "
       "и эффективностью газоочистного оборудования, запрет пусконаладочных "
       "работ и работ с залповыми выбросами",
    2: "снижение производительности источника с соответствующим уменьшением "
       "выброса загрязняющих веществ",
    3: "частичная остановка источника (производства, не имеющего "
       "непрерывного цикла), снижение нагрузки до технологического минимума",
}




def _dec(value) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace(",", "."))
    except Exception:
        return None


def _fmt(value: Decimal | None) -> str:
    """Число как в принятых планах: запятая и 7 знаков («0,0640000»), ноль — «0»
    (core/docx_base.num, Ф1)."""
    from ecodoc.core import docx_base
    return docx_base.num(value, 7, fixed=True, empty="—", zero="0")


def _after(before: Decimal | None, pct: Decimal | None) -> Decimal | None:
    """Выброс после мероприятия по заданному ТЕХНОЛОГОМ проценту снижения
    выброса этим мероприятием (не по процентам приказа № 651)."""
    if before is None or pct is None:
        return None
    return before * (Decimal(100) - pct) / Decimal(100)


def _dot(text: str) -> str:
    """Точка в конце, если её ещё нет (чтобы не было «Иванов И.И..»)."""
    text = text.rstrip()
    return text if text.endswith(".") else text + "."




def _cfg(ctx: ReportContext) -> dict:
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    cfg = extra.get("nmu")
    return cfg if isinstance(cfg, dict) else {}


def sources(ctx: ReportContext) -> list[dict]:
    """Источники выбросов — та же выборка, что в инвентаризации (№ 871)."""
    from ecodoc.development.air_inventory import sources as air_sources
    return air_sources(ctx)


def substances(ctx: ReportContext) -> list[dict]:
    """Сводный перечень веществ: {code, name, g_s, t_year}.

    Суммы г/с и т/год — по источникам из extra['emission_sources'];
    валовые т/год дополняются из ctx.pollutants (medium=air), если по
    источникам масса не набралась. Вещества, известные только из
    ctx.pollutants, тоже попадают в перечень (без г/с).

    ПЛ-29 (P4-38, волна ЗП-1): строка — одна на НОРМАЛИЗОВАННЫЙ код
    (sanitize.norm_code: «301» ≡ «0301»), код в строке — нормализованный.
    Раньше ключом был код как записан, и вещество, записанное во вкладке
    ВЫБРОСЫ дважды («0301» и «301»), давало две строки (6 веществ и 6,395 т
    против 5 и 5,195 т в инвентаризации). Вторая запись вкладки массу не
    затирает и не добавляет: т/год из вкладки берётся, только если по
    источникам и прежним записям строка ещё пуста.
    """
    from ecodoc.core import sanitize

    agg: dict[str, dict] = {}

    def slot(code: str, name: str) -> dict:
        norm = sanitize.norm_code(code)
        key = norm or code or name.lower()
        return agg.setdefault(key, {"code": norm or code, "name": name,
                                    "g_s": None, "t_year": None})

    for s in sources(ctx):
        for p in s["pollutants"]:
            code = str(p.get("code") or "").strip()
            name = str(p.get("name") or "").strip()
            if not (code or name):
                continue
            r = slot(code, name)
            r["name"] = r["name"] or name
            for src_key, dst_key in (("g_s", "g_s"), ("t_year", "t_year")):
                d = _dec(p.get(src_key))
                if d is not None:
                    r[dst_key] = (r[dst_key] or Decimal(0)) + d

    for p in ctx.pollutants:
        if p.medium != Medium.AIR:
            continue
        total = ((_dec(p.mass_norm) or Decimal(0))
                 + (_dec(p.mass_limit) or Decimal(0))
                 + (_dec(p.mass_over) or Decimal(0)))
        r = slot(str(p.code or "").strip(), str(p.name or "").strip())
        r["name"] = r["name"] or p.name
        if r["t_year"] is None and total:
            r["t_year"] = total
    return list(agg.values())


def _subst_key(value) -> str:
    """Ключ сравнения вещества: код — нормализованный (sanitize.norm_code:
    «301» ≡ «0301»), иначе строка в нижнем регистре (название)."""
    from ecodoc.core import sanitize
    s = str(value or "").strip()
    return sanitize.norm_code(s) or s.lower()


def controlled_substances(ctx: ReportContext) -> set[str]:
    """Коды контролируемых веществ (п. 3 № 651) из extra['nmu'].

    Принимаем список кодов/названий или список словарей {code, name};
    сравнение — по коду либо по названию в нижнем регистре.

    Ревью ПЛ-29 (волна ЗП-1): код — нормализованный (sanitize.norm_code),
    как у источников air_inventory.sources(): раньше «301» в перечне не
    совпадал с «0301» источника, таблица п. 7 выходила пустой с причиной
    «ни у одного источника нет контролируемых веществ». В базе перечень
    остаётся как записан — нормализуется только ключ сравнения.
    """
    out: set[str] = set()
    for item in _cfg(ctx).get("controlled_substances", []) or []:
        if isinstance(item, dict):
            for key in ("code", "name"):
                v = _subst_key(item.get(key))
                if v:
                    out.add(v)
        else:
            v = _subst_key(item)
            if v:
                out.add(v)
    return out


def _is_controlled(p: dict, controlled: set[str]) -> bool:
    code = _subst_key(p.get("code"))
    name = str(p.get("name") or "").strip().lower()
    return bool((code and code in controlled) or (name and name in controlled))


def controlled_sources(ctx: ReportContext) -> list[dict]:
    """Источники, в выбросах которых есть контролируемые вещества (п. 4 № 651);
    у каждого оставлены только контролируемые вещества."""
    controlled = controlled_substances(ctx)
    if not controlled:
        return []
    out = []
    for s in sources(ctx):
        polls = [p for p in s["pollutants"] if _is_controlled(p, controlled)]
        if polls:
            out.append({**s, "pollutants": polls})
    return out


def control_points(ctx: ReportContext) -> list[dict]:
    """Контрольные точки и вклады источников (п. 3 № 651):
    [{name, code, sources: [{number, contribution_pct}]}].

    Код вещества точки — в том же виде, что в таблице п. 7 (sanitize.norm_code:
    «301» → «0301»); запись в базе не меняется — отдаётся копия."""
    from ecodoc.core import sanitize
    out = []
    for cp in _cfg(ctx).get("control_points", []) or []:
        if isinstance(cp, dict):
            norm = sanitize.norm_code(cp.get("code"))
            out.append({**cp, "code": norm} if norm and norm != cp.get("code")
                       else cp)
    return out


def forecast_kind(ctx: ReportContext) -> str:
    """Вид прогноза НМУ (п. 6 формы): из extra['nmu'] или по категории.

    Объекты I категории (кроме регулируемых видов деятельности) обязаны
    получать специализированный прогноз (приказ № 652); II–III категории
    работают по общему прогнозу. Пустая строка — вид не определить.
    """
    kind = str(_cfg(ctx).get("forecast_kind") or "").strip().lower()
    if kind in ("общий", "специализированный"):
        return kind
    cats = {str(o.category or "").strip().upper() for o in ctx.objects}
    if "I" in cats and not _cfg(ctx).get("regulated"):
        return "специализированный"
    if cats & {"II", "III"}:
        return "общий"
    return ""


def plan_modes(ctx: ReportContext) -> list[int]:
    """Какие таблицы мероприятий входят в План: [0] — общий прогноз,
    [1, 2, 3] — специализированный (и по умолчанию, пока вид не указан:
    полный вариант, чтобы ничего не потерять)."""
    return [0] if forecast_kind(ctx) == "общий" else [1, 2, 3]


def target_pct(ctx: ReportContext, mode: int) -> int:
    """Требуемое снижение вкладов в приземные концентрации в контрольной
    точке по приказу № 651 для степени/вида прогноза, %."""
    other, regulated = TARGETS[mode]
    return regulated if _cfg(ctx).get("regulated") else other


def _typical_text(source_name: str, mode: int) -> str:
    low = (source_name or "").lower()
    step = 1 if mode == 0 else mode
    for keys, texts in _TYPICAL:
        if any(k in low for k in keys):
            return texts[step]
    return _TYPICAL_DEFAULT[step]


def user_measures(ctx: ReportContext, mode: int) -> list[dict]:
    """Мероприятия, заданные пользователем для степени (mode 0 → берём 1)."""
    step = 1 if mode == 0 else mode
    out = []
    for m in _cfg(ctx).get("measures", []) or []:
        if isinstance(m, dict) and int(m.get("mode", 0) or 0) == step:
            out.append(m)
    return out


def _after_cell(before: Decimal | None, m: dict | None) -> str:
    """Графа 6: только из данных технолога по мероприятию — явная величина
    after (г/с) либо reduction_pct; нормативный процент № 651 не применяется."""
    if m:
        after = _dec(m.get("after"))
        if after is not None:
            return _fmt(after)
        pct = _dec(m.get("reduction_pct"))
        if pct is not None and before is not None:
            return _fmt(_after(before, pct))
    return AFTER_REQUIRED


def measure_rows(ctx: ReportContext, mode: int) -> tuple[list[list[str]], bool]:
    """Строки таблицы п. 7 (графы образца № 662) для одной степени.

    Только контролируемые вещества и источники с ними (пп. 3–4 № 651).
    Возвращает (строки, типовые_ли): графы — N п/п, номер источника,
    мероприятие, вещество, выброс до г/с, выброс после г/с.
    Пустой список при отсутствии перечня контролируемых веществ.
    """
    srcs = controlled_sources(ctx)
    own = user_measures(ctx, mode)
    rows: list[list[str]] = []
    if not srcs:




        for n, m in enumerate(own, 1):
            rows.append([str(n),
                         str(m.get("source") or "") or "по объекту в целом",
                         str(m.get("text") or ""),
                         str(m.get("substance") or "") or
                         "[требуется: контролируемое вещество]",
                         "—", _after_cell(None, m)])
        return rows, False
    by_number = {s["number"]: s for s in srcs if s["number"]}

    def label(p: dict) -> str:
        return f"{p.get('code', '')} {p.get('name', '')}".strip() or "—"

    if own:
        n = 0
        for m in own:
            text = str(m.get("text") or "")
            want = _subst_key(m.get("substance"))
            src = by_number.get(str(m.get("source") or "").strip())
            if src:
                polls = [p for p in src["pollutants"]
                         if not want or _is_controlled(p, {want})]
                for p in polls:
                    n += 1
                    before = _dec(p.get("g_s"))
                    rows.append([str(n), src["number"], text, label(p),
                                 _fmt(before), _after_cell(before, m)])
            else:



                n += 1
                total = None
                for s in srcs:
                    for p in s["pollutants"]:
                        if want and not _is_controlled(p, {want}):
                            continue
                        d = _dec(p.get("g_s"))
                        if d is not None:
                            total = (total or Decimal(0)) + d
                rows.append([str(n),
                             str(m.get("source") or "") or "по объекту в целом",
                             text,
                             str(m.get("substance") or "") or
                             "контролируемые вещества",
                             _fmt(total), _after_cell(total, m)])
        return rows, False

    n = 0
    for s in srcs:
        for p in s["pollutants"]:
            n += 1
            before = _dec(p.get("g_s"))
            rows.append([str(n), s["number"] or "—",
                         _typical_text(s["name"], mode), label(p),
                         _fmt(before), AFTER_REQUIRED])
    return rows, True


def units_by_source(ctx: ReportContext) -> dict[str, str]:
    """Номер источника → «цех. участок» (графа «Структурное подразделение
    (цех)» региональных таблиц). Берём workshop/site инвентаризации;
    если их нет — пусто (дальше печатается пометка, название источника
    цехом не подменяем: в принятых планах это именно подразделение)."""
    out: dict[str, str] = {}
    for s in sources(ctx):
        parts = [str(s.get("workshop") or "").strip(),
                 str(s.get("site") or "").strip()]
        out[s["number"]] = ". ".join(p for p in parts if p)
    return out


def regional_rows(ctx: ReportContext, prof: dict) -> list[list[str]]:
    """Строки таблицы п. 7 в региональной форме (Москва — 8 граф, СПб — 9):
    одна таблица на все степени, степень — отдельной графой (так в обоих
    принятых планах). Основа — measure_rows() по образцу № 662, графы
    «степень», «цех» и «эффект, %» добавляются, ничего не пересчитывая.
    """
    from ecodoc.development.nmu_regions import (UNIT_REQUIRED, effect_pct)
    units = units_by_source(ctx)
    rows: list[list[str]] = []
    n = 0
    for mode in plan_modes(ctx):
        base, _ = measure_rows(ctx, mode)
        degree = (prof["degree_general"] if mode == 0
                  else prof["degree_fmt"].format(n=mode))
        for r in base:
            n += 1
            unit = units.get(r[1], "") or UNIT_REQUIRED
            row = [str(n), degree, unit, r[1], r[2], r[3], r[4], r[5]]
            if prof["effect_col"]:
                row.append(effect_pct(r[4], r[5]) if r[5] != AFTER_REQUIRED
                           else effect_pct("x", "x"))
            rows.append(row)
    return rows


def control_schedule(ctx: ReportContext) -> list[dict]:
    """План-график контроля в периоды НМУ (прил. 3 к 231-ПП) — только
    из extra['nmu']['control_schedule']; периодичность и методику
    машина не знает."""
    return [r for r in (_cfg(ctx).get("control_schedule") or [])
            if isinstance(r, dict)]


def responsible_list(ctx: ReportContext) -> list[dict]:
    """Ответственные по подразделениям (п. 8 № 651): [{unit, position, name}].

    Принимаем строку («должность ФИО» — одно лицо по объекту) или список
    словарей; если ничего нет — руководитель из карточки организации.
    """
    raw = _cfg(ctx).get("responsible")
    out: list[dict] = []
    if isinstance(raw, (list, tuple)):
        for r in raw:
            if isinstance(r, dict):
                out.append({"unit": str(r.get("unit") or "").strip(),
                            "position": str(r.get("position") or "").strip(),
                            "name": str(r.get("name") or "").strip()})
            elif str(r or "").strip():
                out.append({"unit": "", "position": "", "name": str(r).strip()})
    elif str(raw or "").strip():
        out.append({"unit": "", "position": "", "name": str(raw).strip()})
    if not out:


        signer = _signer(ctx)
        if signer["full"]:
            out.append({"unit": "", "position": signer["title"] or "Руководитель",
                        "name": signer["full"]})
    return [r for r in out if r["name"] or r["position"]]


def _view(ctx: ReportContext) -> dict:
    """Реквизиты организации для печати (страж core/org_guard, общий с
    заявкой НВОС — nvos_application._org_view): чужое / расходится / заглушка
    → пусто; blockers — причины ЧЕРНОВИК_."""
    from ecodoc.development.nvos_application import _org_view
    return _org_view(ctx)


def _signer(ctx: ReportContext, view: dict | None = None) -> dict:
    """Подписант: {title, full, short, genitive, raw} (nvos_application._signer:
    должность — org_guard.head_title_for, ФИО — как в карточке, родительный
    падеж договора → «Фамилия И.О.»)."""
    from ecodoc.development.nvos_application import _signer as signer_of
    return signer_of(ctx, view if view is not None else _view(ctx))


def _approval_fio(ctx: ReportContext, signer: dict) -> tuple[str, str]:
    fio, gap = _approver.head_fio(ctx, "в грифе плана НМУ", fio=signer["raw"])
    if not _approver.is_set(ctx) and not gap:
        fio = signer["short"] if fio else ""
    return fio, gap


def _requisite_line(p: dict) -> str:
    """Строка о записи стража реквизитов: «требуется: реквизиты организации —
    КПП 780101001: сомнение, не сверен …»."""
    head = (f"{p.get('label', '')} {p.get('value', '')}".strip() if p.get("severity") != "пусто"
            else p.get("label", ""))
    return f"требуется: реквизиты организации — {head}: {p.get('severity')}, {p.get('reason')}"


def requisite_gaps(ctx: ReportContext, view: dict | None = None, *, plan=False) -> list[str]:
    """Пробелы реквизитов организации (страж org_guard) и подписанта.
    «Не сверено» в режиме по умолчанию (запись не блокирует чистовик —
    org_guard.is_reminder — одно правило с заявкой НВОС и письмом ТУ) — не
    пробел, а напоминание: requisite_notes / notes(); в режиме
    org_guard.unverified_mode = draft запись блокирующая и остаётся здесь."""
    from ecodoc.core.org_guard import is_reminder
    view = _view(ctx) if view is None else view
    out = []
    for p in view.get("problems") or []:
        if is_reminder(p):
            continue
        out.append(_requisite_line(p))
    signer = _signer(ctx, view)
    if plan:
        _, case_gap = _approval_fio(ctx, signer)
        if case_gap:
            out.append(case_gap)
    elif signer["genitive"]:
        out.append(f"требуется: ФИО руководителя в карточке в родительном падеже («{signer['raw']}») — "
                   f"в документе «{signer['short']}»; исправьте карточку организации")
    return out


def requisite_notes(ctx: ReportContext, view: dict | None = None) -> list[str]:
    """Напоминания о реквизитах организации, которые чистовик не блокируют:
    «не сверено» с документами площадки в режиме по умолчанию
    (org_guard.is_reminder) — те же слова, что были строкой
    requisite_gaps."""
    from ecodoc.core.org_guard import is_reminder
    view = _view(ctx) if view is None else view
    out: list[str] = []
    for p in view.get("problems") or []:
        line = _requisite_line(p)
        if is_reminder(p) and line not in out:
            out.append(line)
    return out


def notes(ctx: ReportContext) -> list[str]:
    """Напоминания к плану НМУ (и письму, доверенности пакета), не делающие
    документ черновиком: реквизиты «не сверено» с документами площадки в
    режиме по умолчанию (requisite_notes). В режиме unverified = draft они
    блокирующие и идут в gaps(). Пусто — напоминать не о чем."""
    return requisite_notes(ctx)


def _field_gap(view: dict, field: str, fallback: str) -> str:
    """Строка requisite_gaps по полю реквизитов — пара пометке письма /
    доверенности (как у заявки НВОС: пометка без пробела не остаётся, ревью
    W4, замечание 1); поле, о котором страж молчит, — fallback. Запись-
    напоминание («не сверено», не блокирует) — только если других записей о
    поле нет."""
    from ecodoc.core.org_guard import is_reminder
    found = [p for p in view.get("problems") or [] if p.get("field") == field]
    for p in sorted(found, key=is_reminder):
        return _requisite_line(p)
    return fallback




def gaps(ctx: ReportContext, *, view=None) -> list[str]:
    """Список того, что машина взять не может, — он же печатается в Плане."""
    out: list[str] = []
    org = ctx.organization
    cfg = _cfg(ctx)
    if not (org.name or org.short_name):
        out.append("требуется: наименование юридического лица / ИП (п. 1 Плана)")
    out += [g for g in requisite_gaps(ctx, view, plan=True) if "наименование" not in g or (org.name or org.short_name)]
    out += _approver.approver_gaps(ctx)
    out.extend(document_site(ctx)[2])
    if not ctx.objects:
        out.append("требуется: объект ОНВОС — наименование, адрес, категория, "
                   "код (пп. 2–5 Плана); заведите объект на вкладке ОБЪЕКТ")
    else:
        from ecodoc.core.applicability import report_objects
        for o in report_objects(ctx):
            label = o.code or o.name or "объект"
            if not o.address:
                out.append(f"требуется: адрес (место нахождения) объекта {label} "
                           "(п. 3 Плана)")
            if not o.category:
                out.append(f"требуется: категория объекта {label} (п. 4 Плана)")
            if not o.code:
                out.append(f"требуется: код объекта ОНВОС «{o.name or '—'}» "
                           "(п. 5 Плана)")
    if not forecast_kind(ctx):
        out.append("требуется: вид прогноза НМУ — общий или специализированный "
                   f"(п. 6 Плана) — впишите в {NMU_DATA}")


    if not _user_sample_exists():
        out.append(SAMPLE_HINT)
    if cfg.get("no_measures_required"):
        out.append("требуется: подтверждающие материалы об отсутствии "
                   "превышений ПДК в периоды НМУ (п. 5 требований № 662)")
        return out
    srcs = sources(ctx)
    if not srcs:
        out.append("требуется: источники выбросов — загрузите отчёт об "
                   "инвентаризации (приказ № 871), раздел ООС или проект НДВ "
                   "(вкладка ЗАГРУЗКА, категория «воздух»)")
    if not controlled_substances(ctx):
        out.append(CONTROLLED_REQUIRED)
    elif not controlled_sources(ctx):
        out.append("требуется: ни у одного источника нет контролируемых "
                   f"веществ из перечня в {NMU_DATA_IN} — "
                   "сверьте коды с инвентаризацией (п. 4 приказа № 651)")
    if controlled_substances(ctx) and not control_points(ctx):
        out.append("требуется: контрольные точки и вклады источников в "
                   "приземные концентрации, % (п. 3 приказа № 651) — "
                   f"впишите в {NMU_DATA}")
    for s in controlled_sources(ctx):
        if not s["number"]:
            out.append(f"требуется: номер источника «{s['name'] or '—'}» "
                       "(графа 2 перечня мероприятий)")
        for p in s["pollutants"]:
            if _dec(p.get("g_s")) is None:
                out.append("требуется: выброс г/с вещества "
                           f"«{p.get('name') or p.get('code') or '—'}» "
                           f"источника №{s['number'] or '—'} (графа 5)")
    for mode in plan_modes(ctx):
        own = user_measures(ctx, mode)
        if not own:
            out.append(f"требуется: проверка технологом типовых мероприятий — "
                       f"«{MODES[mode]}» (подставлены по виду источников)")
        rows, _ = measure_rows(ctx, mode)
        if any(r[5] == AFTER_REQUIRED for r in rows):
            out.append("требуется: величина выброса после мероприятия по данным "
                       f"технолога — «{MODES[mode]}» (графа 6): впишите у мероприятия "
                       f"величину «после» или процент снижения в {NMU_DATA}")
    if not cfg.get("dispersion"):
        out.append("требуется: результаты расчётов рассеивания (приказ МПР "
                   "от 06.06.2017 № 273, п. 35 Методики № 581), "
                   "обосновывающие эффективность мероприятий (п. 8 Плана)")
    if str(cfg.get("control_method") or "").strip().lower() not in (
            "инструментальный", "расчетный", "расчётный"):
        out.append("требуется: метод контроля — инструментальный или расчётный, "
                   "по п. 18 Порядка инвентаризации № 871 (п. 9 Плана)")
    if not responsible_list(ctx):
        out.append("требуется: ответственные за проведение мероприятий "
                   "по структурным подразделениям (должность, ФИО; "
                   "п. 8 приказа № 651)")
    out += regional_gaps(ctx)
    return out


def regional_gaps(ctx: ReportContext) -> list[str]:
    """Чего не хватает именно для региональной формы (Москва/СПб)."""
    from ecodoc.development import nmu_regions as R
    prof = R.profile(ctx)
    out: list[str] = []
    if not prof or _cfg(ctx).get("no_measures_required"):
        return out
    units = units_by_source(ctx)
    missing = sorted({s["number"] or "—" for s in controlled_sources(ctx)
                      if not units.get(s["number"])})
    if missing:
        out.append("требуется: структурное подразделение (цех) для "
                   f"источников {', '.join(missing)} (графа 3 формы "
                   f"{prof['name']}; цех / участок источника — в инвентаризации)")
    if prof["effect_col"] and any(
            r[-1] == R.EFFECT_REQUIRED for r in regional_rows(ctx, prof)):
        out.append("требуется: достигаемый экологический эффект, % "
                   "(графа 9 перечня СПб) — считается из величины после "
                   "мероприятия: впишите у мероприятия величину «после» или "
                   f"процент снижения в {NMU_DATA}")
    if prof["key"] == "msk":
        cfg = _cfg(ctx)
        if "below_0_1_pdk" not in cfg:
            out.append("требуется: признак «приземные концентрации при "
                       "штатном режиме < 0,1 ПДК на границе СЗЗ/жилой "
                       "застройки» (п. 14/17 Порядка 231-ПП) — отметьте "
                       f"в {NMU_DATA_IN}")
        if not cfg.get("processes"):
            out.append("требуется: характеристика производственных "
                       "процессов для пояснительной записки (п. 17 "
                       f"Порядка 231-ПП) — впишите в {NMU_DATA}")
        if not control_schedule(ctx):
            out.append("требуется: план-график контроля выбросов в периоды "
                       "НМУ — периодичность, методика, организация "
                       "(приложение 3 к Порядку 231-ПП) — впишите в "
                       + NMU_DATA)
    return out




def generate(ctx: ReportContext, out_path: str | Path,
             draft: bool | None = None) -> Path:
    """Собрать План мероприятий НМУ (.docx) по форме приказа № 662 на А4.

    draft=None → extra['nmu']['draft'] (по умолчанию False — чистовик):
    пометки «[требуется: …]» и служебный список «Чего не хватает» печатаются
    только в черновике; в чистовике на их месте прочерк, а тот же перечень
    пропусков возвращает gaps(ctx) (Ф1; раньше план печатал 9–10 пометок без
    всякого флага)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Pt

    from ecodoc.core import docx_base
    from ecodoc.development import nmu_regions as R

    cfg = _cfg(ctx)
    kind = forecast_kind(ctx)
    modes = plan_modes(ctx)
    view = _view(ctx)
    problems = gaps(ctx, view=view)
    prof = R.profile(ctx)
    draft = docx_base.draft_flag(ctx, "nmu", draft)
    signer = _signer(ctx, view)
    approval_fio, _ = _approval_fio(ctx, signer)



    doc = docx_base.new_document(margins=(2, 1.5, 2, 2) if prof else (3, 1.5, 2, 2),
                                 landscape=bool(prof))




    authority = (prof["authority"] if prof else
                 "[требуется: уполномоченный орган субъекта РФ — "
                 "региональный экологический надзор]")
    grif = doc.add_table(rows=1, cols=2)
    ap = _approver.approver(ctx)
    if ap is not None:




        pos = ap["lines"] or (["[требуется: должность подписанта]"] if draft
                              else ["______________________________"])
        grif.rows[0].cells[0].text = (
            "УТВЕРЖДЕНО\n" + "\n".join(pos) + "\n"
            + (f"{ap['basis_line']}\n" if ap["basis_line"] else "")
            + f"____________ {approval_fio or '[ФИО]'}\n"
            "«___» __________ 20__ г.\nМесто для печати")
    else:
        grif.rows[0].cells[0].text = ("УТВЕРЖДЕНО\n"
                                      f"{signer['title'] or 'Руководитель'}\n"
                                      f"____________ {approval_fio or '[ФИО]'}\n"
                                      "«___» __________ 20__ г.\nМесто для печати")
    grif.rows[0].cells[1].text = (f"СОГЛАСОВАНО\n{authority}\n"
                                  "____________ /______________/\n"
                                  "«___» ______ 20__ г.\n"
                                  "Место для печати")

    doc.add_paragraph()
    h = doc.add_paragraph()
    h.alignment = AL.CENTER
    run = h.add_run(TITLE)
    run.bold = True
    run.font.size = Pt(14)
    base = doc.add_paragraph()
    base.alignment = AL.CENTER
    base.add_run(f"Разработан в соответствии с: {NPA}.").italic = True


    obj, address, _ = document_site(ctx)
    doc.add_paragraph(_dot(
        f"{P1}: {view['name'] or view['short_name'] or '[требуется: наименование]'}"
        + (f", ИНН {view['inn']}" if view["inn"] else "")
        + (f", ОГРН {view['ogrn']}" if view["ogrn"] else "")))
    doc.add_paragraph(_dot(
        f"{P2}: {obj.name if obj and obj.name else '[требуется]'}"))
    doc.add_paragraph(_dot(
        f"{P3}: {address or '[требуется: адрес]'}"))
    doc.add_paragraph(_dot(
        f"{P4}: {obj.category if obj and obj.category else '[требуется]'}"))
    doc.add_paragraph(_dot(
        f"{P5}: {obj.code if obj and obj.code else '[требуется: код ОНВОС]'}"))


    kind_text = kind or "[требуется: общий или специализированный]"
    if kind == "специализированный":
        kind_text += " (степени НМУ: 1, 2, 3)"
    doc.add_paragraph(_dot(f"{P6}: {kind_text}"))


    doc.add_paragraph()
    doc.add_paragraph().add_run(P7).bold = True
    if cfg.get("no_measures_required"):
        doc.add_paragraph(
            "По результатам инвентаризации стационарных источников и выбросов "
            "и расчётов рассеивания в выбросах объекта ОНВОС отсутствуют "
            "загрязняющие вещества, концентрация которых в периоды НМУ будет "
            "превышать предельно допустимые концентрации. Разработка "
            "мероприятий по снижению выбросов в периоды НМУ не требуется "
            "(п. 5 требований, утв. приказом № 662). "
            "[требуется: подтверждающие материалы об отсутствии превышений "
            "ПДК в периоды НМУ (п. 5 требований № 662)]")
    elif prof:






        if not controlled_sources(ctx):
            doc.add_paragraph(f"[{CONTROLLED_REQUIRED}]")
        _table(doc, prof["header"], regional_rows(ctx, prof), numbered=True,
               small=True, empty=empty_reason(ctx))



        for mode in [m for m in modes if draft and not user_measures(ctx, m)]:
            doc.add_paragraph(
                "Мероприятия подставлены по виду источников — "
                f"[требуется: проверка технологом типовых мероприятий — "
                f"«{MODES[mode]}» (подставлены по виду источников)]")
    elif not controlled_sources(ctx):



        doc.add_paragraph(f"[{CONTROLLED_REQUIRED}]")
        for mode in modes:
            rows, _ = measure_rows(ctx, mode)
            if not rows and mode != modes[0]:
                continue
            if len(modes) > 1 and rows:
                doc.add_paragraph().add_run(f"{MODES[mode]}:").bold = True
            _table(doc, HEADER, rows, numbered=True, empty=empty_reason(ctx))
    else:
        for mode in modes:
            if len(modes) > 1:


                doc.add_paragraph().add_run(f"{MODES[mode]}:").bold = True
            rows, typical = measure_rows(ctx, mode)
            _table(doc, HEADER, rows, numbered=True, empty=empty_reason(ctx))
            if typical and rows and draft:
                doc.add_paragraph(
                    "Мероприятия подставлены по виду источников — "
                    f"[требуется: проверка технологом типовых мероприятий — "
                    f"«{MODES[mode]}» (подставлены по виду источников)]")


    doc.add_paragraph()
    doc.add_paragraph().add_run(P8 + ":").bold = True
    if cfg.get("dispersion"):
        doc.add_paragraph(str(cfg["dispersion"]))
    else:
        doc.add_paragraph(
            "[требуется: результаты расчётов рассеивания (приказ МПР "
            "от 06.06.2017 № 273, п. 35 Методики № 581), обосновывающие "
            "эффективность мероприятий (п. 8 Плана)]")
    cps = control_points(ctx)
    if cps:
        doc.add_paragraph("Контрольные точки и вклады источников в приземные "
                          "концентрации контролируемых веществ (п. 3 "
                          "требований № 651):")
        cp_rows = []
        for cp in cps:
            srcs_txt = "; ".join(
                f"№{s.get('number', '—')} — {s.get('contribution_pct', '—')} %"
                for s in (cp.get("sources") or []) if isinstance(s, dict))
            cp_rows.append([str(cp.get("name") or "—"),
                            str(cp.get("code") or "—"),
                            srcs_txt or "—"])
        _table(doc, ["Контрольная точка", "Контролируемое вещество",
                     "Вклады источников, % от суммарной концентрации"], cp_rows)


    doc.add_paragraph()
    doc.add_paragraph().add_run(P9 + ":").bold = True
    method = str(cfg.get("control_method") or "").strip()
    doc.add_paragraph(_dot(
        method if method else
        "[требуется: метод контроля — инструментальный или расчётный, "
        "по п. 18 Порядка инвентаризации № 871 (п. 9 Плана)]"))




    if prof and prof["key"] == "spb":
        doc.add_paragraph()
        resp_spb = responsible_list(ctx)
        t = doc.add_table(rows=max(1, len(resp_spb)), cols=2)
        t.rows[0].cells[0].text = R.SPB_RESPONSIBLE_LABEL
        for i in range(max(1, len(resp_spb))):
            who = (f"{resp_spb[i]['name']} ______________\nФИО, подпись"
                   if resp_spb else
                   "[требуется: ФИО ответственного] ______________\n"
                   "ФИО, подпись")
            t.rows[i].cells[1].text = who


    doc.add_page_break()
    if prof:
        _regional_note(doc, ctx, prof)
    doc.add_paragraph().add_run(
        "Пояснительная записка к Плану (приложение, в форму образца "
        "приказа № 662 не входит)").bold = True
    if not cfg.get("no_measures_required"):
        doc.add_paragraph().add_run("Требования к мероприятиям").bold = True
        if len(modes) == 1:
            doc.add_paragraph(
                "Мероприятия при поступлении общего прогноза НМУ должны "
                "обеспечивать снижение вкладов в приземные концентрации "
                "контролируемых веществ, создаваемых выбросами источников "
                "объекта ОНВОС, для рассматриваемой контрольной точки не менее "
                f"чем на {target_pct(ctx, 0)} % (п. 10 требований, утв. "
                "приказом Минприроды России от 26.11.2025 № 651).")
        else:
            p_ref = "13" if cfg.get("regulated") else "12"
            doc.add_paragraph(
                "Мероприятия при поступлении специализированного прогноза НМУ "
                "должны обеспечивать снижение вкладов в приземные концентрации "
                "контролируемых веществ, создаваемых выбросами источников "
                "объекта ОНВОС, для рассматриваемой контрольной точки не менее "
                f"чем: на {target_pct(ctx, 1)} % при НМУ 1 степени, "
                f"на {target_pct(ctx, 2)} % при НМУ 2 степени, "
                f"на {target_pct(ctx, 3)} % при НМУ 3 степени "
                f"(п. {p_ref} требований, утв. приказом Минприроды России "
                "от 26.11.2025 № 651).")
        doc.add_paragraph(
            "Достаточность снижения вкладов подтверждается расчётами "
            "рассеивания (п. 8 Плана); величины выбросов после мероприятий "
            "(графа 6 п. 7) приняты по данным технолога для каждого "
            "мероприятия. Если для источника с непрерывным циклом снижение "
            "невозможно, оно обеспечивается на других источниках объекта "
            "(п. 5 требований № 651).")

    doc.add_paragraph().add_run("Организация работ в периоды НМУ").bold = True
    resp = responsible_list(ctx)
    if resp:
        doc.add_paragraph("Ответственные за реализацию мероприятий в периоды "
                          "НМУ (п. 8 требований № 651):")
        _table(doc, ["Структурное подразделение", "Должность", "ФИО"],
               [[r["unit"] or "по объекту в целом", r["position"] or "—",
                 r["name"] or "—"] for r in resp])
    else:
        doc.add_paragraph(
            "[требуется: ответственные за проведение мероприятий по "
            "структурным подразделениям (должность, ФИО; п. 8 приказа № 651)]")
    doc.add_paragraph(
        "Мероприятия вводятся с момента поступления прогноза НМУ и "
        "проводятся в течение всего периода его действия.")
    doc.add_paragraph(PROHIBITIONS_651)
    if prof and prof["key"] == "msk":

        doc.add_paragraph(
            "Поступление информации о НМУ регистрируется ответственным "
            "лицом в журнале по приложению 1 к Порядку 231-ПП (п. 9 "
            "Порядка):")
        doc.add_paragraph().add_run(R.MSK_JOURNAL_TITLE).bold = True
        _table(doc, R.MSK_JOURNAL_HEADER, [[""] * 6], numbered=True,
               small=True)
        doc.add_paragraph("Примечания:")
        for note in R.MSK_JOURNAL_NOTES:
            doc.add_paragraph(note)
    else:
        doc.add_paragraph(
            "Поступление прогнозов и проведение мероприятий фиксируются "
            "в журнале учёта:")
        _table(doc, ["Дата, время получения прогноза",
                     "Вид прогноза / степень НМУ",
                     "Период действия НМУ",
                     "Проведённые мероприятия (N по Плану)",
                     "Начало / окончание работ", "Подпись ответственного"],
               [["", "", "", "", "", ""]])


    doc.add_paragraph().add_run("Порядок согласования и утверждения").bold = True
    doc.add_paragraph(
        "План направляется на согласование в уполномоченный орган субъекта "
        "РФ сопроводительным письмом со способами связи; срок рассмотрения — "
        "15 рабочих дней; при согласовании штамп проставляется в верхнем "
        "правом углу Плана; План утверждается не позднее 3 рабочих дней со "
        "дня получения согласования (пп. 6–12 требований, утв. приказом "
        "Минприроды России от 28.11.2025 № 662).")
    if prof:
        doc.add_paragraph(
            f"Уполномоченный орган для объекта в регионе «{prof['name']}» — "
            f"{prof['authority']}. Региональный акт: {prof['npa']}. "
            f"Подача: {prof['submit']}. Прогноз НМУ: {prof['forecast']}.")
        if prof["key"] == "msk":
            doc.add_paragraph(
                "К заявлению о согласовании прилагаются (п. 16 Порядка "
                "231-ПП):")
            for item in R.MSK_APPLICATION:
                doc.add_paragraph(f"— {item};")


    if problems and draft:
        doc.add_paragraph()
        doc.add_paragraph().add_run(
            "Чего не хватает (проверьте перед согласованием — "
            "п. 6 требований № 662: план согласовывает уполномоченный "
            "орган субъекта РФ в течение 15 рабочих дней)").bold = True
        for text in problems:
            doc.add_paragraph(f"— [{text}]")

    docx_base.strip_marks(doc, draft)
    return _save(doc, out_path, view, draft, document_site(ctx)[2])


def _save(doc, out_path, view: dict, draft: bool, site_notes=()) -> Path:
    """Сохранить; чистовик при реквизитах, которые страж org_guard не
    пропускает (чужое / расходится с выпиской или карточкой), — как
    ЧЕРНОВИК_<имя> со штампом первой строкой (К1). Путь — фактический."""
    from ecodoc.core import docx_base
    out = Path(out_path)
    blockers = list(view.get("blockers") or [])
    if (blockers or site_notes) and not draft and not out.name.startswith(docx_base.DRAFT_PREFIX):
        out = out.with_name(docx_base.DRAFT_PREFIX + out.name)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    if (blockers or site_notes) and not draft:
        messages = ["реквизиты организации не подтверждены: " + "; ".join(blockers)] if blockers else []
        docx_base.stamp_draft(out, " ".join(messages + list(site_notes)))
    return out


def _regional_note(doc, ctx: ReportContext, prof: dict) -> None:
    """Региональные приложения к Плану: Москва — пояснительная записка
    по п. 17 Порядка 231-ПП и план-график контроля (прил. 3);
    СПб — пояснение о форме перечня. Печатается перед общей пояснительной
    запиской, без нумерации образца № 662."""
    from ecodoc.development import nmu_regions as R
    cfg = _cfg(ctx)
    if prof["key"] != "msk":
        doc.add_paragraph().add_run(
            "Примечание о форме (Санкт-Петербург)").bold = True
        doc.add_paragraph(
            "Таблица п. 7 приведена в форме перечня, принимаемого Комитетом "
            "по природопользованию (графы «Степень опасности НМУ», "
            "«Структурное подразделение (цех)», «Достигаемый экологический "
            "эффект, %» сохранены из принятых перечней); пп. 1–9 и грифы — "
            "по образцу приказа Минприроды России от 28.11.2025 № 662. "
            "Эффект, % рассчитан как снижение выброса г/с по данным "
            "технолога.")
        doc.add_paragraph()
        return

    doc.add_paragraph().add_run(
        "Пояснительная записка к плану мероприятий (п. 17 Порядка, "
        "утв. постановлением Правительства Москвы от 25.04.2017 "
        "№ 231-ПП)").bold = True
    below = cfg.get("below_0_1_pdk")
    if below is None:
        doc.add_paragraph(
            "[требуется: признак «приземные концентрации при штатном "
            "режиме < 0,1 ПДК на границе СЗЗ/жилой застройки» (п. 14/17 "
            "Порядка 231-ПП)] — ниже приведён полный состав разделов.")
    sections = R.MSK_NOTE_BELOW_01 if below else R.MSK_NOTE_FULL
    if below:
        doc.add_paragraph(
            "Максимальные приземные концентрации загрязняющих веществ от "
            "источников производственной территории при нормальных "
            "условиях составляют менее 0,1 ПДК на границе нормативной "
            "СЗЗ и ближайшей жилой застройки — достаточно мероприятий "
            "общего характера (п. 14 Порядка 231-ПП).")
    units = units_by_source(ctx)
    for i, title in enumerate(sections, 1):
        doc.add_paragraph().add_run(
            f"{i}. {title[:1].upper()}{title[1:]}").bold = True
        if i == 1:
            doc.add_paragraph(str(cfg.get("processes") or
                                  "[требуется: характеристика "
                                  "производственных процессов для "
                                  "пояснительной записки (п. 17 Порядка "
                                  "231-ПП)]"))
        elif "инвентаризация" in title:
            _table(doc, ["Номер источника", "Наименование",
                         "Цех, участок", "Вещества (код — г/с)"],
                   [[s["number"] or "—", s["name"] or "—",
                     units.get(s["number"]) or "—",
                     "; ".join(f"{p.get('code', '')} — "
                               f"{_fmt(_dec(p.get('g_s')))}"
                               for p in s["pollutants"])]
                    for s in sources(ctx)], small=True)
        elif "план-график" in title:
            doc.add_paragraph("См. план-график контроля ниже.")
        elif "расчеты рассеивания" in title:
            doc.add_paragraph(str(cfg.get("dispersion") or
                                  "[требуется: результаты расчётов "
                                  "рассеивания (п. 8 Плана)]"))
        else:
            doc.add_paragraph("[требуется: обоснование и расчёты "
                              "эффективности по данным технолога "
                              f"(раздел «{title}», п. 17 Порядка 231-ПП)]")


    doc.add_paragraph()
    doc.add_paragraph().add_run(
        R.MSK_SCHEDULE_TITLE + " (приложение 3 к Порядку 231-ПП)").bold = True
    addr = document_site(ctx)[1] or "[требуется]"
    doc.add_paragraph(f"для {_view(ctx)['name'] or '[требуется]'} "
                      f"по адресу: {addr}")
    rows = [[str(r.get("source") or "—"), str(r.get("unit") or "—"),
             str(r.get("substance") or "—"),
             str(r.get("periodicity") or "—"), str(r.get("method") or "—"),
             str(r.get("norm") or "—"), "", str(r.get("org") or "—")]
            for r in control_schedule(ctx)]
    if not rows:
        rows = [[s["number"] or "—", units.get(s["number"]) or "—",
                 f"{p.get('code', '')} {p.get('name', '')}".strip(),
                 "[требуется]", "[требуется]",
                 f"{_fmt(_dec(p.get('g_s')))} г/с", "", "[требуется]"]
                for s in controlled_sources(ctx) for p in s["pollutants"]]
    _table(doc, R.MSK_SCHEDULE_HEADER, rows, numbered=True, small=True)
    doc.add_paragraph()


def empty_reason(ctx: ReportContext) -> str:
    """Почему таблица п. 7 пуста — честно, по состоянию базы.

    Объекты проверки (объект А): при 89 источниках в базе План печатал
    «данные не заведены — источники и вещества», хотя пусто было потому, что
    нет перечня контролируемых веществ (пп. 3–4 № 651); пользователь искал
    ошибку не там."""
    srcs = sources(ctx)
    if not srcs:
        return ("требуется: источники выбросов и их вещества (г/с) — "
                "загрузите инвентаризацию № 871, раздел ООС или проект НДВ")
    n_subs = len({str(p.get("code") or p.get("name") or "").lower()
                  for s in srcs for p in s["pollutants"]} - {""})
    have = f"в базе {len(srcs)} ИЗАВ, {n_subs} веществ"
    if not controlled_substances(ctx):
        return f"{CONTROLLED_REQUIRED}; {have} — перечень не задан"
    if not controlled_sources(ctx):
        return ("требуется: ни у одного источника нет контролируемых веществ "
                f"из перечня в {NMU_DATA_IN} — сверьте коды с "
                f"инвентаризацией (п. 4 № 651); {have}")
    return f"требуется: мероприятия по источникам — впишите в {NMU_DATA}"


def _table(doc, header: list[str], rows: list[list[str]],
           numbered: bool = False, small: bool = False,
           empty: str = "") -> None:
    """Таблица с шапкой; numbered=True — строка номеров граф «1 2 … n»,
    как в образце № 662; small=True — 9 pt для широких региональных
    таблиц (8–9 граф на альбомном листе); empty — пометка в пустой таблице
    (по умолчанию — общая)."""
    from docx.shared import Pt
    table = doc.add_table(rows=1, cols=len(header))
    table.style = "Table Grid"
    for i, text in enumerate(header):
        table.rows[0].cells[i].text = text
    if numbered:
        cells = table.add_row().cells
        for i in range(len(header)):
            cells[i].text = str(i + 1)
    for r in rows:
        cells = table.add_row().cells
        for i, text in enumerate(r):
            cells[i].text = text
    if not rows:
        cells = table.add_row().cells
        cells[0].text = f"[{empty or 'требуется: данные не заведены — источники и вещества'}]"
    if small:
        for row in table.rows:
            for cell in row.cells:
                for par in cell.paragraphs:
                    for run in par.runs:
                        run.font.size = Pt(9)








LETTER_TITLE = ("Сопроводительное письмо к плану мероприятий по снижению выбросов "
                "загрязняющих веществ в атмосферный воздух в периоды неблагоприятных "
                "метеорологических условий")
LETTER_REQUEST = ("Прошу рассмотреть и согласовать план мероприятий по снижению выбросов "
                  "загрязняющих веществ в атмосферный воздух в периоды неблагоприятных "
                  "метеорологических условий, подготовленный в соответствии с Требованиями "
                  "приказа Минприроды России от 28.11.2025 № 662, для объекта, оказывающего "
                  "негативное воздействие на окружающую среду (далее – Объект):")
LETTER_ORG = ("Наименование юридического лица (фамилия, имя, отчество (при наличии) "
              "индивидуального предпринимателя), осуществляющего хозяйственную и (или) иную "
              "деятельность (полное и сокращенное), идентификационный номер налогоплательщика:")
LETTER_HEAD = "ФИО руководителя организации:"
LETTER_POSTAL = "Почтовый адрес:"
LETTER_CONTACT = "ФИО, телефон, адрес электронной почты контактного лица:"
LETTER_OBJECT = "Наименование Объекта:"
LETTER_CODE = "Код Объекта:"
LETTER_CATEGORY = "Категория Объекта:"
LETTER_ADDRESS = "Адрес места нахождения Объекта:"
LETTER_NOTIFY = "О результатах рассмотрения прошу уведомить следующим способом:"
NOTIFY_OPTIONS = (("hand", "нарочным"), ("email", "на адрес электронной почты:"),
                  ("post", "почтовым отправлением по адресу:"))
LETTER_APPENDIX = ("План мероприятий по снижению выбросов загрязняющих веществ в атмосферный "
                   "воздух в периоды неблагоприятных метеорологических условий",
                   "Приложения к плану мероприятий по снижению выбросов загрязняющих веществ в "
                   "атмосферный воздух в периоды неблагоприятных метеорологических условий")
ATTORNEY_POWERS = ("подавать необходимые документы на согласование плана мероприятий по "
                   "снижению выбросов загрязняющих веществ в атмосферный воздух в периоды "
                   "неблагоприятных метеорологических условий, согласовывать мероприятия по "
                   "уменьшению выбросов загрязняющих веществ в атмосферный воздух в периоды "
                   "неблагоприятных метеорологических условий, а также совершать иные "
                   "юридические действия, необходимые для выполнения данного поручения")



PACKAGE_ATTACH = ("Приложение 1. Результаты расчётов рассеивания загрязняющих веществ (п. 8 "
                  "Плана; методы — приказ Минприроды России от 06.06.2017 № 273) — выгрузка УПРЗА",
                  "Приложение 2. Отчёт по инвентаризации стационарных источников и выбросов "
                  "(приказ Минприроды России от 19.11.2021 № 871) — документ «Инвентаризация "
                  "выбросов» программы или утверждённый отчёт")



ATTORNEY_NOTE = ("доверенность в пакет не включена (по умолчанию пакет — шаблон письма без "
                 "доверенности); чтобы включить шаблон доверенности, отметьте это в "
                 + NMU_DATA_IN)


def _s(value) -> str:
    import re
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _plan_object(ctx: ReportContext):
    """Объект плана (тот же, что в пп. 2–5 Плана)."""
    return document_site(ctx)[0]


def letter_contact(ctx: ReportContext) -> dict:
    """Контактное лицо письма: extra['nmu']['contact'] ({name, phone, email} или
    строка) → ответственный за ПЭК (extra.pek.responsible_record /
    responsible). Руководитель не подставляется. {} — в базе нет.

    ЗБ-72 (волна ЗБ, зона B9, второй заход): запись приёма договора
    (responsible_record — полное ФИО исполнителя) читается, только пока она о
    том же лице, что и строка extra.pek.responsible (или строка пуста). Строку
    поправили после приёма — запись осталась о прежнем ответственном до
    следующего приёма договора, и письмо называло его, а программа и отчёт
    ПЭК, инвентаризация — нового: тогда ФИО берётся из строки. Сверка — общая
    с отчётом ПЭК и приёмом (core/pek_responsible.current_record)."""
    from ecodoc.core.pek_responsible import current_record
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    raw = _cfg(ctx).get("contact")
    if isinstance(raw, dict) and _s(raw.get("name")):
        return {"name": _s(raw.get("name")), "phone": _s(raw.get("phone")),
                "email": _s(raw.get("email")), "src": "extra.nmu.contact"}
    if _s(raw):
        return {"name": _s(raw), "phone": "", "email": "", "src": "extra.nmu.contact", "free": True}
    pek = extra.get("pek") if isinstance(extra.get("pek"), dict) else {}
    rec = current_record(pek)
    if _s(rec.get("full_name") or rec.get("name")):
        return {"name": _s(rec.get("full_name") or rec.get("name")),
                "phone": _s(rec.get("phone") or pek.get("responsible_phone")),
                "email": _s(rec.get("email") or pek.get("responsible_email")),
                "src": "extra.pek.responsible"}
    resp = pek.get("responsible")
    if isinstance(resp, dict) and _s(resp.get("name")):
        return {"name": _s(resp.get("name")), "phone": _s(resp.get("phone")),
                "email": _s(resp.get("email")), "src": "extra.pek.responsible"}
    if _s(resp):

        words = _s(resp).split()
        while words and not words[0][:1].isupper():
            words.pop(0)


        return {"name": " ".join(words) or _s(resp), "phone": _s(pek.get("responsible_phone")),
                "email": _s(pek.get("responsible_email")), "src": "extra.pek.responsible"}
    return {}


def _letter_model(ctx: ReportContext) -> dict:
    """Поля письма (с пометками «[требуется: …]» — в чистовике снимаются) и
    пробелы — одна модель на cover_letter и letter_gaps."""
    from ecodoc.calendar.engine import norm_category
    from ecodoc.core import nvos
    from ecodoc.development import nmu_regions as R
    from ecodoc.development.nvos_application import _Collect
    c = _Collect()
    view = _view(ctx)
    signer = _signer(ctx, view)
    prof = R.profile(ctx)
    cfg = _cfg(ctx)
    m: dict = {"view": view, "signer": signer, "prof": prof, "gaps": c.gaps}
    for g in requisite_gaps(ctx, view):
        c.gap(g)
    if prof:
        m["addressee"] = f"Руководителю {prof['authority_genitive']}"
    else:
        m["addressee"] = c.need(
            "адресат — руководитель уполномоченного органа субъекта РФ (региональный экологический "
            "надзор)", "требуется: адресат письма — уполномоченный орган субъекта РФ, согласующий план "
                       "(п. 6 требований № 662); порядок региона в программе записан только для Москвы "
                       "и Санкт-Петербурга — укажите орган")
    name, short = view["name"], view["short_name"]
    ids = ", ".join(x for x in (f"ОГРН {view['ogrn']}" if view["ogrn"] else "",
                                f"ИНН {view['inn']}" if view["inn"] else "") if x)
    names = " / ".join(x for x in (name, short if short != name else "") if x)
    head_gap = _field_gap(view, "director_name", "требуется: ФИО руководителя — карточка организации")
    m["org"] = ((names or c.need("наименование организации", _field_gap(
        view, "name", "требуется: наименование организации — карточка организации")))
        + (f" ({ids})" if ids else ""))
    m["head"] = signer["full"] or c.need("ФИО руководителя", head_gap)
    postal = _s(cfg.get("postal_address")) or view["address"]
    m["postal"] = postal or c.need("почтовый адрес", _field_gap(
        view, "address", "требуется: почтовый адрес организации — карточка организации или "
                         f"{NMU_DATA}"))
    contact = letter_contact(ctx)
    m["contact_rec"] = contact
    if contact:
        parts = [contact["name"]]
        if contact.get("free"):
            m["contact"] = contact["name"]
        else:
            parts.append("тел. " + (contact["phone"] or c.need(
                "телефон контактного лица", "требуется: телефон контактного лица письма "
                                            f"({contact['name']}) — впишите в {NMU_DATA}")))
            parts.append("почта " + (contact["email"] or c.need(
                "e-mail контактного лица", "требуется: e-mail контактного лица письма "
                                           f"({contact['name']}) — впишите в {NMU_DATA}")))
            m["contact"] = ", ".join(parts)
    else:
        m["contact"] = c.need("ФИО, телефон, e-mail контактного лица",
                              "требуется: контактное лицо письма (ФИО, телефон, e-mail) — "
                              f"впишите в {NMU_DATA} или задайте ответственного за ПЭК "
                              "в данных программы ПЭК")
    o, address, site_notes = document_site(ctx)
    for note in site_notes:
        c.gap(note)
    no_obj = "требуется: объект ОНВОС — наименование, код, категория, адрес (вкладка ОБЪЕКТ)"
    if o is None:
        c.gap(no_obj)
    m["object"] = (o.name if o and o.name else c.need(
        "наименование объекта", "требуется: наименование объекта для письма (вкладка ОБЪЕКТ)" if o else no_obj))
    code = nvos.normalize(o.code) if o else ""
    m["code"] = code if code and nvos.is_valid(code) else c.need(
        "код объекта НВОС", "требуется: код объекта НВОС для письма — выписка из реестра (объект не "
                            "поставлен на учёт?)" if o else no_obj)
    cat = norm_category(o.category) if o else ""
    m["category"] = f"{cat} категория" if cat else c.need(
        "категория объекта", "требуется: категория объекта для письма" if o else no_obj)
    m["address"] = (address or c.need(
        "адрес места нахождения объекта", "требуется: адрес объекта для письма" if o else no_obj))
    notify = _s(cfg.get("notify")).lower()
    email = _s(cfg.get("notify_email")) or view["email"]
    m["notify"] = [("√" if notify == key else "", label,
                    email if key == "email" else (postal if key == "post" else ""))
                   for key, label in NOTIFY_OPTIONS]
    if notify not in {k for k, _ in NOTIFY_OPTIONS}:
        m["notify_mark"] = c.need("отметьте способ уведомления",
                                  "требуется: способ уведомления о результатах рассмотрения — нарочным / "
                                  f"e-mail / почтой — отметьте в {NMU_DATA_IN}")
    else:
        m["notify_mark"] = ""
        if notify == "email" and not email:
            c.gap("требуется: адрес электронной почты для уведомления — впишите в карточку "
                  f"организации или в {NMU_DATA}")
    m["title"] = signer["title"] or c.need("должность руководителя",
                                           "требуется: должность руководителя — по ОПФ не определяется, в "
                                           "базе не записана (выписка ЕГРЮЛ / карточка реквизитов)")
    m["short"] = signer["short"] or c.need("ФИО руководителя", head_gap)
    m["marks"] = c.marks
    return m


def letter_gaps(ctx: ReportContext) -> list[str]:
    """Чего не хватает для сопроводительного письма."""
    return list(_letter_model(ctx)["gaps"])


def _kv(doc, rows: list[list[str]], widths=None, grid: bool = True):
    from docx.shared import Cm
    cols = max(len(r) for r in rows)
    t = doc.add_table(rows=0, cols=cols)
    if grid:
        t.style = "Table Grid"
    for r in rows:
        cells = t.add_row().cells
        if len(r) == 1 and cols > 1:
            merged = cells[0].merge(cells[-1])
            merged.text = str(r[0])
            continue
        for i, v in enumerate(r):
            cells[i].text = str(v)
            if widths and i < len(widths):
                cells[i].width = Cm(widths[i])
    return t


def cover_letter(ctx: ReportContext, out_path: str | Path, draft: bool | None = None,
                 with_attorney: bool = False) -> Path:
    """Сопроводительное письмо к плану НМУ (.docx, А4) по образцу МГТУ:
    бланк заявителя и адресат (руководитель органа региона), заголовок,
    «Прошу рассмотреть и согласовать …», таблицы реквизитов организации и
    руководителя, контактного лица, объекта, кода и категории, адреса, способа
    уведомления, приложения, подпись и исполнитель. Пометки «[требуется: …]» —
    только в черновике (draft=None → extra['nmu']['draft']); чистовик при
    блокирующих расхождениях реквизитов — ЧЕРНОВИК_ со штампом (К1)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL

    from ecodoc.core import docx_base
    from ecodoc.development import nmu_regions as R
    draft = docx_base.draft_flag(ctx, "nmu", draft)
    m = _letter_model(ctx)
    view = m["view"]
    doc = docx_base.new_document(margins=(3.0, 1.5, 2.0, 2.0))
    head = "\n".join(x for x in (
        view["short_name"] or view["name"], view["address"],
        ", ".join(x for x in (f"тел. {view['phone']}" if view["phone"] else "",
                              view["email"]) if x),
        ", ".join(x for x in (f"ОГРН {view['ogrn']}" if view["ogrn"] else "",
                              f"ИНН {view['inn']}" if view["inn"] else "",
                              f"КПП {view['kpp']}" if view["kpp"] else "") if x)) if x)
    _kv(doc, [[head, m["addressee"]]], widths=(8.5, 8.0), grid=False)
    doc.add_paragraph("«___» ____________ 20___ г. № ________")
    doc.add_paragraph("На № ________ от ________")
    t = doc.add_paragraph()
    t.alignment = AL.CENTER
    t.add_run(LETTER_TITLE).bold = True
    doc.add_paragraph(LETTER_REQUEST)
    doc.add_paragraph(LETTER_ORG)
    _kv(doc, [[m["org"]], [LETTER_HEAD, m["head"]], [LETTER_POSTAL, m["postal"]]], widths=(5.5, 11.0))
    doc.add_paragraph()
    _kv(doc, [[LETTER_CONTACT], [m["contact"]]])
    doc.add_paragraph(LETTER_OBJECT)
    _kv(doc, [[m["object"]]])
    doc.add_paragraph()
    _kv(doc, [[LETTER_CODE, m["code"], LETTER_CATEGORY, m["category"]]], widths=(3.5, 5.0, 4.0, 4.0))
    doc.add_paragraph(LETTER_ADDRESS)
    _kv(doc, [[m["address"]]])
    doc.add_paragraph(LETTER_NOTIFY + (f" {m['notify_mark']}" if m["notify_mark"] and draft else ""))
    _kv(doc, [list(r) for r in m["notify"]], widths=(1.0, 6.5, 9.0))
    if m["prof"] and m["prof"]["key"] == "msk":
        doc.add_paragraph(R.MSK_LETTER_PORTAL)
    items = list(LETTER_APPENDIX) + (["Доверенность на представление интересов"] if with_attorney else [])
    _kv(doc, [["Приложение:", "\n".join(f"{i}. {x}" for i, x in enumerate(items, 1))]],
        widths=(3.0, 13.5), grid=False)
    doc.add_paragraph()
    _kv(doc, [[m["title"], "____________________", m["short"]]], widths=(7.0, 5.0, 4.5), grid=False)
    contact = m["contact_rec"]
    if contact:
        doc.add_paragraph()
        doc.add_paragraph("Исп.: " + ", ".join(x for x in (contact["name"], contact.get("email", ""),
                                                          contact.get("phone", "")) if x))
    docx_base.strip_marks(doc, draft)
    return _save(doc, out_path, view, draft, document_site(ctx)[2])









_CONS = "бвгджзклмнпрстфхцчшщ"

_NAME_GEN_SPECIAL = {"павел": "Павла", "пётр": "Петра", "петр": "Петра", "лев": "Льва"}



_SUR_INDECL_RX = re.compile(r"(?:ых|ово|аго|яго|ко|[оеёиуюэы])$")


def _genitive_name(name: str, male: bool) -> str:
    nl = name.lower()
    if male:
        if nl in _NAME_GEN_SPECIAL:
            return _NAME_GEN_SPECIAL[nl]
        if nl.endswith(("й", "ь")):
            return name[:-1] + "я"
        if nl.endswith("а"):
            return name[:-1] + ("и" if nl[-2] in "гкхжшщч" else "ы")
        if nl.endswith("я"):
            return name[:-1] + "и"
        if nl[-1] in _CONS:
            return name + "а"
        return ""
    if nl.endswith("а"):
        return name[:-1] + ("и" if nl[-2] in "гкхжшщч" else "ы")
    if nl.endswith(("я", "ь")):
        return name[:-1] + "и"
    return ""


def _genitive_surname(sur: str, male: bool) -> str:
    sl = sur.lower()
    if "-" in sl:
        return ""
    if _SUR_INDECL_RX.search(sl):
        return sur
    if male:
        if re.search(r"(ов|ев|ёв|ин|ын)$", sl):
            return sur + "а"
        if re.search(r"(ский|цкий|ской|цкой|ой|ый)$", sl):
            return sur[:-2] + "ого"
        if re.search(r"[гкх]ий$", sl):
            return sur[:-2] + "ого"
        if sl.endswith("их") or sl.endswith(("а", "я", "ий")):
            return ""
        if sl.endswith(("ь", "й")):
            return sur[:-1] + "я"
        if sl[-1] in _CONS:
            return sur + "а"
        return ""
    if re.search(r"(ова|ева|ёва|ина|ына)$", sl):
        return sur[:-1] + "ой"
    if re.search(r"(ская|цкая|ая)$", sl):
        return sur[:-2] + "ой"
    if sl[-1] in _CONS or sl.endswith("ь"):
        return sur
    return ""


def _fio_gender(fio: str) -> str:
    """«m» / «f» по отчеству (…ич / …ича — мужское, …вна / …вны, …чна / …чны —
    женское; в любом падеже), без отчества — только по однозначной фамилии
    (-ов/-ин/-ский — мужская, -ская/-цкая/-овой/-иной — женская; «Петрова» —
    и женская, и родительный мужской — не угадывается); иначе «»."""
    words = re.findall(r"[А-Яа-яЁё][А-Яа-яЁё\-]*", str(fio or ""))
    if len(words) >= 3 and len(words[2]) > 2:
        p = words[2].lower()
        if p.endswith(("ич", "ича")):
            return "m"
        if p.endswith(("вна", "чна", "вны", "чны")):
            return "f"
    if words and len(words[0]) > 2:
        s = words[0].lower()
        if re.search(r"(ская|цкая|овой|евой|ёвой|иной|ыной)$", s):
            return "f"
        if re.search(r"(ов|ев|ёв|ин|ын|ский|цкий|ского|цкого)$", s):
            return "m"
    return ""


def _genitive_fio(fio: str) -> str:
    """ФИО для «в лице …»: уже в родительном падеже (из договора) — как есть;
    иначе склоняется по однозначным правилам (род — по отчеству: -ич / -вна,
    -чна): имена с беглой гласной (Павел — Павла, Пётр — Петра, Лев — Льва),
    несклоняемые фамилии (-ых, -ово, -ко, на гласную) — без окончания; не
    уверены (-их, фамилия на -а/-я, двойная, имя на -о, нет отчества,
    инициалы) — «» (пометка в черновике и пробел «впишите»)."""
    words = re.findall(r"[А-Яа-яЁё][А-Яа-яЁё\-]*", str(fio or ""))
    if len(words) < 3 or any(len(w) < 2 for w in words[:3]):
        return ""
    sur, name, patr = words[:3]
    from ecodoc.development.nvos_application import _is_genitive
    if _is_genitive(" ".join(words[:3])):
        return " ".join(words[:3])
    pl = patr.lower()
    if pl.endswith("ич"):
        male = True
        patr_g = patr + "а"
    elif pl.endswith(("вна", "чна")):
        male = False
        patr_g = patr[:-1] + "ы"
    else:
        return ""
    sur_g, name_g = _genitive_surname(sur, male), _genitive_name(name, male)
    if not sur_g or not name_g:
        return ""
    return f"{sur_g} {name_g} {patr_g}"


def _genitive_title(title: str) -> str:
    try:
        from ecodoc.development.pek_program import genitive_title
        return genitive_title(title.lower())
    except Exception:
        return ""


def attorney_representative(ctx: ReportContext) -> dict:
    """ЭКО.DOC."""
    raw = _cfg(ctx).get("representative")
    if isinstance(raw, dict) and _s(raw.get("name")):
        return {k: _s(raw.get(k)) for k in ("name", "ogrn", "inn", "kpp", "address")} | {"src": "extra"}
    if _s(raw):
        return {"name": _s(raw), "ogrn": "", "inn": "", "kpp": "", "address": "", "src": "extra",
                "free": "1"}
    try:
        from ecodoc.core.refdata import developer_profile
        dev = developer_profile()
    except Exception:
        dev = {}
    if not _s(dev.get("name") or dev.get("short_name")):
        return {}
    return {"name": _s(dev.get("short_name") or dev.get("name")), "ogrn": _s(dev.get("ogrn")),
            "inn": _s(dev.get("inn")), "kpp": _s(dev.get("kpp")),
            "address": _s(dev.get("address")), "postal": _s(dev.get("postal")), "src": "developer"}


def _attorney_model(ctx: ReportContext) -> dict:
    from ecodoc.core import nvos
    from ecodoc.development import nmu_regions as R
    from ecodoc.development.nvos_application import _Collect
    c = _Collect()
    view = _view(ctx)
    signer = _signer(ctx, view)
    org = ctx.organization
    prof = R.profile(ctx)
    m: dict = {"view": view, "signer": signer, "gaps": c.gaps}
    for g in requisite_gaps(ctx, view):
        c.gap(g)
    ip = bool(getattr(org, "is_individual", False))
    name = view["name"] or view["short_name"] or c.need("наименование доверителя", _field_gap(
        view, "name", "требуется: доверенность — наименование доверителя (карточка организации)"))
    ids = ", ".join(x for x in (
        (f"ОГРНИП {view['ogrn']}" if ip else f"ОГРН {view['ogrn']}") if view["ogrn"] else "",
        f"ИНН {view['inn']}" if view["inn"] else "",
        f"КПП {view['kpp']}" if view["kpp"] and not ip else "",
        f"адрес: {view['address']}" if view["address"] else "") if x)
    if ip:
        face = ""
    else:
        title_g = _genitive_title(signer["title"]) if signer["title"] else ""



        given = _s(_cfg(ctx).get("head_genitive"))
        fio_g = given or _genitive_fio(signer["raw"])
        if not title_g:
            title_g = c.need("должность руководителя в родительном падеже",
                             "требуется: доверенность — должность руководителя (выписка ЕГРЮЛ / карточка)")
        if not fio_g:
            fio_g = c.need("ФИО руководителя в родительном падеже",
                           "требуется: доверенность — ФИО руководителя полностью (карточка организации)"
                           if not signer["raw"] or len(signer["raw"].split()) < 3 else
                           f"требуется: доверенность — ФИО руководителя «{signer['raw']}» в родительном "
                           "падеже: программа не склоняет его однозначно — впишите его в "
                           + NMU_DATA)

        acting = {"m": "действующего", "f": "действующей"}.get(_fio_gender(given or signer["raw"])) or c.need(
            "действующего / действующей",
            "требуется: доверенность — «действующего» или «действующей»: пол руководителя по ФИО "
            "не определяется (нет отчества на -ич / -вна)")
        basis = _s(_cfg(ctx).get("attorney_basis")) or ("Устава" if org.legal_form in
                                                         ("ООО", "АО", "ПАО", "ЗАО", "ОАО", "НАО") else "")
        face = (f", в лице {title_g} {fio_g}, {acting} на основании "
                + (basis or c.need("основание полномочий руководителя (Устав)",
                                   "требуется: доверенность — основание полномочий руководителя")))
    m["principal"] = f"{name}" + (f", {ids}" if ids else "") + face
    rep = attorney_representative(ctx)
    if rep:
        if rep.get("src") == "developer":

            c.gap("требуется: доверенность — представитель взят из профиля разработчика программы "
                  f"({rep['name']}); проверьте или задайте представителя в {NMU_DATA_IN}")
        if rep.get("free"):
            m["agent"] = rep["name"]
        else:

            ogrn_mark = ""
            if not rep["ogrn"]:
                ogrn_mark = c.need("ОГРН представителя", "требуется: доверенность — ОГРН представителя")
            tail = [f"ИНН {rep['inn']}" if rep["inn"] else "", f"КПП {rep['kpp']}" if rep["kpp"] else "",
                    (f"адрес: {rep['address']}" if rep["address"] else
                     f"почтовый адрес: {rep['postal']}" if rep.get("postal") else "")]
            clean = ", ".join(x for x in ([f"ОГРН {rep['ogrn']}"] if rep["ogrn"] else []) + tail if x)
            full = ", ".join(x for x in [f"ОГРН {rep['ogrn']}" if rep["ogrn"] else ogrn_mark] + tail if x)
            m["agent"] = (rep["name"] + (f", {clean}" if clean else ""),
                          rep["name"] + (f", {full}" if full else ""))
    else:
        m["agent"] = c.need("представитель (наименование, ОГРН, ИНН, адрес / ФИО, паспорт)",
                            f"требуется: доверенность — представитель: впишите его в {NMU_DATA}")
    m["before"] = (prof["authority_instrumental"] if prof else c.need(
        "уполномоченный орган субъекта РФ (творительный падеж)",
        "требуется: доверенность — орган, перед которым представлять интересы (регион без порядка "
        "согласования в программе)"))
    o = _plan_object(ctx)
    obj = (f" по объекту «{o.name}»" if o and o.name else "") + (
        f" (код {nvos.normalize(o.code)})" if o and nvos.is_valid(nvos.normalize(o.code)) else "")
    m["object"] = obj
    until = _s(_cfg(ctx).get("attorney_until"))
    m["until"] = until or c.need("срок действия доверенности",
                                 f"требуется: доверенность — срок действия (впишите в {NMU_DATA}); "
                                 "без срока доверенность действует год со дня совершения")
    m["title"] = (signer["title"] or ("Индивидуальный предприниматель" if ip else c.need(
        "должность руководителя", "требуется: доверенность — должность руководителя (выписка ЕГРЮЛ / карточка)")))
    m["short"] = signer["short"] or c.need("фамилия и инициалы", _field_gap(
        view, "director_name", "требуется: доверенность — ФИО руководителя полностью (карточка организации)"))
    m["marks"] = c.marks
    m["short_name"] = view["short_name"] or view["name"]
    return m


def attorney_gaps(ctx: ReportContext) -> list[str]:
    """Чего не хватает для доверенности (шаблон)."""
    return list(_attorney_model(ctx)["gaps"])


def attorney(ctx: ReportContext, out_path: str | Path, draft: bool | None = None) -> Path:
    """Шаблон доверенности на представление интересов перед уполномоченным
    органом при согласовании плана НМУ (по образцу доверенности № 297 МГТУ):
    доверитель и руководитель — из базы (страж реквизитов), представитель —
    extra['nmu']['representative'] или профиль разработчика (В-006 п. 23);
    номер и дата — поля бланка; срок — extra['nmu']['attorney_until']."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL

    from ecodoc.core import docx_base
    draft = docx_base.draft_flag(ctx, "nmu", draft)
    m = _attorney_model(ctx)
    doc = docx_base.new_document(margins=(3.0, 1.5, 2.0, 2.0))
    view = m["view"]
    head = doc.add_paragraph()
    head.alignment = AL.CENTER
    head.add_run("\n".join(x for x in (
        view["short_name"] or view["name"], view["address"],
        "; ".join(x for x in (f"ИНН {view['inn']}" if view["inn"] else "",
                              f"ОГРН {view['ogrn']}" if view["ogrn"] else "",
                              f"КПП {view['kpp']}" if view["kpp"] else "") if x)) if x))
    p = doc.add_paragraph()
    p.alignment = AL.CENTER
    p.add_run("ДОВЕРЕННОСТЬ № ______").bold = True
    doc.add_paragraph("город ______________                                      «___» ____________ 20___ г.")
    agent = m["agent"]
    if isinstance(agent, tuple):
        agent = agent[1] if draft else agent[0]
    doc.add_paragraph(
        f"{m['principal']}, настоящей доверенностью уполномочивает {agent} представлять "
        f"интересы {m['short_name'] or 'доверителя'} перед {m['before']}{m['object']}, с правом "
        f"{ATTORNEY_POWERS}.")
    if draft or not docx_base.has_marks(m["until"]):
        doc.add_paragraph(f"Настоящая доверенность выдана сроком до {m['until']} без права передоверия.")
    else:
        doc.add_paragraph("Настоящая доверенность выдана без права передоверия.")
    doc.add_paragraph()
    _kv(doc, [[m["title"], "____________________", m["short"]]], widths=(7.0, 5.0, 4.5), grid=False)
    doc.add_paragraph("М.П. (при наличии)")
    docx_base.strip_marks(doc, draft)
    return _save(doc, out_path, view, draft)




def _stamp_not_required(path: Path, warn: str) -> Path:
    """Штамп «ВНИМАНИЕ: …» первой строкой .docx и префикс НЕ_ТРЕБУЕТСЯ_ (как
    gui/server.mark_not_required_all — для каждого файла пакета)."""
    p = Path(path)
    if not p.is_file():
        return p
    if p.suffix.lower() == ".docx":
        try:
            import docx as _docx
            from docx.shared import RGBColor
            d = _docx.Document(str(p))
            para = d.add_paragraph("")
            d.element.body.insert(0, para._p)
            run = para.add_run("ВНИМАНИЕ: " + warn[:1].upper() + warn[1:])
            run.bold = True
            run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
            d.save(str(p))
        except Exception:
            pass
    if p.name.startswith("НЕ_ТРЕБУЕТСЯ_"):
        return p
    dst = p.with_name("НЕ_ТРЕБУЕТСЯ_" + p.name)
    try:
        if dst.exists():
            dst.unlink()
        p.rename(dst)
        return dst
    except OSError:
        return p


def package(ctx: ReportContext, out_dir: str | Path, draft: bool | None = None,
            with_attorney: bool | None = None) -> dict:
    """Пакет на согласование плана НМУ (ИНВ-Ф §4.8): план + сопроводительное
    письмо (+ доверенность — только по extra['nmu']['power_of_attorney'] /
    with_attorney: решение пользователя по В-006 п. 24, ATTORNEY_NOTE — в
    notes; там же напоминания «не сверено» — notes(ctx)). Каждый файл —
    по политике docx_base.devdoc (пробелы → ЧЕРНОВИК_<имя> со штампом).
    Документ объекту не нужен (core/applicability, «nmu») — штамп и префикс
    НЕ_ТРЕБУЕТСЯ_ на все файлы. Ответ: {path, files, documents [{kind, title,
    path, draft, status, gaps}], draft, status, gaps, attachments, notes,
    applicability}."""
    from ecodoc.core import applicability, docx_base
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if with_attorney is None:
        with_attorney = bool(_cfg(ctx).get("power_of_attorney"))
    docs = [("plan", "План мероприятий НМУ",
             docx_base.devdoc(generate, ctx, out, "план_НМУ.docx", gaps(ctx), draft=draft)),
            ("letter", "Сопроводительное письмо",
             docx_base.devdoc(cover_letter, ctx, out, "сопроводительное_письмо_НМУ.docx",
                              letter_gaps(ctx), draft=draft, with_attorney=bool(with_attorney)))]


    info = list(notes(ctx))
    if with_attorney:
        docs.append(("attorney", "Доверенность (шаблон)",
                     docx_base.devdoc(attorney, ctx, out, "доверенность_НМУ.docx",
                                      attorney_gaps(ctx), draft=draft)))
    else:
        info.append(ATTORNEY_NOTE)
    app = applicability.check(ctx, "nmu")
    warn = applicability.warning_for(ctx, "nmu")
    if app.get("applicable") is False:
        for _kind, _title, r in docs:
            r["path"] = str(_stamp_not_required(Path(r["path"]), warn))
    documents = [{"kind": k, "title": t, "path": r["path"], "draft": r["draft"],
                  "status": r["status"], "gaps": r["gaps"]} for k, t, r in docs]
    all_gaps: list[str] = []
    for d in documents:
        for g in d["gaps"]:
            line = f"{d['title']}: {g}"
            if line not in all_gaps:
                all_gaps.append(line)
    is_draft = any(d["draft"] for d in documents)
    return {"path": str(out), "files": [Path(d["path"]).name for d in documents],
            "documents": documents, "draft": is_draft,
            "status": "черновик пакета: " + ", ".join(d["title"] for d in documents if d["draft"])
            if is_draft else "чистовик", "gaps": all_gaps,
            "attachments": list(PACKAGE_ATTACH), "notes": info, "applicability": warn}
