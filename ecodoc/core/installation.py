"""Подготовка перехода и создание ярлыка отдельной восстановленной копии."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from ecodoc import __version__
from ecodoc.core import workspace


def _version(runtime: Path) -> str:
    file = runtime / "ecodoc" / "__init__.py"
    if not file.is_file() or not (runtime / "python.exe").is_file() or not (runtime.parent / "launch.py").is_file():
        raise ValueError("Выберите распакованную версию ЭКО.DOC с папкой runtime и файлом launch.py.")
    m = re.search(r"""^__version__\s*=\s*['"](\d+\.\d+\.\d+)['"]""",
                  file.read_text("utf-8-sig"), re.M)
    if not m:
        raise ValueError("Не удалось определить номер версии программы.")
    return m.group(1)


def _windows_link(path: Path, program: Path, args: list[str], cwd: Path, label: str):
    import pywin32_bootstrap
    import pythoncom
    from win32com.shell import shell
    pythoncom.CoInitialize()
    try:
        obj = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                         shell.IID_IShellLink)
        obj.SetPath(str(program))
        obj.SetWorkingDirectory(str(cwd))
        obj.SetArguments(subprocess.list2cmdline(args))
        obj.SetDescription(label)
        if path.exists():
            raise FileExistsError("Ярлык уже существует.")
        persist = obj.QueryInterface(pythoncom.IID_IPersistFile)
        persist.Save(str(path), 0)
    finally:
        pythoncom.CoUninitialize()


def copy_link(destination, *, runtime=None):
    """Только известная программа из комплекта. GUI никогда не принимает путь к исполняемому файлу."""
    dest = Path(destination).resolve(strict=True)
    if not (dest / "База").is_dir():
        raise ValueError("Восстановленная база не найдена.")
    if runtime is None:
        runtime = Path(sys.executable).parent
    runtime = Path(runtime).resolve()
    ver = _version(runtime)
    path = dest / f"Открыть копию в ЭКО.DOC {ver}.lnk"
    arguments = ["-I", "-B", "-u", "-X", "utf8", str(Path(__file__).with_name("copy_launcher.py").resolve()), str(dest)]
    _windows_link(path, runtime / "python.exe", arguments, runtime.parent,
                  f"ЭКО.DOC {ver} · отдельная копия без сети")
    return str(path)


def prepare(archive: Path, previous: Path | None = None) -> dict:
    """Чтение без запуска слияния. При сомнениях не активировать новую версию."""
    from ecodoc.core import portable_backup
    from ecodoc.ai.config import config_dir
    legacy = previous / "ecodoc_workspace" if previous else None
    if legacy and legacy.is_dir() and not os.getenv("ECODOC_WORKSPACE"):


        raise ValueError("В прежней папке есть своя база ecodoc_workspace. "
                         "Сначала укажите её явно через ECODOC_WORKSPACE и повторите установку.")
    db = portable_backup.resolve_workspace().resolve()
    overrides = {key: str(Path(os.environ[key]).resolve()) for key in
                 ("ECODOC_HOME", "ECODOC_WORKSPACE", "ECODOC_RESULTS") if os.getenv(key)}
    details = {"workspace": str(db), "overrides": overrides}
    try:
        db.stat()
    except FileNotFoundError:
        if previous or "ECODOC_WORKSPACE" in overrides:
            raise ValueError(f"База {db} не найдена. Проверьте путь и доступ к OneDrive. "
                             "Установка без прежней версии подходит только для новой базы.")
        if not (workspace.results_root().exists() or config_dir().exists()):
            return {**details, "archive": "", "note": "Первая установка. Папки базы ещё нет."}
    else:
        if not db.is_dir():
            raise ValueError(f"Путь базы не является папкой. {db}")
        if previous and not any(db.iterdir()):
            raise ValueError(f"Прежняя база пуста. Проверьте синхронизацию и выбранную папку. {db}")
    for target in (db, workspace.results_root(), config_dir()):
        if archive.resolve().is_relative_to(target.resolve()):
            raise ValueError("Хранилище копий не должно находиться внутри базы, настроек или документов.")
    stored = portable_backup.create(archive, workspace_dir=db, results_dir=workspace.results_root(),
                                    settings_dir=config_dir(), include_results=True, include_settings=True)
    verified = portable_backup.inspect_backup(archive)
    if stored["sha256"] != verified["sha256"]:
        raise ValueError("Контрольная сумма резервной копии изменилась.")
    if verified.get("warnings"):
        raise ValueError("Сохранена аварийная копия " + str(archive) + ". Уточните состояние базы. "
                         + " ".join(verified["warnings"][:3]))
    return {**details, "archive":str(archive), "sha256":verified["sha256"],
            "files":verified["files"], "note":"Проверена резервная копия базы."}


def rollback(archive: Path, destination: Path, previous: Path, expected: str) -> dict:
    from ecodoc.core import portable_backup
    runtime = previous.resolve() / "runtime"
    version = _version(runtime)
    if tuple(map(int, version.split("."))) < (0, 70, 0):
        raise ValueError("Для возврата на отдельной базе выберите переносную версию 0.70 или новее.")
    if tuple(map(int,version.split("."))) >= tuple(map(int,__version__.split("."))):
        raise ValueError("Для возврата выберите папку предыдущей версии программы.")
    if not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("Не задана контрольная сумма копии перед переходом.")
    result = portable_backup.restore(archive, destination, expected_sha256=expected)
    try:
        result["shortcut"] = copy_link(result["destination"], runtime=runtime)
    except Exception as exc:
        result["shortcut"] = ""
        result["link_error"] = str(exc)
    return result


def apply_profile(receipt: Path):
    info = json.loads(receipt.read_text("utf-8"))
    if info.get("program") != __version__:
        raise ValueError("Квитанция относится к другой версии программы.")
    overrides = info["overrides"]
    for key in ("ECODOC_HOME", "ECODOC_WORKSPACE", "ECODOC_RESULTS"):
        if key in overrides:
            directory = Path(overrides[key])
            if not directory.is_absolute():
                raise ValueError("В квитанции указан неполный путь.")
            if key == "ECODOC_WORKSPACE" and (
                    directory.resolve() != Path(info["workspace"]) or not directory.is_dir()):
                raise ValueError(f"Подключённая при установке база недоступна. {directory}")
            os.environ[key] = str(directory)


def launch():
    import runpy
    import pywin32_bootstrap
    apply_profile(Path(sys.argv[2]))
    sys.argv[1:3] = ["gui"]
    runpy.run_module("ecodoc", run_name="__main__")


def main():
    if sys.argv[1:2] == ["--open"]:
        return launch()
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "rollback"])
    parser.add_argument("archive", type=Path)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    if args.receipt.exists():
        raise FileExistsError("Журнал уже существует.")
    if args.action == "prepare":
        result = prepare(args.archive, args.previous)
    else:
        if not (args.previous and args.destination and args.sha256):
            parser.error("Нужны папка прежней программы, место копии и контрольная сумма.")
        result = rollback(args.archive, args.destination, args.previous, args.sha256)
    result["program"] = __version__
    with args.receipt.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    print(result.get("link_error") or (result.get("sha256", "") if args.action == "prepare" else ""))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if "--open" in sys.argv and "--no-browser" not in sys.argv and os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, str(exc), "ЭКО.DOC", 16)
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
