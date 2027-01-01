"""ЭКО.DOC."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from lxml import etree
from openpyxl.utils import get_column_letter

from ecodoc.core.models import Issue
from ecodoc.core.money import D
from ecodoc.core.num import doc as _num_doc
from ecodoc.core.registry import register
from ecodoc.render import xlsx
from ecodoc.render.xmlutil import el, write_tree
from ecodoc.reports.base import Report
from . import values

NPA_SHORT = ("Приказ Росстата от 02.10.2024 № 445 (в ред. приказа от "
             "06.08.2026 № 473)")



DRAFT_PREFIX = "ЧЕРНОВИК_"


NOT_REQUIRED_PREFIX = "НЕ_ТРЕБУЕТСЯ_"

WATER_TAB = "вкладка СБРОСЫ"

_FLAG_YES = {"true", "да", "есть", "yes", "имеется", "предусмотрена", "предусмотрено"}
_FLAG_NO = {"false", "нет", "no", "отсутствует", "не предусмотрена", "не предусмотрено"}


def _vol(v):
    """Объём (Decimal) из числа или строки-числа («12,5»); None — пусто или
    не число: признак true/false (bool — признак, а не 1/0), «да», текст."""
    return values.rounded(values.number(v))


def _flag(v):
    """Признак системы: True (есть) / False (нет) / None — не признак.

    Сознательно не общее правило core/num.flag (ЗП-10, М9-5): у признака
    системы 2-ТП (водхоз) свои слова — «есть», «имеется», «предусмотрена» /
    «отсутствует», «не предусмотрена», а «1» / «0» в той же графе — объём
    (тыс. м³, _src_vol), а не «да / нет»; сведение к num.flag превратило бы
    объём 1 в признак."""
    if isinstance(v, bool):
        return v
    s = str(v if v is not None else "").strip().lower().replace("ё", "е")
    if s in _FLAG_YES:
        return True
    if s in _FLAG_NO:
        return False
    return None


def _src_vol(rec: dict, key: str):
    """Графа 29/30 источника: «<key>_volume», иначе «<key>», только если это
    число; признак (true / «да») или пусто — "" (графа пустая, не 1,0)."""
    value = rec.get(key + "_volume")
    n = _vol(rec.get(key) if value in (None, "") else value)
    return n if n is not None else ""


_MONTH_NAMES = ("январь", "февраль", "март", "апрель", "май", "июнь",
                "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь")


S1_USE_PAIRS = 5
S1_TRANSFER_PAIRS = 3
S2_ZV_PAIRS_MAX = 24

TREATMENT_CODES = {"5": "Биологическая очистка", "6": "Физико-химическая "
                   "очистка", "7": "Механическая очистка"}

QUALITY_CODES = {"ПО", "ПК", "ПД", "ТН", "ТД", "ТР", "ТП", "МР", "СК", "СД",
                 "СТ", "МН", "ТМ", "РВ", "КД", "РС", "КР", "ШР", "БЛ", "ЛВ"}

ZV_IN_TONNES = {"132": "БПК полн.", "113": "взвешенные вещества",
                "80": "нефтепродукты (нефть, углеводороды нефти)",
                "40": "сульфат-ион", "83": "сухой остаток (минерализация)",
                "52": "хлорид-ион", "90": "фосфат-ион", "2": "азот общий",
                "3": "аммоний-ион"}


def _build_s1_cols() -> list[tuple[int, str]]:
    """49 граф Раздела 1 дословно по бланку приложения к приказу № 445."""
    cols = [
        (1, "Тип разрешительного документа (Д, Л, Р)"),
        (2, "Номер документа"),
        (3, "Дата документа"),
        (4, "Код типа источника (Прил. 1)"),
        (5, "Код водного объекта"),
        (6, "Расстояние от устья, км"),
        (7, "Код поставщика по ГУИВ"),
        (8, "Код категории качества воды (Прил. 2)"),
        (9, "Код территории по ОКАТО"),
        (10, "Код ВХУ"),
        (11, "Допустимый объём забора воды, тыс м³"),
        (12, "Забрано или получено — всего за год, тыс м³"),
    ]
    cols += [(13 + i, _MONTH_NAMES[i]) for i in range(12)]
    cols += [
        (25, "Учтено средствами измерений, тыс м³"),
        (26, "Потери при транспортировке, тыс м³"),
        (27, "Использовано: коды территорий — по ОКАТО"),
        (28, "Использовано: коды территорий — ВХУ"),
        (29, "Расходы в системах водоснабжения, тыс м³ — оборотного"),
        (30, "Расходы в системах водоснабжения, тыс м³ — повторного"),
        (31, "Использовано — всего за год, тыс м³"),
    ]






    for i in range(S1_USE_PAIRS):
        cols += [(32 + 2 * i, "Использовано за год по кодам видов "
                              "использования, тыс м³ — код"),
                 (33 + 2 * i, "Использовано за год по кодам видов "
                              "использования, тыс м³ — объём")]
    for i in range(S1_TRANSFER_PAIRS):
        cols += [(42 + 2 * i, "Передано без использования, по кодам "
                              "категорий воды, тыс м³ — код"),
                 (43 + 2 * i, "Передано без использования, по кодам "
                              "категорий воды, тыс м³ — объём")]
    cols += [(48, "Передано после использования, тыс м³ — код"),
             (49, "Передано после использования, тыс м³ — объём")]
    return cols


_S1_COLS = _build_s1_cols()



_S2_COLS = [
    (1, "Решение (Р)/Лицензия (Л) — тип (Р, Л)"),
    (2, "Решение (Р)/Лицензия (Л) — номер"),
    (3, "Решение (Р)/Лицензия (Л) — дата"),
    (4, "Приёмник отведённых вод — код типа приёмника (Прил. 1)"),
    (5, "Приёмник отведённых вод — код водного объекта"),
    (6, "Приёмник отведённых вод — расстояние от устья, км"),
    (7, "Коды — категории качества воды (Прил. 2)"),
    (8, "Коды — по ОКАТО"),
    (9, "Коды — ВХУ"),
    (10, "Допустимый объём водоотведения, тыс м³"),
    (11, "Отведено воды, всего за год, тыс м³"),
    (12, "Учтено средствами измерений, тыс м³"),
    (13, "Отведено в водные объекты, тыс м³ — загрязнённых — без очистки"),
    (14, "Отведено в водные объекты, тыс м³ — загрязнённых — недостаточно "
         "очищенных"),
    (15, "Отведено в водные объекты, тыс м³ — нормативно чистых "
         "(без очистки)"),
    (16, "Отведено в водные объекты, тыс м³ — нормативно-очищенных — код "
         "очистного сооружения (Прил. 4)"),
    (17, "Отведено в водные объекты, тыс м³ — нормативно-очищенных — объём"),
    (18, "Мощность очистных сооружений, тыс м³"),
] + [(19 + i, f"Отведено за месяц, тыс м³ — {_MONTH_NAMES[i]}")
     for i in range(12)]


def _numv(v, places: int = 2):
    """Число для печати или пустая графа: данных нет — ничего не выдумываем.

    Точность по указаниям к форме: объёмы — тыс м³ до второго знака
    (п. 2.1, 3.1), расстояние — до 0,1 км (п. 2.3.3, 3.3), массы ЗВ — до
    трёх знаков (примечание к бланку). Округление — в момент печати, данные
    в базе не трогаем.
    """
    if v in (None, ""):
        return ""
    return float(values.rounded(D(v), places))


def _months_row(rec) -> list:
    """12 помесячных значений; недостающие — пустые графы."""
    ms = list(rec.get("months") or [])
    return [_numv(ms[i]) if i < len(ms) else "" for i in range(12)]


def _pairs_row(items, n, places: int = 2) -> list:
    """Пары «код + объём/масса» фиксированной ширины (пустые добиваются)."""
    out: list = []
    for i in range(n):
        if i < len(items):
            it = items[i]
            out += [str(it.get("code", "")),
                    _numv(it.get("volume", it.get("mass")), places)]
        else:
            out += ["", ""]
    return out


def _opt(parent, tag, val):
    """Необязательный текстовый элемент XML — только если значение задано."""
    if val not in (None, ""):
        el(parent, tag, val)


def _optn(parent, tag, val):
    """Необязательный числовой элемент XML — только если значение задано."""
    if val not in (None, ""):
        el(parent, tag, float(D(val)))


def _xml_months(parent, rec):
    """Помесячная разбивка (гр.13-24 / 19-30 бланка): <Месяцы><М н="1">…»."""
    ms = rec.get("months") or []
    if not ms:
        return
    box = el(parent, "Месяцы")
    for i, v in enumerate(ms[:12], 1):
        if v is not None:
            el(box, "М", v, н=str(i))


def _xml_doc(parent, rec):
    """Разрешительный документ (гр.1-3): договор/лицензия/решение."""
    if any(rec.get(k) for k in ("doc_type", "doc_no", "doc_date")):
        el(parent, "Документ", тип=rec.get("doc_type", ""),
           номер=rec.get("doc_no", ""), дата=rec.get("doc_date", ""))


@register
class TP2Water(Report):
    code = "2tp-water"
    title = "2-ТП (водхоз)"

    def _water(self) -> dict:
        w = self.ctx.extra.get("water", {}) or {}
        return values.prepare(w if isinstance(w, dict) else {}, self.ctx.period.year)[0]

    def calculation_rows(self):
        w = self.ctx.extra.get("water") or {}
        return values.prepare(w if isinstance(w, dict) else {}, self.ctx.period.year)[1]

    def _edition(self):
        return values.edition(self.ctx.period.year)

    def _recycled(self):
        """(объём Decimal | None, состояние) оборотной воды для «Сводки» и
        <ОборотнаяВода>: «volume» — объём известен (recycled_volume; в старых
        базах — recycled, если это число); «none» — системы нет (признак
        false) или записи о ней нет → 0; «unknown» — система по проекту
        есть (признак true / «да»), объёма нет → пусто и черновик; «bad» —
        значение не число и не признак → пусто, предупреждение, черновик."""
        w = self._water()
        rv = w.get("recycled_volume")
        if rv not in (None, ""):
            n = _vol(rv)
            return (n, "volume") if n is not None else (None, "bad")
        old = w.get("recycled")
        if old in (None, ""):
            return D(0), "none"
        n = _vol(old)
        if n is not None:
            return n, "volume"
        f = _flag(old)
        if f is False:
            return D(0), "none"
        return None, ("unknown" if f else "bad")

    def _summary_value(self, key: str):
        """Сводный показатель reused / used_own: нет записи (или false) — 0,
        как раньше; число — число; иначе None (не исключение — предупреждение
        validate, графа пустая)."""
        v = self._water().get(key)
        if v in (None, "") or v is False:
            return D(0)
        return _vol(v)

    def _recycled_gaps(self) -> list[str]:
        """Пробелы оборотной воды, из-за которых форма — только ЧЕРНОВИК_."""
        out = []
        w = self._water()
        _n, st = self._recycled()
        if st == "unknown":
            out.append("оборотная система по проекту есть, объём оборотной воды не "
                       f"указан ({WATER_TAB})")
        elif st == "bad":
            raw = w.get("recycled_volume")
            if raw in (None, ""):
                raw = w.get("recycled")
            out.append(f"объём оборотной воды «{raw}» — не число; укажите объём, "
                       f"тыс. м³ ({WATER_TAB})")
        for s in w.get("intake", []) or []:
            if not isinstance(s, dict):
                continue
            if _src_vol(s, "recycled") == "" and _flag(s.get("recycled")) is True:
                out.append(f"источник «{s.get('name', '')}»: оборотная система есть, "
                           f"объём (гр. 29) не указан ({WATER_TAB})")
        return out

    def draft_reasons(self) -> list[str]:
        """Нет исходных величин или контрольные соотношения не выполняются."""
        reasons = [f"{r['title']} — {r['note']}" for r in self.calculation_rows() if r["note"]]
        if self._edition().startswith("Проверьте"):
            reasons.append(self._edition())
        for key, text in (("reused", "повторное использование"), ("used_own", "собственные нужды")):
            if self._summary_value(key) is None:
                reasons.append("Сводка — проверьте объём на " + text)
        return self._recycled_gaps() + reasons

    def _out_path(self, out_path: Path) -> Path:
        """Путь файла (xlsx и xml): при draft_reasons — с префиксом ЧЕРНОВИК_
        (как у 2-ТП (воздух)); уже стоящие префиксы не задваиваются,
        НЕ_ТРЕБУЕТСЯ_ остаётся первым. Вызывающий (окно, пакет к подаче,
        CLI) берёт возвращённый путь."""
        out_path = self._ensure_dir(out_path)
        name = out_path.name
        marked = name.startswith(NOT_REQUIRED_PREFIX)
        core = name[len(NOT_REQUIRED_PREFIX):] if marked else name
        if self.draft_reasons() and not core.startswith(DRAFT_PREFIX):
            core = DRAFT_PREFIX + core
        return out_path.with_name((NOT_REQUIRED_PREFIX if marked else "") + core)

    def validate(self) -> list[Issue]:
        issues: list[Issue] = []
        o = self.ctx.organization
        if not o.inn:
            issues.append(Issue("error", "ИНН", "не указан ИНН"))
        if not o.okpo:
            issues.append(Issue("warning", "ОКПО", "для 2-ТП обязателен код ОКПО"))
        if not self.ctx.period.year:
            issues.append(Issue("error", "период", "не указан отчётный год"))



        from ecodoc.core import approver
        fio_gap = approver.head_fio(self.ctx, "в форме", o.director_name, card=True)[1]
        if fio_gap:
            issues.append(Issue("warning", "руководитель", fio_gap))
        w = self._water()

        if not any(rec.get("volume") is not None or any(v is not None for v in rec.get("months", []))
                   for part in ("intake", "discharge") for rec in w.get(part, [])):

            issues.append(Issue("error", "водоучёт",
                                "нет данных водозабора/водоотведения — заполните таблицы "
                                "«Забор воды, тыс. м³/год» и «Водоотведение, тыс. м³/год» "
                                "(вкладка ОБЪЕКТ → Сбросы). Сверьте числовые объёмы с журналом "
                                f"за {self.ctx.period.year} год. Сведения о наличии оборотной "
                                "системы сами по себе не подтверждают расход"))
        for part in ("intake", "discharge"):
            for rec in w.get(part, []):
                q = str(rec.get("quality", "") or "")


                if q and q.upper() not in QUALITY_CODES:
                    issues.append(Issue(
                        "warning", "качество",
                        f"{part}: категория качества «{q}» — не код Прил. 2 "
                        f"к форме № 445 ({', '.join(sorted(QUALITY_CODES))})"))
        for d in w.get("discharge", []):
            tc = str(d.get("treatment_code", "") or "")


            if tc and tc not in TREATMENT_CODES:
                issues.append(Issue(
                    "warning", "очистка",
                    f"код очистного сооружения «{tc}» — не из Прил. 4 к "
                    f"форме № 445 (5 — биологическая, 6 — физико-химическая, "
                    f"7 — механическая)"))
            if len(d.get("pollutants", []) or []) > S2_ZV_PAIRS_MAX:
                issues.append(Issue(
                    "warning", "ЗВ", f"выпуск «{d.get('receiver', '')}»: "
                    f"в бланке место только для {S2_ZV_PAIRS_MAX} веществ "
                    "(гр.31-78), лишние не печатаются"))
        for s_ in w.get("intake", []):
            uses = s_.get("uses", []) or []
            if len(uses) > S1_USE_PAIRS:
                issues.append(Issue(
                    "warning", "использование",
                    f"источник «{s_.get('name', '')}»: видов использования "
                    f"{len(uses)}, а в бланке {S1_USE_PAIRS} пар (гр.32-41)"))
            if len(s_.get("transfers", []) or []) > S1_TRANSFER_PAIRS:
                issues.append(Issue(
                    "warning", "передача",
                    f"источник «{s_.get('name', '')}»: передач без "
                    f"использования больше {S1_TRANSFER_PAIRS} (гр.42-47)"))
        if w.get("discharge"):


            issues.append(Issue(
                "warning", "приложения",
                "к Разделу 2 прилагаются результаты расчёта нормативов "
                "допустимого сброса (п. 3.1 указаний к форме № 445)"))
        for row in self.calculation_rows():
            if row["note"]:
                issues.append(Issue("warning", row["field"], f"{row['title']} — {row['note']}"))
        if self._edition().startswith("Проверьте"):
            issues.append(Issue("warning", "период", self._edition()))

        for g in self._recycled_gaps():
            issues.append(Issue(
                "warning", "оборотная вода",
                f"{g} — графа «Оборотная вода» пустая, форма выпускается только "
                f"как {DRAFT_PREFIX}"))
        for key, label in (("reused", "повторно-последовательное водоснабжение"),
                           ("used_own", "использовано на собственные нужды")):
            if self._summary_value(key) is None:
                issues.append(Issue(
                    "warning", "водоучёт",
                    f"{label}: значение «{w.get(key)}» — не число, тыс. м³; в форме "
                    f"графа пустая ({WATER_TAB})"))
        return issues


    def render_xml(self, out_path: Path) -> Path:
        out_path = self._out_path(out_path)
        o = self.ctx.organization
        w = self._water()


        root = etree.Element("Форма2ТПВодхоз", version="0.4", ОКУД="0609060",
                             НПА=self._edition())
        org = el(root, "Респондент")
        el(org, "Наименование", o.name)
        el(org, "ИНН", o.inn)
        el(org, "ОКПО", o.okpo)
        el(org, "ОКТМО", o.oktmo)
        _opt(org, "ОКАТО", w.get("okato"))
        _opt(org, "ГУИВ", w.get("guiv"))
        el(org, "Адрес", o.address)
        el(org, "Адресат", "территориальное Бассейновое водное управление "
                           "(Модуль респондента ИАС «2-ТП (водхоз)» / ГИС ЦП «Вода»)")
        el(root, "ОтчётныйГод", self.ctx.period.year)

        intk = el(root, "ЗаборВоды")
        for s in w.get("intake", []):
            x = el(intk, "Источник")
            el(x, "Наименование", s.get("name", ""))
            el(x, "Тип", s.get("type", ""))
            _xml_doc(x, s)
            _opt(x, "КодТипаИсточника", s.get("source_code"))
            _opt(x, "КодВодногоОбъекта", s.get("water_body_code"))
            _optn(x, "РасстояниеОтУстья", s.get("distance_km"))
            _opt(x, "ПоставщикГУИВ", s.get("supplier_guiv"))
            _opt(x, "КатегорияКачества", s.get("quality"))
            _opt(x, "ОКАТО", s.get("okato"))
            _opt(x, "ВХУ", s.get("vhu"))
            _optn(x, "ДопустимыйОбъём", s.get("limit"))
            _optn(x, "Объём", s.get("volume"))
            _xml_months(x, s)
            _optn(x, "УчтеноПриборами", s.get("measured"))
            _optn(x, "Потери", s.get("losses"))
            _opt(x, "ОКАТОИспользования", s.get("use_okato"))
            _opt(x, "ВХУИспользования", s.get("use_vhu"))
            _optn(x, "Оборотная", _src_vol(s, "recycled"))
            _optn(x, "Повторная", _src_vol(s, "reused"))
            _optn(x, "ИспользованоВсего", s.get("used_total"))
            for u in s.get("uses", []):
                el(x, "ВидИспользования", u.get("volume"),
                   код=str(u.get("code", "")))
            for t in s.get("transfers", []):
                el(x, "ПереданоБезИспользования",
                   t.get("volume"), код=str(t.get("code", "")))
            tau = s.get("transfer_after_use") or {}
            if tau.get("code") or tau.get("volume") not in (None, ""):
                el(x, "ПереданоПослеИспользования",
                   tau.get("volume"),
                   код=str(tau.get("code", "")))
        disc = el(root, "Водоотведение")
        for d in w.get("discharge", []):
            x = el(disc, "Выпуск")
            el(x, "Приёмник", d.get("receiver", ""))
            el(x, "Качество", d.get("quality", ""))
            _optn(x, "Объём", d.get("volume"))
            _xml_doc(x, d)
            _opt(x, "КодТипаПриёмника", d.get("receiver_code"))
            _opt(x, "КодВодногоОбъекта", d.get("water_body_code"))
            _optn(x, "РасстояниеОтУстья", d.get("distance_km"))
            _opt(x, "ОКАТО", d.get("okato"))
            _opt(x, "ВХУ", d.get("vhu"))
            _optn(x, "ДопустимыйОбъём", d.get("limit"))
            _optn(x, "УчтеноПриборами", d.get("measured"))


            if any(d.get(k) not in (None, "") for k in
                   ("polluted_no_treat", "insufficiently_treated",
                    "normatively_clean", "treatment_code",
                    "normatively_treated", "treatment_capacity")):
                cat = el(x, "ОтведеноПоКатегориям")
                _optn(cat, "БезОчистки", d.get("polluted_no_treat"))
                _optn(cat, "НедостаточноОчищенные",
                      d.get("insufficiently_treated"))
                _optn(cat, "НормативноЧистые", d.get("normatively_clean"))
                if d.get("normatively_treated") not in (None, "") or \
                        d.get("treatment_code") not in (None, ""):
                    el(cat, "НормативноОчищенные",
                       d.get("normatively_treated"),
                       код=str(d.get("treatment_code", "")))
                _optn(cat, "МощностьОчистных", d.get("treatment_capacity"))
            _xml_months(x, d)

            for zv in d.get("pollutants", [])[:S2_ZV_PAIRS_MAX]:
                z = el(x, "ЗВ", код=str(zv.get("code", "")),
                       ед=values.unit(zv.get("code")) or None)
                el(z, "Наименование", zv.get("name", ""))
                _optn(z, "Масса", zv.get("mass"))



        rec, _st = self._recycled()
        if rec is not None:
            el(root, "ОборотнаяВода", float(rec))
        for tag, key in (("ПовторноПоследовательная", "reused"),
                         ("ИспользованоНаСобственныеНужды", "used_own")):
            v = self._summary_value(key)
            if v is not None:
                el(root, tag, float(v))
        write_tree(root, out_path)
        return out_path


    def render_print(self, out_path: Path) -> Path:
        out_path = self._out_path(out_path)
        w = self._water()
        wb = xlsx.new_workbook()
        self._title_page(wb, w)
        self._section1(wb, w)
        self._section2(wb, w)
        self._summary(wb, w)
        from ecodoc.reports._print_layout import prepare
        prepare(wb, self.code)
        return xlsx.save(wb, out_path)

    def _title_page(self, wb, w):
        """Адресная часть бланка № 445: без неё форму нельзя распечатать
        и подписать. Кодовая часть гр.1-6 — по принятому отчёту:
        ОКУД / ОКПО / ИНН / ОКВЭД2 / ОКАТО / ГУИВ (не ОКТМО и не ОГРН)."""
        ws = wb.create_sheet("Титульный лист")
        o = self.ctx.organization
        year = self.ctx.period.year or ""
        xlsx.widths(ws, {"A": 22, "B": 24, "C": 18, "D": 18, "E": 18, "F": 20})
        xlsx.merge(ws, "A1:F1", "ФЕДЕРАЛЬНОЕ СТАТИСТИЧЕСКОЕ НАБЛЮДЕНИЕ",
                   bold=True, border=False)
        xlsx.merge(ws, "A3:F3", "СВЕДЕНИЯ ОБ ИСПОЛЬЗОВАНИИ ВОДЫ",
                   bold=True, border=False)
        xlsx.merge(ws, "A4:F4", f"за {year} г.", bold=True, border=False)
        xlsx.merge(ws, "E5:F5", "Форма № 2-ТП (водхоз), годовая",
                   border=False, italic=True, align="right")
        xlsx.merge(ws, "A5:D6",
                   "Предоставляют: юридические лица и индивидуальные "
                   "предприниматели, осуществляющие пользование водными "
                   "объектами, — территориальному органу Росводресурсов "
                   "в субъекте Российской Федерации  ·  Срок: с первого "
                   "рабочего дня по 22 января после отчётного периода  ·  "
                   "Годовая  ·  " + self._edition(), border=False, align="left")
        xlsx.cell(ws, "A8", "Наименование отчитывающейся организации",
                  border=False, align="left")
        xlsx.merge(ws, "A9:F9", o.name, border=False, align="left")
        xlsx.cell(ws, "A11", "Почтовый адрес", border=False, align="left")
        xlsx.merge(ws, "A12:F12", o.address, border=False, align="left")

        head = ["Код формы по ОКУД",
                "Код отчитывающейся организации (индивидуального "
                "предпринимателя) по ОКПО (для обособленного подразделения "
                "и головного подразделения юридического лица — "
                "идентификационный номер)",
                "ИНН", "Код основного (наиболее водоёмкого) вида "
                "деятельности по ОКВЭД2",
                "Код по ОКАТО (восьмизначный, до третьего уровня)",
                "Код по государственному учёту использования вод (ГУИВ)"]
        okved1 = next((c.strip() for c in (o.okved or "").replace(";", ",").split(",")
                       if c.strip()), "")


        vals = ["0609060", o.okpo, o.inn, okved1,
                w.get("okato", ""), w.get("guiv", "")]
        for i, (h, v) in enumerate(zip(head, vals)):
            col = chr(65 + i)
            xlsx.cell(ws, f"{col}15", h, bold=True, fill=True, size=9)
            xlsx.cell(ws, f"{col}16", i + 1, italic=True, size=9)
            xlsx.cell(ws, f"{col}17", v or "")


        xlsx.merge(ws, "A26:F26", "Бланк №  1        Всего бланков  1        "
                   "Годовая", border=False, align="left")
        xlsx.heights(ws, {3: 30, 15: 90})




    _S1_BLOCKS = [((1, 6), "Код по ОКЕИ: километр - 008"),
                  ((7, 19), "Код по ОКЕИ: тысяча кубических метров - 114"),
                  ((20, 31), ""), ((32, 49), "")]

    _S2_BLOCKS = [((1, 6), "Код по ОКЕИ: километр - 008"),
                  ((7, 18), "Код по ОКЕИ: тысяча кубических метров - 114"),
                  ((19, 30), "")]
    PREPRINTED_ROWS = 5

    def _signature(self, ws, row):
        """Стр. 4 формы № 445. Каждое поле над собственной подписью."""
        from ecodoc.core.org_guard import head_title_for
        o = self.ctx.organization
        xlsx.merge(ws, f"A{row}:F{row}",
                   "Должностное лицо, ответственное за предоставление первичных "
                   "статистических данных (лицо, уполномоченное предоставлять "
                   "первичные статистические данные от имени юридического лица "
                   "или от имени физического лица, занимающегося предпринимательской "
                   "деятельностью без образования юридического лица)",
                   border=False, size=9, align="left")


        for left, right, value, label, contact, caption in (
            ("G", "I", head_title_for(self.ctx), "(должность)", o.phone or "",
             "(номер контактного телефона)"),
            ("J", "M", o.head_fio, "(Ф.И.О.)", "E-mail: " + (o.email or ""), ""),
            ("N", "Q", "", "(подпись)", "«____» __________ 20___ год",
             "(дата составления документа)"),
        ):
            for offset, text in enumerate((value, label, contact, caption), 1):
                line = row + offset
                xlsx.merge(ws, f"{left}{line}:{right}{line}",
                           (text or "____________________") if offset == 1 else text,
                           border=False, size=9 if offset % 2 == 0 else 11)
        xlsx.heights(ws, {row + 1: 27, row + 3: 24})

    def _blank_sheet(self, wb, name, title, mark, cols, blocks, first_row_no,
                     rows, tail_lines=()):
        """Лист «как на печати»: блоки граф бланка один под другим, в каждом —
        подпись ОКЕИ, шапка, строка номеров граф, предпечатанные строки
        (11-15 / 21-25: в сданном отчёте пустые строки тоже напечатаны), внизу
        «Бланк № 1 / Всего бланков 1». Значения те же, что на машинном листе."""
        ws = wb.create_sheet(name)
        by_num = {num: lbl for num, lbl in cols}
        vals_by_row = {}
        for n, (_lead, vals) in enumerate(rows):
            vals_by_row[n] = {num: v for (num, _l), v in zip(cols, vals)}
        nrows = max(len(rows), self.PREPRINTED_ROWS)
        xlsx.cell(ws, "A1", mark, bold=True, border=True, size=10)
        xlsx.merge(ws, "B1:L1", title, bold=True, border=False, align="left")
        r = 3
        width = 0

        continuation = None
        for (a, b), okei in blocks:
            if mark == "Т2" and a == 31:
                continuation = r + 1
            nums = [n for n in range(a, b + 1) if n in by_num]
            if not nums:
                continue
            width = max(width, len(nums) + 1)
            last = get_column_letter(1 + len(nums))
            if okei:
                xlsx.merge(ws, f"A{r}:{last}{r}", okei, border=False,
                           italic=True, align="right", size=9)
            r += 1
            xlsx.cell(ws, f"A{r}", "N строки", bold=True, fill=True, size=8)
            xlsx.cell(ws, f"A{r + 1}", "А", italic=True, size=8)
            for i, num in enumerate(nums):
                c = get_column_letter(2 + i)
                xlsx.cell(ws, f"{c}{r}", by_num[num], bold=True, fill=True, size=8)
                xlsx.cell(ws, f"{c}{r + 1}", num, italic=True, size=8)
            xlsx.heights(ws, {r: 64})
            r += 2
            for n in range(nrows):
                xlsx.cell(ws, f"A{r}", first_row_no + n)
                data = vals_by_row.get(n, {})
                for i, num in enumerate(nums):
                    v = data.get(num)
                    xlsx.cell(ws, f"{get_column_letter(2 + i)}{r}",
                              v if v not in (None, "") else None)
                r += 1
            r += 1
        for line in tail_lines:
            xlsx.merge(ws, f"A{r}:P{r}", line, border=False, italic=True,
                       align="left")
            r += 1
        if continuation:
            self._signature(ws, r + 1)
            r += 6
            ws.print_area = [f"A1:M{continuation - 2}", f"A{continuation}:Q{r + 1}"]
        xlsx.merge(ws, f"A{r + 1}:H{r + 1}", "Бланк №  1        Всего бланков  1",
                   border=False, align="right")
        xlsx.widths(ws, {"A": 9, **{get_column_letter(2 + i): 11
                                   for i in range(max(width, 1))}})
        return ws

    def _numbered_sheet(self, wb, name, title, cols, first_row_no, rows):
        """Лист с пронумерованными графами бланка: строка подписей + строка
        номеров (как на официальной форме). Колонка A — графа «А» бланка
        «N строки» (Раздел 1 — 11, 12, …; Раздел 2 — 21, 22, …), справочное
        имя объекта печатается ПОСЛЕ последней графы (в бланке его нет).
        Итоговой строки в бланке нет — итоги на служебном листе «Сводка»."""
        ws = wb.create_sheet(name)
        last = get_column_letter(2 + len(cols))
        xlsx.merge(ws, f"A1:{last}1", title, bold=True, border=False,
                   align="left")
        xlsx.merge(ws, f"A2:{last}2", "Объёмы — тыс м³ с точностью до 0,01; "
                   "расстояние — км до 0,1 (п. 2.1, 2.3.3, 3.1, 3.3 указаний)",
                   border=False, italic=True, align="left")
        xlsx.cell(ws, "A3", "N строки", bold=True, fill=True, size=8)
        xlsx.cell(ws, "A4", "А", italic=True, size=8)
        for i, (num, lbl) in enumerate(cols):
            c = get_column_letter(2 + i)
            xlsx.cell(ws, f"{c}3", lbl, bold=True, fill=True, size=8)
            xlsx.cell(ws, f"{c}4", num, italic=True, size=8)
        xlsx.cell(ws, f"{last}3", "Объект (справочно, не графа бланка)",
                  bold=True, fill=True, size=8)
        r = 5
        for n, (lead, vals) in enumerate(rows):
            xlsx.cell(ws, f"A{r}", first_row_no + n)
            for i, v in enumerate(vals):
                xlsx.cell(ws, f"{get_column_letter(2 + i)}{r}", v)
            xlsx.cell(ws, f"{last}{r}", lead, align="left")
            r += 1
        xlsx.widths(ws, {"A": 9, last: 26,
                         **{get_column_letter(2 + i): 9
                            for i in range(len(cols))}})
        xlsx.heights(ws, {3: 96})
        return ws, r

    def _section1(self, wb, w):
        """Раздел 1 — 49 граф (реквизиты документа, коды-классификаторы,
        лимит, год + помесячно, использование по кодам видов, передача)."""
        rows = []
        for s in w.get("intake", []):
            vals = [
                s.get("doc_type", ""), s.get("doc_no", ""),
                s.get("doc_date", ""),
                str(s.get("source_code", "")),
                s.get("water_body_code", ""),
                _numv(s.get("distance_km"), 1),
                s.get("supplier_guiv", ""),
                s.get("quality", ""),
                s.get("okato", ""), s.get("vhu", ""),
                _numv(s.get("limit")),
                _numv(s.get("volume")),
                *_months_row(s),
                _numv(s.get("measured")),
                _numv(s.get("losses")),
                s.get("use_okato", ""), s.get("use_vhu", ""),
                _numv(_src_vol(s, "recycled")),
                _numv(_src_vol(s, "reused")),
                _numv(s.get("used_total")),
                *_pairs_row(s.get("uses", []), S1_USE_PAIRS),
                *_pairs_row(s.get("transfers", []),
                            S1_TRANSFER_PAIRS),
                *_pairs_row([s["transfer_after_use"]]
                            if s.get("transfer_after_use") else [], 1),

            ]
            rows.append((s.get("name", "") or s.get("type", ""), vals))
        title = ("Раздел 1. Забрано из природных источников, получено от "
                 "поставщиков, использовано, передано и потеряно воды")
        self._numbered_sheet(wb, "Раздел 1", title, _S1_COLS, 11, rows)
        self._blank_sheet(wb, "Раздел 1 (бланк)", title, "Т1", _S1_COLS,
                          self._S1_BLOCKS, 11, rows)

    def _section2(self, wb, w):
        """Раздел 2 «Водоотведение» — 30 граф + пары «код ЗВ / масса»
        (гр.31-78); отдельная самодельная таблица ЗВ бланку не соответствует
        и заменена штатными графами."""
        discharge = w.get("discharge", [])
        npairs = min(S2_ZV_PAIRS_MAX,
                     max((len(d.get("pollutants", [])) for d in discharge),
                         default=0))
        cols = list(_S2_COLS)
        for i in range(npairs):
            cols += [(31 + 2 * i, "Содержание ЗВ в отведённых водах — код "
                                  "ЗВ (Прил. 5)"),
                     (32 + 2 * i, "Содержание ЗВ в отведённых водах — масса "
                                  "(т/кг по Прил. 5)")]
        rows = []
        for d in discharge:
            zv = [{"code": p.get("code", ""), "volume": p.get("mass")}
                  for p in d.get("pollutants", [])]
            vals = [
                d.get("doc_type", ""), d.get("doc_no", ""),
                d.get("doc_date", ""),
                str(d.get("receiver_code", "")),
                d.get("water_body_code", ""),
                _numv(d.get("distance_km"), 1),
                d.get("quality", ""),
                d.get("okato", ""), d.get("vhu", ""),
                _numv(d.get("limit")),
                _numv(d.get("volume")),
                _numv(d.get("measured")),
                _numv(d.get("polluted_no_treat")),
                _numv(d.get("insufficiently_treated")),
                _numv(d.get("normatively_clean")),
                str(d.get("treatment_code", "")),
                _numv(d.get("normatively_treated")),
                _numv(d.get("treatment_capacity")),
                *_months_row(d),
                *_pairs_row(zv, npairs, 3),
            ]
            rows.append((d.get("receiver", ""), vals))
        ws, r = self._numbered_sheet(
            wb, "Раздел 2", "Раздел 2. Водоотведение", cols, 21, rows)

        tail = ("<1> БПК полн (132), взвешенные вещества (113), "
                "нефтепродукты (нефть, углеводороды нефти) (80), "
                "сульфат-ион (40), сухой остаток (минерализация) (83), "
                "хлорид-ион (52), фосфат-ион (90), азот общий (2), "
                "аммоний-ион (3) приводятся в тоннах, прочие ЗВ — в "
                "килограммах.",
                "Примечание: значение показателей граф 32, 34, …, 78 "
                "округляется до трёх знаков после запятой.")
        xlsx.merge(ws, f"A{r + 2}:P{r + 2}", tail[0], border=False,
                   italic=True, align="left")
        xlsx.merge(ws, f"A{r + 3}:P{r + 3}", tail[1], border=False,
                   italic=True, align="left")



        blocks = list(self._S2_BLOCKS)
        zv_last = 30 + 2 * max(npairs, 1)
        for a in range(31, zv_last + 1, 16):
            blocks.append(((a, min(a + 15, zv_last)), ""))
        if npairs == 0:
            cols += [(31, "Содержание ЗВ в отведённых водах — код ЗВ (Прил. 5)"),
                     (32, "Содержание ЗВ в отведённых водах — масса (т/кг по Прил. 5)")]
        self._blank_sheet(wb, "Раздел 2 (бланк)", "Раздел 2. Водоотведение",
                          "Т2", cols, blocks, 21, rows, tail_lines=tail)

    def _summary(self, wb, w):
        """Сводка — служебный лист (не бланк): итоги и реквизиты формы."""
        def total(part):
            volumes = [s.get("volume") for s in w.get(part, [])]
            if not volumes or None in volumes:
                return None
            return float(sum(volumes))
        ws = wb.create_sheet("Сводка")
        xlsx.header_row(ws, 1, ["Показатель", "Значение, тыс. м³/год"],
                        widths=[40, 20])
        xlsx.data_row(ws, 2, ["Забрано воды, всего", total("intake")])
        xlsx.data_row(ws, 3, ["Отведено (сброшено), всего", total("discharge")])

        rec, _st = self._recycled()
        reused, own = self._summary_value("reused"), self._summary_value("used_own")
        xlsx.data_row(ws, 4, ["Оборотное водоснабжение",
                              float(rec) if rec is not None else None])
        xlsx.data_row(ws, 5, ["Повторно-последовательное водоснабжение",
                              float(reused) if reused is not None else None])
        xlsx.data_row(ws, 6, ["Использовано на собственные нужды",
                              float(own) if own is not None else None])
        xlsx.data_row(ws, 8, ["Форма / ОКУД", "2-ТП (водхоз) / 0609060"])
        xlsx.data_row(ws, 9, ["Основание", self._edition()])
        xlsx.data_row(ws, 10, ["Адресат", "территориальный орган "
                               "Росводресурсов в субъекте РФ (БВУ; Модуль "
                               "респондента ИАС «2-ТП (водхоз)»)"])
        year = self.ctx.period.year or 0
        xlsx.data_row(ws, 11, [f"Срок (за {year})",
                               f"с 1-го рабочего дня по 22.01.{year + 1}"])
        if "№ 473" in self._edition():
            xlsx.data_row(ws, 12, ["Пояснительная записка",
                                   "при изменении объёмов забора/получения, "
                                   "расходов оборотного/повторного водоснабжения, "
                                   "водоотведения, масс ЗВ более чем на 10 % "
                                   "(п. 1.10 в ред. № 473)"])
        reasons = self.draft_reasons()
        if reasons:
            xlsx.data_row(ws, 14, ["ЧЕРНОВИК — не для подачи", "; ".join(reasons)])
