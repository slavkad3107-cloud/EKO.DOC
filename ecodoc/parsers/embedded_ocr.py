"""Локальное распознавание для автономной поставки без tesseract.exe."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
import threading

ENGINE = "rus+eng (встроенный)"
_LOCAL = threading.local()


def model_dir() -> Path:


    local = Path(sys.prefix) / "ocr" / "tessdata"
    fallback = local if local.is_dir() else Path(sys.prefix) / "tessdata"
    return Path(os.environ.get("ECODOC_TESSDATA") or fallback).resolve()


def available() -> bool:
    directory = model_dir()
    if not all((directory / (lang + ".traineddata")).is_file() for lang in ("rus", "eng")):
        return False
    try:
        import tesserocr
        return hasattr(tesserocr, "PyTessBaseAPI")
    except (ImportError, OSError, UnicodeError):
        return False


def _native_path(directory: Path) -> str | None:

    if os.name != "nt" or str(directory).isascii():
        return str(directory)
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetShortPathNameW(str(directory), buf, len(buf))
    if 0 < length < len(buf) and buf.value.isascii():
        return buf.value


    return None


def _as_data(tsv: str) -> dict:
    columns = ("block_num", "par_num", "line_num", "left", "top", "width", "height", "conf", "text")
    out = {k: [] for k in columns}
    for line in tsv.splitlines():
        cells = line.split("\t", 11)
        if len(cells) != 12 or cells[0] != "5":
            continue
        for key, value in zip(columns, cells[2:5] + cells[6:]):
            out[key].append(value)
    return out


def _run(img, config, mode, timeout, directory):
    import tesserocr
    dpi = re.search(r"--dpi\s+(\d+)", config)
    psm = re.search(r"--psm\s+(\d+)", config)
    chars = re.search(r"tessedit_char_whitelist=(\S+)", config)
    resolution = int(dpi[1]) if dpi else 300
    if mode == "pdf":
        import fitz
        rgb = img.convert("RGB")
        pix = fitz.Pixmap(fitz.csRGB, rgb.width, rgb.height, rgb.tobytes(), False)
        pix.set_dpi(resolution, resolution)
        return pix.pdfocr_tobytes(language="rus+eng", tessdata=directory)
    if getattr(_LOCAL, "directory", None) != directory:
        _LOCAL.api = tesserocr.PyTessBaseAPI(path=directory, lang="rus+eng")
        _LOCAL.directory = directory
    api = _LOCAL.api

    api.Clear()
    api.ClearAdaptiveClassifier()
    api.SetPageSegMode(int(psm[1]) if psm else tesserocr.PSM.AUTO)
    api.SetVariable("tessedit_char_whitelist", chars[1] if chars else "")
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    pixels = img.tobytes()
    channels = len(img.getbands())
    api.SetImageBytes(pixels, img.width, img.height, channels, channels * img.width)
    api.SetSourceResolution(resolution)
    try:
        if not api.Recognize(timeout=int(timeout * 1000)):
            raise RuntimeError("timeout Tesseract")
        return (api.GetTSVText(0) if mode == "data" else api.GetUTF8Text()).encode("utf-8")
    finally:
        api.Clear()


def recognize(img, config="", mode="string", timeout=120):
    directory = model_dir()
    path = _native_path(directory)
    try:

        if path and mode != "pdf":
            raw = _run(img, config, mode, timeout, path)
        else:
            import subprocess

            args = [sys.executable, "-I", "-B", str(Path(__file__).resolve()),
                    str(img.width), str(img.height), config, mode, str(timeout)]
            child = subprocess.run(args, cwd=directory, input=img.convert("RGB").tobytes(),
                                   capture_output=True, timeout=timeout + 5,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if child.returncode:
                raise RuntimeError("Не удалось запустить встроенное распознавание из папки языков")
            raw = child.stdout
        if mode == "pdf":
            return raw
        text = raw.decode("utf-8")
        return _as_data(text) if mode == "data" else text
    except Exception as exc:
        import subprocess
        if isinstance(exc, subprocess.TimeoutExpired):
            raise RuntimeError("Превышено время распознавания страницы") from exc
        raise RuntimeError(f"Встроенный Tesseract: {exc}") from exc


if __name__ == "__main__":
    from PIL import Image
    w, h, cfg, kind, seconds = sys.argv[1:]
    os.environ["TESSDATA_PREFIX"] = "."
    image = Image.frombytes("RGB", (int(w), int(h)), sys.stdin.buffer.read())
    sys.stdout.buffer.write(_run(image, cfg, kind, float(seconds), "."))
