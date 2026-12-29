"""Проверки двух копий базы. Ни одна новая карточка не видна до проверки всех файлов."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
from uuid import uuid4

from . import base_backup, workspace as ws


def _variant(original, candidate):
    """Отличать типичные суффиксы копии от служебных context.json.tmp и отчётов."""
    name = candidate.name.casefold()
    start = original.stem.casefold()
    if name == original.name.casefold() or not name.endswith(".json"):
        return False
    if not name.startswith((start+"-", start+" (", start+" - ", start+" — ")):
        return False
    suffix = name[len(start):-5].strip(" -—")
    if not suffix:
        return False
    if (re.match(r"^(?:desktop-|laptop-|pc(?:-|$)|копия|copy|conflicted copy|\(\d+\))", suffix)
            or suffix == os.environ.get("COMPUTERNAME","").casefold()):
        return True


    try:
        obj = json.loads(candidate.read_bytes().decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        return True
    fields = ({"period","organization","objects","extra","wastes","waste_acts",
               "pollutants","water"} if start == "context" else set(ws.Organization.__dataclass_fields__))
    return isinstance(obj, dict) and bool(obj.keys() & fields)


def check_siblings(path: Path) -> None:
    try:
        files = list(path.parent.iterdir())
    except FileNotFoundError:
        return
    original = None
    for other in files:
        if not _variant(path, other):
            continue
        if original is None:
            try:
                original = path.read_bytes()
            except FileNotFoundError:
                original = b""
        copy = other.read_bytes()
        if original and original == copy:
            continue
        try:
            if original and (_card_digest(original) == _card_digest(copy)):
                continue
        except (ValueError, UnicodeError):
            pass
        raise ws.ContextConflict(
            f"Конфликт синхронизации, папка «{path.parent.name}». Проверьте {path.name} и "
            f"{other.name}. Сохраните обе копии отдельно, сверьте их и оставьте в папке "
            f"согласованную карточку под именем {path.name}. Перечитайте данные.")


def _card_digest(raw):
    return ws._content_stamp(json.loads(raw.decode("utf-8-sig")))


def pair_id(one, two):
    paths = sorted(os.path.normcase(str(p.resolve())) for p in (one,two))
    return ws._content_stamp(paths)


def _safe(path):
    info = path.lstat()

    if stat.S_ISLNK(info.st_mode) or getattr(info,"st_reparse_tag",0) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003):
        raise ValueError(f"Вместо данных найдена ссылка {path}. Перенос остановлен.")
    return info


def _has(path):
    try:
        _safe(path)
        return True
    except FileNotFoundError:
        return False


def _hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _site_contents(folder):
    for p in sorted(folder.iterdir()):
        info = _safe(p)
        if stat.S_ISDIR(info.st_mode):
            yield from _site_contents(p)
        elif stat.S_ISREG(info.st_mode):
            if not p.name.endswith((".tmp",".lock")):
                yield p
        else:
            raise OSError(f"Файл недоступен для переноса: {p}")


def _site_digest(site):
    entries = {}
    for p in sorted(site.iterdir()):
        if p.name.casefold() == "out":
            continue
        info = _safe(p)
        for f in (_site_contents(p) if stat.S_ISDIR(info.st_mode) else [p]):
            if f.name.endswith((".tmp",".lock")):
                continue
            entries[f.relative_to(site).as_posix()] = (
                _card_digest(f.read_bytes()) if f == site / "context.json" else _hash(f))
    return ws._content_stamp(entries)


def _digest(key, p):
    if key.name == "org.json":
        return _card_digest(p.read_bytes())
    if key.name == "oktmo_auto_org.json":
        return _hash(p)
    return _site_digest(p)


def _manifest(root):
    """Одновременно читаем все переносимые файлы, недоступность останавливает всю операцию."""
    result = {}
    if not _has(root):
        return result
    for org in sorted(root.iterdir()):
        if org.name.startswith(".") or not stat.S_ISDIR(_safe(org).st_mode):
            continue
        card = org / "org.json"
        check_siblings(card)
        known = _has(card)
        if known:
            ws._organization_at(card)
            result[card.relative_to(root)] = _card_digest(card.read_bytes())
            proof = org / "oktmo_auto_org.json"
            if _has(proof):
                result[proof.relative_to(root)] = _hash(proof)
        for site in sorted(org.iterdir()):
            if not stat.S_ISDIR(_safe(site).st_mode) or ws._site_backup_name(site.name):
                continue
            path = site / "context.json"
            check_siblings(path)
            if not _has(path):
                continue
            if not known:
                raise ValueError(f"Перенос остановлен. У «{org.name}» отсутствует org.json.")
            if not base_backup.parses(path):
                raise ValueError(f"Не читается карточка {path}. Перенос остановлен.")
            result[site.relative_to(root)] = _site_digest(site)
    return result


def _record(key):
    return hashlib.sha256(os.path.normcase(str(key)).encode("utf8")).hexdigest()


def _plan(source, target, left, right, previous, strict, log):
    chosen = []
    for key in left.keys() & right.keys():
        if key.name == "org.json":
            a, b = ws._organization_at(source / key), ws._organization_at(target / key)
            for field, label in (("inn","ИНН"),("ogrn","ОГРН")):
                x, y = ws._digits(getattr(a,field)), ws._digits(getattr(b,field))
                if x and y and x!=y:
                    raise ValueError(f"Перенос остановлен. У одноимённых организаций «{key.parent}» "
                                     f"различается {label}. Сверьте обе карточки.")
    for key in sorted(left.keys() | right.keys()):
        old = previous.get(_record(key))
        a, b = left.get(key), right.get(key)
        if a == b:
            continue
        if strict and old and (not a or not b):
            raise ws.ContextConflict(f"Перенос остановлен. «{key}» исчезло из одной базы. "
                                     "Сверьте удаление и доступность файлов.")
        if not a:
            continue
        if not b:
            if _has(target / key):
                raise ws.ContextConflict(f"В папке назначения уже есть неполная запись «{key}». "
                                         "Проверьте синхронизацию.")
            chosen.append(key)
            continue
        if strict or key.name in ("org.json","oktmo_auto_org.json"):


            if old == a:
                log.append(f"«{key}» изменено в папке назначения. Сохранена её редакция.")
                continue
            if old != b:
                raise ws.ContextConflict(f"Конфликт переноса «{key}». В двух базах разные данные. "
                                         "Сохраните обе копии и сверьте их перед переключением.")
        else:

            delta = ((source / key / "context.json").stat().st_mtime -
                     (target / key / "context.json").stat().st_mtime)
            if abs(delta) <= 1:
                raise ws.ContextConflict(f"Конфликт переноса «{key}». Сверьте обе карточки.")
            if delta < 0:
                log.append(f"«{key}» сохранена в прежнем состоянии.")
                continue
        chosen.append(key)
    return chosen


def transfer(source, target, *, previous, strict, log):
    """Проверить и подготовить весь перенос. Публиковать только завершённые записи."""
    a, b = source.resolve(), target.resolve()
    if a == b or a in b.parents or b in a.parents:
        raise ValueError("Для переноса нужны разные невложенные папки.")
    left, right = _manifest(source), _manifest(target)
    chosen = _plan(source, target, left, right, previous, strict, log)
    token = uuid4().hex[:16]
    stage = target.parent / (".перенос-" + token)
    def ignore(path,names):
        return [n for n in names if n.endswith((".tmp",".lock")) or
                (n.casefold()=="out" and Path(path).parent.parent==source)]
    for key in chosen:
        p = source / key
        out = stage / key
        out.parent.mkdir(parents=True,exist_ok=True)
        if p.is_file():
            shutil.copy2(p,out)
        else:
            shutil.copytree(p,out,ignore=ignore,copy_function=shutil.copy2)
        if _digest(key, out) != left[key]:
            raise ws.ContextConflict(f"Не удалось подтвердить содержимое «{key}». Повторите перенос.")
    if left != _manifest(source) or right != _manifest(target):
        raise ws.ContextConflict("Пока шёл перенос, данные изменились. Повторите после синхронизации.")
    target.mkdir(parents=True,exist_ok=True)
    done = []
    try:
        for key in chosen:
            p = target / key
            p.parent.mkdir(parents=True,exist_ok=True)
            backup = None
            if key in right:
                backup = p.with_name(p.name+".бэкап-"+token)
                p.rename(backup)
                log.append(f"Прежняя версия сохранена в «{backup.name}».")
            done.append((key,backup))
            if backup is not None and _digest(key, backup) != right[key]:
                raise ws.ContextConflict(f"«{key}» изменено в момент переноса. Сверьте обе базы.")
            if _has(p):
                raise ws.ContextConflict(f"В папке назначения появилась новая копия «{key}».")
            (stage / key).rename(p)
            log.append(f"Запись «{key}» перенесена.")
        expected = {**right, **{k:left[k] for k in chosen}}
        if _manifest(target) != expected or _manifest(source)!=left:
            raise ws.ContextConflict("Данные изменились во время проверки записи. Проверьте синхронизацию.")
    except Exception as error:
        for key,backup in reversed(done):
            p = target / key
            try:
                if not _has(stage / key):
                    p.rename(stage / key)
                if backup is not None and not _has(p):
                    backup.rename(p)
            except OSError as exc:
                log.append(f"Сверьте «{key}» и предыдущую копию {backup}: {exc}")
        raise OSError(f"Перенос прерван. Проверьте исходную базу и {stage.name}. {error}") from error
    if chosen:
        for key in chosen:
            try:
                (stage/key).parent.rmdir()
            except OSError:
                pass
        try:
            stage.rmdir()
        except OSError:
            pass
    return {_record(k):v for k,v in left.items() if expected.get(k)==v or previous.get(_record(k))==v}
