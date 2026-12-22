"""Рабочее пространство: несколько организаций, у каждой — несколько площадок.

Структура на диске (корень — $ECODOC_WORKSPACE или ./ecodoc_workspace):

    <корень>/
      <организация>/
        org.json            реквизиты организации (общие для площадок)
        <площадка>/
          context.json      контекст площадки (организация подставляется из org.json)
          attachments/      принятые входящие документы
          out/              сгенерированные формы

Любая команда CLI вместо -i context.json может принять --org/--site:
контекст собирается из org.json + context.json площадки.
"""
from __future__ import annotations

from ecodoc.core.atomic import clean_orphans, write_bytes_atomic, write_text_atomic

import copy
import json
import os
import re
from dataclasses import asdict
from pathlib import Path

from ecodoc.core import serialize, site_lock
from ecodoc.core.models import Organization, ReportContext


def _onedrive() -> Path | None:
    """Папка OneDrive этой машины (env OneDrive → ~/OneDrive), если есть."""
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        p = os.environ.get(var)
        if p and Path(p).is_dir():
            return Path(p)
    p = Path.home() / "OneDrive"
    return p if p.is_dir() else None


_MERGE_LOCK = __import__("threading").Lock()
_MOVED_MARKER = "ПЕРЕНЕСЕНО-в-OneDrive.txt"
_ROOT_CACHE: Path | None = None    # решение принимается ОДИН раз на процесс


def root() -> Path:
    """Корень рабочего пространства.

    Приоритет: $ECODOC_WORKSPACE → ./ecodoc_workspace (если уже создан,
    обратная совместимость) → **OneDrive/ЭКО.DOC** (общая база для всех
    компьютеров пользователя; локальная ~/ЭКО.DOC при первом запуске
    вливается в неё) → ~/ЭКО.DOC (без OneDrive).
    """
    global _ROOT_CACHE
    env = os.environ.get("ECODOC_WORKSPACE")
    if env:
        return Path(env)
    local_ws = Path("ecodoc_workspace")
    if local_ws.is_dir():
        return local_ws
    if _ROOT_CACHE is not None:
        return _ROOT_CACHE
    with _MERGE_LOCK:
        if _ROOT_CACHE is not None:
            return _ROOT_CACHE
        # выбор пользователя: «общая база в OneDrive» или «только этот компьютер»
        # (ТЗ: «реализовать ВОЗМОЖНОСТЬ сохранять на онедрайве»)
        if storage_mode() == "local":
            _ROOT_CACHE = Path.home() / "ЭКО.DOC"
            return _ROOT_CACHE
        od = _onedrive()
        legacy = Path.home() / "ЭКО.DOC"
        if od is None:
            _ROOT_CACHE = legacy
            return _ROOT_CACHE
        shared = od / "ЭКО.DOC"
        # одноразовый перенос локальной базы этого компьютера в общую
        if (legacy.is_dir() and legacy.resolve() != shared.resolve()
                and not (legacy / _MOVED_MARKER).exists()):
            try:
                _merge_local_into_shared(legacy, shared)
            except Exception as e:              # перенос не должен ронять запуск
                print(f"⚠ Перенос базы в OneDrive не удался: {e} — "
                      f"работаем с локальной {legacy}")
                _ROOT_CACHE = legacy
                return _ROOT_CACHE
        _ROOT_CACHE = shared
        return _ROOT_CACHE


def storage_mode() -> str:
    """Где держать базу: 'shared' (OneDrive, по умолчанию) или 'local'."""
    mode = str(_ui_config().get("storage", "")).lower()
    return "local" if mode == "local" else "shared"


def set_storage_mode(mode: str) -> dict:
    """Переключить хранилище и перенести данные в выбранную сторону.

    Возвращает {'mode', 'root', 'log'}. Перенос — то же слияние, что при
    первом запуске: чего нет — копируется, при конфликте площадки побеждает
    более свежая, проигравшая версия сохраняется рядом в папке-бэкапе."""
    global _ROOT_CACHE
    mode = "local" if str(mode).lower() == "local" else "shared"
    was = root()
    od = _onedrive()
    shared = (od / "ЭКО.DOC") if od else None
    local = Path.home() / "ЭКО.DOC"
    if mode == "shared" and shared is None:
        raise RuntimeError("OneDrive на этом компьютере не найден — общая база "
                           "недоступна. Оставлено хранение только на этом ПК.")
    target = shared if mode == "shared" else local
    log: list[str] = []
    with _MERGE_LOCK:
        if was.exists() and target.resolve() != was.resolve():
            log = _merge_local_into_shared(was, target, keep_source=True)
        cfg = _ui_config()
        cfg["storage"] = mode
        _ui_path().parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(_ui_path(), json.dumps(cfg, ensure_ascii=False, indent=2))
        _ROOT_CACHE = target
    return {"mode": mode, "root": str(target), "log": log}


def _merge_local_into_shared(local: Path, shared: Path,
                             keep_source: bool = False) -> list[str]:
    """Влить локальную базу в общую (OneDrive) и переименовать локальную.

    Правила: организации/площадки, которых нет в общей, — копируются целиком;
    при конфликте площадки побеждает более свежий context.json (последняя
    работа), проигравшая версия сохраняется рядом в папке-бэкапе.
    После переноса локальная папка переименовывается в
    «ЭКО.DOC.перенесено-в-OneDrive» (данные не удаляются)."""
    import shutil
    import socket
    from datetime import datetime

    log: list[str] = []
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    shared.mkdir(parents=True, exist_ok=True)
    for org_d in sorted(local.iterdir()):
        if not org_d.is_dir() or not (org_d / "org.json").exists():
            continue
        dst_org = shared / org_d.name
        dst_org.mkdir(exist_ok=True)
        if not (dst_org / "org.json").exists():
            shutil.copy2(org_d / "org.json", dst_org / "org.json")
            log.append(f"организация {org_d.name}: перенесена")
        for site_d in sorted(org_d.iterdir()):
            if not site_d.is_dir() or not (site_d / "context.json").exists():
                continue
            dst_site = dst_org / site_d.name
            _no_out = shutil.ignore_patterns("out")   # готовые документы — не данные
            if not dst_site.exists():
                shutil.copytree(site_d, dst_site, ignore=_no_out)
                log.append(f"площадка {org_d.name}/{site_d.name}: перенесена")
                continue
            # конфликт: та же площадка есть в общей базе — свежая побеждает
            lm = (site_d / "context.json").stat().st_mtime
            try:
                sm = (dst_site / "context.json").stat().st_mtime
            except OSError:
                sm = 0.0
            if lm > sm + 1:                      # локальная свежее (запас 1 с)
                backup = dst_org / f"{site_d.name}.бэкап-{stamp}"
                shutil.move(str(dst_site), str(backup))
                shutil.copytree(site_d, dst_site, ignore=_no_out)
                log.append(f"площадка {org_d.name}/{site_d.name}: локальная свежее — "
                           f"перенесена, прежняя в {backup.name}")
            else:
                log.append(f"площадка {org_d.name}/{site_d.name}: в общей базе "
                           f"свежее — оставлена общая")
    if keep_source:
        # переключение хранилища вручную: исходную папку не трогаем —
        # пользователь сам решит, удалять ли её
        log.append(f"источник оставлен как есть: {local}")
        return log
    # локальную папку переименовываем (не удаляем) — повторный перенос не нужен.
    # Если папка занята другим процессом (старый сервер, OneDrive-синк) —
    # оставляем её с файлом-маркером: данные уже в общей базе, работа
    # продолжается с ней, а перенос при следующих запусках не повторяется.
    moved = local.with_name("ЭКО.DOC.перенесено-в-OneDrive")
    if moved.exists():
        moved = local.with_name(f"ЭКО.DOC.перенесено-в-OneDrive-{stamp}")
    try:
        shutil.move(str(local), str(moved))
        log.append(f"локальная база переименована: {moved}")
    except OSError as e:
        (local / _MOVED_MARKER).write_text(
            f"База перенесена в {shared} ({stamp}).\n"
            f"Эта папка больше НЕ используется программой — её можно удалить.\n"
            f"(переименовать не удалось: {e})", encoding="utf-8")
        log.append(f"локальная папка занята — оставлена с маркером {_MOVED_MARKER}")
    try:
        host = socket.gethostname()
        (shared / f"перенос-{host}-{stamp}.txt").write_text(
            "\n".join(log), encoding="utf-8")
    except OSError:
        pass
    print("База ЭКО.DOC теперь в OneDrive (" + str(shared) + "):\n  " +
          "\n  ".join(log))
    return log


def _ui_path() -> Path:
    """Файл локальных настроек машины (папка результатов, режим хранения).

    Путь вычисляется КАЖДЫЙ раз и уважает ECODOC_HOME — иначе тесты писали бы
    в настоящий конфиг пользователя (уже случалось: тест переключил режим
    хранения базы на живой машине).
    """
    from ecodoc.ai.config import config_dir
    return config_dir() / "ui.json"


def _ui_config() -> dict:
    try:
        return json.loads(_ui_path().read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}


def set_results_root(path: str) -> Path:
    _ui_path().parent.mkdir(parents=True, exist_ok=True)
    cfg = _ui_config()
    cfg["results_dir"] = str(path)
    write_text_atomic(_ui_path(), json.dumps(cfg, ensure_ascii=False, indent=2))
    return Path(path)


def results_root() -> Path:
    """Куда сохранять ГОТОВЫЕ документы (не в базу!).

    База (OneDrive) хранит только данные: context.json, org.json, отчёты
    приёма. Сгенерированные формы — расходный материал, их всегда можно
    пересоздать; кладём в локальную папку результатов (по умолчанию
    Загрузки/ЭКО.DOC, меняется в Сервисе или env ECODOC_RESULTS)."""
    env = os.environ.get("ECODOC_RESULTS")
    if env:
        return Path(env)
    cfg = _ui_config().get("results_dir")
    if cfg:
        return Path(cfg)
    return Path.home() / "Downloads" / "ЭКО.DOC"


def results_dir(org: str, site: str) -> Path:
    d = results_root() / slug(org) / slug(site)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _kept_sources(att: Path) -> set:
    """Имена исходников, которые приём оставил намеренно: строка реестра
    intake.json с kept (lab — протоколы лаборатории для комплекта паспорта,
    ПЛ-43; ocr_retry — скан для повтора FineReader'а) или ocr_retry. Реестра
    нет / не читается — пусто."""
    try:
        reg = json.loads((att / "intake.json").read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return set()
    out = set()
    for r in reg if isinstance(reg, list) else []:
        if isinstance(r, dict) and r.get("file") and (r.get("kept") or r.get("ocr_retry")):
            out.add(str(r["file"]))
            out.add(Path(str(r["file"])).name)
    return out


def cleanup_base(days: int = 7) -> dict:
    """Освободить место в базе: удалить готовые документы (out) и исходники
    в attachments старше `days` дней (свежие могут ждать анализа).
    Отчёты приёма (приём_*) и context/org.json не трогаются; записи реестра
    удалённых файлов чистятся, чтобы повторная загрузка работала.

    Х-133: исходник, который приём оставил намеренно (строка реестра с kept
    — «lab»: пакет лаборатории для комплекта паспорта, ПЛ-43; ocr_retry), не
    удаляется при любом возрасте: copy2 сохраняет время изменения исходника,
    и такой пакет удалялся при первой же чистке. В итоге — kept_lab (сколько
    оставлено) и note «оставлено N файлов лаборатории для комплектов»."""
    import shutil
    import time as _t

    freed = files = kept_n = 0
    cutoff = _t.time() - days * 86400
    rt = root()
    if not rt.exists():
        return {"freed": 0, "files": 0, "kept_lab": 0, "note": ""}

    def _size(p: Path) -> int:
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())

    for org_d in rt.iterdir():
        if not org_d.is_dir() or not (org_d / "org.json").exists():
            continue
        for site_d in org_d.iterdir():
            if not site_d.is_dir():
                continue
            out = site_d / "out"
            if out.is_dir():
                freed += _size(out)
                files += sum(1 for f in out.rglob("*") if f.is_file())
                shutil.rmtree(out, ignore_errors=True)
            att = site_d / "attachments"
            if not att.is_dir():
                continue
            removed = set()
            kept = _kept_sources(att)
            for f in att.rglob("*"):
                if (not f.is_file() or f.name.startswith("приём_")
                        or f.name == "intake.json"):
                    continue
                if f.name in kept or str(f.relative_to(att)) in kept:
                    kept_n += 1               # оставлен приёмом для комплекта (Х-133)
                    continue
                try:
                    if f.stat().st_mtime < cutoff:
                        freed += f.stat().st_size
                        rel = str(f.relative_to(att))
                        f.unlink()
                        files += 1
                        removed.add(rel)
                        removed.add(f.name)
                except OSError:
                    pass
            # реестр: убрать записи удалённых файлов (иначе sha1-дедуп
            # молча пропустит повторную загрузку того же документа)
            reg_p = att / "intake.json"
            if removed and reg_p.exists():
                try:
                    reg = json.loads(reg_p.read_text(encoding="utf-8-sig"))
                    keep = [r for r in reg if r.get("file") not in removed]
                    write_text_atomic(reg_p, json.dumps(keep, ensure_ascii=False, indent=1))
                except (OSError, json.JSONDecodeError):
                    pass
    # .корзину не трогаем: туда складываются удалённые площадки и организации,
    # и интерфейс обещает, что оттуда их можно вернуть. Чистка места не должна
    # уничтожать единственную резервную копию — для корзины есть своя команда.
    trash = rt / ".корзина"
    trash_mb = round(_size(trash) / (1024 * 1024), 1) if trash.is_dir() else 0
    note = f"оставлено {kept_n} файлов лаборатории для комплектов" if kept_n else ""
    return {"freed": freed, "files": files, "trash_mb": trash_mb, "kept_lab": kept_n,
            "note": note}


def empty_trash(days: int = 0) -> dict:
    """Очистить корзину (по умолчанию — всю; days>0 — только старше N дней).

    Отдельная команда: пользователь должен решать это осознанно."""
    import time
    rt = root()
    trash = rt / ".корзина"
    if not trash.is_dir():
        return {"freed": 0, "items": 0}
    freed = items = 0
    edge = time.time() - days * 86400
    for item in list(trash.iterdir()):
        try:
            if days and item.stat().st_mtime > edge:
                continue
            size = _size(item) if item.is_dir() else item.stat().st_size
            shutil.rmtree(item, ignore_errors=True) if item.is_dir() else item.unlink()
            freed += size
            items += 1
        except OSError:
            continue
    return {"freed": freed, "items": items}


def slug(name: str) -> str:
    """Имя организации/площадки → имя каталога на диске (публичный API).

    Длину каталога ограничиваем (~64 симв.): площадки называются полным
    адресом, а длинные пути ломают Word/Excel и упираются в лимит Windows.
    Полный адрес хранится в context.json (extra.site_address).

    Если имя пришлось обрезать, в конец добавляется короткий отпечаток полного
    имени: у соседних участков адреса совпадают первые 64 символа, и без
    отпечатка две РАЗНЫЕ площадки получали одну папку — данные первой молча
    затирались данными второй.
    """
    s = re.sub(r"[\\/:*?\"<>|]+", "", name).strip()
    s = re.sub(r"\s+", "_", s).strip(". ")  # «..» и трейлинг-точки — не имя
    if len(s) > 64:
        import hashlib
        tail = hashlib.sha1(s.encode("utf-8")).hexdigest()[:6]
        s = s[:57].rstrip("_. ") + "~" + tail
    return s or "org"


_slug = slug  # обратная совместимость


def org_dir(org: str) -> Path:
    return root() / _slug(org)


def site_dir(org: str, site: str) -> Path:
    return org_dir(org) / _slug(site)


def site_dir_of(ctx: ReportContext, site_dir=None) -> Path | None:
    """Папка площадки по самой базе: явный аргумент → extra.site_dir (если
    есть на диске) → по имени площадки (extra.site_name) и ИНН организации в
    дереве рабочего пространства (org.json с тем же ИНН; без ИНН — первая
    площадка с таким именем). None — не найти: снимок базы вне пространства,
    имя площадки не записано. Общая точка для генераторов и стража реквизитов
    (development/waste_inventory._site_dir_of, core/org_guard — волна B, К1:
    GUI зовёт генераторы с одним ctx, тексты площадки надо находить по нему)."""
    if site_dir:
        return Path(site_dir)
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    if extra.get("site_dir") and Path(str(extra["site_dir"])).is_dir():
        return Path(str(extra["site_dir"]))
    site = str(extra.get("site_name") or "").strip()
    if not site:
        return None
    try:
        site_slug = slug(site)
        inn = str(ctx.organization.inn or "").strip()
        for org_folder, sites in list_tree().items():
            if site_slug not in sites:
                continue
            d = root() / org_folder / site_slug
            if inn:
                try:
                    org_inn = str(json.loads((root() / org_folder / "org.json")
                                             .read_text(encoding="utf-8-sig")).get("inn") or "")
                except (OSError, ValueError):
                    org_inn = ""
                if org_inn and org_inn != inn:
                    continue
            return d
    except Exception:
        return None
    return None


def add_org(name: str, **requisites) -> Path:
    d = org_dir(name)
    d.mkdir(parents=True, exist_ok=True)
    org = Organization(name=name, **{k: v for k, v in requisites.items()
                                     if k in Organization.__dataclass_fields__})
    path = d / "org.json"
    if path.exists():
        raise FileExistsError(f"Организация уже существует: {path}")
    write_text_atomic(path, json.dumps(asdict(org), ensure_ascii=False, indent=2))
    return path


def read_org(org: str) -> Organization:
    """Единственный источник общей карточки для окна и расчётов."""
    data = json.loads((org_dir(org) / "org.json").read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not data.keys() & Organization.__dataclass_fields__.keys():
        raise ValueError("Карточка организации повреждена. Проверьте копии реквизитов.")
    return Organization(**{k: v for k, v in data.items() if k in Organization.__dataclass_fields__})


def add_site(org: str, site: str, address: str = "") -> Path:
    with site_lock.update(org, site):
        return _create_site(org, site, address)


def _create_site(org: str, site: str, address: str) -> Path:
    """Создать площадку. site — название, address — полный адрес площадки."""
    if not (org_dir(org) / "org.json").exists():
        raise FileNotFoundError(f"Сначала создайте организацию: ecodoc org add \"{org}\"")
    d = site_dir(org, site)
    (d / "attachments").mkdir(parents=True, exist_ok=True)
    (d / "out").mkdir(exist_ok=True)
    ctx_path = d / "context.json"
    if not ctx_path.exists():
        ctx = ReportContext(organization=read_org(org))
        ctx.extra["site_name"] = site
        ctx.extra["site_address"] = address
        serialize.to_json(ctx, ctx_path)
    else:
        ctx = serialize.from_json(ctx_path)
        previous = ctx.extra.get("site_name") or d.name
        old_address = ctx.extra.get("site_address")
        if (previous != site or (address and old_address and old_address != address)):
            raise FileExistsError(
                f"Папка уже занята площадкой «{previous}» ({old_address or 'адрес не указан'}). "
                "Уточните название новой площадки. Данные не объединены.")
        if address and not old_address:
            ctx.extra["site_address"] = address
            serialize.to_json(ctx, ctx_path)
    return ctx_path


class BrokenBaseError(ValueError):
    """База площадки (context.json) не читается: повреждена, пуста или не
    скачана из OneDrive (волна ЗП-1, зона S1, P9-20). Текст — для
    пользователя, без «JSONDecodeError»: путь файла, причина, последняя
    дежурная копия и как её восстановить (Сервис → «Восстановить базу
    площадки» или ecodoc site restore). Копий нет — где ещё искать прежнюю
    версию (.корзина базы, журнал версий OneDrive).

    Атрибуты: org, site, path, reason, backups ([{date, size}], свежие
    первыми — base_backup.list_backups), kind («broken» | «offline»).
    Наследник ValueError — как прежний json.JSONDecodeError."""

    def __init__(self, org: str, site: str, path, reason: str, backups=None,
                 kind: str = "broken"):
        self.org, self.site, self.path = str(org or ""), str(site or ""), str(path)
        self.reason, self.kind = str(reason or ""), str(kind or "broken")
        self.backups = [{"date": b.get("date", ""), "size": b.get("size", 0)}
                        for b in (backups or []) if isinstance(b, dict)]
        super().__init__(self._text())

    def _text(self) -> str:
        from ecodoc.core.base_backup import human_size, ru_date
        head = f"База площадки «{self.site}» не читается: файл {self.path} "
        if self.kind == "offline":
            return (head + f"не скачан из OneDrive — подключите интернет и откройте "
                    f"площадку снова ({self.reason}).")
        text = head + f"повреждён ({self.reason})."
        if self.backups:
            last = self.backups[0]
            return (text + f" Последняя копия — от {ru_date(last['date'])} "
                    f"({human_size(int(last.get('size') or 0))}). Восстановите её: Сервис → "
                    f"«Восстановить базу площадки» или команда ecodoc site restore "
                    f"\"{self.org}\" \"{self.site}\".")
        trash = root() / ".корзина"
        return (text + f" Копий базы нет — прежнюю версию можно поискать в корзине базы "
                f"({trash}) и в истории версий OneDrive (правый щелчок по файлу "
                f"context.json → «Журнал версий»).")


def _backups_brief(org: str, site: str) -> list[dict]:
    try:
        from ecodoc.core import base_backup
        return base_backup.list_backups(org, site)
    except Exception:
        return []


def _json_reason(text: str, e: json.JSONDecodeError) -> str:
    """Почему JSON не разобран — словами: обрыв (дальше ошибки строк нет) или
    ошибка в середине файла."""
    tail = text[e.pos:].rstrip(" \t\r\n\x00")
    if "\n" not in tail:
        return f"обрыв на строке {e.lineno}"
    return f"ошибка разбора на строке {e.lineno}, позиция {e.colno}"


def read_context_data(org: str, site: str) -> dict:
    """Разобранный context.json площадки (словарь) — единый путь проверки
    для load_context и окна (api_context_get). Нет файла — FileNotFoundError;
    не читается — BrokenBaseError с понятным текстом."""
    ctx_path = site_dir(org, site) / "context.json"
    if not ctx_path.exists():
        raise FileNotFoundError(f"Нет площадки: {ctx_path}. "
                                f"Создайте: ecodoc site add \"{org}\" \"{site}\"")

    def broken(reason: str, kind: str = "broken") -> BrokenBaseError:
        return BrokenBaseError(org, site, ctx_path, reason, _backups_brief(org, site), kind)

    try:
        raw = ctx_path.read_bytes()
    except FileNotFoundError:
        raise
    except OSError as e:
        # «файл по требованию» OneDrive без сети: чтение отказывает
        raise broken(str(getattr(e, "strerror", "") or e), kind="offline") from e
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        if e.end < len(raw) or e.reason != "unexpected end of data":
            raise broken(f"не текст в кодировке UTF-8, байт {e.start}") from e
        # файл оборван посреди многобайтного символа (обрыв синхронизации,
        # нехватка места) — это обрыв файла, а не другая кодировка
        text = raw[:e.start].decode("utf-8-sig")
    if not text.strip(" \t\r\n\x00"):
        raise broken("пустой файл" if not text.strip(" \t\r\n")
                     else "пустой файл — одни нулевые байты")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise broken(_json_reason(text, e)) from e
    if not isinstance(data, dict):
        raise broken(f"структура данных не распознана: вместо записи площадки — "
                     f"{type(data).__name__}")
    return data


def load_context(org: str, site: str) -> ReportContext:
    """Контекст площадки; организация всегда берётся из org.json.
    Повреждённая или пустая база — BrokenBaseError (P9-20)."""
    ctx_path = site_dir(org, site) / "context.json"
    data = read_context_data(org, site)
    try:
        ctx = serialize.from_dict(data)
    except (TypeError, KeyError, ValueError, AttributeError, ArithmeticError) as e:
        raise BrokenBaseError(org, site, ctx_path,
                              f"структура данных не распознана: {str(e)[:120]}",
                              _backups_brief(org, site)) from e
    org_json = org_dir(org) / "org.json"
    if org_json.exists():
        try:
            ctx.organization = read_org(org)
            ctx._org_on_disk = copy.deepcopy(ctx.organization)
        except (OSError, ValueError, TypeError) as e:
            # битый org.json не должен закрывать доступ ко ВСЕМ площадкам:
            # реквизиты продублированы в context.json, работаем по ним
            broken = org_json.with_suffix(".json.битый")
            try:
                if not broken.exists():
                    write_bytes_atomic(broken, org_json.read_bytes())
            except OSError:
                pass
            ctx.extra.setdefault("_warnings", []).append(
                f"Файл реквизитов организации повреждён или недоступен ({e}). "
                f"Показаны данные площадки. До сохранения восстановите общую карточку.")
    _complete_objects(ctx)
    try:
        # заглушки и мусор в реквизитах (телефон = ИНН, «не указано», КАПС
        # наименования) не должны доживать до документов (ревью Opus, мелочь 11)
        from ecodoc.core.sanitize_records import clean_org_placeholders
        removed = clean_org_placeholders(ctx.organization)
        if removed:
            ctx.extra.setdefault("_org_cleaned", []).extend(
                f"{r['field']}: «{r['value']}» — {r['reason']}" for r in removed)
    except Exception:
        pass
    try:
        # ПЛ-46 (зона B9, ревью ЗП-1): ОКТМО организации — в org.json, общий для
        # площадок; пометка «подобран по юридическому адресу, подтвердите» —
        # тоже общая (файл в папке организации): подтянуть её в эту площадку
        from ecodoc.intake.intake import sync_org_oktmo_mark
        sync_org_oktmo_mark(ctx, site_dir(org, site))
    except Exception:
        pass
    # Снимок живёт только в памяти, не попадает в dataclasses.asdict.
    ctx._loaded_org = copy.deepcopy(ctx.organization)
    return ctx


def _complete_objects(ctx: ReportContext) -> None:
    """Адрес площадки → в объект без адреса (единое место для ВСЕХ генераторов:
    часть документов печатала «[требуется: адрес]», хотя `extra.site_address`
    был задан, а декларация подставляла юридический адрес организации —
    сквозная приёмочная проверка, 19.09.2026). Юридический адрес организации адресом
    объекта не становится никогда.

    Подставленный адрес — ПРЕДВАРИТЕЛЬНЫЙ (ревизия плана 28.10.2026, К3):
    на объекте А объект был заведён кодом из jpg, адрес площадки
    «…Заводская набережная (строительная площадка)» лёг в objects[0],
    и детерминированный адрес из РНС (п. 3.3.x, с муниципальным округом) его
    уже не заменял — ОКТМО подбирался «по документу площадки» (0.9) вместо
    «адрес РНС» (1.0). Происхождение записывается в provenance
    (object_field_origin → by «site»), парсеры РНС/выписки такой адрес
    заменяют с записью в отчёт приёма.

    Здесь же (та же загрузка площадки) подпись происхождения кода ОКТМО
    приводится к нынешнему адресу объекта: код, подобранный автоматически по
    адресу РНС, после замены адреса выпиской НВОС в поздней партии
    подтверждается заново по адресу выписки (permit_extract.sync_oktmo_source;
    ЗА-9, закрытие волны A). Подтверждённый/ручной код не трогается."""
    _sync_oktmo_source(ctx)
    try:
        from ecodoc.core.waste_refdata import _looks_like_address
    except Exception:
        return
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    site = str(extra.get("site_address") or "").strip()
    if not site or not _looks_like_address(site):
        return
    for o in ctx.objects:
        if not (o.address or "").strip():
            o.address = site
            note_object_field(ctx, o, "address", "site", src="extra.site_address",
                              note=PRELIMINARY_ADDRESS_SOURCE)


def _sync_oktmo_source(ctx: ReportContext) -> None:
    """Подпись источника ОКТМО по нынешнему адресу объекта (см. _complete_objects);
    любой сбой подбора загрузку площадки не рушит."""
    try:
        from ecodoc.parsers.permit_extract import sync_oktmo_source
        sync_oktmo_source(ctx)
    except Exception:
        pass


# ── происхождение полей объекта (К3, ревизия плана 28.10.2026) ────────────
# provenance["object_fields"] = {код объекта ("" — объект без кода НВОС):
#   {поле: {"by": site|ai|text|user, "src": имя файла/вкладки, "note": …}}}
# «site» — адрес площадки, подставленный _complete_objects (предварительно,
# до РНС/выписки); «ai» — ИИ-пересказ документа; «text» — детерминированный
# парсер (РНС п. 3.3.x, выписка НВОС); «user» — введено вручную во вкладке
# ОБЪЕКТ (ставит GUI; детерминированный парсер такое поле не перезаписывает —
# расхождение показывается как конфликт). Замки текстовых полей
# (analyzer.text_field_lock) — отдельный механизм «парсер главнее ИИ».
PRELIMINARY_ADDRESS_SOURCE = "площадка (предварительно)"
OBJECT_FIELDS_KEY = "object_fields"


def _object_key(obj) -> str:
    return str(getattr(obj, "code", "") or "").strip() if obj is not None else ""


def _object_fields(ctx, create: bool = False) -> dict | None:
    prov = getattr(ctx, "provenance", None)
    if not isinstance(prov, dict):
        if not create:
            return None
        try:
            ctx.provenance = prov = {}
        except Exception:
            return None
    fields = prov.get(OBJECT_FIELDS_KEY)
    if not isinstance(fields, dict):
        if not create:
            return None
        fields = {}
        prov[OBJECT_FIELDS_KEY] = fields
    return fields


def object_field_origin(ctx, obj, attr: str) -> dict:
    """Откуда значение поля объекта: {"by": …, "src": …, "value": …[, "note": …]};
    {} — происхождение не записано (базы до 28.10.2026, ручные правки без
    пометки GUI) либо записано для ДРУГОГО значения.

    Запись привязана к значению поля (rec["value"]): пользователь поправил
    адрес во вкладке ОБЪЕКТ, пометки «user» GUI не поставил, а запись
    «site»/«ai» осталась — по ней РНС молча перезаписывал ручной адрес
    (ревью A2 28.10.2026, замечание 1). Значение разошлось — записи нет.
    Запись первой редакции (без value): «user»/«text» остаётся (документ
    такое поле и так не перезаписывает), «site» — пока адрес равен адресу
    площадки, «ai» — не проверить, как без записи.
    Запись объекта без кода читается и у объекта с кодом, если объектов без
    кода больше нет (код пришёл вне analyzer._merge_objects) — тоже только
    при совпадении значения: сиротская запись '' чужому объекту не достаётся.
    Адрес, дословно равный extra.site_address, — предварительный и без
    записи (by «site»)."""
    rec: dict = {}
    cur = str(getattr(obj, attr, "") or "").strip()
    fields = _object_fields(ctx)
    if fields:
        key = _object_key(obj)
        per = fields.get(key)
        if not isinstance(per, dict) and key and isinstance(fields.get(""), dict) \
                and not any(not _object_key(o) for o in (getattr(ctx, "objects", None) or [])):
            per = fields.get("")
        if isinstance(per, dict) and isinstance(per.get(attr), dict) and per[attr].get("by"):
            rec = dict(per[attr])
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    site = str(extra.get("site_address") or "").strip() if attr == "address" else ""
    if rec:
        if "value" in rec:
            if str(rec.get("value") or "").strip() == cur:
                return rec
        elif rec.get("by") in ("user", "text") or (rec.get("by") == "site" and site and cur == site):
            return rec
        rec = {}
    if attr == "address" and site and cur and cur == site:
        return {"by": "site", "src": "extra.site_address", "note": PRELIMINARY_ADDRESS_SOURCE}
    return {}


def note_object_field(ctx, obj, attr: str, by: str, src: str = "", note: str = "") -> None:
    """Записать происхождение поля объекта (см. object_field_origin). Запись
    привязывается к ТЕКУЩЕМУ значению поля — вызывать после присвоения."""
    fields = _object_fields(ctx, create=True)
    if fields is None:
        return
    key = _object_key(obj)
    per = fields.get(key)
    if not isinstance(per, dict):
        per = {}
        fields[key] = per
    rec = {"by": str(by or ""), "src": str(src or ""),
           "value": str(getattr(obj, attr, "") or "").strip()}
    if note:
        rec["note"] = str(note)
    per[attr] = rec


def rekey_object_fields(ctx, old_key: str, new_key: str) -> None:
    """Объект без кода получил код — записи происхождения переезжают на новый
    ключ (как замки текстовых полей; существующие записи не перетираются)."""
    fields = _object_fields(ctx)
    if not fields or old_key == new_key or not isinstance(fields.get(old_key), dict):
        return
    moved = fields.pop(old_key)
    dst = fields.get(new_key)
    if not isinstance(dst, dict):
        fields[new_key] = moved
        return
    for attr, rec in moved.items():
        dst.setdefault(attr, rec)


# поля объекта, которые пользователь правит во вкладке ОБЪЕКТ (GUI шлёт
# context.json целиком — изменённое поле узнаётся сравнением с базой на диске)
OBJECT_USER_FIELDS = ("name", "address", "category", "cadastral", "permit_number",
                      "permit_date", "permit_valid_until", "developer", "oks_name")


def note_user_object_edits(prev, ctx, src: str = "вкладка ОБЪЕКТ") -> list[str]:
    """Поля объектов, изменённые вручную (ctx против prev — базы на диске до
    сохранения), получают запись о происхождении «user»: РНС/выписка такое
    поле не перезаписывают, расхождение идёт в отчёт приёма (К3; ревью A2
    28.10.2026, замечание 1 — пометку «user» никто не ставил). Очищенное поле
    запись теряет. Заглушка адреса площадки, которую подставляет load_context,
    ручным вводом не считается. prev None (площадки на диске ещё нет) — все
    заполненные поля объектов считаются введёнными вручную. Объекты
    сопоставляются по коду, остальные — по месту в списке (код поправлен
    вручную — записи переезжают на новый код). Возвращает список «код.поле»."""
    noted: list[str] = []
    objs = [o for o in (getattr(ctx, "objects", None) or []) if o is not None]
    prev_objs: list = []
    if prev is not None:
        try:
            _complete_objects(prev)
        except Exception:
            pass
        prev_objs = [o for o in (getattr(prev, "objects", None) or []) if o is not None]
    pairs: list[list] = []
    used: set[int] = set()
    for o in objs:                                   # сначала по коду
        key = _object_key(o)
        j = next((i for i, po in enumerate(prev_objs)
                  if i not in used and key and _object_key(po) == key), None)
        if j is not None:
            used.add(j)
        pairs.append([o, j])
    for idx, pair in enumerate(pairs):               # остальные — по месту в списке
        if pair[1] is None and idx < len(prev_objs) and idx not in used:
            pair[1] = idx
            used.add(idx)
    for o, j in pairs:
        po = prev_objs[j] if j is not None else None
        if po is not None and _object_key(po) != _object_key(o):
            rekey_object_fields(ctx, _object_key(po), _object_key(o))
        for attr in OBJECT_USER_FIELDS:
            if not hasattr(o, attr):
                continue
            new = str(getattr(o, attr, "") or "").strip()
            old = str(getattr(po, attr, "") or "").strip() if po is not None else ""
            if new == old:
                continue
            if not new:
                fields = _object_fields(ctx)
                per = fields.get(_object_key(o)) if fields else None
                if isinstance(per, dict):
                    per.pop(attr, None)
                continue
            note_object_field(ctx, o, attr, "user", src=src)
            noted.append(f"{_object_key(o) or '(без кода)'}.{attr}")
    return noted


def is_preliminary_address(ctx, obj) -> bool:
    """Адрес объекта — подстановка адреса площадки (до РНС/выписки)."""
    return object_field_origin(ctx, obj, "address").get("by") == "site"


def same_object_value(attr: str, a, b) -> bool:
    """Одно и то же значение поля объекта в разном написании: регистр, ё,
    пробелы, кавычки и знаки препинания не считаются («Заводская наб.,
    уч. 1» ≡ «заводская наб уч 1»); категория — по римской цифре
    («III категория» ≡ «III» ≡ «3»)."""
    def _key(s: str) -> str:
        s = str(s or "").lower().replace("ё", "е")
        return re.sub(r"[^a-zа-я0-9]+", " ", s).strip()

    if attr == "category":
        def _cat(s: str) -> str:
            s = str(s or "").upper().replace("І", "I")
            m = re.search(r"\b(IV|III|II|I)\b", s)
            if m:
                return m.group(1)
            m = re.search(r"\b([1-4])\b", s)
            return {"1": "I", "2": "II", "3": "III", "4": "IV"}[m.group(1)] if m else _key(s)
        return _cat(a) == _cat(b)
    return _key(a) == _key(b)


# ── сведения сверки реквизитов при сохранении карточки (ПЛ-223, Х-87) ────────
# Страж реквизитов (core/org_guard, ЗБ-56) сверяет поле карточки с текстом
# документа-источника (provenance), а без текстов (снимок базы вне рабочего
# пространства, утраченный кэш) — со сведениями сверки extra['org_evidence'],
# которые писал только приём. Значение, введённое пользователем во вкладке
# ОРГАНИЗАЦИЯ или принятое им из «Найденных данных», оставалось «не сверено»:
# provenance по-прежнему называл прежний документ. record_org_evidence
# записывает такое значение с источником «введено пользователем, ДД.ММ.ГГГГ»
# (provenance by=user + запись сверки того же значения и источника) — страж
# находит сверку и «не сверено» не ставит. Принятое из документа молча не
# заменяется: значение расходится с записью сверки документа (не признанной
# чужой), с карточкой реквизитов или с заявителем по выписке НВОС — запись
# сверки документа остаётся, к ней добавляется «расходится с …» (user_conflict),
# provenance не меняется — страж по-прежнему не считает поле сверенным.
# Смена ИНН (замечание ревью ПЛ-223): ИНН сверяется с карточкой реквизитов
# прежних сведений и с выпиской НВОС; отклонённая смена (или стёртый ИНН)
# сведения документов не трогает — к ним добавляются только записи
# пользователя, и при возврате ИНН КПП / ОГРН снова сверены. Принятая смена
# (документы прежнему ИНН не противоречат) откладывает прежние сведения под
# их ИНН (ev['prev'], до EVIDENCE_PREV_KEEP) — возврат ИНН их восстанавливает.
USER_SOURCE = "введено пользователем"


def user_source(how: str = "", when=None) -> str:
    """«введено пользователем (вкладка ОРГАНИЗАЦИЯ), 14.11.2026»."""
    from datetime import date as _date
    d = when if when is not None else _date.today()
    stamp = d.strftime("%d.%m.%Y") if hasattr(d, "strftime") else str(d)
    return f"{USER_SOURCE}{f' ({how})' if how else ''}, {stamp}"


def _is_user_src(src) -> bool:
    return str(src or "").strip().lower().startswith(USER_SOURCE)


def _digits(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


# Х-249 (волна ЗП-4, зона WS): документ сведений сверки подтвердил значение,
# которое пользователь ввёл или выбрал. Было: ветки «документ подтверждает» и
# «ИНН по карточке» record_org_evidence заменяли запись выбора пользователя
# ({src, …, by «user-accepted» | «user», value} — Х-211, crosscheck.decide /
# manual) строкой файла; путь частый — окно после КАЖДОГО «Взять» по реквизиту
# (gui/server) зовёт record_org_evidence(ctx, [поле]). Выбор пользователя из
# договора, подтверждённый другим документом сверки, становился обычным
# провенансом документа, и следующий приём карточки реквизитов с иным
# значением заменял его («обновлено по карточке», extractor._put_value →
# _card_replaces), а не давал кандидата и сомнение (Х-103 / Х-212).
# Одно правило с Х-277 (extractor._confirm_user_provenance) и Х-226
# (extractor._set): источником поля становится подтверждающий документ, но
# запись остаётся пользовательской — {**прежняя запись, "src": документ,
# "confirmed_by": документ} (by и value пользователя сохраняются; страж
# реквизитов сверяет значение с документом — «сверено»; extractor._user_how:
# «…, подтверждено документом <src>»). Прежний провенанс-строка «введено
# пользователем …» / «введено вручную» (старые базы) → {"src": документ,
# "by": "user", "entered": прежняя строка, "value", "confirmed_by"}. Цитата и
# лист прежнего источника к документу не относятся: "quote" снимается,
# "page" — 0 (лист в сведениях сверки не записан). Провенанс не
# пользовательский — как раньше, строка файла (решает вызывающий).
# Волна ЗП-5, зона RQ (OBJ-4 / SEAM-1): правило — одна функция
# org_guard.confirm_user_provenance (и одно сравнение org_guard.same_org_value)
# для сведений сверки и для приёма; _confirm_user_provenance ниже — обёртка.
_USER_PROV_BY = ("user", "user-accepted")
_USER_PROV_PREFIXES = (USER_SOURCE, "введено вручную")


def _entered_src(src) -> bool:
    """Источник — ввод пользователя: «введено пользователем …» / «введено вручную»."""
    return str(src or "").strip().lower().replace("ё", "е").startswith(_USER_PROV_PREFIXES)


def _confirm_user_provenance(ctx: ReportContext, attr: str, doc: str, value: str) -> bool:
    """Х-249: документ doc сведений сверки подтвердил значение value поля
    карточки организации. Обёртка над одним правилом
    org_guard.confirm_user_provenance (волна ЗП-5, зона RQ, OBJ-4 / SEAM-1: та
    же функция и то же сравнение, что у приёма — parsers/extractor.
    _confirm_user_provenance); лист — 0 (в сведениях сверки не записан).
    → True — запись пользовательская (by и value сохраняются, src — doc);
    False — нет (провенанс документа, ИИ, пустой либо запись пользователя о
    ДРУГОМ значении поля — устарела): вызывающий пишет строку файла, как раньше."""
    from ecodoc.core import org_guard
    if not isinstance(getattr(ctx, "provenance", None), dict):
        return False
    return org_guard.confirm_user_provenance(ctx, attr, doc, value, page=0)


def _typed_confirmed(doc: str, src_text: str, value: str, when_iso: str) -> dict:
    """П4-10 (б): запись значения, которое пользователь только что ввёл сам и
    которое подтвердил документ сведений сверки, — как у подтверждённого ввода
    (org_guard.confirm_user_provenance): источник — документ, способ ввода — в
    "entered" (extractor._user_how: «введено пользователем, подтверждено
    документом …»)."""
    return {"src": doc, "by": "user", "confirmed_by": doc, "entered": src_text,
            "value": str(value or ""), "date": when_iso}


def record_org_evidence(ctx: ReportContext, fields, source: str = "", *, when=None,
                        typed=None) -> dict:
    """Сведения сверки для реквизитов, введённых или принятых пользователем.

    fields — имена полей карточки (значения уже в ctx.organization) или
    словарь {поле: значение} (значение записывается в карточку). source —
    как получено («вкладка ОРГАНИЗАЦИЯ», «Найденные данные: <файл>»), в
    источник попадает как «введено пользователем (<source>), <дата>».
    Возвращает {recorded, confirmed, conflicts [{field, value, doc, doc_value,
    note}], cleared, skipped, source}. Пустое поле — пользовательская запись
    снимается. ИНН, которого нет в карточке реквизитов организации (по
    прежним сведениям) или у заявителя по выписке НВОС, — «расходится», а не
    «введено пользователем»; сведения документов при этом не теряются. Карточку
    другой организации, принятую по ошибке, убирают исключением документа
    (intake.forget → org_guard.forget_evidence) — тогда смена ИНН принимается.
    Документ сведений сверки подтвердил значение, которое пользователь ввёл или
    выбрал, — источником поля становится документ, но запись остаётся
    пользовательской (by и value сохраняются; Х-249, _confirm_user_provenance).

    П4-10 (волна ЗП-5, зона RQ): typed — поля, значение которых пользователь
    только что ввёл сам (вкладка ОРГАНИЗАЦИЯ — note_user_org_edits); None —
    у словаря fields поля, значение которых этим вызовом изменилось, у списка
    имён — никакие («Взять» в найденных данных: запись выбора уже написал
    crosscheck.decide). Введённое значение, которое подтвердил документ
    сведений сверки, — запись пользователя {"src": документ, "by": "user",
    "confirmed_by": документ, "entered": «введено пользователем (…), дата»,
    "value", "date"}, а не строка файла (было: ввод не помечался, и следующий
    приём карточки мог заменить его как значение документа). Запись ввода без
    подтверждения — с "value" (о каком значении она: crosscheck._user_org_choice).
    Ничего не пишет на диск: базу сохраняет вызывающий (save_context)."""
    from ecodoc.core import org_guard
    org = ctx.organization
    typed_now: set[str] = set()
    if isinstance(fields, dict):
        for attr, value in fields.items():
            if attr in Organization.__dataclass_fields__:
                new = "" if value is None else str(value).strip()
                if typed is None and not org_guard.same_org_value(attr, getattr(org, attr, ""), new):
                    typed_now.add(attr)
                setattr(org, attr, new)
        names = list(fields)
    else:
        names = [str(f) for f in (fields or [])]
    if typed is not None:
        typed_now = {str(f) for f in typed}
    if not isinstance(getattr(ctx, "provenance", None), dict):
        ctx.provenance = {}
    if not isinstance(getattr(ctx, "extra", None), dict):
        ctx.extra = {}
    from datetime import date as _date
    prov = ctx.provenance
    src_text = user_source(source, when)
    day = when if when is not None else _date.today()
    when_iso = day.isoformat() if hasattr(day, "isoformat") else str(day)
    checked = set(org_guard._checked_attrs())
    known = set(org_guard._PROVENANCE_FIELDS)
    out = {"recorded": [], "confirmed": [], "conflicts": [], "cleared": [], "skipped": [],
           "source": src_text}

    inn = _digits(org.inn)
    cur = ctx.extra.get(org_guard.EVIDENCE_KEY)
    cur = cur if isinstance(cur, dict) else None
    cur_inn = _digits(cur.get("inn")) if cur is not None else ""
    try:
        extracts = org_guard.extract_requisites(ctx, {})
    except Exception:
        extracts = []
    # сведения, с которыми сверяется введённое: прежние сведения базы (под тем
    # ИНН, при котором их снял приём) и — при возврате к ИНН, сведения которого
    # отложены (ev['prev']), — они
    refs: list[dict] = [cur] if cur is not None else []

    def fields_of(ev_) -> dict:
        f = ev_.get("fields") if isinstance(ev_, dict) else None
        return f if isinstance(f, dict) else {}

    def our_cards(ref: dict, attr: str):
        """Карточки реквизитов сведений ref, относящиеся к организации, и их
        значения attr. Для ИНН — карточка, где есть ИНН, под которым сняты
        сведения (сведения без ИНН — карточка с единственным ИНН); для КПП /
        ОГРН — карточка без ИНН либо с ИНН сведений или нынешним ИНН."""
        ref_inn = _digits(ref.get("inn"))
        keys = {k for k in (ref_inn, inn) if k}
        for card in ref.get("cards") or []:
            if not isinstance(card, dict):
                continue
            card_inn = [_digits(v) for v in card.get("inn") or [] if _digits(v)]
            if attr == "inn":
                if not (ref_inn in card_inn if ref_inn else len(card_inn) == 1):
                    continue                 # карточка другой организации
                vals = card_inn
            else:
                if card_inn and keys and not keys & set(card_inn):
                    continue                 # карточка другой организации
                vals = [_digits(v) for v in card.get(attr) or [] if _digits(v)]
            if vals:
                yield card, vals

    def doc_conflicts(attr: str, value: str) -> list[dict]:
        found = []
        d = _digits(value)
        for ref in refs:
            rec = fields_of(ref).get(attr)
            if (isinstance(rec, dict) and rec.get("src") and not _is_user_src(rec.get("src"))
                    and not str(rec.get("foreign") or "").strip()
                    and not org_guard._same_value(attr, rec.get("value"), value)):
                found.append({"doc": str(rec["src"]), "doc_value": str(rec.get("value") or ""),
                              "note": f"расходится с документом «{rec['src']}»: там {rec.get('value')}"})
            if attr in ("inn", "kpp", "ogrn"):
                for card, vals in our_cards(ref, attr):
                    if d not in vals:
                        found.append({"doc": str(card.get("src") or ""), "doc_value": ", ".join(vals),
                                      "note": f"расходится с карточкой реквизитов «{card.get('src')}»: "
                                              f"там {', '.join(vals)}"})
        if attr in ("inn", "ogrn"):
            for ex in extracts:
                theirs = ex.get(attr) or ""
                if ex.get("source") and theirs and theirs != d:
                    who = f"выпиской НВОС № {ex.get('number') or '—'}" + (
                        f" ({ex['src']})" if ex.get("src") else "")
                    found.append({"doc": str(ex.get("src") or ""), "doc_value": theirs,
                                  "note": f"расходится с {who}: там {theirs}"})
        uniq, seen = [], set()
        for c in found:
            if c["note"] not in seen:
                seen.add(c["note"])
                uniq.append(c)
        return uniq

    # куда пишутся записи пользователя (ПЛ-223, замечание ревью): сведения базы
    # сняты при другом ИНН — значит ИНН карточки сменили. Документы (карточка
    # реквизитов, выписка НВОС) называют прежний ИНН либо ИНН стёрт — смена не
    # принята: сведения документов остаются как есть, записи пользователя — к
    # ним (страж прочтёт их, когда ИНН вернут). Документам смена не противоречит —
    # записи идут в сведения нового ИНН, а прежние откладываются под своим ИНН
    # (ev['prev']) и возвращаются при возврате ИНН; записи пользователя (не
    # зависят от ИНН) переносятся.
    if cur is None:
        ev = {"version": 1, "inn": inn, "fields": {}, "cards": []}
    elif cur_inn == inn or not inn or doc_conflicts("inn", inn):
        ev = cur
    else:
        stash = cur.get("prev") if isinstance(cur.get("prev"), dict) else {}
        back = stash.get(inn)
        if isinstance(back, dict):
            ev = copy.deepcopy(back)
            ev["inn"] = inn
            refs.append(ev)
        else:
            ev = {"version": 1, "inn": inn, "fields": {}, "cards": []}
        if not isinstance(ev.get("fields"), dict):
            ev["fields"] = {}
        for attr, rec in fields_of(cur).items():
            mine = ev["fields"].get(attr)
            if (isinstance(rec, dict) and _is_user_src(rec.get("src"))
                    and (not isinstance(mine, dict) or _is_user_src(mine.get("src")))):
                ev["fields"][attr] = dict(rec)
    ev_fields = ev.setdefault("fields", {})
    if not isinstance(ev_fields, dict):
        ev_fields = ev["fields"] = {}

    for attr in names:
        if attr not in known:
            out["skipped"].append(attr)
            continue
        value = str(getattr(org, attr, "") or "").strip()
        rec = ev_fields.get(attr) if isinstance(ev_fields.get(attr), dict) else None
        if not value:
            if _is_user_src(org_guard.provenance_src(ctx, attr)):
                prov.pop(attr, None)
            if rec is not None and _is_user_src(rec.get("src")):
                ev_fields.pop(attr, None)
            elif rec is not None:
                rec.pop("user_conflict", None)
            if isinstance(ev.get("user_conflicts"), dict):
                ev["user_conflicts"].pop(attr, None)
            out["cleared"].append(attr)
            continue
        if (rec is not None and not _is_user_src(rec.get("src"))
                and org_guard._same_value(attr, rec.get("value"), value)
                and not str(rec.get("foreign") or "").strip()):
            rec.pop("user_conflict", None)
            # документ подтверждает — запись документа остаётся; источник поля —
            # этот документ (страж сверяет значение и источник вместе). Х-249:
            # запись выбора / ввода пользователя остаётся пользовательской
            # (by и value сохраняются, src — документ), а не строкой файла
            doc = str(rec.get("src") or "")
            if not org_guard.TextSource._match(org_guard.provenance_src(ctx, attr), [doc]):
                if _confirm_user_provenance(ctx, attr, doc, value):
                    pass
                elif attr in typed_now:
                    # П4-10 (б): значение ввёл пользователь, документ его подтвердил
                    prov[attr] = _typed_confirmed(doc, src_text, value, when_iso)
                else:
                    prov[attr] = doc
            out["confirmed"].append(attr)
            continue
        if attr == "inn":
            # ИНН есть в карточке реквизитов организации — карточка подтверждает;
            # источник «введено пользователем» (прежняя правка) уступает карточке.
            # Х-249: запись пользователя (by user / user-accepted, «введено
            # вручную») остаётся пользовательской, источник — карточка
            card = next((c for ref in refs for c, vals in our_cards(ref, "inn")
                         if _digits(value) in vals), None)
            if card is not None:
                psrc = org_guard.provenance_src(ctx, "inn")
                csrc = str(card.get("src") or "")
                if org_guard.TextSource._match(psrc, [csrc]) and csrc:
                    pass                             # источник — уже эта карточка
                elif _confirm_user_provenance(ctx, "inn", csrc, value):
                    pass
                elif csrc and "inn" in typed_now:
                    # П4-10 (б): ИНН ввёл пользователь, карточка его подтвердила
                    prov["inn"] = _typed_confirmed(csrc, src_text, value, when_iso)
                elif not psrc or _is_user_src(psrc):
                    prov["inn"] = csrc
                if isinstance(ev.get("user_conflicts"), dict):
                    ev["user_conflicts"].pop("inn", None)
                out["confirmed"].append(attr)
                continue
        conflicts = doc_conflicts(attr, value)
        if conflicts:
            note = "; ".join(c["note"] for c in conflicts)
            target = rec if (rec is not None and not _is_user_src(rec.get("src"))) else None
            if target is not None:
                target["user_conflict"] = {"value": value, "src": src_text, "date": when_iso,
                                           "note": note}
            else:
                ev.setdefault("user_conflicts", {})[attr] = {"value": value, "src": src_text,
                                                             "date": when_iso, "note": note}
            for c in conflicts:
                out["conflicts"].append(dict(c, field=attr, value=value))
            continue
        # П4-10 (в): запись ввода — со значением (о каком значении она)
        prov[attr] = {"src": src_text, "by": "user", "date": when_iso, "value": value}
        if attr in checked:
            ev_fields[attr] = {"value": value, "src": src_text, "inns": [], "foreign": "",
                               "by": "user", "date": when_iso}
        if isinstance(ev.get("user_conflicts"), dict):
            ev["user_conflicts"].pop(attr, None)
        out["recorded"].append(attr)
    if isinstance(ev.get("user_conflicts"), dict) and not ev["user_conflicts"]:
        ev.pop("user_conflicts", None)
    if not (ev_fields or ev.get("cards") or ev.get("user_conflicts")):
        return out                       # записывать нечего — сведения базы как были
    if cur is not None and ev is not cur:
        # смена ИНН принята: прежние сведения — под своим ИНН, не выбрасываются
        stash = dict(cur.get("prev")) if isinstance(cur.get("prev"), dict) else {}
        stash.pop(inn, None)
        old = {k: v for k, v in cur.items() if k != "prev"}
        if fields_of(old) or old.get("cards") or old.get("user_conflicts"):
            stash.pop(cur_inn, None)
            stash[cur_inn] = old
        while len(stash) > EVIDENCE_PREV_KEEP:
            stash.pop(next(iter(stash)))
        ev.pop("prev", None)
        if stash:
            ev["prev"] = stash
    ctx.extra[org_guard.EVIDENCE_KEY] = ev
    return out


EVIDENCE_PREV_KEEP = 5      # сколько отложенных сведений прежних ИНН хранить


ORG_USER_FIELDS = ("name", "short_name", "inn", "kpp", "ogrn", "okpo", "okved",
                   "address", "director_name", "phone", "email")


def note_user_org_edits(prev, ctx: ReportContext, how: str = "вкладка ОРГАНИЗАЦИЯ",
                        when=None) -> dict:
    """Поля карточки организации, изменённые вручную (ctx против prev — карточки
    на диске до сохранения: Organization или ReportContext), — в сведения
    сверки (record_org_evidence). Для сохранения из окна (api_context_save,
    зона B17); приём сюда не зовётся — его значения из документов."""
    prev_org = getattr(prev, "organization", prev)
    changed = []
    for attr in ORG_USER_FIELDS:
        new = str(getattr(ctx.organization, attr, "") or "").strip()
        old = str(getattr(prev_org, attr, "") or "").strip() if prev_org is not None else ""
        if new != old:
            changed.append(attr)
    if not changed:
        return {"recorded": [], "confirmed": [], "conflicts": [], "cleared": [], "skipped": [],
                "source": user_source(how, when)}
    # изменённые поля пользователь ввёл сам (П4-10 б, волна ЗП-5): подтверждённое
    # документом значение остаётся помеченным как ввод пользователя
    return record_org_evidence(ctx, changed, how, when=when, typed=changed)


def save_org(org: str, organization: Organization) -> Path:
    """Сохранить реквизиты организации в org.json (канонический источник).

    Пишем атомарно (tmp + replace), как context.json: обрыв записи на этом
    файле оставлял битый JSON, а он закрывает доступ ко всем площадкам."""
    path = org_dir(org) / "org.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    # уникальное имя временного файла и замок пути (core/atomic, P9-24)
    write_text_atomic(path, json.dumps(asdict(organization), ensure_ascii=False, indent=2))
    return path


_ORPHANS_SWEPT: dict[str, str] = {}     # папка → дата последней уборки *.tmp


def _sweep_orphans(*folders: Path) -> None:
    """Осиротевшие временные файлы прошлых сбоев записи (*.tmp старше суток)
    в папке площадки и организации — раз в день на папку в процессе (P9-24:
    их никто не убирал). Свежие не трогаются: их может писать другой поток."""
    from datetime import date
    today = date.today().isoformat()
    for d in folders:
        key = os.path.normcase(str(d))
        if _ORPHANS_SWEPT.get(key) == today:
            continue
        _ORPHANS_SWEPT[key] = today
        try:
            clean_orphans(d)
        except Exception:
            pass


BACKUP_WARNING = "Дежурная копия базы площадки не сделана"


def _daily_backup(org: str, site: str, ctx: ReportContext) -> None:
    """Дежурная копия (core/base_backup.daily_backup). Сбой копирования не
    мешает сохранению — предупреждение в ctx.extra["_warnings"] (одно, без
    накопления); копия сделана или уже есть — прежнее предупреждение снимается."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else None
    try:
        from ecodoc.core import base_backup
        res = base_backup.daily_backup(org, site)
        if extra is not None and res.get("status") in ("made", "exists"):
            warns = extra.get("_warnings")
            if isinstance(warns, list):
                left = [w for w in warns if not str(w).startswith(BACKUP_WARNING)]
                if left != warns:
                    if left:
                        extra["_warnings"] = left
                    else:
                        extra.pop("_warnings", None)
    except Exception as e:                      # копия не должна мешать записи базы
        if extra is None:
            return
        old = extra.get("_warnings")
        warns = [w for w in (old if isinstance(old, list) else [])
                 if not str(w).startswith(BACKUP_WARNING)]
        warns.append(f"{BACKUP_WARNING} ({str(e)[:160]}) — база сохранена, копию программа "
                     f"повторит при следующем сохранении.")
        extra["_warnings"] = warns


def save_context(org: str, site: str, ctx: ReportContext) -> Path:
    # единственная точка записи базы: площадку держит приём другого потока или
    # процесса — отказ (SiteBusy), иначе приём затрёт эту запись или она —
    # результат приёма (P9-23); сам приём (поток-владелец) проходит
    site_lock.write_guard(org, site)
    with site_lock.update(org, "org.json"):
        return _write_context(org, site, ctx)


def _write_context(org: str, site: str, ctx: ReportContext) -> Path:
    current = read_org(org) if (org_dir(org) / "org.json").exists() else None
    original = getattr(ctx, "_loaded_org", None)
    if original is not None and current is not None:
        if ctx.organization == original:
            # Не записывать обратно ни устаревшие реквизиты, ни автоочистку при чтении.
            ctx.organization = current
        elif current != getattr(ctx, "_org_on_disk", original) and ctx.organization != current:
            raise ValueError("Реквизиты организации изменились во время работы. "
                             "Перечитайте карточку и сверьте изменения.")
    # дежурная копия базы на начало дня (P9-20): раз в день, до записи
    _daily_backup(org, site, ctx)
    # реквизиты организации канонично живут в org.json — если правились
    # (во вкладке «Данные»), пишем их туда, иначе правки терялись бы при
    # следующей загрузке (load_context перечитывает организацию из org.json).
    org_path = org_dir(org) / "org.json"
    prior = None
    if current is not None and ctx.organization != current:
        prior = org_path.read_bytes()
        save_org(org, ctx.organization)
    try:
        out = serialize.to_json(ctx, site_dir(org, site) / "context.json")
    except Exception as error:
        if prior is not None:
            try:
                # Не откатываем изменения, поступившие с другого компьютера.
                if read_org(org) != ctx.organization:
                    raise ValueError("Карточка снова изменена")
                write_bytes_atomic(org_path, prior)
            except Exception as rollback:
                raise OSError("Не удалось сохранить площадку и вернуть прежние реквизиты. "
                              f"Проверьте общую карточку и копии. {rollback}") from error
        raise
    ctx._loaded_org = copy.deepcopy(ctx.organization)
    ctx._org_on_disk = copy.deepcopy(ctx.organization)
    _sweep_orphans(site_dir(org, site), org_dir(org))
    return out


def _trash_dir() -> Path:
    d = root() / ".корзина"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _to_trash(src: Path, label: str) -> Path:
    """Переместить папку в корзину рабочего пространства (не удалять насовсем)."""
    import shutil
    from datetime import datetime

    if not src.exists():
        raise FileNotFoundError(src)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    dest = _trash_dir() / f"{stamp}__{label}"
    shutil.move(str(src), str(dest))
    return dest


def delete_site(org: str, site: str) -> Path:
    """Удалить площадку (перенос в корзину). Возвращает путь в корзине."""
    d = site_dir(org, site)
    if not d.exists():
        raise FileNotFoundError(f"Нет площадки: {org}/{site}")
    return _to_trash(d, f"{slug(org)}__{slug(site)}")


def delete_org(org: str) -> Path:
    """Удалить организацию со всеми площадками (перенос в корзину)."""
    d = org_dir(org)
    if not d.exists():
        raise FileNotFoundError(f"Нет организации: {org}")
    return _to_trash(d, slug(org))


def list_tree() -> dict[str, list[str]]:
    """{организация: [площадки]} по факту на диске."""
    out: dict[str, list[str]] = {}
    if not root().exists():
        return out
    for od in sorted(root().iterdir()):
        if not (od / "org.json").exists():
            continue
        sites = [sd.name for sd in sorted(od.iterdir())
                 if sd.is_dir() and (sd / "context.json").exists()]
        out[od.name] = sites
    return out


def resolve(args) -> ReportContext:
    """Единая точка для CLI: либо -i context.json, либо --org/--site."""
    if getattr(args, "input", None):
        return serialize.from_json(args.input)
    if getattr(args, "org", None) and getattr(args, "site", None):
        return load_context(args.org, args.site)
    raise SystemExit("Укажите -i context.json ИЛИ --org и --site (см. ecodoc org list)")


def out_dir(args, default: str = "out") -> Path:
    if getattr(args, "outdir", None) and args.outdir != default:
        return Path(args.outdir)
    if getattr(args, "org", None) and getattr(args, "site", None):
        # готовые документы — в папку результатов, НЕ в базу (OneDrive)
        return results_dir(args.org, args.site)
    return Path(getattr(args, "outdir", default) or default)
