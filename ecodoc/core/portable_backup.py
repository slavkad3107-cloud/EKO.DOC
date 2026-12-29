"""Переносимая копия ЭКО.DOC. Только чтение источников, восстановление в новую папку.

Контрольные суммы внутри архива проверяют сохранность. Для сверки с ранее
известной копией передавайте также её SHA-256 отдельно от самого архива.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import unicodedata
import zipfile
import zlib
from datetime import datetime
from pathlib import Path, PureWindowsPath

from ecodoc import __version__
from ecodoc.ai.config import config_dir
from ecodoc.core import form_drafts, workspace
from ecodoc.gui import table_views

_FORMAT = "EKO.DOC/backup/1"
_MANIFEST = "manifest.json"
_ROOTS = {"database": "База", "results": "Документы", "settings": "Настройки"}
_BLOCK = 1024 * 1024
_LIMIT = 64 * _BLOCK
_SETTINGS_LIMIT = 8 * _BLOCK
_SECRET = re.compile(r"^(?:(?:ai|api)[_-]?keys|keys|config)(?:[- _(].*)?\.json(?:[. -].*)?$", re.I)
_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])", re.I)


def resolve_workspace() -> Path:
    """Выбрать текущую базу без автоматического слияния при первом запуске."""
    return _source_path(workspace.resolve_workspace())


def _source_path(value):
    p = Path(value)
    try:
        _check_link(p)
    except FileNotFoundError:
        pass
    return p.resolve()


def _key(name):
    return unicodedata.normalize("NFC", name).casefold()


def _parts(name: str) -> list[str]:
    parts = name.split("/")
    if len(parts) < 2 or parts[0] not in _ROOTS:
        raise ValueError("Неизвестный раздел резервной копии.")
    for part in parts:
        if (not part or part[-1] in " ." or re.search(r'[\\:*?"<>|\x00-\x1f]', part)
                or _DEVICE.fullmatch(part.split(".")[0].rstrip())):
            raise ValueError("Недопустимое имя файла в резервной копии.")
    return parts


def _check_link(path, *, probe=True):
    st = path.lstat()


    if stat.S_ISLNK(st.st_mode) or (getattr(st, "st_reparse_tag", 0) & 0x20000000):
        raise ValueError(f"Вместо ссылки нужна собственная копия файла или папки «{path.name}».")
    if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
        raise ValueError(f"Неподдерживаемый тип файла «{path.name}».")



    cloud_flags = stat.FILE_ATTRIBUTE_OFFLINE | getattr(stat, "FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS", 0x00400000)
    if (probe and stat.S_ISREG(st.st_mode)
            and getattr(st, "st_file_attributes", 0) & cloud_flags):
        try:
            with path.open("rb") as stream:
                stream.read(1)
        except OSError as exc:
            raise ValueError(f"Файл доступен только в облаке и не читается. {path}. "
                             "Проверьте OneDrive, скачайте папку на этот компьютер "
                             "и дождитесь окончания синхронизации. Затем повторите проверку.") from exc
        return _check_link(path, probe=False)
    return st.st_mode, st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino


def _excluded(part):
    s = part.casefold()
    return (s.startswith(("~$", ".env.", ".env-", ".ekodoc-stage-")) or
            s.endswith((".tmp", ".lock", ".lck", ".partial", ".crdownload")) or
            s in (".env", "desktop.ini", "thumbs.db", "__pycache__", ".git", ".venv") or
            bool(_SECRET.fullmatch(s)))


def _scan(base: Path, label: str):
    """Фиксировать исчезнувшие, добавленные и изменённые файлы, не обходить ссылки."""
    result = {}
    try:
        mode = _check_link(base)[0]
    except FileNotFoundError:
        return result
    if not stat.S_ISDIR(mode):
        raise ValueError(f"Ожидалась папка {base}.")
    stack = [base]
    while stack:
        folder = stack.pop()
        for p in sorted(folder.iterdir()):
            if _excluded(p.name):
                continue
            signature = _check_link(p)
            name = label + "/" + p.relative_to(base).as_posix()
            _parts(name)
            if stat.S_ISDIR(signature[0]):
                result[name] = (p, None)
                stack.append(p)
            else:
                result[name] = (p, signature)
    return result


def _json(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _draft_path(context):
    return hashlib.sha256(str(context.resolve()).encode("utf8")).hexdigest() + ".json"


def _safe_setting(name, raw):
    if len(raw) > _SETTINGS_LIMIT:
        raise ValueError("Слишком большой файл параметров.")
    if name == "network-mode.txt":
        if raw.strip() != b"offline":
            raise ValueError("Из архива нельзя разрешить сетевые запросы.")
        return b"offline"
    obj = json.loads(raw.decode("utf-8-sig"))
    if name == "ui.json" and isinstance(obj, dict):
        n = obj.get("backups_keep")
        if type(n) is int and 1 <= n <= 365:
            return _json({"backups_keep": n})
        return _json({})
    if name == "table-views.json" and isinstance(obj, dict):
        return _json({key: table_views._clean(val) for key, val in obj.items() if key in table_views._NAMES})
    if name.startswith("form_drafts/") and len(name.split("/")) == 3 and isinstance(obj, list):
        if (len(obj) <= 72 and all(
                isinstance(r, dict) and set(r) == {"id", "seq", "date", "version", "fields"}
                and type(r["seq"]) is int and r["seq"] > 0
                and isinstance(r["id"], str) and re.fullmatch(r"[a-zA-Z0-9-]{8,80}", r["id"])
                and r["version"] in ("current", "stale")
                and isinstance(r["date"], str) and re.fullmatch(r"[\d.: ]{1,32}", r["date"])
                and form_drafts._safe_fields(r["fields"])
                and all(not PureWindowsPath(str(x)).drive and not str(x).startswith("/")
                        for x in r["fields"].values())
                for r in obj)):
            return _json(obj)
    raise ValueError("В резервной копии недопустимые параметры.")


def _settings(folder: Path, contents, notes):
    """Белый список. Не переносим учётные данные, сетевые разрешения и пути."""
    files = {}
    targets = {"ui.json": None, "table-views.json": None, "network-mode.txt": None}
    for path, (p, sig) in contents.items():
        parts = path.split("/")
        if len(parts) == 4 and parts[0] == "database" and parts[-1] == "context.json" and sig:
            targets["form_drafts/" + "/".join(parts[1:3])] = p
    for name, context in targets.items():
        local = folder / name if context is None else folder / "form_drafts" / _draft_path(context)
        try:
            if context is not None:
                _check_link(local.parent)
            sig = _check_link(local)
        except FileNotFoundError:
            continue
        try:
            if sig[1] > _SETTINGS_LIMIT:
                raise ValueError()
            raw = local.read_bytes()
            if context is not None:
                records = json.loads(raw.decode("utf-8-sig"))
                version = workspace.context_version(context)
                if not isinstance(records, list) or not version:
                    raise ValueError()
                for r in records:
                    if not isinstance(r, dict):
                        raise ValueError()
                    r["version"] = "current" if r.get("version") == version else "stale"
                raw = _json(records)
            elif name == "network-mode.txt" and raw.strip() == b"online":
                continue
            data = _safe_setting(name, raw)
            if data not in (b"{}", b"[]"):
                files["settings/" + name] = data
        except (ValueError, TypeError, RecursionError):
            notes.append(f"Не перенесены неподдерживаемые параметры «{name}».")
    return files


def _transfer(source, dest=None):
    digest = hashlib.sha256()
    size = 0
    while block := source.read(_BLOCK):
        size += len(block)
        digest.update(block)
        if dest is not None:
            dest.write(block)
    return size, digest.hexdigest()


def _validate_cards(contents):
    warnings = []
    for name, (path, sig) in contents.items():
        parts = name.split("/")
        if parts[0] != "database" or parts[1].startswith("."):
            continue
        if not sig:
            card = "org.json" if len(parts) == 2 else "context.json" if len(parts) == 3 else None
            if card:
                try:
                    workspace.check_sync_conflicts(path / card)
                except workspace.ContextConflict:
                    warnings.append(f"Есть конфликт синхронизации {name}. Сверьте обе версии перед работой.")
        elif ((len(parts) == 3 and parts[-1] == "org.json") or
              (len(parts) == 4 and parts[-1] in ("context.json", "sources.json", "candidates.json"))):
            try:
                if not isinstance(json.loads(path.read_text(encoding="utf-8-sig")), dict):
                    raise ValueError()
            except (ValueError, RecursionError):
                warnings.append(f"Файл {name} не читается как карточка. Он сохранён для восстановления.")
    return warnings


def _new_path(path):
    p = Path(path).absolute()
    if not p.name or p.name in (".", "..") or os.path.lexists(p):
        raise ValueError(f"Укажите новое имя. Путь уже существует или недопустим: {p}")
    _parts("database/" + p.name)
    return p.parent.resolve() / p.name


def _publish(source, target):
    if os.name == "nt" or source.is_dir():

        if os.path.lexists(target):
            raise FileExistsError(target)
        source.rename(target)
    else:
        os.link(source, target)


def create(archive: Path, *, workspace_dir: Path | None = None, results_dir: Path | None = None,
           settings_dir: Path | None = None, include_results: bool = False,
           include_settings: bool = True) -> dict:
    """Создать новую копию и проверить её до появления окончательного имени."""
    db = _source_path(workspace_dir) if workspace_dir is not None else resolve_workspace()
    out = (Path(results_dir) if results_dir is not None else workspace.results_root())
    out = _source_path(out) if include_results else out.resolve()
    cfg = (Path(settings_dir) if settings_dir is not None else config_dir())
    cfg = _source_path(cfg) if include_settings else cfg.resolve()
    target = _new_path(archive)
    if target.suffix.casefold() != ".zip":
        raise ValueError("Укажите новое имя резервной копии с расширением .zip.")
    if target.is_relative_to(db) or target.is_relative_to(out) or target.is_relative_to(cfg):
        raise ValueError("Храните архив отдельно от базы, документов и настроек.")
    if cfg.is_relative_to(db) or (include_results and cfg.is_relative_to(out)):
        raise ValueError("Отделите профиль настроек от данных, чтобы не перенести секреты.")
    if include_results and (out.is_relative_to(db) or db.is_relative_to(out)):
        raise ValueError("Для переноса выберите непересекающиеся папки базы и документов.")
    notes = []
    if not db.exists():
        notes.append("Папка базы ещё не создана.")
    if include_results and not out.exists():
        notes.append("Папки с готовыми документами ещё нет.")

    def snapshot():
        contents = _scan(db, "database")
        if include_results:
            contents.update(_scan(out, "results"))
        settings = _settings(cfg, contents, notes) if include_settings else {}
        return contents, settings

    contents, settings = snapshot()
    warnings = _validate_cards(contents)
    info = {"format": _FORMAT, "version": __version__,
            "created": datetime.now().astimezone().isoformat(timespec="seconds"),
            "include_results": include_results, "include_settings": include_settings,
            "warnings": warnings, "notes": notes, "entries": {}}
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".ekodoc-stage-") as stage:
        partial = Path(stage) / "backup.partial"
        with zipfile.ZipFile(partial, "x", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
            for name, (path, sig) in contents.items():
                if not sig:
                    info["entries"][name] = None
                    continue
                if _check_link(path) != sig:
                    raise ValueError("Файл изменился перед копированием. Повторите операцию.")
                with path.open("rb") as src, z.open(name, "w", force_zip64=True) as dest:
                    size, digest = _transfer(src, dest)
                info["entries"][name] = [size, digest, sig[2]]
            for name, data in settings.items():
                z.writestr(name, data)
                info["entries"][name] = [len(data), hashlib.sha256(data).hexdigest(), 0]
            z.writestr(_MANIFEST, _json(info))
        checked = inspect_backup(partial)

        for name, (path, sig) in contents.items():
            if sig:
                with path.open("rb") as src:
                    if list(_transfer(src)) != info["entries"][name][:2]:
                        raise ValueError("Во время резервирования файл изменился. Повторите операцию.")
        if snapshot() != (contents, settings):
            raise ValueError("Пока шло копирование, данные изменились. Закройте другие окна и повторите.")
        _publish(partial, target)
    checked["archive"] = str(target)
    return checked


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Повтор записи в описи резервной копии.")
        result[key] = value
    return result


def _read_manifest(z):
    members = z.infolist()
    if any(m.orig_filename != m.filename or m.is_dir() or (m.flag_bits & 1)
           or m.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
           or stat.S_IFMT(m.external_attr >> 16) not in (0, stat.S_IFREG)
           or (m.external_attr & 0x400) for m in members):
        raise ValueError("В резервной копии есть ссылки или неподдерживаемые файлы.")
    files = {m.filename for m in members}
    if _MANIFEST not in files or len(files) != len(members) or z.getinfo(_MANIFEST).file_size > _LIMIT:
        raise ValueError("Не найдена или повреждена опись резервной копии.")
    doc = json.loads(z.read(_MANIFEST).decode("utf8"), object_pairs_hook=_unique)
    if (not isinstance(doc, dict) or doc.get("format") != _FORMAT or
            not isinstance(doc.get("entries"), dict) or
            not isinstance(doc.get("version"), str) or not isinstance(doc.get("created"), str) or
            not all(isinstance(doc.get(k), bool) for k in ("include_results", "include_settings")) or
            not all(isinstance(doc.get(k), list) and all(isinstance(x, str) for x in doc[k])
                    for k in ("warnings", "notes"))):
        raise ValueError("Неизвестный формат или версия резервной копии.")
    entries = doc["entries"]
    if {k for k, v in entries.items() if v is not None} != files - {_MANIFEST}:
        raise ValueError("Состав архива отличается от описи.")
    aliases = set()
    for name, item in entries.items():
        parts = _parts(name)
        alias = _key(name)
        if alias in aliases or any(_excluded(part) for part in parts):
            raise ValueError("Запрещённое имя или конфликт имён файлов для Windows.")
        aliases.add(alias)
        if parts[0] == "settings":
            if not doc["include_settings"] or item is None:
                raise ValueError("Лишний файл параметров.")
            if len(parts) == 4 and parts[1] == "form_drafts":
                context = "/".join(("database", parts[2], parts[3], "context.json"))
                if not entries.get(context):
                    raise ValueError("Нет площадки для черновика.")
        else:
            if parts[0] == "results" and not doc["include_results"]:
                raise ValueError("Лишний файл результатов.")
            parent = name.rsplit("/", 1)[0]
            if len(parts) > 2 and (parent not in entries or entries[parent] is not None):
                raise ValueError("Нарушена структура каталогов в резервной копии.")
        if item is not None and (not isinstance(item, list) or len(item) != 3
                                 or type(item[0]) is not int or item[0] != z.getinfo(name).file_size
                                 or not isinstance(item[1], str) or not re.fullmatch("[0-9a-f]{64}", item[1])
                                 or type(item[2]) is not int or not -(2**63) <= item[2] < 2**63):
            raise ValueError("Повреждена запись в описи.")
    return doc


def _rebind(name, data, stage, target):
    _, org, site = name.split("/")
    rel = Path(_ROOTS["database"]) / org / site / "context.json"
    card, after = stage / rel, target / rel


    version = workspace.context_version(card)
    if not version:
        raise ValueError("Не удалось проверить версию для черновика.")
    updated = version.rsplit("-", 1)[0] + "-" + workspace._site_stamp(after, card.read_bytes())
    records = json.loads(data)
    for r in records:
        if r["version"] == "current":
            r["version"] = updated
    return "form_drafts/" + _draft_path(after), _json(records)


def _check_archive(path, target=None, stage=None, expected=""):
    _check_link(path)
    with path.open("rb") as stream:
        digest = _transfer(stream)[1]
        if expected and (not isinstance(expected, str) or digest != expected.strip().lower()):
            raise ValueError("Архив изменился после проверки. Сверьте его контрольную сумму.")
        with zipfile.ZipFile(stream, "r") as z:
            doc = _read_manifest(z)
            files = {k: v for k, v in doc["entries"].items() if v is not None}
            total = sum(v[0] for v in files.values())
            if stage is not None:
                if shutil.disk_usage(stage).free < total:
                    raise ValueError("Недостаточно места для восстановления резервной копии.")
                for folder in _ROOTS.values():
                    (stage / folder).mkdir()

            for name in sorted(doc["entries"]):
                parts = name.split("/")
                meta = doc["entries"][name]
                if stage is not None:
                    dest = stage.joinpath(_ROOTS[parts[0]], *parts[1:])
                    if not dest.resolve().is_relative_to(stage):
                        raise ValueError("Неверный путь в резервной копии.")
                if meta is None:
                    if stage is not None:
                        dest.mkdir()
                    continue
                if parts[0] == "settings":
                    if meta[0] > _SETTINGS_LIMIT:
                        raise ValueError("Слишком большой файл параметров.")
                    data = z.read(name)
                    relative = "/".join(parts[1:])
                    if _safe_setting(relative, data) != data:
                        raise ValueError("Неподдерживаемые параметры в копии.")
                    got = (len(data), hashlib.sha256(data).hexdigest())
                    if stage is not None:
                        if relative.startswith("form_drafts/"):
                            relative, data = _rebind(relative, data, stage, target)
                            dest = stage / _ROOTS["settings"] / relative
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with dest.open("xb") as f:
                            f.write(data)
                else:
                    with z.open(name) as src:
                        if stage is None:
                            got = _transfer(src)
                        else:
                            with dest.open("xb") as f:
                                got = _transfer(src, f)
                            os.utime(dest, ns=(meta[2], meta[2]))
                            with dest.open("rb") as f:
                                if _transfer(f) != got:
                                    raise ValueError("Файл изменился после записи.")
                if list(got) != meta[:2]:
                    raise ValueError(f"Контрольная сумма файла «{name}» не совпала.")
        stream.seek(0)
        if digest != _transfer(stream)[1]:
            raise ValueError("Резервная копия изменилась во время чтения.")
    def count(filename, levels):
        return sum(1 for name in files if name.startswith("database/") and name.count("/") == levels
                   and name.endswith("/" + filename) and not name.startswith("database/."))
    result = {k: doc[k] for k in ("version", "created", "include_results", "include_settings", "warnings", "notes")}
    result.update(archive=str(path), sha256=digest, files=len(files), bytes=total,
                  organizations=count("org.json", 2), sites=count("context.json", 3))
    return result


def _checked(path, **kwargs):
    try:
        return _check_archive(path, **kwargs)
    except (zipfile.BadZipFile, NotImplementedError, RecursionError, OverflowError, zlib.error, EOFError,
            json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError("Повреждён архив или его опись. Исходная база не изменена.") from exc


def inspect_backup(archive: Path) -> dict:
    """Проверить структуру, состав, все данные и контрольные суммы без распаковки."""
    return _checked(Path(archive).absolute())


def restore(archive: Path, destination: Path, *, expected_sha256: str = "") -> dict:
    """Восстановить в отдельную новую папку. Автоматического переключения нет."""
    path = Path(archive).absolute()
    target = _new_path(destination)
    if any(target.is_relative_to(folder.resolve())
           for folder in (resolve_workspace(), config_dir(), workspace.results_root())):
        raise ValueError("Восстановление возможно только вне рабочих папок программы.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".ekodoc-stage-") as tmp:
        stage = Path(tmp).resolve() / "data"
        stage.mkdir()
        result = _checked(path, target=target, stage=stage, expected=expected_sha256)
        _publish(stage, target)
    result.update(destination=str(target), workspace=str(target / _ROOTS["database"]),
                  results=str(target / _ROOTS["results"]), settings=str(target / _ROOTS["settings"]))
    return result
