"""Сетевой режим для процесса программы. В профиль попадает только выбор режима."""
from __future__ import annotations

import ipaddress
import os
import sys
import threading
from pathlib import Path
from urllib import parse, request

from ecodoc.core.atomic import write_text_atomic

_lock = threading.RLock()
_started = False
_forced = False
_disabled = False
_installed = False
_NOTICE = "Режим без сети. Внешние запросы отключены. Настройка доступна в разделе «Сервис»."


def _path() -> Path:
    from ecodoc.ai.config import config_dir
    return config_dir() / "network-mode.txt"


def _env() -> bool:
    return os.environ.get("ECODOC_NETWORK_MODE", "").strip().lower() == "offline"


def _read() -> bool:
    try:

        return _path().read_text("utf8").strip() != "online"
    except FileNotFoundError:
        return False
    except (OSError, UnicodeError):
        return True


def offline() -> bool:

    return _disabled or _env()


def state() -> dict:
    return {"offline": offline(), "forced": _forced or _env()}


def begin() -> dict:
    """Вызывается до запуска фоновых задач и при открытии обычного окна."""
    global _started, _forced, _disabled, _installed
    with _lock:
        if not _started:
            _forced = _env() or os.environ.get("ECODOC_OFFLINE", "").lower() in {"1", "yes", "on", "true"}
            _disabled = _forced or _read()
            _started = True
        if not _installed:
            sys.addaudithook(_guard)
            _installed = True
    return state()


def choose(value: bool) -> dict:
    global _disabled
    if type(value) is not bool:
        raise ValueError("Укажите режим подключения.")
    with _lock:
        if _forced or _env():
            raise ValueError("Режим без сети задан при запуске. Для смены режима откройте обычную версию.")
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, "offline" if value else "online")
        _disabled = value
        return state()


def _loopback(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback and "%" not in host
    except ValueError:
        return False


def local_url(url: str) -> bool:
    try:
        if not isinstance(url, str) or "\\" in url or any(c.isspace() for c in url):
            return False
        p = parse.urlsplit(url)
        return bool(p.scheme in ("http", "https") and p.username is None
                    and _loopback(p.hostname) and p.port != 0)
    except ValueError:
        return False


def open_local_or_default(req, timeout, context=None):
    if offline():
        return local_open(req, timeout, context)
    if context is not None:
        return request.urlopen(req, timeout=timeout, context=context)
    return request.urlopen(req, timeout=timeout)


def _guard(event, args):

    if event not in ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
                     "socket.sendto", "urllib.Request") or not _disabled:
        return
    if event == "urllib.Request":
        if not local_url(args[0]):
            raise OSError(_NOTICE)
        return
    if event in ("socket.connect", "socket.sendto"):
        if not isinstance(args[1], tuple):
            return
        host = args[1][0]
    else:
        host = args[0]
    if host is not None and not _loopback(host):
        raise OSError(_NOTICE)


class _LocalRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not local_url(newurl):
            raise OSError(_NOTICE)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def local_open(req, timeout, context=None):
    target = req if isinstance(req, str) else req.full_url
    if not local_url(target):
        raise OSError(_NOTICE)

    return request.build_opener(request.ProxyHandler({}), _LocalRedirect(),
                                request.HTTPSHandler(context=context)).open(req, timeout=timeout)
