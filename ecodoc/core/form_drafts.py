"""Локальные черновики полей. Изменение базы возможно только через обычное сохранение."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import datetime

from ecodoc.ai.config import config_dir
from ecodoc.core import workspace
from ecodoc.core.atomic import write_text_atomic

_lock = threading.Lock()
_key = re.compile(r"(?:organization\.\w+|period\.year|extra\.[\w.]+)")
_max_count = 8


def _file(org: str, site: str):
    p = workspace.site_dir(org, site) / "context.json"
    if not p.is_file():
        raise FileNotFoundError("Не найдена площадка для черновика.")
    name = hashlib.sha256(str(p.resolve()).encode("utf-8")).hexdigest()
    return config_dir() / "form_drafts" / (name + ".json")


def _records(path):
    if not path.exists():
        return []
    records = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise ValueError("Повреждён локальный черновик. База площадки не затронута.")
    return records


def recent(org: str, site: str) -> list:
    with _lock:
        return [r for r in _records(_file(org, site)) if r.get("fields")]


def put(org: str, site: str, record: dict) -> None:
    """Пустые поля закрывают конкретный черновик. Поздний пакет не оживит его."""
    ident = record["id"]
    seq, version, fields = record["seq"], record["version"], record["fields"]
    if not (isinstance(ident, str) and re.fullmatch(r"[a-zA-Z0-9-]{8,80}", ident)
            and isinstance(seq, int) and seq > 0 and isinstance(version, str)
            and 0 < len(version) <= 256 and isinstance(fields, dict) and len(fields) <= 300):
        raise ValueError("Не удалось распознать черновик.")
    if not all(_key.fullmatch(k) and len(k) <= 200 and isinstance(v, (str, bool))
               for k, v in fields.items()) or len(json.dumps(fields)) > 200000:
        raise ValueError("Не удалось сохранить поля локального черновика.")
    with _lock:
        path = _file(org, site)
        records = _records(path)
        if any(r["id"] == ident and r["seq"] >= seq for r in records):
            return
        item = {"id": ident, "version": version, "seq": seq, "fields": fields,
                "date": datetime.now().strftime("%d.%m.%Y %H:%M")}
        others = [r for r in records if r["id"] != ident]
        rows = [item, *others]
        # Отметки закрытия храним отдельно от незаконченной работы.
        keep = [r for r in rows if r["fields"]][:_max_count]
        keep.extend([r for r in rows if not r["fields"]][:_max_count])
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, json.dumps(keep, ensure_ascii=False))
