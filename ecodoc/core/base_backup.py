"""Дежурная копия базы площадки и восстановление по решению пользователя
(волна ЗП-1, зона S1, P9-20, шаг 1; 14.11.2026).

Было: повреждённый или пустой context.json (обрыв синхронизации OneDrive,
«файл по требованию» без сети) — площадка не открывается, в окне
«JSONDecodeError: …», прежней версии базы нет нигде (копия делалась только
перед «Очисткой данных» и ИИ-заданием).

Стало:
  daily_backup(org, site) — зовёт workspace.save_context перед записью: если
      context.json есть, разбирается и копии за сегодня ещё нет — в
      <папка площадки>\\копии\\<ГГГГ-ММ-ДД>\\ ложатся context.json,
      candidates.json, sources.json (каких нет или какие не разбираются —
      пропускаются) и org.json организации — состояние базы на начало дня.
      Повреждённый context.json в копию не кладётся и хорошие копии не
      вытесняет. Хранятся последние 10 дат (ui.json «backups_keep»).
      Запись — через временное имя и core/atomic (write_bytes_atomic).
  list_backups(org, site) — копии площадки, свежие первыми.
  restore(org, site, date=None) — только по решению пользователя (правки после
      даты копии теряются): нынешний context.json не удаляется — остаётся
      рядом как «context.json.битый-<время>» (или «…до-восстановления-<время>»,
      если он читается); context.json — из копии; candidates.json,
      sources.json и org.json — из копии, только если нынешние не разбираются
      (или их нет), иначе остаются нынешние, и об этом сказано в ответе.

Копии ИИ-задания и очистки (context.до-…json) — отдельный механизм, не здесь.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import date, datetime
from pathlib import Path

from ecodoc.core.atomic import write_bytes_atomic

BACKUP_DIR = "копии"
STATE_FILES = ("context.json", "candidates.json", "sources.json")
KEEP_DEFAULT = 10
KEEP_SETTING = "backups_keep"
_DATE_RX = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _today() -> str:
    """Сегодняшняя дата ГГГГ-ММ-ДД (тесты подменяют)."""
    return date.today().isoformat()


def keep_count() -> int:
    """Сколько последних дат хранить (ui.json «backups_keep», по умолчанию 10)."""
    try:
        from ecodoc.core import workspace
        n = int(workspace._ui_config().get(KEEP_SETTING) or KEEP_DEFAULT)
    except (TypeError, ValueError):
        n = KEEP_DEFAULT
    return max(1, n)


def backup_root(org: str, site: str) -> Path:
    from ecodoc.core import workspace
    return workspace.site_dir(org, site) / BACKUP_DIR


def parses(path: Path) -> bool:
    """Проверяется структура карточки, а не только синтаксис JSON."""
    return _good_bytes(path) is not None


def _good_bytes(path: Path) -> bytes | None:
    """Байты файла, если он есть и разбирается; иначе None."""
    try:
        raw = Path(path).read_bytes()
        text = raw.decode("utf-8-sig")
        if not text.strip(" \t\r\n\x00"):
            return None
        data = json.loads(text)
        if path.name == "context.json":
            from . import serialize
            serialize.check_card(data)
            serialize.from_dict(data)
        elif path.name == "org.json":
            from .models import Organization
            if not isinstance(data, dict) or not data.keys() & Organization.__dataclass_fields__.keys():
                return None
        return raw
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
        return None


def human_size(n: int) -> str:
    if n < 1024:
        return f"{n} байт"
    if n < 1024 * 1024:
        return f"{round(n / 1024)} КБ"
    return f"{n / (1024 * 1024):.1f} МБ".replace(".", ",")


def ru_date(iso: str) -> str:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", str(iso or ""))
    return f"{m.group(3)}.{m.group(2)}.{m.group(1)}" if m else str(iso or "")


def _date_dirs(root: Path) -> list[Path]:
    try:
        return sorted((p for p in root.iterdir() if p.is_dir() and _DATE_RX.match(p.name)),
                      key=lambda p: p.name)
    except OSError:
        return []


def daily_backup(org: str, site: str) -> dict:
    """Дежурная копия на начало дня (см. модуль). {"status": made | exists |
    skipped | none, "date", "files", "pruned", "reason"}. Ошибки записи
    бросаются наружу — save_context превращает их в предупреждение."""
    from ecodoc.core import workspace
    site_d = workspace.site_dir(org, site)
    ctx_p = site_d / "context.json"
    day = _today()
    if not ctx_p.is_file():
        return {"status": "none", "date": day}
    dst = site_d / BACKUP_DIR / day
    if (dst / "context.json").is_file():
        return {"status": "exists", "date": day}
    ctx_bytes = _good_bytes(ctx_p)
    if ctx_bytes is None:

        return {"status": "skipped", "date": day, "reason": "context.json не разбирается"}
    dst.mkdir(parents=True, exist_ok=True)
    files: list[str] = []
    others = [(site_d / n) for n in STATE_FILES if n != "context.json"]
    others.append(workspace.org_dir(org) / "org.json")
    for src in others:
        raw = _good_bytes(src) if src.is_file() else None
        if raw is None:
            continue
        write_bytes_atomic(dst / src.name, raw)
        files.append(src.name)


    write_bytes_atomic(dst / "context.json", ctx_bytes)
    files.insert(0, "context.json")
    pruned = prune(org, site)
    return {"status": "made", "date": day, "files": files, "pruned": pruned}


def prune(org: str, site: str, keep: int | None = None) -> list[str]:
    """Оставить последние keep дат (по умолчанию — keep_count()); незавершённые
    папки (без context.json) прошлых дней — убрать. Сегодняшнюю — никогда."""
    root = backup_root(org, site)
    keep = keep_count() if keep is None else max(1, int(keep))
    today = _today()
    gone: list[str] = []
    dirs = _date_dirs(root)
    complete = [p for p in dirs if (p / "context.json").is_file()]
    for p in dirs:
        if p.name != today and not (p / "context.json").is_file():
            shutil.rmtree(p, ignore_errors=True)
            gone.append(p.name)
    for p in complete[:-keep] if len(complete) > keep else []:
        if p.name == today:
            continue
        shutil.rmtree(p, ignore_errors=True)
        gone.append(p.name)
    return gone


def list_backups(org: str, site: str) -> list[dict]:
    """Копии площадки, свежие первыми: [{date, size (байт context.json),
    size_text, files, path}]."""
    out = []
    for p in reversed(_date_dirs(backup_root(org, site))):
        ctx_p = p / "context.json"
        if not ctx_p.is_file():
            continue
        try:
            size = ctx_p.stat().st_size
            files = sorted(f.name for f in p.iterdir() if f.is_file())
        except OSError:
            continue
        out.append({"date": p.name, "size": size, "size_text": human_size(size),
                    "files": files, "path": str(p)})
    return out


def restore(org: str, site: str, date: str | None = None) -> dict:
    """Восстановить базу площадки из копии (последней или за date ГГГГ-ММ-ДД).

    Только по решению пользователя: правки после даты копии теряются.
    Возвращает {ok, date, restored, kept, saved_as, message}. Нет копий /
    нет копии за дату / копия не разбирается — исключение с понятным текстом,
    ничего не меняется. Идёт приём по площадке — SiteBusy."""
    from ecodoc.core import site_lock, workspace
    backups = list_backups(org, site)
    if not backups:
        raise FileNotFoundError(
            f"Копий базы площадки «{site}» нет ({backup_root(org, site)}). Прежнюю версию "
            f"можно поискать в корзине базы и в истории версий OneDrive (правый щелчок "
            f"по файлу context.json → «Журнал версий»).")
    want = str(date or "").strip()
    pick = next((b for b in backups if b["date"] == want), None) if want else backups[0]
    if pick is None:
        have = ", ".join(ru_date(b["date"]) for b in backups)
        raise FileNotFoundError(f"Копии базы площадки «{site}» от {ru_date(want)} нет. "
                                f"Есть копии: {have}.")
    src = Path(pick["path"])
    ctx_new = _good_bytes(src / "context.json")
    if ctx_new is None:
        raise ValueError(f"Копия базы площадки «{site}» от {ru_date(pick['date'])} сама не "
                         f"читается ({src / 'context.json'}) — выберите другую дату.")
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    site_d = workspace.site_dir(org, site)
    restored: list[str] = []
    kept: list[str] = []
    notes: list[str] = []
    saved_as = ""
    with site_lock.update(org, site), site_lock.update(org, "org.json"):
        cur = site_d / "context.json"
        if cur.exists():
            tag = "до-восстановления" if parses(cur) else "битый"
            saved = site_d / f"context.json.{tag}-{stamp}"
            shutil.copy2(cur, saved)
            saved_as = saved.name
        write_bytes_atomic(cur, ctx_new)
        restored.append("context.json")
        pairs = [(site_d / n, src / n) for n in STATE_FILES if n != "context.json"]
        pairs.append((workspace.org_dir(org) / "org.json", src / "org.json"))
        for cur_f, bak_f in pairs:
            if cur_f.exists() and parses(cur_f):
                kept.append(cur_f.name)
                continue
            raw = _good_bytes(bak_f) if bak_f.is_file() else None
            if raw is None:
                if not cur_f.exists():
                    continue
                notes.append(f"{cur_f.name} не читается, а в копии его нет — оставлен как есть")
                continue
            if cur_f.exists():
                shutil.copy2(cur_f, cur_f.with_name(f"{cur_f.name}.битый-{stamp}"))
            write_bytes_atomic(cur_f, raw)
            restored.append(cur_f.name)
    msg = (f"База площадки «{site}» восстановлена из копии от {ru_date(pick['date'])}: "
           + ", ".join(restored) + ".")
    if saved_as:
        msg += f" Прежний context.json сохранён рядом как {saved_as}."
    if kept:
        msg += (" Оставлены нынешние (читаются, копия не применялась): "
                + ", ".join(kept) + ".")
    if notes:
        msg += " " + "; ".join(notes) + "."
    msg += (f" Копия — состояние на начало дня {ru_date(pick['date'])}: правки, сделанные "
            f"позже, в восстановленной базе отсутствуют.")
    return {"ok": True, "date": pick["date"], "restored": restored, "kept": kept,
            "saved_as": saved_as, "notes": notes, "message": msg}
