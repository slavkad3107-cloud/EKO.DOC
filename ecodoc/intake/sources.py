"""Реестр источников: какие документы разобраны и какие их листы сохранены.

Отдельный файл `sources.json` рядом с `context.json`, потому что:
  * `context.json` пересохраняется целиком при каждом «Сохранить» и на каждом
    чанке приёма — держать там служебные сведения дорого;
  * `serialize.from_json` собирает контекст заново и выбрасывает незнакомые
    ключи — данные бы молча пропали.

Здесь только «паспорт» документа (имя, sha1, метод, число листов, снятые
картинки листов). Сами найденные значения и их выбор пользователем — уровнем
выше (кандидаты, следующий этап).
"""
from __future__ import annotations

from ecodoc.core.atomic import atomic_replace

import json
import threading
from pathlib import Path

FILE = "sources.json"
_LOCK = threading.Lock()


def path_for(site_dir: str | Path) -> Path:
    return Path(site_dir) / FILE


def load(site_dir: str | Path) -> dict:
    p = path_for(site_dir)
    if not p.exists():
        return {"version": 1, "docs": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        data.setdefault("docs", {})
        return data
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "docs": {}}


def save(site_dir: str | Path, data: dict) -> Path:
    p = path_for(site_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    atomic_replace(tmp, p)
    return p


def remember(site_dir: str | Path, sha1: str, *, file: str, method: str = "",
             page_kind: str = "page", pages_total: int = 0,
             images: dict | None = None, doc_type: str = "",
             origin: str = "", size: int = 0, received: str = "",
             batch: str = "") -> None:
    """Записать/дополнить паспорт документа (дозаписи не затирают снятые листы)."""
    if not sha1:
        return
    with _LOCK:
        data = load(site_dir)
        rec = data["docs"].setdefault(sha1, {})
        rec.update({k: v for k, v in (
            ("file", file), ("method", method), ("page_kind", page_kind),
            ("pages_total", pages_total), ("doc_type", doc_type),
            ("origin", origin), ("size", size), ("received", received),
            ("batch", batch)) if v})
        if images:
            rec.setdefault("images", {}).update({str(k): v for k, v in images.items()})
        save(site_dir, data)


def exclude(site_dir: str | Path, sha1: str, file: str = "") -> None:
    """Исключить документ насовсем: запись убирается, sha1 запоминается —
    повторная загрузка того же файла не примется (пользователь удалил файл,
    «чтобы данные из него не грузились»)."""
    from datetime import date
    if not sha1:
        return
    with _LOCK:
        data = load(site_dir)
        rec = data["docs"].pop(sha1, None) or {}
        data.setdefault("excluded", {})[sha1] = {
            "file": file or rec.get("file", ""), "when": date.today().isoformat()}
        save(site_dir, data)


def unexclude(site_dir: str | Path, sha1: str) -> bool:
    with _LOCK:
        data = load(site_dir)
        gone = (data.get("excluded") or {}).pop(sha1, None) is not None
        if gone:
            save(site_dir, data)
        return gone


def excluded(site_dir: str | Path) -> dict:
    """{sha1: {file, when}} — документы, исключённые пользователем."""
    return load(site_dir).get("excluded") or {}


def doc_by_sha(site_dir: str | Path, sha1: str) -> dict | None:
    return load(site_dir)["docs"].get(sha1)


def _named(data: dict, name: str) -> list[tuple[str, dict]]:
    """Записи реестра с этим именем файла — от ранней к поздней: по дате
    приёма (received, ISO), при равной — по порядку записи в реестре."""
    hits = [(str(rec.get("received") or ""), i, sha, rec)
            for i, (sha, rec) in enumerate((data.get("docs") or {}).items())
            if isinstance(rec, dict) and rec.get("file") == name]
    return [(sha, rec) for _when, _i, sha, rec in sorted(hits, key=lambda h: h[:2])]


def shas_by_name(site_dir: str | Path, name: str) -> list[str]:
    """Все sha1 документов с этим именем файла — от раннего к позднему. Имя
    не уникально: в настоящих данных объекта испытаний «акт отходов 2 кв 26.docx»
    принят дважды с разным содержимым (волна ЗБ, Х-22)."""
    return [sha for sha, _rec in _named(load(site_dir), name)] if name else []


def sha_by_name(site_dir: str | Path, name: str) -> str:
    """sha1 документа по имени файла (последний с таким именем). Было —
    ПЕРВЫЙ, вопреки этой строке: «Переразобрать» второго документа с тем же
    именем брал из кэша текст первого (Х-22). Где sha1 известен — работать по
    нему, имя не уникально (см. shas_by_name)."""
    return (shas_by_name(site_dir, name) or [""])[-1]


def kind_of(site_dir: str | Path, file: str) -> str:
    """Машинный класс документа (см. intake/classify.KINDS) по имени файла:
    doc_type из реестра (при нескольких записях с этим именем — последней,
    как sha_by_name), а для старых записей без него — по имени."""
    from ecodoc.intake import classify
    name = str(file or "").split(" (лист")[0]
    if name:
        for _sha, rec in reversed(_named(load(site_dir), name)):
            if rec.get("doc_type"):
                return rec["doc_type"]
    return classify.classify_name(name).kind


def kept_images(site_dir: str | Path) -> set[str]:
    """Имена всех картинок листов, на которые ссылается реестр (для чистки)."""
    out: set[str] = set()
    for rec in load(site_dir)["docs"].values():
        out.update((rec.get("images") or {}).values())
    return out
