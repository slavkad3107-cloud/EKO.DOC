"""Отчёт об организации и о результатах осуществления ПЭК.

ДЕЙСТВУЮЩАЯ форма — Приказ Минприроды России от 15.03.2024 № 173 (в ред.
Приказа № 262 от 12.05.2025, действует с 01.09.2024). Требования к программе
ПЭК и сроки представления отчёта (до 25 марта, электронно с УКЭП через ЛК
природопользователя) — Приказ Минприроды России от 18.02.2022 № 109.
Прежняя форма (Приказ № 261 от 14.06.2018) утратила силу с 01.09.2024.

Печатная форма — титул + 20 пронумерованных таблиц приказа:
  1.1–1.3 — общие сведения, технологии, лаборатории;
  2.1–2.6 — воздух (перечень ЗВ, контроль источников, наблюдения, квоты);
  3.1–3.4 — вода (учёт объёмов, наблюдения за водными объектами, створы,
            очистные сооружения — по № 173 очистные это таблица 3.4);
  4.1–4.3 — отходы (мониторинг ОРО, движение отходов по 21 графе,
            контрагенты по 12 графам);
  5.1–5.2 — побочные продукты производства (5.2 — получатели, ред. № 262);
  6.1–6.2 — искусственные грунты из органической части ТКО (ред. № 262).
Составы граф сверены с принятым отчётом пользователя (ф. № 261) и текстом
№ 173; незаполненные таблицы печатаются с шапкой, строкой нумерации граф
и прочерками — как в принятых отчётах. XML самоописательный: официальной
XSD у формы нет, отчёт подаётся через ЛК РПН заполнением или прикреплением
печатной формы.

Полностью автоматическая сборка из ReportContext:
  * общие сведения        — organization + objects;
  * выбросы (раздел 2)    — ctx.pollutants (medium=air) + extra['emission_sources'];
  * сбросы (раздел 3)     — ctx.pollutants (medium=water) + extra['water'];
  * отходы (раздел 4)     — ctx.wastes (вся разбивка граф 4.2 уже в WasteFlow)
                            + extra['waste_receivers'] (таблица 4.3);
  * ППП / искусственные грунты — extra['ppp'] / ['ppp_receivers'] /
                            ['artificial_soil'] / ['soil_receivers'];
  * сведения о программе ПЭК и результаты наблюдений — ctx.extra['pek'].

Отчёт ПИТАЕТСЯ ОТ ПРОГРАММЫ ПЭК (этап 3–4 обучения по эталонам, план
§ 1.5): титул — объект как в выписке, исполнитель = pek.responsible, место =
город объекта; 1.1 п. 4 = раздел программы об ответственных за ПЭК (V; при
ППП / искусственных грунтах — VI / VII, номер через pek_program.section_roman
— _staff_section); 1.3 = перечень
лабораторий программы ПЭК (pek_program.labs: pek.labs, иначе справочник
площадки extra.labs вместе с лабораториями из протоколов
extra.lab_results — ПЛ-23); 2.1 = pek_program.plan_air(ctx) (перечень
плана-графика); 2.2 = ИЗАВ отчётной стадии через air_inventory.sources(ctx)
(у стройплощадки — без источников эксплуатации будущего здания), гр. 7
«ПДВ» = норматив, гр. 8 «факт» — только при измерении/расчёте за отчётный
год, иначе в примечании «расчётный метод»; 2.3/2.4 — план-график
наблюдений pek.air_observed + результаты pek.air_monitoring (из протоколов);
4.2/4.3 — одна классификация операции акта (core/waste_agg.transfer_kind):
«размещение/утилизация» 350 т грунта — одна графа в обеих таблицах, а не
«захоронение» в 4.2 и «утилизация» в 4.3. Значение либо из базы, либо
прочерк и пробел в gaps(); «[требуется: …]» в тело — только при
pek.draft=True. Файл ЧЕРНОВИК_ (draft_reasons) — в трёх случаях: ни один
объект не поставлен на учёт НВОС (нет кода — отчёт в ЛКПП не подать; ЗП-5,
П4-R4, причина core/nvos.no_code_reason), реквизиты организации не
подтверждены (К1) и показатель протокола наблюдений за воздухом без
результата (Х-30; снимается ключом pek.allow_empty_conc).

Ревизия планов, волна 2 (АУДИТ_ПЛАНА_2810_волна2, зона R2):
  * К1 — реквизиты организации через core/org_guard: поле с блокирующей
    проблемой («чужое» КПП/e-mail из договора другого лица, ОГРН/КПП не по
    выписке НВОС или карточке реквизитов) в 1.1 и XML — прочерк/пусто, и
    отчёт выходит только с префиксом ЧЕРНОВИК_ (is_ready_for_clean False;
    фактический путь возвращают render_xml/render_print); пустые директор/
    адрес — прочерк + пробел в gaps(); заглушка вместо значения («[Ф.И.О.]»,
    «не указано», образец телефона — записи стража check='placeholder') —
    тоже прочерк / линия подписи / пусто в XML, чистовик не блокирует (ЗБ-1:
    «[Ф.И.О.]» уходило на титул и в 1.1 чистовика); должность подписанта —
    org_guard.head_title_for (у ИП «Индивидуальный предприниматель», без
    «Генерального директора» из умолчания карточки), ФИО — head_fio;
  * К2 — XML <Выбросы> (и откат таблицы 2.1) — ОДНА сводка на все
    документы базы: air_inventory.substance_totals (перечень и т/год суммой
    по источникам отчётной стадии — те же, что в табл. 1 инвентаризации,
    НДВ и программе ПЭК); правило включения — там же (_aggregate): при
    заданной стадии площадки вещество вкладки ВЫБРОСЫ без источника
    отчётной стадии не включается (2704 «строительство» из
    extra.air_substances без ИЗАВ давал Σ XML 2,424666 при 2,421021 во
    всех остальных документах), у завода без стадии — с массой вкладки;
    второго правила strict в отчёте нет (копия поверх ctx.pollutants с
    массами вкладки держала Σ XML = Σ сводки только при массах вкладки =
    Σ источников — ревью волны B, заход 2). Расхождения с вкладкой ВЫБРОСЫ
    (не включено / с массой вкладки / массы расходятся > 5 % —
    air_inventory.mass_mismatch) — пробелы в gaps(). У стройплощадки без
    ИЗАВ отчётной стадии 2.1 и <Выбросы> пусты, как план-график программы
    (проба B ревизии: иначе в отчёт шли вещества эксплуатации либо
    частичная Σ стройки в чистовике), пробел «выбросы в отчёт не включены»;
  * К6 — отход без актов/справок за период и без движения в базе в 4.2
    печатается прочерками (ноль — не факт) + пробел в gaps(); под таблицей
    примечания теми же словами, что в программе ПЭК (код акта ≠ код
    проекта; факт выше норматива образования ООС/ПНООЛР —
    pek_program.waste_table_rows). Факт в примечании — число графы
    «Образовано» той же строки 4.2 (ЗБ-3), источник называется честно: «по
    актам» только при актах отчётного периода, иначе «по данным учёта
    движения отходов» (ЗБ-2, pek_program.fact_source_words);
  * В8 — эффективность очистки в таблице 3.4 (сточные воды, не ГОУ — ГОУ
    форма № 173 не печатает) читается общей функцией
    core/refdata.gou_efficiency (зона A3; GOU_EFF_KEYS: eff_design |
    kpd_design | eff_project …, eff_actual | kpd_actual | kpd | eff_fact …)
    — тем же набором, что air_inventory.rows_t36 / ndv_project.gou_line /
    air_inventory_docx.gou_line, без второго перечня синонимов здесь;
  * В14 — числа в xlsx числовыми ячейками (_num_cell), номера источников и
    точек — текст; точка-разделитель только в XML.

Ключи ctx.extra['pek'] (всё необязательно; нет данных — в таблице прочерк и
предупреждение в validate(), ничего не выдумывается):
    program_number, program_date   — реквизиты программы ПЭК;
    responsible                    — кто отвечает за ПЭК (таблица 1.1, стр. 4;
                        «инженер-эколог Фамилия И.О.» — должность и ФИО
                        разбираются для блока исполнителя на титуле);
                        responsible_position / responsible_name — раздельно;
                        unit — подразделение (печатается перед лицом);
    copy_no, executor_position, executor_name, place — титул (явные значения
                        главнее выведенных из responsible и адреса объекта);
    draft                          — печатать «[требуется: …]» в тело;
    technologies  (1.2) [{workshop_no, workshop, technology, bat}];
    labs          (1.3) [{name, address, certificate}]; старый одностроковый
                        ключ lab «ООО Лаб (RA.RU.21XX)» разбирается на
                        наименование и реквизиты аттестата;
    air_controlled (2.1) [str] — перечень ЗВ плана-графика контроля источников;
                        если нет — вещества плана-графика программы ПЭК
                        (pek_program.plan_air: ИЗАВ отчётной стадии), иначе
                        ctx.pollutants (воздух);
    air_observed   (2.3) [str] — перечень ЗВ плана-графика наблюдений за
                        атмосферным воздухом; если нет — вещества из
                        air_monitoring;
    air_monitoring (2.4) [{point_no, address, coords, substance, months,
                        period, violations, avg_conc, max_conc, pdk_mr,
                        pdk_ss, exceed_le10, exceed_gt10, note}];
                        строка без max_conc (приём протокола не определил
                        графу «Фактическое значение») — ячейка пустая и
                        пробел «в табл. 2.4 нет максимальной концентрации для
                        …» с номером протокола и листом (Х-30); строка из
                        протокола (protocol / src) вовсе без концентрации —
                        отчёт только ЧЕРНОВИК_ (файл, титул, <Черновик> XML:
                        _monitoring_blockers), пока значение не внесено;
    allow_empty_conc               — true: выпускать чистовик и с пустой
                        ячейкой у показателя протокола (умолчание Х-30 —
                        черновик — снято; пробелы в gaps() остаются);
                        старый ключ results [{point, substance, plan, fact,
                        exceed}] печатается там же (пункт/вещество/
                        периодичность, факт и превышение — в примечании);
    quotas (2.5), quota_actions (2.6);
    water_letters  (3.1) [{letter, authority, intake_pollutants_t}] —
                        реквизиты письма в Росводресурсы, террорган,
                        количество ЗВ в забранной воде, т/год;
    water_observation (3.2) [{letter, authority}] — реквизиты письма о
                        наблюдениях за водными объектами и их ВОЗ, террорган
                        Росводресурсов;
    surface_water (3.3), treatment (3.4), oro_monitoring (4.1).
Результаты контроля источников выбросов (2.2) — ИЗАВ отчётной стадии
(air_inventory.sources) + поля контроля из записей extra.emission_sources
[{number, name, workshop_no, workshop, measured, pollutants: [{code, name,
g_s, g_s_norm, g_s_fact, date, exceed_cases, note}]}]:
  * гр. 7 норматив — g_s_norm; без него норматив = г/с инвентаризации
    (расчётный метод: НДВ стройплощадки = результат инвентаризации);
  * гр. 8 факт — g_s_fact/fact_g_s/fact; в старом формате «g_s_norm + g_s»
    (завод с измерениями) факт = g_s; у источника с measured=True — g_s;
    иначе прочерк и примечание «расчётный метод» (для неорганизованных /
    стройки) — факт не выдумывается из проектного расчёта;
  * превышение в раз (гр. 9) = гр. 8 / гр. 7.
ППП (5.1) — extra.ppp [{name, okpd2, period, start, formed, used_own,
raw_product_name, raw_product_docs, raw_product_qty, cons_product_name,
cons_product_docs, cons_product_qty, transferred_raw, transferred_product,
end, consumer_product, application}]; ИГ (6.1) — extra.artificial_soil —
те же ключи + produced (вместо formed) и standards (реквизиты документов
по стандартизации).

Протоколы КХА/биотестирования подгружаются как исходники (analyze) и
перечисляются в реестре результатов.
"""
from __future__ import annotations

import copy
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from lxml import etree
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from ecodoc.core.models import Issue, Medium, ReportContext
from ecodoc.core.money import D
from ecodoc.core.num import doc as _num_doc
from ecodoc.core.registry import register
from ecodoc.reports import _site
from ecodoc.core.waste_agg import transfer_kind
from ecodoc.render import xlsx
from ecodoc.render.xmlutil import el, write_tree
from ecodoc.reports.base import Report

#: префикс файла, который выпускается только черновиком (К1: реквизиты
#: организации не подтверждены — core/org_guard.is_ready_for_clean False;
#: Х-30: показатель протокола наблюдений без результата);
#: тот же, что у генераторов «Разработки» (waste_passport.DRAFT_PREFIX)
DRAFT_PREFIX = "ЧЕРНОВИК_"


def _json_place(what: str, sample: str) -> str:
    from ecodoc.core import places
    return places.json_place(what, sample)


# ── места ввода для пробелов отчёта — словами окна (ЗП-10, GEN9-3) ─────────
# Ключи базы (extra.pek.*, extra.labs, extra.emission_sources) в тексты для
# пользователя не печатаются: где поле в окне есть — его подпись, где нет —
# core/places.json_place(<название настройки>, <образец записи>).

#: поля программы ПЭК в окне (gui renderCommonFields; ключи pek.program_number
#: / program_date)
PROGRAM_PLACE = ("поля «Программа ПЭК: номер» и «Программа ПЭК: дата утверждения» (вкладка "
                 "ОТЧЁТНОСТЬ → Общая → «Программа ПЭК и затраты на ООС»)")
#: pek.air_monitoring[] (max_conc, period)
MONITORING_PLACE = _json_place(
    "результаты наблюдений за атмосферным воздухом",
    '"pek": {"air_monitoring": [{"point_no": "1", "substance": "…", "max_conc": "мг/м³", '
    '"period": "1 раз в квартал"}]}')
#: pek.responsible
RESPONSIBLE_PLACE = _json_place("ответственный за ПЭК",
                                '"pek": {"responsible": "инженер-эколог Фамилия И.О."}')
#: pek.place
TITLE_PLACE = _json_place("населённый пункт для титула отчёта ПЭК", '"pek": {"place": "г. …"}')
#: pek.labs[]
LABS_PLACE = _json_place("перечень лабораторий отчёта ПЭК",
                         '"pek": {"labs": [{"name": "…", "attestation": "…", "address": "…"}]}')
#: extra.labs[] — справочник лабораторий площадки
SITE_LABS_PLACE = _json_place("справочник лабораторий площадки",
                              '"labs": [{"name": "…", "attestation": "…", "address": "…"}]')
#: pek.air_controlled
AIR_CONTROLLED_PLACE = _json_place("перечень ЗВ плана-графика контроля источников",
                                   '"pek": {"air_controlled": ["0301"]}')
#: pek.air_observed
AIR_OBSERVED_PLACE = _json_place("перечень ЗВ плана-графика наблюдений за атмосферным воздухом",
                                 '"pek": {"air_observed": ["0301"]}')
#: pek.allow_empty_conc
ALLOW_EMPTY_PLACE = _json_place("разрешение чистовика с пустой графой 10 таблицы 2.4",
                                '"pek": {"allow_empty_conc": true}')
#: pek.water_letters[]
WATER_LETTERS_PLACE = _json_place(
    "письмо в Росводресурсы о результатах учёта забора / сброса (таблица 3.1)",
    '"pek": {"water_letters": [{"letter": "№ … от …", "authority": "…", '
    '"intake_pollutants_t": "т"}]}')
#: pek.water_observation[]
WATER_OBSERVATION_PLACE = _json_place(
    "письмо о наблюдениях за водными объектами (таблица 3.2)",
    '"pek": {"water_observation": [{"letter": "№ … от …", "authority": "…"}]}')
#: источники выбросов отчётной стадии (extra.emission_sources) — из отчёта
#: об инвентаризации выбросов
INVENTORY_WORDS = "загрузите отчёт об инвентаризации выбросов (вкладка ЗАГРУЗКА)"
#: extra.emission_sources[].kind — тип источника
SOURCE_KIND_PLACE = _json_place("тип источника выбросов (организованный / неорганизованный)",
                                '"emission_sources": [{"number": "0001", '
                                '"kind": "организованный"}]')

#: массовые поля WasteFlow — графы 5–21 таблицы 4.2: если все нули и актов
#: за период нет, строка печатается прочерками, а не нулями «как факт» (К6)
_WASTE_MASS_FIELDS = (
    "accumulated_start", "accumulated_start_nakopl", "generated", "received",
    "processed", "used", "neutralized", "transferred", "transferred_processing",
    "transferred_util", "transferred_neutral", "transferred_storage",
    "transferred_burial", "placed_norm", "placed_over", "placed_storage",
    "placed_burial", "accumulated_end", "accumulated_end_nakopl")


@register
class PEKReport(Report):
    code = "pek"
    title = "Отчёт по ПЭК (форма — Приказ №173/2024, разделы 1–6)"

    # ------------------------------------------------------------------ #
    def _pek(self) -> dict:
        return self.ctx.extra.get("pek", {}) if isinstance(self.ctx.extra, dict) else {}

    # ── реквизиты организации (К1: core/org_guard, общая зона O) ────────
    # Страж сам находит тексты площадки по базе (workspace.site_dir_of —
    # extra.site_dir / site_name + ИНН), поэтому texts не передаются; каждая
    # из трёх функций зовётся один раз на отчёт (кэш на экземпляре).
    # ЗБ-55: сбой стража (повреждённый кэш текстов площадки, ошибка в
    # org_guard) отчёт не роняет и в «проблем нет» не превращается — функции
    # org_guard.checked_* возвращают блокирующую запись check='error' (поле
    # org_guard.GUARD_FIELD — не реквизит, прочерков не даёт): отчёт только
    # ЧЕРНОВИК_, причина в gaps() и в пометке на титуле / в <Черновик> XML.
    def _requisite_problems(self) -> list[dict]:
        if getattr(self, "_req_problems", None) is None:
            from ecodoc.core import org_guard
            self._req_problems = org_guard.checked_problems(self.ctx)
        return self._req_problems

    def _requisite_gaps(self) -> list[str]:
        if getattr(self, "_req_gaps", None) is None:
            from ecodoc.core import org_guard
            self._req_gaps = org_guard.checked_gaps(self.ctx)
        return self._req_gaps

    def _requisite_draft_reasons(self) -> list[str]:
        """Причины черновика по реквизитам организации (К1): org_guard.
        is_ready_for_clean — «чужое» или расхождение с выпиской НВОС /
        карточкой реквизитов; сбой стража — «страж реквизитов: проверка не
        выполнена (…)» (ЗБ-55). Пустые поля чистовик не блокируют: прочерк +
        пробел в gaps()."""
        if getattr(self, "_req_draft", None) is None:
            from ecodoc.core import org_guard
            self._req_draft = org_guard.checked_reasons(self.ctx)
        return self._req_draft

    def _monitoring_draft_reasons(self) -> list[str]:
        """Причины черновика по таблице 2.4 (Х-30): показатель протокола
        наблюдений без результата (_monitoring_blockers) — пусто, если таких
        нет либо чистовик с пустой ячейкой разрешён (extra.pek.
        allow_empty_conc)."""
        return _monitoring_blockers(self._pek())

    def _no_code_draft_reasons(self) -> list[str]:
        """Причина черновика «объект не поставлен на учёт НВОС» (ЗП-5, П4-R4):
        отчёт ПЭК подаётся в ЛКПП по объекту НВОС, а кода нет ни у одного
        объекта базы (или объектов нет) — правило и текст общие с декларацией
        о плате, core/nvos.no_code_reason(ctx, "pek"). Раньше базы объектов А и
        В выходили чистовиком с пустым <Код> и «Код объекта» «-»."""
        from ecodoc.core import applicability, nvos
        why = nvos.no_code_reason(self.ctx, "pek")
        if not why:
            # ЗП-6, OBJUI-6: на учёте только IV (или без категории), а объект
            # I–III категории — без кода: тоже ЧЕРНОВИК_ (умолчание В-068), не
            # чистовик по учтённому офису и не «не требуется»
            why = applicability.pek_unregistered_reason(self.ctx)
        return [why] if why else []

    def _objects(self) -> list:
        """Объекты отчёта (ЗП-6, H-2): на учёте НВОС (nvos.registered_objects —
        код проходит is_valid), как у декларации о плате (П4-15). Только они —
        в <ОбъектыНВОС>, на титуле и в «Наименование / Адрес / Код / Категория
        объекта» таблицы 1.1. Раньше — ctx.objects: объект без кода рядом с
        учтённым давал чистовик с пустым <Код/> и «Код объекта» «; 40-…». Ни
        одного на учёте — все объекты базы, как раньше (отчёт и так ЧЕРНОВИК_
        с причиной no_code_reason; титул называет объект). Объект площадки на
        учёте без своего адреса — с адресом площадки, взятым у объекта той же
        площадки без кода (РНС; core/applicability.report_objects)."""
        return _site.objects(self.ctx, allow_legal="address" not in self._hidden())

    def draft_reasons(self) -> list[str]:
        """Почему отчёт выходит только как ЧЕРНОВИК_ (пусто — чистовик
        допустим): первой — объект не поставлен на учёт НВОС (П4-R4,
        _no_code_draft_reasons); реквизиты организации не подтверждены (К1,
        _requisite_draft_reasons) и/или у показателя протокола наблюдений за
        воздухом нет результата (Х-30, _monitoring_draft_reasons; умолчание
        снимается ключом extra.pek.allow_empty_conc); код ФККО записан в
        перечне дважды с одинаковыми данными или с разными классами опасности
        (_same_code_draft_reasons — правило 2-ТП (отходы)). Остальные пробелы
        (пустые поля карточки, нет ответственного, нет лаборатории) чистовик
        не блокируют: прочерк + пробел в gaps()."""
        return (self._no_code_draft_reasons() + self._requisite_draft_reasons()
                + self._monitoring_draft_reasons() + self._same_code_draft_reasons())

    def _merged_wastes(self) -> tuple[list, list[dict]]:
        """Строки таблицы 4.2 и XML <Отходы> — строка на вид отхода (код ФККО):
        записи одного кода сводятся тем же правилом, что в 2-ТП (отходы)
        (core/waste_agg.merge_same_code: суммы граф, дубли без удвоения, класс
        по коду). До ЗП-9 код двух записей печатался двумя строками в
        чистовике (масса дубля удвоена)."""
        from ecodoc.core.waste_agg import merge_same_code
        return merge_same_code(self.ctx.wastes or [])

    def _same_code_draft_reasons(self) -> list[str]:
        """Записи-дубли с движением и разные классы опасности в записях одного
        кода ФККО — причины ЧЕРНОВИК_ теми же словами, что у 2-ТП (отходы)."""
        from ecodoc.core.waste_agg import same_code_draft_reasons
        return same_code_draft_reasons(self._merged_wastes()[1])

    def _blocked(self) -> set[str]:
        """Поля карточки, которые в документ не идут (прочерк в 1.1, пусто в
        XML): записи org_guard с blocking=True. Наименование печатается всегда
        — без него титул и 1.1 нечитаемы, а документ и так ЧЕРНОВИК_."""
        return {p["field"] for p in self._requisite_problems()
                if p.get("blocking") and p["field"] != "name"}

    def _placeholders(self) -> set[str]:
        """Поля карточки, в которых вместо значения заглушка («[Ф.И.О.]»,
        «не указано», образец телефона — записи org_guard с check=
        'placeholder', правило sanitize_records.placeholder_problem). Заглушка
        — не данные: в документ не идёт (линия подписи на титуле, прочерк в
        1.1, пусто в XML), как в программе ПЭК, инвентаризации выбросов и НДВ;
        чистовик она не блокирует — пробел «заглушка вместо значения» уже
        есть в gaps() (ЗБ-1: «_______________ / [Ф.И.О.]» на титуле и
        «Генеральный директор [Ф.И.О.]» в 1.1 чистовика)."""
        return {p["field"] for p in self._requisite_problems()
                if p.get("check") == "placeholder" and p["field"] != "name"}

    def _hidden(self) -> set[str]:
        """Поля карточки, которые не печатаются: «чужое» / расхождение
        (_blocked, документ — ЧЕРНОВИК_) и заглушки (_placeholders, чистовик)."""
        return self._blocked() | self._placeholders()

    def _head_fio(self) -> str:
        """ФИО подписанта для титула и стр. 3 таблицы 1.1: Organization.
        head_fio (у ИП без director_name — из наименования). ФИО из документа
        другого лица (К1, blocking) не печатается; заглушка вместо ФИО — не
        ФИО: у ИП подписант тогда берётся из наименования (как при пустом
        director_name), у ЮЛ — пусто (линия подписи / прочерк + gap)."""
        o = self.ctx.organization
        if "director_name" in self._blocked():
            return ""
        if "director_name" in self._placeholders():
            view = copy.copy(o)
            view.director_name = ""
            return view.head_fio
        return o.head_fio

    def _out_path(self, out_path: Path) -> Path:
        """Путь файла: при причинах черновика (draft_reasons: блокирующие
        проблемы реквизитов, показатель протокола наблюдений без результата)
        — только с префиксом ЧЕРНОВИК_ (как у генераторов «Разработки»);
        вызывающий (GUI, пакет к подаче, тесты) получает фактический путь."""
        out_path = self._ensure_dir(out_path)
        if self.draft_reasons() and not out_path.name.startswith(DRAFT_PREFIX):
            out_path = out_path.with_name(DRAFT_PREFIX + out_path.name)
        return out_path

    def validate(self) -> list[Issue]:
        issues: list[Issue] = _site.issues(self.ctx, allow_legal="address" not in self._hidden())
        o = self.ctx.organization
        if not o.inn:
            issues.append(Issue("error", "ИНН", "не указан ИНН"))
        if not o.name:
            issues.append(Issue("error", "наименование", "не указано наименование организации"))
        if not self.ctx.period.year:
            issues.append(Issue("error", "период", "не указан отчётный год"))
        if not self.ctx.objects:
            issues.append(Issue("error", "объекты", "ПЭК сдаётся по объектам I–III категории — добавьте объект НВОС"))
        # П4-R4: ни одного объекта на учёте НВОС — отчёт только ЧЕРНОВИК_
        for why in self._no_code_draft_reasons():
            issues.append(Issue("warning", "черновик",
                                f"{why} — отчёт выпускается только как {DRAFT_PREFIX}"))
        # ЗП-6, H-2: объект без кода рядом с объектом на учёте в отчёт не идёт
        from ecodoc.core import nvos
        reg = nvos.registered_objects(self.ctx)
        if reg and not self._no_code_draft_reasons():       # иначе объект уже назван в причине
            from ecodoc.core.applicability import _object_label
            skipped = [ob for ob in self.ctx.objects if not any(ob is x for x in reg)]
            if skipped:
                issues.append(Issue("warning", "объекты",
                                    "без кода НВОС: " + ", ".join(f"«{_object_label(ob)}»" for ob in skipped)
                                    + " — в отчёт ПЭК только после постановки на учёт (сначала "
                                      "заявка); в отчёте — объекты на учёте"))
        # К1: карточка организации против выписки НВОС / карточки реквизитов /
        # документов других лиц (core/org_guard); блокирующее — ЧЕРНОВИК_
        for g in self._requisite_gaps():
            issues.append(Issue("warning", "реквизиты", g))
        reasons = self._requisite_draft_reasons()
        if reasons:
            # прочерком идут поля с блокирующей записью; запись о сбое стража
            # (ЗБ-55) — не поле: реквизиты тогда печатаются как в карточке
            from ecodoc.core.org_guard import GUARD_FIELD
            dashed = self._blocked() - {GUARD_FIELD}
            issues.append(Issue("warning", "черновик",
                                "реквизиты организации не подтверждены — отчёт "
                                f"выпускается только как {DRAFT_PREFIX}"
                                + (" (в таблице 1.1 и XML эти поля прочерком)" if dashed else "")
                                + ": " + "; ".join(reasons)))
        # В4/К1: должность подписанта — только по данным (org_guard.
        # head_title_for: ОПФ наименования, документ, выписка ЕГРЮЛ в базе);
        # пусто при известном ФИО — в 1.1 стр. 3 одно ФИО, «Генеральный
        # директор» из умолчания карточки не печатается, пробел здесь
        from ecodoc.core import org_guard
        if self._head_fio() and not org_guard.head_title_for(self.ctx):
            issues.append(Issue("warning", "руководитель",
                                "должность руководителя по данным не определена (ОПФ в "
                                "наименовании не распознана, в карточке — умолчание формы) "
                                "— в таблице 1.1 стр. 3 только ФИО; укажите должность в "
                                "карточке организации или загрузите выписку ЕГРЮЛ"))
        # ФИО руководителя в родительном падеже: на титуле и в 1.1 — как в
        # карточке (молча не меняется), пробел — общим правилом падежа
        from ecodoc.core import approver
        fio_gap = approver.head_fio(self.ctx, "в отчёте", self._head_fio(), card=True)[1]
        if fio_gap:
            issues.append(Issue("warning", "руководитель", fio_gap))
        # категорию пишут как «III», «3», «III категория» — сравнение сырых
        # строк не срабатывало, и предупреждение не показывалось никогда
        from ecodoc.calendar.engine import category_of
        cats = {category_of(ob) for ob in self._objects()}      # ЗП-6, H-2: по учётным
        cats.discard("")
        from ecodoc.core.applicability import pek_unregistered_reason
        if cats and cats == {"IV"} and not pek_unregistered_reason(self.ctx):
            issues.append(Issue("warning", "категория", "для объектов только IV категории отчёт ПЭК не требуется"))
        pek = self._pek()
        if not pek.get("program_number") and not pek.get("program_date"):
            issues.append(Issue("warning", "программа",
                                f"нет сведений о программе ПЭК — заполните {PROGRAM_PLACE}"))
        if not (pek.get("air_monitoring") or pek.get("results")):
            issues.append(Issue("warning", "результаты",
                                "нет результатов наблюдений за атмосферным воздухом — "
                                "таблица 2.4 будет с прочерками; подгрузите протоколы КХА "
                                f"как исходники (вкладка ЗАГРУЗКА) либо {MONITORING_PLACE}"))
        # данных для части таблиц бланка в модели нет вовсе — пользователю
        # нужно знать, ЧТО внести, иначе прочерк в отчёте выглядит как «нет
        # данных» и отчёт уйдёт с пустыми обязательными таблицами
        if not _responsible(pek)["text"]:
            # номер раздела программы — по её фактическому составу (Х-28)
            issues.append(Issue("warning", "ответственный",
                                "нет ответственного за ПЭК (" + _staff_section(self.ctx)
                                + ": «инженер-эколог Фамилия И.О.»; " + RESPONSIBLE_PLACE
                                + ") — таблица 1.1 стр. 4 и блок исполнителя на титуле"))
        if not _place(self.ctx, pek, allow_legal="address" not in self._hidden()):
            issues.append(Issue("warning", "место составления",
                                "не определён населённый пункт для титула (выводится из "
                                "адреса объекта НВОС или организации; " + TITLE_PLACE + ")"))
        # ПЛ-23: тот же перечень, что в программе ПЭК (pek_program.labs)
        labs = _lab_rows(self.ctx, pek)
        if not labs:
            issues.append(Issue("warning", "лаборатория",
                                "нет сведений об испытательной лаборатории (наименование, "
                                "адрес, реквизиты аттестата аккредитации) — таблица 1.3; "
                                "загрузите протоколы испытаний лаборатории (вкладка ЗАГРУЗКА) "
                                f"либо {LABS_PLACE}"))
        for g in _lab_address_gaps(labs, pek):
            issues.append(Issue("warning", "лаборатория", g))
        rows22 = _control_rows(self.ctx, pek)
        # ПЛ-155: ИЗАВ без определённого типа (air_inventory.source_org → None)
        untyped = _untyped_control_gap(rows22)
        if untyped:
            issues.append(Issue("warning", "источники выбросов", untyped))
        # отрицательная масса — пробел, а не вычитание (Х-93 п. 1, Х-99): те же
        # записи и слова, что у инвентаризации, НДВ и программы ПЭК
        neg_gap = _negative_gap(self.ctx, rows22)
        if neg_gap:
            issues.append(Issue("warning", "выбросы", neg_gap))
        has_air = any(p.medium == Medium.AIR for p in self.ctx.pollutants)
        if has_air and not rows22:
            issues.append(Issue("warning", "источники выбросов",
                                "нет источников выбросов отчётной стадии — таблица 2.2 будет "
                                f"с прочерками; {INVENTORY_WORDS}"))
        # в строке факт без значения хранится прочерком «-» (так печатается)
        if rows22 and not any(r["fact"] not in ("", "-", None) for r in rows22):
            issues.append(Issue("warning", "контроль источников",
                                "у источников выбросов нет фактических г/с за отчётный год "
                                "(результатов инструментальных замеров с датой отбора проб — "
                                "протоколов контроля источников) — в графе 8 таблицы 2.2 "
                                "прочерк, в примечании «расчётный метод»"))
        # К2: XML <Выбросы> — сводка инвентаризации (_air_rows); чем она
        # отличается от вкладки ВЫБРОСЫ — пробелы теми же словами, что у
        # инвентаризации (air_inventory.gaps), чтобы эколог видел одно и то
        # же в обоих документах
        if has_air and _construction_without_izav(self.ctx, rows22):
            issues.append(Issue("warning", "выбросы",
                                "нет ИЗАВ отчётной стадии («строительство») с веществами — "
                                "выбросы в отчёт не включены: XML <Выбросы> и таблица 2.1 "
                                "пусты (сводка без источников взяла бы всю вкладку ВЫБРОСЫ "
                                "вместе с веществами эксплуатации, а частичная сумма "
                                "выбросов стройки — не факт); загрузите инвентаризацию "
                                "выбросов стройплощадки (вкладка ЗАГРУЗКА)"))
        notes = _air_notes(self.ctx, rows22)
        if notes["foreign"]:
            codes = {_code(p.get("code")) for p in notes["foreign"]}
            issues.append(Issue("warning", "вещества",
                                "вещества вкладки ВЫБРОСЫ без источника отчётной стадии "
                                "(нет у источников отчётной стадии по инвентаризации "
                                "выбросов) в отчёт (таблица 2.1, XML <Выбросы>) не включены, "
                                "как и в сводку инвентаризации (табл. 1, 4.4.1): "
                                + ", ".join(f"{_code(p.get('code')) or p.get('name')} "
                                            f"«{p.get('name')}» ({_t_xml(p.get('total'))} т)"
                                            for p in notes["foreign"])
                                + " — это вещества другой стадии или сводной таблицы; "
                                  "привяжите их к источнику или удалите из вкладки ВЫБРОСЫ"
                                + ("; 0401 «углеводороды» — сумма распечатки АТП, в отчёт "
                                   "идут её составляющие 2704/2732" if "0401" in codes else "")))
        for r in notes["tab_mass"]:
            issues.append(Issue("warning", "вещества",
                                f"вещество {_code(r['code'])} «{r['name']}» есть в сводке "
                                "выбросов (вкладка ВЫБРОСЫ), но нет у источников отчётной "
                                "стадии по инвентаризации выбросов — в отчёт идёт "
                                f"с массой сводки ({_t_xml(r['t_year'])} т — масса вкладки, "
                                "как в инвентаризации у площадки без стадии); проверьте "
                                "приём инвентаризации"))
        tab_gap = _tab_mass_gap(self.ctx, rows22)
        if tab_gap:
            issues.append(Issue("warning", "выбросы", tab_gap))
        if notes["mismatch"]:
            from ecodoc.development.air_inventory import MISMATCH_NOTE, fmt
            issues.append(Issue("warning", "выбросы",
                                MISMATCH_NOTE + ": " + "; ".join(
                                    f"{m['code']} — по источникам {fmt(m['t_src'])} т/год, "
                                    f"во вкладке ВЫБРОСЫ {fmt(m['t_base'])} т/год"
                                    for m in notes["mismatch"])
                                + " — в XML <Выбросы> идёт Σ по источникам (как в сводке "
                                  "инвентаризации); приведите вкладку ВЫБРОСЫ к сумме по "
                                  "источникам отчётной стадии (ОЧИСТКА базы пересчитывает "
                                  "массы от источников) или исправьте источники"))
        # открытые вопросы о стадии площадки — те же слова, что у документов
        # воздуха (Х-92 п. 1: явная эксплуатация при стадии, выведенной
        # программой; зона B14 ЗП-1)
        from ecodoc.core import sanitize_sources as _ss
        for g in _ss.stage_gaps(self.ctx):
            issues.append(Issue("warning", "стадия площадки", g))
        if has_air and not _controlled_names(self.ctx, pek):
            issues.append(Issue("warning", "план-график",
                                "перечень ЗВ плана-графика контроля источников пуст "
                                "(нет ИЗАВ отчётной стадии с веществами, перечень не задан: "
                                f"{AIR_CONTROLLED_PLACE}) — таблица 2.1 с прочерком"))
        if rows22 and any(r["norm"] in ("", None) for r in rows22):
            issues.append(Issue("warning", "нормативы выбросов",
                                "у части источников нет норматива ПДВ (г/с по проекту НДВ / "
                                "разрешению; для расчётного метода норматив = г/с "
                                "инвентаризации) — графа 7 таблицы 2.2"))
        if not (pek.get("air_observed") or pek.get("air_monitoring")):
            issues.append(Issue("warning", "наблюдения за воздухом",
                                "нет перечня ЗВ плана-графика наблюдений за атмосферным воздухом "
                                "(заполняется из протоколов наблюдений — загрузите их во "
                                f"вкладке ЗАГРУЗКА; либо {AIR_OBSERVED_PLACE}) — таблица 2.3"))
        # Х-30: показатель протокола без значения (приём не определил графу
        # «Фактическое значение» — max_conc пусто, ЗБ-104) — в 2.4 ячейка
        # пустая; без пробела отчёт выглядел заполненным
        for g in _monitoring_gaps(pek):
            issues.append(Issue("warning", "наблюдения за воздухом", g))
        # ПЛ-24: пустая периодичность отбора проб (графа 7 табл. 2.4) —
        # пробел, по строке на пункт; значение не подставляется, чистовик
        # не блокируется (причины черновика — прежние)
        for g in _monitoring_period_gaps(pek):
            issues.append(Issue("warning", "наблюдения за воздухом", g))
        # … и такой отчёт — только ЧЕРНОВИК_: измерение по протоколу есть, а
        # его результата в таблице нет (умолчание; extra.pek.allow_empty_conc
        # оставляет чистовик с пустой ячейкой — решение эколога)
        blockers = self._monitoring_draft_reasons()
        if blockers:
            issues.append(Issue("warning", "черновик",
                                f"у {len(blockers)} показател"
                                f"{'я' if len(blockers) == 1 else 'ей'} протокола наблюдений "
                                "за атмосферным воздухом нет результата измерений — отчёт "
                                f"выпускается только как {DRAFT_PREFIX} (графа 10 таблицы 2.4 "
                                "у них пустая, число не выдумывается); внесите значения "
                                "по протоколу либо разрешите чистовик с пустой ячейкой: "
                                + ALLOW_EMPTY_PLACE))
        for op in _ambiguous_operations(self.ctx):
            issues.append(Issue("warning", "операция акта",
                                f"операция «{op}» в акте/у получателя неоднозначна — в "
                                f"таблицах 4.2 и 4.3 учтена как "
                                f"«{_KIND_LABEL.get(transfer_kind(op), 'не распознано')}»; "
                                "уточните операцию в акте"))
        # строка таблицы 4.2 — вид отхода: записи одного кода сведены (правило
        # и слова 2-ТП (отходы), core/waste_agg); класс записи ≠ 11-й цифре кода
        from ecodoc.core import waste_agg as _wa
        issues.extend(_wa.same_code_issues(self._merged_wastes()[1], what="отчёт"))
        issues.extend(_wa.class_digit_issues(self.ctx.wastes))
        # К6: отход без актов за период и без движения — прочерки, не нули;
        # код акта ≠ код проекта и факт выше норматива — как в программе ПЭК
        winfo = _waste_info(self.ctx)
        blank = [v for v in winfo.values() if v["blank"]]
        if blank:
            year = self.ctx.period.year or "отчётный"
            issues.append(Issue("warning", "отходы без актов",
                                f"по {len(blank)} отход(ам) нет актов/справок о передаче "
                                f"за {year} год (справки-акты, вкладка ОБЪЕКТ → Отходы) и "
                                "движения в базе — в "
                                "таблице 4.2 прочерки, ноль за факт не выдаётся; норматив "
                                "ООС/ПНООЛР — не факт образования: "
                                + ", ".join(f"{v['fkko_fmt']} «{v['name'][:40]}»"
                                            for v in blank)))
        for v in winfo.values():
            for g in v["gaps"]:
                issues.append(Issue("warning", "отходы", g))
        recv = [x for x in ((self.ctx.extra or {}).get("waste_receivers") or [])
                if isinstance(x, dict)]
        for rc in recv:
            if not transfer_kind(str(rc.get("operation", ""))):
                issues.append(Issue("warning", "получатель отходов",
                                    f"у получателя «{rc.get('receiver', '')}» не распознано "
                                    "назначение передачи (операция: утилизация/обезвреживание/"
                                    "захоронение/хранение/обработка) — масса в графах 8–12 "
                                    "таблицы 4.3 не разнесена"))
        has_water = any(p.medium == Medium.WATER for p in self.ctx.pollutants) \
            or bool((self.ctx.extra or {}).get("water"))
        if has_water and not pek.get("water_letters"):
            issues.append(Issue("warning", "учёт воды",
                                "нет реквизитов письма в Росводресурсы о результатах учёта "
                                "забора/сброса (реквизиты письма, орган, масса ЗВ в забранной "
                                f"воде: {WATER_LETTERS_PLACE}) — таблица 3.1"))
        if has_water and not pek.get("water_observation"):
            issues.append(Issue("warning", "наблюдения за водными объектами",
                                "нет реквизитов письма о наблюдениях за водными объектами и их "
                                "водоохранными зонами (реквизиты письма, орган: "
                                f"{WATER_OBSERVATION_PLACE}) — таблица 3.2"))
        if not (self.ctx.pollutants or self.ctx.wastes):
            issues.append(Issue("error", "данные", "нет ни выбросов/сбросов, ни отходов"))
        return issues

    def gaps(self) -> list[str]:
        """Чего не хватает для полного отчёта (как gaps() у генераторов
        «Разработки»): те же предупреждения validate(), одной строкой каждое.
        В тело документа пометки «[требуется: …]» идут только при
        extra.pek.draft=True — иначе прочерк/линия, а пробел здесь."""
        return [i.message for i in self.validate() if i.level == "warning"]

    # ------------------------------------------------------------------ #
    def render_xml(self, out_path: Path) -> Path:
        """XML — те же данные, что в печатной форме; при причинах черновика
        (draft_reasons: неподтверждённые реквизиты — К1, показатель протокола
        наблюдений без результата — Х-30) файл только ЧЕРНОВИК_*.xml с
        элементом <Черновик>."""
        out_path = self._out_path(out_path)
        o = self.ctx.organization
        pek = self._pek()
        resp = _responsible(pek)
        labs = _lab_rows(self.ctx, pek)
        # «чужое» / расхождение (К1) и заглушки («не указано», ЗБ-1) — пусто
        hidden = self._hidden()

        def own(field: str, value):
            return "" if field in hidden else value

        root = etree.Element("ОтчётПЭК", version="0.1", форма=self.code)
        org = el(root, "Организация")
        el(org, "Наименование", o.name)
        el(org, "ИНН", own("inn", o.inn))
        el(org, "КПП", own("kpp", o.kpp))
        el(org, "ОГРН", own("ogrn", o.ogrn))
        el(org, "Адрес", own("address", o.address))
        reasons = self.draft_reasons()
        if reasons:
            el(root, "Черновик", "; ".join(reasons))
        el(root, "ОтчётныйГод", self.ctx.period.year)

        prog = el(root, "ПрограммаПЭК")
        el(prog, "Номер", pek.get("program_number", ""))
        el(prog, "ДатаУтверждения", pek.get("program_date", ""))
        el(prog, "Лаборатория", labs[0]["name"] if labs else pek.get("lab", ""))
        el(prog, "Ответственный", resp["text"])
        el(prog, "Исполнитель", " ".join(x for x in (
            pek.get("executor_position") or resp["position"],
            pek.get("executor_name") or resp["name"]) if x))
        el(prog, "МестоСоставления", _place(self.ctx, pek, allow_legal="address" not in self._hidden()))
        lb = el(root, "Лаборатории")
        for lab in labs:
            x = el(lb, "Лаборатория")
            el(x, "Наименование", lab["name"])
            el(x, "Адрес", lab["address"] if lab["address"] != "-" else "")
            el(x, "Аттестат", lab["certificate"] if lab["certificate"] != "-" else "")

        objs = el(root, "ОбъектыНВОС")
        for ob in self._objects():                  # ЗП-6, H-2: только на учёте
            x = el(objs, "Объект")
            el(x, "Код", ob.code)
            el(x, "Наименование", ob.name)
            el(x, "Категория", ob.category)
            el(x, "Адрес", ob.address)

        # перечни плана-графика (2.1 / 2.3) и контроль источников (2.2) —
        # те же данные, что в печатной форме
        rows22 = _control_rows(self.ctx, pek)
        plan = el(root, "ПланГрафикКонтроля")
        for n in _controlled_names(self.ctx, pek):
            el(plan, "Вещество", n)
        obs = el(root, "ПланГрафикНаблюдений")
        for n in _observed_names(pek):
            el(obs, "Вещество", n)
        ctrl = el(root, "КонтрольИсточников")
        for r in rows22:
            x = el(ctrl, "Строка", источник=r["number"])
            el(x, "Источник", r["name"])
            el(x, "Вещество", r["substance"])
            el(x, "Норматив", r["norm"])
            el(x, "Факт", r["fact"])
            el(x, "Превышение", r["ratio"])
            el(x, "ДатаОтбора", r["date"])
            el(x, "СлучаевПревышения", r["exceed_cases"])
            el(x, "Примечание", r["note"])

        # вещества — сводка инвентаризации (air_inventory.substance_totals,
        # К2): тот же перечень и те же т/год суммой по источникам отчётной
        # стадии, что в табл. 1 инвентаризации, НДВ и программе ПЭК; у
        # стройплощадки без ИЗАВ отчётной стадии — пусто (проба B);
        # расхождения с вкладкой ВЫБРОСЫ — в gaps() (_air_notes)
        air = el(root, "Выбросы")
        for r in _air_rows(self.ctx, rows22):
            x = el(air, "Вещество", код=_code(r["code"]))
            el(x, "Наименование", r["name"])
            el(x, "МассаВсего", _t_xml(r["t_year"]))
        water = el(root, "Сбросы")
        for p in (x for x in self.ctx.pollutants if x.medium == Medium.WATER):
            x = el(water, "Вещество", код=_code(p.code))
            el(x, "Наименование", p.name)
            el(x, "МассаВсего", _tot(p))

        # отходы — как в таблице 4.2: у отхода без актов за период и без
        # движения массы пустые (К6, ноль — не факт) и атрибут акты="нет";
        # примечания (код акта, факт выше норматива) — те же, что под 4.2
        from ecodoc.core.waste_agg import norm_fkko
        winfo = _waste_info(self.ctx)
        waste = el(root, "Отходы")
        for w in self._merged_wastes()[0]:          # строка — вид отхода (код ФККО)
            info = winfo.get(norm_fkko(w.fkko_code), {})
            blank = bool(info.get("blank"))
            x = el(waste, "Отход", фкко=w.fkko_code, класс=w.hazard_class,
                   акты="нет" if blank else None)
            el(x, "Наименование", w.name)

            def mass(value):
                return "" if blank else value

            el(x, "Образовано", mass(w.generated))
            el(x, "Передано", mass(w.transferred))
            # разбивка «передано по целям» — та же, что в графах 12–16
            # таблицы 4.2 (и в графах 8–12 таблицы 4.3 у получателей)
            el(x, "ПереданоОбработка", mass(w.transferred_processing))
            el(x, "ПереданоУтилизация", mass(w.transferred_util))
            el(x, "ПереданоОбезвреживание", mass(w.transferred_neutral))
            el(x, "ПереданоХранение", mass(w.transferred_storage))
            el(x, "ПереданоЗахоронение", mass(w.transferred_burial))
            el(x, "Размещено", mass(D(w.placed_norm) + D(w.placed_over)))
            for note in info.get("notes") or []:
                el(x, "Примечание", note)
        recv_el = el(root, "Получатели")
        for rc in self._receivers():
            x = el(recv_el, "Получатель", фкко=str(rc.get("fkko", "")))
            el(x, "Наименование", rc.get("receiver", ""))
            el(x, "ИНН", rc.get("inn", ""))
            el(x, "Операция", rc.get("operation", ""))
            el(x, "Назначение", _KIND_LABEL.get(
                transfer_kind(str(rc.get("operation", ""))), ""))
            el(x, "Масса", rc.get("mass", rc.get("quantity", "")))

        res = el(root, "РезультатыНаблюдений")
        for r in pek.get("results", []):
            x = el(res, "Наблюдение")
            el(x, "Точка", r.get("point", ""))
            el(x, "Показатель", r.get("substance", ""))
            el(x, "План", r.get("plan", ""))
            el(x, "Факт", r.get("fact", ""))
            el(x, "Превышение", "да" if r.get("exceed") else "нет")

        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        ppp = el(root, "ПобочныеПродуктыПроизводства")  # Раздел 5
        for p in e.get("ppp", []):
            x = el(ppp, "ППП")
            el(x, "Наименование", p.get("name", ""))
            el(x, "Образовано", p.get("formed", ""))
            el(x, "Использовано", p.get("used", ""))
        soil = el(root, "ИскусственныеГрунтыТКО")  # Раздел 6 (с 2025)
        for s in e.get("artificial_soil", []):
            x = el(soil, "Грунт")
            el(x, "Наименование", s.get("name", ""))
            el(x, "Образовано", s.get("formed", ""))

        write_tree(root, out_path)
        return out_path

    # ------------------------------------------------------------------ #
    def render_print(self, out_path: Path) -> Path:
        """Печать по структуре Приказа Минприроды № 173 от 15.03.2024:
        Титул + таблицы 1.1–6.2 (общие сведения / воздух / вода / отходы /
        побочные продукты производства / искусственные грунты из ТКО)."""
        out_path = self._out_path(out_path)
        wb = xlsx.new_workbook()
        self._title(wb)
        self._sect1(wb)
        self._sect2_air(wb)
        self._sect3_water(wb)
        self._sect4_waste(wb)
        self._sect5_ppp(wb)
        self._sect6_soil(wb)
        return xlsx.save(wb, out_path)

    def _title(self, wb):
        o = self.ctx.organization
        pek = self._pek()
        ws = wb.create_sheet("Титул")
        ws.column_dimensions["A"].width = 40
        ws.column_dimensions["B"].width = 56
        # титул бланка (№ 173 и принятый отчёт): гриф приложения, подпись
        # руководителя (в бланке это просто строка подписи — грифа
        # «УТВЕРЖДАЮ» в форме нет), «Отчет / (ФИО ИП или наименование ЮЛ) /
        # об организации ... контроля на / (полное наименование объекта) /
        # за ___ год», исполнитель, место и год. Реквизитов организации
        # (адрес, телефон) на титуле нет — они в таблице 1.1, дублировать
        # их на титуле бланк не предусматривает.
        # объект — как в выписке НВОС (objects[].name заполняется из
        # выписки); исполнитель — ответственный за ПЭК из раздела программы
        # об ответственных (pek.responsible), явные executor_* главнее; место —
        # город объекта НВОС (pek.place главнее)
        obj_name = "; ".join(x.name or x.code for x in self._objects()) or ""
        resp = _responsible(pek)
        exec_pos = pek.get("executor_position") or resp["position"] \
            or _req(pek, "должность исполнителя") or "___________________________"
        exec_name = pek.get("executor_name") or resp["name"] \
            or _req(pek, "ФИО исполнителя (ответственный за ПЭК)") \
            or "___________________"
        place = _place(self.ctx, pek, allow_legal="address" not in self._hidden()) or _req(pek, "место составления") \
            or "____________________"
        # ФИО подписанта — Organization.head_fio (у ИП без director_name — из
        # наименования); ФИО из документа другого лица (org_guard, К1) и
        # заглушка «[Ф.И.О.]» (ЗБ-1) не печатаются — линия для рукописного
        # заполнения, пробел в gaps()
        fio = self._head_fio()
        rows: list[tuple[str, str]] = []
        # К1, Х-30: черновик помечен и в теле, не только именем файла (как у
        # генераторов «Разработки»; И3 ревизии — черновик без пометки в теле
        # выглядит чистовиком); причины — те же, что в gaps()
        marks = list(self._no_code_draft_reasons())     # П4-R4: нет кода НВОС
        if self._requisite_draft_reasons():
            marks.append("реквизиты организации не подтверждены: "
                         + "; ".join(self._requisite_draft_reasons()))
        if self._monitoring_draft_reasons():
            marks.append("нет результатов наблюдений за атмосферным воздухом: "
                         + "; ".join(self._monitoring_draft_reasons()))
        marks += self._same_code_draft_reasons()        # перечень отходов (табл. 4.2)
        if marks:
            rows.append(("ЧЕРНОВИК — " + "; ".join(marks), ""))
        rows += [
            ("Приложение к приказу Минприроды России от 15.03.2024 № 173", ""),
            ("(в действующей редакции)", ""),
            ("Экз. №", pek.get("copy_no", "1")),
            ("", ""),
            ("Руководитель юридического лица (уполномоченное должностное лицо) "
             "или индивидуальный предприниматель", ""),
            ("_______________ / " + (fio or "___________________"),
             "(подпись / ФИО)"),
            ("«____» __________ 20___ г.", ""),
            ("М. П. (при наличии)", ""),
            ("", ""),
            ("ОТЧЁТ", ""),
            (o.name or "___________________",
             "(ФИО индивидуального предпринимателя или наименование "
             "юридического лица)"),
            ("об организации и о результатах осуществления производственного "
             "экологического контроля на", ""),
            (obj_name or "___________________",
             "(полное наименование объекта, оказывающего негативное "
             "воздействие на окружающую среду)"),
            (f"за {self.ctx.period.year or '____'} год", ""),
            # блок исполнителя и строка «место, год» — обязательные элементы
            # титула бланка (есть и в ф. № 261, и в № 173); без блока
            # исполнителя распечатанный титул нельзя подписать и сдать.
            # Значения без источника в модели — из extra.pek по понятным
            # ключам, иначе линии для рукописного заполнения.
            ("", ""),
            ("Исполнитель, ответственный за подготовку отчёта", ""),
            (exec_pos, "(должность)"),
            ("_______________ / " + exec_name, "(подпись / ФИО)"),
            ("", ""),
            (f"{place}, {self.ctx.period.year or '____'}",
             "(место нахождения (город, населенный пункт), год)"),
        ]
        for i, (k, v) in enumerate(rows, 1):
            a = ws.cell(row=i, column=1, value=k)
            b = ws.cell(row=i, column=2, value=v)
            if k == "ОТЧЁТ" or k.startswith("об организации"):
                a.font = xlsx.BOLD
            # подстрочники бланка «(подпись)», «(должность)» — курсивом,
            # как набраны в принятых отчётах
            if isinstance(v, str) and v.startswith("("):
                b.font = Font(italic=True)

    def _sect1(self, wb):
        """Раздел 1 формы: таблицы 1.1 (общие сведения), 1.2 (технологии),
        1.3 (лаборатории).

        Реквизитный состав таблицы 1.1 — по принятому отчёту пользователя
        (в № 173 таблица сохранена): наименование, адрес, руководитель,
        ответственные за ПЭК, ИНН, ОГРН и четыре строки об объекте НВОС.
        Раньше вместо этого печатался самодельный список объектов, и
        ИНН/ОГРН/руководитель не попадали в отчёт вовсе."""
        o = self.ctx.organization
        pek = self._pek()
        ws = wb.create_sheet("Раздел 1")
        xlsx.widths(ws, {"A": 8, "B": 46, "C": 34, "D": 28, "E": 34})
        # названия разделов и таблиц — дословно по № 173: по ним ЛК РПН и
        # проверяющий опознают таблицы, сокращать нельзя
        xlsx.merge(ws, "A1:E1", "1. Общие сведения об организации и о "
                   "результатах осуществления производственного "
                   "экологического контроля", bold=True, border=False)

        # ── Таблица 1.1: реквизитник «№ | наименование данных | данные» ─
        xlsx.merge(ws, "A3:E3", "Таблица 1.1. Общие сведения", bold=True,
                   border=False)
        xlsx.header_row(ws, 4, ["№ п/п", "Наименование данных", "Данные"])
        _num_row(ws, 5, 3)
        objs = self._objects()                      # ЗП-6, H-2: только на учёте
        # стр. 3: должность — org_guard.head_title_for (ИП → «Индивидуальный
        # предприниматель»; «Генеральный директор» только по ОПФ/документу,
        # не из умолчания карточки), ФИО — head_fio; телефон/e-mail/ФИО из
        # документа другого лица (blocking) и заглушки вместо значений
        # («[Ф.И.О.]», «не указано», образец телефона — ЗБ-1) не печатаются —
        # прочерк + gaps()
        from ecodoc.core import org_guard
        hidden = self._hidden()
        fio = self._head_fio()
        head = org_guard.head_title_for(self.ctx) if fio else ""
        director = ", ".join(x for x in (
            f"{head} {fio}".strip() if fio else "",
            "" if "phone" in hidden else o.phone,
            "" if "email" in hidden else o.email) if x)

        def own(field: str, value):
            return "-" if field in hidden else value

        missing = "—" if len(objs) > 1 else ""
        rows11 = [
            ("Полное (сокращённое) наименование юридического лица или "
             "фамилия, имя, отчество индивидуального предпринимателя", o.name),
            ("Место нахождения (адрес)", own("address", o.address)),
            ("Руководитель (фамилия, имя, отчество, телефон, адрес "
             "электронной почты)", director),
            # стр. 4 = раздел программы ПЭК об ответственных за ПЭК (V; при
            # ППП — VI, при ППП и искусственных грунтах — VII: _staff_section,
            # Х-28): подразделение (pek.unit) и ответственное лицо
            # (pek.responsible — «инженер-эколог Фамилия И.О.»); нет в базе —
            # прочерк (пометка только при draft)
            ("Подразделения и (или) должностные лица, отвечающие за "
             "осуществление производственного экологического контроля",
             _responsible(pek)["text"]
             or _req(pek, f"ответственный за ПЭК ({_staff_section(self.ctx)})")),
            ("ИНН", own("inn", o.inn)),
            ("ОГРН", own("ogrn", o.ogrn)),
            ("Наименование объекта, оказывающего негативное воздействие "
             "на окружающую среду", "; ".join(x.name or o.name for x in objs)),
            ("Адрес места нахождения объекта",
             "; ".join(x.address or missing for x in objs)),
            ("Код объекта", "; ".join(x.code or missing for x in objs)),
            ("Категория объекта", "; ".join(x.category or missing for x in objs)),
        ]
        r = 6
        for n, (k, v) in enumerate(rows11, 1):
            xlsx.data_row(ws, r, [n, k, v or "-"])
            r += 1

        # ── Таблица 1.2: применяемые технологии ──────────────────────
        r += 1
        r = _table(ws, r, "Таблица 1.2. Сведения о применяемых на объекте "
                   "технологиях",
                   ["№ п/п",
                    ("Структурное подразделение (площадка, цех или другое)",
                     ["Номер", "Наименование"]),
                    "Наименование технологии",
                    "Соответствие наилучшей доступной технологии"],
                   pek.get("technologies"),
                   ["workshop_no", "workshop", "technology", "bat"])

        # ── Таблица 1.3: испытательные лаборатории ───────────────────
        # перечень программы ПЭК (pek_program.labs, ПЛ-23): pek.labs →
        # иначе справочник площадки extra.labs вместе с лабораториями
        # протоколов (extra.lab_results); старый одностроковый ключ
        # pek.lab («ООО Лаб (RA.RU.21XX)») разбирается на графы
        labs = _lab_rows(self.ctx, pek)
        r += 1
        _table(ws, r, "Таблица 1.3. Сведения о собственных и (или) привлекаемых "
               "испытательных лабораториях (центрах), аккредитованных в "
               "соответствии с законодательством Российской Федерации об "
               "аккредитации в национальной системе аккредитации",
               ["№ п/п",
                "Наименование собственных и (или) привлекаемых испытательных "
                "лабораторий (центров)",
                "Адрес собственных и (или) привлекаемых испытательных "
                "лабораторий (центров)",
                "Реквизиты аттестата аккредитации собственных и (или) "
                "привлекаемых испытательных лабораторий (центров)"],
               labs, ["name", "address", "certificate"])

    def _sect2_air(self, wb):
        """Раздел 2 формы: таблицы 2.1–2.6 (составы граф — по № 173 и
        принятому отчёту).

        2.1 и 2.3 в бланке — ПЕРЕЧНИ веществ из планов-графиков (2 графы:
        № п/п и наименование), а не сводки норматив/факт. 2.2 — результаты
        контроля источников по 12 графам с двухъярусной шапкой; превышение
        в раз (гр. 9) считается как гр. 8 / гр. 7. Таблицы 2.4–2.6 без
        данных печатаются с шапкой и прочерками — как незаполненные
        таблицы в принятых отчётах."""
        ws = wb.create_sheet("Раздел 2 (воздух)")
        pek = self._pek()
        xlsx.widths(ws, {"A": 8, "B": 14, "C": 26, "D": 12, "E": 26, "F": 30,
                         "G": 16, "H": 14, "I": 16, "J": 14, "K": 18, "L": 22,
                         "M": 14, "N": 14, "O": 20})
        xlsx.merge(ws, "A1:L1", "2. Сведения о результатах осуществления "
                   "производственного экологического контроля в области "
                   "охраны атмосферного воздуха", bold=True, border=False)

        # ── 2.1 перечень ЗВ плана-графика контроля источников ────────
        # = план-график программы ПЭК (pek_program.plan_air: ИЗАВ отчётной
        # стадии), явный перечень pek.air_controlled главнее
        controlled = _controlled_names(self.ctx, pek)
        r = _table(ws, 3, "Таблица 2.1. Перечень загрязняющих веществ, "
                   "включенных в план-график контроля стационарных "
                   "источников выбросов",
                   ["№ п/п", "Наименование загрязняющего вещества"],
                   [{"name": n} for n in controlled], ["name"])

        # ── 2.2 результаты контроля стационарных источников (12 граф) ─
        # те же ИЗАВ, что в программе (air_inventory.sources — отчётная
        # стадия: у стройплощадки без 0001/6001–6004 будущего здания);
        # гр. 7 — норматив, гр. 8 — факт только при измерении/расчёте за
        # отчётный год, иначе примечание «расчётный метод»
        r += 1
        xlsx.merge(ws, f"A{r}:L{r}", "Таблица 2.2. Результаты контроля "
                   "стационарных источников выбросов загрязняющих веществ "
                   "в атмосферный воздух", bold=True, border=False)
        r = _header(ws, r + 1, T22_HEADERS)
        _num_row(ws, r, 12)
        r += 1
        # гр. 7–9, 11 — числовые ячейки (В14), номер ИЗАВ (гр. 4) — текст
        rows22 = _control_rows(self.ctx, pek)
        for n, row in enumerate(rows22, 1):
            xlsx.data_row(ws, r, [
                n, row["workshop_no"], row["workshop"], str(row["number"]),
                row["name"], row["substance"], _num_cell(row["norm"]),
                _num_cell(row["fact"]), _num_cell(row["ratio"]), row["date"],
                _num_cell(row["exceed_cases"]), row["note"]])
            r += 1
        if not rows22:
            xlsx.data_row(ws, r, ["-"] * 12)
            r += 1
            hint = _req(pek, "источники выбросов отчётной стадии — загрузите "
                             "инвентаризацию выбросов во вкладке ВЫБРОСЫ")
            if hint:
                xlsx.cell(ws, f"A{r}", hint, border=False, italic=True,
                          align="left")
                r += 1

        # ── 2.3 перечень ЗВ плана-графика наблюдений за воздухом ─────
        # в бланке это ПЕРЕЧЕНЬ (2 графы), а не результаты; результаты —
        # таблица 2.4. Перечень — из программы ПЭК (air_observed), иначе
        # из самих наблюдений (air_monitoring — из протоколов мониторинга)
        monitoring = _monitoring_rows(pek)
        observed = _observed_names(pek)
        r += 1
        r = _table(ws, r, "Таблица 2.3. Перечень загрязняющих веществ, "
                   "включенных в план-график проведения наблюдений за "
                   "загрязнением атмосферного воздуха",
                   ["№ п/п", "Наименование загрязняющего вещества"],
                   [{"name": n} for n in observed], ["name"])

        # ── 2.4–2.6 наблюдения / квоты — состав граф по бланку ───────
        r += 1
        r = _table(ws, r, "Таблица 2.4. Результаты наблюдений за загрязнением "
                   "атмосферного воздуха",
                   ["№ п/п",
                    ("Пункт наблюдения", ["Номер", "Адрес", "Координаты"]),
                    "Наименование загрязняющего вещества",
                    "Количество полных месяцев, охваченных фактическими "
                    "наблюдениями",
                    "Периодичность отбора проб атмосферного воздуха",
                    "Количество случаев нарушений периодичности отбора проб "
                    "за год (с указанием дат нарушений)",
                    "Среднегодовая концентрация загрязняющего вещества, мг/м3",
                    "Максимальная концентрация загрязняющего вещества, мг/м3",
                    "ПДКм.р., мг/м3", "ПДКс.с., мг/м3",
                    ("Процент случаев превышения ПДК", ["≤10 ПДК", ">10 ПДК"]),
                    "Примечание"],
                   monitoring,
                   ["point_no", "address", "coords", "substance", "months",
                    "period", "violations", "avg_conc", "max_conc", "pdk_mr",
                    "pdk_ss", "exceed_le10", "exceed_gt10", "note"],
                   numeric=("months", "avg_conc", "max_conc", "pdk_mr", "pdk_ss",
                            "exceed_le10", "exceed_gt10"))
        r += 1
        r = _table(ws, r, "Таблица 2.5. Сведения об утвержденных квотах "
                   "выбросов, о соответствии выбросов на квотируемых объектах "
                   "таким квотам, в случае, если объект включен в перечень "
                   "квотируемых объектов в соответствии с пунктом 5 статьи 5 "
                   "Федерального закона от 26.07.2019 N 195-ФЗ \"О проведении "
                   "эксперимента по квотированию выбросов загрязняющих веществ "
                   "и внесении изменений в отдельные законодательные акты "
                   "Российской Федерации в части снижения загрязнения "
                   "атмосферного воздуха\" (далее - Закон N 195-ФЗ), и "
                   "установления для такого объекта квот выбросов в "
                   "соответствии с пунктом 7 статьи 5 Закона N 195-ФЗ",
                   ["№",
                    ("Структурное подразделение (площадка, цех или другое)",
                     ["Номер", "Наименование"]),
                    ("Источник выбросов загрязняющих веществ",
                     ["Номер", "Наименование; параметры (высота, длина и "
                      "ширина, при наличии устья - вид и размеры устья "
                      "источника), расположение, скорость и температура "
                      "выхода газовоздушной смеси)"]),
                    "Наименование загрязняющего вещества",
                    ("Фактические выбросы",
                     ["максимальные разовые, (г/с)",
                      "валовые (годовые) выбросы, (т/год)"]),
                    ("Утвержденные квоты",
                     ["максимальных разовых выбросов (г/с)",
                      "валовых (годовых) выбросов (т/год)"]),
                    ("Превышение квот (в раз/Не превышают)",
                     ["максимальных разовых выбросов",
                      "валовых (годовых) выбросов"])],
                   pek.get("quotas"),
                   ["workshop_no", "workshop", "source_no", "source",
                    "substance", "fact_g_s", "fact_t_year", "quota_g_s",
                    "quota_t_year", "exceed_g_s", "exceed_t_year"],
                   numeric=("fact_g_s", "fact_t_year", "quota_g_s", "quota_t_year"))
        r += 1
        _table(ws, r, "Таблица 2.6. Сведения о реализации планов мероприятий "
               "по достижению квот выбросов, в случае, если объект включен в "
               "перечень квотируемых объектов в соответствии с пунктом 5 "
               "статьи 5 Закона N 195-ФЗ, и установления для такого объекта "
               "квот выбросов в соответствии с пунктом 7 статьи 5 Закона "
               "N 195-ФЗ",
               ["№", "Наименование мероприятия",
                ("Номер источника/цех, участок", ["Номер", "Наименование"]),
                "Срок начала и завершения мероприятия, его этапов",
                ("Данные о выбросах загрязняющих веществ, план/факт",
                 ["выбросы до мероприятия, г/с, т/год",
                  "выбросы после мероприятия, г/с, т/год"]),
                "Исполнитель (организация и ответственное лицо)",
                "Сумма выделяемых/освоенных средств, тыс. руб.",
                "Информация о выполнении мероприятия, его этапов",
                "Сведения о достижении квот выбросов"],
               pek.get("quota_actions"),
               ["action", "source_no", "source", "term", "before", "after",
                "executor", "funds", "status", "quota_result"])

    def _sect3_water(self, wb):
        """Раздел 3 формы: таблицы 3.1–3.4 по № 173.

        В бланке 3.1 и 3.2 — НЕ результаты измерений, а сведения о том,
        куда и каким письмом направлены результаты учёта/наблюдений
        (Росводресурсы): 3.1 — 3 графы, 3.2 — 2 графы. Контроль качества
        сточных вод по веществам отдельной таблицей форма не предусматривает
        (фактические сбросы показываются в 3.4 по очистным сооружениям и в
        3.3 по створам). 3.4 — проверки работы очистных сооружений, 17 граф."""
        ws = wb.create_sheet("Раздел 3 (вода)")
        pek = self._pek()
        xlsx.widths(ws, {"A": 8, "B": 34, "C": 22, "D": 18, "E": 18, "F": 18,
                         "G": 18, "H": 22, **{c: 13 for c in "IJKLMNOPQ"}})
        xlsx.merge(ws, "A1:H1", "3. Сведения о результатах осуществления "
                   "производственного контроля в области охраны и "
                   "использования водных объектов", bold=True, border=False)

        # ── 3.1 реквизиты письма об учёте забора/сброса (3 графы) ────
        r = _table(ws, 3, "Таблица 3.1. Сведения о результатах учета объема "
                   "забора (изъятия) водных ресурсов из водных объектов и "
                   "объема сброса сточных, в том числе дренажных, вод, их "
                   "качества",
                   ["Реквизиты письма (номер (при наличии) и дата), которым "
                    "направлены сведения о результатах учета забора (изъятия) "
                    "водных ресурсов из водных объектов и сброса сточных, в "
                    "том числе дренажных, вод, их качества",
                    "Территориальный орган Росводресурсов, в который "
                    "направлены результаты учета забора (изъятия) водных "
                    "ресурсов из водных объектов и сброса сточных, в том "
                    "числе дренажных, вод, их качества",
                    "Количество загрязняющих веществ, содержащихся в "
                    "забранной (изъятой) воде из водного объекта (по каждому "
                    "контролируемому загрязняющему веществу), тонн/год "
                    "(заполняется в случае использования одного и того же "
                    "водного объекта для забора воды и для сброса сточных "
                    "вод)"],
                   pek.get("water_letters"),
                   ["letter", "authority", "intake_pollutants_t"],
                   numbered=False, numeric=("intake_pollutants_t",))

        # ── 3.2 реквизиты письма о наблюдениях за водными объектами ──
        r += 1
        r = _table(ws, r, "Таблица 3.2. Сведения о результатах наблюдения за "
                   "водными объектами и их водоохранными зонами",
                   ["Реквизиты письма (номер (при наличии) и дата), которым "
                    "направлены сведения о результатах наблюдения за водными "
                    "объектами и их водоохранными зонами",
                    "Территориальный орган Росводресурсов, в который "
                    "направлены сведения о результатах наблюдения за водными "
                    "объектами и их водоохранными зонами"],
                   pek.get("water_observation"), ["letter", "authority"],
                   numbered=False)

        # ── 3.3 фоновый и контрольный створы (состав граф — № 173) ───
        r += 1
        r = _table(ws, r, "Таблица 3.3. Сведения о результатах наблюдений за "
                   "качеством поверхностных вод в фоновом и контрольном "
                   "створах относительно сброса (выпусков) сточных вод в "
                   "водный объект в основные гидрологические фазы (для "
                   "водотоков) и основные гидрологические ситуации (для "
                   "водоемов)",
                   ["№ п/п", "Наименование водного объекта, на котором "
                    "расположен пункт наблюдения",
                    "Местоположение пункта наблюдения с указанием его "
                    "координат и расположения относительно места сброса "
                    "(выпусков) сточных вод в водный объект (фоновый и "
                    "контрольный створы)",
                    "Дата отбора проб с указанием наименования основной "
                    "гидрологической фазы (для водотоков), основной "
                    "гидрологической ситуации (для водоемов)",
                    "Периодичность отбора и анализа проб поверхностных вод в "
                    "фоновом и контрольном створах водного объекта",
                    "Наименование загрязняющего вещества и показателя, "
                    "соответствующих нормативу допустимого сброса, временно "
                    "разрешенному сбросу",
                    "Наименование аттестованной методики (метода) измерений, "
                    "использованной при проведении наблюдений за водным "
                    "объектом и его водоохраной зоной",
                    "Содержание загрязняющего вещества в фоновом и "
                    "контрольном створах водного объекта"],
                   pek.get("surface_water"),
                   ["water_body", "location", "date", "period", "substance",
                    "method", "content"])

        # ── 3.4 проверки работы очистных сооружений (17 граф) ────────
        # эффективность очистки (гр. 16–17) — единые ключи словарей ГОУ /
        # очистных сооружений core/refdata.gou_efficiency (зона A3, В8:
        # GOU_EFF_KEYS — тот же набор, что у air_inventory.rows_t36 /
        # ndv_project.gou_line / air_inventory_docx.gou_line; eff_project /
        # eff_fact этой таблицы входят в него), чтобы один словарь читался
        # всеми генераторами одинаково; нет значения — графа пустая
        from ecodoc.core.refdata import gou_efficiency
        treatment = []
        for x in (pek.get("treatment") or []):
            if isinstance(x, dict):
                eff = gou_efficiency(x)
                treatment.append(dict(x, eff_project=eff["design"], eff_fact=eff["actual"]))
        r += 1
        _table(ws, r, "Таблица 3.4. Результаты проведения проверок работы "
               "очистных сооружений, включая результаты технологического "
               "контроля эффективности работы очистных сооружений на всех "
               "этапах и стадиях очистки сточных вод и обработки осадков",
               ["№ п/п", "Тип очистного сооружения",
                "Год ввода в эксплуатацию",
                "Сведения о стадиях очистки, с указанием сооружений очистки "
                "сточных вод, в том числе дренажных, вод, относящихся к "
                "каждой стадии",
                ("Объем сброса сточных, в том числе дренажных, вод, "
                 "тыс. м3/сут; тыс. м3/год",
                 ["Проектный", "Допустимый, в соответствии с разрешительным "
                  "документом на право пользования водным объектом",
                  "Фактический"]),
                "Наименование загрязняющего вещества или микроорганизма",
                "Дата контроля (дата отбора проб)",
                ("Содержание загрязняющих веществ, мг/дм3",
                 ["Проектное", "Допустимое, в соответствии с разрешением на "
                  "сброс веществ и микроорганизмов в водные объекты",
                  "Фактическое"]),
                ("Содержание микроорганизмов",
                 ["Проектное", "Допустимое, в соответствии с разрешением на "
                  "сброс веществ и микроорганизмов в водные объекты",
                  "Фактическое"]),
                ("Эффективность очистки сточных вод, %",
                 ["Проектная", "Фактическая"])],
               treatment,
               ["type", "year", "stages", "vol_project", "vol_allowed",
                "vol_fact", "substance", "date", "conc_project",
                "conc_allowed", "conc_fact", "micro_project", "micro_allowed",
                "micro_fact", "eff_project", "eff_fact"],
               numeric=("vol_project", "vol_allowed", "vol_fact", "conc_project",
                        "conc_allowed", "conc_fact", "micro_project",
                        "micro_allowed", "micro_fact", "eff_project", "eff_fact"))


    def _sect4_waste(self, wb):
        """Раздел 4 формы: таблицы 4.1 (мониторинг ОРО), 4.2 (движение
        отходов), 4.3 (контрагенты).

        Таблица 4.2 — 21 графа по действующей форме № 173: как в принятом
        отчёте по прежней ф. № 261 (23 графы), но без двух граф о сторонних
        ОРО. Разбивка «передано по целям», «получено от других лиц» и
        «накопление на начало года» уже есть в модели WasteFlow — раньше
        форма печатала 10 сводных граф и теряла эти данные."""
        ws = wb.create_sheet("Раздел 4 (отходы)")
        pek = self._pek()
        xlsx.widths(ws, {"A": 8, "B": 30, "C": 16, "D": 12, "E": 11, "F": 11,
                         "G": 24, **{c: 11 for c in "HIJKLMNOPQRSTU"}})
        xlsx.merge(ws, "A1:U1", "4. Сведения о результатах осуществления "
                   "производственного контроля в области обращения с отходами "
                   "производства и потребления", bold=True, border=False)

        # ── 4.1 мониторинг состояния ОРО (2 графы, без нумерации) ────
        r = _table(ws, 3, "Таблица 4.1. Сведения о результатах мониторинга "
                   "состояния и загрязнения окружающей среды на территории "
                   "объекта размещения отходов и в пределах его воздействия "
                   "на окружающую среду",
                   ["Реквизиты письма (номер (при наличии) и дата), которым "
                    "направлен отчет о результатах мониторинга состояния и "
                    "загрязнения окружающей среды на территории объекта "
                    "размещения отходов и в пределах его воздействия на "
                    "окружающую среду",
                    "Наименование территориального органа Росприроднадзора, "
                    "в который был направлен отчет о результатах мониторинга "
                    "состояния и загрязнения окружающей среды на территории "
                    "объекта размещения отходов и в пределах его воздействия "
                    "на окружающую среду"],
                   pek.get("oro_monitoring"),
                   ["letter", "authority"], numbered=False)

        # ── 4.2 движение отходов: 21 графа, двухъярусная шапка ───────
        r += 1
        xlsx.merge(ws, f"A{r}:U{r}", "Таблица 4.2. Сведения об образовании, "
                   "утилизации, обезвреживании, размещении отходов за отчетный "
                   f"год {self.ctx.period.year or '____'}", bold=True, border=False)
        top, bot = r + 1, r + 2
        for col, txt in (("A", "N строки"), ("B", "Наименование видов отходов"),
                         ("C", "Код по федеральному классификационному каталогу "
                               "отходов, далее - ФККО"),
                         ("D", "Класс опасности отходов"),
                         ("G", "Образовано отходов, тонн"),
                         ("H", "Получено отходов от других индивидуальных "
                               "предпринимателей и юридических лиц, тонн"),
                         ("I", "Утилизировано отходов, тонн"),
                         ("J", "Обезврежено отходов, тонн")):
            xlsx.merge(ws, f"{col}{top}:{col}{bot}", txt, bold=True, fill=True)
        xlsx.merge(ws, f"E{top}:F{top}", "Наличие отходов на начало года, тонн",
                   bold=True, fill=True)
        xlsx.merge(ws, f"K{top}:P{top}", "Передано отходов другим индивидуальным "
                   "предпринимателям и юридическим лицам, тонн",
                   bold=True, fill=True)
        xlsx.merge(ws, f"Q{top}:S{top}", "Размещено отходов на эксплуатируемых "
                   "объектах, тонн", bold=True, fill=True)
        xlsx.merge(ws, f"T{top}:U{top}", "Наличие отходов на конец года, тонн",
                   bold=True, fill=True)
        for col, txt in (("E", "Хранение"), ("F", "Накопление"), ("K", "Всего"),
                         ("L", "для обработки"), ("M", "для утилизации"),
                         ("N", "для обезвреживания"), ("O", "для хранения"),
                         ("P", "для захоронения"), ("Q", "Всего"),
                         ("R", "Хранение на собственных ОРО"),
                         ("S", "Захоронение на собственных ОРО"),
                         ("T", "Хранение"), ("U", "Накопление")):
            xlsx.cell(ws, f"{col}{bot}", txt, bold=True, fill=True)
        r = bot + 1
        _num_row(ws, r, 21)
        r += 1
        if not self.ctx.wastes:
            xlsx.data_row(ws, r, ["-"] * 21)
            r += 1
        from ecodoc.core.waste_agg import norm_fkko, placed_kind_unknown
        winfo = _waste_info(self.ctx)
        notes: list[str] = []
        # строка — вид отхода: записи одного кода сведены (merge_same_code,
        # как в 2-ТП); записи без кода — каждая своей строкой
        merged, same = self._merged_wastes()
        sources = {id(s["row"]): s["sources"] for s in same}
        for n, w in enumerate(merged, 1):
            info = winfo.get(norm_fkko(w.fkko_code), {})
            # одно примечание на отход (строки без кода — у каждой своя)
            for note in info.get("notes") or []:
                if note not in notes:
                    notes.append(note)
            if info.get("blank"):
                # К6: ни актов/справок за период, ни движения в базе — массы
                # не известны, в графах 5–21 прочерки (ноль был бы «фактом»
                # образования без подтверждающего документа); пробел в gaps()
                xlsx.data_row(ws, r, [n, w.name, w.fkko_code, w.hazard_class]
                              + ["-"] * 17)
                r += 1
                continue
            placed = D(w.placed_norm) + D(w.placed_over)
            # гр. 18-19 — размещение на СОБСТВЕННЫХ ОРО по видам
            # (placed_storage / placed_burial); если размещение есть, а
            # разбивки нет — прочерк, ничего не выдумываем. Вид — по каждой
            # записи кода: у сведённой строки, где у одной записи вид указан,
            # а у другой нет, сумма граф вида меньше размещённого — тоже
            # прочерк (ЗП-9, ревью: раньше масса записи без вида пропадала)
            own_st, own_bu = D(w.placed_storage), D(w.placed_burial)
            if placed and (not (own_st or own_bu)
                           or any(placed_kind_unknown(s) for s in sources.get(id(w), ()))):
                own_st = own_bu = "-"
            else:
                own_st, own_bu = float(own_st), float(own_bu)
            xlsx.data_row(ws, r, [
                n, w.name, w.fkko_code, w.hazard_class,
                float(D(w.accumulated_start)),
                float(D(w.accumulated_start_nakopl)),
                float(D(w.generated)), float(D(w.received)),
                float(D(w.used)), float(D(w.neutralized)),
                float(D(w.transferred)),
                float(D(w.transferred_processing)),
                float(D(w.transferred_util)),
                float(D(w.transferred_neutral)),
                float(D(w.transferred_storage)),
                float(D(w.transferred_burial)),
                # гр. 20 «Хранение» и 21 «Накопление» на конец года —
                # симметрично гр. 5-6: раньше остаток накопления уезжал в
                # графу «Хранение», а «Накопление» всегда был прочерком, и
                # баланс начала/конца года не сходился
                float(placed), own_st, own_bu,
                float(D(w.accumulated_end)),
                float(D(w.accumulated_end_nakopl))])
            r += 1
        # примечания под таблицей — те же, что в разделе IV программы ПЭК
        # (код акта ≠ код проекта: масса учтена по проектному отходу; факт по
        # актам выше норматива образования ООС/ПНООЛР) — К6
        for note in notes:
            xlsx.cell(ws, f"A{r}", f"Примечание. {note}.", border=False,
                      italic=True, align="left")
            r += 1

        # ── 4.3 контрагенты: 12 граф по бланку ───────────────────────
        r += 1
        xlsx.merge(ws, f"A{r}:L{r}", "Таблица 4.3. Сведения о юридических "
                   "лицах и индивидуальных предпринимателях, от которых "
                   "получены и (или) которым переданы отходы",
                   bold=True, border=False)
        top, bot = r + 1, r + 2
        for col, txt in (("A", "Номер строки"),
                         ("B", "Наименование видов отходов"),
                         ("C", "Код отхода по ФККО"),
                         ("D", "ЮЛ и ИП, от которых получены отходы "
                               "(наименование, ИНН, адрес)"),
                         ("E", "Получено отходов, т"),
                         ("F", "Цель приёма отходов (обработка, утилизация, "
                               "обезвреживание, хранение, захоронение)"),
                         ("G", "ЮЛ и ИП, которым переданы отходы "
                               "(наименование, ИНН, адрес)")):
            xlsx.merge(ws, f"{col}{top}:{col}{bot}", txt, bold=True, fill=True)
        xlsx.merge(ws, f"H{top}:L{top}", "Количество отходов, переданных "
                   "индивидуальным предпринимателям и юридическим лицам, т",
                   bold=True, fill=True)
        for col, txt in (("H", "Для обработки"), ("I", "Для утилизации"),
                         ("J", "Для обезвреживания"),
                         ("K", "Для размещения: хранение"),
                         ("L", "Для размещения: захоронение")):
            xlsx.cell(ws, f"{col}{bot}", txt, bold=True, fill=True)
        r = bot + 1
        _num_row(ws, r, 12)
        r += 1
        recv = self._receivers()
        if not recv:
            xlsx.data_row(ws, r, ["-"] * 12)
            return
        names = {w.fkko_code: w.name for w in self.ctx.wastes}
        for n, rc in enumerate(recv, 1):
            fkko = rc.get("fkko", "")
            who = ", ".join(x for x in (
                rc.get("receiver", ""),
                f"ИНН {rc.get('inn')}" if rc.get("inn") else "",
                rc.get("address", "")) if x)
            # приём отходов от других лиц в waste_receivers не ведётся —
            # графы 4-6 печатаем прочерком; массу по цели передачи берём
            # только из данных получателя (mass/quantity), без выдумки.
            # Графа — ОДНОЙ классификацией операции акта (core/waste_agg.
            # transfer_kind), той же, что разнесла массу по гр. 12–16
            # таблицы 4.2: раньше «размещение/утилизация» (350 т грунта,
            # объект Б) шла в 4.2 как захоронение, а здесь как
            # утилизация — одна масса в двух графах одного отчёта
            row = [n, rc.get("name") or names.get(fkko, ""), fkko,
                   "-", "-", "-", who, "-", "-", "-", "-", "-"]
            idx = _KIND_COL.get(transfer_kind(str(rc.get("operation", ""))))
            mass = rc.get("mass", rc.get("quantity", ""))
            if idx is not None:
                row[idx] = _num_cell(mass) if mass != "" else "-"     # В14
            xlsx.data_row(ws, r, row)
            r += 1

    def _receivers(self) -> list[dict]:
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        return [x for x in (e.get("waste_receivers") or []) if isinstance(x, dict)]

    def _sect5_ppp(self, wb):
        """Раздел 5 — побочные продукты производства (с 01.09.2024):
        таблица 5.1 (17 граф по № 173 ред. № 262, трёхъярусная шапка
        «Произведено продукции с использованием ППП») и 5.2 (получатели
        ППП). Раньше 5.1 печаталась по 6 выдуманным графам, включая
        «Отнесено к отходам» — такой графы в приказе нет."""
        ws = wb.create_sheet("Раздел 5 (ППП)")
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        xlsx.widths(ws, {"A": 30, "B": 16, "C": 18, "D": 14, "E": 14, "F": 14,
                         **{c: 16 for c in "GHIJKLMNOPQ"}})
        xlsx.merge(ws, "A1:H1", "5. Сведения о результатах осуществления "
                   "производственного контроля в области обращения с "
                   "побочными продуктами производства", bold=True,
                   border=False)
        # совместимость со старыми ключами (formed/used/transferred):
        # used → использовано в собственном производстве, transferred →
        # передано в качестве сырья; ничего другого не домысливаем
        rows = [dict(x, used_own=x.get("used_own", x.get("used", "")),
                     transferred_raw=x.get("transferred_raw",
                                           x.get("transferred", "")))
                for x in (e.get("ppp") or []) if isinstance(x, dict)]
        r = _table(ws, 3, "Таблица 5.1. Сведения об образовании и обращении ППП",
                   _ppp_headers("ППП", produced="Образовано ППП, тонн",
                                period="Периодичность (не реже одного раза в "
                                       "квартал) или дата образования ППП"),
                   rows, PPP_KEYS, numbered=False, numeric=PPP_NUMERIC)
        r += 1
        _table(ws, r, "Таблица 5.2. Сведения о юридических лицах и "
               "индивидуальных предпринимателях, которым переданы ППП",
               ["N", "Наименование ППП, переданного юридическим лицам или "
                "индивидуальным предпринимателям",
                "Код ППП по ОКПД 2 (при наличии)",
                "Наименование (полное и сокращенное (при наличии)), ИНН, "
                "адрес юридического лица или фамилия, имя, отчество (при "
                "наличии), ИНН, место жительства индивидуального "
                "предпринимателя",
                "Дата передачи ППП согласно передаточному документу",
                "Реквизиты договора (номер, дата)",
                "Передано ППП в качестве сырья, тонн",
                "Передано ППП в качестве продукции для потребления, тонн"],
               e.get("ppp_receivers"),
               ["name", "okpd2", "receiver", "date", "contract", "as_raw",
                "as_product"], numeric=("as_raw", "as_product"))

    def _sect6_soil(self, wb):
        """Раздел 6 — искусственные грунты из органической части ТКО
        (введён ред. № 262, применяется с отчёта за 2025 год): таблица 6.1
        (18 граф — как 5.1 плюс «Реквизиты документов по стандартизации»)
        и 6.2 (получатели ИГ). До 2025 года печатается пустым (прочерки)."""
        ws = wb.create_sheet("Раздел 6 (искусств. грунты)")
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        actual = (self.ctx.period.year or 0) >= 2025
        xlsx.widths(ws, {"A": 30, "B": 16, "C": 18, "D": 14, "E": 14, "F": 20,
                         **{c: 16 for c in "GHIJKLMNOPQR"}})
        xlsx.merge(ws, "A1:H1", "6. Сведения о результатах осуществления "
                   "производственного контроля в области обращения с "
                   "произведенными из органической части твердых коммунальных "
                   "отходов искусственными грунтами", bold=True, border=False)
        rows = [dict(x, produced=x.get("produced", x.get("formed", "")),
                     used_own=x.get("used_own", x.get("used", "")))
                for x in (e.get("artificial_soil") or [])
                if isinstance(x, dict)] if actual else []
        r = _table(ws, 3, "Таблица 6.1. Сведения об образовании и обращении ИГ",
                   _ppp_headers("ИГ", produced="Масса произведенного ИГ, тонн",
                                period="Периодичность (не реже одного раза в "
                                       "квартал) или дата производства ИГ",
                                standards=True),
                   rows, SOIL_KEYS, numbered=False, numeric=SOIL_NUMERIC)
        r += 1
        _table(ws, r, "Таблица 6.2. Сведения о юридических лицах и "
               "индивидуальных предпринимателях, которым переданы ИГ",
               ["N", "Наименование ИГ, переданных юридическим лицам или "
                "индивидуальным предпринимателям",
                "Код ИГ по ОКПД 2 (при наличии)",
                "Наименование (полное и сокращенное (при наличии)), ИНН, "
                "адрес юридического лица или фамилия, имя, отчество (при "
                "наличии), ИНН, место жительства индивидуального "
                "предпринимателя",
                "Дата передачи ИГ согласно передаточному документу",
                "Реквизиты договора (номер, дата)",
                "Передано ИГ в качестве сырья, тонн",
                "Передано ИГ в качестве продукции для потребления, тонн"],
               e.get("soil_receivers") if actual else [],
               ["name", "okpd2", "receiver", "date", "contract", "as_raw",
                "as_product"], numeric=("as_raw", "as_product"))


# ── шапки таблиц бланка ─────────────────────────────────────────────────
# Элемент шапки: строка (графа на всю высоту) или (текст, [подграфы]) —
# двух-/трёхъярусные шапки, как набраны в приказе и принятых отчётах.

#: Таблица 2.2 — 12 граф, дословно по принятому отчёту (TABLE 19) и № 173
T22_HEADERS = [
    "№ п/п",
    ("Структурное подразделение (площадка, цех или другое)",
     ["Номер", "Наименование"]),
    ("Источник", ["Номер", "Наименование"]),
    "Наименование загрязняющего вещества",
    "Предельно допустимый выброс или временно согласованный выброс, г/с",
    "Фактический выброс, г/с",
    "Превышение предельно допустимого выброса или временно согласованного "
    "выброса в раз (гр. 8/гр. 7)",
    "Дата отбора проб",
    "Общее количество случаев превышения предельно допустимого выброса или "
    "временно согласованного выброса",
    "Примечание",
]

#: ключи строк таблиц 5.1 (17 граф) и 6.1 (18 граф: + standards после produced)
PPP_KEYS = ["name", "okpd2", "period", "start", "formed", "used_own",
            "raw_product_name", "raw_product_docs", "raw_product_qty",
            "cons_product_name", "cons_product_docs", "cons_product_qty",
            "transferred_raw", "transferred_product", "end",
            "consumer_product", "application"]
SOIL_KEYS = PPP_KEYS[:5] + ["standards"] + PPP_KEYS[5:]
SOIL_KEYS[4] = "produced"
#: графы-массы таблиц 5.1 / 6.1 — числовые ячейки xlsx (В14)
PPP_NUMERIC = ("start", "formed", "used_own", "raw_product_qty", "cons_product_qty",
               "transferred_raw", "transferred_product", "end")
SOIL_NUMERIC = tuple(k for k in PPP_NUMERIC if k != "formed") + ("produced",)


def _ppp_headers(abbr: str, *, produced: str, period: str,
                 standards: bool = False) -> list:
    """Шапка таблиц 5.1 / 6.1 по № 173 ред. № 262: общая структура,
    различаются аббревиатура (ППП/ИГ), графа образования/производства и
    графа реквизитов документов по стандартизации (только у ИГ)."""
    sub = ["Наименование продукции",
           f"Реквизиты документов, устанавливающих требования к продукции "
           f"с использованием {abbr}", "Количество, тонн"]
    head = [
        f"Наименование {abbr}",
        f"Код {abbr} по Общероссийскому классификатору продукции по видам "
        f"экономической деятельности (ОКПД 2) (при наличии)",
        period,
        f"Наличие {abbr} на начало отчетного года, тонн",
        produced,
    ]
    if standards:
        head.append(f"Реквизиты документов по стандартизации, "
                    f"устанавливающих требования к {abbr}")
    head += [
        f"Использовано {abbr} в собственном производстве, тонн",
        (f"Произведено продукции с использованием {abbr}",
         [("в качестве сырья", list(sub)),
          ("в качестве продукции для потребления", list(sub))]),
        f"Передано {abbr} другим лицам в качестве сырья, тонн",
        f"Передано {abbr} другим лицам в качестве продукции для потребления, "
        f"тонн",
        f"Наличие {abbr} на конец года, тонн",
        f"Наименование продукции, для производства которой переданы {abbr} "
        f"(при наличии информации от потребителя такой продукции)",
        "Область применения продукции (при наличии информации от "
        "потребителя такой продукции)",
    ]
    return head


def _code(value) -> str:
    """Код ЗВ в официальном виде: четыре цифры с ведущим нулём."""
    from ecodoc.core import sanitize
    return sanitize.norm_code(value) or str(value or "")


def _tot(p) -> Decimal:
    return D(p.mass_norm) + D(p.mass_limit) + D(p.mass_over)


_RE_NUM_CELL = re.compile(r"^-?\d+(?:[.,]\d+)?$")


def _num_cell(value):
    """Числовая ячейка xlsx (В14): число — числом, а не строкой с точкой
    («0.1392716» → 0.1392716, «12» → 12, Decimal → float/int); прочерк,
    пусто, даты («12.05.2025»), текст — как есть. Номера источников и точек
    наблюдения через этот фильтр не проходят — они текст («6501»)."""
    if isinstance(value, bool) or value in (None, ""):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    s = str(value).strip().replace("\xa0", "").replace(" ", "")
    if not _RE_NUM_CELL.match(s):
        return value
    s = s.replace(",", ".")
    return int(s) if "." not in s else float(s)


def _t_ru(value) -> str:
    """Масса отходов в примечаниях — как в программе ПЭК (pek_program._fmt_t):
    как в базе, без хвостовых нулей, с запятой («350», «179,2»)."""
    try:
        d = Decimal(str(value).replace(",", ".")).normalize()
    except Exception:
        return str(value or "")
    return format(d, "f").replace(".", ",")


def _waste_info(ctx) -> dict[str, dict]:
    """Сведения к строкам таблицы 4.2 по коду ФККО (К6):
      blank — у отхода ни актов/справок за отчётный год (ctx.waste_acts; акт
        без года считается, как в waste_agg.aggregate_acts), ни одного
        ненулевого массового поля WasteFlow — строка прочерками, не нулями;
      notes — примечания под таблицей теми же словами, что в разделе IV
        программы ПЭК (pek_program.waste_table_rows: act_fkko — код акта ≠
        код проекта, limit = norm_t ООС/ПНООЛР против факта образования);
      gaps — те же пометки для gaps() (формулировки программы);
      fkko_fmt, name — для сообщений.
    Факт в примечании о превышении норматива — число самой строки 4.2
    (WasteFlow.generated, графа 7 «Образовано»), а не отдельный пересчёт: у
    акта 350 т «2 кв. 2026» и акта 3,5 т без даты строка печатала 353,5, а
    примечание — «по актам 350 т» (ЗБ-3). Источник числа называется честно
    (pek_program.fact_source_words): «по актам» — только когда по отходу
    есть акты за отчётный период (with_acts), иначе «по данным учёта движения
    отходов» и «уточните… данные учёта» — акты, которых нет, не упоминаются
    (ЗБ-2). Записи одного кода — одна строка 4.2 (merge_same_code: разные
    записи сложены, дубль не удваивает), факт = её графа, примечание одно. Графа «Образовано» — ноль при актах за период (база
    собрана в памяти, движение из актов не пересчитано) — факт и источник по
    программе ПЭК (акты), как было до ЗБ-3."""
    from ecodoc.core import fkko
    from ecodoc.core.waste_agg import act_code_map, act_period, norm_fkko
    year = ctx.period.year or 0
    remap = act_code_map(ctx)
    with_acts: set[str] = set()
    for a in ctx.waste_acts:
        ay = act_period(a)[0]
        if year and ay and ay != year:
            continue
        code = norm_fkko(a.fkko_code)
        with_acts.add(remap.get(code, code))
    try:
        from ecodoc.development.pek_program import (fact_source_words, period_label,
                                                    waste_table_rows)
        prog = {r["fkko"]: r for r in waste_table_rows(ctx)[0]}
        tl = period_label(ctx)
    except Exception:          # pragma: no cover — модуль соседней зоны
        prog, tl = {}, "т/год"

        def fact_source_words(row: dict) -> tuple[str, str]:
            return (("по актам", "акт") if row.get("fact_from_acts")
                    else ("по данным учёта движения отходов", "данные учёта"))
    # образование по коду — графа «Образовано» строк 4.2 с этим кодом: по тем
    # же строкам, что печатает таблица (merge_same_code — записи кода сведены,
    # дубль записи не удваивает массу; ЗП-9, ревью: примечание считало сумму
    # по всем записям и при дубле 3 + 3 т заявляло 6 т против графы 3 т)
    from ecodoc.core.waste_agg import merge_same_code
    gen_by: dict[str, Decimal] = {}
    for w in merge_same_code(ctx.wastes or [])[0]:
        code = norm_fkko(w.fkko_code)
        if code:
            gen_by[code] = gen_by.get(code, Decimal(0)) + D(w.generated)
    out: dict[str, dict] = {}
    for w in ctx.wastes:
        code = norm_fkko(w.fkko_code)
        r = prog.get(code, {})
        fkko_fmt = r.get("fkko_fmt") or fkko.fmt(w.fkko_code) or "—"
        name = str(w.name or r.get("name") or "")
        # прочерки — только если движения нет ни у одной записи кода (строка
        # таблицы 4.2 — вид отхода, записи кода сведены в одну)
        blank = code not in with_acts and not any(
            D(getattr(x, f, 0)) for x in ctx.wastes if norm_fkko(x.fkko_code) == code
            for f in _WASTE_MASS_FIELDS)
        notes, gaps = [], []
        act = r.get("act_fkko")
        if act:
            notes.append(f"{fkko_fmt}: масса по акту учтена по проектному отходу; "
                         f"по акту код {fkko.fmt(act)}")
            gaps.append(f"{fkko_fmt}: по акту код {fkko.fmt(act)} — "
                        f"{r.get('code_note') or 'код в акте отличается от кода в проекте'}")
        # факт — то, что напечатано в графе «Образовано» этой строки 4.2
        limit, fact = r.get("limit"), gen_by.get(code, D(w.generated))
        from_acts = code in with_acts
        if not fact and r.get("fact_from_acts"):
            # база собрана в памяти без пересчёта движения из актов (загрузка
            # базы его делает сама — serialize.from_json → apply_acts): графа
            # «Образовано» — ноль, а акты за период есть. Факт и его источник
            # тогда как в программе ПЭК — превышение норматива не замалчивается
            fact, from_acts = r.get("fact"), True
        if limit and fact and fact > limit:
            src, fix = fact_source_words({"fact_from_acts": from_acts})
            notes.append(f"{fkko_fmt} «{name}»: фактически образовано {src} "
                         f"{_t_ru(fact)} т при нормативе образования "
                         f"{_t_ru(limit)} {tl} (ООС/ПНООЛР)")
            gaps.append(f"факт {src} ({_t_ru(fact)} т) превышает норматив "
                        f"образования ({_t_ru(limit)} {tl}) по {fkko_fmt} «{name}» "
                        f"— уточните норматив (ООС/ПНООЛР) или {fix}")
        out[code] = {"blank": blank, "notes": notes, "gaps": gaps,
                     "fkko_fmt": fkko_fmt, "name": name}
    return out


def _names(values) -> list[str]:
    """Уникальные непустые наименования в порядке появления (перечни ЗВ
    таблиц 2.1 / 2.3). Дедуп — по коду вещества, если он есть: на объекте Б
    было 17 строк вместо 12 («Углерод (Сажа)» и «Углерод (Пигмент
    черный)», три «Углерода оксид…»)."""
    from ecodoc.core import sanitize
    out: list[str] = []
    seen: set[str] = set()
    for v in values or []:
        if isinstance(v, dict):
            name = str(v.get("name", "") or "").strip()
            code = sanitize.norm_code(v.get("code")) or ""
        else:
            name, code = str(v or "").strip(), ""
        key = code or name.lower()
        if name and key not in seen:
            seen.add(key)
            out.append(name)
    return out


def _ratio(fact, norm):
    """Гр. 9 таблицы 2.2 — превышение в раз = гр. 8 / гр. 7; без обоих
    чисел графа пустая, а не выдуманный «0»."""
    try:
        f, n = D(fact), D(norm)
    except Exception:
        return ""
    if not n or fact in ("", None):
        return ""
    return float(round(f / n, 3))


def _monitoring_rows(pek: dict) -> list[dict]:
    """Строки таблицы 2.4: air_monitoring как есть; старый ключ results
    ({point, substance, plan, fact, exceed}) переводится в графы бланка —
    пункт, вещество, периодичность; факт и превышение — в примечание
    (единицы у «факта» старого формата не определены, в графы концентраций
    его класть нельзя). Показатель без максимальной концентрации (Х-30):
    ячейка пустая и пробел в gaps() (_monitoring_gaps); пометка «[требуется:
    …]» в ячейке — только при pek.draft=True, как у остальных таблиц (и в
    файле, который вышел ЧЕРНОВИК_ из-за такого показателя, ячейка пустая:
    причина названа на титуле).

    Периодичность (графа 7) — ключ period, иначе frequency (как план-график
    программы ПЭК, pek_program.monitoring_points); пустая — ячейка пустая и
    пробел в gaps() (_monitoring_period_gaps, ПЛ-24), «[требуется:
    периодичность наблюдений]» — только при pek.draft=True."""
    rows = [x for x in (pek.get("air_monitoring") or []) if isinstance(x, dict)]
    rows = [dict(x, period=_period_of(x)) if _blank(x.get("period"))
            and not _blank(_period_of(x)) else x for x in rows]
    if pek.get("draft"):
        rows = [dict(x, max_conc=_req(pek, _max_conc_hint(x))) if _no_max_conc(x) else x
                for x in rows]
        rows = [dict(x, period=_req(pek, "периодичность наблюдений"))
                if _blank(_period_of(x)) else x for x in rows]
    for rr in pek.get("results") or []:
        if not isinstance(rr, dict):
            continue
        note = ", ".join(x for x in (
            # число — с запятой, без экспоненты (ПЛ-226); текст («<0,02») — как есть
            f"факт {_num_doc(rr['fact'])}" if rr.get("fact") not in ("", None) else "",
            "превышение" if rr.get("exceed") else "без превышений") if x)
        rows.append({"point_no": rr.get("point", ""),
                     "substance": rr.get("substance", ""),
                     "period": (f"{rr['plan']} изм./год"
                                if rr.get("plan") not in ("", None) else ""),
                     "note": note})
    return rows


def _no_max_conc(row: dict) -> bool:
    """У строки наблюдений нет максимальной концентрации: ключа нет, None
    или пустая строка. «0», «<0,02», «н/о», прочерк, поставленный
    пользователем, — значения, не пусто."""
    v = row.get("max_conc")
    return v is None or (isinstance(v, str) and not v.strip())


def _max_conc_hint(row: dict) -> str:
    """Что внести в графу 10 таблицы 2.4 и откуда: у строки из протокола
    мониторинга воздуха (parsers/air_monitoring_protocol: protocol,
    protocol_date, page) — графа «Фактическое значение» протокола № … (лист
    N); у строки без реквизитов протокола — место ввода словами (ключ базы
    pek.air_monitoring[].max_conc в текст не печатается, ЗП-10, T9-10)."""
    number = str(row.get("protocol") or "").strip()
    if not number:
        return f"максимальную концентрацию по протоколу наблюдений ({MONITORING_PLACE})"
    date = str(row.get("protocol_date") or "").strip()
    page = str(row.get("page") or "").strip()
    return ("значение графы «Фактическое значение» протокола "
            f"№ {number}" + (f" от {date}" if date else "")
            + (f" (лист {page})" if page else ""))


def _monitoring_gaps(pek: dict) -> list[str]:
    """Пробелы таблицы 2.4 (Х-30): у показателя наблюдений за атмосферным
    воздухом (pek.air_monitoring) нет максимальной концентрации — приём
    протокола не определил графу «Фактическое значение» (max_conc "", ЗБ-104)
    либо значение не внесено. В таблице ячейка остаётся пустой (число не
    выдумывается), пробел называет вещество, точку и откуда взять значение.
    Заполненные показатели и строки старого формата pek.results (у них граф
    концентраций нет — факт идёт в примечание) не затрагиваются."""
    out: list[str] = []
    for row in pek.get("air_monitoring") or []:
        if not isinstance(row, dict) or not _no_max_conc(row):
            continue
        g = _max_conc_gap(row)
        if g not in out:
            out.append(g)
    return out


def _blank(value) -> bool:
    """Пусто: None или пустая строка. Прочерк, поставленный пользователем, —
    значение (как у _no_max_conc)."""
    return value is None or (isinstance(value, str) and not value.strip())


def _period_of(row: dict):
    """Периодичность наблюдений строки — те же ключи, что у плана-графика
    программы ПЭК (pek_program.monitoring_points: period, иначе frequency)."""
    v = row.get("period")
    return row.get("frequency") if _blank(v) else v


def _monitoring_period_gaps(pek: dict) -> list[str]:
    """Пробелы графы 7 табл. 2.4 (ПЛ-24, P3-18 шаг 2): у пункта наблюдений
    (pek.air_monitoring) не заполнена периодичность отбора проб — приём
    протокола её не пишет (в протоколе её нет), а у эколога она из
    плана-графика программы («1 раз в 3 квартале»). Одна строка на пункт:
    вещества через запятую; графы 6 «полных месяцев» и 8 «нарушений
    периодичности» называются, если они у этих строк тоже пусты; подсказка —
    протокол строки (номер, дата, дата измерений) и куда внести значение.
    Значение не подставляется и из даты измерений не выводится; чистовик
    пробел не блокирует (как остальные пробелы таблицы). Строки старого
    формата pek.results не затрагиваются (их периодичность — из plan)."""
    groups: "dict[str, list[dict]]" = {}
    for row in pek.get("air_monitoring") or []:
        if not isinstance(row, dict) or not _blank(_period_of(row)):
            continue
        point = str(row.get("point_no") or row.get("number") or "").strip()
        groups.setdefault(point, []).append(row)
    out: list[str] = []
    for point, rows in groups.items():
        names: list[str] = []
        for r in rows:
            subs = r.get("substance") or r.get("substances") or r.get("code") or ""
            if isinstance(subs, (list, tuple)):
                subs = ", ".join(str(x) for x in subs if x)
            n = str(subs).strip()
            if n and n not in names:
                names.append(n)
        also = [lbl for key, lbl in (("months", "6 «полных месяцев»"),
                                     ("violations", "8 «нарушений периодичности»"))
                if all(_blank(r.get(key)) for r in rows)]
        g = ("в табл. 2.4 не заполнена периодичность отбора проб (графа 7) для "
             + (f"пункта {point}" if point else "пункта без номера")
             + (" — " + ", ".join(names) if names else ""))
        if len(also) == 2:
            g += f"; графы {also[0]} и {also[1]} тоже пусты"
        elif also:
            g += f"; графа {also[0]} тоже пуста"
        protos: list[str] = []
        for r in rows:
            number = str(r.get("protocol") or "").strip()
            if not number:
                continue
            pdate = str(r.get("protocol_date") or "").strip()
            mdate = str(r.get("date") or "").strip()
            p = (f"протокол № {number}" + (f" от {pdate}" if pdate else "")
                 + (f", измерения выполнены {mdate}" if mdate else ""))
            if p not in protos:
                protos.append(p)
        if protos:
            g += (" — в протоколе её нет (" + "; ".join(protos) + ")")
        g += (" — внесите периодичность по плану-графику наблюдений программы ПЭК "
              f"({MONITORING_PLACE})")
        out.append(g)
    return out


def _max_conc_gap(row: dict) -> str:
    """Текст пробела о строке наблюдений без максимальной концентрации —
    один для gaps() и для причины черновика (титул, <Черновик> XML)."""
    name = str(row.get("substance") or row.get("code") or "").strip()
    point = str(row.get("point_no") or "").strip()
    return ("в табл. 2.4 нет максимальной концентрации для "
            + (f"«{name}»" if name else "показателя без наименования")
            + (f" (точка {point})" if point else "")
            + f" — внесите {_max_conc_hint(row)}")


def _flag(value) -> bool:
    """Переключатель из базы (из JSON и из поля ввода окна): строка — по
    общему правилу признака «да / нет» core/num.flag (ЗП-10, М9-5): «1»,
    «true», «да», «yes», «y», «on» — включён; «нет», «0», «false», «off»,
    пусто и нераспознанное — выключен (неясная запись чистовик не
    разрешает). Не строка (bool, число, None) — прежнее bool(value):
    True / 1 / 2 — включён, False / 0 / None — выключен (решение: число в
    JSON переключателя — «включено, если не ноль», как было до ЗП-10;
    num.flag для 2 дал бы None)."""
    if isinstance(value, str):
        from ecodoc.core.num import flag as _num_flag
        return _num_flag(value) is True
    return bool(value)


def _monitoring_blockers(pek: dict) -> list[str]:
    """Причины, по которым отчёт выходит только как ЧЕРНОВИК_ (Х-30): строка
    наблюдений из ПРОТОКОЛА (есть номер протокола или файл-источник —
    parsers/air_monitoring_protocol.merge_into: protocol / src) без результата
    измерений — ни максимальной, ни среднегодовой концентрации. Измерение
    было, протокол в базе, а его значения в таблице 2.4 нет (приём не
    определил графу «Фактическое значение», ЗБ-104): такой отчёт не готов к
    сдаче, хотя выглядит заполненным. Тексты — те же, что в gaps()
    (_max_conc_gap).

    Не блокируют: строка без реквизитов протокола (пункт плана-графика,
    ручная запись без значения — «нет данных», пробел в gaps(), как у
    остальных таблиц бланка) и строка со среднегодовой концентрацией без
    максимальной (результат есть; пробел о максимальной остаётся).

    Переключатель: extra.pek.allow_empty_conc = true — эколог сдаёт отчёт с
    пустой ячейкой (значение не определяется и по оригиналу протокола):
    причин нет, файл — чистовик, пробелы в gaps() остаются."""
    if _flag(pek.get("allow_empty_conc")):
        return []
    out: list[str] = []
    for row in pek.get("air_monitoring") or []:
        if not isinstance(row, dict) or not _no_max_conc(row):
            continue
        from_protocol = any(str(row.get(k) or "").strip() for k in ("protocol", "src"))
        avg = row.get("avg_conc")
        no_avg = avg is None or (isinstance(avg, str) and not avg.strip())
        if from_protocol and no_avg:
            g = _max_conc_gap(row)
            if g not in out:
                out.append(g)
    return out


def _split_lab(text: str) -> dict:
    """Старый одностроковый ключ pek.lab → графы таблицы 1.3: аттестат
    аккредитации (RA.RU.… / РОСС RU.…) отделяется от наименования; адрес в
    строке не хранится — прочерк."""
    text = str(text or "").strip()
    m = re.search(r"\(?\s*((?:RA\.RU|РОСС\s*RU)[^)]*)\)?\s*$", text, re.I)
    if m:
        return {"name": text[:m.start()].strip(" ,;(") or "-",
                "address": "-", "certificate": m.group(1).strip()}
    return {"name": text, "address": "-", "certificate": "-"}


# ── отчёт питается от программы ПЭК (этап 3–4 обучения, план § 1.5) ───────

def _req(pek: dict, text: str) -> str:
    """Пометка «[требуется: …]» в тело документа — только при pek.draft=True;
    иначе пустая строка (вызывающий печатает прочерк/линию, а пробел уходит
    в gaps())."""
    return f"[требуется: {text}]" if pek.get("draft") else ""


#: ФИО в конце строки: «Петров П.П.» / «Петров Пётр Петрович»
_RE_FIO = re.compile(
    r"(?:^|\s)((?:[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?)\s+"
    r"(?:[А-ЯЁ]\.\s?[А-ЯЁ]\.|[А-ЯЁ]\.|[А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ][а-яё]+)?))\s*$")


def _staff_section(ctx) -> str:
    """Где в программе ПЭК стоят сведения об ответственных за ПЭК — «раздел
    V программы ПЭК» с номером по фактическому составу разделов программы
    (pek_program.section_roman(ctx, 'staff')): V без разделов о побочных
    продуктах производства и искусственных грунтах, VI при ППП, VII при ППП
    и грунтах (Х-28: в отчёте было зашито «раздел V», а у объекта с ППП
    раздел V программы — о побочных продуктах производства). Номер не
    определён — без номера, по названию раздела."""
    try:
        from ecodoc.development.pek_program import section_roman
        roman = section_roman(ctx, "staff")
    except Exception:          # pragma: no cover — модуль соседней зоны
        roman = ""
    if roman:
        return f"раздел {roman} программы ПЭК"
    return "раздел программы ПЭК о должностных лицах, отвечающих за ПЭК"


def _responsible(pek: dict) -> dict:
    """Ответственный за ПЭК (раздел программы об ответственных — см.
    _staff_section): {position, name, text}.

    pek.responsible — строка «инженер-эколог Фамилия И.О.» (как в договоре
    на экосопровождение): должность и ФИО разбираются для блока
    исполнителя на титуле; pek.responsible_position / responsible_name —
    заданы раздельно (главнее разбора); pek.unit — подразделение, печатается
    перед лицом в стр. 4 таблицы 1.1. Ничего не выдумывается: нет данных —
    пустые строки.

    ЗБ-72 (волна ЗБ, зона B9): пара, которую до волны ЗБ дублировал приём
    договора на экосопровождение (дословно равна pek.responsible_record с
    _method «text»), — не ручной ввод: при заданной строке pek.responsible
    она не читается, иначе правка строки пользователем доходила до программы
    ПЭК и инвентаризации, а отчёт ПЭК печатал прежнего ответственного.
    Проверка «пара — копия записи приёма» — общая с приёмом и письмом НМУ
    (core/pek_responsible)."""
    from ecodoc.core.pek_responsible import pair_from_intake
    raw = str(pek.get("responsible") or "").strip()
    position = str(pek.get("responsible_position") or "").strip()
    name = str(pek.get("responsible_name") or "").strip()
    if raw and pair_from_intake(pek):
        position = name = ""
    if raw and not (position and name):
        m = _RE_FIO.search(raw)
        if m:
            name = name or m.group(1).strip()
            position = position or raw[:m.start()].strip(" ,;—-")
        else:
            name = name or raw
    unit = str(pek.get("unit") or "").strip()
    person = " ".join(x for x in (position, name) if x) if (position or name) \
        else raw
    text = "; ".join(x for x in (unit, person) if x)
    return {"position": position, "name": name, "text": text}


_FEDERAL_CITIES = ("Санкт-Петербург", "Москва", "Севастополь")


#: префикс населённого пункта в части адреса (подстрочник бланка — «(город,
#: населенный пункт)»): город, посёлок, пгт, рабочий посёлок, село, деревня,
#: станица, хутор. После префикса — заглавная буква имени: «городской округ
#: Домодедово», «г.о. Люберцы», «Городище» не населённый пункт с префиксом
#: (регэксп без границы возвращал «ской округ Домодедово», «о. Люберцы»,
#: «ище» — ревью зоны R, № 4).
_RE_SETTLEMENT = re.compile(
    r"^(?i:г\.|гор\.|город|г|пос\.|пгт\.?|п\.|рп\.?|р\.п\.|с\.|село|д\.|дер\.|"
    r"деревня|посёлок|поселок|ст-ца|станица|х\.|хутор)\s*(?=[А-ЯЁ])([^()]+?)\s*$")


def _city_of(address: str) -> str:
    """Населённый пункт из адреса: «197110, г.Санкт-Петербург, …» →
    «Санкт-Петербург»; «Ленинградская область, Всеволожский район,
    г. Всеволожск, …» → «Всеволожск»; «…, пос. Мурино» → «Мурино»;
    «…, городской округ Домодедово, г. Домодедово, …» → «Домодедово».
    Не найден — пусто (без выдумки)."""
    for part in re.split(r"[,;]", str(address or "")):
        q = re.sub(r"^\s*\d{6}\s*", "", part).strip()
        if not q:
            continue
        m = _RE_SETTLEMENT.match(q)
        if m:
            return m.group(1).strip(" .")
        for city in _FEDERAL_CITIES:
            if re.search(rf"(?<![а-яё]){city}(?![а-яё])", q, re.I):
                return city
    return ""


def _place(ctx, pek: dict, *, allow_legal=True) -> str:
    """Место составления на титуле: pek.place, иначе город объекта НВОС,
    иначе город организации."""
    if pek.get("place"):
        return str(pek["place"]).strip()
    ob = next(iter(_site.objects(ctx, allow_legal=allow_legal)), None)
    for addr in [ob.address if ob else "", ctx.organization.address if allow_legal else ""]:
        city = _city_of(addr)
        if city:
            return city
    return ""


def _lab_rows(ctx, pek: dict) -> list[dict]:
    """Строки таблицы 1.3 и XML <Лаборатории> — ТОТ ЖЕ перечень, что в
    программе ПЭК (табл. 6.1): pek_program.labs(ctx) — явный pek.labs (только
    он: лаборатории протоколов к явному вводу не добавляются), иначе
    справочник площадки extra.labs ВМЕСТЕ с лабораториями из протоколов
    extra.lab_results (имя, аттестат по маске, адрес из справочника —
    waste_composition.lab_requisites), одна строка на лабораторию: дедуп по
    аттестату, иначе по имени (лаборатория Л в протоколах — восемью написаниями);
    запись без аттестата сливается с единственной записью с аттестатом того
    же имени (справочник «имя + адрес» + протокол — ревью ЗП-1).
    Лаборатория без имени и аттестата не печатается.

    ПЛ-23 (P3-17): раньше при непустом extra.labs отчёт брал только его — на
    объекте Б (лаборатория К записана приёмом протокола воздуха, лаборатория
    Л — в протоколах отходов) в табл. 1.3 была одна строка (лаборатория К), в
    программе — две; своего обхода справочника и протоколов здесь больше нет.

    Старый одностроковый ключ pek.lab («ООО Лаб (RA.RU.21XX)», без pek.labs)
    разбирается на наименование и реквизиты аттестата (_split_lab); программа
    печатает эту строку целиком в графе наименования — расхождение передано
    владельцу pek_program.labs. Пустое → «-»."""
    def row(d: dict) -> dict:
        return {"name": str(d.get("name") or d.get("lab") or "").strip() or "-",
                "address": str(d.get("address") or "").strip() or "-",
                "certificate": str(d.get("certificate") or d.get("attestation")
                                   or d.get("lab_attestation") or "").strip() or "-"}

    if not pek.get("labs") and pek.get("lab"):
        return [_split_lab(pek["lab"])]
    from ecodoc.development.pek_program import labs
    return [row(x) for x in labs(ctx)]


def _lab_address_gaps(labs: list[dict], pek: dict) -> list[str]:
    """Пробелы графы 3 табл. 1.3: у лаборатории перечня (_lab_rows) нет
    адреса — в таблице прочерк, в XML <Адрес> пуст (ПЛ-23: у лаборатории из
    протоколов адреса в базе нет). Адрес не выдумывается — куда внести:
    явный перечень pek.labs, иначе справочник лабораторий площадки.

    Ревью ЗП-1: подсказка называет аттестат лаборатории и просит запись
    «наименование + аттестат + адрес» — запись справочника только с именем и
    адресом склеивалась с записью протокола лишь по аттестату, и лаборатория
    печаталась дважды (теперь pek_program.labs сливает и такую запись, но
    аттестат в подсказке — защита и от разных написаний имени)."""
    def known(v) -> bool:
        return v not in ("", "-", None)

    out: list[str] = []
    for lab in labs:
        if known(lab.get("address")):
            continue
        has_name, cert = known(lab.get("name")), lab.get("certificate")
        name = lab.get("name") if has_name else f"с аттестатом {cert}"
        fields = ["наименование" if has_name else
                  "наименование (в базе его нет — по аттестату лаборатории)"]
        fields.append(f"аттестат аккредитации {cert}" if known(cert)
                      else "аттестат аккредитации (в базе его нет — по аттестату "
                           "лаборатории)")
        fields.append("адрес")
        what = ", ".join(fields)
        # ключи базы (pek.labs / прежний pek.lab / extra.labs) — словами (ЗП-10)
        if pek.get("labs"):
            where = f"дополните запись этой лаборатории — {what}: {LABS_PLACE}"
        elif pek.get("lab"):
            where = ("прежняя однострочная запись лаборатории адреса не хранит — внесите "
                     f"лабораторию в перечень — {what}: {LABS_PLACE}")
        else:
            where = ("внесите запись этой лаборатории в справочник лабораторий площадки — "
                     f"{what}: {SITE_LABS_PLACE}")
        g = f"у лаборатории {name} нет адреса — графа 3 табл. 1.3 ({where})"
        if g not in out:
            out.append(g)
    return out


def _controlled_names(ctx, pek: dict) -> list[str]:
    """Таблица 2.1: явный перечень pek.air_controlled → вещества
    плана-графика программы ПЭК (pek_program.plan_air: ИЗАВ отчётной
    стадии, без веществ эксплуатации у стройплощадки) → вещества сводки
    инвентаризации (К2: _air_rows — air_inventory.substance_totals, та же,
    что в XML <Выбросы>).

    Откат — та же сводка, что в XML: без второго перечня «чужих» кодов.
    У стройплощадки без ИЗАВ отчётной стадии перечня нет — как план-график
    программы (проба B ревизии: откат на все ctx.pollutants давал 12 имён с
    бензином 2704 эксплуатации и «Углеводородами» 0401 при пустой таблице
    2.2)."""
    controlled = _names(pek.get("air_controlled"))
    if not controlled:
        from ecodoc.development.pek_program import plan_air
        controlled = _names({"code": r.get("code"), "name": r.get("name")}
                            for r in plan_air(ctx)
                            if not str(r.get("name") or "").startswith("["))
    if not controlled:
        controlled = _names({"code": r["code"], "name": r["name"]}
                            for r in _air_rows(ctx, _control_rows(ctx, pek)))
    return controlled


def _observed_names(pek: dict) -> list[str]:
    """Таблица 2.3: pek.air_observed, иначе вещества наблюдений
    (pek.air_monitoring / results)."""
    return _names(pek.get("air_observed")) or \
        _names(m.get("substance") for m in _monitoring_rows(pek))


def _first(d: dict, *keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return v
    return ""


def _construction_without_izav(ctx, rows22: list[dict]) -> bool:
    """Стройплощадка (отчётная стадия «строительство») без ИЗАВ отчётной
    стадии с веществами (строки таблицы 2.2 пусты) — проба B ревизии.
    Выбросов стройки, разнесённых по источникам, в базе нет: сводка
    air_inventory без источников взяла бы всю вкладку ВЫБРОСЫ вместе с
    веществами эксплуатации будущего здания, а частичная Σ выбросов стройки
    в чистовике — выдуманный факт. Таблица 2.1, XML <ПланГрафикКонтроля> и
    <Выбросы> пусты (как план-график программы), пробел в gaps()."""
    from ecodoc.development.pek_program import is_construction
    return is_construction(ctx) and not rows22


def _air_rows(ctx, rows22: list[dict]) -> list[dict]:
    """Вещества и массы XML <Выбросы> (и отката таблицы 2.1) — ОДНА сводка
    на все документы базы: air_inventory.substance_totals (К2). Строка:
    {code, name, g_s, t_year (float — Σ т/год по источникам отчётной
    стадии), from_sources, …}. Правило включения — там же (_aggregate):
    при заданной стадии площадки вещество вкладки ВЫБРОСЫ без источника
    отчётной стадии в сводку не идёт (summary_notes()['foreign']), у
    завода без стадии — идёт с массой вкладки (from_sources=False); 0401
    «углеводороды» — дубль 2704/2732 той же массы — выброшен. Второго
    правила strict здесь нет: прежняя копия (_strict_stage/_excluded_codes
    поверх ctx.pollutants с массами вкладки) держала Σ XML = Σ сводки
    только пока массы вкладки равны Σ источников (ревью волны B, заход 2:
    завод 0,8+1,5 т по источникам при 1,0+2,0 во вкладке давал в XML 3,0
    при 2,3 в инвентаризации; вещество только у источника в XML
    отсутствовало). У стройплощадки без ИЗАВ отчётной стадии — пусто
    (_construction_without_izav)."""
    if _construction_without_izav(ctx, rows22):
        return []
    from ecodoc.development.air_inventory import substance_totals
    return substance_totals(ctx)


def _air_notes(ctx, rows22: list[dict]) -> dict:
    """Чем XML <Выбросы> отличается от вкладки ВЫБРОСЫ (для gaps()):
    'foreign' — вещества вкладки без источника отчётной стадии, в сводку
    не включённые (строгая стадия; air_inventory.summary_notes);
    'tab_mass' — строки сводки с массой вкладки без источника (завод без
    стадии; только при источниках с веществами — иначе сравнивать не с
    чем); 'mismatch' — Σ по источникам и масса вкладки расходятся > 5 %
    (air_inventory.mass_mismatch; в XML идёт Σ источников). У стройплощадки
    без ИЗАВ отчётной стадии всё пусто: выбросы не включены целиком — свой
    пробел."""
    out: dict = {"foreign": [], "tab_mass": [], "mismatch": []}
    if _construction_without_izav(ctx, rows22):
        return out
    from ecodoc.development.air_inventory import (mass_mismatch, substance_totals,
                                                  summary_notes)
    out["foreign"] = list(summary_notes(ctx)["foreign"])
    if rows22:
        out["tab_mass"] = [r for r in substance_totals(ctx) if not r.get("from_sources")]
    out["mismatch"] = mass_mismatch(ctx)
    return out


def _tab_mass_gap(ctx, rows22: list[dict]) -> str:
    """Пробел о массе вещества без источника (Х-198, ЗП3-11; объект В: вещество у
    ИЗАВ — 0 т, во вкладке ВЫБРОСЫ 0,000026 т): сводка инвентаризации
    берёт массу вкладки, она идёт в XML <Выбросы>, а отчёт об этом молчал —
    инвентаризация, НДВ и программа ПЭК называли (ревью ЗП-2 NUM № 2). Те же
    слова (air_inventory.tab_mass_gap). Только при веществе, записанном у
    источника отчётной стадии с нулевой массой (from_sources): вещество без
    источников у площадки без стадии уже называет пробел _air_notes
    ['tab_mass'] («есть в сводке …, но нет у источников»). Нет — «»."""
    if not rows22 or _construction_without_izav(ctx, rows22):
        return ""
    from ecodoc.development import air_inventory as ai
    if not any(r.get("from_sources") for r in ai.tab_mass_rows(ctx)):
        return ""
    return ai.tab_mass_gap(
        ctx, " (XML <Выбросы>); в таблице 2.2 и XML <КонтрольИсточников> (г/с по "
             "источникам) строки без источника нет")


def _t_xml(value) -> str:
    """Масса сводки (float из air_inventory) в XML <МассаВсего> и пробелах:
    точка, без экспоненты и шума float, до 10 знаков после точки — значение
    сводки не округляется (т/период в базе с 6–7 знаками), Σ по XML равна
    Σ сводки; пусто — «»."""
    from ecodoc.development.air_inventory import fmt
    return fmt(value, 10)


def _control_rows(ctx, pek: dict) -> list[dict]:
    """Строки таблицы 2.2 — ИЗАВ отчётной стадии (air_inventory.sources) +
    поля контроля из тех же записей extra.emission_sources.

    * тип ИЗАВ — ключ org записи sources() (air_inventory.source_org, ПЛ-155):
      False — неорганизованный, True — организованный, None — тип не
      определён (вне стройки метод не утверждается: факт и норматив только
      явные / по признаку измерения, примечание пустое, в черновике
      «[требуется: тип источника]», пробел _untyped_control_gap);
    * норматив (гр. 7): g_s_norm записи; у расчётного метода
      (неорганизованный ИЗАВ или стадия «строительство» — как в
      pek_program.plan_air) без него норматив = г/с инвентаризации (НДВ
      стройплощадки = результат инвентаризации); у инструментального без
      g_s_norm — пусто (пробел в gaps);
    * у записи из ПРОЕКТА (source «ООС»/«НДВ»/«проект» —
      sanitize_sources.is_project_mass) г/с — это норматив проекта НДВ:
      без g_s_norm он идёт в гр. 7, а факт — только явный
      (g_s_fact/fact_g_s/fact) или g_s при measured=True / дате отбора;
      иначе завод с загруженным проектом НДВ и без протоколов за год
      выглядел бы как выполненный инструментальный контроль с фактом =
      проекту (ревью зоны R, № 2);
    * факт (гр. 8) у учётной записи (инвентаризация, отчёт ПЭК,
      протоколы): g_s_fact / fact_g_s / fact; иначе g_s записи — у
      инструментального метода (инвентаризация завода по № 871 —
      измерения), у расчётного только при measured=True, дате отбора проб
      или заданном нормативе (старый формат «g_s_norm + g_s»); иначе
      прочерк и примечание «расчётный метод» — проектный расчёт за факт
      не выдаётся;
    * превышение (гр. 9) = гр. 8 / гр. 7.

    Сырые записи сопоставляются с перечнем sources() по ключу (номер,
    стадия), а не по позиции: sources() сортирует перечень по номеру ИЗАВ,
    а записи в базе лежат в порядке ввода (ЭКОДОК-3: 6504 раньше 6501;
    ЭКОДОК-4: 0002/0006/0007/0003) — по zip поля контроля уходили чужому
    источнику (ревью зоны R, № 1). Дубль номера в одной стадии — вещества
    объединяются."""
    from ecodoc.core import sanitize
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.development.air_inventory import sources
    srcs = sources(ctx)

    def skey(number, name, stage) -> tuple:
        return (ss.effective_number(number, name) or str(number or "").strip(),
                ss.norm_stage(stage))

    # сырые записи по ключу (номер, стадия): {ключ: {ключ вещества: запись}}
    raw_by_key: dict[tuple, dict] = {}
    raw_rec: dict[tuple, dict] = {}
    for rec in ss.report_sources(ctx):
        k = skey(rec.get("number"), rec.get("name"), rec.get("stage"))
        subs = raw_by_key.setdefault(k, {})
        raw_rec.setdefault(k, rec)
        for p in (rec.get("pollutants") or []):
            if isinstance(p, dict):
                pk = sanitize.norm_code(p.get("code")) or \
                    str(p.get("name") or "").strip().lower()
                subs.setdefault(pk, p)
    rows: list[dict] = []
    for s in srcs:
        k = skey(s["number"], s["name"], s.get("stage"))
        rec = raw_rec.get(k, {})
        raw_subs = raw_by_key.get(k, {})
        # ПЛ-155 (P4-39): тип ИЗАВ — ключ org записи air_inventory.sources()
        # (одно правило source_org с инвентаризацией, 2-ТП, НДВ, программой
        # ПЭК), а не слово в kind: «площадной» / код УПРЗА «3» —
        # неорганизованный. Тип не определён (org is None) вне стройки — ни
        # инструментальный (г/с инвентаризации за факт не выдаётся), ни
        # расчётный (норматив = г/с не подставляется, «расчётный метод» не
        # пишется): метод не утверждается, пробел в gaps (_untyped_control_gap)
        build = s.get("stage") == ss.STAGE_BUILD
        calc = s.get("org") is False or build
        untyped = s.get("org") is None and not build
        project = ss.is_project_mass(s.get("source") or rec.get("source"))
        for p in s["pollutants"]:
            key = sanitize.norm_code(p["code"]) or p["name"].strip().lower()
            rp = raw_subs.get(key, {})
            g_s = p.get("g_s", "")
            # отрицательная масса (г/с инвентаризации, записанный норматив или
            # факт) — пробел, а не вычитание: правило сводки инвентаризации
            # (Х-93 п. 1); раньше −0,01 г/с у ИЗАВ 0002 уменьшал Σ гр. 7 и XML
            # <КонтрольИсточников> до 0,218 при 0,228 в сводке (Х-99)
            negative = _negative(g_s)
            if negative:
                g_s = ""
            norm = _first(rp, "g_s_norm", "norm_g_s", "pdv_g_s", "pdv")
            if _negative(norm):
                norm, negative = "", True
            if norm == "" and (calc or project):
                norm = g_s
            fact = _first(rp, "g_s_fact", "fact_g_s", "fact")
            if _negative(fact):
                fact, negative = "", True
            date = _first(rp, "date", "sample_date", "measured_at")
            if fact == "" and g_s not in ("", None):
                if project:
                    measured = bool(s.get("measured")) or date != ""
                else:
                    measured = ((not calc and not untyped) or s.get("measured")
                                or date != "" or rp.get("g_s_norm") not in (None, ""))
                if measured:
                    fact = g_s
            note = str(_first(rp, "note", "protocol") or "")
            if negative and not note:
                # причина пустых граф — в gaps() (validate: «отрицательная масса»)
                note = _req(pek, "масса выброса — в базе отрицательная, не взята")
            elif fact == "" and not note:
                note = _req(pek, "тип источника") if untyped else "расчётный метод"
            rows.append({
                "workshop_no": str(_first(rec, "workshop_no") or ""),
                "workshop": str(_first(rec, "workshop", "ceh") or s.get("workshop") or ""),
                "number": s["number"], "name": s["name"],
                "code": p["code"], "substance": p["name"],
                "norm": norm, "fact": fact if fact != "" else "-",
                "ratio": _ratio(fact, norm), "date": date,
                "exceed_cases": _first(rp, "exceed_cases"), "note": note,
                # тип ИЗАВ не определён (вне стройки) — для пробела в gaps
                "untyped": untyped,
                # отрицательная масса в записи — графы пустые (Х-99)
                "negative": negative})
    return rows


def _negative_gap(ctx, rows22: list[dict]) -> str:
    """Пробел об отрицательной массе выброса: записи сводки инвентаризации
    (air_inventory.negative_masses) и строки табл. 2.2 с отрицательным
    нормативом / фактом (rows22[]['negative']); нет — пусто."""
    from ecodoc.development import air_inventory as ai
    neg = [n for n in ai.negative_masses(ctx) if isinstance(n, dict)]
    rows = [r for r in rows22 if r.get("negative")]
    if not neg and not rows:
        return ""
    parts = [f"{n.get('code') or n.get('name') or '—'} — {n.get('where') or '—'}, "
             f"{ai.fmt(n.get('value'), 10).replace('.', ',')} {n.get('unit') or ''}".rstrip()
             for n in neg]
    if not parts:
        parts = [f"{_code(r.get('code')) or r.get('substance') or '—'} — ИЗАВ № {r.get('number') or '—'}"
                 for r in rows]
    return ("отрицательная масса выброса: " + "; ".join(parts)
            + " — масса выброса не бывает отрицательной; в графы 7–9 таблицы 2.2, XML "
              "<КонтрольИсточников> и <Выбросы> она не взята (пробел, а не вычитание — как в "
              "сводке отчёта по инвентаризации); исправьте значение (вкладка ВЫБРОСЫ / "
              "отчёт об инвентаризации выбросов) или удалите запись"
            + ai.negative_tab_text(neg))


def _negative(value) -> bool:
    """Число записи отрицательное («-0.01», −0,01)? Пусто / не число — нет."""
    if value in (None, ""):
        return False
    try:
        return Decimal(str(value).replace(",", ".").replace(" ", "")) < 0
    except (InvalidOperation, ValueError):
        return False


def _untyped_control_gap(rows22: list[dict]) -> str:
    """Пробел о ИЗАВ таблицы 2.2 с неопределённым типом (ПЛ-155, P4-39):
    начало — теми же словами, что у инвентаризации и 2-ТП (air_inventory.
    gaps), затем — что это значит для отчёта: метод контроля не указан, г/с
    инвентаризации ни фактом, ни нормативом не подставлен. Одна строка на
    все такие ИЗАВ (первые шесть по имени, остальные числом); нет таких —
    пусто."""
    from ecodoc.development.air_inventory import izav_label
    labels: list[str] = []
    for r in rows22:
        if not r.get("untyped"):
            continue
        lbl = izav_label({"number": r.get("number"), "name": r.get("name")})
        if lbl not in labels:
            labels.append(lbl)
    if not labels:
        return ""
    more = f"; … и ещё {len(labels) - 6} ИЗАВ" if len(labels) > 6 else ""
    return ("тип источника выбросов не определён — в базе не сказано, организованный он "
            "или неорганизованный, а номер не из диапазонов 0001–5999 (организованные) / "
            "6001–9999 (неорганизованные): " + "; ".join(labels[:6]) + more
            + " — в табл. 2.2 метод контроля по нему не указан: г/с инвентаризации без "
              "признака измерения (дата отбора проб, признак замера, норматив г/с) за факт "
              "графы 8 не выдаётся и за норматив графы 7 не подставляется, примечание "
              "«расчётный метод» не пишется; укажите тип источника («организованный» или "
              "«неорганизованный»: " + SOURCE_KIND_PLACE + ")")


#: назначение передачи (core/waste_agg.transfer_kind) → индекс графы
#: таблицы 4.3 (0-based в строке из 12 граф: 7 обработка … 11 захоронение)
_KIND_COL = {"processing": 7, "util": 8, "neutral": 9, "storage": 10, "burial": 11}
_KIND_LABEL = {"processing": "обработка", "util": "утилизация",
               "neutral": "обезвреживание", "storage": "хранение",
               "burial": "захоронение"}
_KIND_WORDS = (("захорон", "размещ"), ("хранени",), ("утилиз", "рецикл"),
               ("обезвреж",), ("обработ", "сортиров"))


def _ambiguous_operations(ctx) -> list[str]:
    """Операции актов/получателей, в которых названо больше одного
    назначения («размещение/утилизация»): transfer_kind берёт первое по
    своему порядку, а эколог должен уточнить акт (план § 1.5)."""
    e = ctx.extra if isinstance(ctx.extra, dict) else {}
    ops = [str(a.operation or "") for a in ctx.waste_acts] + \
          [str(r.get("operation") or "") for r in (e.get("waste_receivers") or [])
           if isinstance(r, dict)]
    out: list[str] = []
    for op in ops:
        low = op.lower()
        hits = sum(1 for words in _KIND_WORDS if any(w in low for w in words))
        if hits > 1 and op not in out:
            out.append(op)
    return out


def _num_row(ws, r: int, n: int) -> None:
    """Строка нумерации граф «1 | 2 | …» — обязательный элемент всех таблиц
    бланка (стоит под шапкой в каждой таблице принятых отчётов)."""
    for col in range(1, n + 1):
        c = ws.cell(row=r, column=col, value=col)
        c.border = xlsx.BORDER
        c.alignment = xlsx.CENTER


def _leaves(spec) -> int:
    return sum(_leaves(x[1]) if isinstance(x, tuple) else 1 for x in spec)


def _depth(spec) -> int:
    return max((1 + _depth(x[1]) if isinstance(x, tuple) else 1)
               for x in spec) if spec else 1


def _header(ws, r: int, spec: list, depth: int | None = None,
            col: int = 1) -> int:
    """Многоярусная шапка по спецификации (строка — графа на всю высоту,
    (текст, [подграфы]) — группа). Возвращает номер строки под шапкой."""
    depth = depth or _depth(spec)
    for item in spec:
        if isinstance(item, tuple):
            text, children = item
            width = _leaves(children)
            rng = f"{get_column_letter(col)}{r}:" \
                  f"{get_column_letter(col + width - 1)}{r}"
            if width > 1:
                xlsx.merge(ws, rng, text, bold=True, fill=True)
            else:
                xlsx.cell(ws, f"{get_column_letter(col)}{r}", text, bold=True,
                          fill=True)
            _header(ws, r + 1, children, depth - 1, col)
            col += width
        else:
            c = get_column_letter(col)
            if depth > 1:
                xlsx.merge(ws, f"{c}{r}:{c}{r + depth - 1}", item, bold=True,
                           fill=True)
            else:
                xlsx.cell(ws, f"{c}{r}", item, bold=True, fill=True)
            col += 1
    return r + depth


def flat_headers(spec) -> list[str]:
    """Плоский список граф (нижний ярус) — для проверок состава граф."""
    out: list[str] = []
    for x in spec:
        out.extend(flat_headers(x[1]) if isinstance(x, tuple) else [x])
    return out


def _table(ws, r: int, title: str, headers: list, items, keys: list[str],
           numbered: bool = True, numeric: tuple = ()) -> int:
    """Типовая таблица бланка: заголовок, шапка (в т.ч. многоярусная),
    строка нумерации граф, данные.

    Незаполненная таблица печатается с шапкой и строкой прочерков — в
    принятых отчётах пустые таблицы формы физически присутствуют, а не
    пропускаются. numeric — ключи граф-чисел (массы, концентрации, проценты):
    их значения пишутся числовыми ячейками (_num_cell, В14), остальные —
    текстом (номера, даты, реквизиты). Возвращает номер первой свободной
    строки."""
    ncols = _leaves(headers)
    xlsx.merge(ws, f"A{r}:{get_column_letter(ncols)}{r}", title, bold=True,
               border=False)
    r = _header(ws, r + 1, headers)
    _num_row(ws, r, ncols)
    r += 1
    rows = [it for it in (items or []) if isinstance(it, dict)]
    if not rows:
        xlsx.data_row(ws, r, ["-"] * ncols)
        return r + 1
    num = set(numeric or ())
    for n, it in enumerate(rows, 1):
        vals = ([n] if numbered else []) + [
            _num_cell(it.get(k, "")) if k in num else it.get(k, "") for k in keys]
        xlsx.data_row(ws, r, vals)
        r += 1
    return r
