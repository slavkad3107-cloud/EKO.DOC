"""Замок площадки между потоками и процессами (волна ЗП-1, зона S1, P9-23,
14.11.2026).

Что было: признак «идёт приём» жил в множестве процесса (intake._BUSY): второй
приём той же площадки входил без отказа, выход первого сбрасывал признак, пока
второй ещё шёл; шесть сохраняющих действий окна о приёме не знали; приём из
командной строки и второе окно признака не видели. Приём читает базу в начале
и пишет в конце (минуты OCR и ИИ) — любое сохранение между этими точками он
молча затирал, а действие, закончившееся после приёма, затирало приём.

Что стало (имена — договор между зонами, менять нельзя):

  SiteBusy(RuntimeError)      — текст для пользователя: «Идёт приём документов
                                по площадке «…» (с ЧЧ:ММ, в этом окне | в другом
                                окне или в командной строке) — изменение не
                                записано. Дождитесь окончания и повторите.»
  intake_lock(org, site, what) — менеджер контекста долгого действия (приём,
                                «удалить файл из приёма»): запись в словаре
                                процесса {ключ площадки: что, с какого времени,
                                поток-владелец} + файл-замок вне OneDrive
                                config_dir()/locks/<sha1 пути папки площадки>.lock,
                                удерживаемый замком операционной системы
                                (msvcrt.locking, как parsers/ocr_finereader._machine_lock)
                                всё время действия. Уже занято — сразу SiteBusy,
                                без ожидания. Упавший процесс замок отпускает сам —
                                «протухших» замков не бывает. Повторный вход того
                                же потока допускается (вложенный вызов).
  is_busy(org, site)          — словарь процесса либо файл-замок, занятый другим
                                процессом.
  write_guard(org, site)      — SiteBusy, если площадку держит приём другого
                                потока или процесса; поток-владелец проходит.
                                Зовётся первой строкой workspace.save_context —
                                единственной точки записи базы.
  update(org, site)           — короткий замок «прочитал — изменил — записал»
                                для быстрых действий: поток — RLock на площадку,
                                процессы — файл-замок <sha1>.upd.lock того же
                                каталога, ожидание до 10 с, затем SiteBusy. Идущий
                                приём — сразу SiteBusy. Приём берёт этот же замок
                                на всё время (дождавшись начатого быстрого
                                действия, до 10 с): быстрое действие, прочитавшее
                                базу до приёма, не запишет её после него.

Вне рабочего пространства (org или site пусты) все функции — пустые: замка нет.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path

INTAKE = "приём документов"
UPDATE = "сохранение изменений"
WAIT_S = 10.0                     # ожидание быстрого действия (update) — до 10 с
_POLL_S = 0.1

HERE = "в этом окне"
ELSEWHERE = "в другом окне или в командной строке"


class SiteBusy(RuntimeError):
    """Площадку держит долгое действие (приём) — изменение не записано.

    Атрибуты: org, site, what (что идёт), since (ЧЧ:ММ), here (в этом
    процессе), busy = True (для ответа окна {"error", "busy": true})."""

    busy = True

    def __init__(self, site: str = "", since: str = "", here: bool = True,
                 what: str = INTAKE, org: str = ""):
        self.org, self.site, self.since = str(org or ""), str(site or ""), str(since or "")
        self.here, self.what = bool(here), str(what or INTAKE)
        where = HERE if self.here else ELSEWHERE
        when = f"с {self.since}, " if self.since else ""
        super().__init__(f"Идёт {self.what} по площадке «{self.site}» ({when}{where}) — "
                         f"изменение не записано. Дождитесь окончания и повторите.")


# ── ключ площадки и файлы-замки ─────────────────────────────────────────────

def _key(org: str, site: str) -> str:
    """Ключ площадки — нормализованный полный путь её папки: разные написания
    одного имени (slug) дают одну площадку."""
    from ecodoc.core import workspace
    d = workspace.site_dir(org, site)
    try:
        d = d.resolve()
    except OSError:
        d = d.absolute()
    return os.path.normcase(str(d))


def _lock_path(key: str, suffix: str = ".lock") -> Path:
    from ecodoc.ai.config import config_dir
    d = config_dir() / "locks"
    d.mkdir(parents=True, exist_ok=True)
    return d / (hashlib.sha1(key.encode("utf-8")).hexdigest() + suffix)


def _now() -> tuple[str, str]:
    t = datetime.now()
    return t.strftime("%H:%M"), t.isoformat(timespec="seconds")


try:                                  # Windows: замок байтового диапазона
    import msvcrt as _msvcrt
except ImportError:                   # pragma: no cover — не Windows
    _msvcrt = None
try:                                  # pragma: no cover — не Windows
    import fcntl as _fcntl
except ImportError:
    _fcntl = None


def _try_file_lock(path: Path, info: dict):
    """Открыть файл-замок и запереть его первый байт; None — заперт другим
    (процессом или другим дескриптором). Остальные байты — сведения о
    держателе (что, с какого времени, процесс), их читает отказ другого
    процесса. Без механизма замков ОС — пустой объект (замок только в
    словаре процесса)."""
    try:
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0))
    except OSError:
        return _NoFile()
    f = os.fdopen(fd, "r+b", buffering=0)
    try:
        if _msvcrt is not None:
            f.seek(0)
            _msvcrt.locking(f.fileno(), _msvcrt.LK_NBLCK, 1)
        elif _fcntl is not None:      # pragma: no cover
            _fcntl.flock(f.fileno(), _fcntl.LOCK_EX | _fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    try:
        f.seek(0)
        f.write(b"L" + json.dumps(info, ensure_ascii=False).encode("utf-8"))
        f.truncate()
    except OSError:
        pass
    return f


class _NoFile:
    """Файл-замок не создать (нет доступа к папке настроек): замок — только
    в словаре процесса."""

    def close(self):
        pass


def _release_file(f) -> None:
    if f is None or isinstance(f, _NoFile):
        return
    try:
        if _msvcrt is not None:
            f.seek(0)
            _msvcrt.locking(f.fileno(), _msvcrt.LK_UNLCK, 1)
        elif _fcntl is not None:      # pragma: no cover
            _fcntl.flock(f.fileno(), _fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        f.close()
    except OSError:
        pass


def _held_elsewhere(path: Path) -> dict | None:
    """Сведения держателя файла-замка, если он заперт (другим процессом или
    дескриптором); None — свободен. Проверка чтением первого байта: запертый
    байт не читается — сам замок при этом не берётся и чужой попытке не
    мешает."""
    try:
        if not path.exists():
            return None
    except OSError:
        return None
    if _msvcrt is not None:
        try:
            with open(path, "rb") as g:
                g.read(1)
            return None
        except PermissionError:
            pass
        except OSError:
            return None
    elif _fcntl is not None:          # pragma: no cover
        try:
            with open(path, "rb") as g:
                try:
                    _fcntl.flock(g.fileno(), _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                    _fcntl.flock(g.fileno(), _fcntl.LOCK_UN)
                    return None
                except OSError:
                    pass
        except OSError:
            return None
    else:                             # pragma: no cover
        return None
    try:
        with open(path, "rb") as g:
            g.seek(1)
            data = json.loads(g.read().decode("utf-8") or "{}")
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# ── словарь процесса ─────────────────────────────────────────────────────────
_GUARD = threading.Lock()
_HELD: dict[str, dict] = {}            # ключ → {what, since, at, thread, org, site, depth, fh}
_UPD_LOCKS: dict[str, threading.RLock] = {}
_UPD_HELD: dict[str, dict] = {}        # ключ → {thread, depth, fh} — файл-замок update


def _upd_rlock(key: str) -> threading.RLock:
    with _GUARD:
        lock = _UPD_LOCKS.get(key)
        if lock is None:
            lock = _UPD_LOCKS[key] = threading.RLock()
        return lock


def _busy_error(org: str, site: str, rec: dict | None, here: bool) -> SiteBusy:
    rec = rec or {}
    return SiteBusy(site=rec.get("site") or site, since=rec.get("since", ""), here=here,
                    what=rec.get("what") or INTAKE, org=rec.get("org") or org)


def _holder(key: str) -> tuple[dict | None, bool]:
    """(сведения, в этом процессе) о долгом действии на площадке; (None, …) — нет."""
    with _GUARD:
        rec = _HELD.get(key)
        if rec is not None:
            return dict(rec), True
    info = _held_elsewhere(_lock_path(key))
    if info is None:
        return None, False
    with _GUARD:                       # мог взять поток этого процесса за это время
        rec = _HELD.get(key)
        if rec is not None:
            return dict(rec), True
    return info, False


def busy_info(org: str, site: str) -> dict | None:
    """Что держит площадку: {what, since, here, site, org}; None — свободна."""
    if not (org and site):
        return None
    rec, here = _holder(_key(org, site))
    if rec is None:
        return None
    return {"what": rec.get("what") or INTAKE, "since": rec.get("since", ""), "here": here,
            "site": rec.get("site") or site, "org": rec.get("org") or org}


def is_busy(org: str, site: str) -> bool:
    """Идёт ли долгое действие (приём) по площадке — в этом процессе или в
    другом (окно, командная строка)."""
    return busy_info(org, site) is not None


def write_guard(org: str, site: str) -> None:
    """SiteBusy, если площадку держит приём другого потока или процесса;
    поток-владелец (сам приём) проходит. Вне рабочего пространства — ничего."""
    if not (org and site):
        return
    key = _key(org, site)
    rec, here = _holder(key)
    if rec is None:
        return
    if here and rec.get("thread") == threading.get_ident():
        return
    raise _busy_error(org, site, rec, here)


# ── долгое действие ─────────────────────────────────────────────────────────

def _acquire_upd(key: str, org: str, site: str, wait_s: float, me: int,
                 abort=None) -> None:
    """Замок быстрых действий площадки (поток + процесс), ожидание до wait_s.
    Повторный вход того же потока — счётчик глубины. abort() — проверка на
    каждом шаге ожидания: вернула исключение — ожидание прерывается им."""
    rlock = _upd_rlock(key)
    deadline = time.time() + max(0.0, wait_s)
    while not rlock.acquire(timeout=_POLL_S):
        err = abort() if abort else None
        if err is not None:
            raise err
        if time.time() >= deadline:
            raise SiteBusy(site=site, since="", here=True, what=UPDATE, org=org)
    try:
        with _GUARD:
            rec = _UPD_HELD.get(key)
            if rec is not None and rec["thread"] == me:
                rec["depth"] += 1
                return
        since, at = _now()
        info = {"what": UPDATE, "since": since, "at": at, "pid": os.getpid(),
                "org": org, "site": site}
        path = _lock_path(key, ".upd.lock")
        while True:
            fh = _try_file_lock(path, info)
            if fh is not None:
                break
            err = abort() if abort else None
            if err is not None:
                raise err
            if time.time() >= deadline:
                held = _held_elsewhere(path) or {}
                raise SiteBusy(site=held.get("site") or site, since=held.get("since", ""),
                               here=False, what=held.get("what") or UPDATE, org=org)
            time.sleep(_POLL_S)
        with _GUARD:
            _UPD_HELD[key] = {"thread": me, "depth": 1, "fh": fh}
    except BaseException:
        rlock.release()
        raise


def _release_upd(key: str, me: int) -> None:
    fh = None
    with _GUARD:
        rec = _UPD_HELD.get(key)
        if rec is not None and rec["thread"] == me:
            rec["depth"] -= 1
            if rec["depth"] <= 0:
                _UPD_HELD.pop(key, None)
                fh = rec["fh"]
    _release_file(fh)
    try:
        _upd_rlock(key).release()
    except RuntimeError:
        pass


@contextlib.contextmanager
def intake_lock(org: str, site: str, what: str = INTAKE):
    """Долгое действие по площадке (приём, «удалить файл из приёма»).

    Занято другим потоком или процессом — сразу SiteBusy (без ожидания);
    неудачная попытка чужой признак не сбрасывает. Повторный вход того же
    потока допускается. Вне рабочего пространства — без замка."""
    if not (org and site):
        yield None
        return
    key = _key(org, site)
    me = threading.get_ident()
    with _GUARD:
        rec = _HELD.get(key)
        if rec is not None:
            if rec["thread"] != me:
                raise _busy_error(org, site, rec, True)
            rec["depth"] += 1
    if rec is not None:                    # вложенный вход того же потока
        try:
            yield rec
        finally:
            _drop_intake(key, me)
        return

    def other_intake():
        """Приём этой площадки уже держит другой поток или процесс — ошибка."""
        held, here = _holder(key)
        if held is None or (here and held.get("thread") == me):
            return None
        return _busy_error(org, site, held, here)

    err = other_intake()
    if err is not None:                    # занято — сразу отказ, без ожидания
        raise err
    # быстрое действие, начатое до приёма, сначала дописывает базу (ожидание до
    # 10 с) — приём не читает базу до этой записи; приём держит этот замок до
    # конца, новые быстрые действия отказывают сразу (write_guard в update)
    _acquire_upd(key, org, site, WAIT_S, me, abort=other_intake)
    try:
        with _GUARD:
            rec = _HELD.get(key)
            if rec is not None:            # другой поток успел раньше
                raise _busy_error(org, site, rec, True)
            since, at = _now()
            info = {"what": what or INTAKE, "since": since, "at": at, "pid": os.getpid(),
                    "org": org, "site": site}
            fh = _try_file_lock(_lock_path(key), info)
            if fh is None:
                raise _busy_error(org, site, _held_elsewhere(_lock_path(key)), False)
            rec = dict(info, thread=me, depth=1, fh=fh)
            _HELD[key] = rec
    except BaseException:
        _release_upd(key, me)
        raise
    try:
        yield rec
    finally:
        _drop_intake(key, me)
        _release_upd(key, me)


def _drop_intake(key: str, me: int) -> None:
    # файл отпускается раньше, чем запись словаря: в промежутке площадка
    # видна занятой «в этом окне», а не «в другом окне»
    with _GUARD:
        rec = _HELD.get(key)
        if rec is not None and rec["thread"] == me:
            rec["depth"] -= 1
            if rec["depth"] <= 0:
                _release_file(rec.get("fh"))
                _HELD.pop(key, None)


# ── быстрое действие ────────────────────────────────────────────────────────

@contextlib.contextmanager
def update(org: str, site: str, wait_s: float = WAIT_S):
    """Короткий замок «прочитал — изменил — записал» для быстрых действий окна
    (отметка «сдано», правка ФККО, решение по кандидату …): идёт приём другого
    потока или процесса — сразу SiteBusy; другое быстрое действие той же
    площадки — ожидание до wait_s (поток — RLock, процессы — файл-замок), затем
    SiteBusy. Вне рабочего пространства — без замка."""
    if not (org and site):
        yield None
        return
    write_guard(org, site)
    key = _key(org, site)
    me = threading.get_ident()
    _acquire_upd(key, org, site, wait_s, me)
    try:
        yield None
    finally:
        _release_upd(key, me)
