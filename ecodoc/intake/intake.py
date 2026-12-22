"""Приём пакета входящих документов в площадку.

Сценарий `ecodoc intake <файлы> --org O --site S [--ai] [--form F]`:
  1) файлы копируются в attachments/ площадки (реестр intake.json);
  2) regex-парсер + (опционально) ИИ-анализ сливают значения в контекст;
  3) печатается отчёт: что принято и откуда взято, конфликты,
     чего не хватает и какие документы ещё нужны (по требуемым формам).
"""
from __future__ import annotations

from ecodoc.core.atomic import atomic_replace, write_text_atomic

import hashlib
import os
import re
import json
import shutil
import tempfile
import threading
from datetime import date
from pathlib import Path

from ecodoc.core import workspace

# сервер GUI многопоточный (ThreadingHTTPServer): реестр attachments и чистка
# исходников защищаются одним замком, чтобы параллельная партия не терялась
_ATT_LOCK = threading.Lock()

# защита от lost-update: пока идёт анализ площадки (минуты OCR/ИИ), сохранение
# «Данных» по ней блокируется — иначе приём в конце перезаписал бы правки
# пользователя контекстом, загруженным до начала анализа.
#
# ПЛ-42 (волна ЗП-1, зона B9; P9-23 шаг 1 п. 3): признак жил в множестве
# процесса — второй приём той же площадки входил без отказа, выход первого
# сбрасывал признак, пока второй ещё шёл, а приём из командной строки или
# второго окна был не виден вовсе. Теперь приём берёт замок площадки
# core/site_lock.intake_lock (словарь процесса + файл-замок ОС вне OneDrive):
# занято другим потоком или процессом — сразу SiteBusy «Идёт приём документов
# по площадке …» без ожидания, неудачная попытка чужой признак не сбрасывает;
# workspace.save_context чужого потока во время приёма — тоже SiteBusy. Имена
# is_busy и _busy_site сохранены (их подменяют тесты и зовёт окно).


def is_busy(org: str, site: str) -> bool:
    """Идёт ли сейчас приём/анализ по площадке — в этом процессе или в другом
    (второе окно, командная строка): core/site_lock.is_busy."""
    from ecodoc.core import site_lock
    return site_lock.is_busy(org, site)


class _busy_site:
    """Контекст «площадка занята приёмом»: замок площадки site_lock.intake_lock
    на всё время действия. Площадку уже держит другой поток или процесс —
    SiteBusy при входе (ничего не начато). Повторный вход того же потока
    (вложенный вызов) допускается. Вне рабочего пространства (org или site
    пусты) — без замка, как прежде."""

    def __init__(self, org: str, site: str, what: str = ""):
        self.org, self.site = (org, site) if org and site else ("", "")
        self.what = what
        self._cm = None

    def __enter__(self):
        if self.org:
            from ecodoc.core import site_lock
            cm = site_lock.intake_lock(self.org, self.site, self.what or site_lock.INTAKE)
            cm.__enter__()                  # занято — SiteBusy, замок не взят
            self._cm = cm
        return self

    def __exit__(self, *exc):
        cm, self._cm = self._cm, None
        if cm is not None:
            cm.__exit__(*exc)
        return False
from ecodoc.core.models import ReportContext
from ecodoc.intake import requirements
from ecodoc.parsers import extractor
from ecodoc.parsers.text_extract import extract


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_registry(att_dir: Path) -> tuple[list, dict, set]:
    """Прочитать реестр attachments один раз: (список, sha1→файл, имена)."""
    reg_path = att_dir / "intake.json"
    reg = []
    if reg_path.exists():
        try:
            reg = json.loads(reg_path.read_text(encoding="utf-8-sig"))
            if not isinstance(reg, list) or not all(
                    isinstance(r, dict) and isinstance(r.get("file"), str)
                    and isinstance(r.get("sha1", ""), str) for r in reg):
                raise ValueError("Нарушена структура реестра")
        except (ValueError, OSError) as exc:
            raise ValueError(f"Не удалось прочитать реестр вложений {reg_path}. "
                             "Проверьте синхронизацию или восстановите реестр из копии. "
                             "Существующие записи не изменены.") from exc
    by_sha = {row["sha1"]: row["file"] for row in reg if "sha1" in row}
    names = {row["file"].casefold() for row in reg}
    if att_dir.is_dir():
        names.update(p.name.casefold() for p in att_dir.iterdir())
    names.add("intake.json")
    return reg, by_sha, names


def _save_registry(att_dir: Path, reg: list) -> None:
    reg_path = att_dir / "intake.json"
    write_text_atomic(reg_path, json.dumps(reg, ensure_ascii=False))


def _mark_registry(att_dir: Path, updates: dict[str, dict]) -> None:
    """Дописать поля строкам реестра приёма (intake.json) по имени файла:
    {имя: {поле: значение | None}}; None — поле убрать. Строки других файлов
    не трогаются; реестра нет или менять нечего — ничего не пишется."""
    if not updates or not (att_dir / "intake.json").exists():
        return
    with _ATT_LOCK:
        reg, _s, _n = _load_registry(att_dir)
        changed = False
        for row in reg:
            upd = updates.get(row.get("file"))
            if not upd:
                continue
            for k, v in upd.items():
                if v is None:
                    if k in row:
                        row.pop(k)
                        changed = True
                elif row.get(k) != v:
                    row[k] = v
                    changed = True
        if changed:
            _save_registry(att_dir, reg)


# ПЛ-43 (волна ЗП-1, зона B9; P6-35 шаг 1): исходник протоколов лаборатории
# после приёма не удаляется — его листы (протокол, акт приёмки проб,
# результат расчёта) подшиваются к паспорту отхода (render/passport_bundle
# ищет исходник по имени в attachments). Признак в строке реестра приёма —
# kept = KEPT_LAB; «Проверка данных» такой файл не считает «не разобранным».
KEPT_LAB = "lab"
KEPT_LAB_WHY = ("нужны для комплекта паспорта: листы протокола, акта приёмки проб и "
                "результата расчёта")


def _lab_counts(ctx) -> dict[str, int]:
    """Имя файла-источника → число записей протоколов лаборатории
    (extra.lab_results: состав/КХА, биотест) из него в базе."""
    labs = ctx.extra.get("lab_results") if isinstance(getattr(ctx, "extra", None), dict) else None
    out: dict[str, int] = {}
    for r in labs or []:
        if isinstance(r, dict) and not r.get("rejected"):
            f = _src_file(r.get("_src"))
            if f:
                out[f] = out.get(f, 0) + 1
    return out


def _not_lab_kind(kind: str) -> bool:
    """Проектный документ (ООС, ПОС, НДВ …) и договор — не исходник
    лаборатории, даже если из него взята запись протокола (протокол в
    приложении тома): после приёма удаляются, как прежде."""
    from ecodoc.intake import classify
    return kind in classify.PROJECT_KINDS or kind == "contract"


def _lab_source_names(ctx, docs, names) -> list[str]:
    """Файлы из names (исходники этой партии), из которых в базе есть записи
    протоколов лаборатории, — кроме проектных документов и договоров."""
    from ecodoc.intake import classify
    counts = _lab_counts(ctx)
    by_name = {Path(getattr(d, "path", "") or "").name: d for d in docs or []
               if not getattr(d, "from_cache", False)}
    out = []
    for n in sorted(names or []):
        if not counts.get(n):
            continue
        d = by_name.get(n)
        try:
            kind = classify.classify(d).kind if d is not None else classify.classify_name(n).kind
        except Exception:
            kind = ""
        if not _not_lab_kind(kind):
            out.append(n)
    return out


# Заметки приёма: что store() пропустил (дубль по содержимому, исключённый
# файл). GUI показывает только отчёт анализа (intake_run), а лог store()
# (uploadBatch → j.stored) не выводит; проверочный прогон тоже писал в _приём только
# отчёт analyze_stored — пропущенный файл исчезал молча, и инвариант
# «принято + пропущено = пришло» нарушался. Заметки копятся в
# site_dir/intake_notes.json (НЕ в attachments: там любой файл — «в приёме»)
# и забираются ближайшим analyze_stored в начало отчёта.
_NOTES_FILE = "intake_notes.json"
_NOTES_LIMIT = 500


def _add_notes(site_dir: Path, notes: list[str]) -> None:
    if not notes:
        return
    p = site_dir / _NOTES_FILE
    old: list = []
    if p.exists():
        try:
            old = json.loads(p.read_text(encoding="utf-8-sig"))
            if not isinstance(old, list):
                old = []
        except (json.JSONDecodeError, OSError):
            old = []
    data = (old + [str(n) for n in notes])[-_NOTES_LIMIT:]
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    atomic_replace(tmp, p)


def _pop_notes(site_dir: Path) -> list[str]:
    """Забрать (и очистить) заметки приёма, накопленные store()."""
    p = site_dir / _NOTES_FILE
    with _ATT_LOCK:
        if not p.exists():
            return []
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, OSError):
            data = []
        try:
            p.unlink()
        except OSError:
            pass
    return [str(x) for x in data] if isinstance(data, list) else []


def _register_one(att_dir: Path, src: Path, by_sha: dict, names: set,
                  reg: list, today: str, batch: str = "",
                  excluded: dict | None = None,
                  digest: str = "") -> tuple[str, bool]:
    """Зарегистрировать один файл, обновляя переданные индексы в памяти.

    Реестр НЕ пишется на диск (это делает вызывающий один раз на батч —
    иначе на 10000 файлов было бы O(n²) перезаписей).
    digest — sha1 файла, если вызывающий уже посчитал его (не считать дважды).
    """
    digest = digest or _sha1(src)
    if excluded and digest in excluded:
        return "", False                       # исключён пользователем (forget)
    if digest in by_sha:
        return by_sha[digest], False           # такой файл уже принят
    name = src.name
    if name.casefold() in names or (att_dir / name).exists():
        n = 1
        while (f"{src.stem}_{n}{src.suffix}".casefold() in names
               or (att_dir / f"{src.stem}_{n}{src.suffix}").exists()):
            n += 1
        name = f"{src.stem}_{n}{src.suffix}"
    # Эксклюзивное создание защищает от параллельной записи в другом процессе.
    with src.open("rb") as source, (att_dir / name).open("xb") as target:
        shutil.copyfileobj(source, target)
    by_sha[digest] = name
    names.add(name.casefold())
    row = {"file": name, "sha1": digest, "received": today}
    if batch:
        row["batch"] = batch
    reg.append(row)
    return name, True


_ARCHIVE_EXTS = {".zip", ".rar", ".7z"}
# типы, которые умеет анализировать text_extract (для отбора из архивов)
_DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".jpg", ".jpeg",
             ".png", ".tif", ".tiff", ".txt", ".xml", ".rtf"}
_MAX_INNER = 100 * 1024 * 1024        # предел одного файла внутри архива
_MAX_TOTAL = 2 * 1024 * 1024 * 1024   # предел суммарной распаковки (анти-zip-бомба)
_MAX_FILES = 5000                     # предел числа извлечённых файлов
_MAX_DEPTH = 2                        # глубина вложенных архивов


def _zip_name(info) -> str:
    """Имя файла из zip с починкой кириллицы (Windows-архивы пишут cp866)."""
    name = info.filename
    if not (info.flag_bits & 0x800):        # нет флага UTF-8
        try:
            name = name.encode("cp437").decode("cp866")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return name


def _seven_zip() -> str | None:
    for cand in (shutil.which("7z"), r"C:\Program Files\7-Zip\7z.exe",
                 r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if cand and Path(cand).exists():
            return cand
    return None


class _Budget:
    """Общий бюджет распаковки на одну операцию store (анти-zip-бомба)."""
    def __init__(self):
        self.bytes = 0
        self.files = 0
        self.seq = 0

    def allow(self, size: int) -> bool:
        if self.bytes + size > _MAX_TOTAL or self.files >= _MAX_FILES:
            return False
        self.bytes += size
        self.files += 1
        return True

    def unique(self, tmpdir: Path, stem: str, base: str) -> Path:
        """Уникальное имя в tmpdir (одинаковые basename не затирают друг друга),
        гарантированно внутри tmpdir (защита от path traversal)."""
        self.seq += 1
        safe = Path(base).name or f"file_{self.seq}"
        target = (tmpdir / f"{stem}__{self.seq}__{safe}").resolve()
        if not str(target).startswith(str(tmpdir.resolve())):
            return tmpdir / f"{stem}__{self.seq}__file"   # перестраховка
        return target


def _extract_archive(src: Path, tmpdir: Path, log: list[str],
                     budget: "_Budget", depth: int = 0) -> list[Path]:
    """Достать поддерживаемые документы из архива. Вложенные — до _MAX_DEPTH."""
    out: list[Path] = []
    skipped = 0
    if depth >= _MAX_DEPTH:
        log.append(f"  ⚠ {src.name}: слишком глубокая вложенность архивов — пропущен")
        return out
    if src.suffix.lower() == ".zip":
        import zipfile
        try:
            zf = zipfile.ZipFile(src)
        except (zipfile.BadZipFile, OSError):
            log.append(f"  ✖ {src.name}: повреждённый zip")
            return out
        with zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                base = Path(_zip_name(info).replace("\\", "/")).name
                ext = Path(base).suffix.lower()
                if ext not in _ARCHIVE_EXTS and ext not in _DOC_EXTS:
                    skipped += 1
                    continue
                if info.file_size > _MAX_INNER or not budget.allow(info.file_size):
                    skipped += 1
                    continue
                target = budget.unique(tmpdir, src.stem, base)
                try:
                    target.write_bytes(zf.read(info))
                except (RuntimeError, zipfile.BadZipFile, OSError):
                    skipped += 1                # зашифровано/битая запись
                    continue
                if ext in _ARCHIVE_EXTS:
                    out += _extract_archive(target, tmpdir, log, budget, depth + 1)
                else:
                    out.append(target)
    else:  # .rar / .7z — через установленный 7-Zip
        seven = _seven_zip()
        if not seven:
            log.append(f"  ⚠ {src.name}: для rar/7z установите 7-Zip "
                       f"(https://7-zip.org) — архив пропущен")
            return out
        import subprocess
        ex_dir = tmpdir / f"_{src.stem}_{budget.seq}"
        ex_dir.mkdir(parents=True, exist_ok=True)
        budget.seq += 1
        try:
            subprocess.run([seven, "x", "-y", "-snl-", f"-o{ex_dir}", str(src)],
                           capture_output=True, timeout=600)
        except (subprocess.SubprocessError, OSError) as e:
            log.append(f"  ✖ {src.name}: 7-Zip не смог распаковать ({e})")
            # ниже всё равно заберём то, что успело распаковаться
        for p in sorted(ex_dir.rglob("*")):
            if not p.is_file() or p.is_symlink():
                continue
            ext = p.suffix.lower()
            if ext not in _ARCHIVE_EXTS and ext not in _DOC_EXTS:
                skipped += 1
                continue
            size = p.stat().st_size
            if size > _MAX_INNER or not budget.allow(size):
                skipped += 1
                continue
            if ext in _ARCHIVE_EXTS:
                out += _extract_archive(p, tmpdir, log, budget, depth + 1)
            else:
                out.append(p)
    if budget.files >= _MAX_FILES or budget.bytes >= _MAX_TOTAL:
        log.append(f"  ⚠ достигнут предел распаковки "
                   f"({_MAX_FILES} файлов / {_MAX_TOTAL // (1024*1024)} МБ) — остальное в архивах пропущено")
    log.append(f"  📦 {src.name}: извлечено документов {len(out)}"
               + (f", пропущено {skipped}" if skipped else ""))
    return out


def store(files: list[str], org: str, site: str,
          batch: str = "") -> tuple[list[str], list[str]]:
    """Сохранить файлы в attachments площадки (без анализа).

    batch — метка партии (одна на нажатие «Принять»): по ней ЗАГРУЗКА
    показывает файлы именно этой папки, а не всё, что когда-либо грузили.

    Архивы (zip; rar/7z при наличии 7-Zip) распаковываются, документы из
    них принимаются как обычные файлы с префиксом «имя-архива__».
    Возвращает (имена сохранённых файлов, строки лога).
    """
    from ecodoc.intake import sources, textcache
    site_dir = workspace.site_dir(org, site)
    att = site_dir / "attachments"
    att.mkdir(parents=True, exist_ok=True)
    names, lines = [], []
    tmpdir = Path(tempfile.mkdtemp(prefix="ecodoc_arc_"))
    budget = _Budget()
    today = date.today().isoformat()
    excluded = sources.excluded(site_dir)
    # документы прошлых партий: после анализа исходник и строка реестра
    # intake.json удаляются (_purge_sources), и тот же файл под другим именем
    # («ЭЗ (1).pdf», объект А) принимался и разбирался ИИ ещё раз.
    # Разобранный документ узнаём по sha1 в sources.json — но только если его
    # текст сохранён в кэше (иначе повторная загрузка — единственный способ
    # переразобрать старый файл новой версией программы)
    known = {sha: str(rec.get("file") or "")
             for sha, rec in sources.load(site_dir)["docs"].items()
             if textcache.has(site_dir, sha)}
    skipped_excl = skipped_dup = 0
    notes: list[str] = []            # что пропущено — в начало ближайшего отчёта анализа
    lab_of: dict | None = None       # имя файла → записей протоколов в базе (читается по надобности)

    def lab_records(fname: str) -> int:
        """ПЛ-43: сколько записей протоколов лаборатории из файла fname в базе
        площадки (проектный документ / договор — 0)."""
        nonlocal lab_of
        if lab_of is None:
            try:
                lab_of = _lab_counts(workspace.load_context(org, site))
            except Exception:
                lab_of = {}
        if not lab_of.get(fname):
            return 0
        kind = ""
        for sha in sources.shas_by_name(site_dir, fname):
            kind = str((sources.doc_by_sha(site_dir, sha) or {}).get("doc_type") or "") or kind
        if not kind:
            from ecodoc.intake import classify
            kind = classify.classify_name(fname).kind
        return 0 if _not_lab_kind(kind) else lab_of[fname]

    try:
        queue: list[Path] = []
        for f in files:
            src = Path(f)
            if src.name.startswith("~$"):
                continue                     # временные lock-файлы Word/Excel
            if not src.exists():
                lines.append(f"✖ нет файла: {src}")
            elif src.suffix.lower() in _ARCHIVE_EXTS:
                queue += _extract_archive(src, tmpdir, lines, budget)
            else:
                queue.append(src)
        # реестр + запись файлов под замком: сервер многопоточный
        # (ThreadingHTTPServer) — параллельная партия/чистка не должны
        # потерять записи реестра
        with _ATT_LOCK:
            reg, by_sha, reg_names = _load_registry(att)
            for src in queue:
                if src.name.startswith("~$"):
                    continue
                try:
                    digest = _sha1(src)
                    if digest in known and digest not in by_sha and digest not in (excluded or {}):
                        # разобран в прошлой партии (в т.ч. предыдущим вызовом
                        # при приёме по одному файлу): не копируем и не
                        # анализируем повторно; переразобрать — из кэша текста
                        prev = known[digest] or src.name
                        skipped_dup += 1
                        n_lab = lab_records(prev)
                        if n_lab and prev.casefold() not in reg_names and not (att / prev).exists():
                            # ПЛ-43: исходник протоколов, удалённый прежней
                            # версией после разбора, — сохранить для комплекта
                            # паспорта под прежним именем (по нему записи базы
                            # ищут свой исходник); разбор не повторяется
                            shutil.copy2(src, att / prev)
                            by_sha[digest] = prev
                            reg_names.add(prev.casefold())
                            row = {"file": prev, "sha1": digest, "received": today, "kept": KEPT_LAB}
                            if batch:
                                row["batch"] = batch
                            reg.append(row)
                            notes.append(f"⊘ {src.name}: дубль по содержимому файла «{prev}» — разбор не "
                                         f"повторяется (разобран ранее); файл сохранён в приёме для комплекта "
                                         f"паспорта — в базе записей протоколов лаборатории из него: {n_lab} "
                                         f"({KEPT_LAB_WHY})")
                        elif n_lab:
                            notes.append(f"⊘ {src.name}: дубль по содержимому файла «{prev}» — пропущен "
                                         f"(разобран ранее); для комплекта паспорта не сохранён: в приёме уже "
                                         f"есть другой файл «{prev}»")
                        else:
                            notes.append(f"⊘ {src.name}: дубль по содержимому файла «{prev}» — пропущен "
                                         f"(разобран ранее; переразобрать можно в ЗАГРУЗКЕ)")
                        lines.append(notes[-1])
                        continue
                    kept_row = next((r for r in reg if r.get("sha1") == digest
                                     and r.get("kept") == KEPT_LAB), None)
                    if kept_row is not None and digest in known:
                        # ПЛ-43: уже лежит в приёме для комплекта паспорта и
                        # разобран — повторно не разбирается
                        skipped_dup += 1
                        notes.append(f"⊘ {src.name}: дубль по содержимому файла «{kept_row['file']}» — "
                                     f"разбор не повторяется (разобран ранее); файл уже сохранён в приёме "
                                     f"для комплекта паспорта")
                        lines.append(notes[-1])
                        continue
                    name, _is_new = _register_one(att, src, by_sha, reg_names,
                                                  reg, today, batch=batch,
                                                  excluded=excluded, digest=digest)
                    if not name:
                        skipped_excl += 1
                        notes.append(f"⊘ {src.name}: удалён пользователем ранее — "
                                     f"не принят (снять исключение можно в ЗАГРУЗКЕ)")
                        lines.append(notes[-1])
                        continue
                    if not _is_new and name in names:
                        # объект А: «ЭЗ.pdf» и «ЭЗ (1).pdf» побайтно
                        # одинаковы — второй разбирался ИИ ещё раз (108 + 113)
                        skipped_dup += 1
                        notes.append(f"⊘ {src.name}: дубль по содержимому файла «{name}» — пропущен")
                        lines.append(notes[-1])
                        continue
                    # файл уже в приёме (ещё не разобран или не прочитался) —
                    # остаётся в списке на анализ, как и раньше
                    names.append(name)
                except OSError as e:
                    lines.append(f"✖ не сохранён {src.name}: {e}")
            _save_registry(att, reg)               # запись реестра — один раз
            _add_notes(site_dir, notes)
        lines.append(f"Принято файлов: {len(names)}"
                     + (f", дублей пропущено: {skipped_dup}" if skipped_dup else "")
                     + (f", исключённых пропущено: {skipped_excl}" if skipped_excl else ""))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return names, lines


def _stored_sha(site_dir, n: str) -> tuple[str, str, list[str]]:
    """Документ без исходника → (sha1, имя файла, все sha1 с этим именем).

    Х-22 (волна ЗБ, зона B9; от зоны X1): sources.sha_by_name отдавал ПЕРВУЮ
    запись с именем, и «Переразобрать» второго документа с тем же именем
    («акт отходов 2 кв 26.docx» объекта Б — два sha1) брал из кэша текст
    первого. n — sha1 документа (40 знаков, есть в реестре или в кэше
    текстов): берётся он, список одноимённых пуст — выбор точный. n — имя:
    последняя запись реестра с этим именем; записей несколько — они
    возвращаются третьим значением (вызывающий печатает сомнение)."""
    from ecodoc.intake import sources, textcache
    n = str(n or "")
    if re.fullmatch(r"[0-9a-f]{40}", n):
        rec = sources.doc_by_sha(site_dir, n)
        if rec or textcache.has(site_dir, n):
            return n, str((rec or {}).get("file") or ""), []     # имени в реестре нет — из кэша текста
    shas = sources.shas_by_name(site_dir, n)
    return (shas[-1] if shas else ""), n, (shas if len(shas) > 1 else [])


def analyze_stored(names: list[str], org: str, site: str,
                   use_ai: bool = False, forms: list[str] | None = None,
                   ocr: bool = True, scope: str = "all",
                   struct: dict | None = None, *, receipts: dict | None = None) -> str:
    """Проанализировать уже сохранённые в attachments файлы (по именам).

    Имя, которого в attachments нет, — документ из кэша текстов; вместо
    имени можно передать sha1 документа (Х-22: имя не уникально).

    struct — если передан словарь, в него складывается тот же отчёт в
    структурном виде (по разделам базы) для GUI."""
    from ecodoc.intake import sources, textcache
    site_dir = workspace.site_dir(org, site)
    att = site_dir / "attachments"
    with _busy_site(org, site):
        if receipts is not None:
            rows, _, _ = _load_registry(att)
            registered = {r["file"]: r["sha1"] for r in rows}
            for name in names:
                token = receipts.get(name)
                if (not token or token != registered.get(name) or not (att / name).is_file()
                        or token != _sha1(att / name)):
                    raise ValueError(f"Файл «{name}» изменился или отсутствует в этой загрузке. "
                                     "Проверьте площадку и повторите приём.")
        ctx = workspace.load_context(org, site)
        paths, cached, lost, same_name = [], [], [], []
        for n in names:
            if (att / n).exists():
                paths.append(att / n)
                continue
            # исходник уже удалён после прошлого анализа — берём текст из
            # кэша (переразбор старого ООС новой версией без повторной загрузки).
            # Х-22: имя файла не уникально — документ выбирается по sha1, если
            # он передан; по имени — последняя запись реестра (см. _stored_sha)
            sha, fname, shas = _stored_sha(site_dir, n)
            doc = textcache.load(site_dir, sha, (att / fname) if fname else None) if sha else None
            if doc is not None:
                doc.sha1 = sha              # дальше по приёму — этот документ, не «первый с таким именем»
                cached.append(doc)
            else:
                lost.append(fname or n)
            if len(shas) > 1:
                same_name.append({"file": fname, "used": sha, "shas": shas})
        lines = [f"Файлов к анализу: {len(paths) + len(cached)}"
                 + (f" (из сохранённого текста: {len(cached)})" if cached else "")]
        for n in lost:
            lines.append(f"✖ {n}: исходника нет и текст не сохранён — загрузите файл заново")
        for s in same_name:
            # сомнение, а не молчаливый выбор: под одним именем — разные документы
            recs = [sources.doc_by_sha(site_dir, x) or {} for x in s["shas"]]
            when = str(recs[-1].get("received") or "")
            lines.append(f"⚠ {s['file']}: под этим именем в реестре площадки документов: {len(s['shas'])}, "
                         f"содержимое разное (sha1 " + ", ".join(x[:8] + "…" for x in s["shas"]) + ") — "
                         f"переразобран последний принятый ({s['used'][:8]}…"
                         + (f", получен {when}" if when else "") + "); более ранние по имени не выбираются")
        # что store() пропустил при приёме (дубли по содержимому, исключённые):
        # в отчёт — иначе файл исчезает молча (GUI лог store() не показывает)
        skipped = _pop_notes(site_dir)
        if skipped:
            lines.append(f"── Пропущено при приёме: {len(skipped)} ──")
            lines.extend("  " + s for s in skipped)
            lines.append("")
        if struct is not None:
            struct["files_total"] = len(paths) + len(cached)
            struct["from_cache"] = [d.path.name for d in cached]
            struct["lost"] = lost
            struct["skipped"] = skipped
            if same_name:
                struct["same_name"] = same_name
        return _analyze(paths, ctx, org=org, site=site, use_ai=use_ai,
                        forms=forms, ocr=ocr, scope=scope,
                        lines=lines, struct=struct, pre_docs=cached)


def run(files: list[str], org: str = "", site: str = "",
        ctx: ReportContext | None = None, use_ai: bool = False,
        forms: list[str] | None = None, ocr: bool = True,
        scope: str = "all") -> str:
    """Принять файлы; вернуть текстовый отчёт. Контекст сохраняется сам."""
    lines: list[str] = []
    in_workspace = bool(org and site)
    with _busy_site(org if in_workspace else "", site if in_workspace else ""):
        if ctx is None:
            ctx = workspace.load_context(org, site) if in_workspace else ReportContext()

        # 1. регистрация файлов
        stored: list[Path] = []
        if in_workspace:
            names, log = store(files, org, site)
            lines += log
            att = workspace.site_dir(org, site) / "attachments"
            stored = [att / n for n in names]
            ctx = workspace.load_context(org, site)
        else:
            stored = [Path(f) for f in files if Path(f).exists()]
            lines += [f"✖ нет файла: {f}" for f in files if not Path(f).exists()]
        return _analyze(stored, ctx, org=org if in_workspace else "",
                        site=site if in_workspace else "", use_ai=use_ai,
                        forms=forms, ocr=ocr, scope=scope, lines=lines)


# Волна ЗП-9 (умолчание (в) вопроса о площадках): сведения документа влиты в
# объект площадки, а адрес объекта в базе и адрес документа расходятся только
# тем, что пункт внутри города федерального значения назван у одного из них
# («Санкт-Петербург, г. Колпино, ул. Заводская, д. 5» и «г. Санкт-Петербург,
# ул. Заводская, д. 5»). Одноимённые улицы пункта и самого города — разные
# адреса: к строке расхождения адреса — сомнение той же формулировки, что у
# переноса объекта без кода (sanitize_records.TOWN_ONE_SIDE_DOUBT)
_OBJ_ADDRESS_FIELD = re.compile(r"^(объект\b.*)\.address$")


def _town_one_side_doubts(rep) -> int:
    """Сомнение «пункт «…» назван только у одного адреса — проверьте, одна ли
    это площадка» к каждому расхождению адреса объекта в rep.conflicts (поле
    «объект <код>.address»), у которого пункт внутри города федерального
    значения назван только у одного из адресов (sanitize_records.
    town_named_one_side); без повторов (analyzer.add_doubt). → число
    добавленных сомнений."""
    from ecodoc.ai.analyzer import add_doubt
    from ecodoc.core.sanitize_records import TOWN_ONE_SIDE_DOUBT, town_named_one_side
    n = 0
    for c in list(getattr(rep, "conflicts", None) or []):
        m = _OBJ_ADDRESS_FIELD.match(str(getattr(c, "field", "") or "").strip())
        if not m:
            continue
        town = town_named_one_side(str(getattr(c, "current", "") or ""), str(getattr(c, "proposed", "") or ""))
        if town and add_doubt(rep, m.group(1), f"адрес в документе «{getattr(c, 'proposed', '')}»",
                              TOWN_ONE_SIDE_DOUBT.format(town=town), str(getattr(c, "src", "") or "")):
            n += 1
    return n


def _ww_tables_pass(ctx: ReportContext, recs: list[dict], file: str) -> list[str]:
    """Шаг 2.5 приёма, табличный путь протоколов КХА сточной воды: записи
    protocol_tables с признаком wastewater (rejected == WASTEWATER_KIND) —
    строками в декларацию о составе сточных вод через
    analyzer.store_ww_lab_results (запись как есть: строки substances и
    rows_other; ворота «чей протокол» включены; та же строка, уже принятая
    ИИ-путём или прежним приёмом, — отказ-дубль). В отчёт приёма — строка
    «▸» со счётчиками (принято + сомнения + отклонено = строк протокола) и
    каждая отклонённая или сомнительная строка с причиной. → строки отчёта."""
    from ecodoc.ai.analyzer import WW_LAB_ACCEPTED, ExtractionReport, store_ww_lab_results
    lines: list[str] = []
    for r in recs:
        src = str(r.get("_src") or file)
        rep = ExtractionReport()
        got = store_ww_lab_results(ctx, r, src, rep)
        lines.append(f"  ▸ {src} — № {r.get('protocol_no') or '—'}, протокол КХА сточной воды — "
                     f"{WW_LAB_ACCEPTED}: строк {got['accepted']}, сомнений {got['doubts']}, "
                     f"отклонено {got['rejected']}")
        for x in rep.doubts:
            lines.append(f"      ⚠ {x.value}: {x.reason}")
        for x in rep.rejected:
            lines.append(f"      ✖ {x.value}: {x.reason}")
    return lines


def _registry_docs_pass(docs: list, ctx: ReportContext, site_dir=None) -> list[str]:
    """Шаг 2.8 приёма: выписки НВОС (parsers/nvos_extract), разрешения на
    строительство (parsers/permit_extract) и титулы ООС — по тексту, без
    ИИ. Порядок: сначала выписки (объект с кодом, имя/адрес из реестра),
    потом РНС (объект без кода или дополнение объекта с кодом: кадастр,
    № и даты РНС, застройщик, oks_name, экспертиза) + ОКТМО по адресу,
    потом титулы ООС (шифр тома, экспертиза, если её не дал РНС). Любой
    сбой разбора одного документа не рушит приём — строка в отчёте."""
    from ecodoc.ai.analyzer import ExtractionReport
    from ecodoc.intake import classify
    from ecodoc.parsers import nvos_extract, permit_extract
    lines: list[str] = []
    rep = ExtractionReport()
    found: list[str] = []
    for doc in docs:
        try:
            rec = nvos_extract.extract(doc)
            if rec:
                nvos_extract.merge_into(ctx, rec, doc.path.name, rep)
                found += nvos_extract.render_lines(rec, doc.path.name)
        except Exception as e:
            found.append(f"  ✖ {doc.path.name}: выписка не разобрана — {e}")
    for doc in docs:
        try:
            rec = permit_extract.extract(doc)
            if rec:
                res = permit_extract.merge_into(ctx, rec, doc.path.name, rep,
                                                docs=docs, site_dir=site_dir)
                found += permit_extract.render_lines(rec, doc.path.name)
                for r in res.get("oktmo") or []:
                    if r.get("status") == "picked":
                        found.append(f"      ✓ ОКТМО {r['oktmo']} ({r.get('value')}; {r.get('note')})")
                    else:
                        found.append(f"      ? ОКТМО по адресу РНС не определён — {r.get('note')}")
        except Exception as e:
            found.append(f"  ✖ {doc.path.name}: РНС не разобрано — {e}")
    for doc in docs:
        try:
            if classify.classify(doc).kind != "oos":
                continue
            facts = permit_extract.oos_title_facts(doc)
            found += permit_extract.merge_oos_title(ctx, facts, doc.path.name, rep)
        except Exception as e:
            found.append(f"  ✖ {doc.path.name}: титул ООС не разобран — {e}")
    if not found:
        return lines
    lines.append("── Выписка НВОС / разрешение на строительство / титул ООС (по тексту) ──")
    lines.extend(found)
    try:
        _town_one_side_doubts(rep)      # пункт внутри города назван у одного адреса — сомнение
    except Exception as e:              # noqa: BLE001 — пометка отчёта не рушит приём
        rep.errors.append(f"сверка адресов площадки не выполнена — {e}")
    # ПЛ-230 (волна ЗП-2, зона B9): принятое и ошибки — все (было — первые 40 и
    # первые 5: остальное пропадало из отчёта и из файла приёма молча)
    for a in rep.accepted:
        lines.append(f"      ✓ {a.field} = {str(a.value)[:140]}   [{a.src}]")
    # Х-49: расхождения, отказы и сомнения — все (состояние строки «▸» не
    # должно пропадать за пределом «первых десяти» в большой партии)
    for c in rep.conflicts:
        lines.append(f"      ≠ {c.field}: в базе «{c.current}», в документе «{c.proposed}»   [{c.src}]")
    for r in list(rep.rejected):
        lines.append(f"      ✖ {r.field}: {str(r.value)[:80]} — {r.reason}")
    for r in list(rep.doubts):
        lines.append(f"      ⚠ {r.field}: {str(r.value)[:80]} — {r.reason}")
    for e in rep.errors:
        lines.append(f"      ✖ {e}")
    lines.append("")
    return lines


#: сколько листов одного протокола воздуха читать FineReader'ом за приём
#: (протокол — один-три листа; готовые чтения в этот счёт не входят)
AIR_LAYOUT_MAX_PAGES = 4


def _air_protocol_layout(doc, site_dir, ocr: bool = True) -> tuple[dict | None, list[str]]:
    """Координаты слов листов протокола мониторинга воздуха для парсера —
    когда сам он взять их не может (Х-31, волна ЗБ; от зоны ZB104).

    air_monitoring_protocol.extract берёт положения граф из searchable PDF
    FineReader'а (doc.ocr_path) или исходного PDF / .docx; у документа из кэша
    текстов (исходник после разбора удалён) файла нет, и значение оставалось
    пустым с ⚠ «графа не определена». От исходника остаются снимки листов
    pages/<sha>_pN.jpg — их чтение FineReader'ом и подаётся парсеру:
      1) сохранённое чтение листа в кэше текстов площадки (texts/<sha1>.ocr.
         json.gz, ocr_finereader.reading_pdf) — FineReader не нужен;
      2) снимок листа → ocr_finereader.ocr_file (общий кэш OCR компьютера:
         готовое чтение повторно не распознаётся); чтение запоминается в кэше
         текстов площадки (remember_reading).
    Документ — по sha1 (_reocr_doc_sha: чтения и снимки чужого документа с тем
    же именем не берутся). FineReader недоступен и чтений нет — (None, []):
    как прежде, пусто + ⚠ парсера. Число всё равно принимается, только если
    оно есть в тексте документа, — это проверяет парсер.
    → ({лист: слова} | None, строки отчёта приёма)."""
    from ecodoc.parsers import air_monitoring_protocol as AM
    from ecodoc.parsers import ocr_finereader, page_image
    if not site_dir or AM._layout_file(doc) is not None:
        return None, []                 # парсер возьмёт координаты сам (ocr_path / исходный PDF / .docx)
    if getattr(doc, "page_kind", "page") != "page":
        return None, []
    n_pages = len(getattr(doc, "pages", None) or [])
    sha = _reocr_doc_sha(doc, site_dir) if n_pages else ""
    if not sha:
        return None, []
    from ecodoc.intake import sources
    images = (sources.doc_by_sha(site_dir, sha) or {}).get("images") or {}
    pdir = page_image.pages_dir(site_dir)
    stored = ocr_finereader.reading_pages(site_dir, sha)
    fr_on = bool(ocr) and ocr_finereader.enabled()
    if not stored and not (fr_on and images):
        return None, []
    name = doc.path.name
    layout: dict = {}
    from_store, from_fr, fails = [], [], {}
    left = AIR_LAYOUT_MAX_PAGES
    tmpdir = Path(tempfile.mkdtemp(prefix="ecodoc_airxy_"))
    try:
        for p in range(1, min(n_pages, 12) + 1):
            pdf, how = None, None
            if p in stored:
                pdf, how = ocr_finereader.reading_pdf(site_dir, sha, p, tmpdir), from_store
            if pdf is None and fr_on and left > 0:
                img = images.get(str(p))
                snap = (pdir / img) if img else None
                if snap is not None and snap.is_file():
                    left -= 1
                    ocr_finereader.clear_outcome()
                    pdf, how = ocr_finereader.ocr_file(snap, "pdf"), from_fr
                    if pdf is None:
                        why = ocr_finereader.outcome_text(ocr_finereader.last_outcome())
                        fails[p] = why or "FineReader лист не распознал"
                    else:
                        ocr_finereader.remember_reading(site_dir, sha, p, pdf, file=name,
                                                        src="снимок листа (pages/, 100 dpi)")
            if pdf is None:
                continue
            words = AM.page_words(pdf, 1)
            if words:
                layout[p] = words
                how.append(p)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    lines: list[str] = []
    if layout:
        parts = ([f"сохранённое чтение листов {', '.join(map(str, from_store))} (кэш текстов площадки)"]
                 if from_store else []) \
            + ([f"снимки листов {', '.join(map(str, from_fr))}, прочитанные FineReader'ом"] if from_fr else [])
        lines.append(f"  ↻ {name}: исходного файла нет — положения граф таблицы взяты по чтению FineReader'а: "
                     + "; ".join(parts))
    for p, why in sorted(fails.items()):
        lines.append(f"  ↻ {name}: лист {p} — положения граф по снимку не получены: {why}")
    return (layout or None), lines


def _pos_monitoring_pass(docs: list, ctx: ReportContext, scope: str,
                         struct: dict | None = None, site_dir=None, ocr: bool = True) -> list[str]:
    """Шаг 2.9 приёма (волна B, зона D1; этап 1 П10/П11, ревизия волны 2
    К3/К4): по тексту, без ИИ —
      * ПОС → ведомость «Потребность в основных строительных машинах…»
        (extra.machinery, график работы — ввод) и принятая продолжительность
        строительства (extra.construction.months) — parsers/pos_equipment;
      * протокол измерений атмосферного воздуха (лаборатория Л, № N-АТМ) →
        extra.pek.air_monitoring / air_observed, лаборатория → extra.labs —
        parsers/air_monitoring_protocol; site_dir / ocr — для документа из
        кэша текстов: координаты слов листов по чтению FineReader'а снимков
        pages/ (_air_protocol_layout, Х-31);
      * договор на экологическое сопровождение (ИП Дубовик № 97-06/26) →
        extra.pek.responsible «инженер-эколог Дубовик В.А.» (+ responsible_
        record с ИНН/ОГРНИП/договором; пара responsible_position / _name не
        пишется — ЗБ-72) — parsers/waste_contracts.ecology_contract; документ
        по-прежнему не договор на отходы.
    Инвариант отчёта: каждое принятое значение — строкой ✓, отклонённое — ✖ с
    причиной, сомнение — ⚠, расхождение с базой — ≠; сбой разбора одного
    документа приём не рушит."""
    from ecodoc.ai.analyzer import Accepted, Conflict, ExtractionReport, Rejected
    from ecodoc.parsers import air_monitoring_protocol, pos_equipment, waste_contracts
    st: dict = struct if struct is not None else {}
    rep = ExtractionReport()
    found: list[str] = []
    counts = {"machinery": 0, "construction": 0, "air_monitoring": 0, "labs": 0, "responsible": 0}
    air_scope = scope in ("all", "air", "other")
    org_scope = scope in ("all", "org", "other")
    for doc in docs:
        name = doc.path.name
        if air_scope:
            try:
                rec = pos_equipment.extract(doc)
                if rec is not None:
                    # действующий объект (стадия «эксплуатация» / на учёте без
                    # признаков стройки) — merge_into ничего не пишет, res["blocked"]
                    res = pos_equipment.merge_into(ctx, rec, name, rep)
                    counts["machinery"] += res["added"]
                    counts["construction"] += int(res["construction"])
                    found += pos_equipment.render_lines(rec, name, res)
            except Exception as e:                   # разбор ПОС не рушит приём
                found.append(f"  ✖ {name}: ведомость техники ПОС не разобрана — {e}")
            try:
                # Х-31: у документа из кэша текстов исходного файла нет — парсеру
                # подаются координаты слов листов по чтению FineReader'а снимков
                # pages/ (сохранённое чтение либо общий кэш OCR); нет ни того, ни
                # другого — layout None: как прежде, значение пусто + ⚠ парсера
                layout, xy_lines = None, []
                if site_dir is not None and air_monitoring_protocol.is_air_protocol(doc):
                    try:
                        layout, xy_lines = _air_protocol_layout(doc, site_dir, ocr)
                    except Exception as e:               # чтение снимков не рушит разбор протокола
                        layout, xy_lines = None, [f"  ↻ {name}: положения граф по снимкам листов не получены "
                                                  f"({str(e)[:80]})"]
                rec = air_monitoring_protocol.extract(doc, layout=layout)
                if rec is not None:
                    res = air_monitoring_protocol.merge_into(ctx, rec, name, rep)
                    counts["air_monitoring"] += res["rows"]
                    counts["labs"] += res["labs"]
                    found += air_monitoring_protocol.render_lines(rec, name)
                    found += xy_lines
                    if res["rejected"]:
                        found.append("      ✖ протокол не принят (см. причину ниже)")
            except Exception as e:                   # разбор протокола не рушит приём
                found.append(f"  ✖ {name}: протокол измерений воздуха не разобран — {e}")
        if org_scope:
            try:
                rec = waste_contracts.ecology_contract(doc)
                if rec is not None:
                    found += _merge_ecology_contract(ctx, rec, name, rep)
                    counts["responsible"] += int(bool(rec.get("responsible")))
            except Exception as e:                   # разбор договора не рушит приём
                found.append(f"  ✖ {name}: договор на экосопровождение не разобран — {e}")
    st["pos_monitoring"] = counts
    if not found:
        return []
    lines = ["── Техника и срок по ПОС / наблюдения за воздухом / ответственный по договору (по тексту) ──"]
    lines.extend(found)
    for a in rep.accepted[:80]:
        lines.append(f"      ✓ {a.field} = {str(a.value)[:140]}   [{a.src}]"
                     + (f" ← {a.quote[:90]}" if a.quote else ""))
    if len(rep.accepted) > 80:
        lines.append(f"      … ещё {len(rep.accepted) - 80} принятых значений")
    # Х-49: расхождения, отказы и сомнения — все (rep — один на партию)
    for c in rep.conflicts:
        lines.append(f"      ≠ {c.field}: в базе «{c.current}», в документе «{c.proposed}»   [{c.src}]")
    for r in list(rep.rejected):
        lines.append(f"      ✖ {r.field}: {str(r.value)[:80]} — {r.reason}")
    for r in list(rep.doubts):
        lines.append(f"      ⚠ {r.field}: {str(r.value)[:80]} — {r.reason}")
    lines.append("")
    return lines


def _contract_customer_check(customer: str, c_inn: str, org) -> tuple[bool, str, str]:
    """Заказчик по договору — наша организация? → (да/нет, причина отказа,
    текст сомнения). Оба ИНН известны — сравниваются ИНН; иначе —
    наименования (sanitize_records.same_org_name: «ООО «РОМАШКА»» ≡
    «Общество с ограниченной ответственностью "РОМАШКА"»); сверить нечем
    (пустая карточка организации, заказчик в договоре не распознан) —
    принимается с сомнением «не сверен», не отказ: на свежей площадке без
    выписки ИНН в базе ещё нет, а шаг идёт до ИИ/регэкспа, которые его
    заполняют из того же договора (ревью волны B)."""
    from ecodoc.core.sanitize_records import same_org_name
    our_inn = re.sub(r"\D", "", str(getattr(org, "inn", "") or ""))
    names = [n for n in (str(getattr(org, a, "") or "").strip() for a in ("name", "short_name")) if n]
    if c_inn and our_inn:
        if c_inn == our_inn:
            return True, "", ""
        return False, f"ИНН заказчика {c_inn} ≠ ИНН организации {our_inn}", ""
    if customer and names:
        if any(same_org_name(customer, n) for n in names):
            return True, "", ""
        return False, f"наименование заказчика не совпадает с организацией («{names[0]}»)", ""
    if not customer and not c_inn:
        return True, "", "заказчик по договору не распознан — исполнитель принят, проверьте"
    lack = ("ИНН и наименования" if not our_inn and not names else "ИНН" if not our_inn else "наименования")
    return True, "", (f"заказчик по договору ({customer or 'ИНН ' + c_inn}) не сверен — в карточке "
                      f"организации нет {lack}; принято, проверьте")


# Сверка «запись приёма договора ↔ строка / пара базы» — одна на приём и на
# читателей (отчёт ПЭК, письмо НМУ): core/pek_responsible (ЗБ-72, второй заход —
# у читателей была своя копия проверки, письмо НМУ записи приёма верило всегда)
from ecodoc.core.pek_responsible import (pair_from_intake as _pek_pair_from_intake,  # noqa: E402
                                         person_norm as _person_norm,
                                         person_position as _person_position)


def _merge_ecology_contract(ctx: ReportContext, rec: dict, src: str, rep) -> list[str]:
    """Исполнитель по договору на экологическое сопровождение / ПЭК →
    extra.pek.responsible (строка «инженер-эколог Дубовик В.А.» — формат всех
    читателей: pek_program, reports/pek, air_inventory, pek_appendices, ndv,
    dvos) + responsible_record {position, position_basis, name, full_name,
    inn, ogrnip, contract {number, date, src}}. Заказчик не наша организация —
    отказ (_contract_customer_check); договор только на разработку
    документации (паспорта, инвентаризация, НДВ — без сопровождения/ПЭК) —
    исполнитель лишь кандидат, ⚠ без записи (умолчание В-006 п. 9 — про
    договор экосопровождения).

    Волна ЗБ, зона B9:
      * ЗБ-72 — пара responsible_position / responsible_name приёмом больше не
        пишется: отчёт ПЭК разбирает строку сам, а заполненная пара заслоняла
        от него последующую правку строки пользователем (программа и
        инвентаризация — новый ответственный, отчёт ПЭК — прежний). Пара,
        оставшаяся от прежнего приёма (_pek_pair_from_intake), убирается;
      * ЗБ-73 — с документом сверяется всё, что задано в базе: строка И пара
        (ручной ввод). Другое лицо в строке или в паре — расхождение
        «≠ extra.pek.responsible: …», в базу ничего не пишется. То же лицо — запись базы не переписывается
        (ни регистр строки, ни ручная должность); должность в договоре не
        названа, поэтому ручная должность главнее умолчания «инженер-эколог»
        и показывается строкой ≠ «должность не названа; по умолчанию — …»;
      * ЗБ-74 — responsible_record описывает только действующего
        ответственного: при расхождении лиц не пишется, оставшаяся от
        прежнего приёма запись о другом лице убирается."""
    from ecodoc.ai.analyzer import Accepted, Conflict, Rejected
    support = bool(rec.get("support"))
    kind = ("на экологическое сопровождение / ПЭК" if support
            else "на разработку экологической документации (без сопровождения / ПЭК)")
    out = [f"  ▸ {src}: договор № {rec.get('number') or '—'} от {rec.get('date') or '—'} {kind}"
           f" — заказчик {rec.get('customer') or '—'}"
           + (f" (ИНН {rec['customer_inn']})" if rec.get("customer_inn") else "")
           + f", исполнитель {rec.get('contractor') or '—'}"
           + (f" (ИНН {rec['contractor_inn']})" if rec.get("contractor_inn") else "")
           + "; услуги: " + "; ".join(rec.get("eco_services") or [])[:160]]
    org = ctx.organization
    label = f"договор № {rec.get('number') or '—'}"
    c_inn = re.sub(r"\D", "", str(rec.get("customer_inn") or ""))
    customer = str(rec.get("customer") or "")
    ours, why, note = _contract_customer_check(customer, c_inn, org)
    if not ours:
        rep.rejected.append(Rejected("ответственный за ПЭК", label,
                                     f"заказчик по договору — {customer or '—'}"
                                     + (f" (ИНН {c_inn})" if c_inn else "")
                                     + f", не наша организация ({why}) — исполнитель не взят", src))
        return out
    if note:
        rep.doubts.append(Rejected("ответственный за ПЭК", label, note, src))
    resp = rec.get("responsible")
    if not resp:
        who = rec.get("contractor") or label
        if rec.get("contractor_is_person") and not support:
            services = "; ".join(rec.get("eco_services") or [])[:120]
            rep.doubts.append(Rejected("ответственный за ПЭК", who, (
                f"исполнитель по договору на разработку документации ({services or 'услуги эколога'}) — "
                "кандидат в ответственные за ПЭК, не записан: по умолчанию ответственный — исполнитель по "
                "договору на экологическое сопровождение / ПЭК; задайте pek.responsible вручную"), src))
        elif rec.get("contractor_is_person"):
            rep.rejected.append(Rejected("ответственный за ПЭК", who,
                                         "ФИО исполнителя-ИП в договоре не распознано — задайте "
                                         "pek.responsible вручную", src))
        else:
            rep.rejected.append(Rejected("ответственный за ПЭК", who,
                                         "исполнитель по договору — организация, а не физическое лицо: "
                                         "ответственное лицо (ФИО) из договора не выводится — задайте "
                                         "pek.responsible вручную", src))
        return out
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    pek = ctx.extra.get("pek") if isinstance(ctx.extra.get("pek"), dict) else {}
    ctx.extra["pek"] = pek
    doc_pos, doc_name = str(resp["position"]).strip(), str(resp["name"]).strip()
    person = f"{doc_pos} {doc_name}".strip()
    names = [doc_name, str(resp.get("full_name") or "")]
    # ЗБ-72: пара — копия прежнего приёма, не ручной ввод → убрать (иначе она
    # заслоняет от отчёта ПЭК правку строки pek.responsible)
    if _pek_pair_from_intake(pek):
        pek.pop("responsible_position", None)
        pek.pop("responsible_name", None)
    man_pos = str(pek.get("responsible_position") or "").strip()
    man_name = str(pek.get("responsible_name") or "").strip()
    cur = pek.get("responsible")
    cur_text = (" ".join(str(cur.get(k) or "") for k in ("position", "name")).strip()
                if isinstance(cur, dict) else str(cur or "").strip())
    record = {"position": doc_pos, "position_basis": resp["position_basis"],
              "name": doc_name, "full_name": resp["full_name"], "inn": rec.get("contractor_inn", ""),
              "ogrnip": rec.get("contractor_ogrnip", ""),
              "contract": {"number": rec.get("number", ""), "date": rec.get("date", ""), "src": src},
              "role": "исполнитель по договору на экологическое сопровождение", "_method": "text"}
    str_same, str_pos = _person_position(cur_text, names) if cur_text else (True, "")
    name_same = not man_name or _person_norm(man_name) in {_person_norm(n) for n in names if n}
    if not str_same or not name_same:
        # в базе (строкой или парой) назван другой человек — расхождение, не
        # перезапись (ЗБ-73); запись приёма о другом лице в базе не остаётся (ЗБ-74)
        # поле строки ≠ — всегда «extra.pek.responsible» (по этому началу строку
        # расхождения узнаёт чекер tools/check_txs: состояние строки «▸» договора);
        # что расходится пара, сказано в значении базы
        if not str_same:
            rep.conflicts.append(Conflict("extra.pek.responsible", cur_text, person, src))
        if not name_same:
            rep.conflicts.append(Conflict(
                "extra.pek.responsible",
                f"{man_pos} {man_name}".strip() + " (поля responsible_position / responsible_name)", person, src))
        old = pek.get("responsible_record")
        if isinstance(old, dict) and old.get("_method") == "text":
            pek.pop("responsible_record", None)
        return out
    # то же лицо (или в базе пусто): запись базы не переписывается; пустая
    # строка заполняется — с ручной должностью / ручной записью ФИО, если заданы
    if not cur_text:
        pek["responsible"] = f"{man_pos or doc_pos} {man_name or doc_name}".strip()
    pek["responsible_record"] = record
    shown = cur_text or pek["responsible"]
    rep.accepted.append(Accepted("ответственный за ПЭК (pek.responsible)", shown, src,
                                 f"исполнитель по договору — {rec.get('contractor')}"))
    base_pos = man_pos or str_pos                    # должность, заданная в базе
    if base_pos and _person_norm(base_pos) != _person_norm(doc_pos):
        rep.conflicts.append(Conflict("extra.pek.responsible_position" if man_pos else "extra.pek.responsible",
                                      base_pos, f"должность не названа; по умолчанию — {doc_pos}", src))
    elif not cur_text or str_pos:
        # умолчание «инженер-эколог» действительно стоит в строке базы
        rep.doubts.append(Rejected("ответственный за ПЭК", shown, resp["position_basis"], src))
    return out


def _err_reason(msg: str, p: Path) -> str:
    """Свести текст ошибки чтения к короткой человекочитаемой причине."""
    low = msg.lower()
    if "tesseract" in low:
        return "сканы/фото не распознаны — не установлен Tesseract-OCR"
    if "неподдерживаемый формат" in low:
        return f"формат {p.suffix.lower()} не поддерживается"
    if ".doc" in low or "word" in low:
        return "старый .doc не открылся (Word/LibreOffice) — сконвертируйте в .docx/.pdf"
    return msg[:80]


def _reocr_doc_sha(doc, site_dir) -> str:
    """sha1 документа для перечитки протоколов (ЗА-17; ревью X1, R1).

    Исходник на месте — sha1 его БАЙТОВ, никогда не по имени: новый файл с
    именем прежнего («Scan_0001.pdf», «Протокол.pdf» разных партий) получал
    чтения FineReader'а и снимки листов чужого документа. Без исходника
    (документ из кэша текстов) — запись реестра площадки с тем же именем:
    единственная (если её текст в кэше есть — он должен совпасть с текстом
    документа), а при нескольких записях с этим именем — та, чей текст в
    кэше совпадает с текстом документа. Не опознан — "" (сохранённые чтения
    и снимки листов не берутся)."""
    path = Path(getattr(doc, "path", "") or "")
    if path.is_file():
        try:
            return _sha1(path)
        except OSError:
            pass            # файл есть, но не читается (OneDrive «только в облаке») — как без исходника
    explicit = getattr(doc, "sha1", "")             # если загрузчик кэша текстов его передал
    if isinstance(explicit, str) and re.fullmatch(r"[0-9a-f]{40}", explicit):
        return explicit
    if not site_dir:
        return ""
    from ecodoc.intake import sources, textcache
    cands = [sha for sha, rec in (sources.load(site_dir).get("docs") or {}).items()
             if isinstance(rec, dict) and rec.get("file") == path.name]
    pages = [str(p) for p in (getattr(doc, "pages", None) or [])]

    def same_text(sha: str):
        cached = textcache.load(site_dir, sha)
        if cached is None:
            return None                         # текста в кэше нет — сверить нечем
        return [str(p) for p in (cached.pages or [])] == pages

    if len(cands) == 1:
        return cands[0] if same_text(cands[0]) is not False else ""
    return next((sha for sha in cands if same_text(sha)), "")


def _reocr_protocols(doc, recs: list, site_dir, ocr: bool, deadline: float) -> list[str]:
    """Шаг 2.5а приёма (К4/П15): неполные таблицы состава и листы протоколов,
    по которым таблица не прочиталась, перечитываются FineReader'ом по листам
    (parsers/protocol_tables.reocr_pages → apply_reocr) — по снимкам листов
    площадки (pages/, остаются и после утраты исходника — В-007) либо по
    листам исходного PDF (рендер 300 dpi), когда весь файл FineReader не
    распознал (тайм-аут на 37 листах). Без FineReader, без снимков, при
    выключенном OCR или если файл уже распознан FineReader'ом целиком
    (doc.ocr_path) — ничего не делается; строки отчёта приёма («↻ …»)
    объясняют, что перечитано и почему нет. Изменяет recs на месте.

    ЗА-17 (волна C): чтение листа FineReader'ом запоминается по документу
    (sha1 исходника) и номеру листа в кэше текстов площадки
    (texts/<sha1>.ocr.json.gz, ocr_finereader.remember_reading). Перепрогон
    пересоздаёт площадку без pages/, но копирует texts/ — чтение берётся оттуда
    (снимок и FineReader не нужны); на компьютере без FineReader применяются
    только сохранённые чтения. Документ опознаётся по sha1 БАЙТОВ исходника,
    а без исходника — по записи реестра с тем же именем и тем же текстом в
    кэше (_reocr_doc_sha; ревью X1, R1: по одному имени «Scan_0001.pdf»
    подставлялись чтения другого документа). Сохранённые чтения не входят ни
    в квоту листов, ни во время FineReader'а: бюджет времени считается только
    по листам, которые читает FineReader (ревью X1, R2: обход листов по
    номеру отдавал листам с сохранённым чтением «исчерпано время»). Отказ
    FineReader'а (тайм-аут, отрицательный кэш) — причиной в строке отчёта, а
    не общим «не справился»."""
    import time
    from ecodoc.parsers import ocr_finereader, page_image
    from ecodoc.parsers import protocol_tables as PT
    if not ocr or getattr(doc, "ocr_path", None) or getattr(doc, "page_kind", "page") != "page":
        return []
    # только сканы, прочитанные Tesseract'ом (pdf-ocr, pdf-text+ocr, ocr; из
    # кэша — тем же методом): текстовому PDF и файлу, уже распознанному
    # FineReader'ом (…-finereader), повторный OCR не нужен
    method = str(getattr(doc, "method", "") or "")
    if "ocr" not in method or "finereader" in method:
        return []
    pages = list(getattr(doc, "pages", None) or [])
    if not pages:
        return []
    comps = [r for r in recs if isinstance(r, dict) and not PT.is_biotest_kind(r.get("kind"))]
    if not comps and not any(PT._PROTOCOL_HEAD.search(PT.norm_text(t or "")) for t in pages):
        return []                               # не протоколы состава — не трогаем
    # документ — по sha1 байтов исходника, без исходника — по реестру площадки
    # с проверкой текста (ревью X1, R1); его снимки листов и сохранённые чтения
    sha = _reocr_doc_sha(doc, site_dir)
    images, pdir = {}, None
    if site_dir:
        from ecodoc.intake import sources
        images = ((sources.doc_by_sha(site_dir, sha) or {}).get("images") or {}) if sha else {}
        pdir = page_image.pages_dir(site_dir)
    stored = ocr_finereader.reading_pages(site_dir, sha) if (site_dir and sha) else {}
    fr_on = ocr_finereader.enabled()
    if not fr_on and not stored:
        return []
    ranked = PT.reocr_pages_ranked(recs, pages)
    if not ranked:
        return []
    budget = min(PT.REOCR_BUDGET_S, deadline - time.monotonic())
    stored_want = [p for p in ranked if p in stored]
    if budget <= 0 and not stored_want:
        return [f"  ↻ {doc.path.name}: листы {PT._pages_label(ranked[:PT.REOCR_MAX_PAGES])} "
                f"не перечитаны — исчерпано время FineReader'а на приём"]
    src_file = doc.path if doc.path.is_file() else None
    src_pdf = src_file if (src_file is not None and src_file.suffix.lower() == ".pdf") else None
    # исходник на месте, а FineReader весь файл (1–3 листа, картинка) не
    # распознал (text_extract): тайм-аут на таком файле — не длина файла,
    # перечитка по листам ничего не даст (и синтетические сканы тестов не
    # гоняют движок); перечитка по листам — для длинных пакетов (37 листов);
    # сохранённые чтения того же документа — применяются
    fr_pages = fr_on and budget > 0 and not (
        src_file is not None and (src_pdf is None or len(pages) <= 3))
    if not fr_pages and not stored_want:
        return []
    tmpdir = Path(tempfile.mkdtemp(prefix="ecodoc_reocr_"))

    def snapshot(p: int):
        name = images.get(str(p))
        if name and pdir is not None and (pdir / name).is_file():
            return pdir / name
        return None

    def has_image(p: int) -> bool:
        if src_pdf is not None:
            return 1 <= p <= len(pages)
        return snapshot(p) is not None

    cur: dict = {"p": None, "stored": None}
    # бюджет времени FineReader'а на документ — только на листы, которые он
    # читает: PT.reocr_pages обходит листы по номеру и сверял бы общий бюджет
    # и перед листом с сохранённым чтением (ревью X1, R2: FineReader по листам
    # 2–3 съедал время — листы 8, 9, 26 с готовыми чтениями получали
    # «исчерпано время», -9 оставалась отбракованной)
    fr_deadline = time.monotonic() + max(0.0, budget)
    out_of_time: list[int] = []

    def image_for(p: int):
        cur["p"], cur["stored"] = p, None
        if p in stored:
            got = ocr_finereader.reading_pdf(site_dir, sha, p, tmpdir)
            if got is not None:
                cur["stored"] = got
                return got
        if not fr_pages:
            return None
        if time.monotonic() >= fr_deadline:
            out_of_time.append(p)
            return None
        if src_pdf is not None:
            # исходник на месте — лист рендерится в 300 dpi (снимок pages/ — 100 dpi)
            import fitz
            dst = tmpdir / f"p{p}.png"
            if not dst.exists():
                with fitz.open(src_pdf) as pdf:
                    if not 1 <= p <= len(pdf):
                        return None
                    pdf[p - 1].get_pixmap(dpi=300).save(str(dst))
            return dst
        return snapshot(p)

    used_stored: list[int] = []
    fails: dict = {}

    def ocr_fn(path):
        p = cur["p"]
        if cur["stored"] is not None and Path(path) == Path(cur["stored"]):
            used_stored.append(p)
            return Path(path)
        ocr_finereader.clear_outcome()
        pdf = ocr_finereader.ocr_file(path, "pdf")
        if pdf is None:
            why = ocr_finereader.outcome_text(ocr_finereader.last_outcome())
            if why and p:
                fails[p] = why
            return None
        if p and sha:
            ocr_finereader.remember_reading(
                site_dir, sha, p, pdf, file=doc.path.name,
                src="лист исходника, 300 dpi" if src_pdf is not None else "снимок листа (pages/, 100 dpi)")
        return pdf

    # квота листов на документ (REOCR_MAX_PAGES) — по приоритету и только
    # среди листов, у которых есть снимок: лист без снимка перечитать нельзя,
    # и место в квоте он не занимает (ревью C3 28.10: объект А —
    # снимки есть у листов 44 и 59, а квота уходила на листы 2–18 без снимков);
    # сохранённое чтение квоту не занимает (FineReader не запускается)
    have = [p for p in ranked if p not in stored and fr_pages and has_image(p)]
    want = sorted(stored_want + have[:PT.REOCR_MAX_PAGES])
    status: dict = {}
    if fr_pages:
        status = {p: "нет снимка листа" for p in ranked if p not in stored and p not in have}
        for p in have[PT.REOCR_MAX_PAGES:]:
            status[p] = (f"не перечитан: квота {PT.REOCR_MAX_PAGES} листов на документ за один "
                         f"приём (следующий приём продолжит)")
    elif fr_on and budget <= 0:
        for p in ranked:
            if p not in stored:
                status[p] = "не перечитан — исчерпано время FineReader'а на приём"
    try:
        # есть листы с сохранённым чтением — общий бюджет reocr_pages их не
        # ограничивает (обрабатываются всегда), время FineReader'а сверяет
        # image_for; без них — бюджет, как прежде, у самого reocr_pages
        # recs — записи разбора документа: реквизиты (акт, ФККО, объект) с
        # предыдущего листа, у которого своя запись с другим номером, перечитанному
        # листу не достаются (PROT6-3, ревью ЗП-7: без recs эта ветка не работала)
        new, st_ocr = PT.reocr_pages(pages, want, image_for, doc.path.name, ocr_fn=ocr_fn,
                                     budget_s=float("inf") if stored_want else budget, recs=recs)
        status.update(st_ocr)
        for p in out_of_time:
            status[p] = "не перечитан: исчерпано время FineReader'а на документ"
        for p, why in fails.items():                # причина отказа вместо общего «не справился»
            if str(status.get(p, "")).startswith("FineReader не справился"):
                status[p] = f"{why} — лист не перечитан"
        lines = PT.apply_reocr(recs, new, status, doc.path.name)
        if used_stored:
            where = sorted({str(stored[p].get("where") or "") for p in used_stored if p in stored} - {""})
            lines.append(f"  ↻ {doc.path.name}: листы {PT._pages_label(used_stored)} — сохранённое "
                         f"чтение FineReader'а ({', '.join(where) or 'кэш'}), снимки листов не понадобились")
        return lines
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ── ПЛ-232 (Х-79; волна ЗП-2, зона B9): один источник выбросов — одна запись ──
# Второй записью источник с тем же № ИЗАВ и стадией приём не заводит (ИИ и
# таблицы УПРЗА ищут дубль sanitize_sources.find_duplicate), но:
#  (а) числа таблицы УПРЗА, не взятые в прежнюю запись (ручной ввод, другой
#      документ, прежняя версия того же документа), пропадали молча — строка
#      «уже есть в базе … числа другого документа не заменены» их не называла;
#      теперь сомнение с обоими числами (в базе остаётся прежнее);
#  (б) повторная запись того же источника, уже лежащая в базе (прежняя
#      версия программы, повторный ввод), удваивала массу вещества: пересчёт
#      масс суммирует т/год по записям (настоящая база объекта Б с
#      повторённым 6501: 0301 0,889074 → 1,760315 т/год). Приём сливает такие
#      записи в одну, когда числа совпадают (пустое дополняется), и пишет об
#      этом строку отчёта; числа расходятся — записи не сливаются, сомнение
#      (какую оставить, решает пользователь; ручной ввод молча не меняется).
# Один источник — тот же № (как в air_inventory.sources: «0002» ≡ «2»), та же
# стадия, площадка, цех и наименование совпадают или пусты в одной из записей
# (то же правило, что у сводки инвентаризации, ПЛ-214).
SOURCE_DOUBTS_KEY = "source_doubts"      # st[…]: сомнения → раздел «Выбросы» окна приёма
SOURCE_DUPS_HEAD = "── Источники выбросов: один источник — одна запись ──"
_SRC_PARAM_KEYS = (("height", "высота, м"), ("diameter", "диаметр, м"), ("length", "длина, м"),
                   ("width", "ширина, м"), ("area_width", "ширина площадного, м"), ("x1", "X1"),
                   ("y1", "Y1"), ("x2", "X2"), ("y2", "Y2"), ("speed", "скорость ГВС, м/с"),
                   ("volume", "объём ГВС, м3/с"), ("temperature", "температура ГВС, °C"),
                   ("density", "плотность ГВС, кг/м3"))
_SRC_FILL_KEYS = tuple(k for k, _l in _SRC_PARAM_KEYS) + ("kind", "type", "type_code", "site", "workshop")
_SRC_UNIT_LABEL = {"g_s": "г/с", "t_year": "т/год"}


def _src_num_key(number) -> str:
    """№ ИЗАВ для сравнения записей: «№6501» ≡ «6501», «0002» ≡ «2»."""
    from ecodoc.core import sanitize_sources as ss
    n = ss.norm_source_number(number)
    return (n.lstrip("0") or "0") if n else ""


def _src_text(value) -> str:
    """Текст поля записи источника для сравнения: регистр, «ё», пробелы и
    знаки препинания не важны («Бассейн 25х11 м» ≡ «Бассейн 25х11м» — ревью
    ПЛ-232: одна и та же строка тома, прочитанная дважды)."""
    t = str(value or "").lower().replace("ё", "е")
    return re.sub(r"[^\w]+", "", t)


def _same_source_record(a: dict, b: dict) -> bool:
    """Две записи одного № и стадии — один источник: площадка, цех и
    наименование совпадают или пусты в одной из записей."""
    for k in ("site", "workshop", "name"):
        x, y = _src_text(a.get(k)), _src_text(b.get(k))
        if x and y and x != y:
            return False
    return True


def _same_place(a: dict, b: dict) -> bool:
    """Площадка и цех двух записей совпадают или пусты в одной из них."""
    for k in ("site", "workshop"):
        x, y = _src_text(a.get(k)), _src_text(b.get(k))
        if x and y and x != y:
            return False
    return True


def _manual_source(s: dict) -> bool:
    """Запись введена вручную: документа-источника у неё нет."""
    return not str(s.get("_src") or "").strip() and not s.get("_method")


def _src_rank(s: dict) -> int:
    """Какая запись остаётся при слиянии: ручной ввод, затем таблица УПРЗА,
    затем прочие (при равенстве — первая в базе)."""
    from ecodoc.core import sanitize_sources as ss
    return 0 if _manual_source(s) else 1 if ss.is_text_record(s) else 2


def _src_origin(s: dict) -> str:
    from ecodoc.core import sanitize_sources as ss
    return "ручной ввод" if _manual_source(s) else (ss.doc_of(s.get("_src")) or "документ не записан")


def _same_src_value(a, b) -> bool:
    from ecodoc.core import sanitize_sources as ss
    x, y = ss._dec(a), ss._dec(b)
    if x is not None and y is not None:
        return x == y
    return str(a).strip().lower() == str(b).strip().lower()


def _ru_src_value(value) -> str:
    """Число в тексте сомнения — с запятой, как записано (без округления)."""
    from ecodoc.core import sanitize_sources as ss
    return str(value).strip().replace(".", ",") if ss._dec(value) is not None else str(value).strip()


def _pol_names(p: dict) -> set[str]:
    """Наименования вещества для сопоставления: как записано и по
    официальному перечню (по коду)."""
    from ecodoc.core import sanitize_sources as ss
    code = ss.norm_code(p.get("code"))
    return {ss.norm_name(p.get("name")), ss.norm_name(ss._official_name(code)) if code else ""} - {""}


class _PolIndex:
    """Вещества записи источника: по коду (или имени без кода — ss._pkey) и
    по наименованию. Ревью ПЛ-232: в одной записи «Хлор» без кода, в другой
    «0349 Хлор» — одно вещество; по одному _pkey они расходились, и слияние
    «числа совпадают» дописывало второй «Хлор» с другими числами."""

    def __init__(self, pols):
        from ecodoc.core import sanitize_sources as ss
        self._ss = ss
        self.by_key: dict = {}
        self.by_name: dict = {}
        for p in pols or []:
            if isinstance(p, dict):
                self.add(p)

    def add(self, p: dict) -> None:
        self.by_key.setdefault(self._ss._pkey(p), p)
        for nm in _pol_names(p):
            self.by_name.setdefault(nm, p)

    def find(self, p: dict):
        ss = self._ss
        q = self.by_key.get(ss._pkey(p))
        if q is not None:
            return q
        code = ss.norm_code(p.get("code"))
        for nm in _pol_names(p):
            q = self.by_name.get(nm)
            if q is not None:
                qc = ss.norm_code(q.get("code"))
                if not code or not qc or qc == code:   # два разных кода по имени не сводятся
                    return q
        return None


def _source_value_diffs(keep: dict, other: dict) -> list[str]:
    """Расхождения записи other с keep: вещество есть в обеих (по коду или
    наименованию), а г/с или т/год разные; параметр ИЗАВ задан в обеих и
    разный. «0301 г/с 0,5 и 0,0226316» (первое — keep). Пустое в одной из
    записей — не расхождение."""
    from ecodoc.core import sanitize_sources as ss
    have = _PolIndex(keep.get("pollutants"))
    out: list[str] = []
    for p in other.get("pollutants") or []:
        if not isinstance(p, dict):
            continue
        q = have.find(p)
        if q is None:
            continue
        for u in ss._UNIT_KEYS:
            a, b = q.get(u), p.get(u)
            if a in (None, "") or b in (None, "") or _same_src_value(a, b):
                continue
            out.append(f"{p.get('code') or p.get('name') or '—'} {_SRC_UNIT_LABEL.get(u, u)} "
                       f"{_ru_src_value(a)} и {_ru_src_value(b)}")
    for k, label in _SRC_PARAM_KEYS:
        a, b = keep.get(k), other.get(k)
        if a in (None, "") or b in (None, "") or _same_src_value(a, b):
            continue
        out.append(f"{label} {_ru_src_value(a)} и {_ru_src_value(b)}")
    return out


def _fold_source(keep: dict, other: dict) -> list[str]:
    """Слить запись other в keep (числа не расходятся — _source_value_diffs
    пуст): вещества, которых у keep нет, добавляются; пустые г/с, т/год и
    параметры дополняются. Метка происхождения и документ keep не меняются.
    → коды добавленных веществ."""
    from ecodoc.core import sanitize_sources as ss
    have = _PolIndex(keep.get("pollutants"))
    added: list[str] = []
    for p in other.get("pollutants") or []:
        if not isinstance(p, dict):
            continue
        q = have.find(p)
        if q is None:
            keep.setdefault("pollutants", []).append(dict(p))
            have.add(keep["pollutants"][-1])
            added.append(str(p.get("code") or p.get("name") or "—"))
            continue
        if not ss.norm_code(q.get("code")) and ss.norm_code(p.get("code")):
            q["code"] = p["code"]               # «Хлор» без кода + «0349 Хлор» — код дописывается
        for u in ss._UNIT_KEYS:
            if q.get(u) in (None, "") and p.get(u) not in (None, ""):
                q[u] = p[u]
        if q.get("_partial") and not p.get("_partial"):
            q.pop("_partial", None)
    for k in _SRC_FILL_KEYS:
        if keep.get(k) in (None, "") and other.get(k) not in (None, ""):
            keep[k] = other[k]
    if not str(keep.get("name") or "").strip() and str(other.get("name") or "").strip():
        keep["name"] = other["name"]
    return added


def merge_duplicate_sources(ctx: ReportContext, seen: set | None = None) -> tuple[list[str], list[dict], int]:
    """Повторные записи одного источника в extra.emission_sources (ПЛ-232):
    числа совпадают — слить в одну (строка «✓ … объединён»), расходятся — не
    сливать, сомнение «⚠ … записан дважды» (раз за приём: ключ в seen).
    → (строки отчёта, сомнения {section, field, value, reason, src}, слито
    записей)."""
    from ecodoc.core import sanitize_sources as ss
    store = ctx.extra.get("emission_sources") if isinstance(ctx.extra, dict) else None
    if not isinstance(store, list) or len(store) < 2:
        return [], [], 0
    groups: dict[tuple, list[dict]] = {}
    for s in store:
        if isinstance(s, dict) and _src_num_key(s.get("number")):
            groups.setdefault((_src_num_key(s.get("number")), ss.norm_stage(s.get("stage"))), []).append(s)
    lines: list[str] = []
    doubts: list[dict] = []
    gone: set[int] = set()
    for (_num, stage), items in groups.items():
        if len(items) < 2:
            continue
        clusters: list[list[dict]] = []
        for s in items:
            c = next((c for c in clusters if all(_same_source_record(x, s) for x in c)), None)
            if c is None:
                clusters.append([s])
            else:
                c.append(s)
        # ревью ПЛ-232: записи одного № и стадии на одной площадке/в одном цехе,
        # а наименования разные — не молча: один источник записан дважды под
        # разными названиями или разные источники под одним номером; не
        # сливаются (решает пользователь), сомнение — раз за приём
        named = [c for c in clusters if any(_src_text(x.get("name")) for x in c)]
        clash = [c for c in named if any(o is not c and _same_place(c[0], o[0]) for o in named)]
        if len(clash) >= 2:
            names = [(str(c[0].get("name") or "").strip(), _src_origin(c[0]), str(c[0].get("number") or "—"))
                     for c in clash]
            mark = (_num, stage, "names", tuple(sorted(_src_text(n) for n, _o, _no in names)))
            if seen is None or mark not in seen:
                if seen is not None:
                    seen.add(mark)
                label = (f"№{names[0][2]}" + (f" ({stage})" if stage else " (стадия не задана)"))
                why = ("под одним номером записаны источники с разными наименованиями: "
                       + "; ".join(f"№{no} «{n[:60]}» ({o})" for n, o, no in names[:6])
                       + (" …" if len(names) > 6 else "")
                       + " — один источник записан дважды или разные источники с одним номером; записи "
                         "не объединены, проверьте во вкладке ВЫБРОСЫ (пока все в базе — массы веществ "
                         "посчитаны по всем)")
                lines.append(f"  ⚠ источник {label}: {why}")
                doubts.append({"section": "Выбросы", "field": "источник выбросов", "value": label,
                               "reason": why, "src": "; ".join(dict.fromkeys(o for _n, o, _no in names))})
        for c in clusters:
            if len(c) < 2:
                continue
            keep = min(c, key=_src_rank)
            label = (f"№{keep.get('number') or '—'} «{str(keep.get('name') or '')[:60]}»"
                     + (f" ({stage})" if stage else " (стадия не задана)"))
            for other in [x for x in c if x is not keep]:
                diffs = _source_value_diffs(keep, other)
                where = f"{_src_origin(keep)} и {_src_origin(other)}"
                if not diffs:
                    added = _fold_source(keep, other)
                    gone.add(id(other))
                    lines.append(f"  ✓ источник {label} уже был в базе — объединён: записан дважды ({where}), "
                                 "числа совпадают, вторая запись убрана"
                                 + (f"; из неё добавлены вещества {', '.join(added)}" if added else ""))
                    continue
                mark = (_num, stage, id(keep), id(other))
                if seen is not None:
                    if mark in seen:
                        continue
                    seen.add(mark)
                why = (f"источник записан в базе дважды ({where}), числа расходятся: "
                       + "; ".join(diffs[:6]) + (" …" if len(diffs) > 6 else "")
                       + " — записи не объединены (какую оставить, решите во вкладке ВЫБРОСЫ; "
                         "ручной ввод программа не меняет), пока обе в базе — массы веществ "
                         "посчитаны по обеим")
                lines.append(f"  ⚠ источник {label}: {why}")
                doubts.append({"section": "Выбросы", "field": "источник выбросов",
                               "value": label, "reason": why, "src": _src_origin(other)})
    if gone:
        store[:] = [s for s in store if id(s) not in gone]
    return lines, doubts, len(gone)


def _source_dups_pass(ctx: ReportContext, st: dict) -> list[str]:
    """Слить повторные записи источников (ПЛ-232) и, если слито, пересчитать
    массы веществ от источников (удвоенная масса уходит)."""
    seen = st.setdefault("_source_dup_seen", set())
    try:
        lines, doubts, merged = merge_duplicate_sources(ctx, seen)
    except Exception as e:                                  # не рушить приём
        return [SOURCE_DUPS_HEAD, f"  ✖ слияние повторных записей источников: {e}", ""]
    if doubts:
        st.setdefault(SOURCE_DOUBTS_KEY, []).extend(doubts)
    if merged:
        from ecodoc.ai.analyzer import ExtractionReport, _apply_air_rebuild
        rep = ExtractionReport()
        try:
            _apply_air_rebuild(ctx, rep, "слияние повторных записей источников")
        except Exception as e:
            lines.append(f"      ✖ пересчёт масс после слияния: {e}")
        for a in rep.accepted:
            lines.append(f"      ✓ {a.field}: {a.value}")
        for c in rep.conflicts:
            lines.append(f"      ⚠ {c.field}: в базе {c.current}, по источникам {c.proposed}")
        for d in rep.doubts:
            lines.append(f"      ⚠ {d.field}: {d.value} — {d.reason}")
        for r in rep.rejected:
            lines.append(f"      ✖ {r.field}: {r.value} — {r.reason}")
    return [SOURCE_DUPS_HEAD] + lines + [""] if lines else []


def _uprza_value_doubts(ctx: ReportContext, recs: list[dict], before: set, docname: str) -> list[dict]:
    """ПЛ-232 (а): строки таблицы УПРЗА, слитые в запись, которая была в базе
    ДО этого документа (ручной ввод, другой документ, прежняя версия этого
    же), — их г/с, т/год и параметры, отличные от записанных, в базу не
    взяты (oos_air_tables.merge_into дополняет только пустое). → сомнения
    {section, field, value, reason, src} с обоими числами."""
    from ecodoc.core import sanitize_sources as ss
    store = ctx.extra.get("emission_sources") if isinstance(ctx.extra, dict) else None
    if not isinstance(store, list):
        return []
    out: list[dict] = []
    for r in recs:
        num, name, stage = r.get("number"), r.get("name"), r.get("stage") or ""
        polls, _notes = ss.normalize_pollutants(r.get("pollutants"))
        if not polls or not ss.check_source(num, name, polls, r.get("kind")).ok:
            continue                                        # отклонено — своей строкой ✖
        dup, _n = ss.find_duplicate(store, ss.norm_source_number(num), name, stage)
        if dup is None or id(dup) not in before:
            continue
        diffs = _source_value_diffs(dup, dict({k: r.get(k) for k, _l in _SRC_PARAM_KEYS}, pollutants=polls))
        if not diffs:
            continue
        label = f"№{num} {name}"
        why = (f"источник уже был в базе ({_src_origin(dup)}) — объединён, вторая запись не заведена; "
               f"числа таблицы УПРЗА расходятся с записанными: " + "; ".join(diffs[:8])
               + (" …" if len(diffs) > 8 else "")
               + " (первое — в базе, второе — в таблице) — в базе оставлено прежнее, сверьте")
        out.append({"section": "Выбросы", "field": "источник выбросов (таблица УПРЗА)", "value": label,
                    "reason": why, "src": docname})
    return out


def _analyze(stored: list[Path], ctx: ReportContext, org: str, site: str,
             use_ai: bool, forms: list[str] | None, ocr: bool,
             lines: list[str], keep_sources: bool = False,
             scope: str = "all", struct: dict | None = None,
             pre_docs: list | None = None) -> str:
    in_workspace = bool(org and site)
    st: dict = struct if struct is not None else {}
    # 2. извлечение текста ПАРАЛЛЕЛЬНО (OCR сканов — узкое место; Tesseract
    #    работает как подпроцесс и отпускает GIL, поэтому потоки реально
    #    ускоряют). Разбор в контекст — потом, последовательно (потокобезопасно).
    import os
    from concurrent.futures import ThreadPoolExecutor

    docs = []
    unread: dict[str, list[str]] = {}
    workers = min(8, (os.cpu_count() or 4))

    def _extract_one(p):
        try:
            return (extract(p, ocr=ocr), None)
        except Exception as e:
            return (None, (p, str(e)))

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for doc, err in ex.map(_extract_one, stored):
            if doc is not None:
                docs.append(doc)
            else:
                p, msg = err
                unread.setdefault(_err_reason(msg, p), []).append(p.name)
    if pre_docs:
        docs = list(pre_docs) + docs        # документы из кэша текстов
    st["unread"] = {reason: list(files_) for reason, files_ in unread.items()}
    if unread:
        total = sum(len(v) for v in unread.values())
        lines.append(f"── Не прочитано файлов: {total} (по причинам) ──")
        for reason, files_ in sorted(unread.items(), key=lambda kv: -len(kv[1])):
            sample = ", ".join(files_[:3]) + (" …" if len(files_) > 3 else "")
            lines.append(f"  • {reason}: {len(files_)} — {sample}")
        lines.append("")
    # пометки OCR (ревизия В12): FineReader не успел / отказ по отрицательному
    # кэшу / лист не распознан / Tesseract без русского — по каждому такому
    # документу, чтобы неполный текст скана не выглядел полным
    ocr_marks = [(d.path.name, n) for d in docs if not getattr(d, "from_cache", False)
                 for n in (getattr(d, "ocr_notes", None) or [])]
    st["ocr_notes"] = [{"file": f, "note": n} for f, n in ocr_marks]
    if ocr_marks:
        lines.append(f"── Распознавание сканов: замечания "
                     f"({len({f for f, _n in ocr_marks})} док.) ──")
        lines.extend(f"  ⚠ OCR: {f}: {n}" for f, n in ocr_marks)
        if any("повтор не раньше" in n for _f, n in ocr_marks):
            from ecodoc.parsers.ocr_finereader import RETRY_HINT
            lines.append(f"  ({RETRY_HINT})")
        lines.append("")
    # приёмник находок: что нашли, в каком файле и на каком листе
    from ecodoc.intake.candidates import Sink
    sink = Sink(workspace.site_dir(org, site) if in_workspace else None)

    # 2.5 таблицы состава отхода из протоколов КХА/морфологии — детерминированно
    #     (PyMuPDF find_tables / docx / xlsx / OCR строк), ДО ИИ: табличная
    #     запись в extra.lab_results главнее ИИ-строк того же документа
    #     (замечание эколога 08.09.2026). В кэш текстов ничего не пишется.
    if scope in ("all", "acts", "waste", "passports") and docs:
        from ecodoc.parsers import protocol_tables
        n_tables = 0
        table_lines: list[str] = []
        import time as _time
        reocr_deadline = _time.monotonic() + 2 * protocol_tables.REOCR_BUDGET_S
        site_dir_for_ocr = workspace.site_dir(org, site) if in_workspace else None
        n_reocr = 0
        for doc in docs:
            if _is_survey(doc):
                # ПЛ-90: отчёт ИЭИ — не протокол состава отхода: его таблицы проб
                # почвы шли «составом» («№ 12-3/24, 1 комп., 1.0 %»); грунт по
                # изысканиям разбирает _survey_soil_pass → extra.soil
                continue
            try:
                recs = protocol_tables.extract(doc.path, doc=doc, ocr=ocr)
                # 2.5а (К4/П15): неполные таблицы и листы протоколов без записи —
                #     повторный OCR нужных листов FineReader'ом (снимки pages/ или
                #     рендер исходного PDF), слияние чтений; без FineReader/снимков
                #     — как прежде, с объяснением в отчёте
                reocr_lines: list[str] = []
                try:
                    reocr_lines = _reocr_protocols(doc, recs, site_dir_for_ocr, ocr,
                                                   reocr_deadline)
                except Exception as e:            # повторный OCR не рушит приём
                    reocr_lines = [f"  ↻ {doc.path.name}: повторный OCR не выполнен "
                                   f"({str(e)[:80]})"]
                n_reocr += sum(1 for r in recs if isinstance(r, dict) and r.get("reocr_pages"))
                # протоколы КХА сточной воды (признак WASTEWATER_KIND) — не
                # состав отхода и не отказ: их строки — кандидаты декларации о
                # составе сточных вод (analyzer.store_ww_lab_results, те же
                # ворота «чей протокол», что у ИИ-пути; дубль с ИИ-строкой того
                # же листа снимается ключом строки). В merge_into не идут —
                # в отказ состава не считаются (волна ЗП-10)
                ww_recs = [r for r in recs if isinstance(r, dict) and r.get("wastewater")
                           and r.get("rejected") == protocol_tables.WASTEWATER_KIND]
                if ww_recs:
                    recs = [r for r in recs if not any(r is w for w in ww_recs)]
                    table_lines += _ww_tables_pass(ctx, ww_recs, doc.path.name)
                if recs:
                    n_tables += protocol_tables.merge_into(ctx, recs)["added"]
                    for r in recs:
                        # полная запись с сомнением о заказчике (похож на нашу
                        # организацию, ИНН не прочитан) — сомнение тоже в строку
                        tail = (r.get("note") if r.get("incomplete") else r.get("customer_doubt")) or ""
                        if r.get("reconciled") and not r.get("incomplete"):
                            # значения согласованы со вторым чтением протокола
                            # (ПЛ-7, зона B12 ЗП-1: protocol_tables._reconcile_readings)
                            tail = "; ".join(x for x in (tail, r["reconciled"]) if x)
                        table_lines.append(
                            f"  ▸ {r.get('_src')} — № {r.get('protocol_no') or '—'}, "
                            f"{len(r.get('substances') or [])} комп., "
                            f"{r.get('total_pct', 0):.1f} %"
                            + (f" — {tail}" if tail else ""))
                table_lines.extend(reocr_lines)
            except Exception as e:                # разбор таблиц не рушит приём
                table_lines.append(f"  ✖ {doc.path.name}: {e}")
        if n_tables:
            # H-3 (волна ЗП-6, зона AI — точечно): ИИ-«биотест», принятый прежним
            # приёмом раньше протоколов своей серии, после табличного разбора
            # серии — акт приёмки/отбора проб: снимается, причина — строкой «✖»
            from ecodoc.ai.analyzer import recheck_ai_biotest_acts
            for r in recheck_ai_biotest_acts(ctx):
                table_lines.append(f"  ✖ {r.field}: {r.value} — {r.reason}   [{r.src}]")
        st["protocol_tables"] = n_tables
        st["protocol_reocr"] = n_reocr
        if table_lines:
            lines.append("── Таблицы состава отходов из протоколов ──")
            lines.extend(table_lines)
            lines.append("")
        # 2.6 акты приёма-передачи отходов — детерминированно по тексту, ДО ИИ
        #     (объект Б: ИИ акт не вернул, и он молча пропал); слияние
        #     через тот же _merge_acts — повторный разбор ИИ станет «дублем»
        from ecodoc.parsers import act_text
        n_acts = 0
        act_lines: list[str] = []
        for doc in docs:
            try:
                recs = act_text.extract(doc)
                if recs:
                    res = act_text.merge_into(ctx, recs, doc.path.name)
                    n_acts += res["added"]
                    act_lines += act_text.render_lines(recs, doc.path.name)
                    # Х-49 (волна ЗБ; чекер ЗА-81): ВСЕ отказы с причиной, не первые
                    # пять — иначе у шестой отклонённой строки «▸» состояния в
                    # отчёте нет («принято + отклонено + сомнения = пришло» по
                    # строкам); сомнения разбора акта (период не распознан) — тоже
                    for r in res["rep"].rejected:
                        act_lines.append(f"      ✖ {r.field}: {r.value} — {r.reason}")
                    for r in res["rep"].doubts:
                        act_lines.append(f"      ⚠ {r.field}: {r.value} — {r.reason}")
            except Exception as e:                # разбор актов не рушит приём
                act_lines.append(f"  ✖ {doc.path.name}: {e}")
        st["act_text"] = n_acts
        if act_lines:
            lines.append("── Акты приёма-передачи отходов (по тексту) ──")
            lines.extend(act_lines)
            lines.append("")

    # 2.7 источники выбросов из выгрузки УПРЗА «Эколог» в ООС/НДВ («Параметры
    #     источников выбросов») — детерминированно по тексту, ДО ИИ (проверка
    #     на объектах, пачка 5: ИИ давал «фразовые» номера, технику и путал стадии);
    #     запись с _method="text" при слиянии главнее ИИ-записей того же
    #     документа (parsers/oos_air_tables)
    # ПЛ-232 (б): повторные записи одного источника, уже лежащие в базе
    # (прежняя версия программы, повторный ввод), — в одну запись ДО разбора
    # документов: иначе пересчёт масс этого приёма суммировал бы их дважды
    if scope in ("all", "air"):
        lines += _source_dups_pass(ctx, st)
    if scope in ("all", "air") and docs:
        from ecodoc.parsers import oos_air_tables
        n_air = 0
        air_lines: list[str] = []
        for doc in docs:
            try:
                notes: list[str] = []       # строки-источники, которые не разобрались
                recs = oos_air_tables.extract(doc, notes)
                if recs or notes:
                    before = {id(s) for s in (ctx.extra.get("emission_sources") or [])} \
                        if isinstance(ctx.extra, dict) else set()
                    res = oos_air_tables.merge_into(ctx, recs, doc.path.name, notes=notes)
                    n_air += res["added"]
                    air_lines += oos_air_tables.render_lines(recs, doc.path.name)
                    # Х-49: все отказы и все сомнения (было — первые 5 и 8)
                    for r in res["rep"].rejected:
                        air_lines.append(f"      ✖ {r.value}: {r.reason}")
                    for r in res["rep"].doubts:
                        air_lines.append(f"      ⚠ {r.value}: {r.reason}")
                    # ПЛ-232 (а): числа таблицы, не взятые в запись, что была в
                    # базе до документа, — сомнением с обоими числами, не молча
                    for d in _uprza_value_doubts(ctx, recs, before, doc.path.name):
                        air_lines.append(f"      ⚠ {d['value']}: {d['reason']}")
                        st.setdefault(SOURCE_DOUBTS_KEY, []).append(d)
            except Exception as e:                # разбор таблиц не рушит приём
                air_lines.append(f"  ✖ {doc.path.name}: {e}")
        st["oos_air_tables"] = n_air
        if air_lines:
            lines.append("── Источники выбросов по таблицам УПРЗА (ООС/НДВ) ──")
            lines.extend(air_lines)
            lines.append("")

    # 2.8 выписка из реестра объектов НВОС и разрешение на строительство —
    #     детерминированно по тексту, ДО ИИ и до regex-парсера (этап 1 обучения
    #     по эталонам, П1–П3, П13; СР-ЗАЯВ §7 п. 1–3): код/категория/ЕРУЛ/
    #     наименование и адрес объекта/ОКВЭД из выписки; имя ОКС, адрес из
    #     граф 3.3.x, кадастр, экспертиза, застройщик из РНС; ОКТМО сразу
    #     после сборки адреса; шифр тома и экспертиза с титула ООС. Поля из
    #     текста главнее ИИ (ИИ того же документа — только дополнение).
    if scope in ("all", "org") and docs:
        lines += _registry_docs_pass(docs, ctx, site_dir=workspace.site_dir(org, site)
                                     if in_workspace else None)
    # 2.9 ведомость техники и срок строительства из ПОС (П10), протокол
    #     измерений атмосферного воздуха (П11), ответственный за ПЭК из
    #     договора на экологическое сопровождение (К3, В-006 п. 9) —
    #     детерминированно по тексту, ДО ИИ (волна B, зона D1)
    if docs:
        lines += _pos_monitoring_pass(docs, ctx, scope, struct=st, ocr=ocr,
                                      site_dir=workspace.site_dir(org, site) if in_workspace else None)

    parse_errors = 0
    for doc in docs:
        try:
            extractor._fill_from_doc(ctx, doc, scope=scope, sink=sink)
        except Exception as e:                   # не должен рушить весь пакет
            parse_errors += 1
            lines.append(f"✖ ошибка разбора {doc.path.name}: {e}")
    st["parse_errors"] = parse_errors
    if parse_errors:
        lines.append(f"(разбор пропущен для {parse_errors} файл(ов) из-за ошибок)")
    if docs:
        from ecodoc.intake import classify
        lines.append("")
        try:
            lines.append(classify.render(docs))
            st["files"] = []
            for d in docs:
                c = classify.classify(d)
                st["files"].append({"file": d.path.name, "doc_type": c.doc_type,
                                    "data": c.data, "forms": list(c.forms),
                                    "kind": getattr(c, "kind", ""),
                                    "project": bool(getattr(c, "project", False))})
        except Exception as e:
            lines.append(f"✖ распределение не выполнено: {e}")
    # таблицы отходов ООС/ПНООЛР — детерминированно, без ИИ (ИИ на томе в
    # сотни страниц упирается в лимиты облака; см. parsers/oos_tables)
    lines += _oos_tables_pass(docs, ctx, scope, struct=st)
    # грунт по инженерно-экологическим изысканиям → extra.soil (ПЛ-90, без ИИ)
    lines += _survey_soil_pass(docs, ctx, scope, struct=st)
    # водный раздел ООС и договоры на отходы — тоже по тексту, до ИИ (этап 1)
    lines += _oos_water_pass(docs, ctx, scope)
    # результаты расчёта рассеивания из текста ООС → extra.oos_dispersion (ЗБ-9)
    lines += _oos_dispersion_pass(docs, ctx, scope)
    lines += _waste_contracts_pass(docs, ctx, scope)
    lines.append("")
    lines.append(extractor.summary(ctx))

    # 3. ИИ-анализ (семантика: акты, массы, протоколы) — по флагу
    ai_failed: set = set()
    rep = None
    if use_ai and docs:
        from ecodoc.ai.analyzer import analyze_docs
        rep = analyze_docs(docs, ctx, scope=scope, sink=sink)
        ai_failed = rep.failed_files
        try:
            _town_one_side_doubts(rep)  # пункт внутри города назван у одного адреса — сомнение
        except Exception as e:          # noqa: BLE001 — пометка отчёта не рушит приём, но не молча
            rep.errors.append(f"сверка адресов площадки не выполнена — {e}")
        lines.append("")
        lines.append(rep.render())
        st["ai"] = rep.sections()
        st["model"] = {"used": rep.used_model, "configured": rep.configured,
                       # Х-318: модели по фрагментам «провайдер/модель» → число
                       # разобранных фрагментов (ExtractionReport.used_models);
                       # «used» — модель большинства, как прежде
                       "used_models": dict(getattr(rep, "used_models", None) or {}),
                       # ПЛ-68 (зона B10): какие модели не ответили и почему
                       "skipped": rep.skipped_summary() if hasattr(rep, "skipped_summary") else []}
        st["ai_errors"] = list(rep.errors)[:20]
        # ПЛ-44 (P6-36 п. 2): фрагменты, которые ИИ не обработал, — пометка
        # «⚠ ОТЧЁТ ПРИЁМА НЕПОЛНЫЙ …» ПЕРВОЙ строкой всего отчёта (раньше —
        # только строки «✖ …» в конце блока ИИ, отчёт выглядел полным)
        incomplete = incomplete_summary(getattr(rep, "unprocessed", None))
        if incomplete:
            st["incomplete"] = incomplete
            lines.insert(0, incomplete_line(incomplete))
    # ПЛ-232: запись, которую этот приём (ИИ, перестановка стадий) сделал
    # повтором уже записанного источника, — тоже в одну
    if scope in ("all", "air"):
        lines += _source_dups_pass(ctx, st)
    st.pop("_source_dup_seen", None)
    # Х-97: сомнения таблиц ООС (обращение, получатель, количество, коды, марки
    # техники) — в разделы окна приёма, в счётчик «проверьте N»; ИИ пишет
    # st["ai"] целиком, поэтому — после него. ПЛ-232: сомнения по повторным
    # записям источников — так же (раздел «Выбросы»)
    for d in (st.get("oos_doubts") or []) + (st.get(SOURCE_DOUBTS_KEY) or []) + (st.get("soil_doubts") or []):
        b = st.setdefault("ai", {}).setdefault(d.get("section") or "Отходы", {})
        for k in ("accepted", "conflicts", "rejected", "doubts"):
            b.setdefault(k, [])
        b["doubts"].append({k: d.get(k, "") for k in ("field", "value", "reason", "src")})

    # 3.5 СНИМКИ ЛИСТОВ-ИСТОЧНИКОВ — строго до удаления исходников (шаг 5):
    #     сохраняем картинку только тех листов, где что-то нашлось.
    if in_workspace and docs:
        lines += _snap_sources(docs, rep, ctx, org, site)
        _stamp_batches(stored, org, site)
        _cache_texts(docs, org, site)
        lines += _finish_candidates(sink, ctx, org, site, struct=st, docs=docs)
        lines += foreign_doc_lines(ctx, docs)       # кадастр объекта уже известен
    if docs:
        # объекты слиты (парсер, ИИ, кандидаты) — у объекта с адресом и без
        # ОКТМО код подбирается по адресу (пометка «подтвердите»); адрес без
        # округа — по документам партии и кэшу текстов площадки (пачка 6-H)
        lines += autopick_oktmo_lines(
            ctx, struct=st, docs=docs,
            site_dir=workspace.site_dir(org, site) if in_workspace else None)

    # 4. контроль полноты: чего не хватает и что донести
    target_forms = forms or list(requirements.REQUIREMENTS)
    unknown = [f for f in target_forms if f not in requirements.REQUIREMENTS]
    target_forms = [f for f in target_forms if f in requirements.REQUIREMENTS]
    lines.append("")
    lines.append("── Полнота данных по формам ──")
    for f in unknown:
        lines.append(f"  ✖ неизвестная форма «{f}» — список: python -m ecodoc list")
    need_docs: list[str] = []
    st["forms"] = []
    for form in target_forms:
        missing, docs_hint = requirements.check(ctx, form)
        st["forms"].append({"form": form, "missing": list(missing), "ok": not missing})
        if missing:
            lines.append(f"  ○ {form}: не хватает — {', '.join(missing)}")
            need_docs.extend(docs_hint)
        else:
            lines.append(f"  ✓ {form}: данных достаточно, можно генерировать")
    st["need_docs"] = list(dict.fromkeys(need_docs))
    if need_docs:
        lines.append("")
        lines.append("── Какие документы ещё нужны ──")
        for d in dict.fromkeys(need_docs):
            lines.append(f"  • {d}")

    if in_workspace:
        # ЗБ-56 (зона B6): сведения сверки реквизитов организации — в саму базу
        # (extra.org_evidence: ИНН документов-источников, «рядом со своим / чужим
        # ИНН», значения карточки реквизитов), пока тексты партии в кэше площадки:
        # страж реквизитов сверяет по ним и там, где текстов нет
        try:
            from ecodoc.core import org_guard
            org_guard.remember_evidence(ctx, workspace.site_dir(org, site))
        except Exception:
            pass
        workspace.save_context(org, site, ctx)
        lines.append(f"\nКонтекст сохранён: {workspace.site_dir(org, site) / 'context.json'}")
        # исходники не храним в папке программы — данные уже в базе (context.json).
        # Удаляем ТОЛЬКО обработанные в этом вызове файлы: GUI анализирует
        # чанками по 40, и чистка всего каталога стёрла бы ещё не
        # проанализированные файлы следующих чанков.
        if not keep_sources:
            # Удаляем только то, что РЕАЛЬНО обработано. В приёме остаются:
            #   • файлы, которые ИИ не проанализировал (провайдер упал);
            #   • файлы, которые вообще не удалось прочитать (нет OCR, битые,
            #     неизвестный формат) — иначе единственный экземпляр документа
            #     исчезал, а из него ничего не извлекли;
            #   • сканы, которые FineReader не распознал (не успел, отказ по
            #     отрицательному кэшу, сбой) и которые вместо него прочитал
            #     Tesseract (ревизия В12; ревью X1, R3): иначе обещанный в
            #     отчёте повтор FineReader'а невозможен — исходник удалён, а
            #     повторная загрузка того же файла — «дубль … разобран ранее».
            #   • ПЛ-43 (P6-35 шаг 1): исходник протоколов лаборатории, из
            #     которого в базе есть записи extra.lab_results (состав/КХА,
            #     биотест), — нужен для комплекта паспорта (листы протокола,
            #     акта приёмки проб и результата расчёта подшиваются к
            #     паспорту); в реестре приёма строка с kept = «lab»: «Проверка
            #     данных» не считает его «не разобранным».
            unread_names = {n for names in unread.values() for n in names}
            ocr_retry = {d.path.name: d.ocr_retry for d in docs
                         if getattr(d, "ocr_retry", None) and not getattr(d, "from_cache", False)}
            stored_names = {p.name for p in stored}
            kept_lab = sorted(n_ for n_ in _lab_source_names(ctx, docs, stored_names)
                              if n_ not in ai_failed and n_ not in unread_names and n_ not in ocr_retry)
            skip = set(ai_failed) | unread_names | set(ocr_retry) | set(kept_lab)
            analyzed = [p.name for p in stored if p.name not in skip]
            att_dir = workspace.site_dir(org, site) / "attachments"
            n = _purge_sources(att_dir, analyzed)
            # признак «оставлен для комплекта» — у оставленных файлов партии;
            # оставленный по другой причине (ИИ, OCR, нечитаемый) его теряет.
            # ПЛ-44: листы, которые ИИ не обработал, — в строку реестра
            # (ai_missing_pages: [[a, b], …], [] — документ целиком;
            # ai_missing_reason), чтобы «Проверка данных» назвала их и после
            # перезапуска программы; обработан полностью — поля снимаются
            missing = {f["file"]: f for f in (st.get("incomplete") or {}).get("files") or []}
            _mark_registry(att_dir, {n_: {"kept": KEPT_LAB if n_ in kept_lab else None,
                                          "ai_missing_pages": missing[n_]["pages"] if n_ in missing else None,
                                          "ai_missing_reason": missing[n_]["reason"] if n_ in missing else None}
                                     for n_ in stored_names if n_ not in analyzed})
            st["deleted"] = n
            st["kept_ai_failed"] = sorted(ai_failed)
            st["kept_unread"] = sorted(unread_names)
            kept_ocr = sorted(n_ for n_ in ocr_retry if n_ in stored_names
                              and n_ not in ai_failed and n_ not in unread_names)
            st["kept_ocr_retry"] = kept_ocr
            st["kept_lab"] = kept_lab
            if n:
                lines.append(f"Исходные файлы не сохранены (обработано и удалено: {n}) — "
                             "данные извлечены в базу context.json.")
            if kept_lab:
                sample = ", ".join(kept_lab[:3]) + (" …" if len(kept_lab) > 3 else "")
                lines.append(f"Оставлены в приёме {len(kept_lab)} файл(ов) лаборатории ({sample}) — "
                             f"{KEPT_LAB_WHY}.")
            if ai_failed:
                kept = sorted(ai_failed)
                sample = ", ".join(kept[:3]) + (" …" if len(kept) > 3 else "")
                lines.append(f"⚠ Оставлены в приёме {len(kept)} файл(ов), которые ИИ "
                             f"не проанализировал ({sample}) — когда ИИ станет доступен, "
                             "нажмите «Анализ» ещё раз.")
            if unread_names:
                kept = sorted(unread_names)
                sample = ", ".join(kept[:3]) + (" …" if len(kept) > 3 else "")
                lines.append(f"⚠ Оставлены в приёме {len(kept)} нечитаемых файл(ов) "
                             f"({sample}) — из них ничего не извлечено, файлы "
                             "сохранены, чтобы не потерять единственный экземпляр.")
            if kept_ocr:
                from ecodoc.parsers.ocr_finereader import retry_text
                when = {n_: retry_text(ocr_retry[n_]) for n_ in kept_ocr}
                sample = "; ".join(f"{n_} — повтор FineReader'а {when[n_]}"
                                   for n_ in kept_ocr[:3]) + (" …" if len(kept_ocr) > 3 else "")
                lines.append(f"⚠ Оставлены в приёме {len(kept_ocr)} скан(ов), которые FineReader "
                             f"не распознал — текст взят Tesseract'ом ({sample}): «Повторить "
                             "анализ» в ЗАГРУЗКЕ или повторная загрузка файла запустит FineReader "
                             "снова"
                             + ("; раньше срока — Сервис → «Распознавание сканов» → «Сбросить отказы»"
                                if any(w.startswith("не раньше") for w in when.values()) else "")
                             + ".")
    return "\n".join(lines)


# ── ПЛ-44 (волна ЗП-1, зона B9; P6-36 п. 2): отчёт приёма неполный ──────────
INCOMPLETE_HEAD = "⚠ ОТЧЁТ ПРИЁМА НЕПОЛНЫЙ"
INCOMPLETE_TAIL = ("данные этих листов в базу не попали; когда ИИ станет доступен, нажмите "
                   "«Анализ» ещё раз")


def _pages_label(ranges) -> str:
    """[[216, 228], [5, 5]] → «листы 216–228, 5»; один лист — «лист 5»; [] — «»."""
    parts = []
    for r in ranges or []:
        try:
            a, b = int(r[0]), int(r[1])
        except (TypeError, ValueError, IndexError):
            continue
        parts.append(f"{a}" if a == b else f"{a}–{b}")
    if not parts:
        return ""
    return ("лист " if len(parts) == 1 and "–" not in parts[0] else "листы ") + ", ".join(parts)


def incomplete_summary(unprocessed) -> dict:
    """ExtractionReport.unprocessed (зона B10: {file, pages (a, b) | None,
    kind, reason, models}) → {fragments, files: [{file, pages: [[a, b], …],
    kind, reason}]} по файлам в порядке появления; pages [] — документ
    целиком (ИИ не настроен). {} — ИИ обработал всё."""
    items = [u for u in (unprocessed or []) if isinstance(u, dict)]
    if not items:
        return {}
    files: dict[str, dict] = {}
    for u in items:
        f = files.setdefault(str(u.get("file") or "—"),
                             {"file": str(u.get("file") or "—"), "pages": [], "kinds": [], "reasons": [],
                              "whole": False})
        pg = u.get("pages")
        if pg:
            try:
                f["pages"].append([int(pg[0]), int(pg[1])])
            except (TypeError, ValueError, IndexError):
                f["whole"] = True
        else:
            f["whole"] = True
        for k, v in (("kinds", u.get("kind")), ("reasons", u.get("reason"))):
            if v and str(v) not in f[k]:
                f[k].append(str(v))
    out = []
    for f in files.values():
        out.append({"file": f["file"], "pages": [] if f["whole"] else sorted(f["pages"]),
                    "kind": "; ".join(f["kinds"]), "reason": "; ".join(f["reasons"]) or "ИИ не ответил"})
    return {"fragments": len(items), "files": out}


def incomplete_line(inc: dict) -> str:
    """Первая строка отчёта приёма: «⚠ ОТЧЁТ ПРИЁМА НЕПОЛНЫЙ: ИИ не обработал K
    фрагм. в M файл.: <файл> (листы a–b, c–d) — <причина>; … — данные этих
    листов в базу не попали; когда ИИ станет доступен, нажмите «Анализ» ещё
    раз»."""
    parts = []
    for f in inc.get("files") or []:
        where = _pages_label(f.get("pages"))
        parts.append(f"{f['file']} ({where or 'документ целиком'}) — {f.get('reason') or 'ИИ не ответил'}")
    return (f"{INCOMPLETE_HEAD}: ИИ не обработал {inc.get('fragments', 0)} фрагм. в "
            f"{len(inc.get('files') or [])} файл.: " + "; ".join(parts) + f" — {INCOMPLETE_TAIL}")


def _batch_doc_shas(docs, site_dir) -> dict[str, set]:
    """Имя файла → sha1 документов ЭТОЙ партии с этим именем (ПЛ-204):
    документ из кэша текстов знает свой sha1 (analyze_stored), у исходника —
    строка реестра приёма (intake.json ещё не вычищен) или sha1 байтов."""
    out: dict[str, set] = {}
    reg, _s, _n = _load_registry(Path(site_dir) / "attachments")
    reg_sha = {r.get("file"): str(r.get("sha1") or "") for r in reg}
    for d in docs or []:
        name = Path(getattr(d, "path", "") or "").name
        if not name:
            continue
        sha = getattr(d, "sha1", "") if getattr(d, "from_cache", False) else ""
        sha = sha if isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha or "") else ""
        if not sha:
            sha = reg_sha.get(name) or ""
        if not sha:
            try:
                sha = _sha1(d.path) if Path(d.path).is_file() else ""
            except OSError:
                sha = ""
        out.setdefault(name, set()).add(sha)
    return out


def _finish_candidates(sink, ctx: ReportContext, org: str, site: str,
                       struct: dict | None = None, docs=None) -> list[str]:
    """Свести находки: бесспорное записать в базу, спорное вынести на выбор.

    docs — документы партии: по ним кандидату проставляется sha1 ЕГО документа
    (ПЛ-204)."""
    from ecodoc.intake import crosscheck, sources
    if sink is None or sink.store is None:
        return []
    st: dict = struct if struct is not None else {}
    site_dir = workspace.site_dir(org, site)
    # проставить кандидатам sha1 документа — по нему открывается скан листа и
    # по нему «удалить файл» убирает данные ТОЛЬКО своего документа (ПЛ-204).
    # Было: имя → sha1 последней записи реестра с этим именем — кандидаты
    # «акт отходов 2 кв 26.docx» (объект Б, два документа под одним именем)
    # первого документа получали sha1 второго. Стало: sha1 документа этой
    # партии с этим именем; два документа партии под одним именем — sha1 не
    # ставится (чей кандидат, не определить); кандидат прежней партии — по
    # реестру, только если документ с этим именем в нём один
    batch = _batch_doc_shas(docs, site_dir) if docs is not None else {}
    named: dict[str, list] = {}
    for sha, rec in sources.load(site_dir)["docs"].items():
        if isinstance(rec, dict) and rec.get("file"):
            named.setdefault(rec["file"], []).append(sha)
    for c in sink.store.items:
        if c.doc or not c.file:
            continue
        own = batch.get(c.file)
        if own is not None:
            if len(own) == 1 and next(iter(own)):
                c.doc = next(iter(own))
            continue
        if len(named.get(c.file) or []) == 1:
            c.doc = named[c.file][0]
    _merge_same_ids(sink)
    groups = crosscheck.group(sink.store.items, ctx)
    applied = crosscheck.auto_apply(ctx, sink.store, groups)
    # ПЛ-48 (P8-55 шаг 2; функция — зона B10): у значений, записанных
    # автоприёмом прежних версий (принятый кандидат хранилища, источника в
    # ctx.provenance нет), — источник {src, page, quote, by, via: candidate};
    # по нему ОЧИСТКА (sanitize_sources, зона B14) отличает массу автоприёма
    # от введённой вручную. Ручной ввод не трогается (note_source)
    try:
        st["provenance_backfilled"] = crosscheck.backfill_provenance(ctx, sink.store)
    except Exception as e:                       # дозапись источника не рушит приём
        st["provenance_backfilled"] = 0
        st["provenance_backfill_error"] = str(e)[:200]
    sink.store.save()
    questions = [g for g in groups if g.is_question]
    files = _found_by_file(sink, groups, applied)
    try:
        from ecodoc.intake.insight import _section_of
        st["candidates"] = {
            "total": len(sink.store.items), "applied": len(applied),
            "questions": [{"key": g.key, "label": g.label, "hint": g.hint,
                           "section": _section_of(g.key),
                           "values": [{"value": v.get("value"), "docs": list(v.get("docs") or [])[:3]}
                                      for v in g.values[:4]]}
                          for g in questions[:60]],
            # по файлам этой партии: пришло = принято + требуют выбора + остальное
            "files": [{"file": f, "arrived": len(d["auto"]) + len(d["ask"]) + len(d["rest"]),
                       "auto": len(d["auto"]), "ask": len(d["ask"]), "rest": len(d["rest"])}
                      for f, d in files.items()]}
    except Exception:
        pass
    out = ["", "── Найденные данные ──"]
    out += _found_lines(files, len(sink.store.items), len(questions))
    if st.get("provenance_backfill_error"):
        out.append(f"  ✖ источник значений автоприёма прежних версий не дописан: "
                   f"{st['provenance_backfill_error']} — ОЧИСТКА сочтёт их введёнными вручную")
    gaps = crosscheck.lab_gaps(ctx)
    st["lab_gaps"] = list(gaps)
    if gaps:
        out.append("── Протоколы по классу опасности ──")
        # ПЛ-230 (волна ЗП-2, зона B9): все замечания (было — первые пять: шестое
        # пропадало из отчёта и из файла «приём_<дата>.txt»)
        out += [f"  ⚠ {g}" for g in gaps]
    return out


# блок «Найденные данные» (волна B, I2; передача T0 п. 5): прежде печатались
# только три числа, где N — накопленный размер хранилища candidates.json, а не
# «пришло в этом файле», принятые — числом, остаток — никак, и инвариант
# «пришло = принято + требуют выбора + отклонено/дубли/уже в базе» по блоку
# был недоказуем. Теперь — по файлам партии, каждый кандидат ровно в одной
# из трёх корзин, строка на кандидата (первые FOUND_SHOW + «… ещё K») и
# итог «N = A + B + C»; чекер _общее\проверка_c2.intake_report_checks сверяет
# числа со строками.
FOUND_SHOW = 8
FOUND_KIND = {"auto": "принято автоматически", "ask": "требуют выбора",
              "rest": "отклонено/дубли/уже в базе"}
FOUND_TOTAL = "итого по партии"


def _merge_same_ids(sink) -> int:
    """Слить записи хранилища с одинаковым Candidate.id.

    Разбор текста кладёт кандидата без sha документа (id по имени файла), а
    _finish_candidates проставляет doc уже после — id становится sha-ключом.
    При повторном приёме того же файла новый кандидат приходил под именем
    файла, со старой записью (под sha) не совпадал и ложился рядом: хранилище
    росло дублями (3 → 7 у карточки реквизитов), а «повтор из прежней партии»
    был невидим. После простановки doc их id равны — оставляем первую
    (прежнюю) запись: seen суммируется, цитата/лист — у первой непустой,
    решение пользователя не трогается, решение программы (REJECTED/ACCEPTED
    из extractor._sink_add) достаётся записи без решения, как и при
    совпадении id в Store.add. sink.added переводится на оставшиеся записи.
    Возвращает число слитых записей (волна B, I2)."""
    from ecodoc.intake.candidates import NEW
    keep: dict = {}
    merged: dict = {}
    for c in sink.store.items:
        k = keep.get(c.id)
        if k is None:
            keep[c.id] = c
            continue
        k.seen += c.seen
        if not k.quote and c.quote:
            k.quote, k.page, k.exact = c.quote, c.page, c.exact
        if k.state == NEW and c.state != NEW:
            k.state, k.reason = c.state, c.reason
        merged[id(c)] = k
    if merged:
        sink.store.items = list(keep.values())
        sink.added = [merged.get(id(c), c) for c in sink.added]
    return len(merged)


def _found_rest_reason(c, g, existed_before: bool) -> str:
    """Почему кандидат этой партии не принят и не вынесен на выбор."""
    from ecodoc.intake import crosscheck
    from ecodoc.intake.candidates import ACCEPTED, MANUAL, REJECTED, _norm_value
    again = " (повтор из прежней партии)" if existed_before else ""
    if c.state == REJECTED:
        return "отклонено: " + (c.reason or "решение пользователя во вкладке ЗАГРУЗКА") + again
    if c.state in (ACCEPTED, MANUAL):
        return "уже в базе — принято ранее" + again
    if g is not None and g.current and _norm_value(c.key, g.current) == _norm_value(c.key, c.value):
        return "уже в базе — то же значение" + again
    if g is not None and crosscheck._is_critical(g.key):
        return "ключевой реквизит — подтвердите вручную (ЗАГРУЗКА → «что взять в базу»)" + again
    return ("в базу не записано (поле не найдено или значение не подходит) — "
            "ЗАГРУЗКА → «что взять в базу»") + again


def _found_by_file(sink, groups, applied) -> dict:
    """Кандидаты ЭТОЙ партии (sink.added, без повторов одного кандидата) по
    файлам, каждый ровно в одной корзине: auto — записан в базу сейчас
    (crosscheck.auto_apply), ask — его группа на выборе (конфликт значений /
    сомнение в единицах), rest — остальное с причиной (_found_rest_reason).
    «Повтор из прежней партии» — кандидат уже лежал в хранилище до этого
    приёма: Store.add считает повторы в seen, и в этой партии он добавлен
    меньше раз, чем видели всего."""
    from collections import Counter
    from ecodoc.intake.candidates import REJECTED
    by_key = {g.key: g for g in groups}
    applied_ids = {cid for g in groups if g.key in applied for cid in g.values[0]["ids"]}
    seen_now = Counter(c.id for c in sink.added)
    out: dict[str, dict] = {}
    done: set[str] = set()
    for c in sink.added:
        if c.id in done:
            continue
        done.add(c.id)
        slot = out.setdefault(c.file or "(без файла)", {"auto": [], "ask": [], "rest": []})
        g = by_key.get(c.key)
        if c.id in applied_ids:
            slot["auto"].append(c)
        elif c.state != REJECTED and g is not None and g.is_question:
            # отклонённый программой кандидат (реквизит рядом с чужим ИНН) в
            # группу не входит (crosscheck.group его пропускает) — ему место в
            # «отклонено» с причиной, даже когда остальные значения поля спорят
            slot["ask"].append((c, g))
        else:
            slot["rest"].append((c, _found_rest_reason(c, g, c.seen > seen_now[c.id])))
    return out


def _found_lines(files: dict, store_total: int, questions_total: int) -> list[str]:
    """Строки блока «Найденные данные» по _found_by_file + итог партии."""
    def more(out, n, kind):
        if n > FOUND_SHOW:
            out.append(f"      … ещё {n - FOUND_SHOW} {FOUND_KIND[kind]} — вкладка ЗАГРУЗКА → «что взять в базу»")

    out: list[str] = []
    tot = {"auto": 0, "ask": 0, "rest": 0}
    for f, d in files.items():
        n = len(d["auto"]) + len(d["ask"]) + len(d["rest"])
        for k in tot:
            tot[k] += len(d[k])
        out.append(f"  ▪ {f}: пришло {n} = {FOUND_KIND['auto']} {len(d['auto'])} + "
                   f"{FOUND_KIND['ask']} {len(d['ask'])} + {FOUND_KIND['rest']} {len(d['rest'])}")
        for c in d["auto"][:FOUND_SHOW]:
            out.append(f"      ✓ {c.label or c.key} → {str(c.value)[:80]}"
                       + (f" (лист {c.page})" if c.page else ""))
        more(out, len(d["auto"]), "auto")
        for c, g in d["ask"][:FOUND_SHOW]:
            variants = " / ".join(f"{v['value']} ({', '.join(v['docs'][:2]) or 'без файла'})"
                                  for v in g.values[:3])
            out.append(f"      ⚖ {g.label} = {str(c.value)[:60]} — выбор: {variants}"
                       + (f"; {g.hint}" if g.hint else ""))
        more(out, len(d["ask"]), "ask")
        for c, why in d["rest"][:FOUND_SHOW]:
            out.append(f"      ✖ {c.label or c.key} = {str(c.value)[:60]} — {why}")
        more(out, len(d["rest"]), "rest")
    n_all = sum(tot.values())
    out.append(f"  {FOUND_TOTAL}: пришло {n_all} = {FOUND_KIND['auto']} {tot['auto']} + "
               f"{FOUND_KIND['ask']} {tot['ask']} + {FOUND_KIND['rest']} {tot['rest']}; "
               f"в хранилище площадки {store_total} значений, ждут выбора {questions_total} групп"
               " — вкладка ЗАГРУЗКА → «что взять в базу»")
    return out


def _qty_doubt_value(r: dict) -> str:
    """Строка таблицы ООС для сомнения о количестве (ПЛ-47): код, стадия,
    таблица, лист и что записано в графы «м³» / «т»."""
    code = str(r.get("fkko") or "")
    shown = (f"{code[0]} {code[1:3]} {code[3:6]} {code[6:8]} {code[8:10]} {code[10]}"
             if len(code) == 11 and code.isdigit() else code or "—")
    where = ", ".join(x for x in (str(r.get("stage") or ""),
                                  f"табл. {r['table']}" if r.get("table") else "",
                                  f"лист {r['page']}" if r.get("page") else "") if x)
    return (f"{shown}" + (f" ({where})" if where else "")
            + f": записано м³ «{r.get('volume_m3') or '—'}», т «{r.get('mass_t') or '—'}»")


OOS_DOUBTS_KEY = "oos_doubts"
# Х-97 (волна ЗП-2, зона B9): сомнения прохода таблиц ООС — в базе (extra.
# oos_doubts), чтобы «Проверка данных» (insight.oos_doubt_issues) их видела и
# после приёма. Вид сомнения → раздел окна приёма.
OOS_DOUBT_SECTION = {"code": "Отходы", "qty": "Отходы", "handling": "Отходы", "receiver": "Отходы",
                     "sites": "Отходы", "merge": "Отходы", "machinery_brand": "Выбросы",
                     "machinery_doc": "Выбросы"}


def _keep_oos_doubts(ctx: ReportContext, file: str, sha: str, items: list[dict]) -> None:
    """Сомнения прохода таблиц ООС одного документа → extra.oos_doubts.
    Прежние сомнения ЭТОГО документа заменяются свежими (повторный приём не
    копит повторы; исправленное в проекте исчезает): документ — по sha1, а
    если sha1 у записи или у документа нет — по имени файла (как у техники,
    ЗБ-112). Сомнения других документов не трогаются."""
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    old = ctx.extra.get(OOS_DOUBTS_KEY)
    old = old if isinstance(old, list) else []

    def mine(x) -> bool:
        if not isinstance(x, dict):
            return False
        if sha and x.get("doc"):
            return x.get("doc") == sha
        return _src_file(x.get("_src")) == file

    kept = [x for x in old if not mine(x)]
    fresh = [dict(d, _src=file, **({"doc": sha} if sha else {})) for d in items]
    if kept or fresh:
        ctx.extra[OOS_DOUBTS_KEY] = kept + fresh
    elif OOS_DOUBTS_KEY in ctx.extra:
        ctx.extra[OOS_DOUBTS_KEY] = []


def _oos_tables_pass(docs, ctx: ReportContext, scope: str, struct: dict | None = None) -> list[str]:
    """Сводные таблицы отходов из ООС/ПНООЛР → extra.oos_wastes (нормативы
    т/год, м³, плотность по стадиям) — по тексту страниц, без ИИ.

    struct — структура приёма: st["oos_doubts"] — все сомнения прохода
    ({section, field, value, reason, src}), _analyze кладёт их в раздел окна
    («проверьте N»); те же сомнения — в extra.oos_doubts (Х-97)."""
    if scope not in ("all", "waste", "acts", "passports", "other"):
        return []
    from ecodoc.ai.analyzer import ExtractionReport, _merge_accumulation_sites, _merge_oos_wastes
    from ecodoc.parsers import oos_tables
    st_all: dict = struct if struct is not None else {}
    out: list[str] = []
    found_doubts: list[dict] = []        # сомнения всех документов прохода → st["oos_doubts"]
    mach_docs: dict[str, list] = {}       # имя файла → [(sha1, ключи машин)] документов этого приёма
    for doc in docs:
        try:
            if not oos_tables.is_project_doc(doc):
                continue
            rows = oos_tables.extract(doc)
            mach = oos_tables.extract_machinery(doc)
            # перечень отходов с шапкой, из которого не прочитано ни одной строки
            # (код в ячейке наименования и т. п.) — сомнение приёма, не тишина
            tab_doubts = oos_tables.table_doubts(doc)
            if not rows and not mach and not tab_doubts:
                continue
            if not isinstance(ctx.extra, dict):
                ctx.extra = {}
            try:        # sha1 байтов исходника; у документа из кэша текстов — doc.sha1 (Х-22)
                sha = _reocr_doc_sha(doc, None)
            except Exception:
                sha = ""
            # Х-97: сомнения документа — строкой «⚠» отчёта И записью (раньше
            # rep.doubts локального отчёта никуда не уходил, а сомнения по
            # обращению и получателю не печатались вовсе)
            doubts: list[dict] = []

            def doubt(kind: str, field: str, value: str, reason: str, page=0, **more) -> None:
                d = {"kind": kind, "field": field, "value": str(value or ""), "reason": str(reason or ""),
                     "page": int(page or 0) if str(page or "").isdigit() else 0}
                d.update({k: v for k, v in more.items() if v not in (None, "", [])})
                doubts.append(d)
            if rows:
                rep = ExtractionReport()
                _merge_oos_wastes(ctx, {"oos_wastes": rows}, f"{doc.path.name} (таблицы)", rep)
                st = {}
                for r in rows:
                    st[r["stage"]] = st.get(r["stage"], 0) + 1
                n_recv = sum(1 for r in rows if r.get("receiver"))
                n_hand = sum(1 for r in rows if r.get("handling"))
                out.append(f"  ✓ {doc.path.name}: таблицы отходов ООС — "
                           + ", ".join(f"{k}: {v}" for k, v in st.items())
                           + (f"; обращение у {n_hand}, получатель у {n_recv}" if n_hand or n_recv else "")
                           + (f"; отклонено {len(rep.rejected)}" if rep.rejected else ""))
                # ПЛ-230 (Х-74): ВСЕ отказы (было — первые пять: шестая и следующие
                # отклонённые строки пропадали из отчёта; «принято + отклонено +
                # сомнения = пришло»). Отчёт — он же файл приёма (gui/server
                # _save_report «приём_<дата>.txt»)
                for r in rep.rejected:
                    out.append(f"      ✖ {r.value}: {r.reason}")
                # вопрос слияния строк («эксплуатационные отходы — добавлять ли в
                # перечень») раньше оставался в локальном отчёте; это вопрос, а не
                # сомнение в прочитанном, — строкой «▸» (позиция oos_stage «Проверки
                # данных» задаёт его по каждой строке)
                for d in rep.doubts:
                    out.append(f"      ▸ {d.field}: {d.value} — {d.reason}")
                # К8 (волна A, B2): один отход — разные коды внутри ООС — в сомнения
                # приёма, не молча (принято + отклонено + сомнения = пришло). Места
                # накопления (отход взят по тексту расчёта / код не выбран / место
                # без перечня) — ниже, из отчёта _merge_accumulation_sites: текст
                # согласован с тем, что ушло в базу (ревью ЗА-8, ЗА-21: строка
                # oos_tables «в базу взят код таблицы» печаталась при пустом коде).
                # Слияние волны B (I2) и ветки ЗА-1 (06.11.2026): строки таблиц (rows)
                # передаются в разбор мест, документ второй раз не разбирается.
                for c in oos_tables.code_conflicts(doc, rows):
                    d = oos_tables.conflict_text(c)
                    out.append(f"      ⚠ {d}")
                    doubt("code", "код ФККО в ООС", d[:80], d)
                # ПЛ-47 (P6-25 п. 4; разбор — зона B13, oos_tables ПЛ-12): количество
                # в строке таблицы прочитано не полностью (одна графа из двух, малое
                # целое — номер строки или объём?) — в сомнения приёма и строкой «⚠»,
                # не молча; значение в базе — как прочитано
                for r in rows:
                    if r.get("qty_doubt"):
                        what = _qty_doubt_value(r)
                        out.append(f"      ⚠ количество в ООС: {what} — {r['qty_doubt']}")
                        doubt("qty", "количество в ООС", what, r["qty_doubt"], r.get("page"),
                              fkko=str(r.get("fkko") or ""), stage=str(r.get("stage") or ""),
                              volume_m3=str(r.get("volume_m3") or ""), mass_t=str(r.get("mass_t") or ""))
                # Х-97: сомнения проекта по обращению (матрица «Мероприятия по
                # обращению»: имя на одной строке, количество на другой — ПЛ-11) и по
                # получателю (назван для одного вида отходов; стадия абзаца не
                # определена) — раньше не печатались вовсе. matrix_handling при
                # повторном вызове ничего не меняет (сетка из кэша)
                hand = list(oos_tables.handling_doubts(rows))
                for d in oos_tables.matrix_handling(doc, rows):
                    if d not in hand:
                        hand.append(d)
                for d in hand:
                    mine = [r for r in rows if r.get("handling_doubt") == d]
                    codes = sorted({str(r.get("fkko") or "") for r in mine} - {""})
                    stages = sorted({str(r.get("stage") or "") for r in mine} - {""})
                    out.append(f"      ⚠ обращение в ООС: {d}")
                    doubt("handling", "обращение в ООС", ", ".join(codes) or "—", d, fkko=codes,
                          stage=stages[0] if len(stages) == 1 else "")
                recv_doubts = list(dict.fromkeys(oos_tables.extract_receivers(doc, rows).get("doubts") or []))
                for d in recv_doubts:
                    out.append(f"      ⚠ получатель в ООС: {d}")
                    doubt("receiver", "получатель в ООС", "", d)
                # общий получатель из абзаца после таблицы (объект В: полигон
                # ЗАО «Полигон», ГРОРО …) — сохраняется и показывается; строкам
                # его проставляет разбор (extract_receivers, ПЛ-11) — сколько
                # строк его получили, а не «не проставлен» (Х-97 п. 2)
                note = oos_tables.extract_receivers_note(doc)
                if note and note.get("receiver"):
                    note = dict(note, src=doc.path.name)
                    if ctx.extra.get("oos_receiver_note") != note:
                        ctx.extra["oos_receiver_note"] = note
                    n_note = sum(1 for r in rows if str(r.get("receiver") or "") == str(note["receiver"]))
                    head = (f"получатель по тексту ООС (лист {note['page']}): {note['receiver']}"
                            + (f", ГРОРО {note['groro']}" if note.get("groro") else ""))
                    if n_note:
                        out.append(f"      ▸ {head} — проставлен у {n_note} строк")
                    else:
                        out.append(f"      ▸ {head} — строкам таблицы не проставлен")
                        if not recv_doubts:
                            why = ("назван в тексте ООС, но ни одной строке таблицы не проставлен: по тексту "
                                   "не определить, каких отходов он касается — уточните")
                            out.append(f"      ⚠ получатель в ООС: {note['receiver']} — {why}")
                            doubt("receiver", "получатель в ООС", note["receiver"], why, note.get("page"))
                # места накопления (МВНО) — этап 1, П4
                sites = oos_tables.extract_accumulation_sites(doc, rows)
                if sites:
                    rep2 = ExtractionReport()
                    n = _merge_accumulation_sites(ctx, {"accumulation_sites": sites},
                                                  f"{doc.path.name} (МВНО)", rep2)
                    # сомнения по местам — из того же отчёта, что решал, что идёт в
                    # базу (раньше rep2 выбрасывался — ЗА-21); они же — в сомнения
                    # приёма (волна B, I2: одно сомнение — одна запись и одна строка)
                    for d in rep2.doubts:
                        out.append(f"      ⚠ {d.field}: {d.value} — {d.reason}")
                        doubt("sites", d.field, d.value, d.reason)
                    out.append(f"  ✓ {doc.path.name}: мест накопления (МВНО) — {len(sites)}"
                               + (f", новых {n}" if n != len(sites) else "")
                               + ": " + "; ".join(
                                   f"№{s['number']} {s['kind'] or 'место'}"
                                   + (f" {s['volume_m3']} м³" if s["volume_m3"] else "") for s in sites[:8]))
                    for a_ in rep2.accepted:          # что ушло в базу по каждому месту
                        out.append(f"      ✓ {a_.field}: {a_.value}")
                    for r in rep2.rejected:
                        out.append(f"      ✖ {r.field}: {str(r.value)[:80]} — {r.reason}")
            for d in tab_doubts:
                out.append(f"      ⚠ таблица отходов в ООС ({doc.path.name}): {d}")
                doubt("qty", "таблица отходов в ООС", "", d)
            # техника из распечаток расчёта выбросов (блоки АТП в ООС): сверка с
            # ведомостью ПОС (П14) и — когда ведомости ПОС нет — раздел II
            # программы ПЭК и инвентаризация (мост К5). ЗБ-112 (волна ЗБ, зона
            # B13): записи этого документа при повторном приёме заменяются
            # свежим разбором (раньше свежие добавлялись к прежним — разрезанные
            # по строкам ячейки названия остались бы в базе рядом с целыми);
            # что записано — строкой отчёта (раньше техника шла в базу молча).
            # Ревью ЗБ-112: «этот документ» — по sha1, а не по имени файла (два
            # разных тома «Раздел 8 ООС.pdf» из подпапок этапов; новая партия
            # под освободившимся именем; два sha1 с одним именем — Х-22): sha1
            # пишется в запись полем «doc», целиком заменяются только записи с
            # тем же sha1; прежние записи файла с тем же именем, чей документ
            # другой или неизвестен, остаются (свежая запись заменяет только ту
            # же машину) — и об этом строка «⚠».
            # ПЛ-231 п. 2 (Х-75 п. 2): техника берётся и из тома без таблиц отходов
            # (том-приложение с одними распечатками расчёта выбросов) — раньше
            # «if not rows: continue» стоял до разбора техники, и такой том не давал
            # ничего
            if mach:
                # второй документ с тем же именем в этом же приёме (и не тот же
                # sha1): машины, только что записанные первым, не заменяются —
                # только добавление
                earlier = mach_docs.setdefault(doc.path.name, [])
                others = set().union(*[keys for s, keys in earlier if not (sha and s == sha)])
                earlier.append((sha, {oos_tables.machine_key(m) for m in mach}))
                store, st = oos_tables.merge_machinery(ctx.extra.get("oos_machinery"), mach,
                                                       doc.path.name, sha, others=others)
                ctx.extra["oos_machinery"] = store
                pp = sorted({m["page"] for m in mach})
                out.append(f"  ✓ {doc.path.name}: техника из расчёта выбросов ООС (л. "
                           + ", ".join(str(p) for p in pp[:6]) + (" …" if len(pp) > 6 else "")
                           + f") — {len(mach)} ед. → extra.oos_machinery"
                           + (f", новых {st['new']}" if st["new"] != len(mach) else "")
                           + (f"; название исправлено у прежних записей: {st['renamed']} (тип и марка — "
                              "по словам графы «Марка», а не по строкам ячейки)" if st["renamed"] else "")
                           + (f"; {st['dup']} уже записаны из другого документа" if st["dup"] else "")
                           + (f"; прежних записей документа убрано: {st['dropped']}" if st["dropped"] else "")
                           + (f"; прежних записей с заведёнными полями оставлено: {st['kept']}"
                              if st["kept"] else "")
                           + ": " + "; ".join(f"{m['type']} {m['brand']}".strip() for m in mach[:8])
                           + (" …" if len(mach) > 8 else ""))
                if st["other"]:
                    why = (f"под этим именем файла в базе есть техника другого документа — записей: "
                           f"{st['other']}; они оставлены как есть ("
                           + ("второй документ с этим именем в одном приёме" if others
                              else "sha1 документов разные") + ")")
                    out.append(f"      ⚠ {doc.path.name}: {why}")
                    doubt("machinery_doc", "техника ООС", doc.path.name, why)
                if st["unsure"]:
                    why = (f"прежние записи файла с тем же именем оставлены: "
                           f"{len(st['unsure'])} — " + "; ".join(st["unsure"][:6])
                           + (" …" if len(st["unsure"]) > 6 else "")
                           + " — в этом разборе таких машин нет, а тот же это документ или другой том с тем "
                             "же именем, по записи не определить (sha1 документа "
                           + ("к прежней записи не записан" if sha else "не определён")
                           + "); проверьте перечень техники")
                    out.append(f"      ⚠ {doc.path.name}: {why}")
                    doubt("machinery_doc", "техника ООС", doc.path.name, why)
                # ЗБ-113 (часть приёма): марка, похожая на обрезанную («John De» при
                # «John Deere 750 J» в том же документе), записана как в источнике с
                # brand_doubt — строкой «⚠», не молча (марка не достраивается)
                for m in mach:
                    if m.get("brand_doubt"):
                        what = f"{m.get('type') or ''} «{m.get('brand') or ''}» (лист {m.get('page') or '—'})"
                        out.append(f"      ⚠ техника ООС: {what.strip()} — {m['brand_doubt']}")
                        doubt("machinery_brand", "техника ООС", what.strip(), m["brand_doubt"], m.get("page"),
                              type=str(m.get("type") or ""), brand=str(m.get("brand") or ""))
            _keep_oos_doubts(ctx, doc.path.name, sha, doubts)
            found_doubts += [{"section": OOS_DOUBT_SECTION.get(d["kind"], "Отходы"), "field": d["field"],
                              "value": d["value"], "reason": d["reason"], "src": doc.path.name}
                             for d in doubts]
        except Exception as e:                       # не рушить приём
            out.append(f"  ✖ таблицы ООС в {doc.path.name}: {e}")
    if found_doubts:
        st_all["oos_doubts"] = st_all.get("oos_doubts", []) + found_doubts
    if out:
        out.insert(0, "── Отходы по таблицам ООС/ПНООЛР ──")
    return out


def _is_survey(doc) -> bool:
    """Документ — отчёт об инженерно-экологических изысканиях (вид survey)."""
    from ecodoc.intake import classify
    try:
        return classify.classify(doc).kind == "survey"
    except Exception:
        return False


def _survey_soil_pass(docs, ctx: ReportContext, scope: str, struct: dict | None = None) -> list[str]:
    """ПЛ-90 шаг 1 (волна ЗП-5, зона SV): отчёт ИЭИ → ctx.extra["soil"] без ИИ
    (parsers/survey_soil): пробы грунта по глубинам, категория загрязнения по
    слоям, биотест грунта, протоколы почвы и радиации (Х-298). Строка отчёта
    «▸ <файл>: грунт по изысканиям <шифр> — проб N; слой 0–0,2 м: «…»; …;
    биотест № … — V класс»; таблица найдена, но строка не разобрана, ручная
    правка записи, изыскания из другого файла — сомнением (строкой «⚠» и в
    раздел «Отходы» окна приёма через struct["soil_doubts"]), не молча."""
    if scope not in ("all", "waste", "other") or not docs:
        return []
    from ecodoc.parsers import survey_soil
    out: list[str] = []
    n = 0
    doubts: list[dict] = []
    for doc in docs:
        if not _is_survey(doc):
            continue
        name = doc.path.name
        try:
            rec = survey_soil.extract(doc)
            if rec is None or survey_soil.is_empty(rec):
                # причина — по факту: сканы без текста только когда текста на листах почти нет;
                # таблица найдена, но не разобрана — её сомнения ниже
                found = list((rec or {}).get("doubts") or [])
                pages = [p for p in (getattr(doc, "pages", None) or [getattr(doc, "text", "") or ""])]
                chars = sum(len(re.sub(r"\s+", "", str(p or ""))) for p in pages)
                no_pdf = survey_soil.missing_pdf_doubt(rec)
                if no_pdf:
                    # разбор из кэша текстов без исходника: одна строка с настоящей
                    # причиной и одно сомнение (не «найдены, но не разобраны»); прежняя
                    # запись этого файла с пробами в базе не тронута — так и сказать
                    # (волна ЗП-7)
                    old = (ctx.extra or {}).get(survey_soil.SOIL_KEY) if isinstance(ctx.extra, dict) else None
                    if isinstance(old, dict) and (old.get("source") or {}).get("file") == name \
                            and old.get("samples"):
                        no_pdf += "; запись прежнего разбора сохранена"
                    others = [d for d in found if d != survey_soil.missing_pdf_doubt(rec)]
                    out.append(f"  ▸ {name}: изыскания — данные грунта не приняты: {no_pdf}")
                    out += [f"      ⚠ {d}" for d in others]
                    for r in [no_pdf] + others:
                        doubts.append({"section": "Отходы", "field": "грунт по изысканиям", "value": name,
                                       "reason": r, "src": name})
                    continue
                if found:
                    why = "таблицы проб найдены, но не разобраны — сверьте отчёт вручную"
                    reason = "в отчёте ИЭИ таблицы проб грунта найдены, но не разобраны"
                elif chars < 40 * max(1, len(pages)):
                    why = ("текста на листах почти нет (сканы без текста?) — распознайте документ и "
                           "примите снова")
                    reason = "в отчёте ИЭИ не найдено ни проб грунта, ни категорий загрязнения: текста почти нет"
                else:
                    why = (f"текст есть (листов {len(pages)}), но таблиц проб и категорий загрязнения в "
                           "знакомом виде нет — сверьте отчёт вручную")
                    reason = ("в отчёте ИЭИ не найдено таблиц проб грунта и категорий загрязнения в знакомом "
                              "виде (текст есть)")
                if found:
                    out.append(f"  ▸ {name}: изыскания — данные грунта не приняты: {why}")
                else:
                    out.append(f"  ▸ {name}: изыскания — таблиц проб грунта, категорий загрязнения по слоям, "
                               f"биотеста и протоколов грунта не найдено: {why}")
                out += [f"      ⚠ {d}" for d in found]
                for r in [reason] + found:
                    doubts.append({"section": "Отходы", "field": "грунт по изысканиям", "value": name,
                                   "reason": r, "src": name})
                continue
            res = survey_soil.merge_into(ctx, rec)
            if res["status"] == "kept":
                # повторный разбор без таблиц проб (вывод по слою из кэша текстов,
                # исходного PDF нет): запись прежнего разбора не тронута — одна
                # строка «не приняты» и ОДНО сомнение с настоящей причиной, как у
                # пустого разбора без PDF выше (волна ЗП-9, М7-30: были два
                # сомнения на одну причину и строка «▸ … проб 0; слой …», похожая
                # на принятые данные)
                no_pdf = survey_soil.missing_pdf_doubt(rec)
                main = (f"{no_pdf}; запись прежнего разбора сохранена" if no_pdf
                        else str(res.get("note") or "запись прежнего разбора сохранена"))
                others = [d for d in rec.get("doubts") or [] if d != no_pdf]
                out.append(f"  ▸ {name}: изыскания — данные грунта не приняты: {main}")
                out += [f"      ⚠ {d}" for d in others]
                for r in [main] + others:
                    doubts.append({"section": "Отходы", "field": "грунт по изысканиям", "value": name,
                                   "reason": r, "src": name})
                continue
            if res["status"] in ("added", "updated", "merged"):
                n += 1
            out += survey_soil.render_lines(rec, res)
            for d in ([res["note"]] if res.get("note") else []) + list(rec.get("doubts") or []):
                doubts.append({"section": "Отходы", "field": "грунт по изысканиям", "value": name,
                               "reason": d, "src": name})
        except Exception as e:                    # разбор ИЭИ не рушит приём
            out.append(f"  ✖ {name}: грунт по изысканиям не разобран ({str(e)[:120]})")
    if struct is not None:
        struct["survey_soil"] = n
        if doubts:
            struct.setdefault("soil_doubts", []).extend(doubts)
    if not out:
        return []
    return ["── Грунт по инженерно-экологическим изысканиям (ИЭИ) ──", *out, ""]


def _oos_water_pass(docs, ctx: ReportContext, scope: str) -> list[str]:
    """Водный раздел ООС (привозная вода, мойка колёс с оборотной системой,
    биотуалеты, ливневый сток, нет сброса/забора) → extra.water — по тексту,
    без ИИ; пустые поля остаются пустыми (этап 1, П12). Берётся только из
    ООС/ПНООЛР (не из ПОС: там свои решения, расходятся с ООС)."""
    if scope not in ("all", "water", "other"):
        return []
    from ecodoc.ai.analyzer import ExtractionReport, _merge_water
    from ecodoc.intake import classify
    from ecodoc.parsers import oos_tables, oos_water
    out: list[str] = []
    for doc in docs:
        try:
            if not oos_tables.is_project_doc(doc):
                continue
            kind = classify.classify(doc).kind
            if kind not in ("oos", "pnoolr"):
                continue
            w = oos_water.extract(doc)
            if not oos_water.has_data(w):
                continue
            rep = ExtractionReport()
            n = _merge_water(ctx, {"water": w}, f"{doc.path.name} (водный раздел)", rep)
            out += oos_water.render_lines(w, doc.path.name)
            if not n:
                out.append("      (все поля уже были заполнены — ничего не перезаписано)")
        except Exception as e:                       # не рушить приём
            out.append(f"  ✖ водный раздел в {doc.path.name}: {e}")
    if out:
        out.insert(0, "── Вода на площадке (по тексту ООС) ──")
    return out


def _oos_dispersion_pass(docs, ctx: ReportContext, scope: str) -> list[str]:
    """Таблицы «Максимальные приземные концентрации … в расчётных точках»
    (доли ПДК) из текста раздела ООС → extra.oos_dispersion — по тексту, без
    ИИ (parsers/oos_dispersion; волна ЗБ, зона B2, ЗБ-9: раньше результаты
    рассеивания в базу не писал никто, и проверка п. 9.1.2 программы ПЭК
    работала только при ручном вводе). Записи документа при повторном приёме
    заменяются (в том числе на пусто: таблицы в тексте больше нет или она
    теперь не берётся — прежние числа документа в базе не остаются), записи
    других документов и ручной ввод эколога (extra.ndv.dispersion_results) не
    трогаются; таблицы и строки, которые не разобрались, — в журнал приёма."""
    if scope not in ("all", "air", "other") or not isinstance(ctx.extra, dict):
        return []
    from ecodoc.parsers import oos_dispersion, oos_tables
    out: list[str] = []
    for doc in docs:
        try:
            if not oos_tables.is_project_doc(doc):
                continue
            notes: list[str] = []
            recs = oos_dispersion.extract(doc, notes)
            name = doc.path.name
            old = [r for r in (ctx.extra.get("oos_dispersion") or []) if isinstance(r, dict)]
            kept = [r for r in old if r.get("src") != name]
            # прежние записи этого документа убираются, только когда его текст
            # прочитан (без текста о таблице судить нельзя)
            stale = len(old) - len(kept) if (getattr(doc, "text", "") or "").strip() else 0
            if not recs and not notes and not stale:
                continue
            if recs or stale:
                ctx.extra["oos_dispersion"] = kept + recs
            for t in oos_dispersion.tables(recs):
                out.append(f"  ✓ {name} (лист {t['page']}): таблица {t['table']} — максимальные "
                           f"приземные концентрации, веществ {t['count']}"
                           + (f", {t['kind']}" if t["kind"] else ", доли ПДК (вид не назван)")
                           + {"без": ", без учёта фона",
                              "с": ", только с учётом фона — в проверку 0,1 ПДК не идёт"
                              }.get(t.get("bg") or "", ", о фоне не сказано")
                           + (f", стадия «{t['stage']}»" if t["stage"]
                              else ", стадия раздела не определена — в программу ПЭК не идёт"))
            if stale and not recs:
                out.append(f"  ✓ {name}: таблиц рассеивания, пригодных для проверки, в документе "
                           f"нет — прежние записи документа ({stale}) из базы убраны")
            for n in notes:
                out.append(f"      ⚠ {n}")
        except Exception as e:                       # не рушить приём
            out.append(f"  ✖ таблицы рассеивания в {doc.path.name}: {e}")
    if out:
        out.insert(0, "── Результаты расчёта рассеивания (по тексту ООС) ──")
    return out


def _waste_contracts_pass(docs, ctx: ReportContext, scope: str) -> list[str]:
    """Договоры с перевозчиком/приёмщиком отходов → extra.waste_contracts —
    по тексту, без ИИ (этап 1, П16). Договор с экологом и прочие договоры
    не берутся (parsers/waste_contracts.is_waste_contract)."""
    if scope not in ("all", "waste", "acts", "other"):
        return []
    from ecodoc.ai.analyzer import ExtractionReport, _merge_waste_contracts
    from ecodoc.parsers import waste_contracts
    out: list[str] = []
    for doc in docs:
        try:
            recs = waste_contracts.extract(doc)
            if not recs:
                continue
            rep = ExtractionReport()
            _merge_waste_contracts(ctx, {"waste_contracts": recs}, doc.path.name, rep)
            out += waste_contracts.render_lines(recs, doc.path.name)
            # ПЛ-230 (волна ЗП-2, зона B9): отказы (контрагент — наша организация,
            # ни номера, ни контрагента) раньше не печатались вовсе — договор
            # выглядел найденным; сомнения — все (было — первые три)
            for r in rep.rejected:
                out.append(f"      ✖ {r.field}: {r.value} — {r.reason}")
            for r in rep.doubts:
                out.append(f"      ⚠ {r.value}: {r.reason}")
        except Exception as e:                       # не рушить приём
            out.append(f"  ✖ договор в {doc.path.name}: {e}")
    if out:
        out.insert(0, "── Договоры на обращение с отходами (по тексту) ──")
    return out


# кадастровый номер в тексте: OCR ставит пробелы вокруг двоеточий
# («00: 00: 0000000: 1234», экспертное заключение по грунту) — допускаем их
# и нормализуем к «00:00:0000000:1234»
_CAD_IN_TEXT = re.compile(r"(?<![\d:])(\d{2})\s*:\s*(\d{2})\s*:\s*(\d{6,7})\s*:\s*(\d{1,6})(?![\d:])")
_CAD_TEXT_LIMIT = 40000


def cadastral_numbers(text: str) -> set[str]:
    """Нормализованные кадастровые номера из текста документа (первые
    _CAD_TEXT_LIMIT знаков — номер участка пишут в начале)."""
    return {":".join(m.groups())
            for m in _CAD_IN_TEXT.finditer((text or "")[:_CAD_TEXT_LIMIT])}


# кадастровый квартал без номера участка («78:12:0632301» — OCR/ИИ усекли,
# или в поле записан только квартал): не полный номер, но сравнивать есть с чем
_CAD_QUARTER = re.compile(r"(?<![\d:])(\d{2})\s*:\s*(\d{2})\s*:\s*(\d{6,7})(?![\d:])")


def site_cadastrals(ctx) -> set[str]:
    """Кадастровые номера участков площадки (objects[].cadastral), нормализованные.

    В поле может быть несколько участков («…:5329, …:10» — завод на двух
    участках): берутся все. Квартал без номера участка хранится как три
    группы и сравнивается по кварталу. Заглушка без номера («не указан»,
    «—») не учитывается — иначе любой документ с кадастром стал бы «чужим»."""
    out: set[str] = set()
    for o in (getattr(ctx, "objects", None) or []):
        raw = str(getattr(o, "cadastral", "") or "").strip()
        if not raw:
            continue
        out |= {":".join(m.groups()) for m in _CAD_IN_TEXT.finditer(raw)}
        out |= {":".join(m.groups()) for m in _CAD_QUARTER.finditer(raw)}
    return out


def _quarter(cad: str) -> str:
    """Кадастровый квартал — первые три группы номера (сам квартал — как есть)."""
    return ":".join(cad.split(":")[:3])


def foreign_cadastral(found: set[str], ours: set[str]) -> str:
    """Чужой кадастровый номер документа или «» (документ наш/без номера).

    Совпадение хотя бы одного номера — наш. Номер из того же кадастрового
    квартала (первые три группы) — тоже не чужой: OCR и верстка усекают
    последнюю группу («78:12:0632301:4» в ИГДИ при участке
    78:12:0632301:5329), а соседний участок того же квартала — не повод
    объявлять документ чужим. Среди «наших» может быть и квартал без
    номера участка (site_cadastrals) — тогда сравнение только по кварталу."""
    if not found or not ours or (found & ours):
        return ""
    quarters = {_quarter(c) for c in ours}
    if any(_quarter(c) in quarters for c in found):
        return ""
    return sorted(found)[0]


# ── ОКТМО объекта по адресу ──────────────────────────────────────────────
# ОКТМО — реквизит платы и заявки о постановке на учёт; из документов он
# почти никогда не читается, а адрес объекта — почти всегда (РНС, ООС,
# выписка). После слияния объектов (приём) и при проверке объекта
# (api_object_check) код подбирается по адресу через parsers.oktmo.by_address
# (пользовательский справочник → полный классификатор → геокодер OSM →
# DaData по токену): при уверенности ≥ OKTMO_AUTO_MIN пишется в объект с
# пометкой «подобран по адресу, подтвердите» (extra.oktmo_auto), иначе
# кандидаты остаются там же — решение за экологом.
#
# Пачка 6-H: (а) «Невский район» без округа — кандидаты все МО района
# (data/spb_districts.json), код не выдумывается; (б) адрес без округа
# («Санкт-Петербург, Озёрная набережная (строительная площадка объекта)»)
# добирается по ДОКУМЕНТАМ площадки (текущая партия + кэш текстов):
# «муниципальный округ Народный» рядом с улицей/кадастром адреса в РНС/ООС/
# выписке → код с пометкой источника (oktmo.resolve_by_documents); (в) при
# приёме в сеть (OSM/DaData) не ходим — только по флагу ECODOC_OKTMO_ONLINE=1;
# кнопка «Определить по адресу» (api_object_check → by_address) ходит сама.
# Кэш на процесс: удачи и кандидаты — до конца процесса, ошибки — не дольше
# OKTMO_ERROR_TTL секунд (сеть/справочник могли починить).
OKTMO_AUTO_MIN = 0.8
OKTMO_AUTO_NOTE = "подобран по адресу, подтвердите"
OKTMO_DOC_NOTE = "подобран по документу площадки, подтвердите"
OKTMO_ERROR_TTL = 600                       # секунд; ошибки подбора не вечные
_OKTMO_CACHE: dict[str, tuple[dict | None, list, str]] = {}
_OKTMO_CACHE_AT: dict[str, float] = {}


def oktmo_auto_note(hit: dict | None, address_source: str = "") -> str:
    """Пометка автоподбора в записи приёма, строке отчёта и ответе GUI:
    «подобран по адресу, подтвердите» (+ откуда взят адрес) и — когда
    субъект РФ в адресе не назван, а регион определён по названию района/
    города (oktmo.resolve/by_address: region_guessed=True) — причина из note
    попадания («субъект РФ в адресе не указан — регион определён по названию
    (Приморский край, …), подтвердите»), а не общая пометка (волна B, I2;
    ревью O2, замечание 1). Писать такой код (0,9) или давать только
    кандидатов — решение В-006 п. 18; пометка нужна в обоих вариантах."""
    note = OKTMO_AUTO_NOTE + (f" ({address_source})" if address_source else "")
    hit = hit if isinstance(hit, dict) else {}
    why = str(hit.get("note") or "").strip()
    if hit.get("region_guessed") and why:
        note = f"{note}; {why}"
    return note


def _object_label(o) -> str:
    return (getattr(o, "code", "") or getattr(o, "name", "") or getattr(o, "address", "") or "объект")[:80]


def _oktmo_online_flag() -> bool:
    return str(os.environ.get("ECODOC_OKTMO_ONLINE") or "").strip().lower() in ("1", "true", "yes")


def _oktmo_lookup(address: str, timeout: int) -> tuple[dict | None, list, str]:
    """(попадание, кандидаты, причина отказа) по адресу — с кэшем на процесс.
    Сеть — только по флагу ECODOC_OKTMO_ONLINE=1 (oktmo.online_allowed);
    ошибка хранится в кэше не дольше OKTMO_ERROR_TTL."""
    import time as _time
    from ecodoc.parsers import oktmo as _oktmo
    key = re.sub(r"\s+", " ", address.strip().lower())
    now = _time.monotonic()
    if key in _OKTMO_CACHE:
        hit, cands, err = _OKTMO_CACHE[key]
        if not err or now - _OKTMO_CACHE_AT.get(key, now) < OKTMO_ERROR_TTL:
            return _OKTMO_CACHE[key]
    try:
        with _oktmo.online_allowed(_oktmo_online_flag()):
            hit = _oktmo.by_address(address, timeout=timeout)
        res = (hit, list(hit.get("candidates") or []), "")
    except _oktmo.OktmoError as e:
        res = (None, list(getattr(e, "candidates", None) or []), str(e)[:400] or "ОКТМО не определён")
    except Exception as e:                   # сеть/справочник не должны рушить приём
        res = (None, [], f"ошибка подбора: {_oktmo._describe_error(e)}")
    _OKTMO_CACHE[key] = res
    _OKTMO_CACHE_AT[key] = now
    return res


def _site_texts(docs, site_dir) -> list[tuple[str, list[str]]]:
    """(метка, листы) документов для подбора ОКТМО: текущая партия (ExtractedDoc)
    плюс кэш текстов площадки (texts/<sha>.json.gz), без дублей по имени файла
    и без исключённых пользователем документов. Любой сбой чтения — пропуск."""
    out: list[tuple[str, list[str]]] = []
    seen: set[str] = set()
    for d in docs or []:
        try:
            name = Path(getattr(d, "path", "документ")).name
            pages = [str(p) for p in (getattr(d, "pages", None) or [getattr(d, "text", "") or ""])]
        except Exception:
            continue
        if name in seen:
            continue
        seen.add(name)
        out.append((name, pages))
    if site_dir:
        try:
            from ecodoc.intake import sources, textcache
            reg = sources.load(site_dir).get("docs") or {}
            for sha, rec in reg.items():
                name = str((rec or {}).get("file") or "")
                if not name or name in seen:
                    continue
                doc = textcache.load(site_dir, sha)
                if doc is None:
                    continue
                seen.add(name)
                out.append((name, [str(p) for p in (doc.pages or [])]))
        except Exception:
            pass
    return out


def _oktmo_by_docs(address: str, texts: list, district_cands: list) -> dict:
    """ОКТМО по документам площадки (oktmo.resolve_by_documents) с проверкой
    против кандидатов района: округ из документа не из «Невского района»
    адреса — не берём, оставляем вопрос."""
    from ecodoc.parsers import oktmo as _oktmo
    if not texts:
        return {}
    try:
        res = _oktmo.resolve_by_documents(address, texts)
    except Exception as e:
        return {"note": f"подбор по документам не выполнен: {_oktmo._describe_error(e)}"}
    allowed = {c.get("oktmo") for c in district_cands or []}
    if res.get("oktmo") and allowed and res["oktmo"] not in allowed:
        res["confidence"] = 0.5
        res["note"] = (f"{res.get('note') or ''}; округ из документа не входит в район "
                       f"из адреса объекта — проверьте адрес").strip("; ")
    return res


# ПЛ-229 (Х-69): «документ площадки» для подбора ОКТМО объекта — только
# документ ЭТОГО объекта. Сценарий «РНС стройки + отчёт ПЭК завода»: заводу
# «Условная набережная, д. 5» подбирался округ из РНС ДРУГОГО объекта
# («Условная набережная, земельный участок 12»): улица та же, а набережная
# идёт через несколько округов.
_CAD_NO_RX = re.compile(r"\d{2}:\d{2}:\d{6,7}:\d+")
_HOUSE_NO_RX = re.compile(
    r"(?<![а-яёa-z])(?:д|дом|уч|участок|з/у|зу|вл|владение|стр|строение|корп|корпус)\.?\s*№?\s*(\d{1,5})(?!\d)")
_STREET_NO_RX = re.compile(
    r"(?<![а-яёa-z])(?:наб|набережная|ул|улица|пр|пр-кт|просп|проспект|пер|переулок|ш|шоссе|б-р|бульвар|"
    r"пл|площадь|проезд|линия)\.?\s*,\s*(\d{1,5})(?!\d)")


def _house_numbers(address) -> set[str]:
    """Номера дома / участка / строения в адресе объекта (без индекса и
    кадастровых номеров): «…, д. 5» → {5}; «…, земельный участок 12» → {12};
    «Условная наб., 12» → {12}; без номера — пусто."""
    s = str(address or "").lower().replace("ё", "е")
    s = _CAD_NO_RX.sub(" ", s)
    s = re.sub(r"(?<!\d)\d{6}(?!\d)", " ", s)
    return set(_HOUSE_NO_RX.findall(s)) | set(_STREET_NO_RX.findall(s))


# ПЛ-229, ревью: номер дома/участка — только в ПОЗИЦИИ номера сразу после
# улицы (остаток слова улицы, тип улицы, запятая, «д.»/«дом»/«участок»/…,
# номер). Прежний поиск любого отдельного числа в 120 знаках после улицы
# находил в настоящем РНС («Условная набережная, земельный
# участок 12 3.3.7. Тип и номер здания … Раздел 4.») номера разделов формы —
# и заводу «…, д. 3 / 4 / 7» чужой РНС снова служил документом площадки.
# Номер, за которым идёт «.цифра» («3.3.7.»), — номер раздела, не дома.
_HOUSE_POS_RX = re.compile(
    r"[а-я]*\.?"
    r"(?:[\s,]*(?:наб|набережн[а-я]*|ул|улиц[а-я]*|пр|пр-кт|просп[а-я]*|пер|переул[а-я]*|ш|шоссе|"
    r"б-р|бульвар[а-я]*|пл|площад[а-я]*|проезд[а-я]*|лини[а-я]*|алле[а-я]*|тупик[а-я]*)\.?(?![а-я]))?"
    r"[\s,]*"
    r"(?:(?:земельн[а-я]*\s+)?(?:участ[а-я]*|уч|д|дом|вл|владени[а-я]*|з/у|зу|стр|строени[а-я]*|"
    r"корп[а-я]*)\.?\s*№?\s*)?"
    r"(\d{1,5})(?!\d)(?!\.\d)")


def _house_after_street(low: str, pos: int) -> str:
    """Номер дома/участка в позиции номера сразу после улицы, которая в
    тексте low (нижний регистр, «ё» → «е», пробелы схлопнуты) кончается на
    pos; "" — номера в этой позиции нет."""
    m = _HOUSE_POS_RX.match(low, pos)
    return m.group(1) if m else ""


def _object_house_nos(address, keys) -> set[str]:
    """Номер дома/участка объекта — в позиции номера после его улицы
    («…, д. 3, корп. 5» → {3}); не нашёлся там — все номера адреса
    (_house_numbers)."""
    low = re.sub(r"\s+", " ", str(address or "").lower().replace("ё", "е"))
    for k in keys or []:
        for m in re.finditer(r"(?<![а-я])" + re.escape(k), low):
            n = _house_after_street(low, m.end())
            if n:
                return {n}
    return _house_numbers(address)


def _other_object_ids_in(pages: list[str], others) -> bool:
    """В документе есть код НВОС, кадастровый номер или № РНС другого объекта
    площадки."""
    if not others:
        return False
    text = "\n".join(str(p or "") for p in pages)
    flat = _flat(text)
    tight = re.sub(r"\s+", "", text)
    for x in others:
        code, cads, permit = _strong_ids(x)
        if (code and code in flat) or (permit and permit in flat) or any(c in tight for c in cads):
            return True
    return False


def _flat(text) -> str:
    return re.sub(r"[\s‐‑–—\-]", "", str(text or "")).upper()


def _strong_ids(o) -> tuple[str, set, str]:
    """(код НВОС, кадастровые номера, № РНС) объекта — без пробелов/дефисов."""
    code = _flat(getattr(o, "code", ""))
    cads = set(_CAD_NO_RX.findall(f"{getattr(o, 'cadastral', '') or ''} {getattr(o, 'address', '') or ''}"))
    permit = _flat(getattr(o, "permit_number", ""))
    return (code if len(code) >= 8 else ""), cads, (permit if len(permit) >= 6 else "")


def _doc_of_object(o, pages: list[str]) -> str:
    """Почему документ — этого объекта: «код НВОС», «кадастровый номер»,
    «номер РНС», «адрес» (улица адреса и рядом с ней номер дома/участка
    объекта; у адреса без номера — улица) или «адрес без номера» (улица есть,
    номера у адреса объекта нет — слабый признак); "" — не этого объекта
    (в том числе улица та же, а номер дома в документе другой)."""
    from ecodoc.parsers import oktmo as _oktmo
    text = "\n".join(str(p or "") for p in pages)
    flat = _flat(text)
    code, cads, permit = _strong_ids(o)
    if code and code in flat:
        return "код НВОС"
    tight = re.sub(r"\s+", "", text)
    if any(c in tight for c in cads):
        return "кадастровый номер"
    if permit and permit in flat:
        return "номер РНС"
    keys, _cad = _oktmo._street_keys(str(getattr(o, "address", "") or ""))
    if not keys:
        return ""
    low = re.sub(r"\s+", " ", text.lower().replace("ё", "е"))
    nums = _object_house_nos(getattr(o, "address", ""), keys)
    for k in keys:
        for m in re.finditer(r"(?<![а-яё])" + re.escape(k), low):
            seg = low[max(0, m.start() - 40):m.end() + 120]
            if _oktmo._month_like(k) and not _oktmo._STREET_TYPE_RX.search(seg):
                continue                    # «от 12 октября» — дата, не улица
            if not nums:
                return "адрес без номера"
            # номер — только в позиции номера дома сразу после улицы (ревью
            # ПЛ-229: не любое число в 120 знаках — номера разделов формы РНС)
            if _house_after_street(low, m.end()) in nums:
                return "адрес"
    return ""


def _object_texts(o, texts: list, objects) -> tuple[list, list[str]]:
    """Тексты документов площадки, по которым можно подбирать ОКТМО объекта o
    (ПЛ-229), и имена отброшенных документов. Берётся документ с кодом НВОС,
    кадастровым номером или № РНС объекта либо с его адресом (улица и номер
    дома/участка в позиции номера); документ, совпавший только по адресу
    (с номером или без), не берётся, если в нём есть код, кадастровый номер
    или № РНС ДРУГОГО объекта площадки (ревью ПЛ-229)."""
    others = [x for x in (objects or []) if x is not o]
    own, dropped = [], []
    for label, pages in texts or []:
        why = _doc_of_object(o, pages)
        if why in ("адрес", "адрес без номера") and _other_object_ids_in(pages, others):
            why = ""
        if why:
            own.append((label, pages))
        else:
            dropped.append(str(label))
    return own, dropped


def _mark_oktmo_source(o, how: str, address_source: str = "") -> None:
    """objects[].oktmo_source — откуда взялся подобранный код (для GUI и
    отчёта: «подобран автоматически по адресу (адрес РНС)»)."""
    try:
        o.oktmo_source = how + (f" ({address_source})" if address_source else "")
    except Exception:
        pass


def autopick_oktmo(ctx, objects=None, timeout: int = 8, docs=None, site_dir=None,
                   address_source: str = "") -> list[dict]:
    """Подобрать ОКТМО объектам с адресом и без ОКТМО (см. блок выше).

    objects — ограничить набор (проверка одного объекта из GUI); по умолчанию
    все объекты контекста. docs/site_dir — документы партии и папка площадки:
    по их текстам добирается округ, когда адрес объекта без него (приём).
    address_source — откуда взят адрес объекта («адрес РНС»: парсер РНС
    вызывает подбор сразу после сборки адреса, этап 1 П3) — попадает в
    пометку и в objects[].oktmo_source.
    Возвращает записи {object, address, status (picked | candidates | error),
    oktmo, value, source, confidence, candidates, note, [evidence]}; те же
    записи (по одной на объект) хранятся в ctx.extra["oktmo_auto"] — по ним
    GUI/проверка данных показывают пометку «подобран …, подтвердите» и
    кандидатов."""
    if not isinstance(getattr(ctx, "extra", None), dict):
        ctx.extra = {}
    out: list[dict] = []
    texts: list | None = None                 # кэш текстов читается один раз
    for o in (objects if objects is not None else list(ctx.objects or [])):
        addr = str(getattr(o, "address", "") or "").strip()
        if not addr or str(getattr(o, "oktmo", "") or "").strip():
            continue
        hit, cands, err = _oktmo_lookup(addr, timeout)
        # кандидаты — ВСЕ, без среза: название района без субъекта, общее для 18
        # регионов, и note называет все 18 (волна B, I2; ревью O2, замечание 2);
        # прежний срез [:12] молча прятал шесть
        rec = {"object": _object_label(o), "address": addr, "status": "error",
               "oktmo": "", "value": "", "source": "", "confidence": 0.0,
               "candidates": [{"oktmo": c.get("oktmo", ""), "value": c.get("value", ""),
                               "confidence": c.get("confidence", 0)} for c in cands],
               "note": err or OKTMO_AUTO_NOTE}
        if address_source:
            rec["address_source"] = address_source
        if isinstance(hit, dict) and hit.get("region_guessed"):
            rec["region_guessed"] = True        # субъект РФ в адресе не назван
        try:
            conf = float((hit or {}).get("confidence") or 0)
        except (TypeError, ValueError):
            conf = 0.0
        if hit and hit.get("oktmo") and conf >= OKTMO_AUTO_MIN:
            o.oktmo = str(hit["oktmo"])
            rec.update(status="picked", oktmo=o.oktmo, value=str(hit.get("value") or ""),
                       source=str(hit.get("source") or ""), confidence=round(conf, 2),
                       note=oktmo_auto_note(hit, address_source))
            _mark_oktmo_source(o, "подобран автоматически по адресу", address_source)
        elif hit and hit.get("oktmo"):
            rec["status"] = "candidates"
            rec["note"] = (f"уверенность {conf:.2f} ниже порога {OKTMO_AUTO_MIN:.2f}"
                           + (f": {hit.get('note')}" if hit.get("note") else ""))
            if all(c["oktmo"] != hit["oktmo"] for c in rec["candidates"]):
                rec["candidates"].insert(0, {"oktmo": hit["oktmo"], "value": hit.get("value", ""),
                                             "confidence": round(conf, 2)})
        elif rec["candidates"] or "неоднозначно" in err:
            rec["status"] = "candidates"
        if rec["status"] != "picked" and (docs or site_dir):
            # (б) округ по документам площадки — рядом с улицей/кадастром адреса.
            # ПЛ-229 (Х-69): только по документам ЭТОГО объекта (код НВОС,
            # кадастр, № РНС, улица с номером дома/участка) — РНС другого объекта
            # с той же улицей округ заводу не даёт; таких нет — кандидаты без
            # автоподбора
            if texts is None:
                texts = _site_texts(docs, site_dir)
            own, dropped = _object_texts(o, texts, objects if objects is not None else ctx.objects)
            byd = _oktmo_by_docs(addr, own, cands)
            if dropped and not byd.get("oktmo"):
                why = ("документы площадки не относятся к этому объекту (код НВОС, кадастровый номер, № РНС и "
                       "адрес с номером дома в них другие) — округ по ним не подбирается: "
                       + "; ".join(dropped[:4]) + (" …" if len(dropped) > 4 else ""))
                byd = dict(byd, note="; ".join(x for x in (str(byd.get("note") or ""), why) if x))
            try:
                dconf = float(byd.get("confidence") or 0)
            except (TypeError, ValueError):
                dconf = 0.0
            # Х-310: число упоминаний округа в документах объекта (поле mentions
            # кандидатов resolve_by_documents) — у каждого кандидата, чтобы окно
            # показывало «5 против 1»; кандидат без поля — как прежде
            mentions = {c.get("oktmo"): c["mentions"] for c in byd.get("candidates") or []
                        if isinstance(c, dict) and isinstance(c.get("mentions"), int)}
            for c in rec["candidates"]:
                if c.get("oktmo") in mentions:
                    c["mentions"] = mentions[c["oktmo"]]
            if byd.get("oktmo") and dconf >= OKTMO_AUTO_MIN:
                o.oktmo = str(byd["oktmo"])
                rec.update(status="picked", oktmo=o.oktmo, value=str(byd.get("value") or ""),
                           source="document", confidence=round(dconf, 2),
                           evidence=[list(e) for e in (byd.get("evidence") or [])][:6],
                           note=f"{OKTMO_DOC_NOTE}: {byd.get('note') or ''}".rstrip(": "))
                _mark_oktmo_source(o, "подобран автоматически по документу площадки")
            elif byd:
                rec["note"] = "; ".join(x for x in (rec["note"], str(byd.get("note") or "")) if x)
                for c in byd.get("candidates") or []:
                    if all(c["oktmo"] != x["oktmo"] for x in rec["candidates"]):
                        rec["candidates"].append({"oktmo": c["oktmo"], "value": c.get("value", ""),
                                                  "confidence": c.get("confidence", 0)})
                        if c["oktmo"] in mentions:
                            rec["candidates"][-1]["mentions"] = mentions[c["oktmo"]]
                if rec["candidates"]:
                    rec["status"] = "candidates"
        marks = [m for m in (ctx.extra.get("oktmo_auto") or [])
                 if isinstance(m, dict) and m.get("object") != rec["object"]]
        ctx.extra["oktmo_auto"] = marks + [rec]
        out.append(rec)
    return out


# ── ОКТМО организации по юридическому адресу (ПЛ-46; P3-21 шаг 1) ──────────
# Приём подбирал ОКТМО только объектам; organization.oktmo оставался пустым,
# хотя юридический адрес известен и однозначен (объект Б: «…вн.тер.г. МО
# <округ>…» → код ОКТМО округа), — 2-ТП (отходы), 4-ОС и XML давали ошибку «не
# указан ОКТМО территории». Правило то же, что у объектов (_oktmo_lookup: сеть
# только по ECODOC_OKTMO_ONLINE, порог OKTMO_AUTO_MIN), пометка — «подобран по
# юридическому адресу, подтвердите». Запись — в extra.oktmo_auto с меткой
# ORG_OKTMO_LABEL (договор с зонами RF — validate 2-ТП, и B17 — кнопка
# «Подтверждаю» во вкладке ОРГАНИЗАЦИЯ: status → «confirmed»). Код объекта в
# код организации не подставляется; непустой код (ручной, подтверждённый) не
# трогается; прежний автоподбор, не подтверждённый, при смене юридического
# адреса подбирается заново (прежний код называется в строке отчёта).
ORG_OKTMO_LABEL = "организация (юридический адрес)"
ORG_OKTMO_NOTE = "подобран по юридическому адресу, подтвердите"


def _addr_key(address) -> str:
    return re.sub(r"[\s,.;]+", " ", str(address or "").strip().lower()).strip()


def org_oktmo_mark(ctx) -> dict | None:
    """Запись автоподбора ОКТМО организации в extra.oktmo_auto или None."""
    marks = ctx.extra.get("oktmo_auto") if isinstance(getattr(ctx, "extra", None), dict) else None
    return next((m for m in marks or [] if isinstance(m, dict) and m.get("object") == ORG_OKTMO_LABEL), None)


# Пометка общая для площадок организации (ревью ЗП-1, B9). Код живёт в org.json
# — один на все площадки, — а пометка лежала только в context.json площадки,
# где шёл приём: на второй площадке той же организации (объекты А и В одного
# заказчика) код стоял без пометки, 2-ТП (отходы) не
# предупреждала «подтвердите», смена юридического адреса не вела к новому
# подбору. Теперь копия пометки — в папке организации (ORG_OKTMO_FILE рядом с
# org.json): приём пишет её после подбора, workspace.load_context и приём
# другой площадки подтягивают в свою площадку (sync_org_oktmo_mark), если код
# организации тот же. Своё подтверждение площадки не понижается; кнопка
# «Подтверждаю» (B17) после status → confirmed зовёт store_org_oktmo_mark.
ORG_OKTMO_FILE = "oktmo_auto_org.json"
_ORG_MARK_LIVE = ("picked", "confirmed")      # пометки, у которых есть код


def _org_mark_path(site_dir) -> Path | None:
    return Path(site_dir).parent / ORG_OKTMO_FILE if site_dir else None


def load_org_oktmo_mark(site_dir) -> dict | None:
    """Пометка автоподбора ОКТМО организации из папки организации (площадка
    site_dir) или None: файла нет, не читается, запись не та."""
    p = _org_mark_path(site_dir)
    if p is None:
        return None
    try:
        rec = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and rec.get("object") == ORG_OKTMO_LABEL else None


def store_org_oktmo_mark(ctx, site_dir) -> bool:
    """Записать пометку организации этой площадки (org_oktmo_mark) в папку
    организации — для остальных площадок. Поле site — площадка, где пометка
    появилась (у подтянутой с другой площадки — та, прежняя). Сбой записи не
    рушит вызывающего — False."""
    rec = org_oktmo_mark(ctx)
    p = _org_mark_path(site_dir)
    if not rec or p is None or not p.parent.is_dir():
        return False
    data = dict(rec)
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    data.setdefault("site", str(extra.get("site_name") or Path(site_dir).name))
    try:
        from ecodoc.core.atomic import write_text_atomic
        write_text_atomic(p, json.dumps(data, ensure_ascii=False, indent=2))
    except OSError:
        return False
    return True


def _sibling_org_marks(site_dir) -> list[dict]:
    """Пометки организации в context.json других площадок — для баз, где
    файла ORG_OKTMO_FILE ещё нет (пометка сделана до этой правки, папка
    организации перенесена без него). Только при приёме: чтение тяжёлое."""
    out: list[dict] = []
    try:
        own = Path(site_dir).resolve()
        for d in sorted(Path(site_dir).parent.iterdir()):
            f = d / "context.json"
            if not d.is_dir() or d.resolve() == own or not f.is_file():
                continue
            try:
                text = f.read_text(encoding="utf-8-sig")
                if ORG_OKTMO_LABEL not in text:
                    continue
                extra = json.loads(text).get("extra") or {}
            except (OSError, ValueError, AttributeError):
                continue
            marks = extra.get("oktmo_auto") if isinstance(extra, dict) else None
            for m in marks if isinstance(marks, list) else []:
                if isinstance(m, dict) and m.get("object") == ORG_OKTMO_LABEL:
                    out.append(dict(m, site=str(m.get("site") or extra.get("site_name") or d.name)))
    except OSError:
        pass
    return out


def _same_mark(a: dict, b: dict) -> bool:
    return ({k: v for k, v in a.items() if k != "site"}
            == {k: v for k, v in b.items() if k != "site"})


def sync_org_oktmo_mark(ctx, site_dir=None, siblings: bool = False) -> dict | None:
    """Подтянуть в площадку общую пометку автоподбора ОКТМО организации (см.
    блок выше): берётся пометка папки организации (siblings=True и файла нет
    — пометки других площадок, подтверждённая первой) со status «picked» /
    «confirmed» и кодом, равным organization.oktmo. Своя пометка с тем же
    кодом и status «confirmed» не понижается; своя устаревшая (другой код,
    кандидаты, ошибка) или иная «picked» заменяется общей. Код не меняется
    никогда. Возвращает пометку организации этой площадки (или None)."""
    if not isinstance(getattr(ctx, "extra", None), dict):
        return None
    own = org_oktmo_mark(ctx)
    code = str(getattr(ctx.organization, "oktmo", "") or "").strip()
    if not site_dir or not code:
        return own
    shared = load_org_oktmo_mark(site_dir)
    pool = [shared] if shared else (_sibling_org_marks(site_dir) if siblings else [])
    live = [m for m in pool if m.get("status") in _ORG_MARK_LIVE
            and str(m.get("oktmo") or "").strip() == code]
    if not live:
        return own
    best = next((m for m in live if m.get("status") == "confirmed"), live[0])
    if own and str(own.get("oktmo") or "").strip() == code and (
            own.get("status") == "confirmed" or _same_mark(own, best)):
        return own
    rec = dict(best)
    ctx.extra["oktmo_auto"] = [m for m in (ctx.extra.get("oktmo_auto") or [])
                               if not (isinstance(m, dict) and m.get("object") == ORG_OKTMO_LABEL)] + [rec]
    return rec


def autopick_org_oktmo(ctx, timeout: int = 8, site_dir=None) -> dict | None:
    """Подобрать organization.oktmo по юридическому адресу (см. блок выше).

    Подбор не выполняется (None): код уже есть (кроме прежнего автоподбора
    со status «picked» при изменившемся адресе); адреса нет или он —
    заглушка (sanitize_records.placeholder_problem). Иначе — запись {object:
    ORG_OKTMO_LABEL, address, status (picked | candidates | error), oktmo,
    value, source, confidence, candidates, note, [region_guessed],
    [replaced — прежний код]}, та же — в ctx.extra["oktmo_auto"] (одна на
    организацию). Код пишется только при status «picked».
    site_dir — папка площадки (приём в рабочем пространстве): до решения
    подтягивается общая пометка организации, новая запись пишется в папку
    организации — для других площадок (sync_org_oktmo_mark)."""
    from ecodoc.core.sanitize_records import placeholder_problem
    if not isinstance(getattr(ctx, "extra", None), dict):
        ctx.extra = {}
    if site_dir:
        mark = sync_org_oktmo_mark(ctx, site_dir, siblings=True)
        if (mark and mark.get("status") in _ORG_MARK_LIVE
                and str(mark.get("oktmo") or "").strip() == str(ctx.organization.oktmo or "").strip()
                and load_org_oktmo_mark(site_dir) is None):
            store_org_oktmo_mark(ctx, site_dir)   # пометка была только в площадке — в папку организации
    org = ctx.organization
    addr = str(getattr(org, "address", "") or "").strip()
    cur = str(getattr(org, "oktmo", "") or "").strip()
    prev = org_oktmo_mark(ctx)
    replaced = ""
    if cur:
        if not (addr and prev and prev.get("status") == "picked" and str(prev.get("oktmo") or "") == cur
                and _addr_key(prev.get("address")) != _addr_key(addr)):
            return None                     # ручной / подтверждённый / подобранный по этому адресу
        replaced = cur
    if not addr or placeholder_problem("address", addr):
        return None
    hit, cands, err = _oktmo_lookup(addr, timeout)
    rec = {"object": ORG_OKTMO_LABEL, "address": addr, "status": "error",
           "oktmo": "", "value": "", "source": "", "confidence": 0.0,
           "candidates": [{"oktmo": c.get("oktmo", ""), "value": c.get("value", ""),
                           "confidence": c.get("confidence", 0)} for c in cands],
           "note": err or "ОКТМО по юридическому адресу не определён"}
    if isinstance(hit, dict) and hit.get("region_guessed"):
        rec["region_guessed"] = True
    try:
        conf = float((hit or {}).get("confidence") or 0)
    except (TypeError, ValueError):
        conf = 0.0
    if hit and hit.get("oktmo") and conf >= OKTMO_AUTO_MIN:
        why = str(hit.get("note") or "").strip()
        rec.update(status="picked", oktmo=str(hit["oktmo"]), value=str(hit.get("value") or ""),
                   source=str(hit.get("source") or ""), confidence=round(conf, 2),
                   note=ORG_OKTMO_NOTE + (f"; {why}" if hit.get("region_guessed") and why else ""))
    elif hit and hit.get("oktmo"):
        rec["status"] = "candidates"
        rec["note"] = (f"уверенность {conf:.2f} ниже порога {OKTMO_AUTO_MIN:.2f}"
                       + (f": {hit.get('note')}" if hit.get("note") else ""))
        if all(c["oktmo"] != hit["oktmo"] for c in rec["candidates"]):
            rec["candidates"].insert(0, {"oktmo": hit["oktmo"], "value": hit.get("value", ""),
                                         "confidence": round(conf, 2)})
    elif rec["candidates"] or "неоднозначно" in err:
        rec["status"] = "candidates"
    if replaced:
        rec["replaced"] = replaced
        rec["replaced_address"] = str(prev.get("address") or "")
    # код — только при уверенном подборе; прежний автоподбор по старому адресу снимается
    org.oktmo = rec["oktmo"] if rec["status"] == "picked" else ""
    marks = [m for m in (ctx.extra.get("oktmo_auto") or [])
             if isinstance(m, dict) and m.get("object") != ORG_OKTMO_LABEL]
    ctx.extra["oktmo_auto"] = marks + [rec]
    if site_dir:
        store_org_oktmo_mark(ctx, site_dir)       # другим площадкам организации
    return rec


def _org_oktmo_line(r: dict) -> str:
    was = (f"; прежний код {r['replaced']} (подобран по прежнему адресу «{r.get('replaced_address') or '—'}», "
           f"не подтверждён) {'заменён' if r['status'] == 'picked' else 'снят'}") if r.get("replaced") else ""
    if r["status"] == "picked":
        return (f"  ✓ организация: ОКТМО {r['oktmo']} ({r['value']}; {r['source']}, уверенность "
                f"{r['confidence']:.2f}) по юридическому адресу «{r['address']}» — {r['note']}{was} "
                "(подтвердите во вкладке ОРГАНИЗАЦИЯ)")
    if r["status"] == "candidates":
        cands = "; ".join(f"{c['oktmo']} {c['value']}" for c in r["candidates"])
        return (f"  ? организация: ОКТМО по юридическому адресу «{r['address']}» не определён — {r['note']}"
                + (f"; кандидаты ({len(r['candidates'])}): {cands}" if cands else "") + was
                + " (выберите во вкладке ОРГАНИЗАЦИЯ)")
    return (f"  ✖ организация: ОКТМО по юридическому адресу «{r['address']}» не подобран — {r['note']}{was}"
            " (введите код во вкладке ОРГАНИЗАЦИЯ)")


def autopick_oktmo_lines(ctx, struct: dict | None = None, docs=None, site_dir=None) -> list[str]:
    """Строки отчёта приёма по автоподбору ОКТМО (+ struct['oktmo_auto'],
    struct['oktmo_org'] — ПЛ-46: организация по юридическому адресу)."""
    recs = autopick_oktmo(ctx, docs=docs, site_dir=site_dir)
    org_rec = autopick_org_oktmo(ctx, site_dir=site_dir)
    if struct is not None:
        struct["oktmo_auto"] = recs
        if org_rec:
            struct["oktmo_org"] = org_rec
    out: list[str] = []
    if recs:
        out += ["", "── ОКТМО по адресу объекта ──"]
    for r in recs:
        if r["status"] == "picked":
            out.append(f"  ✓ объект «{r['object']}»: ОКТМО {r['oktmo']} ({r['value']}; "
                       f"{r['source']}, уверенность {r['confidence']:.2f}) — {r['note']}")
        elif r["status"] == "candidates":
            # все кандидаты записи (18 у района без субъекта), не первые 12:
            # перечень в строке = перечню в note и в GUI
            cands = "; ".join(f"{c['oktmo']} {c['value']}" for c in r["candidates"])
            out.append(f"  ? объект «{r['object']}»: ОКТМО по адресу не определён — {r['note']}"
                       + (f"; кандидаты ({len(r['candidates'])}): {cands}" if cands else "")
                       + " (выберите в ОБЪЕКТЕ)")
        else:
            out.append(f"  ✖ объект «{r['object']}»: ОКТМО по адресу не подобран — {r['note']}")
    if org_rec:
        out += ["", "── ОКТМО по адресу организации ──", _org_oktmo_line(org_rec)]
    return out


def foreign_doc_lines(ctx, docs) -> list[str]:
    """Предупреждения о документах с чужим кадастровым номером участка.

    Заключение по грунту другого объекта (с его кадастровым номером) было
    принято молча и попало в lab_results. Если у площадки известен
    кадастр (objects[].cadastral), а в документе — только другие номера,
    эколог видит это в отчёте приёма (данные не отбрасываются)."""
    ours = site_cadastrals(ctx)
    if not ours:
        return []
    out = []
    for doc in docs:
        alien = foreign_cadastral(cadastral_numbers(getattr(doc, "text", "") or ""), ours)
        if alien:
            out.append(f"  ⚠ {doc.path.name}: кадастровый номер {alien} не совпадает с "
                       f"участком площадки ({sorted(ours)[0]}) — возможно, чужой документ; "
                       f"проверьте и при необходимости удалите его в ЗАГРУЗКЕ")
    if out:
        out.insert(0, "── Документы с чужим кадастровым номером ──")
    return out


def _cache_texts(docs, org: str, site: str) -> int:
    """Сохранить текст каждого разобранного документа (texts/<sha>.json.gz):
    по нему «Переразобрать» работает после удаления исходника."""
    from ecodoc.intake import sources, textcache
    site_dir = workspace.site_dir(org, site)
    reg, _s, _n = _load_registry(site_dir / "attachments")
    sha_of = {r.get("file"): r.get("sha1", "") for r in reg}
    n = 0
    for doc in docs:
        if getattr(doc, "from_cache", False):
            continue
        # sha1 — из реестра приёма или по байтам исходника; по имени (последняя
        # запись реестра источников) — только когда исходника уже нет (Х-22:
        # под одним именем бывают разные документы)
        name = doc.path.name
        sha = sha_of.get(name)
        if not sha and doc.path.is_file():
            try:
                sha = _sha1(doc.path)
            except OSError:
                sha = ""                    # файл есть, но не читается («только в облаке»)
        sha = sha or sources.sha_by_name(site_dir, name)
        if sha and textcache.save(site_dir, sha, doc):
            n += 1
    return n


def _stamp_batches(stored: list[Path], org: str, site: str) -> None:
    """Пометить в реестре источников партию и дату приёма каждого файла.

    Реестр attachments (intake.json) после анализа вычищается, а эколог хочет
    видеть в ЗАГРУЗКЕ именно «что пришло из ЭТОЙ папки» — метка партии живёт
    в sources.json и переживает чистку."""
    from ecodoc.intake import sources
    site_dir = workspace.site_dir(org, site)
    reg, _s, _n = _load_registry(site_dir / "attachments")
    rows = {r.get("file"): r for r in reg}
    for p in stored:
        r = rows.get(p.name)
        if not r or not r.get("sha1"):
            continue
        sources.remember(site_dir, r["sha1"], file=p.name,
                         received=str(r.get("received") or ""),
                         batch=str(r.get("batch") or ""))


def _src_file(label) -> str:
    """«имя.pdf (лист 3)» → «имя.pdf»."""
    return str(label or "").split(" (лист")[0].strip()


FORGET_WHAT = "удаление файла из приёма"


def _doc_brief(site_dir, sha: str) -> dict:
    """Строка выбора документа для отказа «уточните документ» (ПЛ-204)."""
    from ecodoc.intake import sources
    rec = sources.doc_by_sha(site_dir, sha) or {}
    return {"sha": sha, "file": str(rec.get("file") or ""), "received": str(rec.get("received") or ""),
            "batch": str(rec.get("batch") or ""), "doc_type": str(rec.get("doc_type") or "")}


def _forget_by_name(ctx, file: str, res: dict | None) -> int:
    """Записи базы, привязанные к документу только ИМЕНЕМ файла: извлечённое
    целиком (акты, протоколы, паспорта, источники выбросов, fkko_seen),
    провенанс полей и листов, объекты из файла, сведения сверки реквизитов.
    res передан — записи убираются (счётчики в res); res None — только
    подсчёт (ПЛ-204: у одноимённого документа такие записи не трогаются).
    → число таких записей."""
    from ecodoc.ai.analyzer import WW_LAB_KEY
    n = 0
    drop = res is not None
    if isinstance(ctx.extra, dict):
        # строки протоколов КХА сточной воды (декларация о составе сточных вод)
        # — с _src «файл (лист N)», как протоколы состава отхода (волна ЗП-10)
        for key in ("disposal_acts", "lab_results", "waste_passports",
                    "emission_sources", OOS_DOUBTS_KEY, WW_LAB_KEY):
            items = ctx.extra.get(key)
            if not isinstance(items, list):
                continue
            kept = [it for it in items
                    if not (isinstance(it, dict)
                            and _src_file(it.get("_src")) == file)]
            n += len(items) - len(kept)
            if drop:
                res["extras"] += len(items) - len(kept)
                ctx.extra[key] = kept
        seen = ctx.extra.get("fkko_seen")
        if isinstance(seen, list):
            kept = [s for s in seen if not (isinstance(s, dict) and s.get("src") == file)]
            n += len(seen) - len(kept)
            if drop:
                ctx.extra["fkko_seen"] = kept
        # ПЛ-90: грунт по изысканиям из этого отчёта ИЭИ (extra.soil). Протоколы,
        # добавленные к записи из тома приложений (поле file, survey_soil.merge_into),
        # уходят с ним; удаляется основной том — протоколы приложений остаются
        # записью своего файла (волна ЗП-6, H-5)
        soil = ctx.extra.get("soil")
        if isinstance(soil, dict):
            src = soil.get("source") or {}
            prots = [p for p in soil.get("protocols") or [] if isinstance(p, dict)]
            # биотест тома приложений (поле file, ревью ЗП-6) — запись своего файла
            bio = soil.get("biotest") if isinstance(soil.get("biotest"), dict) else None
            bio_file = (bio or {}).get("file") or ""
            if (src.get("file") or "") == file:
                n += 1
                if drop:
                    res["extras"] += 1
                    rest = [p for p in prots if p.get("file") not in (None, "", file)]
                    rest_bio = bio if bio_file not in ("", file) else None
                    if rest or rest_bio:
                        own = rest[0]["file"] if rest else bio_file
                        ctx.extra["soil"] = {"source": {"file": own, "cipher": src.get("cipher") or "",
                                                        "page": None},
                                             "samples": [], "layers": [], "layers_zc": [], "biotest": rest_bio,
                                             "recommendations": [], "norms_in_doc": [], "protocols": rest,
                                             "doubts": [], "method": soil.get("method") or "text"}
                    else:
                        del ctx.extra["soil"]
            else:
                mine = [p for p in prots if p.get("file") == file]
                n += len(mine) + (1 if bio_file == file else 0)
                if drop and mine:
                    res["extras"] += len(mine)
                    soil["protocols"] = [p for p in soil.get("protocols") or []
                                         if not (isinstance(p, dict) and p.get("file") == file)]
                if drop and bio_file == file:
                    res["extras"] += 1
                    soil["biotest"] = None
        # шапки протоколов этого файла (служебный ключ extra.lab_headers,
        # protocol_tables._store_headers: {…, src}) уходят вместе с его записями —
        # иначе шапка удалённого файла давала бы дату и код ИИ-записи другого
        # приёма. Служебные: в счёт записей пользователя не идут
        heads = ctx.extra.get("lab_headers")
        if drop and isinstance(heads, list):
            kept = [h for h in heads if not (isinstance(h, dict) and _src_file(h.get("src")) == file)]
            if len(kept) != len(heads):
                ctx.extra["lab_headers"] = kept

    # провенанс: поля, найденные в этом файле, и его листы
    prov = ctx.provenance if isinstance(ctx.provenance, dict) else {}
    pages = prov.get("_pages")
    if isinstance(pages, dict) and file in pages:
        n += 1
        if drop:
            pages.pop(file, None)
    for k in list(prov.keys()):
        v = prov[k]
        if v == file or (isinstance(v, dict) and _src_file(v.get("src")) == file):
            n += 1
            if drop:
                del prov[k]
    objs = prov.get("objects")
    if isinstance(objs, list):
        gone = {o.get("code") for o in objs if isinstance(o, dict) and o.get("src") == file}
        still = {o.get("code") for o in objs if isinstance(o, dict) and o.get("src") != file}
        n += sum(1 for o in objs if isinstance(o, dict) and o.get("src") == file)
        if drop:
            prov["objects"] = [o for o in objs if not (isinstance(o, dict) and o.get("src") == file)]
            lost = gone - still
            if lost:
                before = len(ctx.objects)
                ctx.objects = [o for o in ctx.objects if o.code not in lost]
                res["objects"] = before - len(ctx.objects)

    # ЗБ-56 (зона B6): сведения сверки реквизитов, снятые с этого документа
    # (extra.org_evidence — его карточка реквизитов и вердикты полей), тоже
    # убираются: удалённая карточка иначе продолжала бы блокировать чистовик
    # записью стража «по сверке при приёме»
    try:
        from ecodoc.core import org_guard
        if drop:
            n += org_guard.forget_evidence(ctx, file)
        elif isinstance(ctx.extra, dict) and ctx.extra.get(org_guard.EVIDENCE_KEY):
            import copy
            from types import SimpleNamespace
            probe = SimpleNamespace(extra={org_guard.EVIDENCE_KEY: copy.deepcopy(ctx.extra[org_guard.EVIDENCE_KEY])})
            n += org_guard.forget_evidence(probe, file)
    except Exception:
        pass
    return n


def forget(org: str, site: str, file: str, sha1: str | None = None) -> dict:
    """Удалить файл из приёма и всё, что из него взято.

    Требование эколога: «удалять файл, чтобы данные из него не грузились».
    Убираем: сам файл и строку реестра; кандидатов из него (принятое
    откатывается, если не подтверждено другим файлом); акты/протоколы/
    паспорта/источники выбросов, извлечённые «целиком»; провенанс; снимки
    листов. Документ заносится в исключённые (по sha1) — повторная загрузка
    того же файла не примется, пока исключение не снято.

    ПЛ-204 (Х-63; волна ЗП-1, зона B9): имя файла не уникально («акт отходов
    2 кв 26.docx» объекта Б — два документа с разным содержимым), а удаление
    шло по имени — у одноимённых документов уходили данные обоих, а исключался
    последний принятый, какой бы ни имелся в виду. Теперь:
      * sha1 передан — удаляются только записи этого документа: кандидаты с
        doc = sha1, строка реестра приёма и исходник с этим sha1, снимки
        листов. Записи, привязанные лишь к ИМЕНИ файла (протоколы, акты в
        extra, провенанс, объекты, сведения сверки реквизитов), при другом
        документе с тем же именем не трогаются — чей он, не определить, а
        имя остаётся за оставшимся документом; их число — kept_by_name и
        строка note. Имя однозначно — как прежде, по имени;
      * sha1 не передан, а документов с этим именем несколько — отказ
        {"error": «… уточните документ …», "ambiguous": [...]}, ничего не
        удаляется;
      * sha1 не из этой площадки (или другого имени) — отказ, без удаления.
    Идёт приём этой площадки — SiteBusy (замок площадки, ПЛ-42)."""
    from ecodoc.core.waste_agg import apply_acts
    from ecodoc.intake import candidates, sources
    from ecodoc.intake.candidates import ACCEPTED, MANUAL, act_key, parse_key
    from ecodoc.parsers import page_image

    site_dir = workspace.site_dir(org, site)
    att = site_dir / "attachments"
    ask = str(sha1 or "").strip().lower()             # документ, выбранный пользователем
    res = {"file": file, "removed_file": False, "candidates": 0, "acts": 0,
           "fields": 0, "extras": 0, "objects": 0, "images": 0, "sha": "",
           "kept_by_name": 0}
    if ask and not re.fullmatch(r"[0-9a-f]{40}", ask):
        return {**res, "error": f"«{sha1}» — не sha1 документа; ничего не удалено"}
    with _busy_site(org, site, FORGET_WHAT):
        with _ATT_LOCK:
            reg, _by_sha, _names = _load_registry(att)
            rows = [r for r in reg if r.get("file") == file]
            # документы с этим именем: реестр источников (разобранные) и
            # реестр приёма (лежащие в attachments)
            known = list(dict.fromkeys(
                sources.shas_by_name(site_dir, file)
                + [str(r.get("sha1") or "") for r in rows if r.get("sha1")]))
            if ask and ask not in known:
                other = (sources.doc_by_sha(site_dir, ask) or {}).get("file")
                return {**res, "error": (f"документ sha1 {ask[:8]}… "
                                         + (f"принят под именем «{other}», а не «{file}»" if other
                                            else f"под именем «{file}» в площадке не найден")
                                         + " — ничего не удалено")}
            if not ask and len(known) > 1:
                return {**res, "ambiguous": [_doc_brief(site_dir, s) for s in known],
                        "error": (f"под именем «{file}» в площадке документов: {len(known)}, содержимое "
                                  "разное (sha1 " + ", ".join(s[:8] + "…" for s in known) + ") — уточните "
                                  "документ: удаление по одному имени убрало бы данные всех; ничего не удалено")}
            sha = ask or (known[0] if known else "")
            # имя однозначно — записи «по имени» принадлежат этому документу
            by_name = len(known) <= 1
            res["sha"] = sha
            if by_name:
                keep = [r for r in reg if r.get("file") != file]
            else:
                keep = [r for r in reg if not (r.get("file") == file and str(r.get("sha1") or "") == sha)]
            if len(keep) != len(reg):
                _save_registry(att, keep)
            p = att / file
            if (p.is_file() and file != "intake.json"
                    and not file.startswith("приём_")):
                mine_file = by_name
                if not mine_file:
                    try:
                        mine_file = _sha1(p) == sha
                    except OSError:
                        mine_file = False
                if mine_file:
                    p.unlink()
                    res["removed_file"] = True
        ctx = workspace.load_context(org, site)

        # кандидаты из этого файла: откатить принятое, записи удалить. Имя
        # неоднозначно — только кандидаты с doc = sha1 этого документа
        store = candidates.Store(site_dir)
        if by_name:
            mine = [c for c in store.items
                    if c.file == file or (sha and c.doc and c.doc == sha)]
        else:
            mine = [c for c in store.items if c.doc and c.doc == sha]
            res["kept_by_name"] += sum(1 for c in store.items if c.file == file and not c.doc)
        mine_ids = {id(c) for c in mine}
        others = [c for c in store.items if id(c) not in mine_ids]
        for c in mine:
            if c.state not in (ACCEPTED, MANUAL):
                continue
            if any(o.key == c.key and o.state in (ACCEPTED, MANUAL) for o in others):
                continue                    # подтверждено другим документом
            coll, _sel, attr = parse_key(c.key)
            if coll == "waste_acts":
                want = c.key.rsplit(".", 1)[0]
                before = len(ctx.waste_acts)
                ctx.waste_acts = [a for a in ctx.waste_acts
                                  if act_key(a.fkko_code, a.date, a.receiver, a.mass) != want]
                res["acts"] += before - len(ctx.waste_acts)
                continue
            cur = candidates.read(ctx, c.key)
            if cur is None:
                continue
            if candidates._norm_value(c.key, cur) != candidates._norm_value(c.key, c.value):
                continue                    # в базе уже другое значение
            blank = "0" if attr in (candidates._DEC_ATTRS | candidates._INT_ATTRS) else ""
            if candidates.write(ctx, c.key, blank):
                res["fields"] += 1
        store.items = others
        res["candidates"] = len(mine)
        store.save()

        if by_name:
            _forget_by_name(ctx, file, res)
        else:
            # ПЛ-204: записи, привязанные только к имени файла, — у другого
            # документа с тем же именем; не трогаются, их число — в ответе
            res["kept_by_name"] += _forget_by_name(ctx, file, None)
            if res["kept_by_name"]:
                res["note"] = (f"под именем «{file}» в площадке есть другой документ — записи, привязанные "
                               f"только к имени файла ({res['kept_by_name']}: кандидаты без документа, "
                               "протоколы, акты, источник поля, сведения сверки реквизитов…), оставлены: "
                               "чьи они, по записи не определить; проверьте их во вкладках ДАННЫЕ и ОТХОДЫ")

        # снимки листов и реестр источников: документ исключается насовсем
        if sha:
            rec = sources.doc_by_sha(site_dir, sha) or {}
            pdir = page_image.pages_dir(site_dir)
            for name in (rec.get("images") or {}).values():
                try:
                    (pdir / name).unlink()
                    res["images"] += 1
                except OSError:
                    pass
            sources.exclude(site_dir, sha, file)

        apply_acts(ctx)                     # движение — из оставшихся актов
        workspace.save_context(org, site, ctx)
    return res


def _snap_sources(docs, rep, ctx: ReportContext, org: str, site: str) -> list[str]:
    """Снять картинки листов, на которых ИИ что-то нашёл, и записать паспорта
    документов в sources.json. Исходники на этом шаге ещё не удалены."""
    from ecodoc.intake import classify, sources
    from ecodoc.parsers import page_image

    site_dir = workspace.site_dir(org, site)
    att = site_dir / "attachments"
    _reg, _by_sha, _names = _load_registry(att)
    sha_of = {row.get("file"): row.get("sha1", "") for row in _reg}
    found_pages = dict(getattr(rep, "pages", {}) or {})
    # regex-разбор (реквизиты, коды НВОС) тоже отмечает листы — снимок нужен
    # и при загрузке без ИИ
    for name, fields in (ctx.provenance.get("_pages") or {}).items():
        found_pages.setdefault(name, {}).update(fields)
    notes, snapped = [], 0
    for doc in docs:
        name = doc.path.name
        # Х-22: документ из кэша текстов знает свой sha1 (analyze_stored) —
        # паспорт пишется ему, а не «записи с таким именем»
        own = getattr(doc, "sha1", "") if getattr(doc, "from_cache", False) else ""
        sha = (own or sha_of.get(name) or (_sha1(doc.path) if doc.path.exists() else "")
               or sources.sha_by_name(site_dir, name))
        if not sha:
            continue
        pages = {v.get("page") for v in (found_pages.get(name) or {}).values()
                 if isinstance(v, dict) and v.get("page")}
        images, note = ({}, "")
        is_source = (doc.path.is_file() and (not own or _sha1(doc.path) == own))
        if pages and is_source:
            images, note = page_image.capture(doc.path, pages, site_dir, sha)
            snapped += len(images)
        if note:
            notes.append(note)
        # класс документа (oos/pnoolr/passport/act…) — по нему сверка
        # отходов понимает, откуда пришло значение
        sources.remember(site_dir, sha, file=name, method=doc.method,
                         page_kind=getattr(doc, "page_kind", "page"),
                         pages_total=len(getattr(doc, "pages", []) or []),
                         images=images, doc_type=classify.classify(doc).kind,
                         size=doc.path.stat().st_size if is_source else 0)
    out = []
    if snapped:
        out.append(f"Сохранено листов-источников: {snapped} "
                   f"(смотрите «откуда взято» в Данных)")
    out += [f"  ⚠ {n}" for n in notes]      # ПЛ-230: все (было — первые пять)
    return out


def _purge_sources(att_dir: Path, names: list[str]) -> int:
    """Удалить ПРОАНАЛИЗИРОВАННЫЕ исходники (данные уже в базе context.json)
    и их записи из реестра intake.json. Файлы других чанков и отчёты приёма
    (приём_*) не трогаются. Возвращает число удалённых файлов."""
    if not att_dir.exists() or not names:
        return 0
    removed = 0
    targets = set(names)
    with _ATT_LOCK:
        for name in targets:
            p = att_dir / name
            if p.is_file() and not name.startswith("приём_") and name != "intake.json":
                try:
                    p.unlink(); removed += 1
                except OSError:
                    pass
        # реестр: убрать записи удалённых файлов, чтобы повторная загрузка
        # тех же документов переизвлекалась (акты дедуплицируются сами)
        reg, _by_sha, _names = _load_registry(att_dir)
        keep = [row for row in reg if row.get("file") not in targets]
        if len(keep) != len(reg):
            _save_registry(att_dir, keep)
    return removed
