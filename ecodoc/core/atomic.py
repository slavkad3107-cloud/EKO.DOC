"""Атомарная замена файла с повторами: OneDrive держит только что
записанные файлы (WinError 5 на candidates.tmp → candidates.json, 18.10.2026).

Волна ЗП-1, зона S1 (P9-24, 14.11.2026):

  * write_text_atomic / write_bytes_atomic — временный файл в той же папке с
    уникальным именем «<имя>.<pid>.<поток>.<6 знаков>.tmp» (раньше у всех
    писателей одно имя «context.json.tmp»: два потока, сохранявшие базу
    одновременно, заменяли файл друг друга — FileNotFoundError и
    PermissionError, 3 отказа из 50 у пробника), замок потока на путь вокруг
    замены и удаление временного файла при любом исходе;
  * atomic_replace после всех повторов бросает BusyFileError (наследник
    PermissionError) с понятным текстом вместо сырого «[Errno 13] Permission
    denied» и убирает временный файл; запасной прямой записи поверх
    (path.write_bytes) больше нет — она не атомарна и при отказе оставляла
    остаток, а прежний файл и так цел.
"""
from __future__ import annotations

import os
import secrets
import threading
import time
from pathlib import Path

_sleep = time.sleep

BUSY_TEXT = ("Файл {name} занят другой программой (синхронизация OneDrive, антивирус, "
             "другое окно ЭКО.DOC) — данные не записаны, прежний файл цел. "
             "Повторите через минуту.")


class BusyFileError(PermissionError):
    """Файл не удалось заменить после всех повторов: его держит другая
    программа. Прежнее содержимое цело, новое не записано. str() — текст для
    пользователя (без «Errno»), filename — полный путь, cause — последний
    исходный отказ операционной системы."""

    def __init__(self, path, cause: BaseException | None = None):
        p = Path(path)
        super().__init__(BUSY_TEXT.format(name=p.name))
        self.filename = str(p)
        self.cause = cause

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else BUSY_TEXT.format(name=Path(self.filename).name)




_PATH_LOCKS: dict[str, threading.RLock] = {}
_PATH_LOCKS_GUARD = threading.Lock()


def _key(path: Path) -> str:
    try:
        p = path.resolve()
    except OSError:
        p = path.absolute()
    return os.path.normcase(str(p))


def path_lock(path) -> threading.RLock:
    """Замок потока на путь (общий для всех писателей этого файла в процессе)."""
    key = _key(Path(path))
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = _PATH_LOCKS[key] = threading.RLock()
        return lock


def tmp_path(path) -> Path:
    """Уникальное имя временного файла рядом с path:
    «<имя>.<pid>.<поток>.<6 знаков>.tmp»."""
    p = Path(path)
    return p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}."
                       f"{secrets.token_hex(3)}.tmp")


def _unlink(p: Path) -> None:
    try:
        p.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


def read_before_replace(path: Path) -> bytes:
    """Та же выдержка при блокировке OneDrive, что при атомарной замене."""
    for attempt in range(7):
        try:
            return path.read_bytes()
        except PermissionError as exc:
            if attempt == 6:
                raise BusyFileError(path, exc) from exc
            _sleep(0.5 * (attempt + 1))


def atomic_replace(tmp, path, tries: int = 6, pause: float = 0.5) -> None:
    """tmp → path через os.replace; при PermissionError повторяем до tries раз
    (пауза растёт: pause, 2·pause, …), затем снимаем «только чтение» и
    пробуем ещё раз. Не вышло — BusyFileError: прежний path цел, tmp удалён."""
    tmp, path = Path(tmp), Path(path)
    last: BaseException | None = None
    for i in range(max(1, int(tries))):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as e:
            last = e
            _sleep(pause * (i + 1))
    try:
        if path.exists():
            os.chmod(path, 0o666)
        os.replace(tmp, path)
        return
    except PermissionError as e:
        last = e
    _unlink(tmp)
    raise BusyFileError(path, last) from last


def write_bytes_atomic(path, data: bytes, tries: int = 6, pause: float = 0.5) -> Path:
    """Записать байты в path атомарно: уникальный временный файл рядом →
    замена под замком пути. Временный файл не остаётся ни при каком исходе;
    занятый файл — BusyFileError (прежнее содержимое цело)."""
    path = Path(path)
    tmp = tmp_path(path)
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        with path_lock(path):
            atomic_replace(tmp, path, tries=tries, pause=pause)
    finally:
        _unlink(tmp)
    return path


def write_text_atomic(path, text: str, encoding: str = "utf-8", newline: str | None = None,
                      tries: int = 6, pause: float = 0.5) -> Path:
    """Записать текст в path атомарно (как Path.write_text: newline=None —
    перевод строк платформы, newline="" — как есть)."""
    path = Path(path)
    tmp = tmp_path(path)
    try:
        with open(tmp, "w", encoding=encoding, newline=newline) as f:
            f.write(text)
        with path_lock(path):
            atomic_replace(tmp, path, tries=tries, pause=pause)
    finally:
        _unlink(tmp)
    return path


def clean_orphans(folder, max_age_s: float = 86400, pattern: str = "*.tmp") -> int:
    """Удалить в папке (без подпапок) осиротевшие временные файлы старше
    max_age_s секунд — остатки прошлых сбоев записи. Свежие не трогаются:
    их может писать другой поток или процесс прямо сейчас. Возвращает число
    удалённых; ошибки доступа молча пропускаются."""
    gone = 0
    try:
        items = list(Path(folder).glob(pattern))
    except OSError:
        return 0
    edge = time.time() - max_age_s
    for p in items:
        try:
            if p.is_file() and p.stat().st_mtime < edge:
                p.unlink()
                gone += 1
        except OSError:
            continue
    return gone
