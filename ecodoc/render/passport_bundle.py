"""Режим «комплект паспорта»: паспорт (docx → PDF) + подшитые листы
лаборатории из исходного PDF (СР-СОСТ D19, СР-ПАСП № 12; план 2.2 О8).

Эталон эколога (объект А, `П.о.о_<отход>-merged.pdf`, 5 стр.): лист 1 —
паспорт, листы 2–5 — протокол испытательного центра лаборатории (таблица результатов),
«Результат расчёта компонентного состава отхода», акт приёмки проб. Ничего
из этого ЭкоДок не сочиняет: страницы берутся из того PDF, из которого была
прочитана запись протокола (extra.lab_results[]._src = «файл (лист N)» /
pages), а страницы расчёта и акта находятся в том же файле по номеру
протокола / шифру пробы рядом с листом протокола. Без исходного PDF — только
паспорт, с пометкой в ответе (note), ничего не додумывается.

Исходный файл ищется: в site_dir/attachments, в site_dir, затем в
дополнительных папках (sources) по имени файла из записи.

Скан без текстового слоя (ПЛ-32, P6-35 шаг 2): тексты листов — из кэша
текстов площадки (texts/<sha1>.json.gz, чтения FineReader по листам), чей лист
— решает тот же разбор, что и приём (protocol_tables.context_info): номер
протокола или акта приёмки проб на самом листе. Лист без прочитанного номера
между двумя своими — свой, на краю блока не подшивается (пометка в note).
Скан С текстовым слоем распознавания (сканер с OCR, FineReader «PDF с
распознаванием»: картинка во весь лист, текст невидимый или под ней) —
тем же разбором по своему текстовому слою (или кэшу по sha1 файла): OCR пишет
«55500 .26 -1 -Отх», и точное сравнение строк теряло листы комплекта (ревью
ЗП-1 RD № 1); листы, найденные точным сравнением, остаются своими. Из скана
подшит один лист записи при соседних листах в файле — пометка «проверьте
комплект».

Способ PDF паспорта виден (ПЛ-31, P8-53): result["method"] — «office» |
«libreoffice» | «snapshot»; текстовый снимок (нет Word 2007+ и LibreOffice) —
result["snapshot"] = True и пометка в note.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path



_WINDOW = 4

SNAPSHOT_NOTE = ("паспорт в PDF — текстовый снимок без оформления формы (нет Word 2007+ и "
                 "LibreOffice): для подписи распечатайте .docx")


def src_pages(label) -> list[int]:
    """Номера листов из метки «файл (лист 3)» / «файл (листы 29–31)»."""
    s = str(label or "")
    m = re.search(r"\(лист(?:ы)?\s+(\d+)(?:\s*[–\-—]\s*(\d+))?\)", s)
    if not m:
        return []
    a = int(m.group(1))
    b = int(m.group(2) or a)
    if b < a:
        a, b = b, a
    return list(range(a, b + 1))


def find_source(file_name: str, site_dir=None, sources=()) -> Path | None:
    """Путь к исходному файлу записи протокола по имени: attachments
    площадки, сама площадка, дополнительные папки; None — не найден."""
    name = Path(str(file_name or "")).name
    if not name:
        return None
    dirs: list[Path] = []
    if site_dir:
        dirs += [Path(site_dir) / "attachments", Path(site_dir)]
    dirs += [Path(s) for s in (sources or ())]
    for d in dirs:
        p = d / name
        if p.is_file():
            return p
        if d.is_dir():

            for q in d.rglob(name):
                if q.is_file():
                    return q
    return None


def _keys(record: dict) -> list[str]:
    """ЭКО.DOC."""
    keys: list[str] = []
    no = str(record.get("protocol_no") or record.get("number") or "").strip()
    if no:
        keys.append(no)
        base = re.sub(r"\s*-\s*Т?Отх\s*$", "", no, flags=re.I)
        if base and base != no:
            keys.append(base)
    for k in ("sample_id", "sample_act"):
        v = str(record.get(k) or "").strip()
        m = re.search(r"\d[\d.]*-\d+", v)
        if m:
            keys.append(m.group(0))
    return [k for k in dict.fromkeys(keys) if len(k) >= 4]


def _act_no(s) -> str:
    """ЭКО.DOC."""
    s = re.sub(r"^\s*№\s*", "", str(s or "")).strip()
    return re.split(r"\s+от\s+", s, maxsplit=1)[0].strip()




_ACT_HEADER = re.compile(
    r"(?im)^[ \t]*[АA][КK][ТT]\s+при[её]мк[ин]\s+проб\s+"
    r"(?:№\s*)?(\d{4,8})\s*\.\s*(\d{2})\s*[-–—]\s*(\d{1,4})\s+от\s+\d{1,2}\b"
)
_PROTOCOL_ID = re.compile(
    r"(?i)(?:№\s*)?(\d{4,8})\s*\.\s*(\d{2})\s*[-–—]\s*(\d{1,4})(?:\s*[-–—]\s*отх)?"
)


_CALC_HEADER = re.compile(
    r"(?i)\bрезультат\s+[^\n]{3,16}?\s+компонентного\s+сос[тг]ава\b"
)


def _act_owner(header, record: dict) -> str:
    """Резервное чтение с листа, если OCR исказил заголовок или дату."""
    act = _act_no(record.get("sample_act"))
    if act:
        known = _PROTOCOL_ID.fullmatch(act)
        if known:
            return "own" if known.groups() == header else "foreign"
        return "unknown"


    rec_no = str(record.get("protocol_no") or record.get("number") or "").strip()
    known = _PROTOCOL_ID.fullmatch(rec_no)
    if not known:
        return "unknown"
    if known.groups() != header:
        return "foreign"
    sample = re.fullmatch(r"(\d+)\s*[-–—]\s*(\d+)", str(record.get("sample_id") or "").strip())
    if not sample:
        return "unknown"
    return "own" if sample.groups() == (header[0], header[2]) else "foreign"


def _sheet_owner(text: str, record: dict) -> str:
    """ЭКО.DOC."""
    from ecodoc.parsers import protocol_tables as PT

    if not str(text or "").strip():
        return "unknown"
    info = PT.context_info(text)
    rec_no = str(record.get("protocol_no") or record.get("number") or "").strip()
    rec_act = _act_no(record.get("sample_act"))
    no, act = str(info.get("protocol_no") or "").strip(), _act_no(info.get("sample_act"))
    if no and rec_no:
        return "own" if PT.same_protocol_no(no, rec_no) else "foreign"
    headers = set() if _CALC_HEADER.search(text) else set(_ACT_HEADER.findall(text))
    if len(headers) > 1:
        return "foreign"
    if headers:
        match = _act_owner(next(iter(headers)), record)
        if match != "unknown":
            return match
    if act and rec_act:
        return "own" if PT.same_protocol_no(act, rec_act) else "foreign"
    return "unknown"


def _page_text(pdf, page_texts, p: int) -> str:
    """Текст листа p (1-based): из page_texts (список по порядку листов или
    {лист: текст}), пусто там — текстовый слой PDF."""
    t = ""
    if isinstance(page_texts, dict):
        t = page_texts.get(p) or page_texts.get(str(p)) or ""
    elif page_texts is not None and 0 < p <= len(page_texts):
        t = page_texts[p - 1] or ""
    if not str(t).strip():
        try:
            t = pdf[p - 1].get_text() or ""
        except Exception:
            t = ""
    return str(t)


def _packet_order(pdf, record: dict, pages: list[int], texts) -> list[int]:
    """Паспорт эколога — за ним протокол, результат расчёта, акт.

    Порядок меняем только для тройки уверенно определённых листов той же пробы.
    Не сортируем многостраничные протоколы и неопознанные приложения.
    """
    if len(pages) != 3 or pages[-1] - pages[0] != 2:
        return pages
    found = {}
    for p in pages:
        text = _page_text(pdf, texts, p)
        if _sheet_owner(text, record) != "own":
            return pages

        if _CALC_HEADER.search(text):
            kind = "расчёт"
        elif _ACT_HEADER.search(text):
            kind = "акт"
        elif re.search(r"протокол\s+исслед", text, re.I) or (
            re.search(r"дата\s+поступлен", text, re.I)
            and re.search(r"результат\w*\s+измер", text, re.I)
        ):
            kind = "протокол"
        else:
            return pages
        if kind in found:
            return pages
        found[kind] = p
    return [found[key] for key in ("протокол", "расчёт", "акт")]


def _reading_keys(record: dict) -> bool:
    """У записи есть то, по чему разбор приёма решает «свой лист»: номер
    протокола или номер акта приёмки проб (см. _sheet_owner)."""
    return bool(str(record.get("protocol_no") or record.get("number") or "").strip()
                or _act_no(record.get("sample_act")))


def _ocr_sheet(page) -> bool:
    """Лист — скан с текстовым слоем распознавания (сканер с OCR, FineReader
    «PDF с распознаванием»): картинка во весь лист (≥ 60 % площади) и текст
    невидимый (режим 3) либо лежит ПОД этой картинкой. Цифровой лист с
    картинкой-бланком под видимым текстом — не скан."""
    import fitz

    try:
        log = page.get_bboxlog()
    except Exception:
        return False
    area = abs(page.rect)
    if not area:
        return False
    big = under = invisible = text = False
    for kind, r in log:
        if kind in ("fill-image", "fill-imgmask"):
            if abs(fitz.Rect(r) & page.rect) >= 0.6 * area:
                big = True
                under = under or text
        elif kind == "ignore-text":
            invisible = True
        elif kind.endswith("-text"):
            text = True
    return big and (invisible or under)


def _ocr_layer(pdf, pages) -> bool:
    """Все листы записи — сканы с текстовым слоем распознавания (_ocr_sheet).
    OCR пишет номер с пробелами («55500 .26 -1 -Отх»): точное сравнение строк
    у такого PDF находит не все листы комплекта (ревью ЗП-1 RD № 1)."""
    own = [p for p in pages if 1 <= p <= pdf.page_count]
    if not own:
        return False
    try:
        return all(_ocr_sheet(pdf[p - 1]) for p in own)
    except Exception:
        return False


def _related_by_reading(pdf, record: dict, pages: set, page_texts, notes,
                        hint=frozenset()) -> list[int]:
    """Листы скана по распознанным текстам (см. related_pages). hint — листы,
    найденные точным сравнением по текстовому слою: свои, если номер на них
    не прочитан разбором; чужой прочитанный номер главнее."""
    n = pdf.page_count
    lo, hi = min(pages), max(pages)
    win_lo, win_hi = max(1, lo - _WINDOW), min(n, hi + _WINDOW)
    status = {}
    for p in range(win_lo, win_hi + 1):
        st = "own" if p in pages else _sheet_owner(_page_text(pdf, page_texts, p), record)
        status[p] = "own" if st == "unknown" and p in hint else st
    block = set(pages)
    block.update(p for p in range(lo + 1, hi) if status[p] != "foreign")
    edges = []
    for first, step in ((lo - 1, -1), (hi + 1, 1)):
        run: list[int] = []
        p = first
        while win_lo <= p <= win_hi:
            st = status[p]
            if st == "own":
                block.update(run)
                block.add(p)
                run = []
            elif st == "unknown":
                run.append(p)
            else:
                break
            p += step
        if run:
            edges.append(run[0])
    if notes is not None:
        for p in sorted(edges):
            notes.append(f"лист {p} не подшит: номер протокола на нём не прочитан — "
                         f"проверьте комплект")
    return sorted(block)


def related_pages(pdf, record: dict, start: list[int], page_texts=None,
                  notes: list | None = None) -> list[int]:
    """Листы исходного PDF для подшивки: листы записи (start) + соседние в
    окне ±_WINDOW (протокол, «Результат расчёта…», акт приёмки). Номера
    1-based, по возрастанию.

    PDF с текстовым слоем (page_texts не заданы): соседний лист свой, если на
    нём встречается номер протокола / шифр пробы / номер акта (точное
    сравнение строк). Скан (page_texts — распознанные тексты листов из кэша
    площадки, список по порядку или {лист: текст}; пусто там — текстовый слой
    листа): лист свой, если на нём прочитан номер этого протокола, а без
    номера протокола — номер акта приёмки проб этой записи; чужой номер —
    лист и всё за ним не подшиваются; листы без номера между своими — свои,
    на краю блока — нет (в notes: «лист N не подшит: …»). Скан с текстовым
    слоем распознавания (_ocr_layer: OCR пишет «55500 .26 -1 -Отх», точное
    сравнение теряет листы) разбирается так же по своему текстовому слою, и
    page_texts не нужны. Листы, найденные точным сравнением, при разборе
    остаются своими, если на них не прочитан чужой номер."""
    n = pdf.page_count
    pages = {p for p in start if 1 <= p <= n}
    if not pages:
        return []
    exact = _related_exact(pdf, record, pages)
    if page_texts is None:
        if not (_reading_keys(record) and _ocr_layer(pdf, pages)):
            return exact
        page_texts = []
    return _related_by_reading(pdf, record, pages, page_texts, notes,
                               hint=set(exact) - pages)


def _related_exact(pdf, record: dict, start: set) -> list[int]:
    """Точное сравнение строк по текстовому слою PDF (см. related_pages)."""
    n = pdf.page_count
    keys = _keys(record)
    pages = set(start)
    if keys:

        pats = [re.compile(r"(?<![\d.\-])" + re.escape(k) + r"(?![\d])") for k in keys]
        lo = max(1, min(pages) - _WINDOW)
        hi = min(n, max(pages) + _WINDOW)
        for p in range(lo, hi + 1):
            if p in pages:
                continue
            text = re.sub(r"\s+", " ", pdf[p - 1].get_text() or "")
            if any(pat.search(text) for pat in pats):
                pages.add(p)
    return sorted(pages)


def _file_sha1(path) -> str:
    h = hashlib.sha1()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def _reading_text(site_dir, sha: str, page: int) -> str:
    """Текст листа из чтения FineReader'а в кэше текстов площадки."""
    import tempfile

    from ecodoc.parsers import ocr_finereader as fr
    try:
        import fitz
    except ImportError:
        return ""
    with tempfile.TemporaryDirectory(prefix="ed_kit_") as td:
        p = fr.reading_pdf(site_dir, sha, page, td)
        if p is None:
            return ""
        try:
            with fitz.open(str(p)) as d:
                return "\n".join(pg.get_text() or "" for pg in d)
        except Exception:
            return ""


def cached_page_texts(site_dir, file_name: str, path=None, n: int = 0,
                      by_name: bool = True) -> list[str] | None:
    """Распознанные тексты листов документа из кэша площадки: по sha1 самого
    файла (path), иначе по имени (intake/sources.sha_by_name; by_name=False —
    только по sha1 файла: у скана со своим текстовым слоем чужая версия файла
    с тем же именем не нужна) → intake/textcache.load (тексты по листам);
    пустые листы — из чтений FineReader (ocr_finereader.reading_pages). n —
    число листов PDF: кэш с другим числом листов — другой документ, не
    берётся. None — текстов нет."""
    if not site_dir:
        return None
    from ecodoc.intake import sources, textcache
    from ecodoc.parsers import ocr_finereader as fr

    shas = [_file_sha1(path) if path else "",
            sources.sha_by_name(site_dir, Path(str(file_name or "")).name) if by_name else ""]
    for sha in dict.fromkeys(s for s in shas if s):
        doc = textcache.load(site_dir, sha)
        texts: list[str] | None = None
        if doc is not None and getattr(doc, "page_kind", "page") == "page":
            texts = [str(t or "") for t in (doc.pages or [])]
        try:
            reads = fr.reading_pages(site_dir, sha)
        except Exception:
            reads = {}
        if texts is None and reads and n:
            texts = [""] * n
        if texts is None or (n and len(texts) != n):
            continue
        for p in sorted(reads):
            if 0 < p <= len(texts) and not texts[p - 1].strip():
                texts[p - 1] = _reading_text(site_dir, sha, p)
        if any(t.strip() for t in texts):
            return texts
    return None


def _is_scan(pdf, pages: list[int]) -> bool:
    """Листы записи — без текстового слоя (скан): ни одного знака текста.
    Лист с любым текстовым слоем (и распознанная копия) — точное сравнение."""
    own = [p for p in pages if 1 <= p <= pdf.page_count]
    if not own:
        return False
    for p in own:
        try:
            if (pdf[p - 1].get_text() or "").strip():
                return False
        except Exception:
            return False
    return True


def _not_found_note(file_name: str, site_dir) -> str:
    """Исходный PDF не найден: что сделать. Файл, который площадка уже
    принимала (он есть в реестре источников, но после приёма удалён), —
    «загрузите ещё раз — он будет сохранён для комплекта»."""
    note = f"листы протокола не подшиты: исходный PDF «{file_name or '?'}» не найден"
    if file_name and site_dir:
        try:
            from ecodoc.intake import sources
            known = bool(sources.shas_by_name(site_dir, Path(file_name).name))
        except Exception:
            known = False
        if known:
            note += (f" — загрузите файл «{Path(file_name).name}» в ЗАГРУЗКУ ещё раз — он будет "
                     f"сохранён для комплекта")
    return note


def bundle(passport_docx, record: dict | None, out_pdf=None, site_dir=None,
           sources=(), to_pdf=None, *, passport_order=False) -> dict:
    """Собрать комплект: PDF паспорта + страницы исходного PDF протокола.

    record — запись протокола (extra.lab_results[]: _src, pages,
    protocol_no, sample_id, sample_act) либо None. Возвращает {pdf, pages,
    attached: [{file, pages}], note, method[, snapshot]}; при отсутствии
    исходного PDF — только паспорт и note «листы протокола не подшиты: …».
    Пометки — через «; »; PDF паспорта текстовым снимком — snapshot True и
    SNAPSHOT_NOTE. При passport_order=True полные тройки располагаются
    в порядке типового комплекта. По умолчанию сохраняется порядок PDF."""
    from ecodoc.render import pdf as _pdf

    src = Path(passport_docx)
    out = Path(out_pdf) if out_pdf else src.with_suffix(".pdf")
    out.parent.mkdir(parents=True, exist_ok=True)


    base_pdf, method = _pdf.convert_using(src, out, conv=to_pdf)
    result = {"pdf": str(out), "pages": 0, "attached": [], "note": "", "method": method}
    notes: list[str] = []
    try:
        _attach(result, notes, base_pdf, record, out, site_dir, sources, passport_order=passport_order)
    finally:
        if method == _pdf.METHOD_SNAPSHOT:
            result["snapshot"] = True
            notes.append(SNAPSHOT_NOTE)
        result["note"] = "; ".join(n for n in notes if n)
    return result


def _source_problem(site_dir, path: Path) -> str:
    """От имени нельзя переходить к сохранённому ранее тексту другой версии."""
    if not site_dir:
        return ""
    from ecodoc.intake import sources

    known = sources.shas_by_name(site_dir, path.name)
    excluded = sources.excluded(site_dir)
    if len(known) > 1:
        return "в базе несколько документов с этим именем, сверьте вложение с протоколом"
    if not known and not excluded:
        return ""
    digest = _file_sha1(path)
    if not digest or (known and digest != known[0]):
        return "вложение отличается от принятого документа, проверьте исходный PDF"
    if digest in excluded:
        return "документ исключён из данных площадки"
    return ""


def _attach(result: dict, notes: list, base_pdf: Path, record, out: Path, site_dir,
            sources, *, passport_order=False) -> None:
    """Подшить к PDF паспорта листы исходного PDF протокола (см. bundle)."""
    try:
        import fitz
    except ImportError:
        notes.append("листы протокола не подшиты: нет PyMuPDF")
        result["pages"] = 0
        return
    doc = fitz.open(str(base_pdf))
    try:
        if not isinstance(record, dict) or not record:
            notes.append("листы протокола не подшиты: протокол состава не найден")
            result["pages"] = doc.page_count
            return
        label = str(record.get("_src") or "")
        file_name = label.split(" (лист")[0].strip()
        pages = [int(p) for p in (record.get("pages") or []) if str(p).isdigit()] \
            or src_pages(label)
        path = find_source(file_name, site_dir, sources) if file_name else None
        if path is None or path.suffix.lower() != ".pdf":
            notes.append(_not_found_note(file_name, site_dir) if path is None else
                         f"листы протокола не подшиты: источник «{path.name}» не PDF")
            result["pages"] = doc.page_count
            return
        if passport_order and (problem := _source_problem(site_dir, path)):
            notes.append(f"листы протокола не подшиты: {problem}")
            result["pages"] = doc.page_count
            return
        lab = fitz.open(str(path))
        want: list[int] = []
        try:
            texts = None
            valid = sorted({p for p in pages if 1 <= p <= lab.page_count})
            before = len(notes)
            scan = _is_scan(lab, pages)
            ocr = not scan and _ocr_layer(lab, pages)
            if scan:
                texts = cached_page_texts(site_dir, file_name, path, lab.page_count)
                if texts is None:
                    notes.append(f"у скана «{path.name}» нет распознанного текста листов в "
                                 f"кэше площадки — подшит только лист записи "
                                 f"{', '.join(map(str, pages))}: проверьте комплект")
            elif ocr and _reading_keys(record):


                texts = cached_page_texts(site_dir, file_name, path, lab.page_count,
                                          by_name=False)
            if passport_order and any(
                _sheet_owner(_page_text(lab, texts, p), record) == "foreign" for p in valid
            ):
                notes.append("листы протокола не подшиты: на исходном листе другой номер "
                             "протокола или акта. Сверьте запись с оригиналом")
                result["pages"] = doc.page_count
                return
            want = related_pages(lab, record, pages, page_texts=texts, notes=notes)
            if passport_order:
                want = _packet_order(lab, record, want, texts)
            if want and (scan or ocr) and want == valid and lab.page_count > len(valid) \
                    and len(notes) == before:


                notes.append(f"из скана «{path.name}» подшит только лист записи "
                             f"{', '.join(map(str, valid))}: проверьте комплект")
            if not want:
                notes.append(f"листы протокола не подшиты: в «{path.name}» не "
                             f"найден лист записи {pages or '?'}")
            else:
                for p in want:
                    doc.insert_pdf(lab, from_page=p - 1, to_page=p - 1)
                result["attached"].append({"file": path.name, "pages": want})
        finally:
            lab.close()
        result["pages"] = doc.page_count
        if want:

            tmp = out.with_name(out.stem + ".комплект.tmp.pdf")
            doc.save(str(tmp), garbage=3)
            doc.close()
            tmp.replace(out)
    finally:
        if not doc.is_closed:
            doc.close()


def record_for_passport(ctx, details: dict) -> dict | None:
    """Запись extra.lab_results, из которой паспорт взял состав: по номеру
    протокола и файлу-источнику из сведений паспорта (d['_lab_no'],
    d['_lab_src']); None — состав не из протокола. Поиск по коду ФККО в
    записях не ведётся: при code_choice = protocol первой записью с таким
    кодом оказывался чужой протокол 30607 (ревью зоны P № 5, В-006 п. 22)."""
    if details.get("_protocol_conflict") or details.get("_comp_kind") == "manual":
        return None
    no = str(details.get("_lab_no") or "").strip()
    src = str(details.get("_lab_src") or "").strip()
    if not no or not src:
        return None
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    recs = [l for l in (extra.get("lab_results") or []) if isinstance(l, dict)
            and str(l.get("protocol_no") or "").strip() == no
            and str(l.get("_src") or "").strip() == src]
    selected = details.get("_lab_record")
    if selected:
        return next((r for r in recs if r is selected), None)
    return recs[0] if len(recs) == 1 else None


def bundle_passports(ctx, paths, site_dir=None, sources=()) -> list[dict]:
    """Комплекты для всех готовых паспортов из generate(): по каждому —
    запись протокола, из которого взят состав (waste_passport.passport_index
    → record_for_passport), и bundle(). Черновики (ЧЕРНОВИК_) не
    комплектуются."""
    from ecodoc.development import waste_passport as wp

    index = wp.passport_index(ctx)
    out = []
    for p in paths:
        p = Path(p)
        if p.name.startswith(wp.DRAFT_PREFIX):
            continue
        m = re.search(r"(\d{11})", p.stem)
        _w, d = index.get(m.group(1), (None, {})) if m else (None, {})
        rec = record_for_passport(ctx, d) if d else None
        r = bundle(p, rec, site_dir=site_dir, sources=sources, passport_order=True)
        r["docx"] = str(p)
        if d.get("_lab_no"):
            r["protocol_no"] = d["_lab_no"]
        out.append(r)
    return out
