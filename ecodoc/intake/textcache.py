"""Кэш извлечённого текста документов — чтобы переразобрать без исходника.

Исходники после анализа удаляются (данные уже в базе), и до сих пор новая
версия программы не могла ничего добрать из старого ООС: эколог видел
«ООС не распознан» и должен был грузить файл заново. Теперь текст (по
листам) хранится в `texts/<sha1>.json.gz` рядом с context.json — это
килобайты, а «Переразобрать» в ЗАГРУЗКЕ работает и для удалённых файлов.
"""
from __future__ import annotations

from ecodoc.core.atomic import atomic_replace

import gzip
import json
import zlib
from functools import lru_cache
from pathlib import Path

DIR = "texts"


def _dir(site_dir: str | Path) -> Path:
    return Path(site_dir) / DIR


def path_for(site_dir: str | Path, sha1: str) -> Path:
    return _dir(site_dir) / f"{sha1}.json.gz"


def has(site_dir: str | Path, sha1: str) -> bool:
    return bool(sha1) and path_for(site_dir, sha1).exists()


def save(site_dir: str | Path, sha1: str, doc) -> Path | None:
    """Сохранить текст документа (ExtractedDoc) под его sha1."""
    if not sha1 or doc is None:
        return None
    pages = list(getattr(doc, "pages", None) or [])
    text = getattr(doc, "text", "") or ""
    if not pages and text:
        pages = [text]
    if not any(p.strip() for p in pages):
        return None
    d = _dir(site_dir)
    d.mkdir(parents=True, exist_ok=True)
    payload = {"file": Path(getattr(doc, "path", "документ")).name,
               "method": getattr(doc, "method", ""),
               "page_kind": getattr(doc, "page_kind", "page"),
               "pages": pages}
    p = path_for(site_dir, sha1)
    tmp = p.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    atomic_replace(tmp, p)
    return p


def _read(p: Path):
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            data = json.load(f)
        pages = data.get("pages") if isinstance(data, dict) else None
        if not (isinstance(pages, list) and all(isinstance(s, str) for s in pages)
                and any(s.strip() for s in pages)):
            raise ValueError("Нет читаемых страниц")
        return data, ""
    except FileNotFoundError:
        return None, ""
    except (gzip.BadGzipFile, EOFError, zlib.error, ValueError, RecursionError):
        return None, "Сохранённый текст повреждён или пуст. Повторно загрузите оригинал."
    except OSError:
        return None, "Сохранённый текст недоступен. Проверьте OneDrive и доступ к файлу или загрузите оригинал ещё раз."


@lru_cache(maxsize=2048)
def _local_status(p, stamp):
    """Запоминаем только статус для списка, без текстов заказчика."""
    data, message = _read(p)
    return len(data["pages"]) if data else 0, message


def _short(count, expected):
    return (count and str(expected).isdecimal() and count < int(expected))


def _short_message(count, expected):
    return f"Сохранён неполный текст ({count} из {expected} листов). Повторно загрузите оригинал."


def status(site_dir, sha1, expected=0):
    """Проверка без загрузки всей облачной папки при открытии списка."""
    if not sha1:
        return False, ""
    p = path_for(site_dir, sha1).absolute()
    try:
        st = p.stat()
    except FileNotFoundError:
        return False, ""
    except OSError:
        return False, "Не удаётся открыть текст. Проверьте доступ к файлу и OneDrive."
    if getattr(st, "st_file_attributes", 0) & 0x00401000:
        return False, "Текст хранится в OneDrive. Скачайте файл на компьютер или загрузите оригинал повторно."
    count, issue = _local_status(p, (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino))
    if _short(count, expected):
        return False, _short_message(count, expected)
    return bool(count), issue


def load_checked(site_dir, sha1, path=None, expected=0):
    if not sha1:
        return None, ""
    from ecodoc.parsers.text_extract import ExtractedDoc
    data, message = _read(path_for(site_dir, sha1))
    if data is None:
        return None, message
    pages = data["pages"]
    if _short(len(pages), expected):
        return None, _short_message(len(pages), expected)
    name = Path(str(data.get("file") or "документ")).name
    virt = Path(path) if path else Path(site_dir) / "attachments" / name
    doc = ExtractedDoc(virt, "\n".join(pages), pages,
                       data.get("method") or "cache", page_kind=data.get("page_kind") or "page")
    doc.from_cache = True
    return doc, ""


def load(site_dir: str | Path, sha1: str, path: str | Path | None = None):
    """Прежний интерфейс для потребителей, которым нужен только текст."""
    return load_checked(site_dir, sha1, path)[0]


def forget(site_dir: str | Path, sha1: str) -> bool:
    p = path_for(site_dir, sha1)
    try:
        p.unlink()
        return True
    except OSError:
        return False
