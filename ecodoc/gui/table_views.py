"""Настройки граф в профиле. Данные и значения полей здесь не сохраняются."""
from __future__ import annotations

import json
import re
from threading import Lock

from ecodoc.ai.config import config_dir
from ecodoc.core.atomic import write_text_atomic

_lock = Lock()
_NAMES = frozenset("objects waste_acts wastes fkko oos cross norms _pair _pwater "
                   "_wintake _wdischarge month quarter year".split())


def _path():
    return config_dir() / "table-views.json"


def _clean(raw):
    if not isinstance(raw, dict) or len(raw) > 100:
        raise ValueError("Не удалось прочитать список граф.")
    clean = {}
    for key, width in raw.items():
        if (not re.fullmatch(r"[a-zA-Z0-9_]{1,48}", key)
                or type(width) is not int or (width != 0 and not 72 <= width <= 720)):
            raise ValueError("Укажите ширину графы от 72 до 720 пикселей.")
        clean[key] = width
    return clean


def load():
    try:
        table = json.loads(_path().read_text("utf-8"))
        return {key: _clean(col) for key, col in table.items() if key in _NAMES}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def save(view, columns):
    if not isinstance(view, str) or view not in _NAMES:
        raise ValueError("Неизвестная таблица.")
    clean = _clean(columns)
    with _lock:
        tracking = load()
        if clean:
            tracking[view] = clean
        else:
            tracking.pop(view, None)
        _path().parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(_path(), json.dumps(tracking, indent=2))
    return tracking
