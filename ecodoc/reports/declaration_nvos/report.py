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
from functools import cached_property
from pathlib import Path

from ecodoc.core import nvos as _nvos
from ecodoc.core.models import Issue, Medium, ReportContext
from ecodoc.core.money import D, fmt_money
from ecodoc.core.registry import register
from ecodoc.reports import _site
from ecodoc.render import xlsx
from ecodoc.render.xmlutil import el, write_tree
from ecodoc.reports.base import Report
from ecodoc.reports.declaration_nvos import allocation, settlement
from ecodoc.reports.declaration_nvos.inputs import checked_context, requisite_errors
from ecodoc.reports.declaration_nvos.calc import (
    EXCLUDED_PREFIX, SECTIONS, PaymentResult, calculate, display_codes,
    draft_reasons as _calc_draft_reasons)
from ecodoc.reports.declaration_nvos.editions import (
    KBK, KIND_RU, KIND_SECTIONS, Edition, edition_for_year, rosprirodnadzor_for)

from lxml import etree
from openpyxl.utils import get_column_letter as _col

_BAND_RU = {"norm": "в пределах норматива", "limit": "в пределах лимита",
            "over": "сверх лимита/норматива"}



_ADV_METHODS = (
    ("quarter", "одна четвертая часть суммы платы за негативное воздействие "
                "на окружающую среду"),
    ("ndv", "одна четвертая часть суммы платы, определенная по НДВ, ВРВ "
            "(НДС, ВРС, лимитам на размещение отходов)"),
    ("pek", "по данным производственного экологического контроля"),
)

_ADV_SYNONYM = {"quarter": "quarter", "1/4": "quarter", "q": "quarter",
                "ndv": "ndv", "vrv": "ndv", "limit": "ndv", "ндв": "ndv",
                "pek": "pek", "пэк": "pek"}


_KBK_AIR, _KBK_PNG, _KBK_WATER, _KBK_WASTE, _KBK_TKO = (
    KBK["air"], KBK["png"], KBK["water"], KBK["waste"], KBK["tko"])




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




DRAFT_PREFIX = "ЧЕРНОВИК_"


NOT_REQUIRED_PREFIX = "НЕ_ТРЕБУЕТСЯ_"







NO_CODE_REASON = _nvos.NO_CODE_REASON




NO_CODE_MODES = ("draft", "not_required")





NO_OBJECTS_REASON = _nvos.NO_OBJECTS_REASON










ROWS_BY_MODES = ("group", "substance")


def _num(v):
    """Число графы листа; None (у групп строки разные значения) — пусто."""
    return "" if v is None else float(v)


def _air_fact_place() -> str:
    from ecodoc.core import places
    return places.json_place("признак «проектные массы выбросов приняты как фактические»",
                             '"air_fact_confirmed": true')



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


        context, self._input_issues = checked_context(context)
        super().__init__(context)
        self._calc: PaymentResult | None = None
        self._air_skip = False

        self._air_if_confirmed: tuple[Decimal, Decimal] | None = None

        self._printed_cache: tuple | None = None
        self._points = []
        self._point_number = ""

    @cached_property
    def _plan(self):
        return allocation.resolve(self.ctx, self._decl_objects())

    @cached_property
    def _parts(self):
        parts = []
        for ctx in self._plan.contexts:
            part = DeclarationNVOS(ctx)
            part._plan = allocation.Allocation()
            for medium, number, piece in allocation.point_contexts(ctx):
                sub = DeclarationNVOS(piece)
                sub._plan = allocation.Allocation()
                sub._point_number = number
                part._points.append((medium, sub))
            parts.append(part)
        return parts

    def _part_gaps(self, part):
        gaps = part._blank_gaps()
        if len(self._parts) > 1:
            code = _nvos.normalize(part.ctx.objects[0].code)
            for gap in gaps:


                if '"declaration": {' in gap.message and gap.message.endswith("}"):
                    gap.message = gap.message.replace('"declaration": {',
                        '"declaration": {"by_object": {"' + code + '": {', 1) + "}}"
        return gaps

    @property
    def calc(self) -> PaymentResult:
        result = self._calculate()
        for message in self._input_issues:
            if message not in result.warnings:
                result.warnings.append(message)
                result.draft_notes.append({"medium": "", "text": message})
        return result

    def _calculate(self) -> PaymentResult:
        if self._calc is None:
            if self._parts:
                self._calc = allocation.combine(self._parts)
                return self._calc
            if self._points:
                self._calc = allocation.combine([p for _, p in self._points])
                return self._calc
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
        if self._parts:
            reasons = list(self._plan.notes)
            for part in self._parts:
                code = part.ctx.objects[0].code
                if part._air_not_counted():
                    reasons.append(f"{code} — проектные выбросы не включены в плату. "
                                   "Сверьте с фактическим учётом по этому объекту.")
                reasons.extend(f"{code} — {msg}" for msg in part.draft_reasons())
                reasons.extend(f"{code} — {issue.message}" for issue in self._part_gaps(part))
            return list(dict.fromkeys([*self._input_issues, *reasons]))
        if self._points:
            reasons = list(self._settlement.issues)
            for medium, sub in self._points:
                prefix = {"air": "Источник", "water": "Выпуск", "waste": "Отходы"}[medium]
                label = f"{prefix} {sub._point_number}".strip()
                if sub._air_not_counted():
                    reasons.append(f"{label} — проектные выбросы не учтены в плате.")
                reasons.extend(f"{label} — {msg}" for msg in sub.draft_reasons())
            return list(dict.fromkeys([*self._input_issues, *reasons]))
        skip = self._air_not_counted()
        reasons = _calc_draft_reasons(self.calc, air_counted=not skip,
                                      if_confirmed=self._air_if_confirmed if skip else None)
        no_code = no_code_reason(self.ctx)
        reasons.extend(msg for _, msg in self._requisite_errors())
        return (([no_code] if no_code else []) + self._allocation_reasons() + list(reasons)
                + self._same_code_draft_reasons() + self._sheet_sum_reasons()
                + self._settlement.issues)

    def _allocation_reasons(self) -> list[str]:
        """Общий расчёт нельзя выдавать за распределение по объектам НВОС."""
        from ecodoc.core import site_profile
        if self._plan.problems:
            return ["Плата не распределена по объектам. Общая сумма предварительная. "
                    "Не подписывайте до сверки.", *dict.fromkeys(self._plan.problems)]
        if self._parts:
            return []
        if not self.calc.lines or len(self.ctx.objects) < 2:
            return []
        codes = site_profile.distinct_codes(self.ctx)
        if not codes:
            return []
        if len(codes) == 1 and len(self._decl_objects()) == 1 and not site_profile.has_mixed_objects(self.ctx):
            return []
        if len(codes) > 1:
            detail = "В базе несколько объектов НВОС — " + ", ".join(codes) + "."
        elif site_profile.has_mixed_objects(self.ctx):
            detail = "Кроме объекта " + codes[0] + " есть отдельная площадка без подтверждённого кода."
        else:
            detail = "Код НВОС " + codes[0] + " встречается в нескольких карточках. Проверьте дубли."
        return [detail + " Плата не распределена по объектам. Итог рассчитан по общей базе. "
                "Сверьте массы выбросов, сбросов и размещения отходов по каждой площадке и ОКТМО. "
                "Не подавайте декларацию с общей суммой вместо разбивки."]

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


    _GROUPED_SHEETS = {"Р1": "Раздел 1 (выбросы)", "Р4": "Раздел 4 (сбросы)",
                       "Р5": "Раздел 5 (отходы)", "Р6": "Раздел 6 (ТКО)",
                       "Р7": "Раздел 7 (побочные продукты)", "Р8": "Раздел 8 (породы)",
                       "Р9": "Раздел 9 (животноводство)", "Р10": "Раздел 10 (грунты)"}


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
            except Exception:
                got = None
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


                return f"{code} {name}".strip() if waste else str(name)
            printed = printed_all[sect]["rows"]
            counted: dict = {}
            first: dict = {}
            for ln in lines:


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



        if (not marked and self._no_code_mode() == "not_required" and self.ctx.objects
                and no_object_code(self.ctx)):
            marked = True
        return out_path.with_name((NOT_REQUIRED_PREFIX if marked else "") + core)

    @property
    def edition(self) -> Edition:
        """Редакция формы по отчётному году (2025 → № 241, далее → № 182)."""
        return edition_for_year(self.ctx.period.year)


    def _requisite_errors(self):
        return requisite_errors(self.ctx.organization, self._obj_oktmo(), self._decl_extra())

    def validate(self) -> list[Issue]:
        from ecodoc.core.validators import ogrn_valid
        issues: list[Issue] = [] if self._parts else _site.issues(self.ctx)
        o = self.ctx.organization
        if not o.inn:
            issues.append(Issue("error", "ИНН", "не указан ИНН плательщика"))
        issues.extend(Issue("error", field, msg) for field, msg in self._requisite_errors())
        if o.ogrn and not ogrn_valid(str(o.ogrn)):
            issues.append(Issue("warning", "ОГРН",
                                f"ОГРН {o.ogrn} не проходит проверку — сверьте"))
        if not o.name:
            issues.append(Issue("error", "наименование", "не указано наименование организации"))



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
        if not self._parts:
            issues.extend(self._waste_class_issues())



        from ecodoc.core import approver
        fio_gap = approver.head_fio(self.ctx, "в декларации", card=True)[1]
        if fio_gap:
            issues.append(Issue("warning", "руководитель", fio_gap))
        reasons = self.draft_reasons()
        if reasons:
            issues.append(Issue(
                "warning", "черновик",
                f"декларация выпускается только как {DRAFT_PREFIX}: " + "; ".join(reasons)))



        from ecodoc.core import sanitize_sources as _ss
        for g in _ss.stage_gaps(self.ctx):
            issues.append(Issue("warning", "стадия площадки", g))
        for part in self._parts or [self]:
            details = part._object_issues() + part._oktmo_issues() + self._part_gaps(part)
            if part is self:
                issues.extend(details)
            else:
                details.extend(part._waste_class_issues())
                details.extend(_site.issues(part.ctx))
                issues.extend(Issue(item.level, item.field, f"{part.ctx.objects[0].code} — {item.message}")
                              for item in details)
        return issues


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
        objs = self._decl_objects()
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

        active = {ln.section for ln in self.calc.lines if ln.mass}
        if "Р4" in active and not decl.get("water_permit"):
            issues.append(Issue(
                "warning", "Раздел 4",
                "не указаны реквизиты документа, на основании которого "
                "осуществляются сбросы: "
                + _decl_place("документ на сбросы для декларации",
                              '"water_permit": {"number": "№ … от …"}')))
        if "Р4" in active and not decl.get("water_outlet"):
            issues.append(Issue(
                "warning", "Раздел 4",
                "не указан выпуск (номер, ОКТМО выпуска): "
                + _decl_place("выпуск сточных вод для декларации",
                              '"water_outlet": {"number": "1", "oktmo": "11 цифр"}')))
        waste_sections = [s for s in ("Р5", "Р6", "Р7", "Р8", "Р9", "Р10")
                          if s in active]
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


    def render_xml(self, out_path: Path) -> Path:
        out_path = self._out_path(out_path)
        o = self.ctx.organization
        per = self.ctx.period
        c = self.calc

        root = etree.Element("ДекларацияНВОС", version="0.1", форма=self.code,
                             редакция=self.edition.key)
        reasons = self.draft_reasons()
        if reasons:

            el(root, "Черновик", "; ".join(reasons))
        stamp = self._not_required_stamp()
        if stamp:

            el(root, "Применимость", stamp)

        plat = el(root, "Плательщик")
        el(plat, "Наименование", o.name)
        el(plat, "ИНН", o.inn)
        el(plat, "КПП", o.kpp)
        el(plat, "ОГРН", o.ogrn)
        el(plat, "ОКТМО", o.oktmo)
        el(plat, "Адрес", o.address)
        el(plat, "Руководитель", o.director_name)
        el(root, "ОтчётныйГод", per.year)



        objs = el(root, "ОбъектыНВОС")
        for index, ob in enumerate(self._decl_objects()):
            x = el(objs, "Объект")
            el(x, "Код", ob.code)
            el(x, "Наименование", ob.name)
            el(x, "Категория", ob.category)
            if index == 0 and not self._parts:
                el(x, "Адрес", self._obj_address(ob))
                el(x, "ОКТМО", self._obj_oktmo(ob))
            else:
                el(x, "Адрес", ob.address)
                el(x, "ОКТМО", ob.oktmo)
            if self._parts:
                part = self._parts[index]
                el(x, "Плата", part.calc.total)
                self._xml_settlement(x, part)
                for values in allocation.sources(part):
                    source = el(x, "Основание")
                    for key, value in zip(("ОКТМО", "Показатель", "Номер", "Документ",
                                           "ВПределах", "Временно", "Сверх"), values[2:]):
                        el(source, key, value)



        lines_el = el(root, "СтрокиРасчёта")
        groups = [sub for part in self._parts for _, sub in (part._points or [("", part)])]
        owners = {id(ln): part for part in groups for ln in part.calc.lines}
        shown = ([code for part in groups for code in part._shown_codes(part.calc.lines)]
                 if self._parts else self._shown_codes(c.lines))
        for ln, code in zip(c.lines, shown):
            x = el(lines_el, "Строка", среда=ln.medium, норматив=ln.band,
                   раздел=ln.section)
            if self._parts:
                owner = owners[id(ln)]
                kind = next(k for k, sections in KIND_SECTIONS.items() if ln.section in sections)
                el(x, "КодОбъекта", owner.ctx.objects[0].code)
                el(x, "ОКТМО", owner._calc_okt(kind)[0])
                if kind in ("air", "png", "water"):
                    target = "water_outlet" if kind == "water" else "stationary_source"
                    el(x, "НомерВыпуска" if kind == "water" else "НомерИсточника",
                       owner._decl_extra()[target].get("number", ""))
            el(x, "Код", code)



            el(x, "Наименование", _line_name(ln))
            el(x, "Масса", ln.mass)
            el(x, "Ставка", ln.rate)
            el(x, "КоэффИндексации", ln.k_ind)
            el(x, "КоэффНорматива", ln.k_band)
            el(x, "КоэффДоп", ln.k_extra)
            el(x, "Плата", ln.amount)
            if str(getattr(ln, "note", "") or "").strip():

                el(x, "Пояснение", _line_note(ln))


        tot = el(root, "Итоги")
        for key in SECTIONS:
            if key == "Р10" and not self.edition.has_section10:
                continue
            el(tot, "Раздел", c.by_section.get(key, Decimal("0.00")), код=key, наим=SECTIONS[key])
        el(tot, "ПлатаВыбросы", c.total_air)
        el(tot, "ПлатаСбросы", c.total_water)
        el(tot, "ПлатаОтходы", c.total_waste)
        el(tot, "ПлатаВсего", c.total)
        if self._parts:
            for name, field in self._TOTAL_FIELDS:
                el(tot, name, self._payment_total(field))
        else:
            self._xml_settlement(tot, self)

        write_tree(root, out_path)
        return out_path


    _TOTAL_FIELDS = (("Вычет", "deduction"), ("ПослеВычета", "payable"), ("Зачтено", "offset"),
                     ("Авансы", "advance"), ("КДоплате", "due"), ("КВозврату", "refund"))

    def _xml_settlement(self, node, part):
        detail = part._settlement
        for name, field in self._TOTAL_FIELDS:
            el(node, name, detail.total(field))
        for kind, row in detail.rows.items():
            if not (row.base or row.advance or row.offset or row.deduction):
                continue
            x = el(node, "РасчётПлатежа", вид=kind)
            el(x, "Начислено", row.base)
            for name, field in self._TOTAL_FIELDS:
                el(x, name, getattr(row, field))
            for q, amount in row.quarter.items():
                if amount:
                    el(x, "Аванс", amount, квартал=q[-1])
            if row.offset:
                el(x, "Решение", detail.decision)
            if row.document:
                el(x, "Документы", row.document)

    def render_print(self, out_path: Path) -> Path:
        out_path = self._out_path(out_path)
        wb = xlsx.new_workbook()


        self._sheet_title(wb)
        self._sheet_summary(wb)
        if self._parts:
            self._sheet_sources(wb)
            for index, part in enumerate(self._parts, 1):
                start = len(wb.worksheets)
                part._detail_sheets(wb)
                for ws in wb.worksheets[start:]:
                    ws.title = f"{index} · {ws.title}"[:31]
                    ws.oddHeader.center.text = f"Объект {index}   {part.ctx.objects[0].code}"
        else:
            self._detail_sheets(wb)
        if self._parts or any(self._settlement.total(k) for k in ("deduction", "advance", "offset")):
            self._sheet_reconciliation(wb)
        if self.draft_reasons():
            self._sheet_draft(wb)
        self._sheet_not_required(wb)
        from ecodoc.reports._print_layout import prepare
        prepare(wb, self.code)
        xlsx.save(wb, out_path)
        return out_path

    def _sheet_sources(self, wb):
        """Приложение к печатной форме для сверки с исходными документами."""
        ws = wb.create_sheet("Сверка платы")
        headers = ("№", "Код НВОС", "Объект", "ОКТМО платы", "Показатель", "Источник / выпуск №",
                   "Первичный документ", "Норматив, т", "Лимит, т", "Сверх, т", "Плата за объект, руб.")
        xlsx.widths(ws, dict(zip("ABCDEFGHIJK", (6, 24, 27, 16, 34, 16, 42, 16, 16, 16, 20))))
        xlsx.merge(ws, "A1:K1", "Сверка начислений по объектам и первичным документам", bold=True)
        ws.freeze_panes = "C3"
        ws.print_title_rows = "1:2"
        ws.page_setup.orientation = "landscape"
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        for col, head in zip("ABCDEFGHIJK", headers):
            xlsx.cell(ws, col + "2", head, bold=True, fill=True)
        ws.row_dimensions[2].height = 36
        r = 3
        for number, part in enumerate(self._parts, 1):
            for i, row in enumerate(allocation.sources(part)):
                for col, value in zip("ABCDEFGHIJK", (number, *row, part.calc.total if not i else "")):
                    xlsx.cell(ws, f"{col}{r}", settlement.for_excel(value), align="left" if col in "CEG" else "center")
                    if isinstance(value, str):
                        ws[f"{col}{r}"].data_type = "s"
                ws.row_dimensions[r].height = 48
                r += 1
        xlsx.merge(ws, f"A{r}:J{r}", "ИТОГО начислено, руб.", bold=True)
        xlsx.cell(ws, f"K{r}", settlement.for_excel(self.calc.total), bold=True)

    def _sheet_reconciliation(self, wb):
        ws = wb.create_sheet("Расчёты с бюджетом")
        xlsx.widths(ws, dict(zip("ABCDEFGHIJK", (23, 30, 16, 16, 16, 16, 16, 16, 16, 16, 44))))
        xlsx.merge(ws, "A1:K1", "Сверка с бюджетом по объектам и видам платы, руб.", bold=True)
        ws.freeze_panes, ws.print_title_rows = "C3", "1:2"
        ws.page_setup.orientation = "landscape"
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        headers = ("Код НВОС", "Вид платы", "ОКТМО", "Начислено", "Вычет", "После вычета",
                   "Зачтено", "Авансы", "К доплате", "К возврату", "Документы и решение о зачёте")
        xlsx.header_row(ws, 2, headers)
        ws.row_dimensions[2].height = 40
        fields = ("base", *(field for _, field in self._TOTAL_FIELDS))
        r = 3
        for part in self._parts or [self]:
            detail = part._settlement
            code = getattr(part._first_object(), "code", "") if self._parts or len(self._decl_objects()) == 1 else ""
            for kind, row in detail.rows.items():
                if not (row.base or row.advance or row.offset or row.deduction):
                    continue
                proof = " · ".join(filter(None, (row.document, detail.decision if row.offset else "")))
                cells = [code, KIND_RU[kind], part._calc_okt(kind)[0] if code else "",
                         *(getattr(row, f) for f in fields), proof]
                for col, value in zip("ABCDEFGHIJK", cells):
                    xlsx.cell(ws, f"{col}{r}", settlement.for_excel(value), align="left" if col in "BK" else "center")
                    if isinstance(value, str):
                        ws[f"{col}{r}"].data_type = "s"
                ws.row_dimensions[r].height = 60
                r += 1
        xlsx.merge(ws, f"A{r}:C{r}", "ИТОГО", bold=True)
        for col, field in zip("DEFGHIJ", fields):
            xlsx.cell(ws, f"{col}{r}", settlement.for_excel(self._payment_total(field)), bold=True)
        if self.draft_reasons():
            xlsx.merge(ws, f"A{r+1}:K{r+1}", "ЧЕРНОВИК. До перечисления проверьте замечания.", bold=True)

    def _detail_sheets(self, wb):
        bs = self.calc.by_section
        self._sheet_calc(wb)
        self._sheet_advances(wb)
        for medium in ("air", "water"):
            sections = [p for key, p in self._points if key == medium] or [self]
            for i, sub in enumerate(sections, 1):
                if medium == "air":
                    sub._sheet_section1(wb)
                else:
                    sub._sheet_section4(wb)
                if len(sections) > 1:
                    title = self._GROUPED_SHEETS["Р1" if medium == "air" else "Р4"]
                    wb.worksheets[-1].title = f"{title} · {i}"
                if medium == "air" and any(ln.section in ("Р2", "Р3") for ln in sub.calc.lines):
                    sub._sheet_lines(wb, f"Разделы 2-3 (ПНГ){' · '+str(i) if len(sections)>1 else ''}",
                                     Medium.AIR.value, sections=("Р2", "Р3"))
        self._sheet_section5(wb)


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
        decl = e.get("declaration")
        return decl if isinstance(decl, dict) else {}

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
        ob = self._first_object()





        nvos_code = str(getattr(ob, "code", "") or "")
        region = str(getattr(ob, "region_code", "") or "")
        oktmo = getattr(ob, "oktmo", "") or str(e.get("site_oktmo") or "")

        if str(oktmo).startswith(("118", "718", "719")) and str(oktmo)[:2] == nvos_code[:2]:
            nvos_code = ""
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

    @cached_property
    def _settlement(self):
        return settlement.compute(self)

    def _payment_total(self, field):
        return sum((p._settlement.total(field) for p in self._parts or [self]), settlement.ZERO)

    def _kind_after_deduction(self) -> dict:
        return {k: sum((p._settlement.rows[k].payable for p in self._parts or [self]), settlement.ZERO)
                for k in self.edition.kinds}




    def _site_extra(self) -> dict:
        return self.ctx.extra if isinstance(self.ctx.extra, dict) else {}

    def _obj_address(self, ob=None) -> str:


        from ecodoc.core.site_profile import object_address_line
        chosen = self._first_object()
        if chosen is not None and (ob is None or ob is chosen):
            address = _site.objects(self.ctx)[0].address
            if not address or chosen.address:
                return address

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
        ob = self._first_object()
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
        ob = self._first_object()
        split = "F"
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


        is_ip = len(str(o.inn or "").strip()) == 12
        decl = self._decl_extra()

        corr = str(decl.get("correction") or e.get("correction") or "").strip()
        kind = str(decl.get("doc_kind") or e.get("doc_kind") or "").lower()
        is_corr = bool(corr and corr not in ("0", "—")) or kind.startswith(
            ("уточ", "corr"))
        pages = str(decl.get("pages") or "")
        attach = str(decl.get("attachment_sheets") or "")
        szpk = decl.get("szpk") or {}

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


    def _sheet_summary(self, wb):
        """Стр. 3–4 бланка: категория объекта НВОС → сумма платы к внесению.

        По бланку — одна строка данных на объект (категория может быть
        пустой), строка «ИТОГО» и блок подписи исполнителя. Разбивка на
        несколько объектов допустима только по подтверждённым исходным строкам.
        """
        o = self.ctx.organization
        decl = self._decl_extra()
        total = self._payment_total("payable")
        ws = wb.create_sheet("Информация о суммах платы")
        xlsx.widths(ws, {"A": 50, "B": 28})
        xlsx.merge(ws, "A1:B1", "Информация о суммах платы, подлежащих "
                   "внесению в бюджет", bold=True)
        xlsx.cell(ws, "A2", "Категория объекта, оказывающего негативное "
                  "воздействие на окружающую среду", bold=True, fill=True)
        xlsx.cell(ws, "B2", "Сумма платы, подлежащая внесению в бюджет",
                  bold=True, fill=True)
        r = 3
        objs = self._decl_objects() or [None]


        unallocated = bool(self._allocation_reasons())
        single = len(objs) == 1 and not unallocated
        for i, ob in enumerate(objs):
            xlsx.cell(ws, f"A{r}", (getattr(ob, "category", "") or "") if ob else "")
            amount = total if single else self._parts[i]._settlement.total("payable") if self._parts else None
            xlsx.cell(ws, f"B{r}", fmt_money(amount) if amount is not None else "")
            r += 1
        xlsx.cell(ws, f"A{r}", "ИТОГО", bold=True)
        xlsx.cell(ws, f"B{r}", fmt_money(total), bold=True)
        if unallocated or self.draft_reasons():

            warning = ("Плата не распределена по объектам. Указан только общий итог."
                       if unallocated else "Проверьте замечания на листе «ЧЕРНОВИК».")
            xlsx.merge(ws, f"A{r+1}:B{r+1}", f"ЧЕРНОВИК. {warning} Не подписывайте до сверки.", bold=True)
            ws.row_dimensions[r+1].height = 48
        r += 2
        executor = str(decl.get("executor") or "") or o.director_name
        xlsx.cell(ws, f"A{r}", "Достоверность и полноту сведений, указанных "
                  "на данных страницах, подтверждаю:", border=False, align="left")
        xlsx.cell(ws, f"A{r+1}", f"Исполнитель ____________ {executor} "
                  "(подпись, Ф.И.О)", border=False, align="left")
        xlsx.cell(ws, f"A{r+2}", "Дата (цифрами: день, месяц, год): "
                  "«____» __________ 20___ г.", border=False, align="left")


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
                   for k, v in settlement._mapping(decl, "advance_method").items()}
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
        detail = self._settlement
        ded, off, pay = (detail.amounts(k) for k in ("deduction", "offset", "payable"))
        ded_total, off_total, pay_total = (detail.total(k) for k in ("deduction", "offset", "payable"))
        adv_q, adv_kind = detail.amounts("quarter"), detail.amounts("advance")
        adv_total = detail.total("advance")
        fin, ret = detail.amounts("due"), detail.amounts("refund")
        fin_total, ret_total = detail.total("due"), detail.total("refund")

        ws = wb.create_sheet("стр.2")
        xlsx.widths(ws, {"A": 10, "B": 64, "C": 26, "D": 18})
        xlsx.merge(ws, "A1:D1", "Расчёт суммы платы, подлежащей внесению в бюджет "
                   f"({ed.header})", bold=True, border=False)
        xlsx.cell(ws, "A3", "Код строки", bold=True, fill=True)
        xlsx.cell(ws, "B3", "Показатели", bold=True, fill=True, align="left")
        xlsx.cell(ws, "C3", "КБК / ОКТМО", bold=True, fill=True)
        xlsx.cell(ws, "D3", "Сумма, руб.", bold=True, fill=True)
        n = len(kinds)

        sum_row = {"air": "040", "png": "060", "water": "080", "waste": "100",
                   "tko": "120"}
        for k, blk in ed.blocks.items():
            sum_row[k] = blk[2]
        plus = "+".join(f"02{i}" for i in range(1, n + 1))
        rows = [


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



            ("121", "  плата за размещение принятых ТКО", "",
             fmt_money(detail.tko_accepted)),
            ("122", "  плата за размещение ТКО в пределах установленного "
                    "лимита на их размещение", "", band("Р6", "norm")),
            ("123", "  плата за размещение ТКО сверх установленного лимита "
                    "на их размещение", "", band("Р6", "over")),
        ]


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
                     fmt_money(detail.total("adjusted_base"))))
        for i, k in enumerate(kinds, start=1):

            rows.append((f"16{i}", f"  {KIND_RU[k].replace('плата', 'платы', 1)}",
                         "", fmt_money(detail.rows[k].adjusted_base)))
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
                     detail.decision, None))
        rows.append(("190", "Сведения о суммах внесенных авансовых платежей, "
                            "всего (190 = 191+192+193+194+195)", "",
                     fmt_money(adv_total)))
        adv_ru = {"air": "за выбросы", "png": "за выбросы ПНГ",
                  "water": "за сбросы", "waste": "за размещение отходов производства",
                  "tko": "за размещение ТКО"}
        for i, k in enumerate(ed.five, start=1):
            rows.append((f"19{i}", f"  {adv_ru[k]}", "", fmt_money(adv_kind[k])))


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
            if code == "186":
                ws[f"C{r}"].data_type = "s"
            xlsx.cell(ws, f"D{r}", d_val if d_val is not None else "", bold=bold)
            r += 1
        xlsx.cell(ws, f"A{r+1}", f"Коды строк — по тексту Приложения 2 ({ed.npa}). "
                  "Разделы 2–3 (ПНГ) — по признаку выброса при сжигании попутного "
                  "нефтяного газа на факельных установках; строка 025/120 — ТКО "
                  "(ФККО «7 3…»).", border=False, italic=True, size=9, align="left")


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
        ob = self._first_object()
        decl = self._decl_extra()
        lines = [ln for ln in self.calc.lines if ln.section == "Р1"]

        ws = wb.create_sheet("Раздел 1 (выбросы)")
        xlsx.merge(ws, "A1:R1", "Раздел 1. Расчёт суммы платы за выбросы "
                   "загрязняющих веществ в атмосферный воздух стационарными "
                   "источниками", bold=True, border=False)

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


        xlsx.widths(ws, dict(zip(
            "ABCDEFGHIJKLMNOPQR",
            [6, 26, 11, 11, 11, 11, 11, 11, 11, 7, 7, 8, 7, 7, 13, 13, 13, 14])))
        xlsx.header_row(ws, r, headers)
        r += 1
        xlsx.header_row(ws, r, [str(i) for i in range(1, 19)])
        r += 1
        per, order = self._group_by_substance(lines, self._rows_by() == "group")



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
        shown: dict = {}
        notes: list = []
        for key in order:
            n += 1
            d = per[key]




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
        xlsx.merge(ws, f"A{r}:N{r}", "Всего по всем стационарным источникам "
                   "по тем загрязняющим веществам, по которым осуществляется "
                   "корректировка размера платы", align="left")
        for i, col in enumerate(("O", "P", "Q", "R"), 15):
            xlsx.cell(ws, f"{col}{r}", fmt_money(tot[i]) if self._settlement.rows["air"].deduction else "")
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
        first_name: dict = {}
        for ln in lines:
            name = _line_name(ln)
            if by_group:
                key = (ln.code, name, ln.k_extra, ln.rate, ln.k_ind)
            else:
                key = (ln.code, first_name.setdefault(ln.code, name) if ln.code else name)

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
        ob = self._first_object()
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
        shown: dict = {}
        notes: list = []
        for key in order:
            n += 1
            d = per[key]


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
        xlsx.merge(ws, f"A{r}:{mid}{r}", "Всего по всем выпускам по тем "
                   "загрязняющим веществам, по которым осуществляется "
                   "корректировка размера платы", align="left")
        for col, value in zip(sum_cols, tot):
            xlsx.cell(ws, f"{col}{r}", fmt_money(value) if self._settlement.rows["water"].deduction else "")
        r += 1
        xlsx.merge(ws, f"A{r}:{last}{r}", "в том числе:", align="left")


        r = self._print_notes(ws, r + 1, last, notes=notes) - 1
        self._sign_block(ws, r + 2, last)
        return self._sheet_printed(tot[3], shown)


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
        target: dict = {}
        first_of_code: dict = {}
        for key in order:
            d = per[key]
            code = str(d["code"])
            if d["k_st"] is not None and d["rate"] is not None:
                target.setdefault((code, D(d["k_st"]), D(d["rate"])), key)
            first_of_code.setdefault(code, key)
        out: dict = {}
        own: set = set()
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
                     head_rows=None, corrected_kind=None):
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
            corrected = corrected_kind and self._settlement.rows[corrected_kind].deduction
            xlsx.merge(ws, f"A{r}:{mid}{r}", "Всего по тем классам опасности "
                       "отходов, по которым осуществляется корректировка размера "
                       "платы", align="left")
            for col_idx, value in zip(sum_cols, totals):
                xlsx.cell(ws, f"{_col(col_idx)}{r}", fmt_money(value) if corrected else "")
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
        limits = self._decl_extra().get("waste_limits") or {}
        lim = limits.get(code, limits.get(allocation.norm_fkko(code)))
        return "" if lim in (None, "") else str(lim)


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
        shown: dict = {}
        lim_shown: set = set()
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
            self._oro_rows(), rows, [25, 26, 27], tot, with_classes=True, corrected_kind="waste")
        return self._sheet_printed(tot[-1], shown)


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
        shown: dict = {}
        lim_shown: set = set()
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

        extra.insert(5, ("Лицензия на деятельность по размещению отходов "
                         "I - IV классов опасности: №",
                         str(decl.get("waste_license") or "")))
        self._waste_sheet(
            wb, "Раздел 6 (ТКО)", "Раздел 6. Расчёт суммы платы за размещение "
            "твердых коммунальных отходов", headers, widths, extra, rows,
            [18, 19, 20, 21], tot, with_classes=True, corrected_kind="tko")
        return self._sheet_printed(tot[-1], shown)


    def _sheet_section7(self, wb):
        """Раздел 7: 5 — признано отходами; 11 = 5×6×7×9×10 (≤ 11 мес, через
        Ксл), 12 = 5×6×8×9×10 (> 11 мес, через Кпб), 13 = 11 + 12.
        Срок берётся из дат в calc, коэффициенты — из строк расчёта."""
        per, order = self._waste_rows("Р7")
        flows = self._waste_flows("Р7", per, order)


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
        shown: dict = {}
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
        shown: dict = {}
        lim_shown: set = set()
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
        shown: dict = {}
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
        shown: dict = {}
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

        for ln, code in zip(rows, self._shown_codes(rows)):
            xlsx.data_row(ws, r, [
                ln.section, code, _line_name(ln), _BAND_RU.get(ln.band, ln.band),
                float(ln.mass), float(ln.rate), float(ln.k_ind),
                float(ln.k_band), float(ln.k_extra), fmt_money(ln.amount)])
            r += 1

        total = sum((ln.amount for ln in rows), start=type(rows[0].amount)(0)) if rows else 0
        tcell = ws.cell(row=r, column=9, value="ИТОГО:")
        tcell.font = xlsx.BOLD
        v = ws.cell(row=r, column=10, value=fmt_money(total))
        v.font = xlsx.BOLD
        self._print_notes(ws, r + 1, "J", rows)
