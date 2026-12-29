"""Формулы только по текущим, уже округлённым числам журнала."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from openpyxl.utils import quote_sheetname
from openpyxl.workbook.properties import CalcProperties

from ecodoc.core.models import Issue

DIRECTIONS = ("t_processing", "t_util", "t_neutral", "t_storage", "t_burial")
PLACEMENT = ("placed_storage", "placed_burial")


def _aggregate(total, parts) -> bool:
    """Единственное основание суммы — полная разбивка, равная факту в печатной форме."""
    values = [cell.value for cell in (total, *parts)]
    if not all(type(v) in (int, float, Decimal) for v in values):
        return False
    if sum(Decimal(str(v)) for v in values[1:]) != Decimal(str(values[0])):
        return False
    columns = [c.column for c in parts]
    if total.column in columns or len(set(columns)) != len(parts):
        return False
    if columns == list(range(columns[0], columns[0] + len(columns))):
        refs = parts[0].coordinate + ":" + parts[-1].coordinate
    else:
        refs = ",".join(c.coordinate for c in parts)
    total.value = f"=SUM({refs})"
    return True


class JournalTotals:
    """Связи по номеру отхода и коду. У таблиц 2/3/4 разный состав и порядок строк.

    True — пересчёт в Excel, False — числовой снимок, None — заполнение
    явно переданного бланка с пересозданием ранее имевшихся итогов.
    """
    def __init__(self, ctx, default=False):
        mode = (ctx.extra or {}).get("journal_formulas", default)
        self.mode = mode if isinstance(mode, bool) else default
        self.sources = defaultdict(list)
        self.targets = []
        self.problems = []

    def add(self, sheet, row, cols, number, code, *, kind="", prior=()):
        """Передавать только строки фактической выдачи, без заглушек и хвоста образца."""
        if self.mode is False:
            return

        def cell(key):
            return sheet.cell(row, cols[key])

        def aggregate(key, parts):
            if key not in cols or (self.mode is not True and cols[key] not in prior):
                return
            if (not all(k in cols for k in parts)
                    or not _aggregate(cell(key), [cell(k) for k in parts])):
                self.problems.append(f"{sheet.title}, строка {row}. Итог оставлен числом. "
                                     "Сверьте полноту разбивки и округление масс.")

        if kind in ("transferred", "received") and kind in cols:
            value = cell(kind).value
            if kind == "transferred":
                aggregate("transferred", DIRECTIONS)


            if self.mode is True and value:
                self.sources[kind, number, code].append((cell(kind), value))
        elif not kind:
            aggregate("placed", PLACEMENT)
            if self.mode is True:
                for key in ("transferred", "received"):
                    if key in cols and cell(key).value:
                        self.targets.append(((key, number, code), cell(key)))

    def finish(self, wb, issues):
        for key, target in self.targets:
            matches = self.sources.get(key, [])
            if len(matches) != 1 or matches[0][1] != target.value:
                self.problems.append(f"{target.parent.title}, {target.coordinate}. "
                                     "Нет однозначной строки приложения с той же массой. "
                                     "Итог оставлен числом.")
                continue
            source, _ = matches[0]
            target.value = f"={quote_sheetname(source.parent.title)}!{source.coordinate}"
        if self.mode is True:
            if wb.calculation is None:
                wb.calculation = CalcProperties()
            wb.calculation.calcMode = "auto"
            wb.calculation.fullCalcOnLoad = True
        if issues is not None:
            if self.mode is False:
                self.problems.append("Журнал сохранён как числовой снимок. После изменения исходных "
                                     "масс сформируйте его заново. Итоги в Excel не пересчитываются.")
            if self.mode is True and any(key[0] == "received" for key in self.sources):
                self.problems.append("Поступление берётся из графы «Всего» таблицы 4. "
                                     "Разбивка по целям поступления в базе отсутствует.")
            issues.extend(Issue("warning", "журнал", msg) for msg in dict.fromkeys(self.problems))
