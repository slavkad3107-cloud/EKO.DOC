"""Открытие восстановленного экземпляра. Совместимо с комплектными Python 3.11."""
from pathlib import Path
import hashlib
import os
import runpy
import socket
import sys


def main():
    hidden = sys.argv[2:] == ["--no-browser"]
    if len(sys.argv) != 2 and not hidden:
        raise ValueError("Укажите отдельную папку восстановленной базы.")
    folder = Path(sys.argv[1]).resolve(strict=True)
    data = folder / "База"
    if not data.is_dir() or data.resolve() != data:
        raise ValueError("Не найдена восстановленная база. Проверьте путь в ярлыке.")
    for key, name in (("WORKSPACE", "База"), ("HOME", "Настройки"), ("RESULTS", "Документы"),
                      ("FEEDBACK_DIR", "Замечания"), ("OCR_CACHE", "Распознавание"),
                      ("FORMS", "Формы")):
        path = folder / name
        if path.resolve() != path:
            raise ValueError("Вместо отдельной папки обнаружена ссылка.")
        path.mkdir(exist_ok=True)
        os.environ["ECODOC_" + key] = str(path)
    os.environ.update(ECODOC_NETWORK_MODE="offline", ECODOC_OFFLINE="1",
                      FREELLM_NO_AUTOSTART="1", ECODOC_TOC_PAGES="off")

    def only_local(event, args):
        if event == "socket.connect" and args[1][0] not in ("127.0.0.1", "::1"):
            raise OSError("В восстановленной копии внешние обращения отключены.")
        if event == "socket.getaddrinfo" and args[0] not in (None, "127.0.0.1", "::1", "localhost"):
            raise OSError("В восстановленной копии поиск в сети отключён.")

    sys.addaudithook(only_local)

    port = 21000 + int(hashlib.sha256(str(folder).casefold().encode()).hexdigest()[:6], 16) % 18000
    with socket.socket() as test:
        try:
            test.bind(("127.0.0.1", port))
        except OSError:
            raise SystemExit("Окно копии уже открыто или порт занят. Проверьте запущенные окна.")
    print("Открывается отдельная восстановленная база", data, flush=True)
    import pywin32_bootstrap
    sys.argv[1:] = ["gui", "--port", str(port)]
    if hidden:
        sys.argv.append("--no-browser")
    runpy.run_module("ecodoc", run_name="__main__")


if __name__ == "__main__":
    try:
        main()
    except (Exception, SystemExit) as exc:
        if isinstance(exc, SystemExit) and exc.code in (0, None):
            raise
        if os.name == "nt" and "--no-browser" not in sys.argv:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, str(exc), "ЭКО.DOC · Копия", 16)
        raise
