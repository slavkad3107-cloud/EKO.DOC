"""Связь строки платы с конкретным сохранённым листом текущей площадки."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re

from ecodoc.intake import sources
from ecodoc.parsers import page_image


def linked(row):
    return any((row.payment_doc, row.payment_page, row.payment_site_id,
                row.payment_file, row.payment_page_hash))


def label(row):
    text = str(row.payment_source or "").strip()
    if not linked(row):
        return text
    parts = [row.payment_file or "Документ", f"лист {row.payment_page}" if row.payment_page else "", text]
    return " · ".join(str(item) for item in parts if item)


def _site_id(path):

    key = f"{path.parent.name}/{path.name}".casefold()
    return hashlib.sha256(key.encode()).hexdigest()


def _page_number(value):
    return int(str(value)) if re.fullmatch(r"[1-9][0-9]{0,3}", str(value)) else 0


def _safe_file(site, folder, name):
    if not isinstance(name, str) or not name or any(c in name for c in "/\\:") or name in (".", ".."):
        return None
    try:
        path = (folder / name).resolve()
        if path.parent == folder and folder.parent == site and path.is_file():
            return path
    except (OSError, ValueError, RuntimeError):
        pass
    return None


class Evidence:
    def __init__(self, path):
        self.site = None
        self.site_id = ""
        self.docs = {}
        self._checked = {}
        self._originals = {}
        if path is None:
            return
        from ecodoc.core import workspace
        try:
            site = Path(path).resolve()
            if site.parent.parent != workspace.root().resolve() or not site.is_dir():
                return
            self.site = site
            self.site_id = _site_id(site)
            if sources.path_for(site).resolve().parent != site:
                return
            data = sources.load(site)
            for doc, rec in data["docs"].items():
                if (isinstance(rec, dict) and re.fullmatch(r"[0-9a-f]{16,40}", doc)
                        and doc not in (data.get("excluded") or {})):
                    self.docs[doc] = rec
        except (OSError, TypeError, AttributeError, ValueError, RuntimeError):
            self.docs.clear()

    def _page(self, doc, n):
        rec = self.docs.get(doc) or {}
        images = rec.get("images") or {}
        if not n or not isinstance(images, dict):
            return None
        total = _page_number(rec.get("pages_total"))
        if total and n > total:
            return None
        name = images.get(str(n))
        if name != page_image.image_name(doc, n):
            return None
        return _safe_file(self.site, page_image.pages_dir(self.site), name)

    def options(self):
        for doc, rec in self.docs.items():
            images = rec.get("images") or {}
            pages = sorted(n for k in images if (n := _page_number(k)) and self._page(doc, n)) \
                if isinstance(images, dict) else []
            yield dict(doc=doc, file=str(rec.get("file") or ""),
                       pages_total=_page_number(rec.get("pages_total")), image_pages=pages,
                       page_kind=str(rec.get("page_kind") or "page"), available=bool(pages),
                       reason="" if pages else "Нет сохранённых изображений листов.")

    def _original_ok(self, doc):
        if doc not in self._originals:
            name = self.docs[doc].get("file")
            folder = self.site / "attachments"
            original = _safe_file(self.site, folder, name)
            ok = True
            if original:
                h = hashlib.sha1()
                with original.open("rb") as f:
                    for part in iter(lambda: f.read(1024 * 1024), b""):
                        h.update(part)
                ok = h.hexdigest() == doc
            self._originals[doc] = ok
        return self._originals[doc]

    def original_pdf(self, doc, page):
        """Отдельная от платежей возможность просмотра листа сохранённого PDF."""
        rec = self.docs.get(doc) or {}
        name = rec.get("file")
        if not (self.site and type(page) is int and isinstance(name, str) and name.lower().endswith(".pdf")
                and _page_number(page) and page <= _page_number(rec.get("pages_total"))):
            return None
        try:
            path = _safe_file(self.site, self.site / "attachments", name)
            if path and self._original_ok(doc):

                import pymupdf
                with pymupdf.open(path) as pdf:
                    if (pdf.is_pdf and not pdf.needs_pass and page <= pdf.page_count
                            and not pdf[page - 1].rect.is_empty):
                        return path
        except (OSError, RuntimeError, ValueError, IndexError, ImportError):
            pass
        return None

    def _digest(self, doc, page):
        if (doc, page) not in self._checked:
            path = self._page(doc, page)
            if not path:
                return ""
            data = path.read_bytes()
            if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
                return ""
            import pymupdf
            try:
                pix = pymupdf.Pixmap(data)
                if not pix.width or not pix.height:
                    return ""
            except Exception:
                return ""
            self._checked[doc, page] = hashlib.sha256(data).hexdigest()
        return self._checked[doc, page]

    def check(self, row, *, attach=False):
        if not self.site_id or row.payment_site_id != self.site_id:
            return "Проверьте площадку первичного документа и выберите лист заново."
        doc = row.payment_doc
        if not isinstance(doc, str) or doc not in self.docs:
            return "Документ удалён, исключён или отсутствует на этой площадке."
        name = str(self.docs[doc].get("file") or "")
        if not name or (row.payment_file and row.payment_file != name):
            return "Изменилось имя документа. Сверьте источник заново."
        page = _page_number(row.payment_page)
        if not page:
            return "Выберите сохранённый лист документа."
        try:
            digest = self._digest(doc, page)
            if not digest:
                return f"Лист {page} отсутствует или повреждён. Проверьте первичный документ."
            if not self._original_ok(doc):
                return "Содержимое вложения изменилось. Повторите приём документа."
        except (OSError, ValueError):
            return "Не удалось прочитать лист или вложение. Проверьте доступность файла."
        if attach:
            row.payment_file, row.payment_page, row.payment_page_hash = name, page, digest
        if not row.payment_file or row.payment_page_hash != digest:
            return f"Лист {page} изменён или не сверен. Проверьте его и привяжите повторно."
        return ""


def _key(row):
    return tuple(str(k or "") for k in (row.payment_site_id, row.payment_doc, row.payment_page))


def prepare_save(ctx, prev, site):
    """Старые ссылки можно сохранить при правках других данных, но нельзя
    незаметно подтвердить новую картинку при повторном сохранении карточки.
    """
    rows = [r for r in (*ctx.pollutants, *ctx.wastes) if linked(r)]
    if not rows:
        return ""
    old = {_key(r): r for r in (*prev.pollutants, *prev.wastes) if linked(r)} if prev else {}
    evidence = Evidence(site)
    for row in rows:
        before = old.get(_key(row))
        if before and before.payment_page_hash:
            row.payment_file = before.payment_file
            row.payment_page_hash = before.payment_page_hash
            continue
        if row.payment_page in ("", None, 0, "0") and isinstance(row.payment_doc, str) \
                and row.payment_doc in evidence.docs and row.payment_site_id == evidence.site_id:
            row.payment_page = 0
            row.payment_page_hash = ""
            row.payment_file = str(evidence.docs[row.payment_doc].get("file") or "")
            continue
        error = evidence.check(row, attach=True)
        if error:
            return f"Плата за НВОС. {row.name or 'Строка платы'}. {error}"
    return ""
