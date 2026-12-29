"""Локальная сверка одной квартальной таблицы 2 журнала № 1028.

Поддерживается текстовый PDF с двумя блоками на одном листе. Никаких
изменений учёта. Невязка — проверка записанных масс, а не исправление.
"""
from __future__ import annotations

import re
import threading
import zlib
from decimal import Decimal

MAX_BYTES = 8 * 1024 * 1024
_MAX_PAGES = 24
_LOCK = threading.Lock()
_PERIOD = re.compile(r"\b(iv|iii|ii|i|[1-4])\s+квартал\s+(20[0-9]{2})\b")
_RANGE = re.compile(r"\b(?:i{1,3}|iv|[1-4])\s*[-–—,/]\s*(?:i{1,3}|iv|[1-4])\s+кв")
_TITLE = "журнал учета в области обращения с отходами"
_CAPTION = "обобщенные данные учета в области обращения с отходами"
_FORM = re.compile(r"(?:№|n)\s*1028\b")
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4}

_HEADERS = {
    8: (
        ("№ строки", "Наименование вида отхода", "Код по ФККО", "Класс опасности вида отхода",
         "Наличие отходов на начало отчетного периода, тонн", "",
         "Образовано отходов в отчетном периоде, тонн",
         "Получено отходов от других лиц в отчетном периоде, тонн"),
        ("", "", "", "", "Хранение", "Накопление", "", ""),
        ("А", "1", "2", "3", "4", "5", "6", "7"),
    ),
    10: (
        ("№ строки", "Обработано отходов в отчетном периоде, тонн",
         "Утилизировано отходов в отчетном периоде, тонн",
         "Обезврежено отходов в отчетном периоде, тонн",
         "Передано отходов за отчетный период, тонн",
         "Размещено отходов на эксплуатируемых объектах в отчетном периоде, тонн", "", "",
         "Наличие отходов на конец отчетного периода, тонн", ""),
        ("", "", "", "", "", "Всего", "Хранение", "Захоронение", "Хранение", "Накопление"),
        ("А", "8", "9", "10", "11", "12", "13", "14", "15", "16"),
    ),
}


def _norm(s):
    return " ".join((s or "").lower().replace("ё", "е").split())


def _guard(doc):
    if doc.needs_pass or doc.is_repaired or not 1 <= len(doc) <= _MAX_PAGES:
        raise ValueError("Нужен неповреждённый PDF без пароля, не более 24 страниц.")
    limit = 16 * 1024 * 1024
    if doc.xref_length() > 2000:
        raise ValueError("Слишком сложная структура PDF. Выберите один квартальный журнал.")

    for ref in range(1, doc.xref_length()):
        if not doc.xref_is_stream(ref):
            continue
        codec = doc.xref_get_key(ref, "Filter")[1]
        buf = doc.xref_stream_raw(ref) or b""
        if codec == "/FlateDecode":
            unpack = zlib.decompressobj()
            buf = unpack.decompress(buf, limit + 1)
            if not unpack.eof:
                raise ValueError("Слишком большой или повреждённый поток PDF.")
        elif codec not in ("null", "/DCTDecode"):
            raise ValueError("Не удалось безопасно прочитать PDF. Выгрузите текстовый журнал заново.")
        limit -= len(buf)
        if limit < 0:
            raise ValueError("Слишком большой объём данных в PDF.")


def _periods(text):
    return {(int(y), _ROMAN.get(q) or int(q)) for q, y in _PERIOD.findall(text)}


def _locate(doc):
    periods = set()
    target = None
    for i, page in enumerate(doc):
        if max(page.rect.width, page.rect.height) > 2000:
            raise ValueError("Слишком большой лист PDF. Выберите печатную форму журнала.")
        raw = page.get_text("text", sort=True)
        if len(raw) > 75000:
            raise ValueError("Слишком много текста на листе PDF.")
        text = _norm(raw)
        if not text:
            raise ValueError("Нет текстового слоя. Нужен журнал в PDF с текстом, скан не подходит.")
        if _RANGE.search(text) or text.count(_TITLE) > (0 if i else 1):
            raise ValueError("Выберите один журнал за один квартал, без объединения периодов.")
        here = _periods(text)
        periods.update(here)
        if i == 0:
            if _TITLE not in text or not _FORM.search(text):
                raise ValueError("Не распознан титул журнала учёта отходов по приказу № 1028.")
            if len(_PERIOD.findall(text.split(_TITLE, 1)[1])) != 1:
                raise ValueError("На титуле журнала должны быть указаны один квартал и год.")
        if _CAPTION in text:
            if target is not None or not re.search(r"\bтаблица\s+2\b", text):
                raise ValueError("Нужна одна таблица 2 с обеими частями на одном листе.")
            if not re.search(_CAPTION + r"\s+за\s+" + _PERIOD.pattern, text):
                raise ValueError("Не подтверждены квартал и год в заголовке таблицы 2.")
            target = i
    if len(periods) != 1:
        raise ValueError("В документе разные отчётные периоды. Выберите один квартал.")
    if target is None:
        raise ValueError("Не найдена таблица 2 с обобщёнными данными учёта отходов.")
    return target, periods.pop()


def _block(table):
    width = table.col_count
    if width not in _HEADERS or not 4 <= table.row_count <= 103:
        raise ValueError("Ожидаются два блока таблицы на 8 и 10 столбцов, до 100 строк.")
    grid = table.extract()
    for line, expected in zip(grid[:3], _HEADERS[width]):
        if [_norm(s) for s in line] != [_norm(s) for s in expected]:
            raise ValueError("Не совпадают заголовки, единицы в тоннах или нумерация граф таблицы 2.")
    result = {}
    for cells in grid[3:]:
        key = (cells[0] or "").strip()
        if not re.fullmatch(r"[1-9][0-9]{0,4}", key) or key in result:
            raise ValueError("Пустой, повторный или неверный номер строки в таблице 2.")
        if len(cells) != width or not all((v or "").strip() for v in cells):
            raise ValueError(f"Строка {key}. Пропущена графа, пустую ячейку нельзя считать нулём.")
        result[key] = cells[1:]
    return result


def _row(number, cells, page):
    name = " ".join(cells[0].split())
    code = re.sub(r"\s+", "", cells[1])
    hazard = cells[2].strip()
    if (not re.fullmatch(r"[0-9]{10}[1-5]", code) or hazard != code[-1]
            or len(name) > 512 or not any(c.isalpha() for c in name)):
        raise ValueError(f"Строка {number}. Проверьте код ФККО, класс опасности и наименование.")
    masses = {}
    for col, value in enumerate(cells[3:], 4):
        raw = value.strip()
        if not re.fullmatch(r"[0-9]{1,12}(?:[.,][0-9]{1,6})?", raw):
            raise ValueError(f"Строка {number}, графа {col}. Ожидается одна неотрицательная масса в тоннах.")
        masses[col] = Decimal(raw.replace(",", "."))
    if masses[12] != masses[13] + masses[14]:
        raise ValueError(f"Строка {number}. Размещение в графе 12 не равно сумме граф 13 и 14.")


    plus = (4, 5, 6, 7)
    minus = (8, 9, 10, 11, 14, 15, 16)
    balance = sum(masses[k] for k in plus) - sum(masses[k] for k in minus)
    formula = " + ".join(str(masses[k]) for k in plus)
    formula += " − " + " − ".join(str(masses[k]) for k in minus) + f" = {balance} т"
    return dict(number=number, name=name, fkko=code, page=page, generated=str(masses[6]),
                used=str(masses[9]), transferred=str(masses[11]), balance=str(balance),
                formula=formula)


def _read(doc):
    _guard(doc)
    index, (year, quarter) = _locate(doc)
    page = doc[index]
    if sum(len(d["items"]) for d in page.get_drawings()) > 750:
        raise ValueError("Слишком сложная разметка таблицы PDF.")


    try:
        found = page.find_tables(use_layout=False)
    except TypeError as exc:
        if "use_layout" not in str(exc):
            raise
        found = page.find_tables()
    tables = found.tables
    if sorted(t.col_count for t in tables) != [8, 10]:
        raise ValueError("Не распознаны обе части таблицы 2. Проверьте графы 1–7 и 8–16.")
    blocks = {tab.col_count: _block(tab) for tab in tables}
    left, right = blocks[8], blocks[10]
    if not left or left.keys() != right.keys():
        raise ValueError("Номера строк двух частей таблицы 2 не совпадают.")
    rows = [_row(k, v + right[k], index + 1) for k, v in left.items()]
    if len({r["fkko"] for r in rows}) != len(rows):
        raise ValueError("Код ФККО повторяется. Нужна ручная сверка строк.")
    return dict(year=year, quarter=quarter, rows=rows)


def check_pdf(data: bytes) -> dict:
    """Прочитать только переданные байты. Никаких файлов, OCR, сетевых запросов или записи."""
    if not isinstance(data, bytes) or len(data) > MAX_BYTES or not data.startswith(b"%PDF-"):
        raise ValueError("Выберите журнал в формате PDF размером до 8 МБ.")
    if not _LOCK.acquire(blocking=False):
        raise ValueError("Уже идёт проверка PDF. Повторите после её окончания.")
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        try:
            doc = fitz.open(stream=data, filetype="pdf")
        except Exception:
            raise ValueError("Не удалось открыть PDF. Проверьте целостность файла.") from None
        with doc:
            return _read(doc)
    except ValueError:
        raise
    except Exception:
        raise ValueError("Не удалось прочитать PDF. Проверьте файл и разметку таблицы 2.") from None
    finally:
        _LOCK.release()
