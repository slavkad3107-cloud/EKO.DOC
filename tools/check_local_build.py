"""Локальная проверочная сборка, без установки поверх рабочей версии.

Запуск из исходников, Python 3.10+ и заранее подготовленные доверенные
колёса зависимостей со сборщиком setuptools 77+ в отдельном каталоге:
    python -I -B tools/check_local_build.py --wheelhouse D:/wheels

Все результаты остаются в новой временной папке. Тестовые окружения
не переносимы. Никаких операций публикации и работы с Git.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = (
    "rates_nvos.json", "coefficients.json", "substances.json", "oktmo_ref.json",
    "oktmo_full.json.gz", "rospr_bodies.json", "spb_districts.json",
)
RESOURCES = (
    "ecodoc/data/fkko.json", "ecodoc/gui/index.html",
    "ecodoc/gui/source.html", "ecodoc/watch/sources.json",
)


def stage(root: Path, dest: Path) -> dict[str, str]:
    """Белый список ресурсов. Ни тестов, ни организации, ни developer.json."""
    files = {path.relative_to(root).as_posix(): path.relative_to(root).as_posix()
             for path in (root / "ecodoc").rglob("*.py")}
    files.update({name: name for name in RESOURCES})
    files.update({f"data/{name}": f"ecodoc/_resources/{name}" for name in REFERENCE})
    result = {}
    for rel in (*files, "pyproject.toml", "README.md", "LICENSE"):
        source, target = root / rel, dest / rel
        if source.resolve() != source.absolute() or not source.is_file():
            raise ValueError(f"Файл отсутствует либо является ссылкой: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if rel in files:
            result[files[rel]] = hashlib.sha256(target.read_bytes()).hexdigest()
    return result


def verify(wheel: Path, expected: dict[str, str]) -> None:
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names):
            raise ValueError("Повторяющиеся имена файлов в wheel")
        actual = {name for name in names if not name.partition("/")[0].endswith(".dist-info")}
        if set(expected) != actual:
            raise ValueError(f"Нет файлов {sorted(set(expected) - actual)}, "
                             f"лишние файлы {sorted(actual - set(expected))}")
        for name, digest in expected.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != digest:
                raise ValueError(f"Содержимое файла не совпало: {name}")


def environment(folder: Path) -> dict[str, str]:
    env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "COMSPEC",
                                             "PATHEXT", "SYSTEMDRIVE")
           if key in os.environ}
    paths = [str(Path(sys.executable).parent)]
    if os.name == "nt":
        paths.extend([str(Path(env["SYSTEMROOT"]) / "System32"), env["SYSTEMROOT"]])
    else:
        paths.extend(os.defpath.split(os.pathsep))
    env.update(PATH=os.pathsep.join(paths), PIP_NO_INDEX="1", PIP_CONFIG_FILE=os.devnull,
               PIP_NO_CACHE_DIR="1", PIP_DISABLE_PIP_VERSION_CHECK="1",
               ECODOC_TOC_PAGES="off", PYTHONDONTWRITEBYTECODE="1")
    for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "TMPDIR",
                "ECODOC_HOME", "ECODOC_WORKSPACE", "ECODOC_RESULTS"):
        directory = folder / key.lower()
        directory.mkdir()
        env[key] = str(directory)
    return env


def _request(handler, path: str) -> bytes:
    # Обычный HTTP-обработчик, но вместо открытия порта — буфер в памяти.
    from io import BytesIO

    class Connection:
        response = bytearray()

        def makefile(self, *args, **kwargs):
            return BytesIO(f"GET {path} HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n".encode("ascii"))

        def sendall(self, data):
            self.response.extend(data)

    conn = Connection()
    handler(conn, ("127.0.0.1", 0), None)
    headers, _, body = bytes(conn.response).partition(b"\r\n\r\n")
    if b" 200 " not in headers.split(b"\r\n", 1)[0] or not body:
        raise RuntimeError(f"Недоступен путь {path}")
    return body


def smoke() -> None:
    """Вызывается только в новой среде из каталога, не содержащего исходники."""
    def offline(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.bind",
                     "socket.sendto", "subprocess.Popen", "os.system"}:
            raise RuntimeError(f"Запрещено при автономной проверке: {event}")

    sys.addaudithook(offline)
    import runpy
    import ecodoc
    from ecodoc.core import fkko, refdata, workspace
    from ecodoc.core.models import ReportContext
    from ecodoc.gui import server
    from ecodoc.development import hazard_class
    from ecodoc.parsers import oktmo
    from ecodoc.reports.declaration_nvos.editions import rospr_bodies
    from ecodoc.reports.tp2_waste.report import TP2Waste
    from ecodoc.watch.watcher import SOURCES_PATH
    from openpyxl import load_workbook
    import docx
    import fitz
    import xlrd
    import striprtf

    if os.environ.get("CHECK_EXTRAS"):
        import pytesseract
        import PIL
        if os.name == "nt":
            import win32com.client
    code = Path(ecodoc.__file__).resolve().parent
    if not code.is_relative_to(Path(sys.prefix).resolve()) or sys.prefix == sys.base_prefix:
        raise RuntimeError("Программа загружена вне проверяемой среды")
    for key, path in (("ECODOC_WORKSPACE", workspace.root()),
                      ("ECODOC_RESULTS", workspace.results_root())):
        if path.resolve() != Path(os.environ[key]).resolve():
            raise RuntimeError(f"Путь {key} не изолирован")
    if refdata.DATA_DIR != code / "_resources" or fkko.data_file() != code / "data" / "fkko.json":
        raise RuntimeError("Справочники загружены вне установленного пакета")
    counts = {
        "rates": len(refdata.rates_nvos()), "coefficients": len(refdata.coefficients()),
        "substances": len(refdata.substances()), "addresses": len(refdata.oktmo_ref()),
        "fkko": len(fkko.codes()), "oktmo": len(oktmo.full_catalog()["items"]),
        "districts": len(oktmo.spb_districts()), "rospr": len(rospr_bodies()),
        "watch": len(json.loads(SOURCES_PATH.read_text(encoding="utf-8"))),
        "forms": len(json.loads(_request(server.Handler, "/api/meta"))["forms"]),
    }
    if not all(counts.values()):
        raise RuntimeError(f"Пустой справочник или список форм: {counts}")
    index, source = _request(server.Handler, "/"), _request(server.Handler, "/source")
    if (b"<!doctype html>" not in index.lower() or b"__ECODOC_VERSION__" in index
            or b"/api/source_meta?" not in source or b"/api/source_page?" not in source):
        raise RuntimeError("Нет интерфейса либо просмотра источника")
    ctx = ReportContext()
    ctx.period.year = 2025
    book = TP2Waste(ctx).render_print(workspace.results_root() / "test.xlsx")
    wb = load_workbook(book, read_only=True)
    counts["sheets"] = len(wb.sheetnames)
    wb.close()
    if counts["sheets"] < 3:
        raise RuntimeError("Тестовая печатная форма неполна")
    doc = hazard_class.generate(
        [hazard_class.Component("Тест", 500_000, 10_000, wi_source="Учебный пример")],
        workspace.results_root() / "test.docx", waste_name="Проба")
    opened = docx.Document(doc)
    counts["docx_tables"] = len(opened.tables)
    if not opened.tables or not any("ЧЕРНОВИК" in p.text for p in opened.paragraphs):
        raise RuntimeError("Неполный тестовый расчёт Word")
    sys.argv = ["ecodoc", "list"]
    try:
        runpy.run_module("ecodoc", run_name="__main__")
    except SystemExit as exc:
        if exc.code:
            raise
    Path("smoke.json").write_text(json.dumps(counts, indent=2), encoding="utf-8")
    print("OK", ecodoc.__version__, counts)


def check(wheelhouse: Path, *, extras: bool = False) -> Path:
    if wheelhouse.drive.startswith("\\\\"):
        raise ValueError("Укажите локальный каталог колёс")
    wheelhouse = wheelhouse.resolve(strict=True)
    if not wheelhouse.is_dir() or not any(wheelhouse.glob("*.whl")):
        raise ValueError("Нет локальных колёс зависимостей")
    work = Path(tempfile.mkdtemp(prefix="ecodoc-check-")).resolve()
    print(f"Проверка в {work}", flush=True)
    env = environment(work)
    expected = stage(ROOT, work / "src")
    (work / "dist").mkdir()

    def run(exe: Path, *args: str | Path):
        subprocess.run([str(exe), "-I", "-B", "-X", "utf8", *map(str, args)],
                       env=env, cwd=work, check=True, timeout=300)

    def fresh(name: str) -> Path:
        run(Path(sys.executable), "-m", "venv", work / name)
        return work / name / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def install(python: Path, item: str | Path):
        run(python, "-m", "pip", "install", "--no-input", "--no-index",
            "--only-binary=:all:", "--find-links", wheelhouse, item)

    builder = fresh("build")
    install(builder, "setuptools>=77")
    run(builder, "-m", "pip", "wheel", "--no-index", "--no-deps", "--no-build-isolation",
        "--wheel-dir", work / "dist", work / "src")
    wheel, = (work / "dist").glob("ecodoc-*.whl")
    verify(wheel, expected)
    runtime = fresh("run")
    if extras:
        env["CHECK_EXTRAS"] = "1"
    install(runtime, f"{wheel}[ocr,pdf]" if extras else wheel)
    run(runtime, "-m", "pip", "check")
    # Только копия этого файла. -I исключает cwd, PYTHONPATH и пользовательские пакеты.
    probe = work / "probe.py"
    shutil.copyfile(__file__, probe)
    run(runtime, "-c", "import runpy; runpy.run_path('probe.py')['smoke']()")
    manifest = {
        "wheel": wheel.name, "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
        "files": expected, "smoke": json.loads((work / "smoke.json").read_text(encoding="utf-8")),
    }
    (work / "verified.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return wheel


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path, required=True)
    parser.add_argument("--extras", action="store_true", help="включить колёса OCR и Office COM")
    options = parser.parse_args()
    print("Проверено:", check(options.wheelhouse, extras=options.extras))
