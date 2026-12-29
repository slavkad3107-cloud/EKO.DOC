
"""ЭКО.DOC."""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

FONT = "Times New Roman"
FONT_PT = 12
A4 = (21.0, 29.7)


MARGINS = (3.0, 1.5, 2.0, 2.0)
HEADING_PT = {1: 14, 2: 13, 3: 12}
REQ = "[требуется"
DRAFT_PREFIX = "ЧЕРНОВИК_"
DRAFT_MARK = "ЧЕРНОВИК"

_MARK_RX = re.compile(r"\[(?:требуется|заполняется|ФИО|Ф\.И\.О\.)(?:[^\[\]]|\[[^\[\]]*\])*\]")
_FIO_RX = re.compile(r"\[(?:ФИО|Ф\.И\.О\.)\]")
_NUM_RX = re.compile(r"[-+]?\d+(?:[.,]\d+)?")



_SMALL_MIN_DIGITS = 3


_DD_RX = re.compile(r"—\s+—")
_TAIL_DASH_RX = re.compile(r"([.!?])\s+—\s*$")


_PCT_DOT_RX = re.compile(r"(?<![\d.,])(\d+)\.(\d+)(?=\s*%)")
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"




def _margins(margins) -> tuple[float, float, float, float] | None:
    """(левое, правое, верхнее, нижнее) см из кортежа/списка или словаря
    {left, right, top, bottom}; None — не трогать."""
    if margins is None:
        return None
    if isinstance(margins, dict):
        base = dict(zip(("left", "right", "top", "bottom"), MARGINS))
        base.update({k: float(v) for k, v in margins.items() if v is not None})
        return base["left"], base["right"], base["top"], base["bottom"]
    vals = list(margins)
    if len(vals) == 2:
        vals += list(MARGINS[2:])
    if len(vals) != 4:
        raise ValueError("margins: (левое, правое, верхнее, нижнее) см")
    return tuple(float(v) for v in vals)


def page_setup(section, landscape: bool = False, margins=None, a4: bool = True):
    """Секция: А4 нужной ориентации (или только ориентация при a4=False) и
    поля, если заданы."""
    from docx.enum.section import WD_ORIENT
    from docx.shared import Cm

    section.orientation = WD_ORIENT.LANDSCAPE if landscape else WD_ORIENT.PORTRAIT
    if a4:
        w, h = (A4[1], A4[0]) if landscape else A4
        section.page_width, section.page_height = Cm(w), Cm(h)
    else:
        w, h = section.page_width, section.page_height
        if landscape != (w > h):
            section.page_width, section.page_height = h, w
    m = _margins(margins)
    if m:
        section.left_margin, section.right_margin = Cm(m[0]), Cm(m[1])
        section.top_margin, section.bottom_margin = Cm(m[2]), Cm(m[3])
    return section


def _set_cyrillic_font(style, font: str) -> None:
    """Имя шрифта и для «не латинских» диапазонов (eastAsia/cs): иначе Word
    подставляет Calibri для русского текста."""
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(_W + "rFonts")
    if rfonts is None:
        from docx.oxml import OxmlElement
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("ascii", "hAnsi", "eastAsia", "cs"):
        rfonts.set(_W + attr, font)


def new_document(a4: bool = True, margins=MARGINS, landscape: bool = False, *,
                 font: str = FONT, size_pt: float = FONT_PT,
                 space_after: float | None = None, headings: dict | None = None):
    """Document(): лист А4 (книжный, landscape=True — альбомный), поля
    (левое, правое, верхнее, нижнее) см, Times New Roman 12 во всём тексте,
    Heading 1–3 — чёрные жирные TNR (14/13/12 пт). space_after — интервал
    после абзаца «Normal» в пт (None — как в шаблоне python-docx)."""
    from docx import Document
    from docx.shared import Pt, RGBColor

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = font
    normal.font.size = Pt(size_pt)
    _set_cyrillic_font(normal, font)
    if space_after is not None:
        normal.paragraph_format.space_after = Pt(space_after)
    sizes = dict(HEADING_PT)
    sizes.update(headings or {})
    for level, pt in sizes.items():
        try:
            hs = doc.styles[f"Heading {level}"]
        except KeyError:
            continue
        hs.font.name = font
        hs.font.size = Pt(pt)
        hs.font.bold = True
        hs.font.color.rgb = RGBColor(0, 0, 0)
        _set_cyrillic_font(hs, font)
    for s in doc.sections:
        page_setup(s, landscape=landscape, margins=margins, a4=a4)
    return doc


def add_section(doc, landscape: bool = False, margins=None, a4: bool = True):
    """Новая секция с новой страницы на А4 нужной ориентации; поля — как у
    предыдущей секции, если не заданы (альбомные секции для широких таблиц:
    4.1.1/4.2.1 инвентаризации, 2.6/3.7–3.9 НДВ, таблицы > 6 граф ПЭК)."""
    from docx.enum.section import WD_SECTION
    s = doc.add_section(WD_SECTION.NEW_PAGE)
    return page_setup(s, landscape=landscape, margins=margins, a4=a4)


def heading(doc, text: str, level: int = 1):
    """Заголовок стилем Heading N (шрифт TNR, чёрный — new_document)."""
    p = doc.add_heading(text, level)
    for r in p.runs:
        r.font.name = FONT
    return p


def table_caption(doc, n, title: str = "", *, italic: bool = True, prefix: str = "Таблица"):
    """Подпись таблицы «Таблица N. Название» (N — «2.1», «№ 1», 3)."""
    text = f"{prefix} {n}" + (f". {title}" if title else "")
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.italic = italic
    return p




def to_decimal(value) -> Decimal | None:
    """Decimal из числа или строки («1 234,5», «0.35»); не число — None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    s = str(value).strip().replace("\xa0", "").replace(" ", "").replace(",", ".")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _plain(d: Decimal) -> str:
    """Decimal → запись без экспоненты и без хвостовых нулей («1E-6» →
    «0.000001», «3.0» → «3», «1E+2» → «100») — обёртка общего формата
    core.num.plain_decimal (ПЛ-226)."""
    from ecodoc.core import num
    return num.plain_decimal(d)


def num(value, digits: int | None = None, *, fixed: bool = False, empty: str = "—",
        zero: str | None = None, raw: bool = False, min_digits: int | None = None,
        rounding: str = ROUND_HALF_UP) -> str:
    """ЭКО.DOC."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return empty
    if isinstance(value, bool):
        return str(value)
    from ecodoc.core import num as _num
    if raw:
        if isinstance(value, (int, float, Decimal)):
            d = _num.to_decimal(value) if isinstance(value, float) else to_decimal(value)
            return (_num.plain(d) if d is not None else str(value)).replace(".", ",")
        s = str(value).strip()
        if _NUM_RX.fullmatch(s):
            return s.replace(".", ",")
        return _num.doc(s)




    d = _num.to_decimal(value) if isinstance(value, float) else to_decimal(value)
    if d is None:
        return str(value)
    if d == 0 and zero is not None:
        return zero
    if min_digits is not None:
        s = format(d, "f")
        whole, _, frac = s.partition(".")
        frac = frac.rstrip("0")
        if len(frac) < min_digits:
            frac = frac.ljust(min_digits, "0")
        s = f"{whole}.{frac}" if frac else whole
    elif digits is not None:
        q = d.quantize(Decimal(1).scaleb(-int(digits)), rounding=rounding)
        if q == 0 and d != 0:
            s = _plain(d)
        elif int(digits) >= _SMALL_MIN_DIGITS and d != 0 and abs(d) < Decimal(1).scaleb(1 - int(digits)):




            s = _plain(d)
        else:
            s = format(q, "f")
            if not fixed and "." in s:
                s = s.rstrip("0").rstrip(".")
    else:
        s = _plain(d)
    if s.startswith("-") and not any(ch not in "-0." for ch in s):
        s = s[1:]
    return s.replace(".", ",")


def fkko_fmt(code) -> str:
    """ЭКО.DOC."""
    if code in (None, ""):
        return ""
    from ecodoc.core import fkko
    return fkko.fmt(code)


def pct_comma(text) -> str:
    """ЭКО.DOC."""
    return _PCT_DOT_RX.sub(lambda m: f"{m.group(1)},{m.group(2)}", str(text or ""))




def mark(text: str, draft: bool, *, blank: str = "") -> str:
    """«[требуется: text]» — только в черновике; в чистовике — blank."""
    return f"[требуется: {text}]" if draft else blank


def _tidy(s: str) -> str:
    """После снятия пометок: «ливневые — —;» (тире генератора + прочерк) →
    «ливневые —;»; «… № 662). —» в конце абзаца → «… № 662).»."""
    prev = None
    while prev != s:
        prev = s
        s = _DD_RX.sub("—", s)
    return _TAIL_DASH_RX.sub(r"\1", s)


def _sub_marks(s: str, blank: str) -> str:
    """Пометки → blank («[ФИО]» → пусто), затем _tidy."""
    return _tidy(_MARK_RX.sub(lambda m: "" if _FIO_RX.fullmatch(m.group(0)) else blank, s))


def cell(text, draft: bool, *, blank: str = "—") -> str:
    """Ячейка таблицы: пусто → «—»; пометка «[требуется…]» — только при draft."""
    s = str(text if text is not None else "").strip()
    if not s:
        return blank
    if not draft and _MARK_RX.search(s):
        s = _sub_marks(s, blank).strip()
        return s or blank
    return s


def value(v, need: str, draft: bool, typical: str = "", *, blank: str = "") -> str:
    """Реквизит из базы: значение; пусто → типовой текст (если задан), в
    черновике — «[требуется: need]», в чистовике — blank."""
    if v not in (None, ""):
        return str(v)
    if typical:
        return typical
    return mark(need, draft, blank=blank)


def has_marks(text: str) -> bool:
    return bool(_MARK_RX.search(str(text or "")))


def clean_text(text: str, draft: bool, *, blank: str = "—") -> str:
    """Снять пометки «[требуется: …]» / «[ФИО]» из строки, если не черновик;
    строка из одной пометки → blank."""
    s = str(text if text is not None else "")
    if draft or not _MARK_RX.search(s):
        return s
    if _MARK_RX.fullmatch(s.strip()):
        return "" if _FIO_RX.fullmatch(s.strip()) else blank
    return _sub_marks(s, blank)


def _paragraphs(doc):
    """Все абзацы документа: тело, ячейки таблиц (и вложенных), колонтитулы."""
    def walk(tables):
        for t in tables:
            for r in t.rows:
                for c in r.cells:
                    yield from c.paragraphs
                    yield from walk(c.tables)
    yield from doc.paragraphs
    yield from walk(doc.tables)
    for s in doc.sections:
        for part in (s.header, s.footer):
            yield from part.paragraphs
            yield from walk(part.tables)


def strip_marks(doc, draft: bool, *, blank: str = "—") -> int:
    """Чистовик: заменить пометки «[требуется: …]» и «[ФИО]» во всём документе
    (абзацы, ячейки, колонтитулы) — абзац из одной пометки становится blank,
    пометка внутри текста — blank (прочерк); тире генератора перед пометкой
    не удваивается («ливневые — [требуется: …];» → «ливневые —;», не
    «— —» — ревью F1 № 1). В черновике ничего не меняется. Возвращает число
    заменённых пометок."""
    if draft:
        return 0

    def sub(s: str) -> str:
        return _sub_marks(s, blank)

    def rebuild(p, text: str) -> None:
        p.runs[0].text = text
        for r in p.runs[1:]:
            r.text = ""

    n = 0
    for p in _paragraphs(doc):
        text = p.text
        if not _MARK_RX.search(text):
            continue
        n += len(_MARK_RX.findall(text))
        if _MARK_RX.fullmatch(text.strip()):
            runs = p.runs
            if runs:
                rebuild(p, sub(text.strip()))
            else:
                p.add_run(blank)
            continue
        done = False
        for r in p.runs:
            if _MARK_RX.search(r.text):
                r.text = sub(r.text)
                done = True
        if not done and p.runs:
            rebuild(p, sub(text))
        elif done and p.runs and _DD_RX.search(p.text):


            rebuild(p, _tidy(p.text))
    return n


def draft_flag(ctx, key: str, draft: bool | None = None) -> bool:
    """Флаг черновика: явный аргумент; иначе ctx.extra[key]['draft'] (как
    pek.draft у программы ПЭК); иначе False — чистовик без пометок, пропуски
    перечисляет gaps() генератора."""
    if draft is not None:
        return bool(draft)
    extra = getattr(ctx, "extra", None)
    if not isinstance(extra, dict):
        return False
    cfg = extra.get(key)
    return bool(cfg.get("draft")) if isinstance(cfg, dict) else False




def as_flag(value) -> bool | None:
    """Флаг из тела запроса GUI: None/«» → None (не задан); «1»/«true»/«да»/
    «черновик» → True; иное → bool(value)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "да", "черновик", "draft")
    return bool(value)


def draft_mark_text(reason: str = "") -> str:
    """Первая строка тела черновика: «ЧЕРНОВИК — не для утверждения: <причина>»
    (та же формула, что у паспорта — waste_passport.draft_mark_text)."""
    reason = pct_comma(str(reason or "").strip())
    return f"{DRAFT_MARK} — не для утверждения" + (f": {reason}" if reason else "")


def stamp_draft(path, reason: str = "") -> bool:
    """Видимая отметка черновика первой строкой тела готового .docx (жирным,
    красным; перед титулом и таблицами): префикс ЧЕРНОВИК_ в имени файла не
    единственный признак (как у паспорта и расчёта класса, ревизия 28.10
    К1/М2). Занятый или не-docx файл — False."""
    try:
        from docx import Document
        from docx.shared import RGBColor

        doc = Document(str(path))
        para = doc.add_paragraph("")
        doc.element.body.insert(0, para._p)
        run = para.add_run(draft_mark_text(reason))
        run.bold = True
        run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
        doc.save(str(path))
        return True
    except Exception:
        return False


def stamp_reason(path) -> str:
    """Причина из отметки черновика первой строкой тела .docx («ЧЕРНОВИК — не
    для утверждения: <причина>», stamp_draft / draft_mark_text); нет отметки
    или файл не читается — «»."""
    try:
        from docx import Document

        for p in Document(str(path)).paragraphs:
            text = p.text.strip()
            if not text:
                continue
            head = f"{DRAFT_MARK} — не для утверждения"
            if text.startswith(head):
                return text[len(head):].lstrip(":").strip()
            return ""
    except Exception:
        return ""
    return ""


def req_marks(path) -> int:
    """Сколько пометок «[требуется» в тексте готового .docx (абзацы, ячейки
    таблиц, колонтитулы), не считая отметки черновика первой строкой
    («ЧЕРНОВИК — не для утверждения: …» — в её причине могут быть те же
    слова). Файл не читается как .docx — 0 (о пометках не утверждается)."""
    try:
        from docx import Document

        doc = Document(str(path))
    except Exception:
        return 0
    head = f"{DRAFT_MARK} — не для утверждения"
    return sum(p.text.count(REQ) for p in _paragraphs(doc) if not p.text.strip().startswith(head))


def devdoc(generate, ctx, out_dir, name: str, gaps, draft=None, notes=None,
           **kwargs) -> dict:
    """Документ «Разработки» из GUI/прогона (gui/server._api_devdoc) — одна
    политика с паспортами, расчётом класса, инвентаризацией выбросов и ПЭК:
    пробелов нет (или draft=False явно) → чистовик <name> без пометок; есть
    пробелы (или draft=True) → черновик: файл ЧЕРНОВИК_<name>, пометки
    «[требуется: …]» в теле, первой строкой «ЧЕРНОВИК — не для утверждения:
    …». generate(ctx, path, draft=…, **kwargs). Причина отметки называет
    пометки в тексте, только если генератор их поставил (req_marks); иначе —
    «не хватает данных (N) — список «чего не хватает» в программе».

    Статус и draft — по имени ФАКТИЧЕСКИ возвращённого файла: генератор сам
    выпускает ЧЕРНОВИК_ и при draft=False (реквизиты, которые не пропускает
    страж; протокол с сомнением в номере в приложениях) — тогда ответ
    «черновик: <причина из отметки первой строки>», а не «чистовик».
    Двойник с другим префиксом от прошлого запуска удаляется ПОСЛЕ генерации,
    по фактическому пути, — рядом не остаётся устаревший чистовик (файл занят
    Word/OneDrive — остаётся, как раньше).

    notes — напоминания, которые черновиком документ не делают (В-043:
    реквизит «не сверен» без блокировки — org_guard.reminder_lines): не в
    документ и не в gaps, а в ответ под ключом 'notes'.
    Ответ API {path, draft, status, draft_reasons, gaps, notes}."""
    gaps = [str(g) for g in (gaps or [])]
    notes = list(dict.fromkeys(str(n) for n in (notes or []) if str(n).strip()))
    flag = as_flag(draft)
    draft = bool(gaps) if flag is None else flag
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = name[len(DRAFT_PREFIX):] if name.startswith(DRAFT_PREFIX) else name
    path = out_dir / ((DRAFT_PREFIX + base) if draft else base)
    requested = draft
    path = Path(generate(ctx, path, draft=draft, **kwargs))
    reasons: list[str] = []
    if draft:
        if gaps:



            reasons = [f"не хватает данных ({len(gaps)}) — "
                       + ("пометки «[требуется: …]» в тексте, " if req_marks(path) else "")
                       + "список «чего не хватает» в программе"]
        else:
            reasons = ["выпущен черновиком по запросу"]
        stamp_draft(path, reasons[0])
    elif path.name.startswith(DRAFT_PREFIX):


        draft = True
        reasons = [stamp_reason(path) or "документ выпущен генератором как черновик"]



    real = path.name
    if real in (base, DRAFT_PREFIX + base):
        twin = path.with_name(base if real.startswith(DRAFT_PREFIX) else DRAFT_PREFIX + base)
    else:
        twin = out_dir / (base if requested else DRAFT_PREFIX + base)
    if twin != path and twin.is_file():
        try:
            twin.unlink()
        except OSError:
            pass
    return {"path": str(path), "draft": draft,
            "status": f"черновик: {'; '.join(reasons)}" if draft else "чистовик",
            "draft_reasons": reasons, "gaps": gaps, "notes": notes}
