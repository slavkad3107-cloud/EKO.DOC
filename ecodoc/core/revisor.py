"""Ревизор форм, ставок и НПА: регулярный прогон проверок без открытия программы.

Требование пользователя (план обучения, раздел 6): «агентная система, которая
будет постоянно искать формы, ставки, нормативы». Ревизор — первый контур этой
системы: по расписанию (задача планировщика `EcoDoc_Revisor`, понедельник 07:30)
или командой `ecodoc revise` он ВЫЗЫВАЕТ уже существующие проверки и складывает
их результат в один отчёт:

  0. контур смены АВТОЗАДАЧ        — есть ли задание `auto-task-queue` и идут
                                     ли смены (журнал, замок): без смен
                                     решения ревизора копятся без вопросов;
  1. `forms_registry.check_new()`  — новые/исчезнувшие бланки в папке «Формы»,
                                     новые слоты, папки вне реестра;
  2. `check_watch()`               — страницы-источники из watch/sources.json:
                                     ревизор сам скачивает страницу
                                     (`watcher._fetch_text`) и сравнивает со
                                     своим текстом в «тексты» по содержательной
                                     части страницы и редакции акта, не по хэшу
                                     (снимок плашки при запуске ему не указ —
                                     P8-52); без текста «не проверено»; статус
                                     «утратил силу» и срок действия, который
                                     истекает в полгода, — отдельное решение;
  3. `forms_norms.check_all()`     — бланки против НПА (признаки формы, даты);
  4. `rates_update.check_online()` — есть ли акт о ставках НВОС новее вшитого;
  5. каталог ФККО                  — файл в «Формах» против страницы rpn.gov.ru;
  6. `detect.refresh_openrouter_models()` + `health.check_all()` — модели ИИ.

Ревизор ничего не интерпретирует и ничего не выдумывает (урок DEX_ВЕРДИКТ:
панель выдумала «ПП 636 п. 12»): каждое утверждение в отчёте — с URL и цитатой
из скачанного текста, без цитаты — «не подтверждено». Что не удалось проверить
(сеть, тайм-аут, JS-страница) — так и пишется, с причиной.

Автоматически применяется только то, что обратимо и бэкапится: реестр форм
(`реестр-форм.json`, бэкап в папке ревизора), свои снимки и тексты
страниц-источников (папка «тексты»), список моделей
OpenRouter, кэш проверки моделей. Ставки — только машиночитаемый документ
через `rates_update.apply` (сам делает бэкап). Тексты форм, `NORMS`, ФККО,
константы генераторов — НИКОГДА: они идут в «требуют решения», а решение
принимает пользователь (вопрос в АВТОЗАДАЧИ\\ВОПРОСЫ.md готовит смена по
карточке [ekodoc-revizor]).

Результат: `<папка ревизора>\\ревизор_<ГГГГ-ММ-ДД>.md` и `state.json`
(последняя дата, необработанные изменения с ключами, хэши). Ключи изменений
устойчивы, поэтому повторный запуск не плодит дублей: изменение, уже
записанное в `state.json`, при следующем запуске лишь получает новую дату
`last_seen`. Состояния ключа: `pending` (ждёт смены) → `asked` (смена задала
вопрос В-NNN в ВОПРОСЫ.md — `mark_asked`) → `processed` (решено или закрыто с
причиной — `mark_processed`). Решения, которые лежат в `pending` дольше
недели, отчёт выносит отдельной строкой: смена обязана поставить по ним
вопрос или закрыть с причиной, а не копить (ревизия 28.10.2026, В13).

Папка ревизора: env `ECODOC_REVISOR_DIR`, иначе `~/OneDrive/II/ЭКОДОК/РЕВИЗОР`.
"""
from __future__ import annotations

import difflib
import hashlib
import html
import json
import os
import re
import shutil
import threading
import time
import traceback
import urllib.parse
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path

from ecodoc import __version__

STATE_FILE = "state.json"
TEXTS_DIR = "тексты"           # последние тексты страниц-источников (для цитат и diff)
BACKUP_DIR = "бэкапы"

# тайм-ауты, секунд: на один источник сети и на шаг целиком
SOURCE_TIMEOUT = 45
# watch: ~30 источников, у каждого одна загрузка не дольше SOURCE_TIMEOUT; шаг
# сам следит за бюджетом (источники, до которых не дошла очередь, — «не
# проверено» поимённо), а поток шага получает запас STEP_GRACE + загрузка
# текущего источника. Сумма всех пределов (≈1,5 ч) меньше предела задачи планировщика
# (2 ч), а state.json пишется после каждого шага — обрыв ничего не теряет.
# norms: бланки .doc (старый Word) читаются через конвертацию — по 80–170 с
# на файл (прогон 22.10.2026 21:00: пять .doc Росстата, шаг не уложился в 300 с)
STEP_TIMEOUTS = {"queue": 30, "forms": 120, "watch": 3000, "norms": 900, "rates": 120,
                 "fkko": 90, "models": 1500}
STEP_GRACE = 5

# шаги ревизора по порядку: (имя, заголовок, нужна ли сеть)
STEPS = [
    ("queue", "Контур смены АВТОЗАДАЧ (auto-task-queue)", False),
    ("forms", "Реестр бланков в папке «Формы»", False),
    ("watch", "Страницы-источники (watch/sources.json)", True),
    ("norms", "Бланки против НПА (forms_norms)", False),
    ("rates", "Ставки платы за НВОС", True),
    ("fkko", "Каталог ФККО", True),
    ("models", "Модели ИИ", True),
]

NOT_CONFIRMED = "нет — не подтверждено"
# решение в pending дольше этого — «копится без вопроса» (строка в шапке отчёта)
STALE_DAYS = 7


def _step_title(name: str) -> str:
    return next((t for n, t, _ in STEPS if n == name), name)


def report_dir() -> Path:
    env = os.environ.get("ECODOC_REVISOR_DIR", "")
    if env:
        return Path(env)
    return Path.home() / "OneDrive" / "II" / "ЭКОДОК" / "РЕВИЗОР"


@dataclass
class Item:
    """Одно утверждение ревизора."""
    key: str                    # устойчивый ключ (дедуп в state.json)
    kind: str                   # forms | watch | norms | rates | fkko | models
    title: str
    detail: str = ""
    url: str = ""               # откуда взято (страница или файл)
    quote: str = ""             # цитата из скачанного текста/файла; пусто → не подтверждено
    action: str = "decision"    # decision — требует решения; auto — применено; info — к сведению
    forms: list = field(default_factory=list)   # какие генераторы перепроверять


@dataclass
class StepResult:
    name: str
    title: str
    status: str = "ok"          # ok | changed | error | skipped
    items: list = field(default_factory=list)
    errors: list = field(default_factory=list)      # «не проверено: …»
    note: str = ""
    seconds: float = 0.0


# ── вспомогательное ───────────────────────────────────────────────────────────

def _guarded(fn, timeout: float, *args, **kwargs):
    """Выполнить fn в фоновом потоке не дольше timeout.

    Возвращает (результат, текст ошибки). Поток-демон: зависший запрос не
    держит процесс, а ревизор идёт дальше — ошибка одной проверки не рушит
    остальные."""
    box: dict = {}

    def _run():
        try:
            box["result"] = fn(*args, **kwargs)
        except Exception as e:               # noqa: BLE001 — любой сбой шага в отчёт
            box["error"] = f"{type(e).__name__}: {str(e)[:200]}"
            box["trace"] = traceback.format_exc()

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        return None, f"не завершилось за {int(timeout)} с (тайм-аут)"
    if "error" in box:
        return None, box["error"]
    return box.get("result"), None


def _quote(text: str, needle: str = "", width: int = 160) -> str:
    """Цитата из текста вокруг needle (или начало текста)."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return ""
    if needle and needle in text:
        i = text.find(needle)
        return text[max(0, i - width // 2): i + len(needle) + width // 2].strip()
    return text[:width].strip()


_TOKEN_RX = re.compile(r"[\w.,:/№-]+|\S")


def _tokens(text: str) -> list[str]:
    """Слова (даты «01.01.2024», номера «2409-р» — целиком) и знаки отдельно."""
    return _TOKEN_RX.findall(str(text or ""))


def _diff_snippet(old: str, new: str, limit: int = 3, width: int = 90) -> str:
    """Что изменилось между двумя текстами: первые фрагменты различий.

    Сравнение по словам, не по буквам: «01.01.2024» → «12.05.2025» должно
    читаться целиком, а не как «0» → «»."""
    a, b = _tokens(old), _tokens(new)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    parts = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        was, now = " ".join(a[i1:i2])[:width], " ".join(b[j1:j2])[:width]
        parts.append(f"было «{was}» → стало «{now}»")
        if len(parts) >= limit:
            break
    return "; ".join(parts)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _file_date(p: Path) -> str:
    try:
        return date.fromtimestamp(p.stat().st_mtime).isoformat()
    except OSError:
        return ""


# ── шаги ──────────────────────────────────────────────────────────────────────

AUTOTASKS_ENV = "ECODOC_AUTOTASKS_DIR"          # папка АВТОЗАДАЧ (тесты — временная)
SCHEDULED_ENV = "ECODOC_SCHEDULED_TASKS_DIR"    # ~/.claude/scheduled-tasks
QUEUE_TASK = "auto-task-queue"
QUEUE_IDLE_DAYS = 2      # смены идут каждые 30 мин: двое суток без записи — не идут
_JOURNAL_DATE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})")


def autotasks_dir() -> Path:
    env = os.environ.get(AUTOTASKS_ENV, "")
    return Path(env) if env else Path.home() / "OneDrive" / "II" / "АВТОЗАДАЧИ"


def scheduled_tasks_dir() -> Path:
    env = os.environ.get(SCHEDULED_ENV, "")
    return Path(env) if env else Path.home() / ".claude" / "scheduled-tasks"


def _journal_last(journal: Path) -> tuple[str, str]:
    """Последняя строка журнала смен с датой: (дата ISO, строка)."""
    try:
        lines = journal.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return "", ""
    for line in reversed(lines):
        m = _JOURNAL_DATE.match(line)
        if m:
            return m.group(1), line.strip()
    return "", ""


def check_queue(out_dir: Path, offline: bool = False) -> StepResult:
    """Контур смены: задание `auto-task-queue` приложения Claude и следы смен.

    Без смен карточка [ekodoc-revizor] не срабатывает, и решения ревизора
    копятся в pending без вопросов (ревизия 28.10.2026: задание пропадало из
    планировщика 14.09 и 28.10; 07.11.2026 — есть, но выключено). Список
    заданий приложения ревизору недоступен — он видит только файлы: папку
    задания (`~/.claude/scheduled-tasks/auto-task-queue/SKILL.md`), журнал
    смен `АВТОЗАДАЧИ\\ЖУРНАЛ.md` (каждая смена дописывает строку, даже
    «нечего делать» — ПРАВИЛА.md §2), замок `.lock` и выключатель
    `ПАУЗА.txt`. Так и пишет в отчёт; вывод «смены не идут» — решение."""
    res = StepResult("queue", _step_title("queue"))
    root = autotasks_dir()
    skill = scheduled_tasks_dir() / QUEUE_TASK / "SKILL.md"
    journal, lock, pause = root / "ЖУРНАЛ.md", root / ".lock", root / "ПАУЗА.txt"
    if not root.is_dir():
        res.status = "error"
        res.errors.append(f"не проверено: папки АВТОЗАДАЧ нет ({root})")
        return res
    today = date.today()
    last_day, last_line = _journal_last(journal)
    try:
        idle = (today - date.fromisoformat(last_day)).days if last_day else None
    except ValueError:
        last_day, idle = "", None
    facts = [f"SKILL.md задания: {'есть' if skill.exists() else 'НЕТ'} ({skill})",
             (f"журнал смен: последняя запись {last_day} ({idle} дн. назад)" if last_day
              else f"журнал смен: записей с датой нет ({journal})")]
    lock_day = ""
    if lock.exists():
        lock_day = _file_date(lock)
        age_h = (time.time() - lock.stat().st_mtime) / 3600
        facts.append(f"замок .lock от {lock_day}" + (" — протух (> 1 ч): смена оборвалась"
                                                      if age_h > 1 else " — смена идёт"))
    if pause.exists():
        facts.append("ПАУЗА.txt: есть — смены выключены пользователем")
    res.note = "; ".join(facts)
    quote = (f"ЖУРНАЛ.md: «{last_line[:160]}»" if last_line else "") \
        + (f"; .lock изменён {lock_day}" if lock_day else "")
    how = ("Ревизор видит только файлы — список и включённость заданий приложения Claude "
           "ему недоступны. Без смен карточка [ekodoc-revizor] не срабатывает, решения "
           "копятся в pending без вопросов. Что сделать: приложение Claude → "
           "«Запланированные задания» → auto-task-queue (включить, «Run now»); если "
           "задания нет — пересоздать тем же промптом (память avtozadachi-queue)")
    if pause.exists():
        res.items.append(Item(key="queue:paused", kind="queue",
                              title="смены АВТОЗАДАЧ выключены пользователем (ПАУЗА.txt)",
                              detail=res.note, url=str(pause), quote="файл ПАУЗА.txt есть",
                              action="info"))
        return res
    if not skill.exists():
        res.items.append(Item(key=f"queue:no-task:{last_day or 'никогда'}", kind="queue",
                              title="задания auto-task-queue нет: папки с SKILL.md не найдено",
                              detail=res.note + ". " + how, url=str(skill.parent),
                              quote=quote, action="decision"))
        res.status = "changed"
        return res
    if idle is None or idle > QUEUE_IDLE_DAYS:
        res.items.append(Item(
            key=f"queue:idle:{last_day or 'никогда'}", kind="queue",
            title=("смены АВТОЗАДАЧ не идут: журнал смен молчит "
                   + (f"{idle} дн. (последняя запись {last_day})" if last_day else "— записей нет")),
            detail=res.note + ". " + how, url=str(journal), quote=quote, action="decision"))
        res.status = "changed"
        return res
    res.items.append(Item(key="queue:ok", kind="queue",
                          title=f"смены АВТОЗАДАЧ идут: последняя запись журнала {last_day}",
                          detail=res.note, url=str(journal), quote=quote, action="info"))
    return res


def check_forms(out_dir: Path, offline: bool = False) -> StepResult:
    """Реестр бланков: что появилось/исчезло в «Формах» с прошлой проверки.

    Реестр `реестр-форм.json` переписывается (это и есть автоматическое
    применение; перед ним снимок копируется в папку ревизора), кроме режима
    ECODOC_FORMS_READONLY=1 — тогда только сравнение. Новый слот реестра,
    файлы с расширением, которое реестр раньше не учитывал, и файлы, которые
    слот стал видеть после изменения своего определения, — «к сведению»
    (учтены впервые, `forms_registry.split_added` — та же разбивка, что у
    проверки при запуске), а не решение по каждому файлу. Папка «Форм»,
    которую не читает ни один слот, — решение «завести слот» (ключ с хэшем
    состава папки: новый файл в ней поднимает решение снова)."""
    from ecodoc.core import forms_registry
    res = StepResult("forms", _step_title("forms"))
    base = forms_registry.root()
    if base is None:
        res.status = "error"
        res.errors.append("не проверено: папка «Формы» не найдена "
                          f"(ожидается {forms_registry.roots()[0]})")
        return res
    state = forms_registry.state_path()
    ro = forms_registry.readonly()
    backup = ""
    prev_files: list[str] = []
    if state and state.exists():
        if not ro:
            bdir = out_dir / BACKUP_DIR
            bdir.mkdir(parents=True, exist_ok=True)
            dst = bdir / f"{state.name}.bak-{_stamp()}"
            shutil.copy2(state, dst)
            backup = str(dst)
        prev_files = _registry_files(state)
    r = forms_registry.diff_registry()
    written = forms_registry.write_registry(r["now"])
    added, removed = r.get("added") or {}, r.get("removed") or {}
    prev_titles = set(r.get("prev_titles") or [])
    prev_exts = {e.lower() for e in (r.get("prev_exts") or [])}
    now_files = (set(prev_files) - {f for v in removed.values() for f in v}
                 | {f for v in added.values() for f in v})
    if r.get("first_run"):
        # реестра не было: все файлы «новые» только формально — сравнивать
        # не с чем, решений по каждому не ставим, следующий запуск сравнит
        res.note = (f"первая проверка: реестр создан ({sum(len(v) for v in added.values())} "
                    "файлов), сравнивать было не с чем")
        res.items.append(Item(
            key="forms:registry", kind="forms",
            title="реестр форм создан" if written
            else "реестр форм не записан (только чтение): сравнивать было не с чем",
            detail="прежнего реестра не было", url=str(state or ""),
            quote=f"{state.name} записан {date.today().isoformat()}" if (state and written) else "",
            action="auto" if written else "info"))
        _unslotted_items(res, base, out_dir)
        res.status = "changed" if any(i.action == "decision" for i in res.items) else "ok"
        return res
    # учтённые впервые (новый слот, новое расширение, расширенный слот) — к
    # сведению; та же разбивка, что у проверки при запуске (check_new)
    fresh_all, first_all = forms_registry.split_added(r)
    for title, files in first_all.items():
        forms = [t for t in [_slot_code(title)] if t]
        slot_dir = _slot_folder(title)
        url = str(base / slot_dir) if slot_dir else str(base)
        if title not in prev_titles:
            # слот добавлен в реестр (SLOTS) после прошлой проверки: его файлы
            # лежали в «Формах» и раньше — учтены впервые, это не новые бланки
            res.items.append(Item(
                key=f"forms:new-slot:{title}", kind="forms",
                title=f"новый слот реестра «{title}»: учтено файлов — {len(files)}",
                detail="файлы: " + "; ".join(files[:12]) + (" …" if len(files) > 12 else "")
                + ". Слот добавлен в forms_registry.SLOTS; бланки не новые — решений по ним нет",
                url=url, quote=_files_quote(base, files), action="info", forms=forms))
            continue
        by_ext = [f for f in files if Path(f).suffix.lower() not in prev_exts]
        if by_ext:
            res.items.append(Item(
                key=f"forms:new-ext:{title}", kind="forms",
                title=f"«{title}»: впервые учтены файлы с расширениями "
                      + ", ".join(sorted({Path(f).suffix.lower() for f in by_ext}))
                      + f" — {len(by_ext)}",
                detail="файлы: " + "; ".join(by_ext[:12]) + (" …" if len(by_ext) > 12 else "")
                + ". Реестр стал учитывать .txt/.rtf/.xml (тексты НПА, XML-шаблоны) — "
                  "файлы не новые, решений по ним нет",
                url=url, quote=_files_quote(base, by_ext), action="info", forms=forms))
        wider = [f for f in files if f not in set(by_ext)]
        if wider:
            res.items.append(Item(
                key=f"forms:slot-extended:{title}", kind="forms",
                title=f"«{title}»: слот стал видеть файлы, которые лежали в «Формах» и раньше — "
                      f"{len(wider)}",
                detail="файлы: " + "; ".join(wider[:12]) + (" …" if len(wider) > 12 else "")
                + ". Определение слота (папка/ключевые слова) изменено в forms_registry.SLOTS; "
                  "прежнее определение эти файлы не видело — бланки не новые, решений по ним нет",
                url=url, quote=_files_quote(base, wider), action="info", forms=forms))
    # новая проектная папка (объект со своими подпапками «на подпись», «ред.
    # формат»…) — одно решение «внедрять ли», а не по карточке на каждый файл
    for title, files in fresh_all.items():
        forms = [t for t in [_slot_code(title)] if t]
        groups, singles = _group_by_new_folder(files, _dirs_of(prev_files))
        for folder, fl in groups.items():
            first = base / fl[0]
            res.items.append(Item(
                key=f"forms:added-folder:{title}:{folder}", kind="forms",
                title=f"новая папка в «Формы»: {title} — {folder} ({len(fl)} файл(ов))",
                detail="файлы: " + "; ".join(Path(f).relative_to(folder).as_posix() for f in fl)
                + ". По п. 5 раздела 6 плана смена делает один инвентарь папки "
                  "(ИНВЕНТАРЬ_ФОРМЫ.md §4), сравнение с генератором и ставит один "
                  "вопрос «внедрять ли»",
                url=str(base / folder),
                quote=f"{len(fl)} файл(ов), первый {first.name}, {first.stat().st_size} байт, "
                      f"изменён {_file_date(first)}" if first.exists() else "",
                action="decision", forms=forms))
        for f in singles:
            p = base / f
            res.items.append(Item(
                key=f"forms:added:{title}:{f}", kind="forms",
                title=f"новый файл в «Формы»: {title} — {f}",
                detail="документ появился в папке бланков; по п. 5 раздела 6 плана "
                       "смена делает инвентарь (ИНВЕНТАРЬ_ФОРМЫ.md §4), сравнение "
                       "с генератором и ставит вопрос «внедрять ли»",
                url=str(p),
                quote=f"файл {p.name}, {p.stat().st_size} байт, изменён {_file_date(p)}"
                if p.exists() else "",
                action="decision", forms=forms))
    for title, files in removed.items():
        groups, singles = _group_by_new_folder(files, _dirs_of(now_files))
        forms = [t for t in [_slot_code(title)] if t]
        for folder, fl in groups.items():
            res.items.append(Item(
                key=f"forms:removed-folder:{title}:{folder}", kind="forms",
                title=f"папка исчезла из «Формы»: {title} — {folder} ({len(fl)} файл(ов))",
                detail="файлы, которые были в реестре: "
                       + "; ".join(Path(f).relative_to(folder).as_posix() for f in fl),
                url=str(base / folder),
                quote="папки нет на диске (проверено listdir)"
                if not (base / folder).exists() else "папка есть, файлов в ней нет",
                action="decision", forms=forms))
        for f in singles:
            res.items.append(Item(
                key=f"forms:removed:{title}:{f}", kind="forms",
                title=f"файл исчез из «Формы»: {title} — {f}",
                detail="бланк, который был в реестре, на диске больше не найден",
                url=str(base / f), quote="файла нет на диске (проверено listdir)",
                action="decision", forms=forms))
    n_add = sum(len(v) for v in added.values())
    n_rem = sum(len(v) for v in removed.values())
    n_first = sum(len(v) for v in first_all.values())
    if n_first:
        res.note = f"учтено впервые (расширен реестр): {n_first} файл(ов) — не новые бланки"
    if written:
        res.items.append(Item(
            key="forms:registry", kind="forms",
            title=f"реестр форм обновлён: +{n_add} / −{n_rem}"
                  + (f" (из них учтено впервые {n_first})" if n_first else ""),
            detail=("бэкап прежнего реестра: " + backup) if backup else "прежнего реестра не было",
            url=str(state or ""), quote=f"{state.name} перезаписан {date.today().isoformat()}"
            if state else "", action="auto"))
    else:
        res.items.append(Item(
            key="forms:registry", kind="forms",
            title=f"реестр форм не перезаписан (только чтение): +{n_add} / −{n_rem}"
                  + (f" (из них учтено впервые {n_first})" if n_first else ""),
            detail=f"{forms_registry.READONLY_ENV}=1 — сравнение без записи; следующий "
                   "обычный запуск покажет те же изменения",
            url=str(state or ""), quote=f"{state.name if state else 'реестр'} не изменялся "
                                        f"(режим только чтения)", action="info"))
    _unslotted_items(res, base, out_dir)
    res.status = "changed" if (n_add - n_first or n_rem
                               or any(i.action == "decision" for i in res.items)) else "ok"
    return res


def _files_quote(base: Path, files: list[str]) -> str:
    first = base / files[0] if files else None
    if first is None or not first.exists():
        return ""
    return (f"{len(files)} файл(ов), первый {first.name}, {first.stat().st_size} байт, "
            f"изменён {_file_date(first)}")


UNSLOTTED_PREFIX = "forms:unslotted:"
_UNSLOTTED_KEY_RX = re.compile(r"^forms:unslotted:(.*?)(?::([0-9a-f]{8}))?$")
_UNSLOTTED_TAIL = ". Ни один слот forms_registry.SLOTS"


def _unslotted_key(folder: str, files: list[str]) -> str:
    """Ключ решения «папка «Форм» вне реестра» — с хэшем состава папки:
    постоянный ключ forms:unslotted:<папка> после закрытия глушил папку
    навсегда — новые файлы в ней (и в корне «Форм») больше не поднимались
    (ревью 07.11.2026). Состав изменился — новый ключ, новое решение; одно
    открытое решение на папку (`_merge_decisions` заменяет прежнее)."""
    return f"{UNSLOTTED_PREFIX}{folder}:{_sha(chr(10).join(sorted(files)))[:8]}"


def _unslotted_prev(out_dir: Path | None) -> dict[str, tuple[str, str, dict]]:
    """Прежние решения по папкам вне реестра из state.json ревизора:
    {папка: (ключ, состояние, запись)} — последнее по дате."""
    if out_dir is None:
        return {}
    try:
        st = load_state(out_dir)
    except OSError:
        return {}
    out: dict[str, tuple[str, str, dict]] = {}
    for sec in ("processed", "asked", "pending"):
        for k, rec in (st.get(sec) or {}).items():
            m = _UNSLOTTED_KEY_RX.match(k)
            if not m or not isinstance(rec, dict):
                continue
            day = str(rec.get("processed") or rec.get("asked") or rec.get("last_seen") or "")
            have = out.get(m.group(1))
            if have is None or day >= str(have[2].get("processed") or have[2].get("asked")
                                          or have[2].get("last_seen") or ""):
                out[m.group(1)] = (k, sec, rec)
    return out


def _listed_files(detail: str) -> list[str] | None:
    """Список файлов из карточки «папка вне реестра» (None — список был
    обрезан « …» или не разобран)."""
    d = str(detail or "")
    if not d.startswith("файлы: ") or _UNSLOTTED_TAIL not in d:
        return None
    body = d[len("файлы: "):d.index(_UNSLOTTED_TAIL)]
    if body.endswith(" …"):
        return None
    return [x for x in body.split("; ") if x]


def _unslotted_items(res: StepResult, base: Path, out_dir: Path | None = None) -> None:
    """Папки «Форм», которых не читает ни один слот, — решение «завести слот»
    (30.10.2026 «Отчетность\\Декларация о соответствии сточных вод» выпала
    из реестра молча: scan() смотрит только папки слотов). Ключ — с хэшем
    состава папки: после закрытия решения новый файл в той же папке
    поднимает его снова, с перечнем того, что изменилось."""
    from ecodoc.core import forms_registry
    try:
        loose = forms_registry.unslotted()
    except OSError as e:
        res.errors.append(f"не проверено: папки «Форм» вне реестра — {e}")
        return
    prev = _unslotted_prev(out_dir)
    for folder, files in loose.items():
        where = "корень «Форм»" if folder == "." else folder
        key = _unslotted_key(folder, files)
        since = ""
        old = prev.get(folder)
        was = _listed_files(old[2].get("detail", "")) if old else None
        if old and old[0] != key and not (was is not None and sorted(was) == sorted(files)):
            state_ru = {"processed": "закрыто", "asked": "вопрос задан",
                        "pending": "ждёт решения"}[old[1]]
            when = old[2].get("processed") or old[2].get("asked") or old[2].get("first_seen") or "?"
            since = (f". Состав папки изменился после прежнего решения `{old[0]}` ({state_ru} "
                     f"{when}" + (f": {str(old[2].get('note'))[:160]}" if old[2].get("note") else "")
                     + ")")
            if was is not None:
                plus = [f for f in files if f not in set(was)]
                minus = [f for f in was if f not in set(files)]
                since += ((": появились — " + "; ".join(plus[:12]) + (" …" if len(plus) > 12 else ""))
                          if plus else "") + (("; исчезли — " + "; ".join(minus[:12])) if minus else "")
            else:
                m = re.search(r"\((\d+) файл", str(old[2].get("title") or ""))
                since += f": было {m.group(1) if m else '?'} файл(ов), стало {len(files)}"
        res.items.append(Item(
            key=key, kind="forms",
            title=f"папка «Форм» вне реестра: {where} ({len(files)} файл(ов))",
            detail="файлы: " + "; ".join(files[:12]) + (" …" if len(files) > 12 else "")
            + _UNSLOTTED_TAIL + " эту папку не читает: бланк/образец не "
              "попадает ни в реестр, ни в сверку с НПА. Решение: завести слот (код — если "
              "ЭкоДок генерирует такой документ) и, для образца генерируемого документа, — "
              "инвентарь по ИНВЕНТАРЬ_ФОРМЫ.md §4 и вопрос «учить ли по нему»" + since,
            url=str(base if folder == "." else base / folder),
            quote=_files_quote(base, files), action="decision"))


def _slot_code(title: str) -> str:
    from ecodoc.core import forms_registry
    return next((s.code for s in forms_registry.SLOTS if s.title == title), "")


def _slot_folder(title: str) -> str:
    from ecodoc.core import forms_registry
    return next((s.folder for s in forms_registry.SLOTS if s.title == title), "")


def _registry_files(state: Path) -> list[str]:
    """Все пути из реестра форм (относительно папки «Формы»)."""
    try:
        data = json.loads(state.read_text(encoding="utf-8-sig")).get("forms", {})
    except (OSError, ValueError):
        return []
    return [f for v in data.values() if isinstance(v, list) for f in v if isinstance(f, str)]


def _dirs_of(files) -> set[str]:
    """Все папки (и их родители), в которых лежат файлы реестра, плюс сами
    папки слотов: файл прямо в папке слота — всегда отдельная карточка."""
    from ecodoc.core import forms_registry
    out: set[str] = set()
    chains = [Path(f).parts[:-1] for f in files]
    chains += [Path(s.folder).parts for s in forms_registry.SLOTS if s.folder]
    for parts in chains:
        for i in range(1, len(parts) + 1):
            out.add(str(Path(*parts[:i])))
    return out


def _group_by_new_folder(files: list[str], known_dirs: set[str]) -> tuple[dict, list]:
    """Разложить пути: {новая папка: [файлы]} и файлы поодиночке.

    Папка «новая», если ни одного файла в ней (и в её подпапках) прежний
    реестр не знал: первая такая папка на пути файла — его группа. Файл
    прямо в папке слота или в папке, которая уже была, — отдельная карточка."""
    groups: dict[str, list[str]] = {}
    singles: list[str] = []
    for f in files:
        parts = Path(f).parts[:-1]
        folder = next((str(Path(*parts[:i])) for i in range(1, len(parts) + 1)
                       if str(Path(*parts[:i])) not in known_dirs), "")
        if folder:
            groups.setdefault(folder, []).append(f)
        else:
            singles.append(f)
    return groups, singles


def _sources_section(key: str) -> list[dict]:
    from ecodoc.watch import watcher
    try:
        data = json.loads(watcher.SOURCES_PATH.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    return [s for s in data.get(key, []) if isinstance(s, dict)]


def load_unconfirmed() -> list[dict]:
    """Карточки источников, которые при разведке не открылись (ключ
    `unconfirmed` в sources.json): в активную проверку не входят, в отчёте
    перечисляются как «не проверено»."""
    return _sources_section("unconfirmed")


def load_inactive() -> list[dict]:
    """Карточки, выведенные из проверки с причиной (ключ `inactive`): акт
    утратил силу, изменяющий акт учтён в карточке основного, страница
    исчезла (404) и заменена, номер акта не найден в официальном
    опубликовании. Не «не проверено», а к сведению — у каждой причина."""
    return _sources_section("inactive")


# ── содержательная часть страницы-источника ──────────────────────────────────
# Хэш страницы меняется, когда меняется не акт, а обвязка сайта (прогоны 26.10
# и 02.11.2026): rulaws.ru — подвал «Законы Российской Федерации …» с
# последними законами (15 ложных «изменилось» 02.11 с одинаковой цитатой
# «было «03.07.2016» → стало «19.10.2026»…»); consultant.ru — по будням до
# 20:00 вместо оглавления заглушка «доступен по расписанию» (ложное
# «изменилось» СанПиН 26.10). Изменение подтверждается по тексту документа
# (между якорями профиля) и по редакции в заголовке; хэш — только сигнал.
#   start / end — регулярные выражения: начало текста документа и начало
#   подвала; stub — фраза заглушки: тогда сравнивается заголовок с редакцией.
# Карточка sources.json может задать свои якоря полем "content": {"start",
# "end", "stub"} — дословные фразы (страницы без профиля сайта).
SITE_PROFILES: dict[str, dict] = {
    "rulaws.ru": {"start": r"действующее законодательство Российской Федерации",
                  "end": r"\sКодексы РФ Арбитражный процессуальный кодекс"},
    "consultant.ru": {"start": r"Главная Документы",
                      "end": r"\s(?:Гражданский кодекс \(ГК РФ\)|Контактная информация)",
                      "stub": r"Этот документ в некоммерческой версии КонсультантПлюс "
                              r"доступен по расписанию"},
}
# редакция в заголовке — вся скобка: «(ред. от 02.02.2026)» и «(ред. от
# 02.02.2026, с изм. от 10.11.2026)» (КонсультантПлюс, № 346, 14.11.2026:
# прежнее «\(ред. от дата\)» вторую не находило — выходило «без отметки
# «ред.»», ложная цитата, а при заглушке новая редакция пропускалась молча).
# 26.11.2026 заголовок № 346 — «(ред. от 02.02.2026, с изм. от 18.11.2026)»
# (изменения о формах сельского хозяйства; 4-ОС с 01.01.2027 — по № 382):
# смену даты «с изм.» ревизор показывает одним решением, как и положено
_RED_RX = re.compile(r"\(ред\.\s*от\s*(\d{2}\.\d{2}\.\d{4})[^()]*\)")
# «с изм. от …» в той же скобке или своей «(с изм. от …)» — смена этих дат
# тоже изменение (даты без «от» — «с изм. и доп., вступ. в силу с …» — у _VST_RX)
_IZM_PAREN_RX = re.compile(r"\((?:ред\.\s*от\s*\d{2}\.\d{2}\.\d{4}[^()]*|с\s+изм\.\s*от[^()]*)\)")
_IZM_RX = re.compile(r"изм\.\s*от\s*((?:\d{2}\.\d{2}\.\d{4}(?:\s*(?:,|и)\s*(?=\d{2}\.))?)+)")
_DATE_RX = re.compile(r"\d{2}\.\d{2}\.\d{4}")
_VST_RX = re.compile(r"вступ\.\s*в\s*силу\s*с\s*(\d{2}\.\d{2}\.\d{4})")
# плашки статуса акта (КонсультантПлюс) — решение, даже если страница не
# менялась: «утратил силу» на карточке № 1021 стояла с первого снимка 22.10
_STATUS_RX = re.compile(
    r"Документ утратил силу или отменен"
    r"|Документ утрачивает силу с \d{1,2} [а-я]+ \d{4} (?:года|г\.)(?:[^.]|\.(?=\d)){0,200}"
    r"|Документ не вступил в силу"
    r"|Подготовлена редакция документа с изменениями, не вступившими в силу")
# «Срок действия документа ограничен 1 сентября 2032 года», «Срок действия
# правил , утв. данным документом, ограничен 1 марта 2027 года» (СанПиН
# 1.2.3685-21 — на него опираются генераторы НДВ, ПЭК, инвентаризации, ДВОС…;
# ревью 07.11.2026: до даты меньше четырёх месяцев, а ревизор молчал).
# Решение — только когда до даты меньше EXPIRY_WARN_DAYS (или она прошла):
# далёкие сроки (№ 173 — 2030, № 228 — 2032) не дёргают смену.
_EXPIRY_RX = re.compile(
    r"Срок действия(?:[^.«»]|\.(?=\s[а-яё])){0,120}?ограничен\s+(\d{1,2})\s+([а-я]+)\s+(\d{4})"
    r"\s*(?:года|г\.)")
EXPIRY_WARN_DAYS = 183
_MONTHS_GEN = {"января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
               "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11,
               "декабря": 12}
# срок в самом тексте акта, а не плашкой сайта: «3. Установить срок действия
# санитарных правил и норм СанПиН 2.1.3684-21 "…" до 01.03.2027» (Гарант,
# base.garant.ru/400289764, 26.11.2026). Где искать — поле карточки
# "expiry": {"after": "<дословная фраза перед датой>"}; дата — первое «до
# ДД.ММ.ГГГГ» в EXPIRY_SPAN знаков после фразы. Плашка — «<фраза> … до <дата>».
EXPIRY_SPAN = 800
_EXPIRY_TO_RX = re.compile(r"срок\s+действия.{0,200}?\bдо\s+(\d{2})\.(\d{2})\.(\d{4})(?!\d)",
                           re.I | re.S)
_TO_DATE_RX = re.compile(r"\bдо\s+(\d{2}\.\d{2}\.\d{4})(?!\d)")


def expiry_date(mark: str) -> date | None:
    """Дата из плашки «Срок действия … ограничен <д месяца гггг> года» или из
    срока в тексте акта «… срок действия … до ДД.ММ.ГГГГ» (поле карточки
    "expiry")."""
    m = _EXPIRY_RX.search(str(mark or ""))
    if m and m.group(2) in _MONTHS_GEN:
        try:
            return date(int(m.group(3)), _MONTHS_GEN[m.group(2)], int(m.group(1)))
        except ValueError:
            return None
    m = _EXPIRY_TO_RX.search(str(mark or ""))
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _card_expiry_after(src: dict) -> str:
    """Фраза срока действия из поля карточки "expiry" ("" — поля нет)."""
    exp = src.get("expiry")
    return str(exp.get("after") or "").strip() if isinstance(exp, dict) else ""


def _card_expiry_mark(src: dict, body: str) -> tuple[int, str, date] | None:
    """Срок действия по полю карточки "expiry" {"after": фраза}: (позиция,
    плашка «<фраза> … до <дата>», дата) или None — фразы или даты в тексте
    нет. Дата отдаётся сразу: фраза карточки не обязана содержать «срок
    действия» («Настоящие правила действуют … до …»), и разбирать плашку
    повторно (expiry_date) нельзя — срок терялся бы молча."""
    after = _card_expiry_after(src)
    if not after:
        return None
    i = body.find(after)
    if i < 0:
        return None
    m = _TO_DATE_RX.search(body, i + len(after), i + len(after) + EXPIRY_SPAN)
    if not m:
        return None
    try:
        end = datetime.strptime(m.group(1), "%d.%m.%Y").date()
    except ValueError:
        return None
    return i, f"{after} … до {m.group(1)}", end


def _profile(src: dict) -> dict:
    own = src.get("content")
    if isinstance(own, dict) and any(own.get(k) for k in ("start", "end", "stub")):
        return {k: re.escape(str(v)) for k, v in own.items()
                if k in ("start", "end", "stub") and v}
    host = urllib.parse.urlparse(str(src.get("url") or "")).netloc.lower().split(":")[0]
    for dom, prof in SITE_PROFILES.items():
        if host == dom or host.endswith("." + dom):
            return prof
    return {}


def _ws(text: str) -> str:
    return re.sub(r"\s+", " ", _unescape(str(text or ""))).strip()


def content_view(src: dict, text: str) -> dict:
    """Содержательная часть страницы: {body, edition, stub, found, profiled}.

    body — текст документа без обвязки сайта (вся страница, если профиля
    нет); edition — «ред. от …; изм. от …; вступ. в силу с …» из заголовка
    акта;
    stub — сайт показал заглушку вместо текста (тогда body — только
    заголовок); found — якоря профиля найдены."""
    t = _ws(text)
    prof = _profile(src)
    out = {"body": t, "edition": "", "stub": False, "found": True, "profiled": bool(prof)}
    if prof:
        i, j = 0, len(t)
        m = re.search(prof["start"], t) if prof.get("start") else None
        if prof.get("start") and not m:
            out.update(body="", found=False)
        else:
            i = m.end() if m else 0
            m2 = re.search(prof["end"], t[i:]) if prof.get("end") else None
            if prof.get("end") and not m2:
                out.update(body="", found=False)
            else:
                j = i + m2.start() if m2 else len(t)
                body = t[i:j].strip()
                ms = re.search(prof["stub"], body) if prof.get("stub") else None
                if ms:
                    out["stub"] = True
                    body = body[:ms.start()].strip()
                out["body"] = body
    # заголовок: <title> страницы (до « \ » у КонсультантПлюс) и начало текста
    k = t.find(" \\ ")
    title = t[:k] if 0 < k < 700 else t[:400]
    red = sorted(set(_RED_RX.findall(title)))
    izm = sorted({d for p in _IZM_PAREN_RX.findall(title) for m in _IZM_RX.findall(p)
                  for d in _DATE_RX.findall(m)})
    vst = _VST_RX.search(out["body"][:1500] if out["body"] else t[:1500])
    out["edition"] = ("ред. от " + ", ".join(red) if red else "без отметки «ред.»") \
        + (f"; изм. от {', '.join(izm)}" if izm else "") \
        + (f"; вступ. в силу с {vst.group(1)}" if vst else "")
    return out


def compare_content(src: dict, old_text: str, new_text: str) -> tuple[str, str, str]:
    """Сравнить две версии страницы по содержанию: (вердикт, цитата, пояснение).

    Вердикт: same — текст документа и редакция те же (менялась обвязка);
    changed — изменилось содержание (цитата — diff текста документа, без
    меню и подвала)."""
    a, b = content_view(src, old_text), content_view(src, new_text)
    if not a["profiled"]:
        if a["body"] == b["body"]:
            return "same", "", "текст страницы тот же (отличалась только кодировка/пробелы)"
        return "changed", _diff_snippet(a["body"], b["body"]), ""
    if not (a["found"] and b["found"]):
        return ("changed", _diff_snippet(_ws(old_text), _ws(new_text)),
                "содержательную часть страницы выделить не удалось (якоря профиля сайта не "
                "найдены — вёрстка изменилась?), сравнение по всей странице")
    if a["stub"] or b["stub"]:
        why = ("сайт показал заглушку вместо текста документа — сравнение по заголовку "
               "и редакции акта")
        if a["edition"] == b["edition"]:
            return "same", "", why
        return "changed", f"было «{a['edition']}» → стало «{b['edition']}»", why
    if a["body"] == b["body"] and a["edition"] == b["edition"]:
        return "same", "", ""
    quote = _diff_snippet(a["body"], b["body"])
    if a["edition"] != b["edition"]:
        quote = "; ".join(x for x in (f"редакция: было «{a['edition']}» → стало «{b['edition']}»",
                                      quote) if x)
    return "changed", quote, "сравнение по тексту документа (без меню и подвала сайта)"


NO_BODY_NOTE = ("текст документа на странице не найден (якоря профиля сайта): сайт отдал "
                "служебную страницу (защита от роботов, ошибка) или сменил вёрстку — если "
                "повторяется, нужен новый профиль сайта")


def page_usable(src: dict, text: str) -> tuple[bool, str]:
    """Годится ли скачанная страница в базу сравнения: (да/нет, причина).

    Пустая страница и страница профильного сайта без якорей текста документа
    (анти-бот «Доступ временно ограничен» с HTTP 200, страница ошибки) — нет:
    такую страницу сторож и ревизор не сравнивают и сохранённый текст ею не
    затирают (ревью ЗП-1 X2, 14.11.2026: иначе — ложное «изменилось», а когда
    сайт отдавал настоящую страницу — второе, и база сравнения терялась)."""
    if not str(text or "").strip():
        return False, "сайт вернул пустую страницу"
    v = content_view(src, text)
    if v["profiled"] and not v["found"]:
        return False, NO_BODY_NOTE
    return True, ""


def status_marks(src: dict, text: str, today: date | None = None) -> list[str]:
    """Плашки статуса акта в начале текста документа («Документ утратил силу
    или отменен», «Документ утрачивает силу с …», «не вступил в силу»…) и
    «Срок действия … ограничен <дата>» (или срок в тексте акта по полю
    карточки "expiry"), если до даты меньше EXPIRY_WARN_DAYS дней или она
    прошла. Порядок — как на странице."""
    return [m for m, _ in _status_marks_dated(src, text, today)]


def _status_marks_dated(src: dict, text: str,
                        today: date | None = None) -> list[tuple[str, date | None]]:
    """`status_marks` с датой срока у каждой плашки (None — плашка статуса без
    срока): срок по полю карточки "expiry" берётся из `_card_expiry_mark`
    напрямую, без повторного разбора плашки."""
    v = content_view(src, text)
    body = v["body"] or _ws(text)
    head = body[:1200]
    today = today or date.today()
    found: list[tuple[int, str, date | None]] = []
    for m in _STATUS_RX.finditer(head):
        found.append((m.start(), m.group(0).strip().rstrip("."), None))
    for m in _EXPIRY_RX.finditer(head):
        end = expiry_date(m.group(0))
        if end is not None and (end - today).days <= EXPIRY_WARN_DAYS:
            found.append((m.start(), m.group(0).strip(), end))
    card = _card_expiry_mark(src, body)
    if card is not None and (card[2] - today).days <= EXPIRY_WARN_DAYS:
        found.append(card)
    seen: list[tuple[str, date | None]] = []
    for _, s, end in sorted(found, key=lambda x: (x[0], x[1])):
        if s not in [x for x, _ in seen]:
            seen.append((s, end))
    return seen


def _card_expiry_unchecked(res: StepResult, src: dict, text: str) -> None:
    """Карточка с полем "expiry", а на пригодной странице нет её фразы или
    даты после неё (новая редакция пункта написана иначе, ошибка в карточке)
    — «не проверено»: иначе слежение за сроком тихо выключалось."""
    if not _card_expiry_after(src) or not str(text or "").strip():
        return
    if not page_usable(src, text)[0]:
        return
    v = content_view(src, text)
    sid = str(src.get("id") or "")
    if v["stub"]:
        msg = (f"не проверено (срок действия по карточке {sid}): сайт показал заглушку "
               f"вместо текста документа — срок не виден ({src.get('url') or ''})")
    elif _card_expiry_mark(src, v["body"] or _ws(text)) is None:
        msg = (f"не проверено (срок действия по карточке {sid}): фраза или дата не найдены "
               f"(«{_card_expiry_after(src)}» … до ДД.ММ.ГГГГ; {src.get('url') or ''})")
    else:
        return
    if msg not in res.errors:
        res.errors.append(msg)


def _status_item(res: StepResult, src: dict, text: str) -> None:
    _card_expiry_unchecked(res, src, text)
    dated = _status_marks_dated(src, text) if text else []
    marks = [m for m, _ in dated]
    if not marks:
        return
    sid = str(src.get("id") or "")
    key = f"watch:status:{sid}:{_sha(' | '.join(marks))[:8]}"
    if any(i.key == key for i in res.items):
        return
    terms = []
    for m, end in dated:
        if end is not None:
            left = (end - date.today()).days
            terms.append(f"срок действия {'истёк' if left < 0 else 'истекает'} "
                         f"{end:%d.%m.%Y} ({'прошло' if left < 0 else 'осталось'} "
                         f"{abs(left)} дн.)")
    res.items.append(Item(
        key=key, kind="watch",
        title=f"источник сообщает о статусе акта: {src.get('name') or sid}",
        detail="на странице: " + "; ".join(f"«{m}»" for m in marks)
        + (" — " + "; ".join(terms) if terms else "")
        + ". Ревизор статус не толкует: смена проверяет, какой акт действует"
        + (" (и будет действовать после окончания срока)" if terms else "")
        + ", и константы генераторов из «затрагивает» (forms_norms.NORMS, тексты форм)",
        url=str(src.get("url") or ""), quote=marks[0][:200], action="decision",
        forms=list(src.get("forms") or [])))


def _own_snap_path(out_dir: Path, sid: str) -> Path:
    """Свой снимок ревизора — рядом с его текстом: «тексты\\<id>.json».

    Снимок сторожа (~/.ecodoc/watch, его ведёт плашка «Проверка при запуске»)
    ревизор не читает и не пишет (P8-52, 14.11.2026): программу открывают
    ежедневно, ревизор идёт по понедельникам — с общим снимком плашка
    «съедала» настоящее изменение акта, и ревизор его больше не видел."""
    return Path(out_dir) / TEXTS_DIR / f"{sid}.json"


def _own_snap(out_dir: Path, sid: str) -> dict:
    """Свой прежний снимок источника ({} — снимка нет или он нечитаем)."""
    try:
        data = json.loads(_own_snap_path(out_dir, sid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _snap_url(out_dir: Path, sid: str) -> str:
    """Адрес, с которого ревизор снял свой прежний текст ("" — записи нет)."""
    return str(_own_snap(out_dir, sid).get("url") or "")


_ENTITY_RX = re.compile(r"&(?:#x[0-9a-fA-F]+|#\d+|[a-zA-Z]+);")


def _unescape(text: str) -> str:
    """Сущности HTML («&#x41E;» на publication.pravo.gov.ru) → буквы. Текст,
    сохранённый до появления этой функции, лежит в сущностях: раскрываем и
    его перед diff, иначе смена кодировки выглядела бы изменением страницы."""
    return html.unescape(text) if text and _ENTITY_RX.search(text) else text


def _save_snapshot(out_dir: Path, sid: str, url: str, saved_text: str, page_text: str) -> str:
    """Свой снимок ревизора («тексты\\<id>.json»): хэш сохранённого текста,
    хэш последней скачанной страницы (если они совпадают с новой загрузкой —
    страница та же, сравнивать нечего), адрес и дата. Пишется только после
    того, как текст страницы получен: тайм-аут источника снимок не трогает
    (иначе поток-зомби дописал бы снимок после отчёта, и изменение пропало
    бы молча). Возвращает хэш сохранённого текста."""
    digest = _sha(saved_text)
    p = _own_snap_path(out_dir, sid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(
        {"sha256": digest, "page_sha256": _sha(page_text), "date": date.today().isoformat(),
         "url": url, "length": len(saved_text)},
        ensure_ascii=False, indent=2), encoding="utf-8")
    return digest


def check_watch(out_dir: Path, offline: bool = False,
                source_timeout: float = SOURCE_TIMEOUT,
                result: StepResult | None = None,
                deadline: float | None = None) -> StepResult:
    """Страницы-источники: каждый источник — отдельно, с тайм-аутом.

    Ревизор не зависит от снимка сторожа (P8-52, 14.11.2026): страницу он
    скачивает сам (`watcher._fetch_text`, один раз на источник) и сравнивает
    со СВОИМ сохранённым текстом «тексты\\<id>.txt»; свой снимок
    («тексты\\<id>.json»: адрес, дата, хэши) пишет `_save_snapshot` после
    того, как текст получен, — зависший источник ничего не меняет на диске,
    а изменение не теряется. Снимок сторожа (~/.ecodoc/watch, плашка при
    запуске) ревизор не читает и не пишет: изменение, которое первой увидела
    плашка, ревизор всё равно покажет решением. `result` — объект, который
    шаг заполняет по ходу: при тайм-ауте шага целиком `run()` берёт то, что
    успело накопиться. `deadline` — бюджет шага в секундах: источники, до
    которых очередь не дошла, попадают в «не проверено» поимённо.

    Своего текста нет — первый снимок. Есть — «изменилось» ставится, если
    изменился текст документа или редакция в заголовке (`compare_content`);
    поменялась одна обвязка сайта — снимок обновляется молча (одна строка
    «применено автоматически»). Плашка статуса акта («утратил силу»…) —
    решение и на странице, которая не менялась. Карточка сменила адрес (url
    своего снимка ≠ url карточки) — снимок снимается заново, а не
    «изменилось». Пустая страница или страница профильного сайта без текста
    документа (`page_usable`: анти-бот, ошибка с HTTP 200) — «не проверено»,
    свой текст и снимок не тронуты; сохранённый текст сам без текста
    документа — снимок снимается заново."""
    from ecodoc.watch import watcher
    res = result if result is not None else StepResult("watch", _step_title("watch"))
    texts = out_dir / TEXTS_DIR
    texts.mkdir(parents=True, exist_ok=True)
    changed = 0
    markup: list[str] = []
    t0 = time.time()
    sources = watcher.load_sources()
    for n, src in enumerate(sources):
        sid = str(src.get("id") or "")
        name = str(src.get("name") or sid)
        url = str(src.get("url") or "")
        if deadline is not None and time.time() - t0 > deadline:
            rest = ", ".join(str(s.get("id") or "?") for s in sources[n:])
            res.errors.append(f"не проверено: шаг не уложился в {int(deadline)} с — "
                              f"не дошла очередь до {len(sources) - n} источников ({rest})")
            break
        tfile = texts / f"{sid}.txt"
        old = ""
        if tfile.exists():
            try:
                old = _unescape(tfile.read_text(encoding="utf-8"))
            except OSError:
                old = ""
        # одна загрузка на источник; чтение — почти весь бюджет источника
        # (медленный сайт waste.lenobl.ru 07.11.2026 за 20 с не отвечал)
        raw, err = _guarded(
            lambda u=url, s=max(20, int(source_timeout) - 5), ins=bool(src.get("allow_insecure")):
            watcher._fetch_text(u, timeout=s, allow_insecure=ins), source_timeout)
        if err or not raw:
            # без текста содержание не сверить (07.11.2026: waste.lenobl.ru не
            # ответил — вышло ложное решение без цитаты): свой снимок и текст
            # не трогаем — следующий запуск сверит снова; плашка статуса акта
            # из сохранённого текста видна и сегодня
            why_err = watcher._friendly(err) if err else "сайт вернул пустую страницу"
            res.errors.append(f"не проверено: {name} — {why_err}; снимок и текст ревизора "
                              f"не тронуты ({url})")
            if old:
                _status_item(res, src, old)
            continue
        text = _unescape(raw)
        usable, why_bad = page_usable(src, text)
        if not usable:
            # анти-бот / страница ошибки с HTTP 200 (якорей текста документа нет):
            # не сравниваем и не затираем ею свой текст — иначе два ложных
            # решения (на служебной странице и на возврате настоящей) и
            # потерянная база сравнения (ревью ЗП-1 X2, 14.11.2026)
            res.errors.append(f"не проверено: {name} — {why_bad}; снимок и текст ревизора "
                              f"не тронуты ({url})")
            if old:
                _status_item(res, src, old)
            continue
        snap = _own_snap(out_dir, sid)
        prev_url = str(snap.get("url") or "")
        moved = bool(prev_url) and prev_url != url
        # сохранённый текст сам без текста документа (служебная страница,
        # сохранённая до этой проверки) — базы нет: снимок снимается заново
        old_ok, old_why = page_usable(src, old) if (old and not moved) else (True, "")
        broken = not old_ok
        if old and not moved and not broken and (
                text == old or snap.get("page_sha256") == _sha(text)):
            # страница та же, что при прошлой загрузке (или та же заглушка сайта
            # при сохранённом полном тексте) — сравнивать нечего; плашка
            # «утратил силу» могла стоять с первого снимка: смотрим сохранённый
            # текст. Текст есть, а своего снимка нет (тексты прежних версий
            # ревизора) — записать снимок: адрес нужен для смены карточки
            if not snap:
                try:
                    _save_snapshot(out_dir, sid, url, old, text)
                except OSError:
                    pass
            _status_item(res, src, old)
            continue
        since = str(snap.get("date") or (_file_date(tfile) if old else ""))
        st = "new" if (not old or moved or broken) else "compared"
        verdict, quote, why = "changed", "", ""
        if st == "new":
            quote = _quote(content_view(src, text)["body"] or text)
        else:
            verdict, quote, why = compare_content(src, old, text)
        # заглушка сайта (consultant.ru по будням до 20:00) с той же редакцией
        # не затирает сохранённый полный текст: по нему видны плашки статуса и
        # срока действия (СанПиН «ограничен 1 марта 2027 года» в заглушке не
        # виден) и с ним сравнит следующий запуск
        keep_full = bool(st != "new" and verdict == "same"
                         and content_view(src, text)["stub"]
                         and not content_view(src, old)["stub"])
        saved = old if keep_full else text
        digest = ""
        snapshot_note = ""
        try:
            if not keep_full:
                tfile.write_text(text, encoding="utf-8")
            digest = _save_snapshot(out_dir, sid, url, saved, text)
        except OSError as e:
            snapshot_note = (f"; снимок не записан: {e} — следующий запуск сверит "
                             f"с прежним текстом снова")
        if st == "new":
            res.items.append(Item(
                key=f"watch:new:{sid}", kind="watch",
                title=f"снимок источника создан: {name}" if digest
                else f"снимок источника не создан: {name}",
                detail=("адрес карточки сменился (прежний снимок — с " + prev_url
                        + ") — снимок снят заново, сравнивать будет следующий запуск"
                        if moved else
                        f"сохранённый текст ревизора не годился в базу сравнения ({old_why}"
                        + (f"; сохранён {since}" if since else "")
                        + ") — снимок снят заново, сравнивать будет следующий запуск"
                        if broken else "первый снимок — сравнивать будет следующий запуск")
                + snapshot_note,
                url=url, quote=quote, action="auto",
                forms=list(src.get("forms") or [])))
            _status_item(res, src, text)
            continue
        if verdict == "same":
            markup.append(name + (f" ({why})" if why else "")
                          + ("; сохранён прежний полный текст" if keep_full else "")
                          + snapshot_note)
            _status_item(res, src, saved)
            continue
        changed += 1
        res.items.append(Item(
            key=f"watch:changed:{sid}:{_sha(text)[:12]}", kind="watch",
            title=f"страница изменилась: {name}",
            detail="текст страницы отличается от сохранённого ревизором"
            + (f" {since}" if since else "")
            + (f"; {why}" if why else "") + snapshot_note,
            url=url, quote=quote, action="decision",
            forms=list(src.get("forms") or [])))
        if digest:
            res.items.append(Item(
                key=f"watch:snapshot:{sid}", kind="watch",
                title=f"снимок ревизора обновлён: {name}",
                detail="новый текст и снимок — в папке ревизора «тексты»", url=url,
                quote=quote, action="auto"))
        _status_item(res, src, text)
    if markup:
        res.items.append(Item(
            key="watch:markup", kind="watch",
            title=f"изменилась только обвязка страниц, текст документов тот же: {len(markup)} — "
                  "снимки обновлены",
            detail="; ".join(markup) + ". Сравнение по тексту документа и редакции в "
                   "заголовке (без меню, подвала и заглушек сайта)",
            quote=f"текст документа совпал у {len(markup)} источник(ов)", action="auto"))
    for u in load_unconfirmed():
        res.errors.append(f"не проверено: {u.get('name', u.get('id', '?'))} — "
                          f"{u.get('status', 'не подтверждён')}: {u.get('reason', '')} "
                          f"({u.get('url', '')})")
    for u in load_inactive():
        reason = str(u.get("reason", ""))
        # цитата — первая дословная выдержка «…» из причины (там же, где URL)
        q = re.search(r"«([^«»]{8,300})»", reason)
        res.items.append(Item(
            key=f"watch:inactive:{u.get('id', '?')}", kind="watch",
            title=f"выведен из проверки: {u.get('name', u.get('id', '?'))} — "
                  f"{u.get('status', '')}",
            detail=reason, url=str(u.get("url", "")),
            quote=str(u.get("quote") or (q.group(1) if q else "")), action="info",
            forms=list(u.get("forms") or [])))
    decisions = any(i.action == "decision" for i in res.items)
    res.status = "changed" if (changed or decisions) else "ok"
    return res


NORMS_INFO_TITLES = {
    "no-npa": "бланки, для которых НПА в реестре NORMS не описан",
    "scan": "бланки без текстового слоя (скан) — признаки формы не проверить",
    "official": "официальные тексты НПА в папках бланков (в т. ч. текст самого акта, который "
                "действует после смены формы, сохранённый до её даты) — не бланки, проверка "
                "бланка к ним не относится",
    "xml": "XML-шаблоны сдачи — признаки печатной формы по тексту не проверяются",
}
# официальный текст НПА, а не бланк: так их называет тот, кто кладёт их в
# «Формы» («… (pravo.gov.ru, 0001202606020043).pdf», «… (rosstat.gov.ru).doc»,
# «… (текст).txt», «(официальный текст)», папка «официальные тексты»)
_OFFICIAL_RX = re.compile(r"pravo\.gov\.ru|rosstat\.gov\.ru|voda\.gov\.ru|официальн|\(текст\)",
                          re.I)
# а это бланк/образец/шаблон, даже если скачан с официального сайта: «Форма
# 4-ОС (ОКУД 0609030) — бланк с указаниями … (rosstat.gov.ru).doc», папка
# «НМУ\\официальный образец пр. 662», «XML-шаблон для сдачи» — проверка бланка
# к нему относится (ревью 07.11.2026)
_BLANK_RX = re.compile(r"бланк|образец|образц|шаблон", re.I)
# предупреждения forms_norms.check_blank с датой — о самом файле. До даты
# смены заметка говорит «форма сменится», после — «сменилась»: регулярка
# берёт оба, и утверждение (_norms_claims) одно — «смена формы с <дата>»,
# переход даты закрытые решения заново не поднимает
_SWITCH_NOTE_RX = re.compile(r"а с (\d{2}\.\d{2}\.\d{4}) форма смени(?:лась|тся)")
_EFFECTIVE_NOTE_RX = re.compile(r"действующая редакция\s+формы\s+—\s+(\d{4})")


def _official_text(p: Path) -> bool:
    """Файл — официальный текст НПА (не бланк, не образец, не шаблон)."""
    near = [p.name, *p.parts[-3:-1]]
    if any(_BLANK_RX.search(x) for x in near):
        return False
    return any(_OFFICIAL_RX.search(x) for x in near)


def _new_act_numbers(code: str) -> list[str]:
    """Номера актов, которые действуют после даты смены формы — разбор строки
    NORMS[code]['npa'] живёт в forms_norms (им же check_blank узнаёт бланк
    нового акта): forms_norms._new_act_numbers."""
    from ecodoc.core import forms_norms
    return forms_norms._new_act_numbers(code)


def _new_act_number(code: str) -> str:
    """Первый из `_new_act_numbers` ("" — строку не разобрать)."""
    nums = _new_act_numbers(code)
    return nums[0] if nums else ""


def _names_act(name: str, number: str) -> bool:
    """В имени файла стоит номер акта (отдельным числом, не частью даты)."""
    return bool(number) and re.search(rf"(?<![\d.]){re.escape(number)}(?!\d|\.\d)", name) is not None


def _norms_info_reason(v: dict) -> str:
    """Вердикт forms_norms, который НЕ требует решения: предупреждение не о
    документе, а о состоянии реестра (НПА не описан) или о файле (скан,
    официальный текст НПА, XML-шаблон). Ошибки (`error`) по бланкам —
    решение; остальное — к сведению.

    Предупреждение с датой («бланк сохранён … а с … форма сменилась /
    сменится», «файл бланка N года, а действующая редакция — M») — решение,
    даже если файл — официальный текст: текст утратившего силу акта в слоте —
    повод положить новый (ПНООЛР: в «Формах» текст № 1021, а с 01.09.2026
    действует № 228 — ревью 07.11.2026). Исключение одно: официальный текст
    того самого акта, который действует после смены (№ 182 сохранён
    22.08.2026, до 01.09.2026, — это и есть новая форма; ложное norms:warn
    22.10–02.11). Бланк, в имени или тексте которого новый акт назван как
    утвердивший форму («Утверждена приказом … от 13.07.2026 № 382»), заметки
    о смене не получает вовсе (forms_norms._names_new_act); плашка отмены
    прежнего акта со ссылкой на новый и номер чужого документа в журнале
    («акт № 227») заметку не снимают — решение остаётся."""
    p = Path(str(v.get("file") or ""))
    notes = " ".join(v.get("notes") or [])
    switch = _SWITCH_NOTE_RX.search(notes)
    effective = _EFFECTIVE_NOTE_RX.search(notes) or "действующая редакция" in notes
    if switch or effective:
        nums = _new_act_numbers(str(v.get("code") or ""))
        if switch and not effective and _official_text(p) and any(
                _names_act(p.name, n) for n in nums):
            return "official"
        return ""
    if v.get("level") in ("warn", "error"):
        if _official_text(p):
            return "official"
        if p.suffix.lower() == ".xml":
            return "xml"
    if v.get("level") != "warn":
        return ""
    if "НПА в реестре не описан" in notes:
        return "no-npa"
    if "нет текстового слоя" in notes:
        return "scan"
    return ""


def _norms_hint(v: dict) -> str:
    """Подсказка к решению по официальному тексту, который устарел: какой акт
    действует после смены формы и чего нет в слоте «Форм»."""
    p = Path(str(v.get("file") or ""))
    notes = " ".join(v.get("notes") or [])
    sw = _SWITCH_NOTE_RX.search(notes)
    nums = _new_act_numbers(str(v.get("code") or ""))
    if not (sw and nums and _official_text(p)) or any(_names_act(p.name, n) for n in nums):
        return ""
    acts = ", ".join(f"№ {n}" for n in nums)
    return (f"В слоте «Форм» — официальный текст прежнего акта, а с {sw.group(1)} действует "
            f"{acts}: для сверки генератора нужен текст/бланк {acts} (положить в «Формы» "
            "может только пользователь)")


def _norms_claims(detail: str) -> set[str]:
    """Утверждения с датой в карточке norms: {«смена формы с ДД.ММ.ГГГГ»,
    «действующая редакция ГГГГ»}. Новое утверждение к уже закрытому ключу —
    повод поднять решение снова (`_merge_decisions`)."""
    text = str(detail or "")
    out = {f"смена формы с {d}" for d in _SWITCH_NOTE_RX.findall(text)}
    out |= {f"действующая редакция {y}" for y in _EFFECTIVE_NOTE_RX.findall(text)}
    return out


def check_norms(out_dir: Path, offline: bool = False,
                watch_changed: dict | None = None) -> StepResult:
    """Бланки против НПА. Онлайн-часть `check_all` повторно качала бы те же
    страницы и сравнивала с только что обновлённым снимком (всегда «same»),
    поэтому при отработавшем шаге watch берём его результат по кодам форм; без
    него — честный online=True."""
    from ecodoc.core import forms_norms
    res = StepResult("norms", _step_title("norms"))
    online = (not offline) and watch_changed is None
    out = forms_norms.check_all(online=online)
    bad = 0
    info: dict[str, list[str]] = {}
    info_dirs: dict[str, str] = {}
    for v in out.get("verdicts") or []:
        if v.get("level") == "ok":
            continue
        notes = "; ".join(v.get("notes") or [])
        p = Path(v.get("file") or "")
        reason = _norms_info_reason(v)
        if reason:
            # постоянное состояние реестра NORMS, а не изменение источника:
            # карточка «требует решения» висела бы вечно — только к сведению
            info.setdefault(reason, []).append(f"{p.name} ({v.get('code')})")
            info_dirs.setdefault(reason, str(p.parent))
            continue
        bad += 1
        hint = _norms_hint(v)
        res.items.append(Item(
            key=f"norms:{v.get('level')}:{v.get('code')}:{p.name}", kind="norms",
            title=f"{'текст НПА' if _official_text(p) else 'бланк'} «{p.name}» "
                  f"({v.get('code')}): {v.get('level')}",
            detail=notes + (f". {hint}" if hint else "")
            + (f". НПА: {v.get('npa')}" if v.get("npa") else ""),
            url=str(p), quote=f"локальная проверка бланка (дата файла {_file_date(p)}); " + _quote(notes)
            if p.exists() else "",
            action="decision", forms=[str(v.get("code") or "")]))
    for reason, files in info.items():
        res.items.append(Item(
            key=f"norms:info:{reason}", kind="norms",
            title=NORMS_INFO_TITLES[reason] + f": {len(files)} файл(ов)",
            detail="; ".join(files),
            url=info_dirs.get(reason, ""),
            quote=f"локальная проверка бланков: {NORMS_INFO_TITLES[reason].lower()} — "
                  + files[0], action="info"))
    for ch in out.get("changed") or []:
        res.items.append(Item(key=f"norms:online:{_sha(ch)[:12]}", kind="norms",
                             title="источник формы изменился: " + ch,
                             detail="по данным watch (см. шаг 2)", action="info"))
    for e in out.get("online_errors") or []:
        res.errors.append(f"не проверено (онлайн-сверка): {e}")
    if watch_changed:
        codes = set()
        for it in watch_changed.values():
            codes |= set(it)
        if codes:
            res.note = "по изменившимся страницам затронуты формы: " + ", ".join(sorted(codes))
    if not out.get("verdicts"):
        res.note = (res.note + "; " if res.note else "") + "бланков для проверки нет (папка «Формы» пуста или не найдена)"
    res.status = "changed" if bad else "ok"
    return res


def _machine_readable(url: str) -> bool:
    u = (url or "").lower().split("?")[0]
    return u.endswith((".json", ".pdf", ".txt", ".csv"))


# Официальное опубликование: акты Правительства о ставках и о коэффициентах к
# ставкам платы за НВОС — поиск по наименованию через API портала (JSON с
# полями акта: номер опубликования, даты, полное наименование). Страница
# поиска publication.pravo.gov.ru/search (её разбирает как HTML
# rates_update.SOURCES) при разведке 18.10.2026 отдавала JS-оболочку без
# результатов — на её разметку ревизор не полагается. Фильтр Name портала
# ищет фразу дословно, без словоформ: «ставкам платы…» находит только акты о
# коэффициентах к ставкам (3), а постановления «О применении в 2024 году
# ставок платы…», «Об установлении в 2025 году ставки платы…», «О ставках
# платы…» — нет (проверено 26.11.2026: ставкам — 3, ставок — 5, ставках — 2,
# ставки — 4, ставка/ставку/ставкой/ставками — 0). Поэтому запрос — по
# неизменяемой части «платы за негативное воздействие» (в «ставка платы»
# «платы» всегда в родительном падеже; 26.11.2026 — 54 акта, все 14 актов
# четырёх словоформ среди них), а отбор делается здесь: акт Правительства
# Российской Федерации (вид и орган — начало полного наименования) со
# «ставк…/ставок/коэффициент…» в наименовании (_rates_act). Региональные акты
# и прочие акты Правительства о плате (правила исчисления, использование
# средств) не теряются — их число в пункте «к сведению», новые акты
# Правительства о плате — отдельными пунктами к сведению. Портал отдаёт
# список от новых к старым по дате опубликования, поэтому при числе актов
# больше PageSize отсекаются только самые старые. Распоряжения со ставками
# (№ 2409-р, № 2887-р) наименований на портале не имеют (name = null) и
# поиском по наименованию не находятся — их ведёт карточка КонсультантПлюс
# (rates_update.check_online).
PRAVO_RATES_NAME = "платы за негативное воздействие"
PRAVO_RATES_URL = ("http://publication.pravo.gov.ru/api/Documents?Name="
                   + urllib.parse.quote(PRAVO_RATES_NAME) + "&PageSize=100")
PRAVO_DOC_URL = "http://publication.pravo.gov.ru/document/"
_RF_GOV_ACT = re.compile(r"^\s*(?:Постановление|Распоряжение)\s+Правительства\s+"
                         r"Российской\s+Федерации\b", re.I)
_RATES_WORD = re.compile(r"\bставк|\bставок\b|\bкоэффициент", re.I)


def _rates_act(a: dict) -> str:
    """Разряд акта из поиска по наименованию: 'rates' — акт Правительства РФ о
    ставках или коэффициентах к ним; 'other' — прочий акт Правительства РФ о
    плате; 'foreign' — акт другого органа (регион, ведомство)."""
    if not _RF_GOV_ACT.search(a.get("name") or ""):
        return "foreign"
    return "rates" if _RATES_WORD.search(a.get("name") or "") else "other"


def _pravo_acts(text: str) -> list[dict]:
    """Акты из ответа api/Documents: [{eo, date, published, name}] (даты ISO)."""
    data = json.loads(text)
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError("в ответе портала нет списка актов (items)")
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        out.append({"eo": str(it.get("eoNumber") or ""),
                    "date": str(it.get("documentDate") or "")[:10],
                    "published": str(it.get("publishDateShort") or "")[:10],
                    "name": re.sub(r"\s+", " ", str(it.get("complexName") or it.get("title")
                                                    or "")).strip()})
    return out


def _rates_accounted() -> tuple[set[str] | None, str]:
    """Что справочник ставок (data/rates_nvos.json) знает об актах о ставках:
    (номера опубликования учтённых актов — ключ accounted_acts, eo_number;
    None — списка нет или он пуст, дата сверки справочника — ISO).

    Дата сверки — вшитая в справочник (_source_2026.latest_known_act.checked,
    иначе _source_2026.checked_online), а не отметка последней проверки на
    этой машине (rates_check.json пишется при каждом запуске и сверкой
    справочника не является)."""
    from ecodoc.core import refdata
    try:
        data = refdata.rates_nvos()
    except Exception:                        # noqa: BLE001 — справочник не читается
        return None, ""
    data = data if isinstance(data, dict) else {}
    acts = data.get("accounted_acts")
    eos: set[str] = set()
    if isinstance(acts, list):
        eos = {str(a.get("eo_number") or "").strip() for a in acts if isinstance(a, dict)}
        eos.discard("")
    src = data.get("_source_2026") or {}
    src = src if isinstance(src, dict) else {}
    known = src.get("latest_known_act") or {}
    known = known if isinstance(known, dict) else {}
    checked = str(known.get("checked") or src.get("checked_online") or "")[:10]
    return (eos or None), checked


def _rates_pravo(res: StepResult, our_date: str, timeout: float) -> None:
    """Акты о ставках/коэффициентах на портале опубликования, которых нет в
    списке учтённых актов справочника (data/rates_nvos.json, accounted_acts —
    по номеру опубликования), — решение, как бы ни соотносилась дата их
    подписания с датой вшитой редакции (our_date — rates_update.our_act):
    акт, подписанный раньше редакции распоряжения о ставках, но опубликованный
    позже, иначе уходил молча, а учтённый акт новее неё висел решением каждый
    прогон. Списка нет — новым считается акт, опубликованный позже даты сверки
    справочника, а без неё — подписанный позже our_date. Сам список — к
    сведению; сбой — «не проверено»."""
    from ecodoc.watch import watcher
    t = max(5.0, min(float(timeout), 30.0))
    text, err = _guarded(lambda: watcher._fetch_text(PRAVO_RATES_URL, timeout=int(t)), t + 5)
    acts: list[dict] = []
    if not err:
        try:
            acts = _pravo_acts(text or "")
        except ValueError as e:
            err = f"ответ не разобран: {e}"
    if err:
        res.errors.append("не проверено (ставки, официальное опубликование "
                          f"publication.pravo.gov.ru): {err}")
        return
    came = len(acts)
    try:
        total = int(json.loads(text or "{}").get("itemsTotalCount") or 0)
    except (ValueError, TypeError, AttributeError):
        total = 0
    uniq: dict[str, dict] = {}
    for a in acts:                            # один акт — одна строка (по номеру опубликования)
        uniq.setdefault(a["eo"] or _sha(a["name"]), a)
    acts = sorted(uniq.values(), key=lambda a: (a["date"], a["published"]), reverse=True)
    rates = [a for a in acts if _rates_act(a) == "rates"]
    other = [a for a in acts if _rates_act(a) == "other"]
    foreign = len(acts) - len(rates) - len(other)
    last = rates[0] if rates else {}
    accounted, checked = _rates_accounted()

    def _fresh(a: dict) -> bool:
        if accounted is not None and a["eo"]:
            return a["eo"] not in accounted
        if checked and a["published"]:
            return a["published"] > checked
        return bool(a["date"] and our_date and a["date"] > our_date)
    newer = [a for a in rates if _fresh(a)]
    basis = ("список учтённых актов справочника" if accounted is not None
             else f"дата сверки справочника {checked}" if checked
             else f"дата вшитой редакции {our_date or '—'}")
    res.items.append(Item(
        key=f"rates:source:{PRAVO_RATES_URL}", kind="rates",
        title="источник ставок прочитан: publication.pravo.gov.ru — акты со словами "
              f"«{PRAVO_RATES_NAME}» в наименовании",
        detail=f"пришло актов: {came}"
        + (f" (первые по дате опубликования из {total})" if total > came else "")
        + (f", повторов: {came - len(acts)}" if came > len(acts) else "")
        + f"; о ставках и коэффициентах к ним (акты Правительства РФ) — {len(rates)}"
        + f" (известные — {len(rates) - len(newer)}, новые — {len(newer)}; "
          f"сверка — {basis})"
        + f"; прочие акты Правительства РФ о плате — {len(other)}"
        + f"; акты других органов — {foreign}"
        + (f"; последний о ставках — {last['name']} (опубл. {last['published'] or '—'})"
           if last else "")
        + "; распоряжения со ставками наименований на портале не имеют — их ведёт карточка "
          "КонсультантПлюс",
        url=PRAVO_RATES_URL, quote=_quote(last.get("name", "")), action="info",
        forms=["declaration-nvos"]))
    for a in other:
        if not (a["date"] and our_date and a["date"] > our_date):
            continue
        res.items.append(Item(
            key=f"rates:pravo-other:{a['eo'] or _sha(a['name'])[:12]}", kind="rates",
            title=f"на портале опубликования новый акт Правительства РФ о плате за НВОС "
                  f"(не о ставках): {a['name']} ({a['date']} > {our_date})",
            detail=f"опубликован {a['published'] or '—'}, номер опубликования {a['eo'] or '—'}; "
                   "к сведению: ставок в наименовании нет — проверьте, не меняет ли он порядок "
                   "исчисления платы в декларации о плате за НВОС",
            url=(PRAVO_DOC_URL + a["eo"]) if a["eo"] else PRAVO_RATES_URL,
            quote=_quote(a["name"]), action="info", forms=["declaration-nvos"]))
    for a in newer:
        later = bool(a["date"] and our_date and a["date"] > our_date)
        res.items.append(Item(
            key=f"rates:pravo:{a['eo'] or _sha(a['name'])[:12]}", kind="rates",
            title=(f"на портале опубликования акт о ставках новее вшитого: {a['name']} "
                   f"({a['date']} > {our_date})" if later else
                   f"на портале опубликования акт о ставках, не учтённый в справочнике: "
                   f"{a['name']} (подписан {a['date'] or '—'}, опубл. {a['published'] or '—'})"),
            detail=f"опубликован {a['published'] or '—'}, номер опубликования {a['eo'] or '—'}; "
                   + ("в списке учтённых актов справочника его нет; " if accounted is not None
                      else f"опубликован после сверки справочника {checked}; " if checked
                      else "")
                   + "проверьте, меняет ли акт ставки или коэффициенты к ним. "
                   "Откройте «Сервис → Ставки платы за НВОС». При полном обновлении по ссылке "
                   "на официальную публикацию программа отмечает акт учтённым. "
                   "Если ставки внесены вручную, сверьте их с актом. Автоматической отметки "
                   "при ручном вводе нет.",
            url=(PRAVO_DOC_URL + a["eo"]) if a["eo"] else PRAVO_RATES_URL,
            quote=_quote(a["name"]), action="decision", forms=["declaration-nvos"]))
    if newer:
        res.status = "changed"


def check_rates(out_dir: Path, offline: bool = False, timeout: float = 30) -> StepResult:
    """Ставки платы за НВОС: новее ли акт в интернете, чем вшитый — по карточке
    КонсультантПлюс (rates_update.check_online, редакция распоряжения о
    ставках) и по наименованиям актов на портале опубликования (_rates_pravo:
    постановления о ставках и коэффициентах к ним)."""
    from ecodoc.core import rates_update
    res = StepResult("rates", _step_title("rates"))
    r = rates_update.check_online(timeout=timeout)
    _rates_consultant(res, r, timeout)
    our_date = str(r.get("our_date") or "")
    if not our_date:
        try:
            our_date = str(rates_update.our_act().get("date") or "")
        except Exception:                    # noqa: BLE001 — справочник не читается
            our_date = ""
    _rates_pravo(res, our_date, timeout)
    return res


def _rates_consultant(res: StepResult, r: dict, timeout: float) -> None:
    """Итог rates_update.check_online → пункты шага (карточка КонсультантПлюс
    и прежний поиск rates_update.SOURCES)."""
    from ecodoc.core import rates_update
    for s in r.get("sources") or []:
        res.items.append(Item(
            key=f"rates:source:{s.get('url')}", kind="rates",
            title=f"источник ставок прочитан: {s.get('name')}",
            detail=f"найдено: {s.get('act') or '—'}, дата {s.get('date') or '—'}",
            url=str(s.get("url") or ""), quote=_quote(s.get("title") or s.get("act") or ""),
            action="info", forms=["declaration-nvos"]))
    if r.get("error"):
        res.errors.append("не проверено (ставки): " + r["error"])
    if not r.get("latest_date"):
        if not r.get("error"):
            res.errors.append("не проверено (ставки): ни один источник не дал дату редакции")
        res.status = "error" if not r.get("sources") else "ok"
        res.note = r.get("text", "")
        return
    if r.get("newer"):
        url = r.get("url", "")
        quote = _quote(r.get("latest_act", ""))
        if _machine_readable(url):
            ap = rates_update.apply(url, timeout=timeout)
            if ap.get("ok"):
                res.items.append(Item(
                    key=f"rates:applied:{r['latest_date']}", kind="rates",
                    title=f"ставки обновлены из машиночитаемого документа: {r.get('latest_act')}",
                    detail=ap.get("message", "") + f"; бэкап {ap.get('backup', '')}",
                    url=url, quote=quote, action="auto", forms=["declaration-nvos"]))
                res.status = "changed"
                return
            detail = "автообновление не удалось: " + str(ap.get("message", ""))
        else:
            detail = ("Найдена карточка или страница поиска. Для обновления нужна прямая "
                      "ссылка на текст акта в формате PDF, HTML или JSON.")
        res.items.append(Item(
            key=f"rates:newer:{r['latest_date']}", kind="rates",
            title=f"найдена редакция ставок новее вшитой: {r.get('latest_act')} "
                  f"({r['latest_date']} > {r.get('our_date')})",
            detail=detail.rstrip(". ") + ". Откройте «Сервис → Ставки платы за НВОС».",
            url=url, quote=quote, action="decision", forms=["declaration-nvos"]))
        res.status = "changed"
    else:
        res.note = r.get("text", "")


_FKKO_EDITION = re.compile(
    r"Приказ\s+Росприроднадзора\s+от\s+(\d{2}\.\d{2}\.\d{4})\s+№\s*(\d+)"
    r"(?:\s*\(ред\.\s*от\s*(\d{2}\.\d{2}\.\d{4})\))?")
_FKKO_UPDATED = re.compile(r"Последнее\s+обновление:\s*(\d{2}\.\d{2}\.\d{4})")


def _iso(d: str) -> str:
    m = re.match(r"(\d{2})\.(\d{2})\.(\d{4})", d or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def check_fkko(out_dir: Path, offline: bool = False,
               timeout: float = SOURCE_TIMEOUT) -> StepResult:
    """Каталог ФККО: дата файла в «Формах» против редакции на rpn.gov.ru.

    Только если страница реально открылась и на ней нашлись реквизиты приказа;
    иначе — «не проверено» с причиной. Файл каталога сам не заменяется."""
    from ecodoc.core import fkko
    from ecodoc.watch import watcher
    res = StepResult("fkko", _step_title("fkko"))
    f = fkko.find_in_forms()
    file_day = _file_date(f) if f else ""
    text, err = _guarded(watcher._fetch_text, timeout, fkko.RPN_PAGE, allow_insecure=True)
    if err or not text:
        res.errors.append(f"не проверено: страница ФККО {fkko.RPN_PAGE} — {err or 'пустой ответ'}"
                          + (f"; файл в «Формах»: {f.name} от {file_day}" if f else
                             "; файла каталога в «Формах» нет"))
        res.status = "error"
        return res
    text = html.unescape(text)
    m = _FKKO_EDITION.search(text)
    upd = _FKKO_UPDATED.search(text)
    if not m:
        res.errors.append(f"не проверено: на странице {fkko.RPN_PAGE} не найдены реквизиты "
                          f"приказа об утверждении ФККО (страница прочитана, {len(text)} знаков)")
        res.status = "error"
        return res
    page_edition = _iso(m.group(3) or m.group(1))
    quote = _quote(text, m.group(0))
    detail = (f"на странице: «{m.group(0)}»"
              + (f", «{upd.group(0)}»" if upd else "")
              + f"; в коде fkko.CURRENT_EDITION: «{fkko.CURRENT_EDITION}»"
              + (f"; файл в «Формах»: {f.name} от {file_day}" if f else
                 "; файла каталога в «Формах» нет"))
    if not f:
        res.items.append(Item(key="fkko:nofile", kind="fkko",
                              title="каталога ФККО в папке «Формы» нет",
                              detail=detail, url=fkko.RPN_PAGE, quote=quote,
                              action="decision", forms=["waste-passport", "waste-movement"]))
        res.status = "changed"
        return res
    if page_edition and file_day and page_edition > file_day:
        res.items.append(Item(
            key=f"fkko:newer:{page_edition}", kind="fkko",
            title=f"редакция ФККО на rpn.gov.ru ({page_edition}) новее файла в «Формах» ({file_day})",
            detail=detail + "; замена файла каталога — только вручную (п. 3 раздела 6 плана)",
            url=fkko.RPN_PAGE, quote=quote, action="decision",
            forms=["waste-passport", "waste-movement", "waste-report-iii", "cadastre-spb"]))
        res.status = "changed"
    else:
        res.note = f"файл {f.name} от {file_day} не старше редакции на странице ({page_edition or '?'})"
    # расхождение «страница ↔ константа в коде» — тоже к решению, но без
    # вывода, кто прав: это две цитаты, судит пользователь
    code_red = re.search(r"от\s+(\d{2}\.\d{2}\.\d{4})\s+№\s*(\d+)\)?\s*$", fkko.CURRENT_EDITION)
    if code_red and _iso(code_red.group(1)) != page_edition:
        res.items.append(Item(
            key=f"fkko:edition-mismatch:{page_edition}:{_iso(code_red.group(1))}", kind="fkko",
            title=f"редакция ФККО на странице ({page_edition}) ≠ константе в коде "
                  f"({_iso(code_red.group(1))}, № {code_red.group(2)})",
            detail=detail, url=fkko.RPN_PAGE, quote=quote, action="decision",
            forms=["waste-passport"]))
        res.status = "changed"
    return res


def check_models(out_dir: Path, offline: bool = False) -> StepResult:
    """Модели ИИ: список OpenRouter (обновляется автоматически) и проверка
    работоспособности всех моделей (кэш ai_health.json)."""
    from ecodoc.ai import detect, health
    res = StepResult("models", _step_title("models"))
    r = detect.refresh_openrouter_models(timeout=20, save=True)
    if r.get("error"):
        res.errors.append("не проверено (список OpenRouter): " + r["error"])
    else:
        res.items.append(Item(
            key="models:openrouter-list", kind="models",
            title="список моделей OpenRouter обновлён",
            detail=r.get("text", "") + (f"; сохранить не удалось: {r['save_error']}"
                                        if r.get("save_error") else ""),
            url=detect.OPENROUTER_MODELS_URL,
            quote=f"моделей в ответе API: {len(r.get('models') or [])}, "
                  f"бесплатных {len(r.get('free') or [])}", action="auto"))
        if r.get("gone"):
            res.items.append(Item(
                key="models:gone:" + ",".join(sorted(r["gone"])), kind="models",
                title="модели из списка пользователя исчезли с OpenRouter: " + ", ".join(r["gone"]),
                detail="в выпадающем списке их больше нет"
                + (f"; модель по умолчанию переключена с {r['switched_from']}" if r.get("switched_from") else ""),
                url=detect.OPENROUTER_MODELS_URL, quote=_quote(r.get("text", "")),
                action="decision"))
            res.status = "changed"
    results = health.check_all()
    ok = [h for h in results if h.ok]
    res.note = health.summary(results)
    res.items.append(Item(
        key="models:health", kind="models",
        title=f"проверка моделей: работают {len(ok)} из {len(results)}",
        detail="кэш ai_health.json перезаписан; выбор модели по умолчанию не менялся",
        url=str(health.health_path()), quote=_quote(res.note.splitlines()[-1] if res.note else ""),
        action="auto"))
    if results and not ok:
        res.items.append(Item(key="models:none-working", kind="models",
                              title="ни одна модель ИИ не ответила",
                              detail="проверьте ключи и интернет (Сервис → Выбор ИИ)",
                              url=str(health.health_path()),
                              quote=_quote(res.note), action="decision"))
        res.status = "changed"
    return res


# ── состояние и отчёт ─────────────────────────────────────────────────────────

def load_state(out_dir: Path) -> dict:
    p = out_dir / STATE_FILE
    if not p.exists():
        return {"last_run": "", "last_report": "", "pending": {}, "asked": {},
                "processed": {}, "hashes": {}, "runs": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"last_run": "", "last_report": "", "pending": {}, "asked": {}, "processed": {},
                "hashes": {}, "runs": [], "note": "state.json был нечитаем — начат заново"}
    for k, v in (("pending", {}), ("asked", {}), ("processed", {}), ("hashes", {}), ("runs", [])):
        data.setdefault(k, v)
    return data


def save_state(out_dir: Path, state: dict) -> Path:
    from ecodoc.core.atomic import atomic_replace
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / STATE_FILE
    tmp = p.with_suffix(f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    atomic_replace(tmp, p)
    return p


def mark_processed(out_dir: Path, keys: list[str], note: str = "") -> dict:
    """Смена обработала изменения: ключи переезжают из pending (или из asked —
    пользователь ответил на вопрос) в processed. note — причина: «не
    затрагивает: …», «учтено в …», «В-NNN: ответ …»."""
    st = load_state(out_dir)
    for k in keys:
        it = st["pending"].pop(k, None)
        if it is None:
            it = st["asked"].pop(k, None)
        if it is not None:
            it["processed"] = date.today().isoformat()
            if note:
                it["note"] = note
            st["processed"][k] = it
    save_state(out_dir, st)
    return st


def mark_asked(out_dir: Path, keys: list[str], question: str, note: str = "") -> dict:
    """Смена поставила вопрос пользователю (блок В-NNN в АВТОЗАДАЧИ\\ВОПРОСЫ.md):
    ключи переезжают из pending в asked — решение не потеряно и не висит
    «необработанным»; после ответа — `mark_processed`."""
    st = load_state(out_dir)
    for k in keys:
        it = st["pending"].pop(k, None)
        if it is not None:
            it["asked"] = date.today().isoformat()
            it["question"] = question
            if note:
                it["note"] = note
            st["asked"][k] = it
    save_state(out_dir, st)
    return st


def stale_pending(state: dict, today: date | None = None, days: int = STALE_DAYS) -> list[str]:
    """Ключи pending старше `days` дней: решения, по которым смена не задала
    вопрос и не закрыла их (так 25 решений пролежали с 22.10 по 28.10)."""
    today = today or date.today()
    out = []
    for k, rec in state.get("pending", {}).items():
        try:
            first = date.fromisoformat(str(rec.get("first_seen") or ""))
        except ValueError:
            continue
        if (today - first).days > days:
            out.append(k)
    return out


def _watch_hashes(out_dir: Path | str | None = None) -> dict:
    """Хэши своих текстов страниц-источников («тексты\\<id>.txt» папки
    ревизора) — в state.json для сверки. Снимок сторожа (~/.ecodoc/watch)
    ревизор не читает (P8-52)."""
    texts = Path(out_dir or report_dir()) / TEXTS_DIR
    out = {}
    try:
        for f in sorted(texts.glob("*.txt")):
            try:
                out[f.stem] = _sha(f.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
    except OSError:
        pass
    return out


def run(offline: bool = False, out_dir: Path | str | None = None,
        timeouts: dict | None = None, overrides: dict | None = None) -> dict:
    """Прогнать все шаги, записать отчёт и state.json.

    overrides — {имя шага: функция(out_dir, offline=...) → StepResult}: тесты
    подменяют любую проверку, не трогая сеть. Никогда не бросает исключений
    из-за отдельного шага: его ошибка попадает в отчёт."""
    out_dir = Path(out_dir) if out_dir else report_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    tmo = dict(STEP_TIMEOUTS)
    tmo.update(timeouts or {})
    overrides = overrides or {}
    started = datetime.now()
    today = date.today().isoformat()
    steps: list[StepResult] = []
    watch_changed: dict | None = None
    state = load_state(out_dir)
    state["last_run"] = started.strftime("%Y-%m-%d %H:%M")
    state["mode"] = "offline" if offline else "online"
    state["version"] = __version__
    new_keys: list[str] = []
    hashes_done = False
    for name, title, needs_net in STEPS:
        if offline and needs_net:
            steps.append(StepResult(name, title, status="skipped",
                                    note="пропущено: режим --offline"))
            continue
        fn = overrides.get(name) or globals()[f"check_{name}"]
        kwargs = {"offline": offline}
        if name == "norms":
            kwargs["watch_changed"] = watch_changed
        partial = None
        limit = tmo.get(name, 300)
        if name == "watch" and name not in overrides:
            # шаг заполняет этот объект по ходу и сам следит за бюджетом
            # (deadline): источники, до которых не дошла очередь, — в «не
            # проверено» поимённо, уже проверенные не пропадают; предел
            # потока — запас на источник, который проверяется в этот момент
            partial = StepResult(name, title)
            kwargs["result"] = partial
            kwargs["deadline"] = limit
            limit = limit + SOURCE_TIMEOUT + STEP_GRACE
        t0 = time.time()
        result, err = _guarded(fn, limit, out_dir, **kwargs)
        if err or not isinstance(result, StepResult):
            result = partial if partial is not None else StepResult(name, title)
            result.status = "error"
            result.errors.append(f"не проверено: шаг «{title}» — {err or 'нет результата'}"
                                 + (f"; успели проверить: {len(result.items)} карточек"
                                    if partial is not None and result.items else ""))
        result.seconds = round(time.time() - t0, 1)
        steps.append(result)
        if name == "watch" and result.status != "error":
            watch_changed = {it.key: it.forms for it in result.items
                            if it.action == "decision"}
        # state.json — после каждого шага: обрыв процесса (предел 2 ч в
        # планировщике) не теряет уже найденные изменения, чьи снимки записаны
        _merge_decisions(state, result, today, new_keys)
        if name == "watch" or not hashes_done:
            # хэши своих текстов ревизора: один раз за прогон и после шага
            # watch (тексты меняет только он)
            state["hashes"] = {"watch": _watch_hashes(out_dir),
                               **{k: v for k, v in state.get("hashes", {}).items()
                                  if k != "watch"}}
            hashes_done = True
        try:
            save_state(out_dir, state)
        except OSError:
            pass
    for s in steps:
        if s.name == "rates" and s.note:
            state["hashes"]["rates_note"] = s.note
        if s.name == "fkko" and s.note:
            state["hashes"]["fkko_note"] = s.note
    report_path = out_dir / f"ревизор_{today}.md"
    seconds = round((datetime.now() - started).total_seconds())
    text = render_report(steps, state, new_keys, started, seconds, offline)
    report_path.write_text(text, encoding="utf-8")
    state["last_report"] = str(report_path)
    stale = stale_pending(state)
    run_rec = {"date": today, "started": state["last_run"], "seconds": seconds,
               "mode": state["mode"], "new": len(new_keys),
               "pending": len(state["pending"]), "asked": len(state.get("asked", {})),
               "stale": len(stale),
               "errors": sum(len(s.errors) for s in steps),
               "steps": {s.name: s.status for s in steps}}
    state["runs"] = [r for r in state["runs"] if r.get("date") != today][-19:] + [run_rec]
    save_state(out_dir, state)
    return {"report": str(report_path), "state": str(out_dir / STATE_FILE),
            "steps": [asdict(s) for s in steps], "new": new_keys,
            "pending": len(state["pending"]), "asked": len(state.get("asked", {})),
            "stale": stale, "seconds": seconds,
            "summary": _summary_line(steps, state, new_keys)}


def _merge_decisions(state: dict, step: StepResult, today: str, new_keys: list[str]) -> None:
    """Карточки «требует решения» шага → `pending` (без дублей). Ключ, по
    которому уже задан вопрос (`asked`) или который обработан
    (`processed`), снова не поднимается."""
    asked = state.setdefault("asked", {})
    for it in step.items:
        if it.action != "decision":
            continue
        rec = state["pending"].get(it.key)
        reopened = None
        if rec is None and it.key in state["processed"]:
            old = state["processed"][it.key]
            fresh = (_norms_claims(it.detail) - _norms_claims(old.get("detail", ""))
                     if it.kind == "norms" else set())
            if not fresh:
                continue                   # уже обработано сменой — не поднимать снова
            # к закрытому ключу добавилось новое утверждение с датой (образец
            # ПНООЛР закрыт 22.10 как «скан»; с 07.11 по нему «с 01.09.2026
            # форма сменилась»): прежнее закрытие было о другом — решение снова
            reopened = (f"поднято снова {today}: новое — " + ", ".join(sorted(fresh))
                        + f"; прежнее закрытие {old.get('processed', '?')}: "
                        + str(old.get("note") or "")[:200])
            state["processed"].pop(it.key)
        if rec is None and it.key in asked:
            asked[it.key]["last_seen"] = today      # вопрос задан, ждёт ответа
            continue
        if rec is None:
            # у одного источника — одно открытое изменение: страница, которая
            # изменилась ещё раз (новый хэш) до обработки сменой, заменяет
            # прежнюю карточку, а не ложится рядом с ней; так же — папка «Форм»
            # вне реестра, состав которой изменился (ключ с хэшем состава)
            if it.kind == "watch" or it.key.startswith(UNSLOTTED_PREFIX):
                base = it.key.rsplit(":", 1)[0] + ":"
                for old_key in [k for k in state["pending"]
                                if k.startswith(base) or k == base[:-1]]:
                    state["pending"].pop(old_key)
            state["pending"][it.key] = {**asdict(it), "first_seen": today, "last_seen": today,
                                        **({"reopened": reopened} if reopened else {})}
            new_keys.append(it.key)
        else:
            rec["last_seen"] = today


def _summary_line(steps, state, new_keys) -> str:
    errs = sum(len(s.errors) for s in steps)
    auto = sum(1 for s in steps for it in s.items if it.action == "auto")
    return (f"требуют решения: {len(state['pending'])} (новых {len(new_keys)}); "
            f"вопрос задан: {len(state.get('asked', {}))}; "
            f"применено автоматически: {auto}; не проверено: {errs}")


def _item_md(it: Item | dict, first_seen: str = "") -> list[str]:
    d = it if isinstance(it, dict) else asdict(it)
    lines = [f"- **{d['title']}**" + (f" — {d['detail']}" if d.get("detail") else "")]
    lines.append(f"  - ключ: `{d['key']}`" + (f", впервые {first_seen}" if first_seen else ""))
    if d.get("reopened"):
        lines.append(f"  - {d['reopened']}")
    if d.get("forms"):
        lines.append("  - затрагивает: " + ", ".join(d["forms"]))
    lines.append(f"  - URL: {d['url'] or '—'}")
    lines.append(f"  - Цитата: {('«' + d['quote'] + '»') if d.get('quote') else NOT_CONFIRMED}")
    return lines


def render_report(steps: list[StepResult], state: dict, new_keys: list[str],
                  started: datetime, seconds: int, offline: bool) -> str:
    L = [f"# Ревизор ЭкоДок — {started:%Y-%m-%d}",
         "",
         f"Запуск {started:%Y-%m-%d %H:%M}, ЭКО.DOC {__version__}, режим "
         f"{'офлайн (--offline)' if offline else 'онлайн'}, {seconds} с. "
         + _summary_line(steps, state, new_keys),
         "",
         "Правило: каждое утверждение — с URL и цитатой из скачанного текста; "
         f"без цитаты — «{NOT_CONFIRMED}». Ревизор ничего не интерпретирует: решение "
         "принимает пользователь (вопрос готовит смена по карточке [ekodoc-revizor]).",
         ""]
    stale = stale_pending(state, started.date())
    if stale:
        oldest = min(str(state["pending"][k].get("first_seen") or "") for k in stale)
        L += [f"⚠ **{len(stale)} решений лежат в pending дольше {STALE_DAYS} дней без вопроса** "
              f"(самое старое — с {oldest}): смена [ekodoc-revizor] обязана по каждому поставить "
              "вопрос в АВТОЗАДАЧИ\\ВОПРОСЫ.md (`mark_asked`) или закрыть с причиной "
              "(`mark_processed`). Если смены не идут — см. шаг «Контур смены АВТОЗАДАЧ».", ""]
    L.append("## Шаги")
    for s in steps:
        mark = {"ok": "=", "changed": "⚠", "error": "✖", "skipped": "○"}.get(s.status, "?")
        dec = [it for it in s.items if it.action == "decision"]
        # «changed» шага — есть решения; сколько из них новых (остальные уже
        # в работе: вопрос задан или обработано) — чтобы ⚠ не читался как «новое»
        fresh = sum(1 for it in dec if it.key in new_keys)
        L.append(f"- {mark} {s.title}: {s.status}, {s.seconds} с"
                 + (f" (решений {len(dec)}, новых {fresh})" if dec else "")
                 + (f" — {s.note.splitlines()[0]}" if s.note and s.name != "models" else ""))
    L += ["", "## 1. Изменения (найдены в этом запуске)"]
    new = [(s, it) for s in steps for it in s.items if it.action == "decision" and it.key in new_keys]
    if new:
        for s, it in new:
            # запись pending — с пометкой «поднято снова», если ключ был закрыт
            L += _item_md(state["pending"].get(it.key) or it)
    else:
        L.append("- новых изменений нет")
    L += ["", "## 2. Требуют решения (накоплено, не обработано сменой)"]
    if state["pending"]:
        for k, rec in state["pending"].items():
            L += _item_md(rec, rec.get("first_seen", ""))
    else:
        L.append("- нет")
    asked = state.get("asked") or {}
    if asked:
        L += ["", "## 2а. Вопрос задан — ждёт ответа пользователя (АВТОЗАДАЧИ\\ВОПРОСЫ.md)"]
        by_q: dict[str, list[tuple[str, dict]]] = {}
        for k, rec in asked.items():
            by_q.setdefault(str(rec.get("question") or "?"), []).append((k, rec))
        for q in sorted(by_q):
            L.append(f"- **{q}** (задан {by_q[q][0][1].get('asked', '?')}): "
                     f"{len(by_q[q])} ключ(ей)")
            for k, rec in by_q[q]:
                L.append(f"  - `{k}` — {rec.get('title', '')}")
    L += ["", "## 3. Применено автоматически (с бэкапом/снимком)"]
    auto = [it for s in steps for it in s.items if it.action == "auto"]
    if auto:
        for it in auto:
            L += _item_md(it)
    else:
        L.append("- ничего")
    L += ["", "## 4. Не проверено (с причиной)"]
    errs = [e for s in steps for e in s.errors]
    skipped = [s for s in steps if s.status == "skipped"]
    if errs or skipped:
        for s in skipped:
            L.append(f"- {s.title}: {s.note}")
        for e in errs:
            L.append(f"- {e}")
    else:
        L.append("- всё проверено")
    info = [it for s in steps for it in s.items if it.action == "info"]
    if info:
        L += ["", "## 5. К сведению (без решений)"]
        for it in info:
            L += _item_md(it)
    models = next((s for s in steps if s.name == "models"), None)
    if models and models.note:
        L += ["", "## 6. Состояние моделей ИИ", "```", models.note, "```"]
    queue = next((s for s in steps if s.name == "queue"), None)
    if queue and queue.note:
        L += ["", "## 7. Контур смены АВТОЗАДАЧ (что видно ревизору)", f"- {queue.note}",
              "- список заданий приложения Claude и флаг «включено» ревизору недоступны — "
              "вывод о сменах сделан по журналу и замку"]
    L += ["", "## Как закрыть изменение",
          "Смена по карточке `[ekodoc-revizor]` (АВТОЗАДАЧИ\\задачи\\ekodoc-revizor\\ЗАДАНИЕ.md): "
          "читает цитату и URL, делает инвентарь/сравнение и по каждому ключу делает одно из двух: "
          "(а) ставит вопрос В-NNN в ВОПРОСЫ.md и переносит ключ в `asked` "
          "(`python -c \"from ecodoc.core.revisor import mark_asked; "
          "mark_asked(r'<папка>', ['<ключ>'], 'В-NNN')\"`); (б) закрывает с причиной "
          "(«не затрагивает: …» / «учтено в …») — `mark_processed(r'<папка>', ['<ключ>'], "
          "'<причина>')`. После ответа пользователя на В-NNN — `mark_processed` с ответом. "
          "Копить ключи в `pending` без вопроса нельзя.", ""]
    return "\n".join(L)
