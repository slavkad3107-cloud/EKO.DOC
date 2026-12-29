"""Сравнение общей карточки с копиями. Не откатывает базу площадки."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ecodoc.core import base_backup, site_lock, workspace
from ecodoc.core.atomic import write_bytes_atomic, write_text_atomic
from ecodoc.core.models import Organization


def _read_copy(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if path.name == "context.json":
            data = data["organization"]
    except (ValueError, KeyError, TypeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if k in Organization.__dataclass_fields__
            and isinstance(v, str) and v.strip()}


def _token(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def history(org: str) -> dict:
    folder = workspace.org_dir(org)
    path = folder / "org.json"
    raw = path.read_bytes()
    try:
        workspace.read_org(org)
        broken = False
    except (ValueError, TypeError):
        broken = True
    current = {} if broken else _read_copy(path)
    rows = []
    seen = set()

    def add(source: Path, label: str):
        values = _read_copy(source)
        if not (values.get("name") or values.get("inn") or values.get("short_name")):
            return
        token = _token(json.dumps(values, sort_keys=True).encode("utf-8"))
        if token in seen or values == current:
            return
        rows.append({"id": token, "source": label, "values": values})
        seen.add(token)

    sites = sorted(d for d in folder.iterdir() if d.is_dir() and (d / "context.json").is_file())
    backups = [(b["date"], d.name, Path(b["path"])) for d in sites
               for b in base_backup.list_backups(org, d.name)]
    for day, site, backup in sorted(backups, reverse=True):
        label = f"{base_backup.ru_date(day)} · {site}"
        add(backup / "org.json", label + " · общая карточка")
        add(backup / "context.json", label + " · данные площадки")
    for d in sites:
        add(d / "context.json", d.name + " · локальная копия в данных площадки")
    return {"broken": broken, "version": _token(raw), "copies": rows}


def restore_broken(org: str, version: str, token: str) -> dict:
    """Ремонт только нечитаемой карточки. Путь и данные копии определяет сервер."""
    with site_lock.update(org, "org.json"):
        state = history(org)
        if not state["broken"] or version != state["version"]:
            raise ValueError("Карточка изменилась или уже читается. Перечитайте данные.")
        row = next((r for r in state["copies"] if r["id"] == token), None)
        if row is None:
            raise ValueError("Копия отсутствует или изменилась. Выберите заново.")
        path = workspace.org_dir(org) / "org.json"
        raw = path.read_bytes()
        if _token(raw) != version:
            raise ValueError("Файл реквизитов изменился. Перечитайте данные.")
        saved = path.with_name("org.json.до-восстановления-" + version[:16])
        write_bytes_atomic(saved, raw)
        write_text_atomic(path, json.dumps(row["values"], ensure_ascii=False, indent=2))
        return {"ok": True, "saved": saved.name}
