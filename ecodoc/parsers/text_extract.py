"""Извлечение текста из приложенных документов: pdf / docx / doc / jpg / png.

Все «тяжёлые» библиотеки импортируются лениво, чтобы отсутствие, например,
Tesseract не ломало работу с PDF/DOCX.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path


class ExtractedDoc:
    def __init__(self, path: Path, text: str, pages: list[str], method: str,
                 page_kind: str = "page"):
        self.path = Path(path)
        self.text = text
        self.pages = pages
        self.method = method



        self.ocr_path: Path | None = None




        self.page_kind = page_kind

    def page_label(self, index: int) -> str:
        """Человекочитаемая подпись страницы (index — 1-based)."""
        total = len(self.pages) or 1
        if self.page_kind == "sheet":
            title = _sheet_title(self.pages[index - 1]) if 0 < index <= total else ""
            return f"лист «{title}»" if title else f"лист {index} из {total}"
        if self.page_kind == "block":
            return f"фрагмент {index} из {total}"
        return f"лист {index} из {total}"

    def __repr__(self) -> str:
        return f"<ExtractedDoc {self.path.name} method={self.method} chars={len(self.text)}>"


_SHEET_MARK = "═ Лист: "
_BLOCK_CHARS = 3000


def _sheet_title(page_text: str) -> str:
    head = page_text.lstrip().split("\n", 1)[0]
    if head.startswith(_SHEET_MARK):
        return head[len(_SHEET_MARK):].rstrip(" ═")
    return ""


def _split_sheets(text: str) -> list[str]:
    """Текст книги Excel → страницы по маркерам листов."""
    if _SHEET_MARK not in text:
        return [text]
    pages, cur = [], []
    for line in text.split("\n"):
        if line.startswith(_SHEET_MARK) and cur:
            pages.append("\n".join(cur))
            cur = []
        cur.append(line)
    if cur:
        pages.append("\n".join(cur))
    return pages or [text]


def _split_blocks(text: str, size: int = _BLOCK_CHARS) -> list[str]:
    """Сплошной текст → «фрагменты» по абзацам (не режем строки посередине)."""
    if len(text) <= size:
        return [text]
    blocks, cur = [], []
    length = 0
    for line in text.split("\n"):
        if length and length + len(line) + 1 > size:
            blocks.append("\n".join(cur))
            cur, length = [], 0
        cur.append(line)
        length += len(line) + 1
    if cur:
        blocks.append("\n".join(cur))
    return blocks or [text]


class UnreadableText(RuntimeError):
    """Текст извлечён, но это «кракозябры» (неверная кодировка / битый
    текстовый слой) — молча отдавать такой мусор в разбор нельзя."""




_RU_COMMON = set("оеаинтсрвлкмдпуяыьгзбчйхжшюцщэфъё")


_MOJIBAKE_RX = re.compile(
    "[\u0420\u0421][\u00a0-\u00bf\u0402\u0403\u0409-\u040f\u0452\u0453"
    "\u0459-\u045f\u2018-\u203a\u20ac\u2116\u2122\u0401\u0451\u0404\u0454"
    "\u0407\u0457\u0406\u0456\u0490\u0491\u0408\u0458\u0405\u0455\u040e\u045e]"
    "|[\u00d0\u00d1][\u0080-\u00ff\u2018-\u203a\u0152\u0153\u0160\u0161"
    "\u0178\u017d\u017e\u0192\u02c6\u02dc\u20ac\u2122]"
    "|[\u2568\u2564][\u2500-\u259f\u0400-\u045fA-Za-z]")
BAD_SHARE = 0.01
MOJIBAKE_SHARE = 0.10


def _ru_score(text: str) -> float:
    """Насколько текст похож на русский: частые строчные буквы — плюс;
    псевдографика, «�», заглавная после строчной внутри слова — минус."""
    if not text:
        return 0.0
    sample = text[:20000]
    good = sum(1 for ch in sample if ch in _RU_COMMON)
    bad = sum(1 for ch in sample if ch == "\ufffd" or "\u2500" <= ch <= "\u259f"
              or "\u0080" <= ch <= "\u00bf")
    mixed = len(re.findall(r"[а-яё][А-ЯЁ]", sample))
    return (good - 3.0 * bad - 2.0 * mixed) / max(1, len(sample))


def decode_bytes(raw: bytes) -> tuple[str, str]:
    """Байты текстового файла → (текст, кодировка). Порядок: BOM → строгий
    UTF-8 → лучшая из cp1251 / cp866 / koi8-r по доле кириллицы (LibreOffice
    «txt:Text» и блокнот Windows пишут в ANSI = cp1251, DOS-выгрузки — cp866)."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace"), "utf-16"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    best, best_enc, best_score = "", "", None
    for enc in ("cp1251", "cp866", "koi8-r"):
        text = raw.decode(enc, errors="replace")
        score = _ru_score(text)
        if best_score is None or score > best_score + 1e-9:
            best, best_enc, best_score = text, enc, score
    if best_score is not None and best_score > 0.05:
        return best, best_enc
    return raw.decode("utf-8", errors="replace"), "utf-8?"


def read_text_file(p: str | Path) -> str:
    """Текстовый файл в неизвестной кодировке → строка (см. decode_bytes)."""
    return decode_bytes(Path(p).read_bytes())[0]


def text_quality(text: str) -> dict:
    """{chars, bad_share, mojibake_share, ok, reason}: доля символа замены
    «�» и пар-«кракозябр» среди значимых (непробельных) символов."""
    body = re.sub(r"\s+", "", text or "")
    n = len(body)
    if n < 40:
        return {"chars": n, "bad_share": 0.0, "mojibake_share": 0.0, "ok": True,
                "reason": ""}
    bad = body.count("\ufffd") / n
    moj = 2.0 * len(_MOJIBAKE_RX.findall(body)) / n
    reason = ""
    if bad > BAD_SHARE:
        reason = f"{bad * 100:.0f} % символов не распознаны («�»)"
    elif moj > MOJIBAKE_SHARE:
        reason = f"неверная кодировка («кракозябры», {min(moj, 1.0) * 100:.0f} % текста)"
    return {"chars": n, "bad_share": round(bad, 4), "mojibake_share": round(moj, 4),
            "ok": not reason, "reason": reason}


def fix_mojibake(text: str) -> str:
    """UTF-8, прочитанный как cp1251 / cp1252 / latin-1 / cp866, — вернуть как
    было. Не получилось — исходная строка."""
    for enc in ("cp1251", "cp1252", "latin-1", "cp866"):
        try:
            fixed = text.encode(enc).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if text_quality(fixed)["ok"] and _ru_score(fixed) > _ru_score(text):
            return fixed
    return text


def extract(path: str | Path, ocr: bool = True) -> ExtractedDoc:
    """Текст документа + контроль качества для ВСЕХ форматов: «кракозябры»
    (неверная кодировка, битый текстовый слой) чинятся повторной попыткой
    другим способом, а если не вышло — UnreadableText («текст не читается»),
    а не молчаливый мусор (приёмочная проверка 19.09.2026: договор .doc ушёл в
    разбор как «������», стороны и реквизиты не нашлись)."""
    doc = _extract_raw(path, ocr=ocr)
    if doc.method.startswith("pdf-text") and doc.pages:

        return _repair_pdf_pages(Path(path), doc, ocr=ocr)
    q = text_quality(doc.text)
    if q["ok"]:
        return doc
    fixed = fix_mojibake(doc.text)
    if fixed != doc.text and text_quality(fixed)["ok"]:
        return ExtractedDoc(doc.path, fixed, [fix_mojibake(pg) for pg in doc.pages],
                            doc.method + "+recode", doc.page_kind)
    raise UnreadableText(
        f"текст не читается: {q['reason']} — пересохраните файл в PDF и "
        f"загрузите заново")



UNREADABLE_PAGES_SHARE = 0.5


def _repair_pdf_pages(path: Path, doc: ExtractedDoc, ocr: bool) -> ExtractedDoc:
    """Качество текстового слоя PDF — ПО СТРАНИЦАМ (ревью Opus, В11): раньше
    порог 1 % «�» считался на весь документ, и 300-страничный ООС с формулами
    на трёх листах целиком уходил на OCR (десятки минут) или отвергался.
    Теперь: плохой лист сначала перекодируется, затем распознаётся OCR только
    он; если OCR недоступен или не помог, лист остаётся как есть. UnreadableText
    — только когда нечитаема большая часть листов."""
    pages = list(doc.pages)
    bad = [i for i, pg in enumerate(pages) if not text_quality(pg)["ok"]]
    if not bad:
        return doc
    method = doc.method
    plain = doc.method == "pdf-text"
    still: list[int] = []
    for i in bad:
        fixed = fix_mojibake(pages[i])
        if fixed != pages[i] and text_quality(fixed)["ok"]:
            pages[i] = fixed
            method = "pdf-text+recode" if plain else method
        else:
            still.append(i)
    ocr_notes: list[str] = []
    if still and ocr:
        _notes_reset()
        try:
            got = _ocr_pdf_pages(path, still)
        except Exception:
            got = {}
        ocr_notes = _notes_take()
        for i, text in (got or {}).items():
            if text and text.strip() and text_quality(text)["ok"]:
                pages[i] = text
                still.remove(i)
                method = "pdf-text+ocr" if method in ("pdf-text", "pdf-text+recode") else method
    if still and len(still) > UNREADABLE_PAGES_SHARE * len(pages):
        q = text_quality(pages[still[0]])
        raise UnreadableText(
            f"текст не читается: {len(still)} из {len(pages)} листов нечитаемы "
            f"({q['reason']}) — пересохраните файл в PDF и загрузите заново")
    ed = ExtractedDoc(doc.path, "\n".join(pages), pages, method, doc.page_kind)

    for attr in ("ocr_path", "ocr_engine", "ocr_retry"):
        if getattr(doc, attr, None):
            setattr(ed, attr, getattr(doc, attr))
    notes = list(getattr(doc, "ocr_notes", None) or []) + [n for n in ocr_notes
                                                           if n not in (getattr(doc, "ocr_notes", None) or [])]
    if notes:
        ed.ocr_notes = notes
    return ed







_NOTES = threading.local()


def _notes_reset() -> None:
    _NOTES.items = []
    _NOTES.page = None


def _note(msg: str) -> None:
    items = getattr(_NOTES, "items", None)
    if items is None:
        items = _NOTES.items = []
    if msg and msg not in items:
        items.append(msg)


def _notes_take() -> list[str]:
    items = list(getattr(_NOTES, "items", None) or [])
    _NOTES.items = []
    _NOTES.page = None
    return items


def _fr_why() -> str:
    """Причина отказа FineReader в последней попытке этого потока ("" — не
    было попытки или он справился / не используется)."""
    try:
        from ecodoc.parsers import ocr_finereader
        return ocr_finereader.outcome_text(ocr_finereader.last_outcome())
    except Exception:
        return ""


def _pages_word(idx: list[int]) -> str:
    nums = ", ".join(str(i) for i in idx)
    return f"лист {nums}" if len(idx) == 1 else f"листы {nums}"


def _ocr_pdf_pages(path: Path, indexes: list[int]) -> dict[int, str]:
    """OCR только указанных листов PDF (индексы с нуля) → {индекс: текст}.
    FineReader (если используется) распознаёт документ целиком — результат
    в кэше, из него берутся нужные листы; иначе Tesseract постранично
    (400 dpi, psm из настроек). Отказ FineReader'а — пометка «… — использован Tesseract»."""
    import fitz

    out: dict[int, str] = {}
    fr = _finereader_pages(path)
    if fr is not None:
        pages, _ = fr
        for i in indexes:
            if 0 <= i < len(pages) and pages[i].strip():
                out[i] = pages[i]
        if out:
            return out
    fr_why = _fr_why()
    dpi, _psm = _tess_cfg()
    pdf = fitz.open(path)
    try:
        for i in indexes:
            if 0 <= i < len(pdf):
                _NOTES.page = i + 1
                pix = pdf[i].get_pixmap(dpi=dpi)
                out[i] = _ocr_pixmap(pix)
    finally:
        pdf.close()
        _NOTES.page = None
    if fr_why:
        got = [i + 1 for i in sorted(out) if (out[i] or "").strip()]
        _note(f"{fr_why} — {_pages_word(got)} распознан{'ы' if len(got) > 1 else ''} Tesseract"
              if got else f"{fr_why} — листы не распознаны")
    return out


def _extract_raw(path: str | Path, ocr: bool = True) -> ExtractedDoc:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        return _extract_pdf(p, ocr=ocr)
    if suffix in (".docx",):
        return _extract_docx(p)
    if suffix in (".doc",):
        return _extract_doc(p)
    if suffix in (".xlsx", ".xlsm"):
        return _extract_xlsx(p)
    if suffix in (".xls",):
        return _extract_xls(p)
    if suffix in (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"):
        return _extract_image(p)
    if suffix in (".txt", ".csv"):
        text = read_text_file(p)
        return ExtractedDoc(p, text, _split_blocks(text), "txt", "block")
    if suffix in (".xml",):
        return _extract_xml(p)
    if suffix in (".rtf",):
        return _extract_rtf(p)
    raise ValueError(f"Неподдерживаемый формат: {suffix}")


def _extract_xlsx(p: Path) -> ExtractedDoc:
    import openpyxl

    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    parts = []
    for ws in wb.worksheets:
        parts.append(f"═ Лист: {ws.title} ═")
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c not in (None, "")]
            if cells:
                parts.append("\t".join(cells))
    wb.close()
    text = "\n".join(parts)
    return ExtractedDoc(p, text, _split_sheets(text), "xlsx", "sheet")


def _extract_xls(p: Path) -> ExtractedDoc:
    import xlrd

    book = xlrd.open_workbook(str(p))
    parts = []
    for sh in book.sheets():
        parts.append(f"═ Лист: {sh.name} ═")
        for r in range(sh.nrows):
            cells = [str(sh.cell_value(r, c)) for c in range(sh.ncols)]
            cells = [c for c in cells if c not in ("", "0.0")]
            if cells:
                parts.append("\t".join(cells))
    text = "\n".join(parts)
    return ExtractedDoc(p, text, _split_sheets(text), "xls", "sheet")


def _extract_xml(p: Path) -> ExtractedDoc:
    raw = _read_xml(p)

    text = re.sub(r"<[^>]+>", " ", raw)
    text = re.sub(r"\s+", " ", text).strip()
    return ExtractedDoc(p, text or raw, _split_blocks(text or raw), "xml", "block")


def _read_xml(p: Path) -> str:
    """XML: кодировка из пролога (<?xml … encoding="windows-1251"?>), иначе
    автоопределение."""
    data = p.read_bytes()
    m = re.match(rb"""\s*<\?xml[^>]*encoding=["']([A-Za-z0-9_\-]+)["']""", data[:200])
    if m:
        try:
            return data.decode(m.group(1).decode("ascii"), errors="replace")
        except LookupError:
            pass
    return decode_bytes(data)[0]


def _extract_rtf(p: Path) -> ExtractedDoc:


    raw = read_text_file(p)
    try:
        from striprtf.striprtf import rtf_to_text
        text = rtf_to_text(raw)
    except ImportError:
        import re

        text = re.sub(r"\\[a-z]+-?\d* ?", " ", raw)
        text = re.sub(r"[{}]", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
    return ExtractedDoc(p, text, _split_blocks(text), "rtf", "block")







_OCR_DPI = 400
_TESS_PSM = 3
_TESS_TIMEOUT = 300


def _tess_cfg() -> tuple[int, int]:
    """(dpi, psm) Tesseract из настроек OCR; по умолчанию 400 dpi, psm 3."""
    try:
        from ecodoc.parsers import ocr_finereader
        st = ocr_finereader.load_settings()
        dpi = int(st.get("tesseract_dpi") or _OCR_DPI)
        psm = st.get("tesseract_psm")
        return dpi, int(_TESS_PSM if psm is None else psm)
    except Exception:
        return _OCR_DPI, _TESS_PSM























_SCAN_SHARE = 0.05



_INK_SHARE = 0.0005
_INK_DPI = 72
_INK_DARK = bytes(1 if v < 200 else 0 for v in range(256))


def _layer_has_text(layer: str) -> bool:
    """В текстовом слое листа есть текст — хотя бы одна буква или цифра.
    Пустой слой и слой из одних служебных знаков («•», «—», «□», «�») — лист
    без текста (скан)."""
    return any(ch.isalnum() for ch in (layer or ""))


def _page_beyond_layer(page) -> bool:
    """На листе PDF есть видимое содержимое, которого нет в текстовом слое:
    растровая картинка заметной площади (скан под слоем) либо тёмные точки вне
    строк слоя (текст в кривых, чертёж). Не удалось узнать — считаем, что
    есть: слой всё равно сохраняется, а содержимое листа не теряется."""
    try:
        import fitz
        rect = page.rect
        area = rect.get_area() or 1.0
        covered = 0.0
        for info in page.get_image_info():
            box = fitz.Rect(info.get("bbox") or (0, 0, 0, 0)) & rect
            if not box.is_empty:
                covered += box.get_area()
        if covered >= _SCAN_SHARE * area:
            return True
        pix = page.get_pixmap(dpi=_INK_DPI, colorspace=fitz.csGRAY, alpha=False)
        w, h, stride = pix.width, pix.height, pix.stride
        buf = bytearray(pix.samples)
        k, pad = _INK_DPI / 72.0, 2
        rot = page.rotation_matrix
        for word in page.get_text("words"):
            box = fitz.Rect(word[:4]) * rot
            x0, x1 = max(0, int(box.x0 * k) - pad), min(w, int(box.x1 * k) + pad + 1)
            y0, y1 = max(0, int(box.y0 * k) - pad), min(h, int(box.y1 * k) + pad + 1)
            if x1 > x0:
                blank = b"\xff" * (x1 - x0)
                for y in range(y0, y1):
                    buf[y * stride + x0:y * stride + x1] = blank
        return bytes(buf).translate(_INK_DARK).count(1) >= _INK_SHARE * w * h
    except Exception:
        return True


def _mask_layer(page, pix) -> str:
    """Закрыть белым на растре листа места текстового слоя — перед Tesseract:
    он прочитает только то, чего в слое нет, и сравнивать чтение со слоем не
    нужно (ревью Х-40, 13.11.2026: отсев «похожих на слой» строк чтения молча
    выбрасывал содержимое скана — «1,2», «12», «1.2» в таблице при номере листа
    «12» в слое). Закрываются рамки отрезков строк слоя, стоящих прямо
    (горизонтально или вертикально), с полем 1,5 пт. Строку под углом (водяной
    знак наискось: её рамка накрыла бы пол-листа) и отрезок с рамкой больше
    5 % листа не закрываем — пусть OCR прочитает лишнее, чем потеряется чужое.
    Возвращает текст слоя, который закрыть НЕ удалось (обычно «»): только его
    дословные повторы потом убираются из чтения (_split_layer_repeats)."""
    try:
        import fitz
        rect = page.rect
        kx, ky = pix.width / (rect.width or 1.0), pix.height / (rect.height or 1.0)
        rot = page.rotation_matrix
        white = [255] * pix.n
        frame = fitz.IRect(0, 0, pix.width, pix.height)
        limit = 0.05 * (rect.get_area() or 1.0)
        pad = 1.5
        left: list[str] = []
        for block in page.get_text("dict", flags=fitz.TEXTFLAGS_WORDS).get("blocks") or []:
            for line in block.get("lines") or []:
                spans = [s for s in line.get("spans") or [] if _layer_has_text(s.get("text") or "")]
                if not spans:
                    continue
                dx, dy = line.get("dir") or (1.0, 0.0)
                straight = min(abs(dx), abs(dy)) < 0.02
                for span in spans:
                    box = fitz.Rect(span["bbox"]) * rot
                    if not straight or box.get_area() > limit:
                        left.append(str(span.get("text") or "").strip())
                        continue
                    area = fitz.IRect(int((box.x0 - pad) * kx), int((box.y0 - pad) * ky),
                                      int((box.x1 + pad) * kx) + 1, int((box.y1 + pad) * ky) + 1) & frame
                    if not area.is_empty:
                        pix.set_rect(fitz.IRect(area.x0 + pix.x, area.y0 + pix.y,
                                                area.x1 + pix.x, area.y1 + pix.y), white)
        return "\n".join(left)
    except Exception:
        try:
            return page.get_text("text")
        except Exception:
            return ""


def _split_layer_repeats(layer: str, read: str) -> tuple[str, list[str]]:
    """ЭКО.DOC."""
    from collections import Counter

    def key(s: str) -> str:
        return " ".join((s or "").split()).casefold()

    rows = {key(row) for row in (layer or "").splitlines()} - {""}
    budget = Counter(w for row in (layer or "").splitlines() for w in key(row).split())
    out: list[str] = []
    dropped: list[str] = []
    for line in (read or "").splitlines():
        k = key(line)
        words = Counter(k.split())
        if k and (k in rows or len(words) == 1 and sum(words.values()) == 1) \
                and all(budget[w] >= n for w, n in words.items()):
            budget.subtract(words)
            dropped.append(line.strip())
            continue
        out.append(line.rstrip())
    rest = "\n".join(out).strip("\n")
    return (rest if _layer_has_text(rest) else ""), dropped


def _ocr_supplement(layer: str, read: str) -> str:
    """Что из чтения OCR добавить после текстового слоя листа (без дословных
    повторов слоя — _split_layer_repeats)."""
    return _split_layer_repeats(layer, read)[0]












_CONTENT_CHARS = 40
_PAGE_NO_LINE = re.compile(
    r"[-–—\s]*\d{1,4}[-–—\s]*"
    r"|(?:лист|стр(?:аница)?|с|л|page)\.?\s*№?\s*\d{1,4}(?:\s*(?:из|/|of)\s*\d{1,4})?"
    r"|\d{1,4}\s*(?:из|/)\s*\d{1,4}"
    r"|листов\s*\d{1,4}", re.I)










PAGE_OCR_MAX = 50


def _page_ocr_max() -> int:
    import os
    raw = (os.environ.get("ECODOC_PAGE_OCR_MAX") or "").strip()
    try:
        return int(raw) if raw else PAGE_OCR_MAX
    except ValueError:
        return PAGE_OCR_MAX


def _pages_span(idx: list[int]) -> str:
    """«3–7, 9, 12–14» — номера листов (с 1) отрезками."""
    out: list[str] = []
    for n in sorted(set(idx)):
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"{a}–{b}" if b > a else str(a) for a, b in out)


def _line_key(line: str) -> str:
    return " ".join((line or "").split()).casefold()


def _colontitles(pages: list[str]) -> set[str]:
    """Строки, повторяющиеся дословно (без учёта регистра и пробелов) на
    большинстве листов документа, — колонтитул/штамп; у документа короче трёх
    листов колонтитула не ищем."""
    if len(pages) < 3:
        return set()
    from collections import Counter
    seen = Counter()
    for page in pages:
        seen.update({_line_key(ln) for ln in (page or "").splitlines()} - {""})
    need = max(3, (len(pages) + 1) // 2)
    return {k for k, n in seen.items() if n >= need}


def _content_chars(layer: str, colontitles: set[str] = frozenset()) -> int:
    """Знаков содержательного текста в слое листа: без пробелов, без строк —
    номеров листа («217», «Лист 3», «стр. 3 из 30») и колонтитула."""
    n = 0
    for ln in (layer or "").splitlines():
        key = _line_key(ln)
        if not key or key in colontitles or _PAGE_NO_LINE.fullmatch(key):
            continue
        n += len(key.replace(" ", ""))
    return n


def _bare_pages(pages: list[str]) -> list[int]:
    """Листы (индексы с нуля) без содержательного текста в текстовом слое —
    кандидаты в OCR. Документ, где во всём тексте меньше 40 знаков (прежний
    порог на документ), даёт все свои листы — как раньше."""
    tops = _colontitles(pages)
    return [i for i, layer in enumerate(pages) if _content_chars(layer, tops) < _CONTENT_CHARS]


def _subset_pdf(src_doc, indexes: list[int], src: Path):
    """Временный PDF только из листов indexes (по порядку) — FineReader'у,
    чтобы ради нескольких листов-сканов не распознавать весь том (300 листов
    ООС — десятки минут). Возвращает (папка, путь) или None."""
    import tempfile

    import fitz
    try:
        tmpdir = Path(tempfile.mkdtemp(prefix="ecodoc_pages_"))
        out = fitz.open()
        for i in indexes:
            out.insert_pdf(src_doc, from_page=i, to_page=i)
        name = f"{src.stem} (листы {', '.join(str(i + 1) for i in indexes)})"[:120]
        path = tmpdir / (name + ".pdf")
        out.save(str(path), garbage=3, deflate=True, no_new_id=True)
        out.close()
        return tmpdir, path
    except Exception:
        return None


def _finereader_subset(src_doc, indexes: list[int], src: Path):
    """FineReader только по листам indexes документа src_doc → (([текст листа
    документа…] — пусто на прочих листах, None), причина отказа «» ) или (None,
    причина отказа FineReader'а / «» — не пробовали). Searchable PDF у
    подмножества своей нумерации листов — ocr_path документа не задаётся
    (таблицы протоколов по нему искались бы не на тех листах). Кэш FineReader —
    по содержимому временного PDF (сохраняется без случайного ID)."""
    part = _subset_pdf(src_doc, indexes, src)
    if part is None:
        return None, ""
    tmpdir, path = part
    try:
        got = _finereader_pages(path)
    finally:
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)
    if got is None:
        return None, _fr_why()
    if len(got[0]) != len(indexes):
        return None, f"FineReader вернул {len(got[0])} листов из {len(indexes)}"
    texts = [""] * len(src_doc)
    for k, i in enumerate(indexes):
        texts[i] = got[0][k]
    return (texts, None), ""


def _extract_pdf(p: Path, ocr: bool, force_ocr: bool = False) -> ExtractedDoc:
    import fitz

    doc = fitz.open(p)
    pages = [page.get_text("text") for page in doc]
    text = "\n".join(pages)
    method = "pdf-text"
    ocr_path = None
    notes: list[str] = []
    engine = ""
    fr_fail = None









    keep: set[int] = set()
    need: list[int] = []
    subset: list[int] = []
    over_note = ""
    if ocr:
        if force_ocr:
            need = list(range(len(pages)))
        else:
            keep = {i for i, layer in enumerate(pages) if _layer_has_text(layer)}
            bare = _bare_pages(pages)
            need = [i for i in bare if i not in keep or _page_beyond_layer(doc[i])]


            if need and len(bare) < len(pages):
                cap = _page_ocr_max()
                if cap > 0 and len(need) > cap:
                    over = [i + 1 for i in need[cap:]]
                    need = need[:cap]
                    over_note = (f"листы {_pages_span(over)} (без содержательного текста) не распознаны: предел "
                                 f"{cap} листов распознавания на документ с текстовым слоем — распознайте "
                                 "документ целиком командой OCR (предел — ECODOC_PAGE_OCR_MAX)")
                subset = need
    if need:



        _notes_reset()
        if subset:
            fr, fr_why = _finereader_subset(doc, subset, p)
        else:
            fr = _finereader_pages(p)
            fr_why = _fr_why()
        fr_fail = _fr_fail_info() if fr is None and fr_why else None
        read: dict[int, str] = {}
        unmasked: dict[int, str] = {}
        if fr is not None and len(fr[0]) == len(doc):
            read = {i: fr[0][i] for i in need}
            ocr_path = fr[1]
            method = "pdf-ocr-finereader"
            engine = "finereader"
        else:
            if fr is not None:
                fr_why = f"FineReader вернул {len(fr[0])} листов из {len(doc)}"
            dpi, _psm = _tess_cfg()
            try:
                for i in need:
                    _NOTES.page = i + 1
                    pix = doc[i].get_pixmap(dpi=dpi)
                    if i in keep:
                        unmasked[i] = _mask_layer(doc[i], pix)
                    read[i] = _ocr_pixmap(pix)
            except RuntimeError as e:
                doc.close()
                _notes_take()
                if fr_why:
                    raise RuntimeError(f"{fr_why}; {e}") from e
                raise
            finally:
                _NOTES.page = None
            method = "pdf-ocr"
            engine = "tesseract"
        added: list[int] = []
        repeats: list[str] = []
        for i in need:
            if i not in keep:
                pages[i] = read.get(i) or ""
                continue



            extra, dropped = _split_layer_repeats(unmasked.get(i, pages[i]), read.get(i) or "")
            if dropped:
                repeats.append(f"лист {i + 1}: из распознанного убраны строки, дословно повторяющие "
                               "текстовый слой: " + ", ".join(f"«{d}»" for d in dropped))
            if extra:
                pages[i] = pages[i] + ("" if pages[i].endswith("\n") else "\n") + extra + "\n"
                added.append(i + 1)
        if keep:

            method = method.replace("pdf-ocr", "pdf-text+ocr", 1)
        text = "\n".join(pages)
        notes = _notes_take()
        if engine == "tesseract" and fr_why:
            got = any((read.get(i) or "").strip() for i in need)
            notes.insert(0, f"{fr_why} — использован Tesseract" if got
                         else f"{fr_why} — Tesseract тоже не распознал ни одного листа")
        if added:
            notes.append(f"{_pages_word(added)}: текстовый слой сохранён, распознанное с картинки листа "
                         "добавлено после него (числа и реквизиты слоя — из слоя)")
        notes.extend(repeats)
        if over_note:
            notes.append(over_note)
    doc.close()
    ed = ExtractedDoc(p, text, pages, method)
    ed.ocr_path = ocr_path
    if notes:
        ed.ocr_notes = notes
    if engine:
        ed.ocr_engine = engine
    if engine == "tesseract" and fr_fail:
        ed.ocr_retry = fr_fail
    return ed


def _fr_fail_info() -> dict | None:
    """Отказ FineReader'а в последней попытке этого потока — копия
    ocr_finereader.last_outcome() (status, at, retry_at, timeout…) или None
    (справился, не используется, не пробовал). Скан, прочитанный вместо него
    Tesseract'ом, получает ExtractedDoc.ocr_retry и остаётся в приёме
    площадки: иначе обещанный в отчёте повтор FineReader'а невозможен —
    исходник удалён, а повторная загрузка того же файла — «дубль» (ревью X1, R3)."""
    try:
        from ecodoc.parsers import ocr_finereader
        info = ocr_finereader.last_outcome()
        if ocr_finereader.outcome_text(info):
            return dict(info)
    except Exception:
        pass
    return None


def _finereader_pages(path: Path):
    """([текст листа…], searchable PDF) от FineReader или None (не установлен,
    выключен, сбой — причина в ocr_finereader.last_outcome()). Ошибки модуля
    не должны ронять приём документа."""
    try:
        from ecodoc.parsers import ocr_finereader
        ocr_finereader.clear_outcome()
        return ocr_finereader.ocr_pdf_pages(path)
    except Exception:
        return None


def _extract_docx(p: Path) -> ExtractedDoc:
    from docx import Document

    d = Document(str(p))
    parts = [par.text for par in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text for cell in row.cells))
    text = "\n".join(parts)
    return ExtractedDoc(p, text, _split_blocks(text), "docx", "block")


def _extract_doc(p: Path) -> ExtractedDoc:
    """Старый .doc. Порядок: LibreOffice (без окон, с явной кодировкой UTF-8) →
    Word COM под таймером. Раньше первым шёл Word, а он в фоновом запуске
    зависал (>120 с), и запасной путь LibreOffice читал txt в неверной
    кодировке — договор превращался в «������» (приёмочная проверка 19.09.2026).
    Файл копируем в КОРОТКИЙ путь — Word не открывает файлы с длинным путём
    (>~218 симв.), а папки площадок у нас называются полным адресом."""
    import os
    import shutil
    import tempfile

    short = Path(tempfile.gettempdir()) / f"ed_{os.getpid()}_{abs(hash(str(p))) % 1000000}.doc"
    try:
        shutil.copy2(p, short)
    except OSError:
        short = p
    errors: list[str] = []
    try:
        txt = _soffice_to_txt(short)
        if txt is not None and txt.strip() and text_quality(txt)["ok"]:
            return ExtractedDoc(p, txt, _split_blocks(txt), "doc-soffice", "block")
        if txt is not None and txt.strip():
            errors.append("LibreOffice: " + text_quality(txt)["reason"])
        try:
            text = _word_com_text(short)
        except Exception as com_exc:
            errors.append(f"Word: {com_exc}")
            text = None
        if text is not None:
            return ExtractedDoc(p, text, _split_blocks(text), "doc-com", "block")
        if txt is not None and txt.strip():


            return ExtractedDoc(p, txt, _split_blocks(txt), "doc-soffice", "block")
        raise RuntimeError(
            f"Не удалось прочитать .doc ({'; '.join(errors) or 'нет Word и LibreOffice'}). "
            f"Сконвертируйте {p.name} в .docx или .pdf.")
    finally:
        if short != p:
            try:
                short.unlink()
            except OSError:
                pass


_WORD_TIMEOUT = 90


def _word_com_text(src: Path) -> str:
    """Текст .doc через Word COM — в отдельном потоке под таймером: зависший
    Word (скрытый диалог) не должен останавливать приём документов."""
    import threading

    import win32com.client

    from uuid import uuid4

    box: dict = {}
    marker = "EcoDoc-" + uuid4().hex

    def work():


        try:
            import pythoncom
            pythoncom.CoInitialize()
            inited = True
        except Exception:
            inited = False
        try:
            word = win32com.client.DispatchEx("Word.Application")
            if (word.Visible or word.Documents.Count or word.ProtectedViewWindows.Count
                    or not _new_winword_pids(before, _winword_pids())):
                raise RuntimeError("Не удалось запустить отдельный экземпляр Word")



            word.Caption = marker
            try:
                word.DisplayAlerts = False
                word.AutomationSecurity = 3
                doc = word.Documents.Open(str(src), ReadOnly=True,
                                          AddToRecentFiles=False,
                                          ConfirmConversions=False)
                if doc is None:
                    raise RuntimeError("Word не открыл копию документа (Documents.Open вернул null)")
                try:
                    box["text"] = doc.Content.Text
                finally:
                    doc.Close(False)
            finally:
                if (not word.Visible and word.Caption == marker and not word.Documents.Count
                        and not word.ProtectedViewWindows.Count):
                    word.Quit()
        except Exception as e:
            box["error"] = e
        finally:
            if inited:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass

    before = _winword_pids()
    if before is None:
        raise RuntimeError("Не удалось проверить запущенные экземпляры Word")
    t = threading.Thread(target=work, daemon=True, name="ecodoc-word-com")
    t.start()
    t.join(_WORD_TIMEOUT)
    if t.is_alive():
        killed = _kill_pids(_new_winword_pids(before, _winword_pids()), marker=marker)
        detail = ("скрытый экземпляр завершён" if killed else
                  "принадлежность скрытого окна не подтверждена, процессы не завершались")
        raise TimeoutError(f"Word не ответил за {_WORD_TIMEOUT} с — {detail}")
    if "error" in box:
        raise box["error"]
    return str(box.get("text") or "")


def _winword_pids() -> set[int] | None:
    """Снимок WINWORD.EXE. При отказе tasklist не выдаём его за пустой."""
    import subprocess
    import sys
    if not sys.platform.startswith("win"):
        return None
    try:


        res = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH", "/FI", "IMAGENAME eq WINWORD.EXE"],
            capture_output=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (subprocess.SubprocessError, OSError):
        return None
    if res.returncode or not res.stdout:
        return None
    return {int(pid) for pid in re.findall(rb'^"WINWORD\.EXE","(\d+)"', res.stdout, re.I | re.M)}


def _new_winword_pids(before: set[int] | None, after: set[int] | None) -> set[int]:
    if before is None or after is None:
        return set()
    return after - before


def _marked_word_pid(pids: set[int], marker: str) -> int | None:
    """Только скрытый Word с одноразовой меткой этого вызова в заголовке."""
    import win32gui
    import win32process

    marked: set[int] = set()
    blocked: set[int] = set()

    def inspect(hwnd, _):
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        if pid not in pids:
            return


        if win32gui.IsWindowVisible(hwnd):
            blocked.add(pid)
        elif win32gui.GetClassName(hwnd) == "OpusApp":
            if win32gui.GetWindowText(hwnd).endswith(marker):
                marked.add(pid)
            else:
                blocked.add(pid)

    win32gui.EnumWindows(inspect, None)
    if len(marked) == 1 and not (marked & blocked):
        return next(iter(marked))
    return None


def _kill_pids(pids, *, marker: str) -> bool:
    """Новое время запуска недостаточно. Подтверждаем окно и держим дескриптор
    от повторной проверки до завершения, исключая переиспользование PID."""
    if not pids or not re.fullmatch(r"EcoDoc-[0-9a-f]{32}", marker):
        return False
    try:
        import win32api
        import win32con
        candidates = set(map(int, pids))
        pid = _marked_word_pid(candidates, marker)
        if pid is None:
            return False
        handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, pid)
        try:
            if _marked_word_pid(candidates, marker) != pid:
                return False
            win32api.TerminateProcess(handle, 1)
            return True
        finally:
            handle.Close()
    except Exception:
        return False


_SOFFICE_LOCK = None


def _find_soffice() -> str | None:
    import shutil

    soffice = shutil.which("soffice") or shutil.which("soffice.exe")
    if soffice:
        return soffice
    for c in (r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if Path(c).exists():
            return c
    return None


def _soffice_to_txt(src: Path) -> str | None:
    """Конвертировать .doc/.rtf в текст через LibreOffice, если он установлен.

    Фильтр «Text (encoded)» с явным UTF8: простой «txt:Text» пишет файл в
    ANSI (cp1251), и чтение его как UTF-8 давало «������». На случай старой
    сборки, не знающей параметра, результат всё равно декодируется с
    автоопределением (decode_bytes: utf-8 → cp1251 → cp866). Отдельный профиль
    — чтобы открытый у пользователя LibreOffice не мешал; замок — чтобы
    параллельные потоки приёма не делили один профиль."""
    import subprocess
    import tempfile
    import threading

    global _SOFFICE_LOCK
    soffice = _find_soffice()
    if not soffice:
        return None
    if _SOFFICE_LOCK is None:
        _SOFFICE_LOCK = threading.Lock()
    profile = Path(tempfile.gettempdir()) / "ecodoc_lo_profile"
    outdir = Path(tempfile.mkdtemp(prefix="ed_txt_"))
    try:
        with _SOFFICE_LOCK:
            for conv in ("txt:Text (encoded):UTF8", "txt:Text"):
                try:
                    subprocess.run(
                        [soffice, f"-env:UserInstallation={profile.as_uri()}",
                         "--headless", "--norestore", "--convert-to", conv,
                         "--outdir", str(outdir), str(src)],
                        capture_output=True, timeout=180)
                except (subprocess.SubprocessError, OSError):
                    continue
                produced = outdir / (src.stem + ".txt")
                if produced.exists() and produced.stat().st_size:
                    text, _enc = decode_bytes(produced.read_bytes())
                    return text.lstrip("\ufeff")
    finally:
        import shutil as _sh
        _sh.rmtree(outdir, ignore_errors=True)
    return None


def _extract_image(p: Path) -> ExtractedDoc:
    """Фото/скан-картинка (jpg/png/tif/bmp). FineReader распознаёт её в
    searchable PDF (как скан PDF, ревизия В12): текст — из его текстового
    слоя, а ExtractedDoc.ocr_path указывает на этот PDF — таблицы протоколов
    читаются из него (protocol_tables.extract), а не Tesseract'ом по картинке.
    Без FineReader / при его отказе — Tesseract с пометкой о причине."""
    from PIL import Image

    _notes_reset()
    fr = _finereader_pages(p)
    if fr is not None and any((t or "").strip() for t in fr[0]):
        pages, pdf = list(fr[0]), fr[1]
        ed = ExtractedDoc(p, "\n".join(pages), pages, "ocr-finereader")
        ed.ocr_path = pdf
        ed.ocr_engine = "finereader"
        _notes_take()
        return ed
    fr_why = _fr_why()
    fr_fail = _fr_fail_info()
    with Image.open(p) as img:
        img.load()
        dpi = img.info.get("dpi")
        text = _ocr_image(img, dpi=(dpi[0] if isinstance(dpi, tuple) and dpi and dpi[0] else None))
    notes = _notes_take()
    if fr_why:
        notes.insert(0, f"{fr_why} — использован Tesseract" if text.strip()
                     else f"{fr_why} — Tesseract тоже не распознал текст")
    ed = ExtractedDoc(p, text, [text], "ocr")
    ed.ocr_engine = "tesseract"
    if notes:
        ed.ocr_notes = notes
    if fr_fail:
        ed.ocr_retry = fr_fail
    return ed


_TESS_READY = None


def _setup_tesseract():
    """Найти tesseract.exe где угодно и настроить pytesseract.

    Возвращает язык внешнего движка, обозначение встроенного или None.
    """
    global _TESS_READY
    if _TESS_READY is not None:
        return _TESS_READY
    import os
    import shutil

    try:
        import pytesseract
    except ImportError:
        from . import embedded_ocr
        return embedded_ocr.ENGINE if embedded_ocr.available() else None

    cmd = shutil.which("tesseract")
    if not cmd:
        for c in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                  r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
                  os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
                  os.path.expandvars(r"%LOCALAPPDATA%\Tesseract-OCR\tesseract.exe")):
            if Path(c).exists():
                cmd = c
                break
    if not cmd:
        from . import embedded_ocr
        return embedded_ocr.ENGINE if embedded_ocr.available() else None
    pytesseract.pytesseract.tesseract_cmd = cmd


    user_td = Path(os.path.expandvars(r"%LOCALAPPDATA%\EcoDoc\tessdata"))
    if (user_td / "rus.traineddata").exists():
        os.environ["TESSDATA_PREFIX"] = str(user_td)
        _tessdata_pdf_support(Path(cmd).parent / "tessdata", user_td)
    try:
        langs = pytesseract.get_languages(config="")
    except Exception:
        langs = []
    if "rus" not in langs:
        from . import embedded_ocr
        if embedded_ocr.available():
            return embedded_ocr.ENGINE
    _TESS_READY = ("rus+eng" if "eng" in langs else "rus") if "rus" in langs else "eng"
    return _TESS_READY


def _tess_config(dpi=None) -> str:
    """Ключи Tesseract: psm из настроек (по умолчанию 3) и разрешение листа,
    если оно известно и осмысленно (рендер PDF, скан ≥ 150 dpi): без --dpi
    Tesseract считал рендер 70 dpi и читал таблицы хуже (замер 06.11)."""
    _dpi, psm = _tess_cfg()
    cfg = f"--psm {int(psm)}"
    try:
        if dpi and float(dpi) >= 150:
            cfg += f" --dpi {int(round(float(dpi)))}"
    except (TypeError, ValueError):
        pass
    return cfg


def _tess_fail_note(e: Exception) -> None:
    """Пометка о листе, который Tesseract не распознал (тайм-аут/ошибка) —
    раньше лист молча становился пустым."""
    page = getattr(_NOTES, "page", None)
    where = f"лист {page} не распознан" if page else "текст не распознан"
    if "timeout" in str(e).lower():
        _note(f"{where} — Tesseract не успел за {_TESS_TIMEOUT} с")
    else:
        _note(f"{where} — ошибка Tesseract ({str(e).strip()[:80]})")


def _tessdata_pdf_support(src_td: Path, user_td: Path) -> None:
    """PDF с текстовым слоем Tesseract (Сервис → «Распознать сканы», движок
    Tesseract) строит его рендерер: нужны pdf.ttf и configs/pdf в папке
    TESSDATA_PREFIX. Своя папка с русским языком (%LOCALAPPDATA%\\EcoDoc\\
    tessdata) их не содержала — Tesseract не писал PDF («No such file …
    tess_*.pdf», проверка GUI 06.11.2026). Недостающие файлы берутся из
    tessdata установленного Tesseract (крошечные, один раз)."""
    import shutil
    for rel in ("pdf.ttf", "configs/pdf"):
        dst = user_td / rel
        src = src_td / rel
        if dst.exists() or not src.is_file():
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
        except OSError:
            pass


def _ocr_image(img, dpi=None) -> str:
    lang = _setup_tesseract()
    if lang is None:
        raise RuntimeError(
            "Tesseract-OCR не установлен — сканы и фото не распознаются. "
            "Установите его (в установщике ЭКО.DOC это делается автоматически) "
            "или скачайте: https://github.com/UB-Mannheim/tesseract/wiki")
    from . import embedded_ocr

    def read_image(image, options):
        if lang == embedded_ocr.ENGINE:
            return embedded_ocr.recognize(image, options, timeout=_TESS_TIMEOUT)
        import pytesseract
        return pytesseract.image_to_string(image, lang=lang, config=options, timeout=_TESS_TIMEOUT)

    if lang == "eng":
        _note("Tesseract без русского языка (rus.traineddata не найден) — кириллица "
              "не распознаётся; установите русский язык Tesseract")
    config = _tess_config(dpi)
    try:


        text = read_image(img, config)
    except RuntimeError as e:
        _tess_fail_note(e)
        return ""








    if _cyr_ratio(text) < 0.35:
        probe, pdpi = _probe_image(img, dpi)
        pcfg = _tess_config(pdpi)

        def _small(im) -> str:
            try:
                return read_image(im, pcfg)
            except RuntimeError:
                return ""

        base_score = _cyr_ratio(_small(probe)) if probe is not img else _cyr_ratio(text)
        best_angle, best_score = 0, base_score





        suggested = [] if lang == embedded_ocr.ENGINE else _osd_angles(probe)
        angles = suggested + ([] if base_score >= 0.35 else [90, 270, 180])
        for angle in dict.fromkeys(angles):
            sc = _cyr_ratio(_small(probe.rotate(angle, expand=True)))
            if sc > best_score + 0.1:
                best_angle, best_score = angle, sc
            if best_score >= 0.6:
                break
        if best_angle:
            try:
                text = read_image(img.rotate(best_angle, expand=True), config)
            except RuntimeError as e:
                _tess_fail_note(e)
    return text


def _probe_image(img, dpi=None):
    """Уменьшенная копия листа (~150 dpi, длинная сторона ≤ 1800 px) для
    перебора поворотов; (копия, её dpi или None). Маленький лист — сам."""
    try:
        w, h = img.size
        scale = 1.0
        if dpi and float(dpi) > 150:
            scale = 150.0 / float(dpi)
        scale = min(scale, 1800.0 / max(w, h)) if max(w, h) > 1800 else scale
        if scale >= 0.95:
            return img, dpi
        small = img.resize((max(1, int(w * scale)), max(1, int(h * scale))))
        return small, (round(float(dpi) * scale) if dpi else None)
    except Exception:
        return img, dpi


def _cyr_ratio(text: str) -> float:
    """Доля «нормальных» слов (кириллица/цифры) среди слов текста."""
    import re
    words = re.findall(r"\S+", text or "")
    if len(words) < 8:
        return 0.0 if not words else 1.0
    good = sum(1 for w in words if re.fullmatch(r"[А-Яа-яЁё]{2,}[.,;:)»]*|\d[\d.,]*%?", w))
    return good / len(words)


def _osd_angles(img) -> list[int]:
    """Угол поворота по Tesseract OSD (если получилось), иначе пусто. OSD
    пишет «Rotate: N» — на сколько повернуть ПО часовой стрелке, а
    PIL.Image.rotate(угол) вертит ПРОТИВ часовой: угол для PIL = 360 − N
    (раньше брался N — лист «лёжа» поворачивался не в ту сторону; проверено
    06.11 на листе 8 пакета протоколов № N: PIL 270 — 6 чисел таблицы, PIL 90 — ни одного)."""
    try:
        import pytesseract
        osd = pytesseract.image_to_osd(img, timeout=60)
        import re
        m = re.search(r"Rotate: (\d+)", osd)
        angle = int(m.group(1)) if m else 0
        return [(360 - angle) % 360] if angle in (90, 180, 270) else []
    except Exception:
        return []


def _ocr_pixmap(pix) -> str:
    from io import BytesIO

    from PIL import Image

    img = Image.open(BytesIO(pix.tobytes("png")))
    return _ocr_image(img, dpi=getattr(pix, "xres", None))


def tesseract_to_file(src, fmt: str, dst) -> dict:
    """Распознать скан Tesseract'ом в файл (Сервис → «Распознать сканы»,
    движок Tesseract или отказ FineReader'а при «авто»): pdf — PDF с текстовым
    слоем Tesseract (лист за листом, 400 dpi, psm из настроек), txt — текст по листам;
    .docx Tesseract не делает. {"ok", "note", "pages", "failed": [листы]}."""
    import fitz

    src, dst = Path(src), Path(dst)
    fmt = str(fmt or "pdf").lower().lstrip(".")
    res = {"ok": False, "note": "", "pages": 0, "failed": []}
    if fmt == "docx":
        res["note"] = "Tesseract не делает .docx — выберите «PDF с текстовым слоем» или «текст (.txt)»"
        return res
    if fmt not in ("pdf", "txt"):
        raise ValueError(f"формат OCR не поддерживается: {fmt}")
    if not src.is_file():
        res["note"] = "файла нет"
        return res
    lang = _setup_tesseract()
    if lang is None:
        res["note"] = "Tesseract-OCR не установлен — файл не распознан"
        return res
    import io

    from . import embedded_ocr
    from PIL import Image, ImageSequence

    dpi_cfg, _psm = _tess_cfg()

    def frames():
        """(картинка, dpi или None, всего листов) — по одному листу: 400 dpi
        × 37 листов целиком в памяти не держим."""
        if src.suffix.lower() == ".pdf":
            with fitz.open(src) as pdf:
                n = len(pdf)
                for page in pdf:
                    pix = page.get_pixmap(dpi=dpi_cfg)
                    yield Image.open(io.BytesIO(pix.tobytes("png"))), dpi_cfg, n
        else:
            with Image.open(src) as im:
                d = im.info.get("dpi")
                d = d[0] if isinstance(d, tuple) and d else None
                n = int(getattr(im, "n_frames", 1) or 1)
                for frame in ImageSequence.Iterator(im):
                    yield frame.convert("RGB"), d, n

    _notes_reset()
    texts: list[str] = []
    out_pdf = fitz.open() if fmt == "pdf" else None
    try:
        for i, (img, d, n) in enumerate(frames(), 1):
            res["pages"] = n
            _NOTES.page = i if n > 1 else None
            if fmt == "txt":
                before = len(getattr(_NOTES, "items", None) or [])
                texts.append(_ocr_image(img, dpi=d))
                if any("не распознан" in x for x in (_NOTES.items or [])[before:]):
                    res["failed"].append(i)
                continue
            try:
                if lang == embedded_ocr.ENGINE:
                    data = embedded_ocr.recognize(img, _tess_config(d), "pdf", _TESS_TIMEOUT)
                else:
                    import pytesseract
                    data = pytesseract.image_to_pdf_or_hocr(img, lang=lang, extension="pdf",
                                                            config=_tess_config(d), timeout=_TESS_TIMEOUT)
                with fitz.open(stream=data, filetype="pdf") as one:
                    out_pdf.insert_pdf(one)
            except (RuntimeError, OSError, ValueError) as e:
                _tess_fail_note(e)
                res["failed"].append(i)

                w, h = img.size
                scale = 72.0 / float(d or dpi_cfg)
                pg = out_pdf.new_page(width=w * scale, height=h * scale)
                buf = io.BytesIO()
                img.convert("RGB").save(buf, "JPEG", quality=70)
                pg.insert_image(pg.rect, stream=buf.getvalue())
        if fmt == "txt":
            if len(texts) > 1:
                body = "".join(f"── лист {i} из {len(texts)} ──\n{t.rstrip()}\n\n"
                               for i, t in enumerate(texts, 1))
            else:
                body = (texts[0] if texts else "")
            dst.write_text(body, encoding="utf-8")
        elif len(out_pdf):
            out_pdf.save(str(dst), garbage=3, deflate=True)
    finally:
        _NOTES.page = None
        if out_pdf is not None:
            out_pdf.close()
    notes = _notes_take()
    total = max(1, int(res["pages"] or 0))
    res["ok"] = dst.is_file() and dst.stat().st_size > 0 and len(res["failed"]) < total
    res["note"] = "; ".join(notes)
    return res
