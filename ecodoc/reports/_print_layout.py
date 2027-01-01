"""Размещение печатных листов, которые формируются программно.

Исходный бланк пользователя имеет свою разбивку. Здесь не изменяются
формулы, значения и номера граф. Excel не подбирает высоту объединений
автоматически, а пустая область справа иногда печатается отдельным листом.
"""
from __future__ import annotations

from copy import copy
from math import ceil
import re
from textwrap import wrap

from openpyxl.utils import get_column_letter as col


def _height(text: str, width: float, size: float, bold: bool) -> int:


    available = max(1, int((width - 1) * (8.8 if bold else 9.5) / size))
    lines = sum(max(1, len(wrap(line, width=available, break_on_hyphens=True)))
                for line in text.split("\n"))
    return ceil(lines * (size * 1.4) + 3)


def _heights(ws, widths: dict[int, float], spans: dict, cells: list) -> None:
    needed = {}
    for c in cells:
        if c.data_type == "f" or not isinstance(c.value, str):
            continue
        if c.alignment.textRotation or not c.value.strip():
            continue
        start, end = c.row, c.row
        width = widths[c.column]
        area = spans.get((start, c.column))
        if area is not None:
            end = area.max_row
            width = sum(widths[k] for k in range(c.column, area.max_col + 1))
        size = c.font.sz or 11
        if len(c.value) < width * .65 and "\n" not in c.value:
            continue
        if not c.alignment.wrap_text:
            align = copy(c.alignment)
            align.wrap_text = True
            c.alignment = align
        h = _height(c.value, width, size, bool(c.font.bold))
        needed[start, end] = max(h, needed.get((start, end), 0))



    for start, end in sorted(needed, key=lambda x: x[1] - x[0]):
        heights = [ws.row_dimensions[r] for r in range(start, end + 1)
                   if r not in ws.row_dimensions or not ws.row_dimensions[r].hidden]
        if not heights:
            continue
        default = ws.sheet_format.defaultRowHeight or 15
        delta = needed[start, end] - sum(h.height or default for h in heights)
        if delta > 0:
            for h in heights:
                h.height = min(409, (h.height or default) + ceil(delta / len(heights)))


def _sheet(ws, code: str) -> None:
    cells = [c for c in ws._cells.values() if c.value not in (None, "")]
    if not cells or ws.sheet_state != "visible":
        return
    spans = {(m.min_row, m.min_col): m for m in ws.merged_cells.ranges}
    last = max(ws.max_column, 1)
    widths = {}
    for k in range(1, last + 1):
        dim = ws.column_dimensions.get(col(k))
        widths[k] = (0 if dim.hidden else dim.width) if dim else ws.sheet_format.defaultColWidth or 8.43


    for cell in cells:
        if (cell.data_type != "s" or (cell.row, cell.column) in spans
                or len(cell.value) < 70 or not 0 < widths[cell.column] < 24):
            continue
        if _height(cell.value, widths[cell.column], cell.font.sz or 11, cell.font.bold) > 250:
            width = min(32, max(16, ceil(len(cell.value) / 10)))
            if width > widths[cell.column]:
                widths[cell.column] = width
                ws.column_dimensions[cell.column_letter].width = width
    total_width = sum(widths.values())
    _heights(ws, widths, spans, cells)
    title = re.sub(r"^\d+ · ", "", ws.title)

    if not ws.page_setup.orientation:
        portrait = title in ("Титул", "стр.1", "Титульный лист", "Форма 1")
        ws.page_setup.orientation = "portrait" if portrait or total_width <= 106 else "landscape"
    if not ws.page_setup.paperSize:
        ws.page_setup.paperSize = ws.PAPERSIZE_A3 if total_width >= 208 else ws.PAPERSIZE_A4
    if not ws.print_area:
        ws.print_area = f"A1:{col(last)}{ws.max_row}"
    if not ws.print_title_rows:
        row = {
            ("2tp-waste", "стр.2"): 5, ("2tp-water", "Раздел 1"): 4,
            ("2tp-water", "Раздел 2"): 4,
            ("cadastre-spb", "Форма 2"): 7, ("cadastre-spb", "Форма 3"): 12,
            ("cadastre-spb", "Форма 4"): 9,
            ("declaration-nvos", "стр.2"): 3, ("waste-movement", "Приложение 1"): 5,
            ("waste-report-iii", "Движение отходов"): 4,
            ("waste-report-iii", "Получатели"): 4,
        }.get((code, title))
        if row and row < ws.max_row:
            ws.print_title_rows = f"1:{row}"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.scale = None
    ws.page_setup.fitToWidth = 1


    height = sum(d.height or 15 for d in ws.row_dimensions.values() if not d.hidden)
    height += max(0, ws.max_row - len(ws.row_dimensions)) * 15
    landscape = ws.page_setup.orientation == "landscape"
    max_height = max(825 if landscape else 1055, total_width * (4.8 if landscape else 8))
    ws.page_setup.fitToHeight = 1 if height <= max_height and ws.max_row <= 55 else 0



    if code == "2tp-waste" and title == "стр.3" and ws.max_row <= 55:
        ws.page_setup.fitToHeight = 1


    if code == "2tp-water" and title == "Раздел 2 (бланк)" and ws.max_row <= 66:
        ws.page_setup.fitToHeight = 1
    ws.page_margins.left = ws.page_margins.right = 0.35
    ws.page_margins.top = ws.page_margins.bottom = 0.55
    ws.page_margins.header = ws.page_margins.footer = 0.25
    ws.print_options.horizontalCentered = True
    if not ws.oddFooter.right.text:
        ws.oddFooter.right.text = "&A    &P"


def prepare(wb, code: str) -> None:
    for sheet in wb.worksheets:
        _sheet(sheet, code)
