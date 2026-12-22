"""Декларация о плате за НВОС (XML + Excel).

Форма зависит от отчётного года (см. editions.py):

* за 2025 год — Приказ Минприроды России от 10.12.2020 № 1043 в ред. Приказа
  от 29.04.2025 № 241 (действует с 01.09.2025; 9 разделов расчёта, итоговая
  часть со строками 020=021…028, 130–215);
* за 2026 год и далее — Приказ Минприроды России от 01.04.2026 № 182
  (действует с 01.09.2026 по 01.09.2031; добавлен Раздел 10 — искусственные
  грунты, признанные отходами, строка 029, сдвинуты коды 139–149; срок,
  выпавший на выходной, переносится на следующий рабочий день).

Срок представления — до 10 марта года, следующего за отчётным.

Разделы расчёта: Р1 выбросы стационарными; Р2/Р3 сжигание/рассеивание ПНГ
в пределах/сверх; Р4 сбросы; Р5 отходы производства; Р6 ТКО; Р7 побочные
продукты производства; Р8 вскрышные/вмещающие породы; Р9 побочные продукты
животноводства; Р10 искусственные грунты (только № 182).

Печатная книга повторяет состав бланка: титул (поля 1–17 по принятой
декларации + СЗПК/МСП по действующей редакции), лист «Информация о суммах
платы», расчёт «стр.2» с кодами строк по выбранной редакции, лист «Информация
об авансовых платежах», Раздел 1 в 18 граф, Раздел 4 в 20 (ред. 241) или 19
(№ 182) граф с группировкой по выпускам, Разделы 5–10 по графам бланка со
строками «ИТОГО» и «Всего по тем классам опасности…».

Правило: каждая графа и строка взяты из текста Приложения 2; где в модели
данных нет — графа печатается пустой, а validate() предупреждает.
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from ecodoc.core import nvos as _nvos
from ecodoc.core.models import Issue, Medium, ReportContext
from ecodoc.core.money import D, fmt_money
from ecodoc.core.registry import register
from ecodoc.reports import _site
from ecodoc.render import xlsx
from ecodoc.render.xmlutil import el, write_tree
from ecodoc.reports.base import Report
from ecodoc.reports.declaration_nvos.calc import (
    EXCLUDED_PREFIX, SECTIONS, PaymentResult, calculate, display_codes,
    draft_reasons as _calc_draft_reasons)
from ecodoc.reports.declaration_nvos.editions import (
    KBK, KIND_RU, KIND_SECTIONS, Edition, edition_for_year, rosprirodnadzor_for)

from lxml import etree
from openpyxl.utils import get_column_letter as _col

_BAND_RU = {"norm": "в пределах норматива", "limit": "в пределах лимита",
            "over": "сверх лимита/норматива"}

# Три способа исчисления авансового платежа (п. 4 ст. 16.4 ФЗ-7) — лист
# «Информация об авансовых платежах»; нужное отмечается знаком X
_ADV_METHODS = (
    ("quarter", "одна четвертая часть суммы платы за негативное воздействие "
                "на окружающую среду"),
    ("ndv", "одна четвертая часть суммы платы, определенная по НДВ, ВРВ "
            "(НДС, ВРС, лимитам на размещение отходов)"),
    ("pek", "по данным производственного экологического контроля"),
)
# синонимы значений ctx.extra['declaration']['advance_method']
_ADV_SYNONYM = {"quarter": "quarter", "1/4": "quarter", "q": "quarter",
                "ndv": "ndv", "vrv": "ndv", "limit": "ndv", "ндв": "ndv",
                "pek": "pek", "пэк": "pek"}

# Обратная совместимость: старые константы КБК (без пробелов — см. editions)
_KBK_AIR, _KBK_PNG, _KBK_WATER, _KBK_WASTE, _KBK_TKO = (
    KBK["air"], KBK["png"], KBK["water"], KBK["waste"], KBK["tko"])

# Характеристика объекта размещения отходов — четыре клетки бланка Разделов
# 5/6/8; отмечается знаком V. Ключ — значение extra['declaration']['oro']
# ['status'] (синонимы — для удобства ввода).
_ORO_STATUS = (
    ("groro", "Включен в государственный реестр объектов размещения отходов"),
    ("not_groro", "Не включен в государственный реестр объектов размещения "
                  "отходов"),
    ("no_impact", "Не оказывает негативное воздействие на окружающую среду"),
    ("decision", "Решение территориального органа Федеральной службы по "
                 "надзору в сфере природопользования об исключении негативного "
                 "воздействия на окружающую среду"),
)
_ORO_SYNONYM = {"groro": "groro", "гроро": "groro", "included": "groro",
                "not_groro": "not_groro", "нет": "not_groro",
                "no_impact": "no_impact", "decision": "decision"}

_AIR_SECTIONS = ("Р1", "Р2", "Р3")

#: префикс имени файла декларации, которую сдавать нельзя (ЗП3-8): в плату не
#: взяты записи вкладок ВЫБРОСЫ / СБРОСЫ или вкладка расходится со сводкой
#: выбросов — как у 2-ТП (воздух) и отчёта ПЭК (reports/tp2_air.DRAFT_PREFIX)
DRAFT_PREFIX = "ЧЕРНОВИК_"
#: префикс «форма объекту не нужна» (ставит сервер, gui/server.NOT_REQUIRED_PREFIX):
#: ЧЕРНОВИК_ встаёт после него — «НЕ_ТРЕБУЕТСЯ_ЧЕРНОВИК_<имя>»
NOT_REQUIRED_PREFIX = "НЕ_ТРЕБУЕТСЯ_"

#: причина ЧЕРНОВИК_ «объект не на учёте НВОС» (Х-287, приёмка ЗП-3: базы
#: объектов А и В выходили чистовиком с пустым «Код объекта»
#: и ПлатаВсего 0.00). Плата по проектным массам — по-прежнему по умолчанию
#: В-066 (а); решение «как выпускать» — вопрос пользователю (ACC2, умолчание
#: ЧЕРНОВИК_), переключатель — extra['declaration']['no_code']. Текст и
#: правило — core/nvos (ЗП-5, П4-15: общее с отчётом ПЭК), здесь — то же имя
NO_CODE_REASON = _nvos.NO_CODE_REASON
#: значения extra['declaration']['no_code']: «draft» (умолчание) — ЧЕРНОВИК_;
#: «not_required» — НЕ_ТРЕБУЕТСЯ_ЧЕРНОВИК_ (форма объекту без кода не нужна;
#: причина остаётся в листе «ЧЕРНОВИК» и элементе <Черновик>); база без
#: объектов — всегда ЧЕРНОВИК_ (нет данных, чтобы сказать «не требуется»)
NO_CODE_MODES = ("draft", "not_required")
#: та же причина для базы без объектов (ревью второго захода ЗП-4 RF: пустой
#: ctx.objects давал чистовик с пустым «Код объекта» и пустым <ОбъектыНВОС> —
#: тот же дефект; applicability для declaration-nvos в этом случае тоже None
#: «не поставлен на учёт», _registered_objects пуст). У ИП / котельной без
#: заполненной вкладки ОБЪЕКТ документ по-прежнему выпускается — черновиком
NO_OBJECTS_REASON = _nvos.NO_OBJECTS_REASON
#: значения extra['declaration']['rows_by'] — как печатать в листах Разделов 1,
#: 4–10 вещество (отход) с несколькими группами записей (вопрос о группах Кот /
#: Кст): «group» (умолчание, вариант (а)) — строка бланка на группу с одним Кот
#: (Кст), ставкой и Кинд, внутри группы массы и суммы складываются; графы Кот /
#: Кст у каждой строки свои, как <Строка> XML; «substance» (вариант (б)) — одна
#: строка на вещество (код ФККО) с суммой масс и плат, графы Кот / Кст, ставка
#: и Кинд при разных значениях групп пустые. Неизвестное значение — умолчание.
#: Установленный норматив / лимит (НДВ/ВРВ Раздела 1, НДС/ВРС Раздела 4, лимит
#: размещения Разделов 5, 6, 8) в варианте «group» печатается только в первой
#: строке вещества (кода ФККО), в следующих строках той же позиции графа пуста
ROWS_BY_MODES = ("group", "substance")


def _num(v):
    """Число графы листа; None (у групп строки разные значения) — пусто."""
    return "" if v is None else float(v)


def _air_fact_place() -> str:
    from ecodoc.core import places
    return places.json_place("признак «проектные массы выбросов приняты как фактические»",
                             '"air_fact_confirmed": true')


#: место ввода признака extra.air_fact_confirmed (поля в окне нет) — словами
AIR_FACT_PLACE = _air_fact_place()


def _decl_place(what: str, sample: str) -> str:
    """Место ввода настройки декларации, у которой нет поля в окне (данные
    площадки, раздел «Расширенно: все поля в формате JSON» вкладки ОБЪЕКТ):
    places.json_place(what, '"declaration": {<sample>}') — ключ базы
    (extra['declaration'][…]) в текст для пользователя не печатается (ЗП-10,
    GEN9-3)."""
    from ecodoc.core import places
    return places.json_place(what, '"declaration": {' + sample + "}")


def _add_shown(shown: dict, code, name, amount) -> None:
    """Сумма строк листа по позиции «код наименование» (отходы) — для сверки
    напечатанного листа с расчётом (DeclarationNVOS._sheet_sum_reasons)."""
    label = f"{code} {name}".strip()
    shown[label] = shown.get(label, Decimal("0")) + D(amount)


def _line_name(ln) -> str:
    """Наименование строки расчёта в печати и XML: масса пересчитана в форму
    позиции ставок (PayLine.rate_name — фосфаты «по фосфору» × 3,066 за
    2027–2030 → «Фосфат-ион», сноска *** № 2887-р) — наименование позиции,
    иначе — записи (ЗП-9, RT8-R2: строка «Фосфаты (по фосфору) | 0,6132 т»
    утверждала массу по фосфору, которой не было)."""
    return str(getattr(ln, "rate_name", "") or "").strip() or ln.name


def _line_note(ln) -> str:
    """Пояснение строки расчёта (PayLine.note — исходная масса записи ×
    множитель и т. п.) для печати и XML: с наименованием записи, если строка
    печатается под наименованием позиции ставок; пусто — пояснения нет."""
    note = str(getattr(ln, "note", "") or "").strip()
    if not note:
        return ""
    return f"{ln.name}: {note}" if _line_name(ln) != ln.name else note


def no_object_code(ctx: ReportContext) -> bool:
    """Ни один объект базы не на учёте НВОС (код не проходит nvos.is_valid),
    объектов нет — тоже: декларация только ЧЕРНОВИК_ (Х-287), расчёт платы не
    меняется. Обёртка core/nvos.no_object_code (ЗП-5, П4-15: правило общее с
    отчётом ПЭК); имя оставлено для прежних импортов."""
    return _nvos.no_object_code(ctx)


def no_code_reason(ctx: ReportContext) -> str:
    """Причина черновика «объект не поставлен на учёт НВОС» декларации (пусто
    — хоть один объект на учёте; объектов нет — NO_OBJECTS_REASON; код не по
    формату назван). Обёртка core/nvos.no_code_reason."""
    return _nvos.no_code_reason(ctx, "declaration-nvos")


def _strip_air(res: PaymentResult) -> None:
    """Обнулить разделы выбросов (Р1–Р3) в результате расчёта: строки
    убираются, итоги пересчитываются. Нуль — денежный, «0.00», как у прочих
    разделов (Х-287: было Decimal("0") → в XML <Раздел код="Р1">0</Раздел> и
    <ПлатаВыбросы>0</ПлатаВыбросы> рядом с «0.00» остальных)."""
    zero = Decimal("0.00")
    res.lines = [ln for ln in res.lines if ln.section not in _AIR_SECTIONS]
    for s in _AIR_SECTIONS:
        if s in res.by_section:
            res.by_section[s] = zero
    res.total_air = zero
    res.total = (D(res.total_water) + D(res.total_waste)).quantize(zero)


def air_not_counted(ctx: ReportContext, res: PaymentResult | None = None) -> bool:
    """Плата по выбросам не рассчитывается: массы выбросов, ВЗЯТЫЕ В ПЛАТУ, —
    только проектные (ООС/НДВ), учёт не подтверждён (extra.air_fact_confirmed;
    dex В3(б)). Правило sanitize_sources.project_air_only, но по записям
    вкладки ВЫБРОСЫ без тех, что расчёт целиком не взял в плату (res.excluded:
    испорченные, без кода, вне сводки отчётной стадии…): иначе мусор с пустым
    source снимал «только проект», и черновик испорченной базы считал плату за
    выбросы, которой после исправления базы не будет (ревью ЗП3-8, объекты А /
    В: 1 996,35 / 1 032,33 в черновике → 0 после «Проверки данных»).
    Решение одно для черновика и для исправленной базы; переключатель —
    extra.air_fact_confirmed = true (проектные массы приняты как фактические:
    выбросы в плате по сводке отчётной стадии)."""
    from ecodoc.core import sanitize_sources as ss
    if (getattr(ctx, "extra", None) or {}).get("air_fact_confirmed"):
        return False
    if res is None:
        res = calculate(ctx)
    dropped = {e.get("index") for e in res.excluded
               if e.get("medium") == "air" and e.get("field") == "record"}
    def positive(p) -> bool:
        for k in ("mass_norm", "mass_limit", "mass_over"):
            try:
                if D(getattr(p, k, None)) > 0:
                    return True
            except (ValueError, TypeError, ArithmeticError):
                continue
        return False
    with_mass = [p for i, p in enumerate(ctx.pollutants)
                 if p.medium == Medium.AIR and i not in dropped and positive(p)]
    return bool(with_mass) and all(ss.is_project_mass(p.source) for p in with_mass)


@register
class DeclarationNVOS(Report):
    code = "declaration-nvos"
    title = "Декларация о плате за НВОС"

    def __init__(self, context: ReportContext):
        super().__init__(context)
        self._calc: PaymentResult | None = None
        self._air_skip = False
        # плата по выбросам до снятия (масса, руб.) — что будет при подтверждении
        self._air_if_confirmed: tuple[Decimal, Decimal] | None = None
        # напечатанные итоги листов разделов (_sheets_printed): (ключ, итоги)
        self._printed_cache: tuple | None = None

    @property
    def calc(self) -> PaymentResult:
        if self._calc is None:
            res = calculate(self.ctx)
            self._air_skip = air_not_counted(self.ctx, res)
            air = [ln for ln in res.lines if ln.section in _AIR_SECTIONS]
            self._air_if_confirmed = (sum((ln.mass for ln in air), Decimal(0)),
                                      sum((ln.amount for ln in air), Decimal(0)))
            if self._air_skip:
                _strip_air(res)
            self._calc = res
        return self._calc

    def _air_not_counted(self) -> bool:
        """Массы выбросов, взятые в плату, — только проектные (ООС/НДВ) и
        учётом не подтверждены: плата по выбросам не рассчитывается (dex В3(б):
        проект становится фактом только при явном подтверждении — без факта
        пустые графы и предупреждение; ревью Opus, В5) — air_not_counted."""
        self.calc
        return self._air_skip

    # ---- ЧЕРНОВИК_ (ЗП3-8) ---------------------------------------------
    def draft_reasons(self) -> list[str]:
        """Почему декларация выходит только ЧЕРНОВИК_ (пусто — чистовик): в
        плату не взяты записи вкладок ВЫБРОСЫ / СБРОСЫ (вещество воздуха без
        кода, вне сводки отчётной стадии, помеченное признаком испорченной
        базы; сброс с признаком), вкладка ВЫБРОСЫ расходится со сводкой выбросов
        больше 5 % (air_inventory.mass_mismatch), корзины лимит / сверх больше
        массы сводки — calc.draft_reasons. Если плата по выбросам не
        рассчитывается (массы только проектные), причины по выбросам на суммы
        документа не влияют; черновик дают только записи вкладки ВЫБРОСЫ, без
        которых принято само это решение (испорченные / без кода / вне сводки),
        — с пояснением, что будет с выбросами после исправления базы и при
        подтверждении учёта (ревью ЗП3-8).

        Первой — причина «объект не поставлен на учёт НВОС» (Х-287): кода
        НВОС нет ни у одного объекта базы (no_object_code), в том числе когда
        объектов нет вовсе (NO_OBJECTS_REASON) — декларацию подаёт лицо,
        поставившее объект на учёт; чистовик с пустым «Код объекта» не
        выпускается.

        Затем — записи-дубли отхода с размещением (_same_code_draft_reasons:
        плата начисляется по каждой записи, дубль удвоил бы её молча; текст —
        тот же, что у 2-ТП (отходы) и отчёта ПЭК).

        Последними — расхождения листов разделов печатной формы с расчётом
        (_sheet_sum_reasons): сумма строк листа не равна плате раздела."""
        skip = self._air_not_counted()
        reasons = _calc_draft_reasons(self.calc, air_counted=not skip,
                                      if_confirmed=self._air_if_confirmed if skip else None)
        no_code = no_code_reason(self.ctx)
        return (([no_code] if no_code else []) + list(reasons)
                + self._same_code_draft_reasons() + self._sheet_sum_reasons())

    def _same_code_draft_reasons(self) -> list[str]:
        """Причина ЧЕРНОВИК_ «код записан в перечне дважды с одинаковыми
        данными — объедините записи» — общее правило форм с перечнем отходов
        (core/waste_agg.merge_same_code / same_code_draft_reasons), но только
        по группам одинаковых записей с размещением (placed_norm + placed_over
        > 0, waste_agg.placed_dup_notes): плата за размещение начисляется по
        каждой записи, и дубль удвоил бы её. Записи одного кода с разным Кст
        (части кода, В-076) — не дубль; разные классы в записях кода — своё
        предупреждение (_waste_class_issues)."""
        from ecodoc.core import waste_agg as _wa
        return _wa.same_code_draft_reasons(
            _wa.placed_dup_notes(_wa.merge_same_code(self.ctx.wastes or [])[1]))

    #: листы разделов, где строки расчёта сводятся в строки бланка
    _GROUPED_SHEETS = {"Р1": "Раздел 1 (выбросы)", "Р4": "Раздел 4 (сбросы)",
                       "Р5": "Раздел 5 (отходы)", "Р6": "Раздел 6 (ТКО)",
                       "Р7": "Раздел 7 (побочные продукты)", "Р8": "Раздел 8 (породы)",
                       "Р9": "Раздел 9 (животноводство)", "Р10": "Раздел 10 (грунты)"}

    #: построители листов разделов со сводкой строк (возвращают _sheet_printed)
    _SHEET_BUILDERS = {"Р1": "_sheet_section1", "Р4": "_sheet_section4",
                       "Р5": "_sheet_section5", "Р6": "_sheet_section6",
                       "Р7": "_sheet_section7", "Р8": "_sheet_section8",
                       "Р9": "_sheet_section9", "Р10": "_sheet_section10"}

    @staticmethod
    def _sheet_printed(total, rows: dict) -> dict:
        """Что построитель листа напечатал: {"total": «Итого» графы «сумма
        платы, всего», "rows": {подпись позиции: сумма её строк}} — подпись
        вещества — наименование, отхода — «код наименование»."""
        return {"total": D(total), "rows": dict(rows)}

    def _sheet_shown(self, sect: str) -> bool:
        """Печатается ли лист раздела (те же условия, что в render_print)."""
        lines = any(ln.section == sect for ln in self.calc.lines)
        if sect in ("Р1", "Р4", "Р5"):
            return True
        if sect == "Р6":
            return D(self.calc.by_section.get("Р6", 0)) > 0 or lines
        if sect == "Р10":
            return bool(self.edition.has_section10) and lines
        return lines

    def _grouped_printed(self, sect: str) -> dict:
        """Запасной путь сверки (построитель не вернул напечатанное): сумма
        корзин сводки строк (Разделы 1 и 4 — _group_by_substance, 5–10 —
        _waste_rows) по подписям позиций."""
        lines = [ln for ln in self.calc.lines if ln.section == sect]
        waste = sect not in ("Р1", "Р4")
        per, order = (self._waste_rows(sect) if waste else
                      self._group_by_substance(lines, self._rows_by() == "group"))
        rows: dict = {}
        for k in order:
            d = per[k]
            n = f"{d.get('code', '')} {d['name']}".strip() if waste else str(k[1])
            rows[n] = rows.get(n, Decimal("0")) + sum(d["amt"].values(), Decimal("0"))
        return self._sheet_printed(sum(rows.values(), Decimal("0")), rows)

    def _sheets_printed(self) -> dict:
        """Напечатанные итоги листов разделов: построители (_SHEET_BUILDERS)
        вызываются на черновой книге — сверяется то, что лист на самом деле
        печатает в «Итого», а не повтор группировки. Один раз на расчёт и
        вариант rows_by."""
        key = (id(self.calc), self._rows_by())
        cache = getattr(self, "_printed_cache", None)
        if cache and cache[0] == key:
            return cache[1]
        wb = xlsx.new_workbook()
        out: dict = {}
        for sect, meth in self._SHEET_BUILDERS.items():
            if not self._sheet_shown(sect):
                continue
            try:
                got = getattr(self, meth)(wb)
            except Exception:                       # noqa: BLE001 — сбой листа покажет сама печать;
                got = None                          # проверка (validate) не падает, сверка — по группировке
            out[sect] = got if isinstance(got, dict) and "total" in got \
                else self._grouped_printed(sect)
        self._printed_cache = (key, out)
        return out

    def _sheet_sum_reasons(self) -> list[str]:
        """Страховка печатной формы: «Итого» листа раздела (графа «сумма
        платы, всего»), которое напечатал его построитель (_sheets_printed:
        Разделы 1, 4–10 строятся на черновой книге), равно плате раздела по
        расчёту (calc.by_section — она же на листе «стр.2» и в XML). Если лист
        потерял часть платы (сводка строк потеряла группу Кот / Кст — ревью
        ЗП-5; цикл листа не сложил корзину «сверх» — ЗП-7) — причина
        ЧЕРНОВИК_ с позициями, у которых сумма на листе не та, а не чистовик с
        меньшим «Итого»."""
        def rub(v) -> str:
            return fmt_money(v).replace(".", ",") + " руб."

        c = self.calc
        out: list[str] = []
        printed_all = self._sheets_printed()
        for sect, sheet in self._GROUPED_SHEETS.items():
            if sect not in printed_all:
                continue
            lines = [ln for ln in c.lines if ln.section == sect]
            waste = sect not in ("Р1", "Р4")

            def label(code, name, waste=waste) -> str:
                # вещество — по наименованию (код строки — ключ ставки), отход —
                # код ФККО и наименование
                return f"{code} {name}".strip() if waste else str(name)
            printed = printed_all[sect]["rows"]
            counted: dict = {}
            first: dict = {}            # rows_by «substance»: код → наименование строки
            for ln in lines:
                # вещество — под тем наименованием, что печатает лист
                # (_group_by_substance: _line_name, в варианте (б) — первое у кода)
                nm = ln.name if waste else _line_name(ln)
                if not waste and ln.code and self._rows_by() != "group":
                    nm = first.setdefault(ln.code, nm)
                n = label(ln.code, nm)
                counted[n] = counted.get(n, Decimal("0")) + ln.amount
            got = printed_all[sect]["total"]
            want = D(c.by_section.get(sect, 0))
            if got == want:
                continue
            bad = [n for n in dict.fromkeys(list(counted) + list(printed))
                   if printed.get(n, Decimal("0")) != counted.get(n, Decimal("0"))]
            out.append(
                f"сумма строк листа «{sheet}» ({rub(got)}) не равна плате раздела "
                f"{sect[1:]} по расчёту ({rub(want)}; лист «стр.2» и XML) — проверьте "
                "записи: " + ("; ".join(bad) if bad else "всех веществ раздела"))
        return out

    def _no_code_mode(self) -> str:
        """extra['declaration']['no_code']: «draft» (умолчание, вопрос ACC2) или
        «not_required»; неизвестное значение — умолчание."""
        mode = str(self._decl_extra().get("no_code") or "").strip().lower()
        return mode if mode in NO_CODE_MODES else "draft"

    def _rows_by(self) -> str:
        """extra['declaration']['rows_by']: «group» (умолчание) или
        «substance» (ROWS_BY_MODES); неизвестное значение — умолчание."""
        mode = str(self._decl_extra().get("rows_by") or "").strip().lower()
        return mode if mode in ROWS_BY_MODES else "group"

    def draft_reason(self) -> str:
        """Причины черновика одной строкой (пусто — чистовик допустим)."""
        return "; ".join(self.draft_reasons())

    def _out_path(self, out_path: Path) -> Path:
        """Путь файла (xml и xlsx): при причинах черновика — с префиксом
        ЧЕРНОВИК_ (после «НЕ_ТРЕБУЕТСЯ_», если он уже в имени; уже стоящий не
        задваивается). Вызывающий (GUI, пакет к подаче, CLI) получает
        фактический путь. Объект без кода НВОС (Х-287) — ЧЕРНОВИК_; при
        extra['declaration']['no_code'] = «not_required» — ещё и НЕ_ТРЕБУЕТСЯ_
        впереди."""
        out_path = self._ensure_dir(out_path)
        name = out_path.name
        marked = name.startswith(NOT_REQUIRED_PREFIX)
        core = name[len(NOT_REQUIRED_PREFIX):] if marked else name
        if self.draft_reasons() and not core.startswith(DRAFT_PREFIX):
            core = DRAFT_PREFIX + core
        # «форма не нужна» — только объектам, которые в базе есть, но без кода;
        # базе без объектов — нет (нет данных ≠ «не требуется», как у заявки
        # НВОС в applicability, В-021 п. 1): там остаётся ЧЕРНОВИК_
        if (not marked and self._no_code_mode() == "not_required" and self.ctx.objects
                and no_object_code(self.ctx)):
            marked = True
        return out_path.with_name((NOT_REQUIRED_PREFIX if marked else "") + core)

    @property
    def edition(self) -> Edition:
        """Редакция формы по отчётному году (2025 → № 241, далее → № 182)."""
        return edition_for_year(self.ctx.period.year)

    # ------------------------------------------------------------------ #
    def validate(self) -> list[Issue]:
        from ecodoc.core.validators import inn_valid, ogrn_valid
        issues: list[Issue] = _site.issues(self.ctx)
        o = self.ctx.organization
        if not o.inn:
            issues.append(Issue("error", "ИНН", "не указан ИНН плательщика"))
        elif not inn_valid(o.inn):
            issues.append(Issue("error", "ИНН",
                                f"ИНН {o.inn} не проходит проверку контрольной "
                                f"суммы — вероятна опечатка"))
        if o.ogrn and not ogrn_valid(o.ogrn):
            issues.append(Issue("warning", "ОГРН",
                                f"ОГРН {o.ogrn} не проходит проверку — сверьте"))
        if not o.name:
            issues.append(Issue("error", "наименование", "не указано наименование организации"))
        # ПЛ-52 (P3-20): плата распределяется по ОКТМО объекта НВОС (лист «стр.2»,
        # строка 010), не организации; пустой ОКТМО организации при известном
        # объектном предупреждения не даёт (<Плательщик><ОКТМО> XML — свой)
        if not self._obj_oktmo():
            issues.append(Issue("warning", "ОКТМО",
                                "не указан ОКТМО объекта НВОС — обязателен для "
                                "распределения платы (лист «стр.2», строка 010)"))
        if not self.ctx.period.year:
            issues.append(Issue("error", "период", "не указан отчётный год"))
        if not self.ctx.objects:
            issues.append(Issue("warning", "объекты", "не указан ни один объект НВОС"))
        else:
            from ecodoc.calendar.engine import category_of
            # категория — по объектам декларации (на учёте НВОС, П4-15)
            objs = self._decl_objects()
            cats = {category_of(o) for o in objs}
            cats.discard("")
            if cats and cats == {"IV"}:
                who = ("все объекты" if len(objs) == len(self.ctx.objects)
                       else "все объекты на учёте НВОС")
                issues.append(Issue(
                    "error", "категория",
                    f"{who} — IV категории: такие объекты плату за НВОС "
                    "не вносят и декларацию не подают (п. 1 ст. 16.1 ФЗ-7). "
                    "Проверьте категорию во вкладке ОБЪЕКТ."))
        if not (self.ctx.pollutants or self.ctx.wastes):
            issues.append(Issue("error", "данные", "нет ни выбросов/сбросов, ни отходов — нечего декларировать"))
        for w in self.calc.warnings:
            issues.append(Issue("warning", EXCLUDED_PREFIX if w.startswith(EXCLUDED_PREFIX)
                                else "ставка", w))
        issues.extend(self._waste_class_issues())
        # ФИО руководителя (XML <Руководитель>, титул, подпись) в родительном
        # падеже — печатается как в карточке, молча не меняется; пробел —
        # общим правилом падежа (core/approver.head_fio)
        from ecodoc.core import approver
        fio_gap = approver.head_fio(self.ctx, "в декларации", card=True)[1]
        if fio_gap:
            issues.append(Issue("warning", "руководитель", fio_gap))
        reasons = self.draft_reasons()
        if reasons:
            issues.append(Issue(
                "warning", "черновик",
                f"декларация выпускается только как {DRAFT_PREFIX}: " + "; ".join(reasons)))
        # открытые вопросы о стадии площадки — массы выбросов идут по её стадии
        # (Х-92 п. 1: явная эксплуатация при стадии, выведенной программой;
        # те же слова, что у документов воздуха; зона B14 ЗП-1)
        from ecodoc.core import sanitize_sources as _ss
        for g in _ss.stage_gaps(self.ctx):
            issues.append(Issue("warning", "стадия площадки", g))
        issues.extend(self._object_issues())
        issues.extend(self._oktmo_issues())
        issues.extend(self._blank_gaps())
        return issues

    # строки «Код по ОКТМО объекта размещения…» листа «стр.2» по видам платы
    _PLACE_OKT_ROWS = {"waste": "091", "tko": "111"}

    def _calc_okt(self, kind: str) -> tuple[str, bool]:
        """(ОКТМО строки блока вида платы на листе «стр.2», подставлен ли
        ОКТМО плательщика). Выбросы, ПНГ, сбросы (031 / 051 / 071) — свой код
        из extra.declaration.oktmo[вид], иначе ОКТМО объекта НВОС (то же, что
        строка 010). Размещение отходов (091, 111 и блоки побочных продуктов,
        пород, животноводства, грунтов) — ОКТМО объекта РАЗМЕЩЕНИЯ из
        extra.declaration.oktmo[вид]; его нет — прежняя подстановка ОКТМО
        плательщика (общий случай не ломаем) с предупреждением _oktmo_issues."""
        own = str((self._decl_extra().get("oktmo") or {}).get(kind) or "")
        if own:
            return own, False
        if kind in ("air", "png", "water"):
            return self._obj_oktmo(), False
        payer = str(self.ctx.organization.oktmo or "")
        return payer, bool(payer)

    def _oktmo_issues(self) -> list[Issue]:
        """ПЛ-52 (P3-20, п. 3 и 5): подстановка ОКТМО плательщика в строке
        объекта размещения отходов при ненулевой сумме блока; объекты в разных
        муниципальных образованиях. В Порядке по приказу № 182 (скан, OCR:
        п. 6 — одна декларация по всем объектам субъекта РФ) отдельного
        правила о нескольких ОКТМО нет — только предупреждения."""
        out: list[Issue] = []
        ed = self.edition
        base = self._kind_base()
        for k in ed.kinds:
            if k in ("air", "png", "water"):
                continue
            code = self._PLACE_OKT_ROWS.get(k) or (ed.blocks[k][1] if k in ed.blocks else "")
            if not code or D(base.get(k, 0)) <= 0:
                continue
            value, payer = self._calc_okt(k)
            place = _decl_place("ОКТМО объекта размещения отходов для декларации",
                                f'"oktmo": {{"{k}": "11 цифр"}}')
            if payer:
                out.append(Issue(
                    "warning", "стр.2",
                    f"в строке {code} подставлен ОКТМО плательщика {value} — нужен ОКТМО "
                    f"объекта размещения отходов: {place}"))
            elif not value:
                out.append(Issue(
                    "warning", "стр.2",
                    f"в строке {code} не указан ОКТМО объекта размещения отходов: {place}"))
        objs = self._decl_objects()           # объекты декларации (П4-15)
        codes = list(dict.fromkeys(str(ob.oktmo) for ob in objs if getattr(ob, "oktmo", "")))
        if len(codes) > 1:
            first = objs[0]
            out.append(Issue(
                "warning", "стр.2",
                f"объекты расположены в разных муниципальных образованиях ({', '.join(codes)}) — "
                f"лист «стр.2» (строка 010) сформирован по объекту {first.code or first.name or '—'} "
                f"(ОКТМО {self._obj_oktmo()}); расчёт суммы платы по остальным ОКТМО в форму не "
                "вошёл — заполните его по каждому ОКТМО (в Порядке по приказу № 182 отдельного "
                "указания нет; п. 6 — одна декларация по объектам в одном субъекте РФ)"))
        return out

    def _blank_gaps(self) -> list[Issue]:
        """Графы бланка, для которых в модели нет данных: печатаются пустыми,
        а пользователя предупреждаем — чтобы пустая клетка не ушла в РПН
        незамеченной."""
        issues: list[Issue] = []
        decl = self._decl_extra()
        ed = self.edition
        if not self._rospr_name():
            issues.append(Issue(
                "warning", "титул, поле 2",
                "не определён территориальный орган Росприроднадзора: регион "
                "объекта не в справочнике — впишите наименование: "
                + _decl_place("территориальный орган Росприроднадзора для декларации",
                              '"rospr": "наименование органа"')))
        bs = self.calc.by_section
        if D(bs.get("Р4", 0)) > 0 and not decl.get("water_permit"):
            issues.append(Issue(
                "warning", "Раздел 4",
                "не указаны реквизиты документа, на основании которого "
                "осуществляются сбросы: "
                + _decl_place("документ на сбросы для декларации",
                              '"water_permit": {"number": "№ … от …"}')))
        if D(bs.get("Р4", 0)) > 0 and not decl.get("water_outlet"):
            issues.append(Issue(
                "warning", "Раздел 4",
                "не указан выпуск (номер, ОКТМО выпуска): "
                + _decl_place("выпуск сточных вод для декларации",
                              '"water_outlet": {"number": "1", "oktmo": "11 цифр"}')))
        waste_sections = [s for s in ("Р5", "Р6", "Р7", "Р8", "Р9", "Р10")
                          if D(bs.get(s, 0)) > 0]
        if waste_sections:
            if not decl.get("waste_permit"):
                issues.append(Issue(
                    "warning", "Разделы 5–10",
                    "не указаны реквизиты разрешительного документа на "
                    "размещение отходов: "
                    + _decl_place("разрешительный документ на размещение отходов для "
                                  "декларации", '"waste_permit": {"number": "№ … от …", '
                                                '"valid_until": "ДД.ММ.ГГГГ"}')))
            oro = decl.get("oro") or {}
            if not (oro.get("name") or oro.get("number")):
                issues.append(Issue(
                    "warning", "Разделы 5–10",
                    "не указан объект размещения отходов (наименование, "
                    "№ ГРОРО, адрес, характеристика): "
                    + _decl_place("объект размещения отходов для декларации",
                                  '"oro": {"name": "…", "number": "№ ГРОРО", "address": "…"}')))
            if not decl.get("waste_limits"):
                issues.append(Issue(
                    "warning", "Разделы 5–10",
                    "не указаны установленные лимиты на размещение отходов "
                    "по видам (графа 5): "
                    + _decl_place("лимиты на размещение отходов для декларации",
                                  '"waste_limits": {"код ФККО из 11 цифр": "т/год"}')))
        for kind in ("byprod", "rock", "livestock", "soil"):
            sects = KIND_SECTIONS[kind]
            if any(D(bs.get(s, 0)) > 0 for s in sects) and not self._kbk(kind):
                issues.append(Issue(
                    "warning", "стр.2",
                    f"КБК для «{KIND_RU[kind]}» в бланке не предзаполнен — укажите его: "
                    + _decl_place("КБК декларации", f'"kbk": {{"{kind}": "20 знаков"}}')))
        if D(bs.get("Р10", 0)) > 0 and not ed.has_section10:
            issues.append(Issue(
                "error", "Раздел 10",
                "искусственные грунты (Раздел 10) есть только в форме № 182 "
                "(декларация за 2026 год и позже); в форме ред. № 241 такой "
                "платы нет — проверьте вид отхода «грунт» у отходов"))
        return issues

    # ------------------------------------------------------------------ #
    def render_xml(self, out_path: Path) -> Path:
        out_path = self._out_path(out_path)
        o = self.ctx.organization
        per = self.ctx.period
        c = self.calc

        root = etree.Element("ДекларацияНВОС", version="0.1", форма=self.code,
                             редакция=self.edition.key)
        reasons = self.draft_reasons()
        if reasons:
            # сам факт черновика и причины — в файле (служебное — только в черновике)
            el(root, "Черновик", "; ".join(reasons))
        stamp = self._not_required_stamp()
        if stamp:
            # П4-17: «не требуется» по решению пользователя — и внутри файла
            el(root, "Применимость", stamp)
        # ── плательщик ──
        plat = el(root, "Плательщик")
        el(plat, "Наименование", o.name)
        el(plat, "ИНН", o.inn)
        el(plat, "КПП", o.kpp)
        el(plat, "ОГРН", o.ogrn)
        el(plat, "ОКТМО", o.oktmo)
        el(plat, "Адрес", o.address)
        el(plat, "Руководитель", o.director_name)
        el(root, "ОтчётныйГод", per.year)

        # ── объекты ── только на учёте НВОС (П4-15: без кода — после постановки
        # на учёт; ни одного на учёте — черновик, объекты базы как раньше)
        objs = el(root, "ОбъектыНВОС")
        for index, ob in enumerate(self._decl_objects()):
            x = el(objs, "Объект")
            el(x, "Код", ob.code)
            el(x, "Наименование", ob.name)
            el(x, "Категория", ob.category)
            if index == 0:
                el(x, "Адрес", self._obj_address(ob))
                el(x, "ОКТМО", self._obj_oktmo(ob))
            else:
                el(x, "Адрес", ob.address)
                el(x, "ОКТМО", ob.oktmo)

        # ── строки расчёта ──
        # <Код> — код вещества записи, а не ключ ставки «имя:…» (ЗП-5, П4-1)
        lines_el = el(root, "СтрокиРасчёта")
        for ln, code in zip(c.lines, self._shown_codes(c.lines)):
            x = el(lines_el, "Строка", среда=ln.medium, норматив=ln.band,
                   раздел=ln.section)
            el(x, "Код", code)
            # масса пересчитана в форму позиции ставок (фосфаты «по фосфору»
            # × 3,066 → «Фосфат-ион», PayLine.rate_name): наименование —
            # позиции, иначе строка утверждала бы «по фосфору 0,6132 т»
            el(x, "Наименование", _line_name(ln))
            el(x, "Масса", ln.mass)
            el(x, "Ставка", ln.rate)
            el(x, "КоэффИндексации", ln.k_ind)
            el(x, "КоэффНорматива", ln.k_band)
            el(x, "КоэффДоп", ln.k_extra)
            el(x, "Плата", ln.amount)
            if str(getattr(ln, "note", "") or "").strip():
                # пояснение строки (исходная масса записи × множитель) — в файле
                el(x, "Пояснение", _line_note(ln))

        # ── итоги ──
        tot = el(root, "Итоги")
        for key in SECTIONS:
            if key == "Р10" and not self.edition.has_section10:
                continue
            el(tot, "Раздел", c.by_section.get(key, Decimal("0.00")), код=key, наим=SECTIONS[key])
        el(tot, "ПлатаВыбросы", c.total_air)
        el(tot, "ПлатаСбросы", c.total_water)
        el(tot, "ПлатаОтходы", c.total_waste)
        el(tot, "ПлатаВсего", c.total)

        write_tree(root, out_path)
        return out_path

    # ------------------------------------------------------------------ #
    def render_print(self, out_path: Path) -> Path:
        out_path = self._out_path(out_path)
        wb = xlsx.new_workbook()
        bs = self.calc.by_section
        # порядок листов — как в печатной форме бланка: титул, «Информация о
        # суммах платы», расчёт, «Информация об авансовых платежах», разделы
        self._sheet_title(wb)          # стр.1 — титульный лист
        self._sheet_summary(wb)        # суммы платы по объектам НВОС
        self._sheet_calc(wb)           # стр.2 — расчёт суммы платы по разделам
        self._sheet_advances(wb)       # способ исчисления авансовых платежей
        self._sheet_section1(wb)       # Раздел 1 — выбросы, 18 граф по бланку
        if any(ln.section in ("Р2", "Р3") for ln in self.calc.lines):
            self._sheet_lines(wb, "Разделы 2-3 (ПНГ)", Medium.AIR.value,
                              sections=("Р2", "Р3"))
        self._sheet_section4(wb)       # Раздел 4 — сбросы по выпускам
        self._sheet_section5(wb)       # Раздел 5 — отходы производства, 27 граф
        # Разделы 6–10 — только при наличии платы: пустой лист ТКО/пород/грунтов
        # в принятых декларациях не печатают
        if D(bs.get("Р6", 0)) > 0 or any(ln.section == "Р6" for ln in self.calc.lines):
            self._sheet_section6(wb)
        if any(ln.section == "Р7" for ln in self.calc.lines):
            self._sheet_section7(wb)
        if any(ln.section == "Р8" for ln in self.calc.lines):
            self._sheet_section8(wb)
        if any(ln.section == "Р9" for ln in self.calc.lines):
            self._sheet_section9(wb)
        if self.edition.has_section10 and any(ln.section == "Р10"
                                              for ln in self.calc.lines):
            self._sheet_section10(wb)
        if self.draft_reasons():
            self._sheet_draft(wb)
        self._sheet_not_required(wb)
        xlsx.save(wb, out_path)
        return out_path

    def _not_required_stamp(self) -> str:
        """Штамп «не требуется» (ЗП-5, П4-17; точечная правка зоны RP): объект
        не на учёте НВОС и пользователь отметил «декларация не требуется»
        (extra['declaration']['no_code'] = «not_required») — тот же случай, в
        котором _out_path сам ставит НЕ_ТРЕБУЕТСЯ_, а core/applicability даёт
        «не требуется». Сервер (_mark_form_not_required) файлы с этим
        префиксом не штампует — штамп ставит генератор, как 2-ТП (воздух);
        текст — формат gui/server.stamp_not_required («ВНИМАНИЕ: …»),
        повторный штамп сервера второй не добавит. Иначе — «»."""
        if not (self._no_code_mode() == "not_required" and self.ctx.objects
                and no_object_code(self.ctx)):
            return ""
        from ecodoc.core import applicability
        warn = applicability.warning_for(self.ctx, self.code)
        return ("ВНИМАНИЕ: " + warn[:1].upper() + warn[1:]) if warn else ""

    def _sheet_not_required(self, wb) -> None:
        """Первый лист «ВНИМАНИЕ» со штампом _not_required_stamp (П4-17);
        нет штампа — ничего."""
        text = self._not_required_stamp()
        if not text:
            return
        from openpyxl.styles import Alignment, Font
        ws = wb.create_sheet("ВНИМАНИЕ", 0)
        ws["A1"] = text
        ws["A1"].font = Font(bold=True, color="C00000", size=12)
        ws["A1"].alignment = Alignment(wrap_text=True, vertical="top")
        ws["A3"] = "Сам документ — на следующих листах книги."
        ws.column_dimensions["A"].width = 110
        ws.row_dimensions[1].height = 16 * (len(text) // 95 + 1) + 4
        # открывается первым и один (как штамп gui/server._stamp_xlsx)
        for s in wb.worksheets:
            s.sheet_view.tabSelected = False
        ws.sheet_view.tabSelected = True
        wb.active = 0

    def _sheet_draft(self, wb):
        """Лист «ЧЕРНОВИК» (только у черновика, последним): почему декларацию
        сдавать нельзя и какие записи вкладок ВЫБРОСЫ / СБРОСЫ не взяты в
        плату — с массой и причиной."""
        ws = wb.create_sheet("ЧЕРНОВИК")
        xlsx.widths(ws, {"A": 10, "B": 16, "C": 46, "D": 16, "E": 70})
        xlsx.merge(ws, "A1:E1", "ЧЕРНОВИК — декларацию в таком виде не сдавать", bold=True,
                   border=False, align="left")
        r = 3
        for reason in self.draft_reasons():
            xlsx.merge(ws, f"A{r}:E{r}", reason, border=False, align="left")
            r += 1
        rows = self.calc.excluded
        if rows:
            r += 1
            xlsx.merge(ws, f"A{r}:E{r}", "Записи, не взятые в плату", bold=True, border=False,
                       align="left")
            r += 1
            for col, head in zip("ABCDE", ("Среда", "Код", "Наименование", "Масса, т", "Причина")):
                xlsx.cell(ws, f"{col}{r}", head, bold=True)
            r += 1
            from ecodoc.core import num
            medium_ru = {"air": "выброс", "water": "сброс"}
            field_ru = {"mass_limit": " (лимит ВСВ)", "mass_over": " (сверх лимита)"}
            for e in rows:
                xlsx.cell(ws, f"A{r}", medium_ru.get(e["medium"], e["medium"]))
                xlsx.cell(ws, f"B{r}", e["code"])
                xlsx.cell(ws, f"C{r}", e["name"], align="left")
                xlsx.cell(ws, f"D{r}", (num.doc(e["mass"]) or "0") + field_ru.get(e["field"], ""))
                xlsx.cell(ws, f"E{r}", e["reason"], align="left")
                r += 1

    # ---- общие помощники ----------------------------------------------
    def _shown_codes(self, lines) -> list[str]:
        """Код для графы «Код» по строкам расчёта (calc.display_codes по
        записям той же среды): ключ ставки «имя:…» не печатается — код записи
        (1317 «Ацетальдегид»), кода у записи нет — пусто (ЗП-5, П4-1).
        Код, отвергнутый расчётом (PayLine.rejected_code — в той же таблице
        ставок это другая позиция), не берётся и из записей: пары
        «среда, наименование, код» всех строк расчёта с rejected_code
        выпадают из записей — и для строки, переданной отдельно (_user_limit)."""
        from ecodoc.core import sanitize
        bad = {(ln.medium, sanitize.norm_name(ln.name), sanitize.norm_code(ln.rejected_code))
               for ln in (self.calc.lines or []) if getattr(ln, "rejected_code", "")}
        recs: dict = {}
        for p in self.ctx.pollutants:
            m = p.medium.value if isinstance(p.medium, Medium) else str(p.medium or "")
            if (m, sanitize.norm_name(p.name), sanitize.norm_code(p.code)) in bad:
                continue
            recs.setdefault(m, []).append((p.code, p.name))
        out = [""] * len(lines)
        for medium in dict.fromkeys(ln.medium for ln in lines):
            idx = [i for i, ln in enumerate(lines) if ln.medium == medium]
            for i, code in zip(idx, display_codes([lines[i] for i in idx], recs.get(medium, []))):
                out[i] = code
        return out

    def _norm_key(self, line) -> tuple:
        """Признак «норматив вещества уже напечатан» на листах Разделов 1 и 4:
        код записи, по которому _user_limit ищет норматив (sanitize.norm_code
        показанного кода строки), без кода — наименование записи
        (sanitize.norm_name). Раньше — пара (ключ ставки, наименование): один
        код под двумя наименованиями (две группы Кот) давал две «первые»
        строки, и НДВ 1,5 печатался в обеих — при сложении графы
        установленный выброс удваивался (ЗП-9, DOCS7-7)."""
        from ecodoc.core import sanitize
        code = sanitize.norm_code(self._shown_codes([line])[0]) if line is not None else ""
        if code:
            return ("code", code)
        return ("name", sanitize.norm_name(getattr(line, "name", "")))

    @staticmethod
    def _print_notes(ws, r: int, last_col: str, lines=(), notes=None) -> int:
        """Пояснения строк расчёта под таблицей листа — «Примечание. …» по
        одному на пояснение (notes или _line_note строк lines, без повторов);
        возвращает следующую свободную строку. Общее правило: непустой
        PayLine.note печатается и в xlsx, и в XML (<Пояснение>) — ЗП-9."""
        items = list(notes) if notes is not None else []
        for ln in lines or ():
            note = _line_note(ln)
            if note and note not in items:
                items.append(note)
        for note in items:
            xlsx.merge(ws, f"A{r}:{last_col}{r}", f"Примечание. {note}.", italic=True,
                       align="left", border=False)
            r += 1
        return r

    def _user_limit(self, limits, line, rate_key: str = "") -> dict:
        """Установленные НДВ/ВРВ (НДС/ВРС) пользователя для вещества строки —
        extra['declaration']['air_limits' | 'water_limits']: ключ — код как в
        документе («301», «0301», «1317») или наименование. Раньше искалось по
        PayLine.code — ключу ставки как есть: «301» и «1317» (вещество со
        ставкой по наименованию, ключ «имя:ацетальдегид») не находились, графы
        3–4 оставались пустыми (ревью ЗП-4 П4-R1). Теперь: код записи
        (display_codes, norm_code) → наименование (norm_name) → ключ ставки как
        есть (прежние базы)."""
        from ecodoc.core import sanitize
        if not isinstance(limits, dict) or not limits:
            return {}
        by_code: dict = {}
        by_name: dict = {}
        for k, v in limits.items():
            if not isinstance(v, dict):
                continue
            c = sanitize.norm_code(k)
            if c:
                by_code.setdefault(c, v)
            else:
                n = sanitize.norm_name(k)
                if n:
                    by_name.setdefault(n, v)
        code = sanitize.norm_code(self._shown_codes([line])[0]) if line is not None else ""
        if code and code in by_code:
            return by_code[code]
        name = sanitize.norm_name(getattr(line, "name", "")) if line is not None else ""
        if name and name in by_name:
            return by_name[name]
        lim = limits.get(rate_key) if rate_key else None
        return lim if isinstance(lim, dict) else {}

    def _decl_extra(self) -> dict:
        """Пользовательские реквизиты декларации из ctx.extra['declaration']."""
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        return e.get("declaration") or {}

    def _decl_objects(self) -> list:
        """Объекты декларации: на учёте НВОС (nvos.registered_objects — код
        проходит is_valid). Только они — в <ОбъектыНВОС>, «Код объекта» /
        ОКТМО / адресе листов разделов, строке 010 стр.2, листе сумм. Раньше —
        ctx.objects и ctx.objects[0]: объект без кода первым давал чистовик с
        пустым «Код объекта» и пустым <Код/> (ревью ЗП-4 П4-15). Ни одного на
        учёте — все объекты базы, как раньше (документ и так ЧЕРНОВИК_ с
        причиной no_code_reason; шапка называет объект)."""
        return _site.objects(self.ctx, with_address=False)

    def _first_object(self):
        """Объект шапок листов и стр.2 — первый из _decl_objects (None — нет)."""
        objs = self._decl_objects()
        return objs[0] if objs else None

    def _rospr_name(self) -> str:
        """Поле 2 титула: наименование ТО РПН — явно заданное пользователем,
        иначе по региону (коду) первого объекта НВОС или по ОКТМО."""
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        explicit = str(self._decl_extra().get("rospr") or e.get("rospr") or "")
        if explicit:
            return explicit
        ob = self._first_object()       # объект на учёте НВОС (П4-15)
        # ТО РПН подбирается по субъекту (78), а в базе префикс ОКТМО (40):
        # перевод и справочник всех управлений — editions.rosprirodnadzor_for.
        # Признаки по убыванию надёжности: код объекта НВОС, ОКТМО объекта /
        # площадки, код региона и согласованный адрес. ОКТМО организации
        # применяется, если территорию по объекту установить не удалось.
        nvos_code = str(getattr(ob, "code", "") or "")
        region = str(getattr(ob, "region_code", "") or "")
        oktmo = getattr(ob, "oktmo", "") or str(e.get("site_oktmo") or "")
        name = rosprirodnadzor_for(region, oktmo, nvos_code=nvos_code,
                                   address=self._obj_address(ob))
        return name or rosprirodnadzor_for("", self.ctx.organization.oktmo)

    def _kbk(self, kind: str) -> str:
        """КБК вида платы: пользовательский (extra['declaration']['kbk'])
        поверх справочника; хранится и печатается сплошными 20 цифрами."""
        user = (self._decl_extra().get("kbk") or {}).get(kind)
        val = str(user or KBK.get(kind, "") or "")
        return val.replace(" ", "")

    def _kind_base(self) -> dict:
        """Начисленная плата по видам платы (строки 040/060/080/100/120/132/…)."""
        bs = self.calc.by_section
        return {k: sum((D(bs.get(s, 0)) for s in KIND_SECTIONS[k]), Decimal("0"))
                for k in self.edition.kinds}

    def _kind_after_deduction(self) -> dict:
        """Строки 171–179: плата по виду минус затраты на мероприятия по
        снижению НВОС (строки 151–159); отрицательной быть не может."""
        decl = self._decl_extra()
        kinds = self.edition.kinds
        ded = {k: D(v) for k, v in (decl.get("deduction") or {}).items()
               if k in kinds}
        base = self._kind_base()
        out = {}
        for k in kinds:
            v = base[k] - ded.get(k, Decimal("0"))
            out[k] = v if v > 0 else Decimal("0")
        return out

    # Адрес объекта выбирает общий профиль площадки. Предупреждения о
    # подстановке адреса и ОКТМО выводятся при проверке декларации.
    def _site_extra(self) -> dict:
        return self.ctx.extra if isinstance(self.ctx.extra, dict) else {}

    def _obj_address(self, ob=None) -> str:
        # Ручной адрес заменяет собственный по выбору пользователя только
        # для основного объекта. У остальных сохраняем свои реквизиты.
        from ecodoc.core.site_profile import object_address_line
        chosen = self._first_object()
        if chosen is not None and (ob is None or ob is chosen):
            address = _site.objects(self.ctx)[0].address
            if not address or chosen.address:
                return address
            # Формат строки с собственным кадастровым номером сохранён.
            return object_address_line(self.ctx, chosen)
        if ob is not None and _nvos.is_valid(ob.code):
            return ob.address or ""
        return object_address_line(self.ctx, ob)

    def _obj_oktmo(self, ob=None) -> str:
        ob = ob if ob is not None else self._first_object()
        return ((getattr(ob, "oktmo", "") if ob else "")
                or str(self._site_extra().get("site_oktmo") or "")
                or self.ctx.organization.oktmo or "")

    def _object_issues(self) -> list[Issue]:
        """Объект без кода НВОС, подстановка реквизитов организации, проектные
        массы выбросов вместо учёта."""
        from ecodoc.core import sanitize_sources as ss
        out: list[Issue] = []
        e = self._site_extra()
        ob = self._first_object()       # объект на учёте НВОС (П4-15)
        if ob is not None and not ob.code:
            out.append(Issue(
                "warning", "объект",
                f"объект «{ob.name or '—'}» не поставлен на учёт (нет кода НВОС): "
                "плату вносит и декларацию подаёт лицо, поставившее объект на "
                "учёт; поле «Код объекта» останется пустым"))
        elif ob is not None:
            from ecodoc.core import nvos
            if not nvos.is_valid(ob.code):
                out.append(Issue(
                    "warning", "объект",
                    f"код объекта «{ob.code}» не похож на код НВОС (формат 40-0278-013459-П) "
                    "— сверьте с выпиской из реестра объектов НВОС"))
        # П4-15: рядом с объектом на учёте — объекты без кода НВОС: в
        # декларацию (<ОбъектыНВОС>, шапки листов, стр.2) не взяты — молча
        # пропадать не должны. Массы вкладок ВЫБРОСЫ / СБРОСЫ / ОТХОДЫ к
        # объекту в модели не привязаны: расчёт берёт все записи базы, и
        # текст исключения по объекту не обещает (ревью ЗП-5, М5-5)
        reg = _nvos.registered_objects(self.ctx)
        if reg:
            on_record = ", ".join(dict.fromkeys(_nvos.normalize(o.code) for o in reg))
            for o in self.ctx.objects:
                if any(o is r for r in reg):
                    continue
                code = str(getattr(o, "code", "") or "").strip()
                what = f"код «{code}» — не код НВОС" if code else "нет кода объекта"
                out.append(Issue(
                    "warning", "объект",
                    f"объект «{o.name or '—'}» не поставлен на учёт НВОС ({what}) — в "
                    "декларацию только после постановки на учёт (сначала заявка о "
                    f"постановке на учёт); декларация составлена по объектам на учёте: "
                    f"{on_record}; массы вкладок ВЫБРОСЫ/СБРОСЫ/ОТХОДЫ к объектам не "
                    "привязаны — в плату вошли все записи базы; записи объекта без кода "
                    "уберите или перенесите на его площадку"))
        if ob is not None and not ob.oktmo:
            if e.get("site_oktmo"):
                out.append(Issue("warning", "ОКТМО объекта",
                                 "у объекта нет ОКТМО — подставлен ОКТМО площадки: "
                                 f"{e.get('site_oktmo')}; ОКТМО объекта — графа «ОКТМО» "
                                 "таблицы «Объекты НВОС» (вкладка ОБЪЕКТ)"))
            elif self.ctx.organization.oktmo:
                out.append(Issue("warning", "ОКТМО объекта",
                                 "у объекта нет ОКТМО — подставлен ОКТМО организации "
                                 f"{self.ctx.organization.oktmo}; плата распределяется "
                                 "по ОКТМО места нахождения объекта (источника), а не "
                                 "организации — сверьте"))
        if self._air_not_counted():
            src = next((p.source for p in self.ctx.pollutants
                        if p.source and ss.is_project_mass(p.source)), "")
            unit = ss.project_mass_unit(self.ctx)
            out.append(Issue(
                "warning", "выбросы",
                "массы выбросов в базе — ПРОЕКТНЫЕ (" + (src or "раздел ООС")
                + f", {unit}), фактического учёта за отчётный год нет: нет учёта "
                "— плата по проектным массам не рассчитывается, Раздел 1 выпущен "
                "без строк (плата за выбросы = 0). Подтвердите учётом "
                "(журнал/отчёт ПЭК, инвентаризация) или, если проектные массы "
                "приняты как фактические, отметьте это: " + AIR_FACT_PLACE))
        return out

    def _object_head(self, ws, r: int, last_col: str, extra_rows=()) -> int:
        """Шапка объекта НВОС на листах разделов: категория, наименование,
        код, ОКТМО, адрес — одинаковый блок в Разделах 4–8 и 10."""
        o = self.ctx.organization
        ob = self._first_object()       # объект на учёте НВОС (П4-15)
        split = "F"   # подпись A..F, значение G..last
        head = [
            ("Категория объекта, оказывающего негативное воздействие "
             "на окружающую среду", (ob.category if ob else "")),
            ("Наименование объекта", ob.name if ob else ""),
            ("Код объекта", ob.code if ob else ""),
            ("ОКТМО объекта", self._obj_oktmo(ob)),
            ("Адрес объекта", self._obj_address(ob)),
        ] + list(extra_rows)
        for label, value in head:
            xlsx.merge(ws, f"A{r}:{split}{r}", label, align="left")
            xlsx.merge(ws, f"G{r}:{last_col}{r}",
                       value or "", align="left")
            r += 1
        return r

    def _oro_rows(self) -> list:
        """Блок объекта размещения отходов (Разделы 5/6/8): реквизиты
        разрешительного документа, наименование/№/адрес ОРО, характеристика
        (четыре клетки, нужное отмечено V). Данные — extra['declaration']."""
        decl = self._decl_extra()
        permit = decl.get("waste_permit") or {}
        if not isinstance(permit, dict):
            permit = {"number": str(permit)}
        oro = decl.get("oro") or {}
        status = _ORO_SYNONYM.get(str(oro.get("status") or "").strip().lower(), "")
        rows = [
            ("Реквизиты разрешительного документа, на основании которого "
             "осуществляется размещение отходов: №",
             str(permit.get("number") or "")),
            ("Срок действия", str(permit.get("valid_until") or permit.get("term") or "")),
            ("Наименование объекта размещения отходов", str(oro.get("name") or "")),
            ("Регистрационный номер объекта размещения отходов "
             "(в случае его присвоения)", str(oro.get("number") or "")),
            ("Адрес объекта размещения отходов", str(oro.get("address") or "")),
            ("Характеристика объекта размещения отходов:", ""),
        ]
        for key, label in _ORO_STATUS:
            rows.append(("    " + label, "V" if status == key else ""))
        return rows

    def _sign_block(self, ws, r: int, last_col: str) -> None:
        """Подпись исполнителя под листом раздела — как в бланке."""
        executor = (str(self._decl_extra().get("executor") or "")
                    or self.ctx.organization.director_name)
        xlsx.merge(ws, f"A{r}:{last_col}{r}", "Достоверность и полноту "
                   "сведений, указанных на данной странице, подтверждаю:",
                   border=False, align="left")
        xlsx.merge(ws, f"A{r+1}:{last_col}{r+1}",
                   f"Исполнитель ____________ {executor} (подпись, фамилия, "
                   "имя, отчество (при наличии))   цифрами: день, месяц, год "
                   "«____» __________ 20___ г.", border=False, align="left")

    # стр.1 — титульный лист официального бланка -----------------------
    def _sheet_title(self, wb):
        """Титул: поля 1–17 (нумерация — как в принятой декларации), текст
        полей — дословно по бланку выбранной редакции. Поле 1 — две клетки
        «первичный / уточненный» с отметкой V и номером корректировки; поле 9 —
        два числовых пропуска (страницы декларации и листы приложений)."""
        o = self.ctx.organization
        ed = self.edition
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        year = self.ctx.period.year or ""
        ws = wb.create_sheet("стр.1")
        xlsx.widths(ws, {"A": 4, "B": 46, "C": 30, "D": 26})
        xlsx.merge(ws, "B1:D1", ed.header, border=False, italic=True, size=9)
        xlsx.merge(ws, "B2:D2",
                   "ДЕКЛАРАЦИЯ О ПЛАТЕ ЗА НЕГАТИВНОЕ ВОЗДЕЙСТВИЕ НА ОКРУЖАЮЩУЮ СРЕДУ",
                   bold=True, border=False)
        xlsx.merge(ws, "B3:D3", f"за {year} г.", border=False, bold=True)
        # ИП и юрлицо заполняют разные поля бланка: у ИП пусты поля ЮЛ (3, 8),
        # у юрлица — поле ФИО предпринимателя (4). Признак — 12-значный ИНН.
        is_ip = len(str(o.inn or "").strip()) == 12
        decl = self._decl_extra()
        # вид документа: номер корректировки > 0 (или явный флаг) — уточнённая
        corr = str(decl.get("correction") or e.get("correction") or "").strip()
        kind = str(decl.get("doc_kind") or e.get("doc_kind") or "").lower()
        is_corr = bool(corr and corr not in ("0", "—")) or kind.startswith(
            ("уточ", "corr"))
        pages = str(decl.get("pages") or "")
        attach = str(decl.get("attachment_sheets") or "")
        szpk = decl.get("szpk") or {}
        # (номер, подпись бланка, значение C, значение D)
        rows = [
            ("1", "Вид документа (нужное отметить знаком V):",
             f"первичный [{' ' if is_corr else 'V'}]",
             f"уточненный [{'V' if is_corr else ' '}] / "
             f"номер корректировки {corr if is_corr else '—'}"),
            ("2", "Настоящая Декларация представляется в: (наименование "
                  "территориального органа Федеральной службы по надзору "
                  "в сфере природопользования)", self._rospr_name(), None),
            ("3", "Организационно-правовая форма юридического лица и его "
                  "полное наименование", "" if is_ip else o.name, None),
            ("4", "Фамилия, имя, отчество (при наличии) индивидуального "
                  "предпринимателя", o.name if is_ip else "", None),
            ("5", "Адрес юридического лица в пределах места нахождения "
                  "юридического лица - для юридического лица, адрес регистрации "
                  "по месту жительства - для индивидуального предпринимателя:",
             o.address, None),
            ("6", "Код города и номер контактного телефона:", o.phone, None),
            ("7", "Идентификационный номер налогоплательщика", o.inn, None),
            ("8", "Код причины постановки на учет", "" if is_ip else o.kpp, None),
        ]
        if ed.title_has_msp:
            # поле появилось в форме № 182; признак МСП в модели — extra
            msp = decl.get("is_msp")
            if msp is None:
                msp = e.get("is_msp")
            rows.append(("", "Относится к субъектам малого и среднего "
                             "предпринимательства (ст. 4 ФЗ от 24.07.2007 "
                             "№ 209-ФЗ)",
                         "" if msp is None else ("V" if msp else ""), None))
        rows += [
            ("9", "Настоящая Декларация составлена на ___ страницах с "
                  "приложением подтверждающих документов или их копий на "
                  "___ листах",
             f"страниц: {pages}", f"листов приложений: {attach}"),
            # СЗПК — сторона соглашения о защите и поощрении капиталовложений
            # (ФЗ от 01.04.2020 № 69-ФЗ); заполняется только при наличии
            ("", "Признак СЗПК (является стороной СЗПК)",
             "V" if szpk.get("is_party") else "", None),
            ("", "Срок действия соглашения с … по … (цифрами: день, месяц, год)",
             str(szpk.get("from") or ""), str(szpk.get("to") or "")),
            ("", "Номер соглашения", str(szpk.get("number") or ""), None),
            ("10", "Руководитель юридического лица или лицо, уполномоченное на "
                   "осуществление действий на подписание настоящей Декларации "
                   "от имени юридического лица, либо индивидуальный "
                   "предприниматель (фамилия, имя, отчество (при наличии), "
                   "должность)",
             f"{'' if is_ip else o.director_position} "
             f"{o.director_name or (o.name if is_ip else '')}".strip(),
             "(подпись)  «____» __________ 20___ г."),
            # поля 11–17 бланка: подписи и служебные отметки. Данных для них в
            # модели нет — берём из ctx.extra['declaration'] по понятным
            # ключам, иначе печатаем пустую графу (как в принятых отчётах)
            ("11", "Руководитель обособленного подразделения организации "
                   "(по доверенности) (фамилия, имя, отчество (при наличии))",
             str(decl.get("branch_head") or ""), "цифрами: день, месяц, год"),
            ("12", "Исполнитель (фамилия, имя, отчество (при наличии))",
             str(decl.get("executor") or ""),
             "(подпись)  «____» __________ 20___ г."),
            ("13", "Главный бухгалтер (при наличии) (фамилия, имя, отчество "
                   "(при наличии))", str(decl.get("accountant") or ""),
             "(подпись)  «____» __________ 20___ г."),
            ("14", "М.П. (при наличии)", "", None),
            ("", "Сведения территориального органа Федеральной службы по "
                 "надзору в сфере природопользования", "", None),
            ("15", "Настоящая Декларация представлена: (цифрами: день, месяц, год)",
             "", None),
            ("16", "уполномоченным представителем / по почте (нужное отметить "
                   "знаком X) на ___ страницах. Зарегистрирован за №",
             "", None),
            ("17", "Фамилия, имя, отчество (при наличии) и должность "
                   "должностного лица территориального органа Федеральной "
                   "службы по надзору в сфере природопользования, подпись",
             "", None),
        ]
        r = 5
        for num, label, c_val, d_val in rows:
            xlsx.cell(ws, f"A{r}", num)
            xlsx.cell(ws, f"B{r}", label, align="left")
            if d_val is None:
                xlsx.merge(ws, f"C{r}:D{r}", c_val or "", align="left")
            else:
                xlsx.cell(ws, f"C{r}", c_val or "", align="left")
                xlsx.cell(ws, f"D{r}", d_val or "", align="left")
            r += 1

    # «Информация о суммах платы, подлежащих внесению в бюджет» ---------
    def _sheet_summary(self, wb):
        """Стр. 3–4 бланка: категория объекта НВОС → сумма платы к внесению.

        По бланку — одна строка данных на объект (категория может быть
        пустой), строка «ИТОГО» и блок подписи исполнителя. Плата в расчёте
        к объекту не привязана, поэтому при одном объекте вся сумма — его,
        при нескольких графа суммы остаётся пустой (источника разбивки нет),
        итог при этом верен.
        """
        o = self.ctx.organization
        decl = self._decl_extra()
        total = sum(self._kind_after_deduction().values(), Decimal("0"))
        ws = wb.create_sheet("Информация о суммах платы")
        xlsx.widths(ws, {"A": 50, "B": 28})
        xlsx.merge(ws, "A1:B1", "Информация о суммах платы, подлежащих "
                   "внесению в бюджет", bold=True)
        xlsx.cell(ws, "A2", "Категория объекта, оказывающего негативное "
                  "воздействие на окружающую среду", bold=True, fill=True)
        xlsx.cell(ws, "B2", "Сумма платы, подлежащая внесению в бюджет",
                  bold=True, fill=True)
        r = 3
        objs = self._decl_objects() or [None]     # объекты на учёте (П4-15)
        single = len(objs) == 1
        for ob in objs:
            xlsx.cell(ws, f"A{r}", (getattr(ob, "category", "") or "") if ob else "")
            xlsx.cell(ws, f"B{r}", fmt_money(total) if single else "")
            r += 1
        xlsx.cell(ws, f"A{r}", "ИТОГО", bold=True)
        xlsx.cell(ws, f"B{r}", fmt_money(total), bold=True)
        r += 2
        executor = str(decl.get("executor") or "") or o.director_name
        xlsx.cell(ws, f"A{r}", "Достоверность и полноту сведений, указанных "
                  "на данных страницах, подтверждаю:", border=False, align="left")
        xlsx.cell(ws, f"A{r+1}", f"Исполнитель ____________ {executor} "
                  "(подпись, Ф.И.О)", border=False, align="left")
        xlsx.cell(ws, f"A{r+2}", "Дата (цифрами: день, месяц, год): "
                  "«____» __________ 20___ г.", border=False, align="left")

    # «Информация об авансовых платежах, подлежащих внесению в бюджет» --
    def _sheet_advances(self, wb):
        """Лист бланка: способ исчисления авансового платежа по каждому виду
        платы (строки 010–060), нужное отмечается знаком X.

        Способ в модели не хранится — берётся из
        ctx.extra['declaration']['advance_method'] =
        {'air': 'quarter'|'ndv'|'pek', ...}; без него графы пустые.
        Субъекты МСП авансы не вносят — у них лист остаётся незаполненным.
        """
        o = self.ctx.organization
        decl = self._decl_extra()
        methods = {k: _ADV_SYNONYM.get(str(v).strip().lower(), "")
                   for k, v in (decl.get("advance_method") or {}).items()}
        ws = wb.create_sheet("Авансовые платежи")
        xlsx.widths(ws, {"A": 66, "B": 10, "C": 22})
        xlsx.merge(ws, "A1:C1", "Информация об авансовых платежах, "
                   "подлежащих внесению в бюджет", bold=True)
        xlsx.cell(ws, "A2", "Показатели", bold=True, fill=True)
        xlsx.cell(ws, "B2", "Строки", bold=True, fill=True)
        xlsx.cell(ws, "C2", "Значения показателей", bold=True, fill=True)
        oktmo = self._obj_oktmo()
        r = 3
        xlsx.cell(ws, f"A{r}", "Код по ОКТМО объекта, оказывающего негативное "
                  "воздействие на окружающую среду (объекта размещения отходов)",
                  align="left")
        xlsx.cell(ws, f"B{r}", "010")
        xlsx.cell(ws, f"C{r}", oktmo)
        r += 1
        xlsx.merge(ws, f"A{r}:C{r}", "Выбранный способ исчисления авансового "
                   "платежа, в том числе:", align="left")
        r += 1
        codes = {"air": "020", "png": "030", "water": "040",
                 "waste": "050", "tko": "060"}
        labels = {
            "air": "авансовый платеж за выбросы, в том числе:",
            "png": "за выбросы ПНГ",
            "water": "авансовый платеж за сбросы",
            "waste": "авансовый платеж за размещение отходов производства",
            "tko": "авансовый платеж за размещение ТКО",
        }
        for k in self.edition.five:
            xlsx.cell(ws, f"A{r}", labels[k], align="left", bold=True)
            xlsx.cell(ws, f"B{r}", codes[k], bold=True)
            xlsx.cell(ws, f"C{r}", "(нужное отметить знаком X)")
            r += 1
            for mk, mlabel in _ADV_METHODS:
                xlsx.cell(ws, f"A{r}", "  " + mlabel, align="left")
                xlsx.cell(ws, f"B{r}", "")
                xlsx.cell(ws, f"C{r}", "X" if methods.get(k) == mk else "")
                r += 1
        r += 1
        executor = str(decl.get("executor") or "") or o.director_name
        xlsx.cell(ws, f"A{r}", f"Исполнитель ____________ {executor} "
                  "(подпись, Ф.И.О)", border=False, align="left")

    # стр.2 — расчёт суммы платы, коды строк по редакции -----------------
    def _sheet_calc(self, wb):
        """Таблица «Расчет суммы платы, подлежащей внесению в бюджет».

        Коды строк — строго по тексту Приложения 2 выбранной редакции
        (editions.py): 020 = 021+…+028 (ред. 241) или +029 (№ 182); блоки
        «КБК / ОКТМО / сумма / подстроки» по каждому виду платы; 150 мероприятия,
        160 с учётом корректировки, 170 к внесению, 180 зачтено (181–185),
        186 номер решения о зачёте, 190 авансы по кварталам (191–195),
        200 итог к внесению, 210 к возврату/зачёту (211–215).
        """
        o = self.ctx.organization
        c = self.calc
        ed = self.edition
        kinds = ed.kinds
        bs = c.by_section
        # суммы по (раздел, корзина) для подстрок 041/042/043 и т.п.
        sb: dict = {}
        for ln in c.lines:
            sb[(ln.section, ln.band)] = sb.get((ln.section, ln.band), Decimal("0")) + D(ln.amount)

        def band(sect, b):
            return fmt_money(sb.get((sect, b), Decimal("0")))

        decl = self._decl_extra()

        def okt(kind: str) -> str:
            """ОКТМО строки блока (ПЛ-52): выбросы/ПНГ/сбросы — свой, иначе
            объекта НВОС; размещение — объекта размещения, иначе плательщика
            (с предупреждением validate)."""
            return self._calc_okt(kind)[0]

        base = self._kind_base()
        # вычеты (затраты на мероприятия по снижению НВОС), зачёт переплаты и
        # авансовые платежи в модели не считаются — их вносит пользователь в
        # ctx.extra['declaration']; при отсутствии в бланке остаются нули
        ded = {k: D(v) for k, v in (decl.get("deduction") or {}).items()
               if k in kinds}
        # по бланку вычет за ПНГ/побочные продукты/породы/животноводство/
        # грунты «равен 0» — пользовательское значение там не печатаем
        for k in ("png", "byprod", "rock", "livestock", "soil"):
            ded.pop(k, None)
        ded_total = sum(ded.values(), Decimal("0"))
        pay = self._kind_after_deduction()      # 171–179 = сумма − вычет
        pay_total = sum(pay.values(), Decimal("0"))
        off = {k: D(v) for k, v in (decl.get("offset") or {}).items()
               if k in ed.five}                 # зачтённая переплата, 181–185
        off_total = sum(off.values(), Decimal("0"))
        # авансы: {'air': {'q1':…,'q2':…,'q3':…}} или {'air': сумма}; старый
        # плоский вид {'q1': …} тоже принимается — без привязки к виду платы
        # такие суммы попадают только в итог строки 190
        zero_q = {"q1": Decimal("0"), "q2": Decimal("0"), "q3": Decimal("0")}
        adv_q = {k: dict(zero_q) for k in ed.five}
        adv_extra = {k: Decimal("0") for k in ed.five}  # сумма без кварталов
        adv_flat = Decimal("0")
        for key, val in (decl.get("advance") or {}).items():
            if key in ed.five:
                if isinstance(val, dict):
                    for q in zero_q:
                        adv_q[key][q] += D(val.get(q) or 0)
                else:
                    adv_extra[key] += D(val or 0)
            elif key in zero_q:
                adv_flat += D(val or 0)
        adv_kind = {k: sum(adv_q[k].values(), Decimal("0")) + adv_extra[k]
                    for k in ed.five}
        adv_total = sum(adv_kind.values(), Decimal("0")) + adv_flat
        # итог к внесению (200) и к возврату/зачёту (210) по видам платы —
        # по сноскам бланка: 20N = 17N − 18N − 19N (не меньше 0), 21N —
        # обратная разница; для «новых» видов 206–209 = 176–179 (авансов и
        # зачёта по ним в бланке нет). Незакреплённые за видом авансы
        # (adv_flat) учитываются только в итогах 200/210.
        fin, ret = {}, {}
        for k in kinds:
            if k in ed.five:
                d = pay[k] - off.get(k, Decimal("0")) - adv_kind[k]
                fin[k] = d if d > 0 else Decimal("0")
                ret[k] = -d if d < 0 else Decimal("0")
            else:
                fin[k] = pay[k]
        diff_total = pay_total - off_total - adv_total
        fin_total = diff_total if diff_total > 0 else Decimal("0")
        ret_total = -diff_total if diff_total < 0 else Decimal("0")

        ws = wb.create_sheet("стр.2")
        xlsx.widths(ws, {"A": 10, "B": 64, "C": 26, "D": 18})
        xlsx.merge(ws, "A1:D1", "Расчёт суммы платы, подлежащей внесению в бюджет "
                   f"({ed.header})", bold=True, border=False)
        xlsx.cell(ws, "A3", "Код строки", bold=True, fill=True)
        xlsx.cell(ws, "B3", "Показатели", bold=True, fill=True, align="left")
        xlsx.cell(ws, "C3", "КБК / ОКТМО", bold=True, fill=True)
        xlsx.cell(ws, "D3", "Сумма, руб.", bold=True, fill=True)
        n = len(kinds)
        # ссылки «(040)», «(132)» в подстроках 021–029 — код строки суммы вида
        sum_row = {"air": "040", "png": "060", "water": "080", "waste": "100",
                   "tko": "120"}
        for k, blk in ed.blocks.items():
            sum_row[k] = blk[2]
        plus = "+".join(f"02{i}" for i in range(1, n + 1))
        # (код, показатель, значение-в-C (КБК/ОКТМО), значение-в-D (сумма))
        rows = [
            # ПЛ-52: ОКТМО объекта НВОС (как «Авансовые платежи» и разделы 1, 4, 5),
            # а не организации — подпись строки по бланку № 182 (стр. 9 скана)
            ("010", "Код по ОКТМО объекта, оказывающего негативное воздействие "
                    "на окружающую среду", self._obj_oktmo(), None),
            ("020", "Сумма платы, исчисленная без учета корректировки ее "
                    f"размера, всего (020 = {plus})", "", fmt_money(c.total)),
        ]
        for i, k in enumerate(kinds, start=1):
            rows.append((f"02{i}", f"  {KIND_RU[k]} ({sum_row[k]})", "",
                         fmt_money(base[k])))
        rows += [
            ("030", "КБК: плата за выбросы", self._kbk("air"), None),
            ("031", "ОКТМО", okt("air"), None),
            ("040", "Сумма платы за выбросы всего (040 = 041+042+043)", "", fmt_money(base["air"])),
            ("041", "  плата за выбросы в пределах НДВ, ТН", "", band("Р1", "norm")),
            ("042", "  плата за выбросы в пределах ВРВ", "", band("Р1", "limit")),
            ("043", "  плата за выбросы, превышающие установленные НДВ, ТН, ВРВ", "", band("Р1", "over")),
            ("050", "КБК: плата за выбросы ПНГ", self._kbk("png"), None),
            ("051", "ОКТМО", okt("png"), None),
            ("060", "Сумма платы за выбросы ПНГ, всего (060 = 061+062+063)", "", fmt_money(base["png"])),
            ("061", "  плата за выбросы ПНГ в пределах НДВ, ТН", "", band("Р2", "norm")),
            ("062", "  плата за выбросы ПНГ в пределах ВРВ", "", band("Р2", "limit")),
            ("063", "  плата за выбросы ПНГ сверх НДВ, ТН, ВРВ", "", band("Р3", "over")),
            ("070", "КБК: плата за сбросы", self._kbk("water"), None),
            ("071", "ОКТМО", okt("water"), None),
            ("080", "Сумма платы за сбросы, всего (080 = 081+082+083)", "", fmt_money(base["water"])),
            ("081", "  плата за сбросы в пределах НДС, ТН", "", band("Р4", "norm")),
            ("082", "  плата за сбросы в пределах ВРС", "", band("Р4", "limit")),
            ("083", "  плата за сбросы, превышающие установленные НДС, ТН, ВРС", "", band("Р4", "over")),
            ("090", "КБК: плата за размещение отходов производства", self._kbk("waste"), None),
            ("091", "Код по ОКТМО объекта размещения отходов", okt("waste"), None),
            ("100", "Сумма платы за размещение отходов производства, всего "
                    "(100 = 101+102)", "", fmt_money(base["waste"])),
            ("101", "  плата за размещение отходов производства в пределах "
                    "установленного лимита на их размещение", "", band("Р5", "norm")),
            ("102", "  плата за размещение отходов производства сверх "
                    "установленного лимита на их размещение", "", band("Р5", "over")),
            ("110", "КБК: плата за размещение ТКО", self._kbk("tko"), None),
            ("111", "Код по ОКТМО объекта размещения ТКО", okt("tko"), None),
            ("120", "Сумма платы за размещение ТКО, всего (120 = 121+122+123)",
             "", fmt_money(base["tko"])),
            # 121 — плата регионального оператора за принятые ТКО: в расчёте
            # не участвует, источника в модели нет — значение только из
            # ctx.extra['declaration']['tko_accepted'], иначе 0,00
            ("121", "  плата за размещение принятых ТКО", "",
             fmt_money(D(decl.get("tko_accepted") or 0))),
            ("122", "  плата за размещение ТКО в пределах установленного "
                    "лимита на их размещение", "", band("Р6", "norm")),
            ("123", "  плата за размещение ТКО сверх установленного лимита "
                    "на их размещение", "", band("Р6", "over")),
        ]
        # блоки побочных продуктов / пород / животноводства / грунтов —
        # коды по редакции (130–145 в ред. 241, 130–149 в № 182)
        oktmo_label = {
            "byprod": "Код по ОКТМО объекта размещения, в том числе складирования "
                      "побочных продуктов производства, признанных отходами",
            "rock": "Код по ОКТМО объекта размещения вскрышных и вмещающих "
                    "горных пород, признанных отходами",
            "livestock": "Код по ОКТМО места выявления нарушения или объекта "
                         "размещения отходов",
            "soil": "Код по ОКТМО объекта размещения, в том числе складирования "
                    "искусственных грунтов, признанных отходами",
        }
        sum_label = {
            "byprod": "Сумма платы за размещение, в том числе складирование "
                      "побочных продуктов производства, признанных отходами",
            "rock": "Сумма платы за размещение вскрышных и вмещающих горных "
                    "пород, признанных отходами",
            "livestock": "Сумма платы за размещение побочных продуктов "
                         "животноводства, признанных отходами",
            "soil": "Сумма платы за размещение, в том числе складирование "
                    "искусственных грунтов, признанных отходами",
        }
        for k in kinds:
            if k not in ed.blocks:
                continue
            kbk_code, okt_code, sum_code, subs = ed.blocks[k]
            sect = KIND_SECTIONS[k][0]
            formula = (f" ({sum_code} = {'+'.join(s[0] for s in subs)})"
                       if subs else "")
            rows.append((kbk_code, f"КБК: {KIND_RU[k]}", self._kbk(k), None))
            rows.append((okt_code, oktmo_label[k], okt(k), None))
            rows.append((sum_code, sum_label[k] + formula, "", fmt_money(base[k])))
            for code, (b, label) in subs:
                rows.append((code, "  " + label, "", band(sect, b)))
        # ── итоговая часть: 150 / 160 / 170 / 180 / 186 / 190 / 200 / 210 ──
        def codes(prefix):
            return "+".join(f"{prefix}{i}" for i in range(1, n + 1))

        zero_note = {"png": " (равна 0)", "byprod": " (равна 0)",
                     "rock": " (равна 0)", "livestock": " (равна 0)",
                     "soil": " (равна 0)"}
        rows.append(("150", "Сумма средств на выполнение мероприятий по снижению "
                            "негативного воздействия на окружающую среду, всего "
                            f"(150 = {codes('15')})", "", fmt_money(ded_total)))
        for i, k in enumerate(kinds, start=1):
            rows.append((f"15{i}", f"  {KIND_RU[k].replace('плата', 'платы', 1)}"
                         f"{zero_note.get(k, '')}", "", fmt_money(ded.get(k, 0))))
        rows.append(("160", "Сумма платы, исчисленная с учетом корректировки ее "
                            f"размера (160 = {codes('16')})", "",
                     fmt_money(sum(base.values(), Decimal("0")))))
        for i, k in enumerate(kinds, start=1):
            # по бланку 161–165 — графы итогов разделов, 162/166–169 «равно
            # строке 022/026–029»: т.е. начисленная плата без вычета
            rows.append((f"16{i}", f"  {KIND_RU[k].replace('плата', 'платы', 1)}",
                         "", fmt_money(base[k])))
        rows.append(("170", "Сумма платы, подлежащая внесению в бюджет, всего "
                            f"(170 = {codes('17')})", "", fmt_money(pay_total)))
        for i, k in enumerate(kinds, start=1):
            rows.append((f"17{i}", f"  {KIND_RU[k]} (строка {sum_row[k]} − "
                         f"строка 15{i})", "", fmt_money(pay[k])))
        rows.append(("180", "Сумма платы, зачтенная в предыдущем отчетном периоде "
                            "в счет будущего отчетного периода (авансовых "
                            "платежей текущего отчетного периода), всего "
                            "(180 = 181+182+183+184+185)", "", fmt_money(off_total)))
        five_ru = {"air": "плата за выбросы", "png": "плата за выбросы ПНГ",
                   "water": "плата за сбросы",
                   "waste": "плата за размещение отходов",
                   "tko": "плата за размещение ТКО"}
        for i, k in enumerate(ed.five, start=1):
            rows.append((f"18{i}", f"  {five_ru[k]}", "", fmt_money(off.get(k, 0))))
        rows.append(("186", "Номер Решения о зачете сумм излишне уплаченной "
                            "(взысканной) платы за негативное воздействие на "
                            "окружающую среду в счет будущего отчетного периода",
                     str(decl.get("offset_decision") or ""), None))
        rows.append(("190", "Сведения о суммах внесенных авансовых платежей, "
                            "всего (190 = 191+192+193+194+195)", "",
                     fmt_money(adv_total)))
        adv_ru = {"air": "за выбросы", "png": "за выбросы ПНГ",
                  "water": "за сбросы", "waste": "за размещение отходов производства",
                  "tko": "за размещение ТКО"}
        for i, k in enumerate(ed.five, start=1):
            rows.append((f"19{i}", f"  {adv_ru[k]}", "", fmt_money(adv_kind[k])))
            # в бланке подстроки кварталов стоят в графе «Строки» (кодов у них
            # нет — вместо кода печатается «1 квартал» и т.д.)
            for q_label, q in (("1 квартал", "q1"), ("2 квартал", "q2"),
                               ("3 квартал", "q3")):
                rows.append((q_label, "", "", fmt_money(adv_q[k][q])))
        rows.append(("200", "Итоговая сумма платы для внесения за отчетный "
                            f"период, всего (200 = {codes('20')})", "",
                     fmt_money(fin_total)))
        for i, k in enumerate(kinds, start=1):
            rows.append((f"20{i}", f"  {KIND_RU[k].replace('плата', 'платы', 1)}",
                         "", fmt_money(fin[k])))
        rows.append(("210", "Итоговая сумма платы для возврата и/или зачета, "
                            "всего (210 = 211+212+213+214+215)", "",
                     fmt_money(ret_total)))
        for i, k in enumerate(ed.five, start=1):
            rows.append((f"21{i}", f"  {KIND_RU[k].replace('плата', 'платы', 1)}",
                         "", fmt_money(ret.get(k, 0))))
        r = 4
        for code, label, c_val, d_val in rows:
            bold = code in ("010", "020", "170", "200")
            xlsx.cell(ws, f"A{r}", code, bold=bold)
            xlsx.cell(ws, f"B{r}", label, align="left", bold=bold)
            xlsx.cell(ws, f"C{r}", c_val)
            xlsx.cell(ws, f"D{r}", d_val if d_val is not None else "", bold=bold)
            r += 1
        xlsx.cell(ws, f"A{r+1}", f"Коды строк — по тексту Приложения 2 ({ed.npa}). "
                  "Разделы 2–3 (ПНГ) — по признаку выброса при сжигании попутного "
                  "нефтяного газа на факельных установках; строка 025/120 — ТКО "
                  "(ФККО «7 3…»).", border=False, italic=True, size=9, align="left")

    # Раздел 1 — выбросы стационарными источниками, 18 граф по бланку ---
    def _sheet_section1(self, wb):
        """Раздел 1 в составе и порядке граф официального бланка.

        Одна строка = одно вещество (Pollutant), массы раскладываются по
        графам 6/7/8 (НДВ,ТН / ВРВ / сверх), суммы платы — по графам 15/16/17.
        Установленные выбросы (гр. 3–4) и стационарный источник в модели не
        хранятся — берутся из ctx.extra['declaration'] (ключи 'air_limits',
        'stationary_source'), иначе графы остаются пустыми, как в принятых
        отчётах. Норматив вещества — только в первой его строке (строки-группы
        Кот делят массу, а не норматив).

        Возвращает напечатанные суммы (_sheet_printed): «Итого» листа и сумму
        строк по веществу — по ним _sheet_sum_reasons сверяет лист с расчётом.
        """
        band_k = self._band_k("air")
        o = self.ctx.organization
        ob = self._first_object()       # объект на учёте НВОС (П4-15)
        decl = self._decl_extra()
        lines = [ln for ln in self.calc.lines if ln.section == "Р1"]

        ws = wb.create_sheet("Раздел 1 (выбросы)")
        xlsx.merge(ws, "A1:R1", "Раздел 1. Расчёт суммы платы за выбросы "
                   "загрязняющих веществ в атмосферный воздух стационарными "
                   "источниками", bold=True, border=False)
        # шапка объекта — как на листе бланка
        head = [
            ("Категория объекта, оказывающего негативное воздействие "
             "на окружающую среду", (ob.category if ob else "")),
            ("Наименование объекта", ob.name if ob else ""),
            ("Код объекта", ob.code if ob else ""),
            ("Адрес места нахождения объекта", self._obj_address(ob)),
            ("Реквизиты документа, на основании которого осуществляются "
             "выбросы", str(decl.get("air_permit") or "")),
        ]
        r = 2
        for label, value in head:
            xlsx.merge(ws, f"A{r}:F{r}", label, align="left")
            xlsx.merge(ws, f"G{r}:R{r}", value, align="left")
            r += 1
        r += 1
        headers = [
            "N п/п", "Наименование загрязняющего вещества",
            "Установленные выбросы, т: НДВ, ТН",
            "Установленные выбросы, т: ВРВ",
            "Фактический выброс, всего, т",
            "в т.ч. в пределах НДВ, ТН", "в т.ч. в пределах ВРВ",
            "в т.ч. сверх НДВ, ТН, ВРВ", "Ставка платы, руб./т",
            "Кнд", "Квр", "Кср / Кпр", "Кот", "Кинд",
            "Сумма платы в пределах НДВ, ТН, руб. (гр.6×9×10×13×14)",
            "Сумма платы в пределах ВРВ, руб. (гр.7×9×11×13×14)",
            "Сумма платы сверх ВРВ, НДВ, ТН, руб. (гр.8×9×12×13×14)",
            "Сумма платы, всего, руб. (гр.15+16+17)"]
        # ширины через xlsx.widths: header_row(widths=…) читает ячейку строки
        # 1, а она здесь объединена под заголовок листа
        xlsx.widths(ws, dict(zip(
            "ABCDEFGHIJKLMNOPQR",
            [6, 26, 11, 11, 11, 11, 11, 11, 11, 7, 7, 8, 7, 7, 13, 13, 13, 14])))
        xlsx.header_row(ws, r, headers)
        r += 1
        xlsx.header_row(ws, r, [str(i) for i in range(1, 19)])  # номера граф
        r += 1
        per, order = self._group_by_substance(lines, self._rows_by() == "group")
        # заголовок стационарного источника: в модели источника выброса нет
        # (Pollutant.source — это происхождение данных), реквизиты берутся из
        # ctx.extra; без них печатаем общий блок с пустыми реквизитами
        src = decl.get("stationary_source") or {}
        src_name = str(src.get("name") or "")
        src_num = str(src.get("number") or "")
        xlsx.merge(ws, f"A{r}:R{r}",
                   f"Стационарный источник {src_name} № {src_num or '____'}",
                   align="left", bold=True)
        r += 1
        xlsx.merge(ws, f"A{r}:R{r}", "ОКТМО стационарного источника "
                   + str(src.get("oktmo") or self._obj_oktmo(ob)), align="left")
        r += 1
        limits = decl.get("air_limits") or {}
        tot = {15: Decimal("0"), 16: Decimal("0"), 17: Decimal("0"),
               18: Decimal("0")}
        n = 0
        norm_shown: set = set()
        shown: dict = {}                # наименование → сумма его строк листа
        notes: list = []                # пояснения строк (_line_note) — под таблицей
        for key in order:
            n += 1
            d = per[key]
            # установленный норматив (НДВ/ВРВ) вещества — только в первой его
            # строке: у строк-групп Кот масса своя, норматив общий (ЗП-7);
            # «вещество» — код, по которому _user_limit ищет норматив (один код
            # под двумя наименованиями — норматив один, ЗП-9)
            nk = self._norm_key(d["line"])
            lim = self._user_limit(limits, d["line"], key[0]) if nk not in norm_shown else {}
            norm_shown.add(nk)
            notes += [x for x in d.get("notes") or [] if x not in notes]
            m = {b: d["mass"].get(b, Decimal("0")) for b in ("norm", "limit", "over")}
            a = {b: d["amt"].get(b, Decimal("0")) for b in ("norm", "limit", "over")}
            total = a["norm"] + a["limit"] + a["over"]
            # коэффициенты полос: где полосы не было — справочное значение
            k10 = d["k"].get("norm", D(band_k["norm"]))
            k11 = d["k"].get("limit", D(band_k["limit"]))
            k12 = d["k"].get("over", D(band_k["over"]))
            xlsx.data_row(ws, r, [
                n, key[1], str(lim.get("ndv") or ""), str(lim.get("vrv") or ""),
                float(m["norm"] + m["limit"] + m["over"]),
                float(m["norm"]), float(m["limit"]), float(m["over"]),
                _num(d["rate"]), float(k10), float(k11), float(k12),
                _num(d["k_ot"]), _num(d["k_ind"]),
                fmt_money(a["norm"]), fmt_money(a["limit"]),
                fmt_money(a["over"]), fmt_money(total)])
            r += 1
            tot[15] += a["norm"]
            tot[16] += a["limit"]
            tot[17] += a["over"]
            tot[18] += total
            shown[key[1]] = shown.get(key[1], Decimal("0")) + total
        for label in ("Итого:", "Итого по стационарным источникам:"):
            xlsx.merge(ws, f"A{r}:N{r}", label, align="left", bold=True)
            for col, key in (("O", 15), ("P", 16), ("Q", 17), ("R", 18)):
                xlsx.cell(ws, f"{col}{r}", fmt_money(tot[key]), bold=True)
            r += 1
        # корректировка размера платы программой не рассчитывается —
        # строки бланка печатаются пустыми
        xlsx.merge(ws, f"A{r}:N{r}", "Всего по всем стационарным источникам "
                   "по тем загрязняющим веществам, по которым осуществляется "
                   "корректировка размера платы", align="left")
        for col in ("O", "P", "Q", "R"):
            xlsx.cell(ws, f"{col}{r}", "")
        r += 1
        xlsx.merge(ws, f"A{r}:R{r}", "в том числе:", align="left")
        self._print_notes(ws, r + 1, "R", notes=notes)
        return self._sheet_printed(tot[18], shown)

    @staticmethod
    def _group_by_substance(lines, by_group: bool = True):
        """Строки расчёта (по полосам) обратно в строки бланка: одна строка —
        одна группа записей вещества. Ключ — (ключ ставки, наименование, Кот,
        ставка, Кинд): у вещества с двумя группами записей (разный Кот — две
        территории, calc._group_records; как <Строка> XML) — строка на группу,
        у каждой своя графа «Кот» (умолчание (а) вопроса о группах Кот).
        Внутри ключа массы и суммы корзин складываются: сбросы расчёт ведёт по
        каждой записи, две записи одного вещества с одним Кот — одна строка с
        суммой. Раньше ключ был (ключ ставки, наименование) и масса / сумма
        корзины перезаписывались последней группой: лист терял часть платы и
        не сходился со стр.2 и XML. by_group=False (rows_by «substance»,
        вариант (б)) — ключ (ключ ставки, наименование), одна строка на
        вещество с суммой; "k_ot" / "rate" / "k_ind" при разных значениях
        групп — None (графа пустая). Первая строка ключа — в "line" (по ней код
        записи для поиска НДВ/ВРВ — _user_limit; key[0] — ключ ставки).

        Наименование строки (key[1]) — _line_name: при массе, пересчитанной в
        форму позиции ставок, — наименование позиции («Фосфат-ион»). В
        варианте (б) строка — на вещество по коду (ключу ставки): один код под
        двумя наименованиями записей — одна строка с наименованием первой
        (ЗП-9; раньше — две, и норматив кода печатался в обеих); без ключа
        ставки — по наименованию. Пояснения строк (_line_note) — в "notes"."""
        per: dict = {}
        order: list = []
        first_name: dict = {}           # ключ ставки → наименование первой строки
        for ln in lines:
            name = _line_name(ln)
            if by_group:
                key = (ln.code, name, ln.k_extra, ln.rate, ln.k_ind)
            else:
                key = (ln.code, first_name.setdefault(ln.code, name) if ln.code else name)
            # Кво / Кп (сбросы, calc: k_extra = Кот × Кво × Кп) — свои графы
            k_vo, k_p = D(getattr(ln, "k_vo", 1) or 1), D(getattr(ln, "k_p", 1) or 1)
            if key not in per:
                per[key] = {"mass": {}, "amt": {}, "k": {},
                            "rate": ln.rate, "k_ot": ln.k_extra,
                            "k_ind": ln.k_ind, "line": ln, "k_vo": k_vo, "k_p": k_p,
                            "notes": []}
                order.append(key)
            d = per[key]
            note = _line_note(ln)
            if note and note not in d["notes"]:
                d["notes"].append(note)
            for f, v in (("rate", ln.rate), ("k_ot", ln.k_extra), ("k_ind", ln.k_ind),
                         ("k_vo", k_vo), ("k_p", k_p)):
                if d[f] is not None and d[f] != v:
                    d[f] = None
            d["mass"][ln.band] = d["mass"].get(ln.band, Decimal("0")) + ln.mass
            d["amt"][ln.band] = d["amt"].get(ln.band, Decimal("0")) + ln.amount
            d["k"][ln.band] = ln.k_band
        return per, order

    # Раздел 4 — сбросы в водные объекты, по выпускам ---------------------
    def _sheet_section4(self, wb):
        """Раздел 4 по графам бланка: 20 граф в ред. 241 (с графой 13 «Кп» —
        коэффициент пересчёта по взвешенным веществам), 19 граф в № 182 (без
        Кп). Строки группируются по выпускам «Выпуск № / ОКТМО выпуска», затем
        «Итого», «Итого по всем выпускам», «Всего … корректировка».

        Установленные сбросы (гр. 3–4) и выпуск в модели не хранятся —
        extra['declaration']['water_limits'] = {код: {'nds':…, 'vrs':…}} и
        ['water_outlet'] = {'name':…, 'number':…, 'oktmo':…}; без них графы
        пустые. Кп (ред. 241), Кво и Кот в расчёте равны 1 — печатаем 1, чтобы
        формула графы сошлась с суммой.
        """
        band_k = self._band_k("water")
        ed = self.edition
        o = self.ctx.organization
        ob = self._first_object()       # объект на учёте НВОС (П4-15)
        decl = self._decl_extra()
        lines = [ln for ln in self.calc.lines if ln.section == "Р4"]
        has_kp = ed.section4_has_kp
        ncol = 20 if has_kp else 19
        last = _col(ncol)

        ws = wb.create_sheet("Раздел 4 (сбросы)")
        xlsx.merge(ws, f"A1:{last}1", "Раздел 4. Расчёт суммы платы за сбросы "
                   "загрязняющих веществ в водные объекты", bold=True, border=False)
        permit = decl.get("water_permit") or {}
        if not isinstance(permit, dict):
            permit = {"number": str(permit)}
        head = [
            ("Категория объекта, оказывающего негативное воздействие "
             "на окружающую среду", (ob.category if ob else "")),
            ("Наименование объекта", ob.name if ob else ""),
            ("Код объекта", ob.code if ob else ""),
            ("Адрес объекта", self._obj_address(ob)),
            ("Реквизиты документа, на основании которого осуществляются сбросы "
             "загрязняющих веществ в водные объекты: №",
             str(permit.get("number") or "")),
            ("Срок действия", str(permit.get("valid_until") or permit.get("term") or "")),
        ]
        r = 2
        for label, value in head:
            xlsx.merge(ws, f"A{r}:F{r}", label, align="left")
            xlsx.merge(ws, f"G{r}:{last}{r}", value, align="left")
            r += 1
        r += 1
        if has_kp:
            sums = ("Сумма платы за НДС, ТН, руб. (гр.6×9×10×13×14×15×16)",
                    "Сумма платы за ВРС, руб. (гр.7×9×11×13×14×15×16)",
                    "Сумма платы сверх ВРС, НДС, ТН, руб. (гр.8×9×12×13×14×15×16)",
                    "Сумма платы, всего, руб. (гр.17+18+19)")
            coef_hdr = ["Кп", "Кот", "Кво", "Кинд"]
        else:
            sums = ("Сумма платы за НДС, ТН, руб. (гр.6×9×10×13×14×15)",
                    "Сумма платы в пределах ВРС, руб. (гр.7×9×11×13×14×15)",
                    "Сумма платы сверх ВРС, НДС, ТН, руб. (гр.8×9×12×13×14×15)",
                    "Сумма платы, всего, руб. (гр.16+17+18)")
            coef_hdr = ["Кот", "Кво", "Кинд"]
        headers = [
            "N п/п", "Наименование загрязняющего вещества",
            "Установленные сбросы, т: НДС, ТН", "Установленные сбросы, т: ВРС",
            "Фактический сброс загрязняющего вещества в водные объекты, т",
            "в т.ч. в пределах НДС, ТН", "в т.ч. в пределах ВРС",
            "в т.ч. сверх ВРС, НДС, ТН", "Ставка платы (Нпл), руб./т",
            "Кнд", "Квр", "Кпр"] + coef_hdr + list(sums)
        xlsx.widths(ws, dict(zip(
            [_col(i + 1) for i in range(ncol)],
            [6, 26, 11, 11, 11, 11, 11, 11, 11, 7, 7, 8] + [7] * len(coef_hdr)
            + [13, 13, 13, 14])))
        xlsx.header_row(ws, r, headers)
        r += 1
        xlsx.header_row(ws, r, [str(i) for i in range(1, ncol + 1)])
        r += 1
        per, order = self._group_by_substance(lines, self._rows_by() == "group")
        outlet = decl.get("water_outlet") or {}
        xlsx.merge(ws, f"A{r}:{last}{r}",
                   f"Выпуск {outlet.get('name') or '__________'} "
                   f"№ {outlet.get('number') or '____'}", align="left", bold=True)
        r += 1
        xlsx.merge(ws, f"A{r}:{last}{r}", "ОКТМО выпуска "
                   + str(outlet.get("oktmo") or self._obj_oktmo(ob)), align="left")
        r += 1
        limits = decl.get("water_limits") or {}
        tot = [Decimal("0")] * 4
        n = 0
        sum_cols = [_col(ncol - 3 + i) for i in range(4)]
        norm_shown: set = set()
        shown: dict = {}                # наименование → сумма его строк листа
        notes: list = []                # пояснения строк (_line_note) — под таблицей
        for key in order:
            n += 1
            d = per[key]
            # установленный норматив (НДС/ВРС) — только в первой строке вещества
            # (по коду, по которому _user_limit ищет норматив — ЗП-9)
            nk = self._norm_key(d["line"])
            lim = self._user_limit(limits, d["line"], key[0]) if nk not in norm_shown else {}
            norm_shown.add(nk)
            notes += [x for x in d.get("notes") or [] if x not in notes]
            m = {b: d["mass"].get(b, Decimal("0")) for b in ("norm", "limit", "over")}
            a = {b: d["amt"].get(b, Decimal("0")) for b in ("norm", "limit", "over")}
            total = a["norm"] + a["limit"] + a["over"]
            k10 = d["k"].get("norm", D(band_k["norm"]))
            k11 = d["k"].get("limit", D(band_k["limit"]))
            k12 = d["k"].get("over", D(band_k["over"]))
            # Кп (взвешенные вещества, ПП № 913) и Кво (0,5 — п. 6.1 ст. 16.3,
            # водоотведение) — из строк расчёта; Кот = k_extra / (Кво × Кп):
            # произведение граф равно k_extra строки (формула графы сходится
            # с суммой). Бланк без графы Кп — Кп в графе Кот
            k_vo, k_p = d.get("k_vo"), d.get("k_p")
            k_ot = d["k_ot"]
            if k_ot is not None and k_vo and k_p:
                k_ot = k_ot / (k_vo * (k_p if has_kp else Decimal("1")))
            coefs = ([_num(k_p)] if has_kp else []) + [_num(k_ot), _num(k_vo), _num(d["k_ind"])]
            xlsx.data_row(ws, r, [
                n, key[1], str(lim.get("nds") or ""), str(lim.get("vrs") or ""),
                float(m["norm"] + m["limit"] + m["over"]),
                float(m["norm"]), float(m["limit"]), float(m["over"]),
                _num(d["rate"]), float(k10), float(k11), float(k12)]
                + coefs + [fmt_money(a["norm"]), fmt_money(a["limit"]),
                           fmt_money(a["over"]), fmt_money(total)])
            r += 1
            for i, v in enumerate((a["norm"], a["limit"], a["over"], total)):
                tot[i] += v
            shown[key[1]] = shown.get(key[1], Decimal("0")) + total
        mid = _col(ncol - 4)
        for label in ("Итого", "Итого по всем выпускам"):
            xlsx.merge(ws, f"A{r}:{mid}{r}", label, align="left", bold=True)
            for col, v in zip(sum_cols, tot):
                xlsx.cell(ws, f"{col}{r}", fmt_money(v), bold=True)
            r += 1
        # корректировка размера платы программой не рассчитывается
        xlsx.merge(ws, f"A{r}:{mid}{r}", "Всего по всем выпускам по тем "
                   "загрязняющим веществам, по которым осуществляется "
                   "корректировка размера платы", align="left")
        for col in sum_cols:
            xlsx.cell(ws, f"{col}{r}", "")
        r += 1
        xlsx.merge(ws, f"A{r}:{last}{r}", "в том числе:", align="left")
        # пересчёт массы строки (фосфаты по фосфору × 3,066 — сноска *** к
        # ставкам) виден в печати: «Примечание. …» под таблицей (ЗП-9, RT8-R2)
        r = self._print_notes(ws, r + 1, last, notes=notes) - 1
        self._sign_block(ws, r + 2, last)
        return self._sheet_printed(tot[3], shown)

    # ---- отходы: общий каркас листов Разделов 5–10 ----------------------
    def _waste_rows(self, section: str):
        """Строки расчёта раздела в строки бланка: одна строка — отход одного
        кода ФККО с одним Кст (и той же ставкой / Кинд), массы и суммы
        корзин внутри ключа складываются (умолчание (а) вопроса о группах
        Кст: у каждой строки своя графа «Кст», как <Строка> XML). Раньше ключ
        был код ФККО, а масса / сумма корзины перезаписывались: вторая запись
        того же кода (другой Кст или тот же) пропадала с листа. Ключ —
        (код, Кст, ставка, Кинд); код ФККО строки — per[key]["code"].
        rows_by «substance» (вариант (б)) — ключ (код,): одна строка на код с
        суммой, "k_st" / "rate" / "k_ind" при разных значениях — None."""
        by_group = self._rows_by() == "group"
        per: dict = {}
        order: list = []
        for ln in self.calc.lines:
            if ln.section != section:
                continue
            key = (ln.code, ln.k_extra, ln.rate, ln.k_ind) if by_group else (ln.code,)
            if section == "Р7":
                # Разные сроки или разные коэффициенты — отдельные строки:
                # иначе сумма строки не воспроизводится из граф 5–10.
                key = (ln.code, ln.k_extra, ln.rate, ln.k_ind, ln.band, ln.k_band)
            if key not in per:
                per[key] = {"code": ln.code, "name": ln.name, "mass": {}, "amt": {}, "k": {},
                            "rate": ln.rate, "k_st": ln.k_extra, "k_ind": ln.k_ind}
                order.append(key)
            d = per[key]
            for f, v in (("rate", ln.rate), ("k_st", ln.k_extra), ("k_ind", ln.k_ind)):
                if d[f] is not None and d[f] != v:
                    d[f] = None
            d["mass"][ln.band] = d["mass"].get(ln.band, Decimal("0")) + ln.mass
            d["amt"][ln.band] = d["amt"].get(ln.band, Decimal("0")) + ln.amount
            d["k"][ln.band] = ln.k_band
        return per, order

    #: графы движения отхода (Раздел 5 гр. 6–11, Раздел 6 гр. 6) — поля WasteFlow
    _WASTE_MOVE = ("generated", "transferred_processing", "used", "transferred_util",
                   "neutralized", "transferred_neutral", "accumulated_end_nakopl")

    def _waste_class_rates(self) -> dict:
        """Ставки за размещение по классам отходов отчётного года — та же
        таблица, что берёт расчёт (calc.calculate: rates_nvos, при ставках года
        «напрямую» — rates_by_year[год]; годы схемы ПП № 913 — со ставкой ТКО
        IV класса года — calc.waste_class_rates, выбор года — calc.year_rates);
        по ней ставка записи (calc.waste_rate) сравнивается со ставкой строки
        листа."""
        from ecodoc.reports.declaration_nvos.calc import waste_class_rates
        return waste_class_rates(None, self.ctx.period.year)

    def _band_k(self, kind: str) -> dict:
        """Коэффициенты корзин, которые применил расчёт (calc.k_bands: по
        отчётному году и категории объекта) — графы Кнд / Квр / Кпр бланка у
        вещества без строки этой корзины; kind — air / water / waste. Раньше —
        справочное значение coefficients(), и лист расходился с расчётом
        (сверх нормативов объекта III категории — 25, а не 100)."""
        got = (getattr(self.calc, "k_bands", None) or {}).get(kind)
        if got:
            return got
        from ecodoc.core.refdata import coefficients
        return coefficients()["waste_band" if kind == "waste" else "band"]

    def _waste_flows(self, section: str, per: dict, order: list) -> dict:
        """Движение отходов для строк листа раздела (ключи _waste_rows):
        сумма полей _WASTE_MOVE по записям WasteFlow этого раздела, класс
        опасности строки — из её записей. Запись привязана к строке тем же
        ключом, что строит строку: (код ФККО, Кст, ставка записи) — ставка
        считается тем же calc.waste_rate (раздел — calc.waste_section;
        публичные, ЗП-9: прежде — частные имена calc), что и расчёт (класс опасности,
        отрасль V класса, ТКО IV класса). Так у двух строк одного кода и Кст с
        разной ставкой (класс записи противоречит коду; V класс с разной
        отраслью) у каждой свой класс и своё движение (ЗП-7; раньше ключ был
        (код, Кст) — класс и всё движение уходили в первую строку, у второй
        графы были пустыми). К первой строке кода относится только запись без
        своей строки платы (нет размещения) — чтобы её движение не терялось;
        её класс — только если у строки нет своих записей. В варианте rows_by
        «substance» (строка на код) все записи кода — в его строку. Строки без
        записей — None."""
        from types import SimpleNamespace
        from ecodoc.reports.declaration_nvos.calc import waste_rate, waste_section

        def k_st(w) -> Decimal:
            v = getattr(w, "k_st", None)
            return D(v) if v is not None else Decimal("1")

        wclass = self._waste_class_rates()
        target: dict = {}           # (код, Кст, ставка) → ключ строки
        first_of_code: dict = {}    # код → ключ первой строки
        for key in order:
            d = per[key]
            code = str(d["code"])
            if d["k_st"] is not None and d["rate"] is not None:
                target.setdefault((code, D(d["k_st"]), D(d["rate"])), key)
            first_of_code.setdefault(code, key)
        out: dict = {}
        own: set = set()            # строки, у которых класс взят из своей записи
        for w in self.ctx.wastes:
            if waste_section(w) != section:
                continue
            code = str(w.fkko_code)
            key = target.get((code, k_st(w), D(waste_rate(w, wclass, section))))
            mine = key is not None
            if key is None:
                key = first_of_code.get(code)
            if key is None:
                continue
            agg = out.get(key)
            if agg is None:
                agg = out[key] = SimpleNamespace(
                    hazard_class=w.hazard_class,
                    **{f: Decimal("0") for f in self._WASTE_MOVE})
            if mine and key not in own:
                agg.hazard_class = w.hazard_class
                own.add(key)
            for f in self._WASTE_MOVE:
                setattr(agg, f, getattr(agg, f) + D(getattr(w, f, 0) or 0))
        return out

    def _waste_class_issues(self) -> list[Issue]:
        """Класс опасности записи против 11-й цифры кода ФККО (она и есть класс
        по каталогу): расхождение — ошибка ввода (у одного кода двух классов
        не бывает), а ставка платы берётся по классу записи — предупреждение с
        кодом, по одному на (код, класс записи). Правило общее с 2-ТП (отходы),
        отчётом ПЭК и справкой о движении отходов — core/waste_agg.
        class_digit_issues; у записи с размещением — «ставка взята по классу
        записи»."""
        from ecodoc.core.waste_agg import class_digit_issues
        return class_digit_issues(self.ctx.wastes, rate_note=True)

    def _waste_sheet(self, wb, name: str, title: str, headers: list,
                     widths: list, head_extra: list, rows: list,
                     sum_cols: list, totals: list, with_classes: bool,
                     head_rows=None):
        """Общая вёрстка листа раздела по отходам: заголовок, шапка объекта,
        блок ОРО, две строки заголовков граф (названия и номера), данные,
        «ИТОГО», при необходимости «Всего по тем классам опасности…»,
        подпись исполнителя."""
        ncol = len(headers)
        last = _col(ncol)
        ws = wb.create_sheet(name)
        xlsx.merge(ws, f"A1:{last}1", title, bold=True, border=False)
        if head_rows is None:
            r = self._object_head(ws, 2, last, head_extra)
        else:
            r = 2
            for label, value in head_rows:
                xlsx.merge(ws, f"A{r}:F{r}", label, align="left")
                xlsx.merge(ws, f"G{r}:{last}{r}", value or "", align="left")
                r += 1
        r += 1
        xlsx.widths(ws, dict(zip([_col(i + 1) for i in range(ncol)], widths)))
        xlsx.header_row(ws, r, headers)
        r += 1
        xlsx.header_row(ws, r, [str(i) for i in range(1, ncol + 1)])
        r += 1
        for row in rows:
            xlsx.data_row(ws, r, row)
            r += 1
        mid = _col(sum_cols[0] - 1)
        xlsx.merge(ws, f"A{r}:{mid}{r}", "ИТОГО", align="left", bold=True)
        for col_idx, v in zip(sum_cols, totals):
            xlsx.cell(ws, f"{_col(col_idx)}{r}", fmt_money(v),
                      bold=True)
        r += 1
        if with_classes:
            # корректировка размера платы программой не рассчитывается —
            # строки бланка печатаются пустыми
            xlsx.merge(ws, f"A{r}:{mid}{r}", "Всего по тем классам опасности "
                       "отходов, по которым осуществляется корректировка размера "
                       "платы", align="left")
            for col_idx in sum_cols:
                xlsx.cell(ws, f"{_col(col_idx)}{r}", "")
            r += 1
            xlsx.merge(ws, f"A{r}:{last}{r}", "в том числе:", align="left")
            r += 1
        self._sign_block(ws, r + 1, last)
        return ws

    def _limit_of(self, code: str, shown: set | None = None) -> str:
        """Графа «Установленный лимит на размещение отходов (тонн)» — в модели
        нет, берётся из extra['declaration']['waste_limits'][код ФККО].
        shown — коды, у которых лимит уже напечатан на листе: лимит кода стоит
        только в первой его строке (у строк-групп Кст масса своя, лимит общий —
        при сложении строк он не удваивается; ЗП-7); код добавляется в shown."""
        if shown is not None:
            if code in shown:
                return ""
            shown.add(code)
        lim = (self._decl_extra().get("waste_limits") or {}).get(code)
        return "" if lim in (None, "") else str(lim)

    # Раздел 5 — отходы производства, 27 граф --------------------------------
    def _sheet_section5(self, wb):
        """Раздел 5 по 27 графам ред. 241/№ 182: движение отходов (гр. 6–12),
        размещено (13 = 14 + 15), ставка и коэффициенты (16–24), суммы
        (25 = 14×16×18×20×21×22×23×24; 26 = 15×16×19×20×22×23×24; 27 = 25+26).

        Откуда графы движения: 6 — образовалось; 7 — передано для обработки;
        8 — утилизировано (в т.ч. передано); 9 — обезврежено (в т.ч. передано);
        10 — складировано с прошлого периода >11 мес (в модели нет — пусто);
        11 — остаток на конец периода ≤11 мес (накопление); 12 — передано
        регоператору ТКО (у отходов производства пусто). Графа 17 (коэффициент
        за отходы, утилизированные в течение 11 мес) в формулы сумм не входит
        — печатается пустой; Код/Кпо(Кло)/Кот в расчёте равны 1.
        """
        wband = self._band_k("waste")
        ed = self.edition
        per, order = self._waste_rows("Р5")
        flows = self._waste_flows("Р5", per, order)
        # разметка по бланку: Р5 — только отходы производства; Р6 и далее —
        # свои листы. Если платы по Р5 нет, лист всё равно печатаем (пустой).
        headers = [
            "N п/п", "Наименование вида отходов",
            "Код отходов в соответствии с ФККО",
            "Класс опасности отходов в соответствии с ФККО",
            "Установленный лимит на размещение отходов (тонн)",
            "Движение отходов, образованных в отчетном периоде (тонн): "
            "образовалось за отчетный период (в том числе после обработки)",
            "передано в отчетном периоде для обработки",
            "утилизировано в отчетном периоде, в том числе передано в целях "
            "утилизации",
            "обезврежено в отчетном периоде, в том числе передано в целях "
            "обезвреживания",
            "фактически складировано отходов предыдущего отчетного периода, "
            "не утилизированных в течение 11 месяцев",
            "фактический остаток отходов на конец отчетного периода, срок "
            "накопления которых не превышает 11 месяцев",
            "передано оператору/региональному оператору по обращению с ТКО",
            "Размещено в отчетном периоде, передано другим организациям в целях "
            "размещения (тонн) (гр.14 + гр.15)",
            "в пределах установленного лимита на размещение отходов",
            "сверх установленного лимита на размещение отходов",
            "Ставка платы (Нпл), руб./тонна",
            "Коэффициент к ставке платы за отходы, накопленные и утилизированные "
            "или переданные для утилизации в течение 11 месяцев",
            "Кл", "Ксл", "Код", ed.section5_kpo_name, "Кст", "Кот", "Кинд",
            "Сумма платы в пределах установленного лимита, руб. "
            "(гр.14×16×18×20×21×22×23×24)",
            "Сумма платы сверх установленного лимита, руб. "
            "(гр.15×16×19×20×22×23×24)",
            "Сумма платы за размещение отходов производства, руб. (гр.25+26)",
        ]
        widths = [5, 24, 13, 7, 9, 9, 9, 9, 9, 9, 9, 9, 10, 9, 9, 9, 8,
                  6, 6, 6, 6, 6, 6, 7, 13, 13, 14]
        rows, tot = [], [Decimal("0")] * 3
        shown: dict = {}                # «код наименование» → сумма строк листа
        lim_shown: set = set()          # лимит кода — только в первой его строке
        for n, key in enumerate(order, start=1):
            d = per[key]
            code = d["code"]
            w = flows.get(key)
            m_norm = d["mass"].get("norm", Decimal("0"))
            m_over = d["mass"].get("over", Decimal("0"))
            a_norm = d["amt"].get("norm", Decimal("0"))
            a_over = d["amt"].get("over", Decimal("0"))

            def f(attr):
                return float(D(getattr(w, attr, 0) or 0)) if w else ""

            used = (D(w.used) + D(w.transferred_util)) if w else Decimal("0")
            neut = (D(w.neutralized) + D(w.transferred_neutral)) if w else Decimal("0")
            rows.append([
                n, d["name"], code, (w.hazard_class if w else ""),
                self._limit_of(code, lim_shown), f("generated"), f("transferred_processing"),
                float(used) if w else "", float(neut) if w else "", "",
                f("accumulated_end_nakopl"), "",
                float(m_norm + m_over), float(m_norm), float(m_over),
                _num(d["rate"]), "",
                float(d["k"].get("norm", D(wband["norm"]))),
                float(d["k"].get("over", D(wband["over"]))),
                1.0, 1.0, _num(d["k_st"]), 1.0, _num(d["k_ind"]),
                fmt_money(a_norm), fmt_money(a_over), fmt_money(a_norm + a_over)])
            tot[0] += a_norm
            tot[1] += a_over
            tot[2] += a_norm + a_over
            _add_shown(shown, code, d["name"], a_norm + a_over)
        self._waste_sheet(
            wb, "Раздел 5 (отходы)", "Раздел 5. Расчёт суммы платы за "
            "размещение отходов производства", headers, widths,
            self._oro_rows(), rows, [25, 26, 27], tot, with_classes=True)
        return self._sheet_printed(tot[-1], shown)

    # Раздел 6 — ТКО, 21 графа ----------------------------------------------
    def _sheet_section6(self, wb):
        """Раздел 6 по 21 графе бланка: 7 = 8 + 9 + 10 (принято / в пределах
        лимита / сверх), суммы 18 = 8×11×12×15×16×17 (принятые ТКО —
        регоператор, в модели нет), 19 = 9×11×12×14×15×16×17,
        20 = 10×11×13×15×16×17, 21 = 18+19+20. Лицензия на размещение
        отходов I–IV классов — extra['declaration']['waste_license']."""
        wband = self._band_k("waste")
        per, order = self._waste_rows("Р6")
        flows = self._waste_flows("Р6", per, order)
        decl = self._decl_extra()
        headers = [
            "N п/п", "Наименование вида отходов",
            "Код отходов в соответствии с ФККО",
            "Класс опасности отходов в соответствии с ФККО",
            "Установленный лимит на размещение отходов (тонн)",
            "Образовалось отходов за отчетный период (тонн)",
            "Размещено в отчетном периоде (тонн) (гр.8 + гр.9 + гр.10)",
            "принято отходов в целях размещения в отчетном периоде (тонн)",
            "в пределах установленного лимита на размещение отходов (тонн)",
            "сверх установленного лимита на размещение отходов (тонн)",
            "Ставка платы за размещение ТКО (Нткопл), руб./тонна",
            "Кл", "Ксл", "Кпо", "Кст", "Кот", "Кинд",
            "Сумма платы: размещение принятых отходов, руб. "
            "(гр.8×11×12×15×16×17)",
            "в пределах установленного лимита, руб. (гр.9×11×12×14×15×16×17)",
            "сверх установленного лимита, руб. (гр.10×11×13×15×16×17)",
            "Сумма платы за размещение ТКО, руб. (гр.18+19+20)",
        ]
        widths = [5, 24, 13, 7, 9, 9, 10, 9, 9, 9, 9, 6, 6, 6, 6, 6, 7,
                  13, 13, 13, 14]
        rows, tot = [], [Decimal("0")] * 4
        shown: dict = {}                # «код наименование» → сумма строк листа
        lim_shown: set = set()          # лимит кода — только в первой его строке
        for n, key in enumerate(order, start=1):
            d = per[key]
            code = d["code"]
            w = flows.get(key)
            m_norm = d["mass"].get("norm", Decimal("0"))
            m_over = d["mass"].get("over", Decimal("0"))
            a_norm = d["amt"].get("norm", Decimal("0"))
            a_over = d["amt"].get("over", Decimal("0"))
            rows.append([
                n, d["name"], code, (w.hazard_class if w else ""),
                self._limit_of(code, lim_shown),
                float(D(w.generated)) if w else "",
                float(m_norm + m_over), "", float(m_norm), float(m_over),
                _num(d["rate"]),
                float(d["k"].get("norm", D(wband["norm"]))),
                float(d["k"].get("over", D(wband["over"]))),
                1.0, _num(d["k_st"]), 1.0, _num(d["k_ind"]),
                "", fmt_money(a_norm), fmt_money(a_over),
                fmt_money(a_norm + a_over)])
            tot[1] += a_norm
            tot[2] += a_over
            tot[3] += a_norm + a_over
            _add_shown(shown, code, d["name"], a_norm + a_over)
        extra = self._oro_rows()
        # в Разделе 6 после блока ОРО идёт лицензия на размещение I–IV классов
        extra.insert(5, ("Лицензия на деятельность по размещению отходов "
                         "I - IV классов опасности: №",
                         str(decl.get("waste_license") or "")))
        self._waste_sheet(
            wb, "Раздел 6 (ТКО)", "Раздел 6. Расчёт суммы платы за размещение "
            "твердых коммунальных отходов", headers, widths, extra, rows,
            [18, 19, 20, 21], tot, with_classes=True)
        return self._sheet_printed(tot[-1], shown)

    # Раздел 7 — побочные продукты производства, 13 граф --------------------
    def _sheet_section7(self, wb):
        """Раздел 7: 5 — признано отходами; 11 = 5×6×7×9×10 (≤ 11 мес, через
        Ксл), 12 = 5×6×8×9×10 (> 11 мес, через Кпб), 13 = 11 + 12.
        Срок берётся из дат в calc, коэффициенты — из строк расчёта."""
        per, order = self._waste_rows("Р7")
        flows = self._waste_flows("Р7", per, order)
        # Одно размещение может включать обе части лимита. Графа 4
        # одинакова на обеих строках того же кода ФККО с той же ставкой.
        classes = {(key[0], key[2]): flow.hazard_class for key, flow in flows.items()}
        oro = self._decl_extra().get("oro") or {}
        store = self._decl_extra().get("byprod_storage") or {}
        headers = [
            "N п/п", "Наименование вида отходов",
            "Код отходов в соответствии с ФККО",
            "Класс опасности отходов в соответствии с ФККО",
            "Признано отходами в отчетном периоде (тонн)",
            "Ставка платы (Нпл), руб./тонна", "Ксл", "Кпб", "Кот", "Кинд",
            "за размещение побочных продуктов производства, признанных "
            "отходами, в срок, не превышающий 11 месяцев с даты образования "
            "таких продуктов, руб. (гр.5×6×7×9×10)",
            "за размещение … в срок, превышающий 11 месяцев с даты образования "
            "таких продуктов, руб. (гр.5×6×8×9×10)",
            "Сумма платы за размещение, в том числе складирование побочных "
            "продуктов производства, признанных отходами, руб. (гр.11+12)",
        ]
        widths = [5, 26, 13, 7, 10, 10, 6, 6, 6, 7, 15, 15, 15]
        rows, tot = [], [Decimal("0")] * 3
        shown: dict = {}                # «код наименование» → сумма строк листа
        for n, key in enumerate(order, start=1):
            d = per[key]
            code = d["code"]
            m = d["mass"].get("norm", Decimal("0")) + d["mass"].get("over", Decimal("0"))
            a1 = d["amt"].get("norm", Decimal("0"))
            a2 = d["amt"].get("over", Decimal("0"))
            rows.append([n, d["name"], code, classes.get((code, d["rate"]), ""),
                         float(m), _num(d["rate"]), _num(d["k"].get("norm", 1)),
                         _num(d["k"].get("over", 1)), 1.0,
                         _num(d["k_ind"]), fmt_money(a1), fmt_money(a2),
                         fmt_money(a1 + a2)])
            tot[0] += a1
            tot[1] += a2
            tot[2] += a1 + a2
            _add_shown(shown, code, d["name"], a1 + a2)
        extra = [
            ("Наименование объекта размещения отходов", str(oro.get("name") or "")),
            ("Регистрационный номер объекта размещения отходов", str(oro.get("number") or "")),
            ("Адрес объекта размещения отходов", str(oro.get("address") or "")),
            ("Наименование объекта складирования побочных продуктов "
             "производства, признанных отходами", str(store.get("name") or "")),
            ("Адрес объекта складирования побочных продуктов производства, "
             "признанных отходами", str(store.get("address") or "")),
        ]
        self._waste_sheet(
            wb, "Раздел 7 (побочные продукты)", "Раздел 7. Расчёт суммы платы "
            "за размещение, в том числе складирование, побочных продуктов "
            "производства, признанных отходами", headers, widths, extra, rows,
            [11, 12, 13], tot, with_classes=False)
        return self._sheet_printed(tot[-1], shown)

    # Раздел 8 — вскрышные и вмещающие породы, 19 граф ---------------------
    def _sheet_section8(self, wb):
        """Раздел 8: 6 = 7 + 8 (признано отходами: в пределах лимита / сверх),
        17 = 7×9×10×12×13×14×15×16, 18 = 8×9×11×12×14×15×16, 19 = 17 + 18."""
        wband = self._band_k("waste")
        per, order = self._waste_rows("Р8")
        flows = self._waste_flows("Р8", per, order)
        headers = [
            "N п/п", "Наименование вида отходов",
            "Код отходов в соответствии с ФККО",
            "Класс опасности отходов в соответствии с ФККО",
            "Установленный лимит на размещение отходов (тонн)",
            "Признано отходами в отчетном периоде (тонн) (гр.7 + гр.8)",
            "в пределах установленного лимита на размещение отходов",
            "сверх установленного лимита на размещение отходов",
            "Ставка платы (Нпл), руб./тонна",
            "Кл", "Ксл", "Код", "Кпо", "Кст", "Кот", "Кинд",
            "Сумма платы в пределах установленного лимита, руб. "
            "(гр.7×9×10×12×13×14×15×16)",
            "Сумма платы сверх установленного лимита, руб. "
            "(гр.8×9×11×12×14×15×16)",
            "Сумма платы за размещение вскрышных и вмещающих горных пород, "
            "признанных отходами, руб. (гр.17+18)",
        ]
        widths = [5, 24, 13, 7, 9, 10, 9, 9, 9, 6, 6, 6, 6, 6, 6, 7, 13, 13, 14]
        rows, tot = [], [Decimal("0")] * 3
        shown: dict = {}                # «код наименование» → сумма строк листа
        lim_shown: set = set()          # лимит кода — только в первой его строке
        for n, key in enumerate(order, start=1):
            d = per[key]
            code = d["code"]
            w = flows.get(key)
            m_norm = d["mass"].get("norm", Decimal("0"))
            m_over = d["mass"].get("over", Decimal("0"))
            a_norm = d["amt"].get("norm", Decimal("0"))
            a_over = d["amt"].get("over", Decimal("0"))
            rows.append([
                n, d["name"], code, (w.hazard_class if w else ""),
                self._limit_of(code, lim_shown), float(m_norm + m_over), float(m_norm),
                float(m_over), _num(d["rate"]),
                float(d["k"].get("norm", D(wband["norm"]))),
                float(d["k"].get("over", D(wband["over"]))),
                1.0, 1.0, _num(d["k_st"]), 1.0, _num(d["k_ind"]),
                fmt_money(a_norm), fmt_money(a_over), fmt_money(a_norm + a_over)])
            tot[0] += a_norm
            tot[1] += a_over
            tot[2] += a_norm + a_over
            _add_shown(shown, code, d["name"], a_norm + a_over)
        self._waste_sheet(
            wb, "Раздел 8 (породы)", "Раздел 8. Расчёт суммы платы за размещение "
            "вскрышных и вмещающих горных пород, признанных отходами", headers,
            widths, self._oro_rows(), rows, [17, 18, 19], tot, with_classes=False)
        return self._sheet_printed(tot[-1], shown)

    # Раздел 9 — побочные продукты животноводства, 10 граф -------------------
    def _sheet_section9(self, wb):
        """Раздел 9: шапка — ОКТМО и адрес места выявления нарушения (по акту
        контрольного мероприятия, ч. 6 ст. 5 ФЗ № 248-ФЗ), ОРО; 10 = 5×6×7×8×9.
        Кж (коэффициент за отходы животноводства) в расчёте не применяется —
        графа пустая."""
        per, order = self._waste_rows("Р9")
        flows = self._waste_flows("Р9", per, order)
        decl = self._decl_extra()
        oro = decl.get("oro") or {}
        place = decl.get("violation_place") or {}
        headers = [
            "N п/п", "Наименование вида отходов",
            "Код отходов в соответствии с ФККО",
            "Класс опасности отходов в соответствии с ФККО",
            "Признано отходами в отчетном периоде (тонн)",
            "Ставка платы (Нпл), руб./тонна", "Кж", "Кот", "Кинд",
            "Сумма платы за размещение побочных продуктов животноводства, "
            "признанных отходами, руб. (гр.5×6×7×8×9)",
        ]
        widths = [5, 26, 13, 7, 10, 10, 6, 6, 7, 16]
        rows, tot = [], [Decimal("0")]
        shown: dict = {}                # «код наименование» → сумма строк листа
        for n, key in enumerate(order, start=1):
            d = per[key]
            code = d["code"]
            w = flows.get(key)
            m = sum(d["mass"].values(), Decimal("0"))
            a = sum(d["amt"].values(), Decimal("0"))
            rows.append([n, d["name"], code, (w.hazard_class if w else ""),
                         float(m), _num(d["rate"]), "", 1.0, _num(d["k_ind"]),
                         fmt_money(a)])
            tot[0] += a
            _add_shown(shown, code, d["name"], a)
        head_rows = [
            ("ОКТМО места выявления нарушения", str(place.get("oktmo") or "")),
            ("Адрес места выявления нарушения", str(place.get("address") or "")),
            ("Наименование объекта размещения отходов", str(oro.get("name") or "")),
            ("Регистрационный номер объекта размещения отходов (в случае его "
             "присвоения)", str(oro.get("number") or "")),
            ("Адрес объекта размещения отходов", str(oro.get("address") or "")),
        ]
        self._waste_sheet(
            wb, "Раздел 9 (животноводство)", "Раздел 9. Расчёт суммы платы за "
            "размещение побочных продуктов животноводства, признанных отходами",
            headers, widths, [], rows, [10], tot, with_classes=False,
            head_rows=head_rows)
        return self._sheet_printed(tot[-1], shown)

    # Раздел 10 — искусственные грунты (только № 182), 13 граф --------------
    def _sheet_section10(self, wb):
        """Раздел 10 формы № 182: 11 = 5×6×7×9×10 (в пределах установленных
        лимитов, через Кл), 12 = 5×6×8×9×10 (в отсутствие лимитов, через Ксл),
        13 = 11 + 12. placed_norm → графа 11, placed_over → графа 12."""
        wband = self._band_k("waste")
        per, order = self._waste_rows("Р10")
        flows = self._waste_flows("Р10", per, order)
        decl = self._decl_extra()
        oro = decl.get("oro") or {}
        store = decl.get("soil_storage") or {}
        headers = [
            "N п/п", "Наименование вида отходов",
            "Код отходов в соответствии с ФККО",
            "Класс опасности отходов в соответствии с ФККО",
            "Признано отходами в отчетном периоде (тонн)",
            "Ставка платы (Нпл), руб./тонна", "Кл", "Ксл", "Кот", "Кинд",
            "за размещение искусственных грунтов, признанных отходами, в срок, "
            "не превышающий 11 месяцев (или иной срок) с даты образования таких "
            "грунтов, в пределах установленных лимитов, руб. (гр.5×6×7×9×10)",
            "… в отсутствие установленных лимитов, руб. (гр.5×6×8×9×10)",
            "Сумма платы за размещение, в том числе складирование искусственных "
            "грунтов, признанных отходами, руб. (гр.11+12)",
        ]
        widths = [5, 26, 13, 7, 10, 10, 6, 6, 6, 7, 15, 15, 15]
        rows, tot = [], [Decimal("0")] * 3
        shown: dict = {}                # «код наименование» → сумма строк листа
        for n, key in enumerate(order, start=1):
            d = per[key]
            code = d["code"]
            w = flows.get(key)
            m = d["mass"].get("norm", Decimal("0")) + d["mass"].get("over", Decimal("0"))
            a1 = d["amt"].get("norm", Decimal("0"))
            a2 = d["amt"].get("over", Decimal("0"))
            rows.append([n, d["name"], code, (w.hazard_class if w else ""),
                         float(m), _num(d["rate"]),
                         float(d["k"].get("norm", D(wband["norm"]))),
                         float(d["k"].get("over", D(wband["over"]))),
                         1.0, _num(d["k_ind"]), fmt_money(a1), fmt_money(a2),
                         fmt_money(a1 + a2)])
            tot[0] += a1
            tot[1] += a2
            tot[2] += a1 + a2
            _add_shown(shown, code, d["name"], a1 + a2)
        extra = [
            ("Наименование объекта размещения отходов", str(oro.get("name") or "")),
            ("Регистрационный номер объекта размещения отходов", str(oro.get("number") or "")),
            ("Адрес объекта размещения отходов", str(oro.get("address") or "")),
            ("Наименование объекта складирования искусственных грунтов, "
             "признанных отходами", str(store.get("name") or "")),
            ("Адрес объекта складирования искусственных грунтов, признанных "
             "отходами", str(store.get("address") or "")),
        ]
        self._waste_sheet(
            wb, "Раздел 10 (грунты)", "Раздел 10. Расчёт суммы платы за "
            "размещение, в том числе складирование, искусственных грунтов, "
            "признанных отходами", headers, widths, extra, rows, [11, 12, 13],
            tot, with_classes=False)
        return self._sheet_printed(tot[-1], shown)

    # ----- служебный лист (ПНГ: бланк Разделов 2–3 не воспроизводится) -----
    def _sheet_lines(self, wb, title: str, medium: str,
                     sections: tuple = ()):
        c = self.calc
        rows = [ln for ln in c.lines if ln.medium == medium
                and (not sections or ln.section in sections)]
        ws = wb.create_sheet(title)
        headers = ["Раздел", "Код", "Наименование", "Норматив", "Масса, т",
                   "Ставка, руб.", "Кинд", "Кнорм", "Кдоп", "Плата, руб."]
        xlsx.header_row(ws, 1, headers,
                        widths=[8, 12, 32, 22, 12, 14, 8, 8, 8, 16])
        r = 2
        # «Код» — код вещества записи, не ключ ставки «имя:…» (ЗП-5, П4-1)
        for ln, code in zip(rows, self._shown_codes(rows)):
            xlsx.data_row(ws, r, [
                ln.section, code, _line_name(ln), _BAND_RU.get(ln.band, ln.band),
                float(ln.mass), float(ln.rate), float(ln.k_ind),
                float(ln.k_band), float(ln.k_extra), fmt_money(ln.amount)])
            r += 1
        # итог по листу
        total = sum((ln.amount for ln in rows), start=type(rows[0].amount)(0)) if rows else 0
        tcell = ws.cell(row=r, column=9, value="ИТОГО:")
        tcell.font = xlsx.BOLD
        v = ws.cell(row=r, column=10, value=fmt_money(total))
        v.font = xlsx.BOLD
        self._print_notes(ws, r + 1, "J", rows)
