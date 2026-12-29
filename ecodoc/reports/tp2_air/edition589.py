"""Показатели формы 2-ТП (воздух) с отчётного 2026 года, приказ № 589.

Источник — бланк, пп. 8–19 и контроли на стр. 8, справочный перечень на стр. 8–15.
https://rpn.gov.ru/upload/iblock/23e/orpm04bxlcyle1vxwvu2ap48rnupb14q/Prikaz_Rosstata_ot_02.10.2026_N_589_O.pdf

В этой редакции масса оксидов азота пересчитывается до округления всех граф.
Данные инвентаризации и отчётов другой редакции остаются неизменными.
"""
from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal as D, ROUND_HALF_UP

from ecodoc.core import num, sanitize_sources
from ecodoc.core.models import Issue
from ecodoc.reports.tp2_air.report import _SECT1_ROWS, _SECT1_DETAIL, _izav_count

DRAFT = ("2-ТП (воздух) по приказу Росстата от 02.10.2026 № 589. Рабочая форма для сверки. "
         "До проверки бланка и подтверждения первичного учёта не подавайте файл. "
         "Подача по каждому объекту отдельно в ЛКПП.")
SPECIFIC = frozenset("""
    0008 0010 0101 0110 0123 0128 0133 0134 0143 0146 0150 0155 0156 0163 0164
    0166 0183 0184 0197 0203 0205 0207 0228 0231 0302 0303 0305 0314 0316 0317
    0322 0325 0328 0329 0333 0334 0342 0344 0349 0369 0378 0402 0403 0404 0406
    0408 0409 0410 0415 0501 0502 0524 0526 0602 0612 0616 0620 0621 0627 0703
    0708 0713 0725 0801 0803 0808 0856 0861 0882 0902 0906 1042 1051 1052 1054
    1069 1071 1077 1105 1210 1217 1240 1301 1314 1325 1401 1405 1411 1508 1512
    1519 1530 1544 1551 1555 1580 1715 1728 1730 1819 1854 1868 1905 2001 2031
    2034 2117 2119 2418 2425 2453 2507 2602 2704 2731 2732 2735 2738 2748 2750
    2751 2752 2753 2754 2755 2756 2831 2868 2902 2903 2904 2906 2907 2908 2909
    2910 2911 2912 2914 2915 2916 2917 2922 2926 2930 2931 2934 2936 2937 2953
    2973 2978 2998 3039 3381 3538 3678 3701 3714 3721 3748 3749
""".split())
VOC = frozenset("""
    0402 0403 0404 0408 0409 0415 0501 0502 0524 0526 0602 0612 0616 0620 0621
    0627 0708 0713 0801 0803 0808 0856 0861 0882 0902 0906 1042 1051 1052 1054
    1069 1071 1077 1105 1210 1240 1301 1314 1325 1401 1405 1411 1512 1519 1555
    1715 1728 1730 1819 1905 2001 2031 2034 2117 2418 2425 2704 2732 2738 2748
    2750 2752 2754 2756 3538
""".split())
ROWS1 = {**_SECT1_ROWS, 107: ("0401", "углеводороды (без ЛОС)")}
ROWS3 = {301: "Всего", 302: "в том числе организованных",
         303: "из них оснащенных установками очистки газа (ГОУ)"}
ROWS4 = {
    401: ("0002", "Твердые вещества", 102),
    402: ("0330", "Диоксид серы", 104),
    403: ("0337", "Оксид углерода", 105),
    404: ("0012", "Оксиды азота (в пересчете на NO₂)", 106),
    405: ("0007", "Углеводороды с учетом ЛОС (исключая метан)", None),
}

COLUMNS = {2: "g2", 3: "g7", 4: "g3", 5: "g4", 6: "g5", 7: "g6"}
ZERO = D(0)


def rounded(mass: D) -> D:
    """Пп. 16, 17 и 19. До 0,001 т сохраняем одну значащую цифру (макс. 9 мест)."""
    if not mass:
        return ZERO
    places = min(9, max(3, -mass.adjusted()))
    return mass.quantize(D(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _mapping(val):
    return val if isinstance(val, dict) else {}


def _amount(val):
    if isinstance(val, bool):
        return None
    d = num.to_decimal(val)
    if d is None or not d.is_finite() or d < 0 or d >= D("1e16"):
        return None
    return d


def _excluded(code, name):
    """П. 11. Не смешивать CO₂ с CO и O₃ с другими оксидами."""
    return code in {"0326", "0380"} or re.search(
        r"\b(?:диоксид углерода|углерода диоксид|углерод диоксид|углекислый газ|озон|"
        r"CO[2₂]|O[3₃]|радиоактивн\w*|микроорганизм\w*)\b", name, re.I)


def _row(r):
    code = r["code"]
    if code in VOC:
        return 108
    if code == "0410":
        return 107
    if code in {"0301", "0304", "0012"}:
        return 106
    if code in {"0330", "0337"}:
        return 104 if code == "0330" else 105
    if code in {"0008", "0010", "0328", "0406", "0703", "2731"}:
        return 102
    if code in SPECIFIC and r["row"] == 108:

        return 102 if r["solid"] else 109
    return r["row"]


class Form589:
    """Один набор чисел для проверки, Excel и внутреннего XML."""

    def __init__(self, report):
        self.report = report
        self.extra = _mapping(report._extra())
        self.issues = []
        year = str(report.ctx.period.year)
        if str(self.extra.get("mass_year") or "").strip() != year:
            self.warn("период", f"Подтвердите первичные данные за {year} год. Год показателей "
                      "отсутствует или не совпадает. Дополнительные показатели формы за другой "
                      "период не использованы. Массы из сводки выбросов проверяйте отдельно "
                      "по первичным документам за отчётный год.")
            self.extra = {"no_code": self.extra.get("no_code")}
        self.details = []
        self.explanation = str(self.extra.get("change_explanation") or "").strip()
        for message in sanitize_sources.stage_gaps(report.ctx):
            self.warn("стадия площадки", message)
        self.title = self._title()
        self.s3 = self._sources()
        self.s1, self.s2 = self._emissions()
        self.s4 = self._groups()
        self._year_change()
        self.controls = self._controls()
        for number, (message, ok) in enumerate(self.controls, 1):
            if not ok:
                self.warn(f"контроль № {number}", message)

    def warn(self, field, message, level="warning"):
        self.issues.append(Issue(level, field, message))

    def _title(self):
        rep = self.report
        org, objects = rep.ctx.organization, rep.ctx.objects or []
        if len(objects) != 1:
            self.warn("ОНВ", "Выберите один объект НВОС. Данные разных объектов не объединяются.",
                      "error")
        obj = objects[0] if len(objects) == 1 else None
        if len(objects) > 1:


            from ecodoc.core import applicability
            known = applicability.report_objects(rep.ctx, site_address=True)
            if len(known) == 1 and not any(
                    (o.code or o.category) and o.code != known[0].code for o in objects):
                obj = known[0]
                self.warn("ОНВ", "В шапке указан единственный объект на учёте. "
                          "Подтвердите состав площадки до расчёта показателей.")
        name = org.name
        short = rep._own("short_name", org.short_name)
        if short and short != name and not org.is_individual and short not in name:
            name += f" ({short})"
        onv = rep._onv() if obj else {}
        code = str(onv.get("code") or "").strip()
        if not code and obj and num.flag(self.extra.get("no_code")) is True:
            code = "АА-0000-000000-П"
            self.warn("ОНВ", "Для объекта без кода отметьте в ЛКПП «Объект НВОС без кода». "
                      "На листе приведён унифицированный код по п. 10.")
        elif not code and obj:
            self.warn("ОНВ", "Укажите код или подтвердите, что объект не поставлен на учёт.")
        elif num.flag(self.extra.get("no_code")) is True:
            self.warn("ОНВ", "Есть код объекта и одновременно отметка об отсутствии кода.")
        if onv.get("site_oktmo"):
            self.warn("ОНВ", "ОКТМО взят из карточки площадки. Сверьте его с адресом объекта.")
        oktmo = str(onv.get("oktmo") or "")
        if not re.fullmatch(r"\d{8}", oktmo):
            self.warn("ОКТМО", "Уточните восьмизначный ОКТМО места нахождения объекта по п. 10.")
        title = {"Наименование": name, "КодОНВ": code, "ОКТМО": oktmo,
                 "АдресОбъекта": obj.address if obj else ""}
        for label, field in (("ИНН", "inn"), ("ОГРН", "ogrn"), ("ОКПО", "okpo"),
                             ("ОКВЭД2", "okved"), ("ЮридическийАдрес", "address"),
                             ("Должность", "director_position"), ("ФИО", "director_name"),
                             ("Телефон", "phone"), ("ЭлектроннаяПочта", "email")):
            title[label] = rep._own(field, getattr(org, field, ""))
        for key, value in title.items():
            if not value and key not in {"КодОНВ", "ОКТМО"}:
                self.warn(key, f"Не заполнено поле «{key}» в форме № 589.",
                          "error" if key == "ИНН" else "warning")
        if sanitize_sources.project_air_only(rep.ctx):
            unit = sanitize_sources.project_mass_unit(rep.ctx)
            period = ""
            if unit != "т/год":
                annual = sanitize_sources.annualized(rep.ctx, rep._total())
                if annual is None:
                    period = " Срок строительства не задан, к году не приведено."
                else:
                    months = sanitize_sources.construction_months(rep.ctx)
                    period = f" Оценка за год при сроке {months} мес. — {annual.normalize():f} т."
            self.warn("выбросы", f"ПРОЕКТНЫЕ массы ({unit}) нельзя принимать за фактические "
                      "данные годового учёта. Сверьте период и первичные документы." + period)
        if num.flag(self.extra.get("primary_confirmed")) is not True:
            self.warn("выбросы", "Подтвердите первичный учёт за отчётный год только по "
                      "фактически работавшим стационарным источникам.")
        return title

    def _sources(self):
        manual = _mapping(self.extra.get("sources")) if len(self.report.ctx.objects or []) == 1 else {}
        inventory = _izav_count(self.report.ctx)
        if inventory and inventory[2]:
            self.warn("раздел 1", "тип источника выбросов не определён — уточните вид "
                      "источника для графы 3. " + ", ".join(inventory[2]))
        counts = {}
        for n, key in enumerate(("total", "organized", "gou"), start=301):
            v = _amount(manual.get(key))
            if v is not None and v == int(v):
                counts[n] = int(v)
            else:
                counts[n] = None
                hint = ""
                if inventory and (n == 301 or n == 302 and not inventory[2]):
                    hint = f" По инвентаризации {inventory[n - 301]}."
                self.warn("источники", f"Строка {n}. Укажите фактическое количество "
                          f"источников за год целым числом.{hint}")
        return counts

    def _emissions(self):
        rep = self.report
        rows = {n: dict.fromkeys(COLUMNS, ZERO) for n in ROWS1}
        by_code = defaultdict(D)
        names = {}
        unknown = set()
        manual = _mapping(self.extra.get("cleaning"))
        if len(rep.ctx.objects or []) != 1:
            return rows, []
        from ecodoc.development import air_inventory as ai
        notes = ai.summary_notes(rep.ctx)
        if notes.get("negative"):
            self.warn("выбросы", "Отрицательные массы не включены в сводку. Сверьте данные "
                      "источников и вкладки выбросов.", "error")
        for key, text in (("duplicates", "Повторяются записи веществ"),
                          ("foreign", "Не включены вещества другой стадии"),
                          ("dropped", "Исключены дубли сводной таблицы")):
            if notes.get(key):
                self.warn("выбросы", f"{text}. Проверьте перечень веществ по источникам.")
        if ai.mass_mismatch(rep.ctx):
            self.warn("выбросы", "Суммы по источникам расходятся с данными вкладки выбросов.")
        for r in rep._air():
            code, name = r["code"], r["name"]
            if _excluded(code, name):
                self.warn("выбросы", f"По п. 11 исключено вещество {code} «{name}».")
                continue
            if _amount(r["t"]) is None:
                self.warn("выбросы", f"Уточните массу вещества {code} «{name}».", "error")
                continue
            if not r["t"]:
                continue
            n = _row(r)
            factor = D("1.53") if code == "0304" else D(1)
            t = r["t"] * factor
            self.details.append((code, name, r["t"], factor, t, n))
            v = rows[n]
            v[2] += r["raw"] * factor
            v[4] += r["inc"] * factor
            v[5] += r["caught"] * factor
            v[7] += t
            if r["org"] is not None and not r["untyped"]:
                v[3] += r["org"] * factor
            elif r["raw"] and self.s3[302] != 0:
                if self.s3[301] and self.s3[301] == self.s3[302]:
                    v[3] += r["raw"] * factor
                else:
                    unknown.add(n)
            if r["no_eff"] or any(c.get("kind") == "проектная" for c in r["calc"]):
                self.warn("ГОУ", f"Строка {n}. Подтвердите фактическую очистку по {code}, "
                          "проектный или неизвестный КПД не подтверждает уловленную массу.")
            if n not in (104, 105, 106):
                key = code if code in SPECIFIC else "8888"
                by_code[key] += t
                names[key] = (name or f"Уточните название {code}") if key != "8888" else "Другие вещества"
                if key == "8888":
                    self.warn("раздел 2", f"{code} «{name}» учтено в сумме по коду 8888. "
                              f"Проверьте отнесение к строке {n}, в том числе принадлежность к ЛОС.")
                if not name or not code:
                    self.warn("раздел 2", "Уточните код и наименование загрязняющего вещества.")
        if not self.details:
            self.warn("выбросы", "Нет данных о годовых выбросах для формы № 589.")
        if self.s3[301] == 0 and self.details:
            self.warn("источники", "Есть выбросы при нуле источников в строке 301.")
        for n in _SECT1_DETAIL:
            v = rows[n]
            overrides = _mapping(manual.get(str(n), manual.get(n)))
            for col, key in COLUMNS.items():
                if key in overrides:
                    raw = overrides[key]
                    d = ZERO if raw == "-" else _amount(raw)
                    if d is None:
                        self.warn("очистка", f"Строка {n}, графа {col}. Некорректное ручное значение.")
                    else:
                        v[col] = d
                        if col == 3:
                            unknown.discard(n)
                v[col] = rounded(v[col])
            if n in unknown:
                v[3] = ZERO
                self.warn("источники", f"Строка {n}. Данных для разделения организованных и "
                          "неорганизованных выбросов недостаточно. Графа 3 не заполнена.")
        if self.s3[303] == 0 and any(rows[n][4] or rows[n][5] or rows[n][6] for n in _SECT1_DETAIL):
            self.warn("ГОУ", "Есть данные об очистке при нуле установок в строке 303.")
        if any(str(i) in manual or i in manual for i in (101, 103)):
            self.warn("раздел 1", "Строки 101 и 103 пересчитаны по составляющим. "
                      "Ручной общий итог прежнего бланка не перенесён.")


        for col in COLUMNS:
            rows[103][col] = rounded(sum(rows[n][col] for n in range(104, 110)))
            rows[101][col] = rounded(rows[102][col] + rows[103][col])
        if len(by_code) > 162:
            self.warn("раздел 2", "Требуется строка 363. В п. 17 названы строки 201–362, "
                      "в контроле 10 также 363. Сверьте со схемой кабинета.")
        second = [(n, c, names[c], rounded(by_code[c]))
                  for n, c in enumerate(sorted(by_code), 201)]
        return rows, second

    def _groups(self):
        energy = _mapping(self.extra.get("energy"))
        methane = sum((t for _, code, _, t in self.s2 if code == "0410"), ZERO)
        out = {}
        for n, (_, _, row) in ROWS4.items():
            total = self.s1[row][7] if row else self.s1[107][7] + self.s1[108][7] - methane
            v = _amount(energy.get(str(n), energy.get(n)))
            if not total and energy.get(str(n), energy.get(n)) in (None, ""):
                v = ZERO
            if v is None or v > total:
                self.warn("раздел 4", f"Строка {n}. Укажите массу для выработки энергии "
                          f"в пределах общего выброса {num.doc(total)} т, включая явный ноль.")
                out[n] = (None, None)
            else:
                out[n] = (rounded(v), rounded(total - v))
        return out

    def _year_change(self):
        prev = _amount(self.extra.get("previous_total_t"))
        if prev is None:
            self.warn("год", "Сверьте с прошлым годом. При отклонениях более 30% приложите пояснение.")
        elif abs(self.s1[101][7] - prev) > prev * D("0.30") and not self.explanation:
            self.warn("год", "Поясните изменение объёма выбросов более чем на 30% по п. 8.")

    def _controls(self):
        """Последовательность и номера из раздела «Контроль» приказа № 589."""
        s, details, k = self.s1, self.s2, self.s3
        all_rows = list(s.values())
        total = s[101]
        methane = sum((mass for _, c, _, mass in details if c == "0410"), ZERO)
        return [
            ("Баланс очистки по графам 2, 4, 5 и 7",
             all(r[7] == r[2] + r[4] - r[5] for r in all_rows)),
            ("101 = 102 + 103", all(total[c] == s[102][c] + s[103][c] for c in COLUMNS)),
            ("103 = сумма 104–109", all(s[103][c] == sum(s[i][c] for i in range(104, 110))
                                       for c in COLUMNS)),
            ("Графа 2 ≥ графы 3", all(r[2] >= r[3] for r in all_rows)),
            ("Графа 4 ≥ графы 5", all(r[4] >= r[5] for r in all_rows)),
            ("Графа 5 ≥ графы 6", all(r[5] >= r[6] for r in all_rows)),
            ("Графа 7 ≥ графы 2", all(r[7] >= r[2] for r in all_rows)),
            ("При равенстве итогов граф 4–6 они равны в каждой строке",
             not (total[4] == total[5] == total[6]) or all(r[4] == r[5] == r[6] for r in all_rows)),
            ("Коды разделов 1 и 2 различаются",
             {d[0] for d in ROWS1.values()}.isdisjoint(c for _, c, _, _ in details)),
            ("101 = 104 + 105 + 106 + сумма раздела 2",
             total[7] == sum(s[n][7] for n in (104, 105, 106)) + sum(t for _, _, _, t in details)),
            ("При поступлении на очистку указаны ИЗАВ с ГОУ", not total[4] or bool(k[303])),
            ("Сумма ЛОС из перечня ≤ строки 108",
             sum(t for _, c, _, t in details if c in VOC) <= s[108][7]),
            ("301 ≥ 302", None not in (k[301], k[302]) and k[301] >= k[302]),
            ("302 ≥ 303", None not in (k[302], k[303]) and k[302] >= k[303]),
            ("При наличии организованных источников заполнена графа 3 строки 101",
             k[302] is not None and (not k[302] or bool(total[3]))),
            *[(f"Строка {n} соответствует строке {row} раздела 1",
               None not in self.s4[n] and sum(self.s4[n]) == s[row][7])
              for n, (_, _, row) in ROWS4.items() if row],
            ("405 + метан (0410) = 107 + 108", None not in self.s4[405] and
             sum(self.s4[405]) + methane == s[107][7] + s[108][7]),
        ]
