"""Печатная копия и внутренний XML на основе общего расчёта приказа № 589."""
from decimal import Decimal
from math import ceil

from lxml import etree
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter as col

from ecodoc.render import xlsx
from ecodoc.render.xmlutil import el, write_tree
from .edition589 import COLUMNS, DRAFT, ROWS1, ROWS3, ROWS4

ORDER = "Приказ Росстата от 02.10.2026 № 589"
DASH = "—"


def _cell(ws, address, value, *, head=False, left=False, size=10, border=True):
    """Текст из документов остаётся текстом, в том числе при начальном знаке '='."""
    write = xlsx.merge if ":" in address else xlsx.cell
    write(ws, address, value, bold=head, fill=head, align="left" if left else "center",
          size=size, border=border)
    cell = ws[address.split(":")[0]]
    if cell.data_type == "f":
        cell.data_type = "s"
    return cell


def _row(ws, n, values, height=28, head=False):
    for i, value in enumerate(values, 1):
        cell = _cell(ws, f"{col(i)}{n}", value, head=head,
                     left=not head and not str(value).isdigit() and isinstance(value, str))
        if isinstance(value, Decimal):
            if value == 0:
                cell.value = DASH
            else:
                cell.number_format = "0." + "0" * max(3, -value.as_tuple().exponent)
        elif value is None or value == "":
            cell.value = DASH
    ws.row_dimensions[n].height = height


def _sheet(wb, form, name, widths, title, *, portrait=False):
    ws = wb.create_sheet(name)
    xlsx.widths(ws, {col(i): v for i, v in enumerate(widths, 1)})
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "portrait" if portrait else "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0 if name in {"Раздел 2", "Сверка", "Пояснение"} else 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.oddFooter.center.text = "ЭКО.DOC    •    Рабочая форма    •    &P / &N"
    end = col(len(widths))
    badge = _cell(ws, f"A1:{end}1", f"ЧЕРНОВИК   •   2-ТП (воздух)   •   "
                  f"{form.report.ctx.period.year} год   •   {ORDER}   •   Не для подачи",
                  size=10, border=False)
    badge.font = Font(bold=True, color="902818")
    badge.fill = PatternFill("solid", fgColor="FDEBD9")
    _cell(ws, f"A2:{end}2", title, size=13, head=True)
    xlsx.heights(ws, {1: 25, 2: 40})
    if name != "Титул":
        _cell(ws, f"A3:{end}3", "Объект НВОС    " + (form.title["КодОНВ"] or DASH) +
              "     •     " + str(form.title["АдресОбъекта"] or DASH), left=True, border=False)
        ws.row_dimensions[3].height = 40
    return ws


def _title(wb, f):
    ws = _sheet(wb, f, "Титул", [16, 20, 22, 16, 16, 16],
                "ФЕДЕРАЛЬНОЕ СТАТИСТИЧЕСКОЕ НАБЛЮДЕНИЕ", portrait=True)
    _cell(ws, "A3:F3", "Конфиденциальность гарантируется получателем информации.", border=False)
    _cell(ws, "A4:F4", "Нарушение порядка и сроков подачи, недостоверные данные влекут "
          "ответственность по КоАП РФ. Обработка персональных данных в статистических целях "
          "требует их обезличивания по п. 9 ч. 1 ст. 6 Федерального закона № 152-ФЗ.",
          size=9, border=False)
    _cell(ws, "A5:F5", "СВЕДЕНИЯ ОБ ОХРАНЕ АТМОСФЕРНОГО ВОЗДУХА\n"
          f"за {f.report.ctx.period.year} год", head=True, size=13)
    for area, label in (("A6:C6", "Респонденты и получатель"), ("D6:E6", "Сроки предоставления"),
                        ("F6", "Годовая")):
        _cell(ws, area, label, head=True)
    _cell(ws, "A7:C7", "Юридические лица и ИП согласно п. 1 указаний представляют сведения "
          "территориальному органу Росприроднадзора по месту нахождения объекта НВОС.", left=True)
    _cell(ws, "D7:E7", "С первого рабочего дня по 22 января после отчётного года")
    _cell(ws, "F7", "Форма № 2-ТП\n(воздух)\n№ 589\n02.10.2026")
    for n, (label, key) in enumerate((
        ("Наименование отчитывающейся организации", "Наименование"),
        ("Юридический адрес", "ЮридическийАдрес"),
        ("Код объекта НВОС", "КодОНВ"),
        ("Фактический адрес местонахождения объекта", "АдресОбъекта"),
    ), 8):
        _cell(ws, f"A{n}:B{n}", label, head=True, left=True)
        _cell(ws, f"C{n}:F{n}", f.title[key] or DASH, left=True)
        ws.row_dimensions[n].height = 54
    _cell(ws, "A12:A13", "Код формы по ОКУД", head=True)
    _cell(ws, "B12:C12", "Номер", head=True)
    _cell(ws, "D12:F12", "Код", head=True)
    for i, text in enumerate(("ИНН", "ОГРН (ИП)", "по ОКПО", "ОКВЭД2", "ОКТМО"), 2):
        _cell(ws, f"{col(i)}13", text, head=True)
    _row(ws, 14, range(1, 7), height=18, head=True)
    _row(ws, 15, ["0609012"] + [f.title[k] for k in ("ИНН", "ОГРН", "ОКПО", "ОКВЭД2", "ОКТМО")])
    _cell(ws, "A17:F17", f.report._applicability_text(), left=True, border=False)
    _cell(ws, "A18:F18", DRAFT + " Замечания и проверка показателей приведены на листе «Сверка».",
          left=True, border=False)
    xlsx.heights(ws, {3: 24, 4: 52, 5: 46, 6: 28, 7: 86, 12: 25, 13: 25, 17: 50, 18: 50})


def _first(wb, f):
    ws = _sheet(wb, f, "Раздел 1", [10, 12, 31, 16, 16, 18, 16, 16, 18],
                "Раздел 1. Выбросы загрязняющих веществ в атмосферный воздух, "
                "их очистка и утилизация, тонна")
    for area, value in (
        ("A4:A6", "№ строки"), ("B4:B6", "Код ЗВ"), ("C4:C6", "Загрязняющие вещества"),
        ("D4:E4", "Выбрасывается без очистки"), ("D5:D6", "всего"),
        ("E5:E6", "в том числе от организованных источников загрязнения"),
        ("F4:F6", "Поступило на очистные сооружения загрязняющих веществ — всего"),
        ("G4:H5", "Из поступивших на очистку — уловлено и обезврежено"),
        ("G6", "всего"), ("H6", "из них утилизировано"),
        ("I4:I6", "Всего выброшено в атмосферный воздух загрязняющих веществ за отчетный год"),
    ):
        _cell(ws, area, value, head=True)
    _row(ws, 7, ["А", 1, "Б", 2, 3, 4, 5, 6, 7], height=20, head=True)
    for n, (number, (code, name)) in enumerate(ROWS1.items(), 8):
        _row(ws, n, [number, code, name] + [f.s1[number][i] for i in COLUMNS], height=39)
    ws.freeze_panes = "D8"
    xlsx.heights(ws, {4: 42, 5: 36, 6: 54})


def _second(wb, f):
    ws = _sheet(wb, f, "Раздел 2", [11, 13, 61, 25],
                "Раздел 2. Выброс в атмосферный воздух специфических загрязняющих веществ, тонна",
                portrait=True)
    _row(ws, 4, ["№ строки", "Код ЗВ", "Загрязняющие вещества",
                 "Выброс за отчётный год, т"], height=42, head=True)
    _row(ws, 5, ["А", 1, "Б", 2], height=21, head=True)
    for i, data in enumerate(f.s2, 6):
        _row(ws, i, data, height=max(30, 17 * ceil(len(data[2]) / 48)))
    for i in range(len(f.s2), 4):
        _row(ws, 6 + i, [201 + i, DASH, DASH, DASH])
    ws.freeze_panes = "C6"
    ws.print_title_rows = "1:5"


def _third(wb, f):
    ws = _sheet(wb, f, "Раздел 3", [14, 76, 20],
                "Раздел 3. Источники загрязнения атмосферного воздуха, единица")
    _cell(ws, "A4", "№ строки", head=True)
    _cell(ws, "B4:C4", "Количество источников загрязнения атмосферного воздуха (ИЗАВ)", head=True)
    _row(ws, 5, ["А", "Б", 1], height=20, head=True)
    for i, (n, name) in enumerate(ROWS3.items(), 6):
        _row(ws, i, [n, name, f.s3[n]], height=37)
    ws.row_dimensions[4].height = 32


def _fourth(wb, f):
    ws = _sheet(wb, f, "Раздел 4", [10, 14, 45, 28, 31],
                "Раздел 4. Выбросы загрязняющих веществ в атмосферный воздух "
                "от отдельных групп источников загрязнения, тонна")
    for address, name in (
        ("A4:A5", "№ строки"), ("B4:B5", "Код ЗВ"), ("C4:C5", "Загрязняющие вещества"),
        ("D4:E4", "Выброс в атмосферный воздух загрязняющих веществ"),
        ("D5", "от сжигания топлива для выработки электро- и теплоэнергии"),
        ("E5", "от технологических и других процессов"),
    ):
        _cell(ws, address, name, head=True)
    _row(ws, 6, ["А", 1, 2, 3, 4], height=19, head=True)
    for i, (number, (code, name, _)) in enumerate(ROWS4.items(), 7):
        _row(ws, i, [number, code, name, *f.s4[number]], height=31)
    _cell(ws, "A13:E13", "Должностное лицо, ответственное за предоставление "
          "первичных статистических данных", head=True)
    for area, key in (("A14:C14", "Должность"), ("D14", "ФИО"), ("A16:C16", "Телефон"),
                      ("D16", "ЭлектроннаяПочта")):
        _cell(ws, area, f.title[key] or DASH)
    _cell(ws, "E14", "_____________________")
    _cell(ws, "E16", "«____» ___________ 20___ г.")
    for line, labels in ((15, ("Должность", "Ф.И.О.", "Подпись")),
                         (17, ("Контактный телефон", "Электронная почта", "Дата составления"))):
        for area, label in zip((f"A{line}:C{line}", f"D{line}", f"E{line}"), labels):
            _cell(ws, area, label, border=False, size=9)
    _cell(ws, "A18:E18", "Телефон и электронная почта используются для уведомлений, "
          "квитанций и иных сообщений Росприроднадзора. При подаче через оператора связи "
          "взаимодействие возможно через него.", border=False, left=True, size=9)
    xlsx.heights(ws, {4: 35, 5: 52, 13: 25, 14: 38, 15: 22, 16: 38, 17: 22, 18: 37})

def _audit(wb, f):
    ws = _sheet(wb, f, "Сверка", [11, 51, 20, 13, 20, 12], "Сверка данных перед заполнением в ЛКПП")
    _row(ws, 4, ["Код", "Вещество по данным учёта", "Масса до пересчёта, т",
                 "Множитель", "Масса в форме до округления, т", "Строка"], height=42, head=True)
    pos = 5
    for data in f.details:
        _row(ws, pos, data, height=max(30, 17 * ceil(len(data[1]) / 42)))
        for c in ("C", "D", "E"):
            ws[f"{c}{pos}"].number_format = "0.0###########"
        pos += 1
    _cell(ws, f"A{pos}:F{pos}", "Проверка 20 соотношений по напечатанным значениям. "
          "Совпадение чисел не подтверждает полноту исходных данных.", head=True)
    ws.row_dimensions[pos].height = 30
    for number, (message, ok) in enumerate(f.controls, 1):
        pos += 1
        _cell(ws, f"A{pos}", number)
        _cell(ws, f"B{pos}:D{pos}", message, left=True)
        status = _cell(ws, f"E{pos}:F{pos}", "Сходится" if ok else "Проверьте данные")
        if not ok:
            status.fill = PatternFill("solid", fgColor="FDEBD9")
        ws.row_dimensions[pos].height = 24
    pos += 1
    _cell(ws, f"A{pos}:F{pos}", "Замечания и неполные исходные данные", head=True)
    if f.report._org_draft_reasons():
        pos += 1
        _cell(ws, f"A{pos}:F{pos}", "Не подтверждены реквизиты. Сверьте карточку организации.",
              left=True)
    for issue in f.issues:
        pos += 1
        _cell(ws, f"A{pos}:F{pos}", issue.message, left=True)
        ws.row_dimensions[pos].height = min(390, max(30, 18 * ceil(len(issue.message) / 98)))
    ws.freeze_panes = "B5"
    if f.explanation:
        ws = _sheet(wb, f, "Пояснение", [108], "Пояснение к изменению объёма выбросов",
                    portrait=True)
        for i, line in enumerate(f.explanation.splitlines(), 4):
            _cell(ws, f"A{i}", line, left=True, border=False)
            ws.row_dimensions[i].height = min(390, max(24, 18 * ceil(len(line) / 85)))


def workbook(f, path):
    wb = xlsx.new_workbook()
    for write in (_title, _first, _second, _third, _fourth, _audit):
        write(wb, f)
    f.report._stamp_not_required(wb)
    return xlsx.save(wb, path)


def _xml_value(value):
    if value is None or value == 0:
        return "-"
    return format(value, "f")


def xml(f, path):
    """Формат приложения для сверки. Это не формат импорта ведомства."""
    rep = f.report
    root = etree.Element("Форма2ТПВоздух", version="0.6", ОКУД="0609012",
                         приказ="589", формат="внутренний")
    el(root, "Черновик", DRAFT)
    el(root, "ОтчётныйГод", rep.ctx.period.year)
    el(root, "Применимость", rep._applicability_text(),
       требуется={True: "да", False: "нет"}.get(rep._applicability().get("applicable"), "не определено"))
    org = el(root, "Респондент")
    obj = el(root, "ОНВ")
    for key, value in f.title.items():
        el(obj if key in {"КодОНВ", "АдресОбъекта", "ОКТМО"} else org, key, value)
    el(root, "ИтогВыбросов", _xml_value(f.s1[101][7]), единица="т/год")
    first = el(root, "Раздел1")
    for n, vals in f.s1.items():
        row = el(first, "Строка", код=str(n))
        el(row, "КодЗВ", ROWS1[n][0])
        for c, tag in enumerate(("БезОчистки", "ОтОрганизованных", "НаОчистные",
                                 "УловленоОбезврежено", "Утилизировано", "Выброшено"), 2):
            el(row, tag, _xml_value(vals[c]))
    second = el(root, "Раздел2")
    for n, code, name, mass in f.s2:
        row = el(second, "Вещество", код=code, строка=str(n))
        el(row, "Наименование", name)
        el(row, "Выброшено", _xml_value(mass))
    third = el(root, "Раздел3")
    for n, count in f.s3.items():
        row = el(third, "Строка", код=str(n))
        el(row, "Количество", count if count is not None else "-")
    fourth = el(root, "Раздел4")
    for n, (energy, other) in f.s4.items():
        row = el(fourth, "Строка", код=str(n))
        el(row, "КодЗВ", ROWS4[n][0])
        el(row, "Энергетика", _xml_value(energy))
        el(row, "ПрочиеПроцессы", _xml_value(other))
    if f.explanation:
        el(root, "Пояснение", f.explanation)
    return write_tree(root, path)
