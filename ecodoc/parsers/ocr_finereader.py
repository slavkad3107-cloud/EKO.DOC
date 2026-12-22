"""OCR сканов через ABBYY FineReader 16 (командная строка) с запасным
Tesseract (план обучения П15, раздел 5; разведка `OCR_FINEREADER.md`,
02.10.2026; ревизия В12 и ЗА-17 — волна C, 06.11.2026).

Проверено запуском: ключи принимает только **`finereaderocr.exe`**
(«OCR Editor»): ``finereaderocr.exe <вход> /lang Russian English /out
<выход.pdf|.txt|.docx> /quit`` — формат выхода по расширению, код выхода 0,
14–29 с на 1–3 листа; `FineReader.exe` с ключами не работает, неверные ключи
открывают окно без кода ошибки — поэтому тайм-аут и добивание движка.

Что отдаёт FineReader и чего не умеет Tesseract (ЭкоДок, 300 dpi): таблицы
как таблицы (searchable PDF → `page.find_tables()`), коды ФККО, массы,
номера протоколов, реквизиты; состав ТБО по скану протокола лаборатории — целиком, а не 3,7 %.

Правила:
  * движок: настройка ``ocr.engine`` = ``auto`` (FineReader, если найден,
    иначе Tesseract) | ``finereader`` | ``tesseract`` в ~/.ecodoc/config.json;
  * тайм-аут FineReader — ``ocr.timeout_base`` + ``ocr.timeout_per_page`` × листов
    (по умолчанию 60 + 20 с), там же ``ocr.retry_hours`` — срок отрицательного
    кэша (по умолчанию 24 ч) и параметры Tesseract (``tesseract_dpi``,
    ``tesseract_psm``);
  * результат кэшируется в ``%LOCALAPPDATA%\\EcoDoc\\ocr_cache\\<sha256>.<fmt>``
    — повторный приём того же скана FineReader не трогает;
  * ОТРИЦАТЕЛЬНЫЙ кэш (В12): файл/лист, на котором FineReader не успел
    (тайм-аут) или не справился, помечается ``<sha256>.fail.json`` с причиной
    и временем — повторный запуск не раньше чем через ``retry_hours`` (раньше —
    только если тайм-аут в настройках увеличен); причина последней попытки
    доступна вызывающему коду (``last_outcome``) — по ней отчёт приёма пишет
    «⚠ OCR: … FineReader не успел (N с) — использован Tesseract», а скан с
    таким отказом остаётся в приёме площадки (повтор — «Повторить анализ» или
    повторная загрузка; срок — ``retry_text``; ревью X1, R3);
  * вызовы FineReader последовательны: замок в потоке И замок-файл на машину
    (один движок, ``hotFolderCoreCount=1``; GUI и командная строка не
    запускают его одновременно — иначе ложные «не успел»);
  * любая ошибка/тайм-аут → None, вызывающий код идёт прежней веткой
    Tesseract; скан никогда не теряется из-за FineReader;
  * ЗА-17: чтение листа FineReader'ом запоминается по ДОКУМЕНТУ (sha1
    исходника из реестра площадки) и номеру листа в кэше текстов площадки
    (``texts/<sha1>.ocr.json.gz``, переносится вместе с ним): переразбор и
    перепрогон без исходника и без снимков листов pages/ берут чтение оттуда.
"""
from __future__ import annotations

import base64
import contextlib
import gzip
import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

ENGINES = ("auto", "finereader", "tesseract")
DEFAULT_LANGS = ("Russian", "English")
_EXE_NAME = "finereaderocr.exe"
_DEFAULT_PATHS = (
    r"C:\Program Files (x86)\ABBYY FineReader 16\finereaderocr.exe",
    r"C:\Program Files\ABBYY FineReader 16\finereaderocr.exe",
)
_REG_KEYS = (
    r"SOFTWARE\WOW6432Node\ABBYY\FineReader\16",
    r"SOFTWARE\ABBYY\FineReader\16",
)
_BG_ENGINE = "OcrEngine.Background.Host.exe"
_LOCK = threading.Lock()          # один процесс FineReader за раз (в этом процессе)
_FOUND: dict = {}                  # кэш поиска exe на процесс ({"exe": Path|None})
# базовый тайм-аут + на лист: 1–3 листа = 14–29 с, 37 листов ≈ 6 мин (замер);
# значения по умолчанию — настройки ocr.timeout_base / ocr.timeout_per_page
TIMEOUT_BASE = 60
TIMEOUT_PER_PAGE = 20
# отрицательный кэш: повтор FineReader на том же файле не раньше чем через N ч
RETRY_HOURS = 24
# Tesseract (запасная ветка, ревизия В12): 400 dpi и явное разрешение листа
# (--dpi; без него Tesseract считал рендер 70 dpi). psm по замеру 06.11.2026 на
# настоящем скане протоколов лаборатории (12 листов, «Формы\Разработка\
# Протоколы»): из текста листов полных составов 300/psm3 — 3 из 3, 400/psm3 —
# 3 из 3, 400/psm6 — 2 из 3, 300/psm6 — 0 из 3 (прежний код без --dpi — 2 из 3);
# поэтому по умолчанию psm 3, а psm 6 («один блок», строка таблицы целиком —
# гипотеза OCR_FINEREADER.md §6 для актов) — настройкой ocr.tesseract_psm
TESSERACT_DPI = 400
TESSERACT_PSM = 3
# (ключ, по умолчанию, минимум, максимум) числовых настроек секции "ocr"
_NUMERIC = (("timeout_base", TIMEOUT_BASE, 10, 3600),
            ("timeout_per_page", TIMEOUT_PER_PAGE, 1, 600),
            ("retry_hours", RETRY_HOURS, 0, 24 * 30),
            ("tesseract_dpi", TESSERACT_DPI, 150, 600),
            ("tesseract_psm", TESSERACT_PSM, 0, 13))
# FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS: файл OneDrive «только в облаке»
_RECALL_ON_DATA_ACCESS = 0x00400000


# ── настройки ────────────────────────────────────────────────────────────
def _config_file() -> Path:
    from ecodoc.ai.config import config_dir
    return config_dir() / "config.json"


def _num(val, default, lo, hi):
    try:
        v = int(float(val))
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, v))


def load_settings() -> dict:
    """Секция "ocr" общего конфига: engine, finereader_exe, langs, тайм-ауты
    FineReader (timeout_base, timeout_per_page), срок отрицательного кэша
    (retry_hours) и параметры Tesseract (tesseract_dpi, tesseract_psm)."""
    out = {"engine": "auto", "finereader_exe": "", "langs": list(DEFAULT_LANGS)}
    for key, default, _lo, _hi in _NUMERIC:
        out[key] = default
    try:
        cp = _config_file()
        if cp.exists():
            data = json.loads(cp.read_text(encoding="utf-8-sig")).get("ocr") or {}
            if isinstance(data, dict):
                eng = str(data.get("engine") or "auto").lower()
                out["engine"] = eng if eng in ENGINES else "auto"
                out["finereader_exe"] = str(data.get("finereader_exe") or "")
                langs = data.get("langs")
                if isinstance(langs, list) and all(isinstance(x, str) for x in langs) and langs:
                    out["langs"] = langs
                for key, default, lo, hi in _NUMERIC:
                    if data.get(key) not in (None, ""):
                        out[key] = _num(data.get(key), default, lo, hi)
    except Exception as e:                      # noqa: BLE001 — настройки не рушат OCR
        log.debug("ocr settings: %s", e)
    return out


def _write_section(update: dict) -> Path:
    """Дописать поля секции "ocr" (прочие поля секции и конфига сохраняются)."""
    cp = _config_file()
    data = {}
    if cp.exists():
        try:
            data = json.loads(cp.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, OSError):
            data = {}
    if not isinstance(data, dict):
        data = {}
    sec = data.get("ocr") if isinstance(data.get("ocr"), dict) else {}
    sec.update(update)
    data["ocr"] = sec
    cp.parent.mkdir(parents=True, exist_ok=True)
    cp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    _FOUND.clear()
    return cp


def save_settings(engine: str = "auto", finereader_exe: str = "",
                  langs: list | tuple | None = None) -> Path:
    """Движок, путь к exe и языки; тайм-ауты и прочие поля секции не трогаются."""
    return _write_section({"engine": engine if engine in ENGINES else "auto",
                           "finereader_exe": finereader_exe or "",
                           "langs": list(langs or DEFAULT_LANGS)})


def update_settings(**fields) -> dict:
    """Частичное обновление секции "ocr" (engine, finereader_exe, langs и
    числовые timeout_base / timeout_per_page / retry_hours / tesseract_dpi /
    tesseract_psm — в допустимых пределах). Неизвестный движок или не число —
    ValueError. Возвращает новые настройки (load_settings)."""
    upd: dict = {}
    if "engine" in fields and fields["engine"] is not None:
        eng = str(fields["engine"]).lower()
        if eng not in ENGINES:
            raise ValueError(f"неизвестный движок OCR: {fields['engine']}")
        upd["engine"] = eng
    if "finereader_exe" in fields and fields["finereader_exe"] is not None:
        upd["finereader_exe"] = str(fields["finereader_exe"])
    if "langs" in fields and fields["langs"]:
        upd["langs"] = [str(x) for x in fields["langs"]]
    for key, default, lo, hi in _NUMERIC:
        if key in fields and fields[key] not in (None, ""):
            try:
                v = int(float(fields[key]))
            except (TypeError, ValueError):
                raise ValueError(f"{key}: нужно число, получено «{fields[key]}»") from None
            upd[key] = min(hi, max(lo, v))
    if upd:
        _write_section(upd)
    return load_settings()


def timeout_for(pages: int, settings: dict | None = None) -> int:
    """Тайм-аут FineReader на файл: база + на лист × листов (из настроек)."""
    st = settings or load_settings()
    base = _num(st.get("timeout_base", TIMEOUT_BASE), TIMEOUT_BASE, 10, 3600)
    per = _num(st.get("timeout_per_page", TIMEOUT_PER_PAGE), TIMEOUT_PER_PAGE, 1, 600)
    return base + per * max(1, int(pages or 1))


def timeouts_text(settings: dict | None = None) -> str:
    st = settings or load_settings()
    retry = int(st.get("retry_hours", RETRY_HOURS))
    return (f"тайм-аут FineReader {st.get('timeout_base', TIMEOUT_BASE)} с + "
            f"{st.get('timeout_per_page', TIMEOUT_PER_PAGE)} с на лист; "
            + (f"после отказа повтор не раньше чем через {retry} ч" if retry
               else "после отказа повтор сразу (отрицательный кэш выключен)")
            + f"; Tesseract — {st.get('tesseract_dpi', TESSERACT_DPI)} dpi, "
              f"psm {st.get('tesseract_psm', TESSERACT_PSM)}")


# ── поиск программы ─────────────────────────────────────────────────────
def _registry_install_path() -> str:
    try:
        import winreg
    except ImportError:
        return ""
    for key in _REG_KEYS:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
                val, _ = winreg.QueryValueEx(k, "InstallPath")
                if val:
                    return str(val)
        except OSError:
            continue
    return ""


def find_finereader(settings: dict | None = None, refresh: bool = False) -> Path | None:
    """finereaderocr.exe: явный путь из настроек → реестр ABBYY (InstallPath)
    → пути по умолчанию → PATH. None — не установлен. Результат кэшируется
    на процесс (refresh=True — искать заново)."""
    if not refresh and "exe" in _FOUND:
        return _FOUND["exe"]
    st = settings or load_settings()
    cands: list[Path] = []
    if st.get("finereader_exe"):
        cands.append(Path(st["finereader_exe"]))
    inst = _registry_install_path()
    if inst:
        cands.append(Path(inst) / _EXE_NAME)
    cands += [Path(p) for p in _DEFAULT_PATHS]
    which = shutil.which(_EXE_NAME)
    if which:
        cands.append(Path(which))
    exe = next((c for c in cands if c.is_file()), None)
    _FOUND["exe"] = exe
    return exe


def enabled(settings: dict | None = None) -> bool:
    """FineReader используется для сканов: движок не «tesseract» и exe найден."""
    st = settings or load_settings()
    if st.get("engine") == "tesseract":
        return False
    return find_finereader(st) is not None


def status() -> dict:
    """Для `ecodoc doctor`, плашки «Проверка при запуске» и карточки Сервиса."""
    st = load_settings()
    exe = find_finereader(st)
    use = enabled(st)
    if use:
        text = f"ABBYY FineReader 16 — используется для сканов ({exe})"
    elif exe:
        text = f"ABBYY FineReader 16 найден ({exe}), но выключен в настройках — сканы через Tesseract"
    else:
        text = "ABBYY FineReader не найден — сканы через Tesseract"
    fails = list_failures(settings=st)
    out = {"found": exe is not None, "exe": str(exe) if exe else "",
           "engine": st.get("engine", "auto"), "used": use,
           "langs": list(st.get("langs") or DEFAULT_LANGS), "text": text,
           "timeouts_text": timeouts_text(st), "failures": len(fails), "failures_list": fails[:20]}
    for key, default, _lo, _hi in _NUMERIC:
        out[key] = st.get(key, default)
    return out


# ── кэш и запуск ─────────────────────────────────────────────────────────
def cache_dir() -> Path:
    base = os.environ.get("ECODOC_OCR_CACHE") or os.path.expandvars(r"%LOCALAPPDATA%\EcoDoc\ocr_cache")
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


def _key(src: Path, fmt: str, langs) -> str:
    h = hashlib.sha256()
    with open(src, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    h.update(("|" + fmt + "|" + ",".join(langs)).encode("utf-8"))
    return h.hexdigest()


def _page_count(src: Path) -> int:
    if src.suffix.lower() != ".pdf":
        return 1
    try:
        import fitz
        with fitz.open(src) as pdf:
            return max(1, len(pdf))
    except Exception:
        return 1


def _kill_background_engine() -> None:
    """После зависшего запуска движок остаётся в памяти и держит следующие
    вызовы — добиваем (только Windows; ошибки игнорируем)."""
    if os.name != "nt":
        return
    try:
        subprocess.run(["taskkill", "/IM", _BG_ENGINE, "/F"], capture_output=True,
                       timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


class _RunResult:
    """Итог запуска exe: истинен, если выходной файл создан; kind — "ok" |
    "timeout" | "failed" | "noexe"; seconds — сколько шёл процесс."""
    __slots__ = ("ok", "kind", "seconds")

    def __init__(self, ok: bool, kind: str, seconds: float = 0.0):
        self.ok, self.kind, self.seconds = bool(ok), kind, float(seconds)

    def __bool__(self) -> bool:
        return self.ok

    def __repr__(self) -> str:
        return f"<FineReader run {self.kind} {self.seconds:.0f} с>"


def _run(exe: Path, src: Path, out: Path, langs, timeout: int) -> _RunResult:
    """Один запуск finereaderocr.exe. Истинен — выходной файл создан."""
    cmd = [str(exe), str(src), "/lang", *langs, "/out", str(out), "/quit"]
    t0 = time.time()
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as e:
        log.warning("FineReader не запустился: %s", e)
        return _RunResult(False, "noexe", time.time() - t0)
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        log.warning("FineReader: тайм-аут %s с на %s — процесс остановлен", timeout, src.name)
        proc.kill()
        try:
            proc.wait(timeout=10)
        except Exception:
            pass
        _kill_background_engine()
        return _RunResult(False, "timeout", time.time() - t0)
    # exe отдаёт 0 и при неверных ключах — судим по файлу
    ok = out.is_file() and out.stat().st_size > 0
    return _RunResult(ok, "ok" if ok else "failed", time.time() - t0)


@contextlib.contextmanager
def _machine_lock(wait_s: float):
    """Замок-файл в кэше OCR: FineReader на машине — один (GUI-сервер,
    командная строка и параллельные приёмы не запускают его одновременно).
    Отдаёт True, если замок взят за wait_s секунд; без msvcrt — всегда True."""
    try:
        import msvcrt
    except ImportError:                           # не Windows — FineReader нет
        yield True
        return
    try:
        f = open(cache_dir() / "finereader.lock", "a+b")
    except OSError:
        yield True
        return
    got = False
    t0 = time.time()
    try:
        while True:
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                got = True
                break
            except OSError:
                if time.time() - t0 >= wait_s:
                    break
                time.sleep(0.5)
        yield got
    finally:
        if got:
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        f.close()


# ── итог последней попытки (для пометок в отчёте приёма) ──────────────────
_OUTCOME = threading.local()
_NOTE_STATUSES = ("timeout", "failed", "empty", "skipped", "unreadable", "busy", "error")


def _set_outcome(src, status_: str, **kw) -> dict:
    info = {"status": status_, "file": Path(src).name if src else ""}
    info.update(kw)
    _OUTCOME.info = info
    return info


def last_outcome() -> dict | None:
    """Итог последней попытки FineReader в ЭТОМ потоке: {status: ok | cached |
    disabled | timeout | failed | empty | skipped | unreadable | busy | error,
    file, seconds, timeout, at, retry_at, reason}. None — попыток не было."""
    return getattr(_OUTCOME, "info", None)


def clear_outcome() -> None:
    _OUTCOME.info = None


def _fmt_dt(iso: str) -> str:
    try:
        return datetime.fromisoformat(str(iso)).strftime("%d.%m.%Y %H:%M")
    except (TypeError, ValueError):
        return str(iso or "")


def outcome_text(info: dict | None) -> str:
    """Человекочитаемая причина отказа FineReader ("" — отказа не было):
    «FineReader не успел (180 с)», «… — повтор не раньше 07.11.2026 21:30»."""
    if not info or info.get("status") not in _NOTE_STATUSES:
        return ""
    st = info["status"]
    if st == "timeout":
        return f"FineReader не успел ({int(info.get('timeout') or 0)} с)"
    if st == "failed":
        return "FineReader завершился без результата" + (f" ({info['reason']})" if info.get("reason") else "")
    if st == "empty":
        return "FineReader вернул файл без текстового слоя"
    if st == "unreadable":
        return f"файл для FineReader не читается ({info.get('reason') or 'ошибка чтения'})"
    if st == "busy":
        return "FineReader занят другим распознаванием — очереди не дождались"
    if st == "error":
        return f"FineReader: ошибка ({info.get('reason') or '—'})"
    # skipped — отрицательный кэш: прошлая попытка не удалась, срок повтора не вышел
    prev = {"status": info.get("kind") or "failed", "timeout": info.get("timeout"),
            "reason": info.get("reason")}
    base = outcome_text(prev) or "FineReader не справился"
    return (f"{base} при попытке {_fmt_dt(info.get('at'))} — повтор не раньше "
            f"{_fmt_dt(info.get('retry_at'))}")


RETRY_HINT = ("повтор раньше срока — Сервис → «Распознавание сканов» → «Сбросить отказы» "
              "(или увеличьте тайм-аут FineReader)")


def _retry_at(at_iso, settings: dict) -> str:
    """Когда истекает запись об отказе от at_iso (ISO-время) по настройке
    retry_hours; "" — отрицательный кэш выключен (retry_hours = 0)."""
    retry_h = int(settings.get("retry_hours", RETRY_HOURS))
    if retry_h <= 0:
        return ""
    try:
        at = datetime.fromisoformat(str(at_iso))
    except (TypeError, ValueError):
        return ""
    return datetime.fromtimestamp(at.timestamp() + retry_h * 3600).isoformat(timespec="seconds")


def retry_text(info: dict | None) -> str:
    """Когда FineReader повторит файл после отказа info (last_outcome) — для
    отчёта приёма: «не раньше 08.11.2026 22:04» или «при следующем анализе»
    (отказ не записан в отрицательный кэш, срок вышел, retry_hours = 0)."""
    when = str((info or {}).get("retry_at") or "")
    if when:
        try:
            if datetime.fromisoformat(when) > datetime.now():
                return f"не раньше {_fmt_dt(when)}"
        except ValueError:
            pass
    return "при следующем анализе"


# ── отрицательный кэш ────────────────────────────────────────────────────
def _fail_path(key: str) -> Path:
    return cache_dir() / f"{key}.fail.json"


def _fail_get(key: str, settings: dict, timeout: int) -> dict | None:
    """Действующая запись об отказе (срок повтора не вышел) или None. Запись
    о тайм-ауте при УВЕЛИЧЕННОМ с тех пор тайм-ауте не действует."""
    retry_h = int(settings.get("retry_hours", RETRY_HOURS))
    p = _fail_path(key)
    if retry_h <= 0 or not p.is_file():
        return None
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
        at = datetime.fromisoformat(rec["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if rec.get("kind") == "timeout" and int(timeout) > int(rec.get("timeout") or 0):
        return None
    age = (datetime.now() - at).total_seconds()
    if age >= retry_h * 3600:
        return None
    rec["retry_at"] = datetime.fromtimestamp(at.timestamp() + retry_h * 3600).isoformat(timespec="seconds")
    return rec


def _fail_put(key: str, kind: str, src: Path, timeout: int, seconds: float, pages: int,
              reason: str = "") -> dict:
    rec = {"kind": kind, "file": src.name, "timeout": int(timeout), "seconds": round(seconds, 1),
           "pages": int(pages), "reason": reason,
           "at": datetime.now().isoformat(timespec="seconds")}
    try:
        _fail_path(key).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    except OSError as e:
        log.debug("ocr fail cache: %s", e)
    return rec


def _fail_clear(key: str) -> None:
    try:
        _fail_path(key).unlink()
    except OSError:
        pass


def list_failures(settings: dict | None = None) -> list[dict]:
    """Действующие отказы FineReader (отрицательный кэш), новые сверху:
    [{file, kind, timeout, seconds, at, retry_at, reason}]."""
    st = settings or load_settings()
    retry_h = int(st.get("retry_hours", RETRY_HOURS))
    out: list[dict] = []
    try:
        files = list(cache_dir().glob("*.fail.json"))
    except OSError:
        return out
    for p in files:
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
            at = datetime.fromisoformat(rec["at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if retry_h <= 0 or (datetime.now() - at).total_seconds() >= retry_h * 3600:
            continue
        rec["retry_at"] = datetime.fromtimestamp(at.timestamp() + retry_h * 3600).isoformat(timespec="seconds")
        out.append(rec)
    out.sort(key=lambda r: r.get("at") or "", reverse=True)
    return out


def clear_failures() -> int:
    """Сбросить отрицательный кэш (все записи об отказах). Возвращает число."""
    n = 0
    try:
        for p in cache_dir().glob("*.fail.json"):
            try:
                p.unlink()
                n += 1
            except OSError:
                pass
    except OSError:
        pass
    return n


def _unreadable_reason(src: Path, e: Exception) -> str:
    """Почему файл не прочитался: OneDrive «только в облаке» без запущенного
    OneDrive даёт голое «Invalid argument» — объясняем по атрибутам файла."""
    try:
        attrs = getattr(os.stat(src), "st_file_attributes", 0)
    except OSError:
        attrs = 0
    if attrs & _RECALL_ON_DATA_ACCESS:
        return "файл OneDrive только в облаке и не скачивается — запустите OneDrive или скачайте файл"
    return str(e)[:120]


def ocr_file(src: str | Path, fmt: str = "pdf", langs=None, timeout: int | None = None,
             settings: dict | None = None) -> Path | None:
    """Распознать скан FineReader'ом → путь к файлу в кэше (searchable PDF,
    txt или docx по `fmt`); None — FineReader не используется / не справился
    (вызывающий код идёт через Tesseract). Причина отказа — last_outcome()."""
    st = settings or load_settings()
    src = Path(src)
    if not enabled(st):
        _set_outcome(src, "disabled")
        return None
    if not src.is_file():
        _set_outcome(src, "unreadable", reason="файла нет")
        return None
    fmt = fmt.lower().lstrip(".")
    if fmt not in ("pdf", "txt", "docx"):
        raise ValueError(f"формат OCR не поддерживается: {fmt}")
    langs = tuple(st.get("langs") or DEFAULT_LANGS) if langs is None else tuple(langs)
    try:
        key = _key(src, fmt, langs)
        dst = cache_dir() / f"{key}.{fmt}"
    except OSError as e:
        log.warning("FineReader: %s не читается (%s)", src.name, e)
        _set_outcome(src, "unreadable", reason=_unreadable_reason(src, e))
        return None
    if dst.is_file() and dst.stat().st_size > 0:
        _set_outcome(src, "cached", seconds=0.0)
        return dst
    exe = find_finereader(st)
    if exe is None:
        _set_outcome(src, "disabled")
        return None
    pages = _page_count(src)
    if timeout is None:
        timeout = timeout_for(pages, st)
    fail = _fail_get(key, st, timeout)
    if fail is not None:
        log.info("FineReader: %s — отказ %s от %s, повтор не раньше %s", src.name,
                 fail.get("kind"), fail.get("at"), fail.get("retry_at"))
        _set_outcome(src, "skipped", kind=fail.get("kind"), timeout=fail.get("timeout"),
                     at=fail.get("at"), retry_at=fail.get("retry_at"), reason=fail.get("reason", ""),
                     seconds=0.0)
        return None
    with _LOCK, _machine_lock(timeout) as got:
        if dst.is_file() and dst.stat().st_size > 0:    # распознал параллельный поток/процесс
            _set_outcome(src, "cached", seconds=0.0)
            return dst
        if not got:
            _set_outcome(src, "busy", timeout=timeout, seconds=float(timeout))
            return None
        # вход — копия с ASCII-именем во временной папке: FineReader при
        # длинных путях OneDrive/кириллице вёл себя нестабильно
        tmpdir = Path(tempfile.mkdtemp(prefix="ecodoc_fr_"))
        t0 = time.time()
        try:
            tmp_in = tmpdir / f"in{src.suffix.lower()}"
            shutil.copyfile(src, tmp_in)
            tmp_out = tmpdir / f"out.{fmt}"
            res = _run(exe, tmp_in, tmp_out, langs, timeout)
            seconds = float(getattr(res, "seconds", 0.0) or (time.time() - t0))
            if not res:
                kind = getattr(res, "kind", "") or "failed"
                kind = "failed" if kind in ("noexe", "ok") else kind
                rec = _fail_put(key, kind, src, timeout, seconds, pages)
                _set_outcome(src, kind, timeout=timeout, seconds=round(seconds, 1), at=rec["at"],
                             retry_at=_retry_at(rec["at"], st))
                return None
            if fmt == "pdf" and not _has_text_layer(tmp_out):
                log.warning("FineReader: в %s нет текстового слоя", src.name)
                rec = _fail_put(key, "empty", src, timeout, seconds, pages)
                _set_outcome(src, "empty", timeout=timeout, seconds=round(seconds, 1), at=rec["at"],
                             retry_at=_retry_at(rec["at"], st))
                return None
            shutil.move(str(tmp_out), str(dst))
            _fail_clear(key)
            log.info("FineReader: %s → %s за %.0f с", src.name, dst.name, seconds)
            _set_outcome(src, "ok", seconds=round(seconds, 1), timeout=timeout)
            return dst
        except Exception as e:                      # noqa: BLE001 — fallback на Tesseract
            log.warning("FineReader: %s — %s", src.name, e)
            _set_outcome(src, "error", reason=str(e)[:120], seconds=round(time.time() - t0, 1))
            return None
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


def _has_text_layer(pdf_path: Path) -> bool:
    try:
        import fitz
        with fitz.open(pdf_path) as pdf:
            return any(len((pg.get_text("text") or "").strip()) >= 20 for pg in pdf)
    except Exception:
        return False


def ocr_pdf_pages(src: str | Path, settings: dict | None = None) -> tuple[list[str], Path] | None:
    """Текст по листам из searchable PDF FineReader'а: ([текст листа…], путь
    распознанного PDF). None — FineReader не применим/не справился
    (причина — last_outcome())."""
    dst = ocr_file(src, "pdf", settings=settings)
    if dst is None:
        return None
    try:
        import fitz
        with fitz.open(dst) as pdf:
            pages = [pg.get_text("text") or "" for pg in pdf]
    except Exception as e:                          # noqa: BLE001
        log.warning("FineReader: распознанный PDF не читается (%s)", e)
        _set_outcome(src, "error", reason=f"распознанный PDF не читается ({str(e)[:60]})")
        return None
    if not any(p.strip() for p in pages):
        _set_outcome(src, "empty")
        return None
    return pages, dst


def ocr_image_text(src: str | Path, settings: dict | None = None) -> str | None:
    """Текст картинки (jpg/png/tif) через FineReader (txt, UTF-8 с BOM)."""
    dst = ocr_file(src, "txt", settings=settings)
    if dst is None:
        return None
    try:
        text = dst.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    return text if text.strip() else None


# ── ЗА-17: чтения листов по документу ───────────────────────────────────
# Повторный OCR листов протоколов (intake._reocr_protocols) раньше работал
# только при снимках листов pages/ площадки: перепрогон пересоздавал площадку
# без pages/ (копируются texts/ и sources.json), и FineReader'у было нечего
# читать — «85242 %» и пропавшая -9 возвращались (К4, ЗА-17). Решение: чтение
# листа хранится в КЭШЕ ТЕКСТОВ площадки по документу (sha1 исходника) и
# номеру листа — texts/<sha1>.ocr.json.gz: searchable PDF листа (base64),
# откуда он (снимок листа / лист исходника 300 dpi) и когда прочитан.
# Переносится вместе с кэшем текстов (перепрогон копирует texts/*.json.gz),
# годится на компьютере без FineReader; в копию площадки в корзине программы
# не пишется. Индекс «документ → PDF» в кэше OCR компьютера (пробовался
# 06.11) отвергнут: тесты на настоящих документах испытаний (тот же sha1) начинали
# зависеть от содержимого кэша машины (test_card_03 — № 9 «прочитан»).
READINGS_SUFFIX = ".ocr.json.gz"
_READING_MAX_BYTES = 2 * 1024 * 1024        # больше — не храним (лист не помещается)


def _readings_path(site_dir, doc_sha1: str) -> Path:
    return Path(site_dir) / "texts" / f"{doc_sha1}{READINGS_SUFFIX}"


def _in_trash(site_dir) -> bool:
    return any(part == ".корзина" for part in Path(site_dir).parts)


def _load_site_readings(site_dir, doc_sha1: str) -> dict:
    if not site_dir or not doc_sha1:
        return {}
    p = _readings_path(site_dir, doc_sha1)
    if not p.is_file():
        return {}
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            data = json.load(f)
        pages = data.get("pages") if isinstance(data, dict) else None
        return pages if isinstance(pages, dict) else {}
    except (OSError, ValueError):
        return {}


def reading_pages(site_dir, doc_sha1: str) -> dict[int, dict]:
    """{лист: {at, src, where}} — листы документа, для которых в кэше текстов
    площадки есть чтение FineReader'а."""
    out: dict[int, dict] = {}
    for k, v in _load_site_readings(site_dir, doc_sha1).items():
        if isinstance(v, dict) and str(k).isdigit() and v.get("pdf"):
            out[int(k)] = {"at": v.get("at", ""), "src": v.get("src", ""), "where": "кэш текстов площадки"}
    return out


def reading_pdf(site_dir, doc_sha1: str, page: int, tmpdir) -> Path | None:
    """Searchable PDF прежнего чтения листа FineReader'ом из кэша текстов
    площадки — во временную папку tmpdir. None — чтения нет."""
    rec = _load_site_readings(site_dir, doc_sha1).get(str(int(page)))
    if isinstance(rec, dict) and rec.get("pdf") and tmpdir is not None:
        try:
            dst = Path(tmpdir) / f"reading_{doc_sha1[:12]}_p{int(page)}.pdf"
            dst.write_bytes(base64.b64decode(rec["pdf"]))
            return dst
        except (OSError, ValueError):
            pass
    return None


def remember_reading(site_dir, doc_sha1: str, page: int, pdf_path, src: str = "",
                     file: str = "", at: str | None = None) -> bool:
    """Запомнить чтение листа FineReader'ом (searchable PDF pdf_path) в кэше
    текстов площадки (не в копии площадки в корзине программы). at — когда
    прочитан (по умолчанию сейчас). True — записано."""
    if not doc_sha1 or not page or not pdf_path or not site_dir:
        return False
    pdf_path = Path(pdf_path)
    at = at or datetime.now().isoformat(timespec="seconds")
    if not _in_trash(site_dir) and Path(site_dir).is_dir():
        try:
            data_b = pdf_path.read_bytes()
            if len(data_b) <= _READING_MAX_BYTES:
                p = _readings_path(site_dir, doc_sha1)
                p.parent.mkdir(parents=True, exist_ok=True)
                pages = _load_site_readings(site_dir, doc_sha1)
                pages[str(int(page))] = {"pdf": base64.b64encode(data_b).decode("ascii"), "at": at,
                                         "src": src, "bytes": len(data_b)}
                tmp = p.with_name(p.name + ".tmp")
                with gzip.open(tmp, "wt", encoding="utf-8") as f:
                    json.dump({"version": 1, "file": file, "pages": pages}, f, ensure_ascii=False)
                from ecodoc.core.atomic import atomic_replace
                atomic_replace(tmp, p)
                return True
        except OSError as e:
            log.debug("ocr readings site: %s", e)
    return False


# ── Сервис → «Распознать сканы» ──────────────────────────────────────────
_OUT_SUFFIX = "_OCR"
_OCR_OUT_RX = None


def _is_ocr_output(p: Path) -> bool:
    """Файл — результат прежнего распознавания в папку исходников
    («имя_OCR.pdf», «имя_OCR_2.pdf» рядом с исходником «имя.pdf|jpg|…»):
    повторно его не распознаём."""
    import re
    global _OCR_OUT_RX
    if _OCR_OUT_RX is None:
        _OCR_OUT_RX = re.compile(r"^(?P<stem>.+)_OCR(?:_\d+)?$", re.I)
    m = _OCR_OUT_RX.match(p.stem)
    if not m:
        return False
    base = m.group("stem")
    return any((p.parent / f"{base}{ext}").is_file() and (p.parent / f"{base}{ext}") != p
               for ext in (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp",
                           ".PDF", ".JPG", ".JPEG", ".PNG", ".TIF", ".TIFF", ".BMP"))


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return str(a).lower() == str(b).lower()


def _dest_for(p: Path, out_dir: Path, fmt: str, sources: set, taken: set,
              force: bool) -> tuple[Path, str]:
    """Имя результата: «имя.fmt» в out_dir; если out_dir — папка самого
    исходника, «имя_OCR.fmt» (исходники не затираются никогда, даже с force).
    Занятое имя (исходник, результат этого же задания, существующий файл без
    force) — суффикс _2, _3… и пояснение."""
    stem = p.stem + (_OUT_SUFFIX if _same(out_dir, p.parent) else "")

    def is_source(d: Path) -> bool:
        try:
            return str(d.resolve()).lower() in sources
        except OSError:
            return False

    def busy(d: Path) -> str:
        if is_source(d):
            return "совпадает с исходным файлом"
        if str(d).lower() in taken:
            return "занято результатом другого файла этого задания"
        if d.exists() and not force:
            return "файл уже есть"
        return ""

    dst = out_dir / f"{stem}.{fmt}"
    why = busy(dst)
    if not why:
        note = "перезаписан прежний результат" if dst.exists() else ""
        return dst, note
    i = 2
    while True:
        cand = out_dir / f"{stem}_{i}.{fmt}"
        if not busy(cand):
            return cand, (f"имя «{dst.name}» {why} — сохранено как «{cand.name}»"
                          + ("" if why != "файл уже есть" else " (перезапись — флаг «перезаписывать»/--force)"))
        i += 1


def ocr_to_folder(paths: list, out_dir: str | Path, fmt: str = "pdf",
                  progress=None, *, engine: str | None = None, force: bool = False) -> list[dict]:
    """Сервис → «Распознать сканы»: для каждого файла — распознанная копия в
    `out_dir` (расширение по fmt). Исходники не меняются никогда: при
    out_dir = папке исходника имя получает «_OCR»; совпадение с уже
    существующим файлом — перезапись только при force, иначе суффикс «_2» и
    пояснение. engine — движок ЭТОГО задания: auto (FineReader, если найден;
    его отказ → Tesseract), finereader (только он), tesseract (только он);
    None — из настроек. Отчёт по файлам: {file, out, ok, note, engine, seconds}."""
    from ecodoc.parsers import text_extract
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    st = load_settings()
    eng = (engine or st.get("engine") or "auto").lower()
    if eng not in ENGINES:
        raise ValueError(f"неизвестный движок OCR: {engine}")
    fmt = fmt.lower().lstrip(".")
    fr_st = dict(st, engine="finereader" if eng != "tesseract" else "tesseract")
    fr_on = eng != "tesseract" and enabled(fr_st)
    srcs = [Path(p) for p in paths]
    # прежние результаты в папке исходников («имя_OCR.pdf» рядом с «имя.pdf»)
    # — не исходники: их не распознаём повторно, а перезаписать их можно (с force)
    prev_out = {str(p).lower() for p in srcs if _is_ocr_output(p)}
    sources = set()
    for p in srcs:
        if str(p).lower() in prev_out:
            continue
        try:
            sources.add(str(p.resolve()).lower())
        except OSError:
            pass
    taken: set = set()
    report = []
    for p in srcs:
        item = {"file": str(p), "out": "", "ok": False, "note": "", "engine": "", "seconds": 0.0}
        t0 = time.time()
        try:
            if str(p).lower() in prev_out:
                item["note"] = "пропущен: это результат прежнего распознавания"
                report.append(item)
                if progress:
                    progress(item)
                continue
            dst, name_note = _dest_for(p, out_dir, fmt, sources, taken, force)
            fr_why, tr_note = "", ""
            if fr_on:
                clear_outcome()
                res = ocr_file(p, fmt, settings=fr_st)
                if res is not None:
                    shutil.copyfile(res, dst)
                    item.update(out=str(dst), ok=True, engine="finereader")
                else:
                    fr_why = outcome_text(last_outcome()) or "FineReader не справился"
            elif eng == "finereader":
                fr_why = ("FineReader не найден или выключен — файл не распознан "
                          "(выберите движок «авто» или «Tesseract»)")
            if not item["ok"] and eng != "finereader":
                tr = text_extract.tesseract_to_file(p, fmt, dst)
                if tr.get("ok"):
                    item.update(out=str(dst), ok=True, engine="tesseract")
                    if fr_why:
                        fr_why += " — распознано Tesseract"
                tr_note = str(tr.get("note") or "")
            if item["ok"]:
                taken.add(str(dst).lower())
            item["note"] = "; ".join(n for n in (name_note, fr_why, tr_note) if n)
        except Exception as e:                      # noqa: BLE001
            item["note"] = str(e)
        item["seconds"] = round(time.time() - t0, 1)
        report.append(item)
        if progress:
            progress(item)
    return report
