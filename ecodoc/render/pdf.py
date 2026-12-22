"""Экспорт печатных форм (.xlsx/.docx) в итоговый PDF.

РПН принимает XML, поэтому PDF — это «снимок» для архива, подписи и клиента.
Конвертация по цепочке: MS Office ≥2007 через COM → LibreOffice (soffice:
PATH, затем папки установки по умолчанию — общий поиск с чтением .doc,
parsers/text_extract._find_soffice) → собственный текстовый снимок через
PyMuPDF (вёрстка формы не воспроизводится, но содержимое — абзацы и таблицы
в порядке документа — и кириллица сохраняются полностью).

convert() называет способ («office» | «libreoffice» | «snapshot»): снимок —
не печатная форма, вызывающий говорит об этом пользователю (комплект
паспорта, кнопка PDF печатных форм; ПЛ-31, P8-53). to_pdf() — прежняя
обёртка, возвращает только путь.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

PDF_XLTYPE = 0        # xlTypePDF
WD_PDF = 17           # wdFormatPDF

METHOD_OFFICE = "office"
METHOD_LIBREOFFICE = "libreoffice"
METHOD_SNAPSHOT = "snapshot"

# отдельный профиль LibreOffice для конвертации в PDF: открытый у
# пользователя LibreOffice (и чтение .doc приёмом — свой профиль
# ecodoc_lo_profile, text_extract._soffice_to_txt) не мешает; замок — чтобы
# параллельные запросы сервера не делили один профиль
_LO_PROFILE_DIR = "ecodoc_lo_profile_pdf"
_LO_LOCK = threading.Lock()
_LO_TIMEOUT = 180

# текстовый снимок: A4, поля, кегль
_SNAP_MARGIN = 36.0
_SNAP_TOP = 40.0
_SNAP_SIZE = 9.0
_SNAP_LEAD = 1.45
_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def snapshot_note(src) -> str:
    """Пометка для пользователя: PDF — текстовый снимок, не печатная форма."""
    suf = Path(str(src or "")).suffix.lower() or ".docx"
    return (f"PDF — текстовый снимок без оформления формы (нет MS Office 2007+ и "
            f"LibreOffice): для подписи распечатайте {suf}")


def _find_cyr_font() -> str:
    """Найти системный TTF с кириллицей (для текстового PDF-снимка)."""
    windir = os.environ.get("WINDIR", r"C:\Windows")
    candidates = [Path(windir) / "Fonts" / n
                  for n in ("arial.ttf", "calibri.ttf", "tahoma.ttf",
                            "segoeui.ttf")]
    candidates += [Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
                   Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")]
    for c in candidates:
        if c.exists():
            return str(c)
    return ""


def _office_convert(src: Path, dst: Path) -> bool:
    try:
        import win32com.client  # pywin32
    except ImportError:
        return False
    src, dst = src.resolve(), dst.resolve()
    try:
        if src.suffix.lower() in (".xlsx", ".xls"):
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False        # без модальных диалогов (иначе висим)
            app.AutomationSecurity = 3       # msoAutomationSecurityForceDisable: без VBA
            try:
                wb = app.Workbooks.Open(str(src), UpdateLinks=0, ReadOnly=True)
                wb.ExportAsFixedFormat(PDF_XLTYPE, str(dst))
                wb.Close(False)
                wb = None
            finally:
                app.Quit()
                app = None
            return dst.exists()
        if src.suffix.lower() in (".docx", ".doc"):
            app = win32com.client.DispatchEx("Word.Application")
            app.Visible = False
            app.DisplayAlerts = 0            # wdAlertsNone
            app.AutomationSecurity = 3       # без исполнения макросов
            try:
                doc = app.Documents.Open(str(src), ReadOnly=True,
                                         AddToRecentFiles=False)
                doc.SaveAs(str(dst), FileFormat=WD_PDF)
                doc.Close(False)
                doc = None
            finally:
                app.Quit()
                app = None
            return dst.exists()
    except Exception:
        return False
    return False


def _find_soffice() -> str | None:
    """LibreOffice там, где он установлен: PATH, затем C:\\Program Files и
    Program Files (x86) — тот же поиск, что у чтения .doc (P8-53 шаг 1:
    раньше — только PATH, а установщик LibreOffice в PATH себя не пишет)."""
    from ecodoc.parsers.text_extract import _find_soffice as _find
    return _find()


def _soffice_convert(src: Path, dst: Path) -> bool:
    """PDF через LibreOffice (headless, отдельный профиль, замок). Результат
    пишется во временную папку и переносится в dst: в папке назначения не
    затирается посторонний «<имя исходника>.pdf»."""
    soffice = _find_soffice()
    if not soffice:
        return False
    src, dst = Path(src).resolve(), Path(dst)
    profile = Path(tempfile.gettempdir()) / _LO_PROFILE_DIR
    outdir = Path(tempfile.mkdtemp(prefix="ed_pdf_"))
    try:
        with _LO_LOCK:
            try:
                subprocess.run(
                    [soffice, f"-env:UserInstallation={profile.as_uri()}",
                     "--headless", "--norestore", "--convert-to", "pdf",
                     "--outdir", str(outdir), str(src)],
                    capture_output=True, timeout=_LO_TIMEOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (subprocess.SubprocessError, OSError):
                return False
        produced = outdir / (src.stem + ".pdf")
        if not produced.is_file() or not produced.stat().st_size:
            return False
        try:
            if dst.exists():
                dst.unlink()
            shutil.move(str(produced), str(dst))
        except OSError:
            return False
        return dst.exists()
    finally:
        shutil.rmtree(outdir, ignore_errors=True)


# ───────────────────────────── текстовый снимок ─────────────────────────────

def _docx_cell_text(cell) -> str:
    """Текст ячейки: её абзацы через пробел (вложенные таблицы — отдельно)."""
    return " ".join(t for t in (p.text.strip() for p in cell.paragraphs) if t)


def _docx_table_lines(table, indent: str = ""):
    """Строки таблицы: ячейки через « | »; объединённая по горизонтали ячейка
    — один раз, продолжение объединения по вертикали — пустое место (текст
    уже напечатан строкой выше); вложенные таблицы — после строки, с отступом."""
    prev: list = []
    for row in table.rows:
        seen: list = []
        parts: list[str] = []
        nested = []
        for cell in row.cells:
            tc = cell._tc
            if any(tc is s for s in seen):
                continue                      # gridSpan: та же ячейка ещё раз
            seen.append(tc)
            if any(tc is s for s in prev):
                parts.append("")              # vMerge: продолжение сверху
                continue
            parts.append(_docx_cell_text(cell))
            nested.extend(cell.tables)
        prev = seen
        while parts and not parts[-1]:
            parts.pop()
        if parts:
            yield indent + " | ".join(parts)
        for t in nested:
            yield from _docx_table_lines(t, indent + "    ")


def _docx_block_lines(parent, owner, indent: str = ""):
    """Абзацы и таблицы в порядке документа (как protocol_tables.from_docx:
    body.iterchildren); блоки элементов управления содержимым (w:sdt) —
    их содержимым."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in parent.iterchildren():
        tag = str(child.tag).rsplit("}", 1)[-1]
        if tag == "p":
            yield indent + Paragraph(child, owner).text
        elif tag == "tbl":
            yield from _docx_table_lines(Table(child, owner), indent)
        elif tag == "sdt":
            content = child.find(_W_NS + "sdtContent")
            if content is not None:
                yield from _docx_block_lines(content, owner, indent)


def _iter_lines(src: Path):
    """Содержимое xlsx/docx построчно (для текстового PDF-снимка)."""
    suf = src.suffix.lower()
    if suf in (".xlsx", ".xls"):
        import openpyxl
        wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
        for ws in wb.worksheets:
            if len(wb.worksheets) > 1:
                yield f"═══ Лист: {ws.title} ═══"
            for row in ws.iter_rows(values_only=True):
                cells = ["" if c is None else str(c) for c in row]
                while cells and not cells[-1]:
                    cells.pop()
                yield "  ".join(cells) if cells else ""
    elif suf == ".docx":
        import docx
        d = docx.Document(str(src))
        yield from _docx_block_lines(d.element.body, d)
    else:
        raise RuntimeError(f"снимок PDF не поддерживает {suf}")


def _wrap(line: str, width: float, measure) -> list[str]:
    """Перенос строки по ширине листа (measure(s) — ширина в пунктах): по
    словам, слово длиннее строки — по знакам; продолжение — с отступом
    исходной строки. Ничего не обрезается."""
    line = str(line or "").replace("\t", "    ").rstrip()
    if not line or measure(line) <= width:
        return [line]
    lead = re.match(r"\s*", line).group(0)
    words = line[len(lead):].split(" ")
    out: list[str] = []
    cur = lead
    for w in words:
        cand = (cur + " " + w) if cur.strip() else (cur + w)
        if measure(cand) <= width:
            cur = cand
            continue
        if cur.strip():
            out.append(cur)
            cur = lead + "  "
        # слово само не помещается — режется по знакам
        while measure(cur + w) > width and len(w) > 1:
            k = len(w)
            while k > 1 and measure(cur + w[:k]) > width:
                k -= 1
            out.append(cur + w[:k])
            w = w[k:]
            cur = lead + "  "
        cur = cur + w
    if cur.strip():
        out.append(cur)
    return out


def _fitz_snapshot(src: Path, dst: Path) -> bool:
    """Текстовый PDF-снимок средствами PyMuPDF — без Office вообще: все
    строки документа (абзацы, строки таблиц), длинные — с переносом."""
    try:
        import fitz
    except ImportError:
        return False
    font = _find_cyr_font()
    if not font:
        return False  # helv не умеет кириллицу — снимок был бы из «?»
    try:
        measure_font = fitz.Font(fontfile=font)
        doc = fitz.open()
        page = doc.new_page()  # A4
        width = page.rect.width - 2 * _SNAP_MARGIN
        y = _SNAP_TOP

        def measure(s: str) -> float:
            return measure_font.text_length(s, fontsize=_SNAP_SIZE)

        kwargs = {"fontname": "F0", "fontfile": font}
        for line in _iter_lines(src):
            for piece in _wrap(line, width, measure):
                if y > page.rect.height - _SNAP_MARGIN:
                    page = doc.new_page()
                    y = _SNAP_TOP
                if piece.strip():
                    page.insert_text((_SNAP_MARGIN, y), piece, fontsize=_SNAP_SIZE, **kwargs)
                y += _SNAP_SIZE * _SNAP_LEAD
        try:
            doc.subset_fonts()      # только нужные глифы: ~50 КБ вместо ~1 МБ шрифта
        except Exception:
            pass
        doc.save(str(dst), garbage=3, deflate=True)
        doc.close()
        return dst.exists()
    except Exception:
        return False


def convert(src: str | Path, dst: str | Path | None = None) -> tuple[Path, str]:
    """Сконвертировать .xlsx/.docx в PDF (рядом с исходником или в dst):
    (путь, способ), способ — «office» | «libreoffice» | «snapshot». Порядок
    прежний: Office → LibreOffice → снимок."""
    src = Path(src)
    if not src.exists():
        raise FileNotFoundError(src)
    dst = Path(dst) if dst else src.with_suffix(".pdf")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if _office_convert(src, dst):
        return dst, METHOD_OFFICE
    if _soffice_convert(src, dst):
        return dst, METHOD_LIBREOFFICE
    if _fitz_snapshot(src, dst):
        return dst, METHOD_SNAPSHOT
    raise RuntimeError(
        "Не удалось сконвертировать в PDF: нужен MS Office ≥2007 (pip install "
        "pywin32), LibreOffice (установлен в Program Files или soffice в PATH) "
        "или PyMuPDF для снимка.")


def to_pdf(src: str | Path, dst: str | Path | None = None) -> Path:
    """Сконвертировать .xlsx/.docx в PDF рядом с исходником (или в dst)."""
    return convert(src, dst)[0]


# настоящий to_pdf модуля: см. convert_using
NATIVE_TO_PDF = to_pdf


def convert_using(src: str | Path, dst: str | Path | None = None, conv=None) -> tuple[Path, str]:
    """(путь, способ) для вызывающих, которые раньше звали to_pdf: conv —
    свой конвертер (вернул путь — способ «», вернул (путь, способ) — как
    есть); без conv — to_pdf этого модуля: настоящий идёт через convert()
    (способ известен), подменённый (тестом) вызывается как есть."""
    fn = conv or globals()["to_pdf"]
    if fn is NATIVE_TO_PDF:
        return convert(src, dst)
    res = fn(src, dst) if dst is not None else fn(src)
    if isinstance(res, tuple) and len(res) == 2:
        return Path(res[0]), str(res[1] or "")
    return Path(res), ""
