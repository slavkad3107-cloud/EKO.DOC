"""Реестр форм-образцов: какие бланки есть у пользователя и чего не хватает.

Требование ТЗ: «Все формы используемых и генерируемых документов лежат в
OneDrive\\Формы. Нужно проверять все формы: если есть — хорошо, если нет —
поискать по папкам/архивам в D: и в интернете и положить найденное в
соответствующую папку… проверять на наличие новых форм при запуске
приложения».

Здесь — учёт и поиск. Проверка бланка на соответствие НПА и решение
«принимать ли его как образец» остаётся за пользователем: программа готовит
отчёт, но сама форму не утверждает.
"""
from __future__ import annotations

from ecodoc.core.atomic import atomic_replace

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

def roots() -> list[Path]:
    """Где искать бланки: env ECODOC_FORMS → OneDrive\\Формы → D:\\S\\Формы.

    Путь не зашит под конкретный компьютер: на другой машине сработает свой
    OneDrive, а в тестах — временная папка из ECODOC_FORMS."""
    env = os.environ.get("ECODOC_FORMS", "")
    if env:
        # папка задана явно — она и есть единственный источник бланков
        # (иначе при опечатке в пути молча использовались бы чужие бланки)
        return [Path(env)]
    return [Path.home() / "OneDrive" / "Формы", Path("D:/S/Формы")]


def search_roots() -> list[Path]:
    """Где искать недостающие бланки (архивы не вскрываем)."""
    env = os.environ.get("ECODOC_FORMS_SEARCH", "")
    if env:
        return [Path(env)]
    return [Path("D:/S"), Path("D:/S/Формы")]

# .txt/.rtf/.xml — официальные тексты НПА и XML-шаблоны сдачи, которые
# пользователь кладёт рядом с бланками (ИНВЕНТАРЬ_ФОРМЫ.md §6, план раздел 6
# п. 5: «учитывать .txt/.rtf/.xml для НПА»). Архивы и подписи (.rar/.zip/.sig)
# бланками не считаются.
DOC_EXTS = {".xlsx", ".xls", ".xlsm", ".doc", ".docx", ".pdf", ".html", ".htm",
            ".txt", ".rtf", ".xml"}
# расширения, которые реестр учитывал до 07.11.2026: файл с другим расширением,
# впервые попавший в реестр, — не «новый бланк», а «учтён впервые» (ревизор
# не ставит по нему решений)
LEGACY_DOC_EXTS = {".xlsx", ".xls", ".xlsm", ".doc", ".docx", ".pdf", ".html", ".htm"}
# служебные файлы папки «Формы» (откуда скачан бланк) — не бланки
SERVICE_NAMES = {"источник.txt"}
STATE_FILE = "реестр-форм.json"     # рядом с папкой форм: снимок прошлой проверки
# ECODOC_FORMS_READONLY=1 — сравнить с реестром, но не перезаписывать его
# (папка «Формы» пользователя только для чтения: прогоны проверок, тесты)
READONLY_ENV = "ECODOC_FORMS_READONLY"


def is_doc(f: Path) -> bool:
    """Файл папки «Формы», который учитывает реестр: бланк, образец, текст НПА."""
    return (f.suffix.lower() in DOC_EXTS and f.name.lower() not in SERVICE_NAMES
            and f.name != STATE_FILE)


@dataclass
class FormSlot:
    """Документ программы и его бланк-образец."""
    code: str                  # код формы в реестре программы (или "")
    title: str                 # как называется у пользователя (папка)
    kind: str                  # reporting | development
    folder: str = ""           # подпапка в «Формы»
    files: list = field(default_factory=list)   # найденные бланки
    keywords: tuple = ()       # по чему искать на диске

    @property
    def has_sample(self) -> bool:
        return bool(self.files)


# сопоставление «папка пользователя → документ программы»
SLOTS: list[FormSlot] = [
    FormSlot("2tp-air", "2-ТП воздух", "reporting", "Отчетность/2-ТП воздух",
             keywords=("2-тп", "воздух")),
    FormSlot("2tp-waste", "2-ТП отходы", "reporting", "Отчетность/2-ТП отходы",
             keywords=("2-тп", "отход")),
    FormSlot("4-oos", "4-ОС", "reporting", "Отчетность/4-ООС",
             keywords=("4-оос", "4 оос")),
    FormSlot("waste-movement", "Движение отходов 1028", "reporting",
             "Отчетность/Движение отходов 1028", keywords=("1028", "журнал учета отход")),
    FormSlot("declaration-nvos", "Декларация", "reporting", "Отчетность/ДЕкларация",
             keywords=("деклараци", "нвос")),
    FormSlot("cadastre-spb", "КАДАСТР", "reporting", "Отчетность/КАДАСТР",
             keywords=("кадастр",)),
    FormSlot("pek", "Отчёт ПЭК", "reporting", "Отчетность/ОТчет ПЭК",
             keywords=("пэк", "производственн")),
    FormSlot("waste-passport", "ПОО (паспорта отходов)", "development",
             "Разработка/ПОО", keywords=("паспорт отход", "поо")),
    FormSlot("waste-inventory", "Инвентаризация отходов", "development",
             "Разработка/ИНВЕНТАРИЗАЦИЯ ОТХОДОВ",
             keywords=("инвентаризац", "отход")),
    FormSlot("air-inventory", "Инвентаризация выбросов", "development",
             "Разработка/ИНВЕНТАРИЗАЦИЯ ВЫБРОСОВ",
             keywords=("инвентаризац", "выброс")),
    FormSlot("nmu", "НМУ", "development", "Разработка/НМУ", keywords=("нму",)),
    FormSlot("pnoolr", "ПНООЛР", "development", "Разработка/ПНООЛР",
             keywords=("пноолр",)),
    FormSlot("pek-program", "Программа ПЭК", "development", "Разработка/ПЭК",
             keywords=("программа пэк",)),
    FormSlot("hazard-class", "Расчёт класса опасности", "development",
             "Разработка/РАСЧЕТ КЛАССА ОПАСНОСТИ",
             keywords=("класс опасност", "расчет класса")),
    FormSlot("tu-waste", "ТУ", "development", "Разработка/ТУ",
             keywords=("технические услови",)),
    FormSlot("nds", "НДС", "development", "Разработка/НДС", keywords=("ндс",)),
    FormSlot("ndv", "НДВ", "development", "Разработка/НДВ", keywords=("ндв",)),
    FormSlot("oos", "ООС", "development", "Разработка/ООС",
             keywords=("оос", "охрана окружающей")),
    FormSlot("2tp-water", "2-ТП водхоз", "reporting", "Отчетность/2-ТП водхоз",
             keywords=("2-тп", "водхоз")),
    FormSlot("plarn", "ПЛАРН", "development", "Разработка/ПЛАРН",
             keywords=("пларн", "разлив")),
    FormSlot("dvos", "ДВОС", "development", "Разработка/ДВОС",
             keywords=("двос", "декларация о воздействии")),
    # слоты по ИНВЕНТАРЬ_ФОРМЫ.md §4.5, §4.14, §6 (план раздел 6 п. 5):
    # текст приказа № 633 — образец формы заявки (генератор nvos_application);
    # протоколы КХА/биотестирования лабораторий (образцы в «Формах») — для протокола состава
    # (waste_composition) и разбора protocol_tables; единой формы протокола в
    # НПА нет — в forms_norms.NORMS кода нет (честно «НПА не описан»)
    FormSlot("nvos-application", "НВОС постановка на учёт", "development",
             "Разработка/НВОС постановка на учет", keywords=("постановк", "заявк")),
    FormSlot("waste-composition", "Протоколы", "development", "Разработка/Протоколы",
             keywords=("протокол",)),
    # декларация о составе и свойствах сточных вод (образец в «Формах» с
    # 30.10.2026): генератор development/ww_declaration.py (приложение № 1(1) к
    # Правилам № 644; НПА формы — forms_norms.NORMS['ww-declaration'])
    FormSlot("ww-declaration", "Декларация о составе и свойствах сточных вод", "reporting",
             "Отчетность/Декларация о соответствии сточных вод",
             keywords=("сточных вод",)),
    # справочные папки: программа эти документы НЕ генерирует (решение
    # пользователя), но образцы нужны ИИ-анализу и сверке раздела ООС
    FormSlot("", "ИЭИ (справочно)", "development", "Разработка/ИЭИ",
             keywords=("иэи", "изыскани")),
    FormSlot("", "Оценка (справочно)", "development", "Разработка/ОЦЕНКА",
             keywords=("оценка",)),
    # «таблица» — три формы приёмочной проверки в корне (ООС / ОТХОДЫ / АКТЫ, 30.09.2026):
    # это та же книга «таблички» с переделанным листом «отходы» (ИНВ-Ф §2)
    FormSlot("waste-table", "Табличка отходов", "reporting", "",
             keywords=("таблич", "отход", "таблица")),
    FormSlot("", "Перечень для контроля (воздух)", "reporting", "",
             keywords=("перечень для контроля",)),
    FormSlot("fkko-catalog", "Каталог ФККО", "reporting", "",
             keywords=("фкко",)),
]


def root() -> Path | None:
    for r in roots():
        if r.is_dir():
            return r
    return None


def scan() -> list[FormSlot]:
    """Что лежит в папке форм: для каждого документа — найденные бланки."""
    base = root()
    slots = [FormSlot(s.code, s.title, s.kind, s.folder, [], s.keywords)
             for s in SLOTS]
    if base is None:
        return slots
    for slot in slots:
        if slot.folder:
            d = base / slot.folder
            if d.is_dir():
                # рекурсивно: пользователь раскладывает образцы по подпапкам
                # «по требованиям Москвы», «объект в СПб …» — это разные
                # региональные/объектные варианты одной формы, все нужны
                slot.files = [str(f.relative_to(base)) for f in sorted(d.rglob("*"))
                              if f.is_file() and is_doc(f)]
        else:                                  # файлы в корне «Формы»
            for f in sorted(base.glob("*")):
                if f.is_file() and is_doc(f) and \
                        any(k in f.name.lower() for k in slot.keywords):
                    slot.files.append(f.name)
    return slots


def unslotted(slots: list[FormSlot] | None = None) -> dict[str, list[str]]:
    """Файлы «Форм», которых не видит ни один слот: {папка: [файлы]}.

    Пользователь заводит новые папки сам («Отчетность\\Декларация о
    соответствии сточных вод», 30.10.2026) — `scan()` смотрит только папки
    слотов, и такая папка выпадала из реестра молча. Папка — первые два
    уровня пути («Отчетность\\<папка>»), файл в корне без подходящего слота —
    под ключом «.»."""
    base = root()
    if base is None:
        return {}
    slots = slots if slots is not None else scan()
    known = {str(Path(f)) for s in slots for f in s.files}
    dirs = [Path(s.folder) for s in slots if s.folder]
    out: dict[str, list[str]] = {}
    for f in sorted(base.rglob("*")):
        if not f.is_file() or not is_doc(f):
            continue
        rel = f.relative_to(base)
        if str(rel) in known or any(_inside(rel, d) for d in dirs):
            continue
        parts = rel.parts[:-1]
        key = str(Path(*parts[:2])) if parts else "."
        out.setdefault(key, []).append(str(rel))
    return out


def _inside(rel: Path, folder: Path) -> bool:
    try:
        rel.relative_to(folder)
        return True
    except ValueError:
        return False


def sample_for(code: str) -> Path | None:
    """Путь к бланку-образцу документа (первый xlsx/xls, иначе первый файл)."""
    base = root()
    if base is None:
        return None
    slot = next((s for s in scan() if s.code == code and s.files), None)
    if not slot:
        return None
    files = [base / f for f in slot.files]
    xls = [f for f in files if f.suffix.lower() in (".xlsx", ".xlsm", ".xls")]
    return (xls or files)[0]


def find_missing(slots: list[FormSlot] | None = None, limit: int = 5) -> dict:
    """Поискать бланки для пустых папок на диске D: (архивы не вскрываем)."""
    slots = slots or scan()
    out: dict[str, list[str]] = {}
    dirs = [r for r in search_roots() if r.is_dir()]
    if not dirs:
        return out
    for slot in slots:
        if slot.has_sample or not slot.keywords:
            continue
        hits: list[str] = []
        for r in dirs:
            for f in r.rglob("*"):
                if len(hits) >= limit:
                    break
                if not f.is_file() or f.suffix.lower() not in DOC_EXTS:
                    continue
                name = f.name.lower()
                if all(k in name for k in slot.keywords):
                    hits.append(str(f))
            if len(hits) >= limit:
                break
        if hits:
            out[slot.title] = hits
    return out


def state_path() -> Path | None:
    base = root()
    return (base / STATE_FILE) if base else None


def read_registry() -> dict:
    """Прошлый снимок `реестр-форм.json` как есть ({} — нет или нечитаем)."""
    p = state_path()
    if not (p and p.exists()):
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


# определения слотов, которые реестр без поля "slots" (записан до 07.11.2026)
# знал иначе, чем сейчас. «форма ООС (1 таблица).xls» и «форма АКТЫ (3
# таблица).xls» лежат в корне «Форм» с 30.09.2026, а слот «Табличка отходов»
# стал их видеть 07.11.2026 (ключевое слово «таблица»): они «учтены впервые»,
# а не новые бланки (ревью 07.11.2026)
LEGACY_SLOT_DEFS: dict[str, dict] = {
    "Табличка отходов": {"folder": "", "keywords": ["таблич", "отход"]},
}


def slot_defs() -> dict[str, dict]:
    """Определения слотов {заголовок: {folder, keywords}} — пишутся в реестр,
    чтобы следующая проверка отличала новый файл от файла, который слот стал
    видеть после изменения своего определения."""
    return {s.title: {"folder": s.folder, "keywords": list(s.keywords)} for s in SLOTS}


def _seen_by(defn: dict, rel: str) -> bool:
    """Видел бы файл (путь относительно «Форм») слот с определением defn."""
    p = Path(rel)
    folder = str(defn.get("folder") or "")
    if folder:
        return _inside(p, Path(folder))
    return len(p.parts) == 1 and any(str(k) in p.name.lower() for k in defn.get("keywords") or [])


def diff_registry(slots: list[FormSlot] | None = None) -> dict:
    """Что появилось/исчезло с прошлой проверки — без записи реестра.

    Кроме added/removed: `prev_titles` (слоты, которые прошлый реестр знал),
    `prev_exts` (какие расширения он учитывал; старый реестр без поля —
    LEGACY_DOC_EXTS) и `prev_slots` (определения слотов на прошлой проверке;
    старый реестр без поля — нынешние, кроме LEGACY_SLOT_DEFS): так ревизор и
    проверка при запуске отличают новый бланк от файла, впервые учтённого
    после расширения реестра (`split_added`)."""
    slots = slots if slots is not None else scan()
    now = {s.title: sorted(s.files) for s in slots}
    reg = read_registry()
    prev = reg.get("forms", {}) if isinstance(reg.get("forms"), dict) else {}
    added, removed = {}, {}
    for title, files in now.items():
        was = set(prev.get(title, []))
        new_files = [f for f in files if f not in was]
        gone = [f for f in was if f not in files]
        if new_files:
            added[title] = new_files
        if gone:
            removed[title] = gone
    exts = reg.get("exts")
    defs = reg.get("slots")
    prev_slots = ({t: d for t, d in defs.items() if isinstance(d, dict)}
                  if isinstance(defs, dict) else {**slot_defs(), **LEGACY_SLOT_DEFS})
    return {"added": added, "removed": removed, "first_run": not prev, "now": now,
            "prev_titles": sorted(prev), "prev_exts": sorted(exts) if isinstance(exts, list)
            else sorted(LEGACY_DOC_EXTS), "prev_slots": prev_slots}


def split_added(d: dict) -> tuple[dict, dict]:
    """Разделить `added` из diff_registry: (новые бланки, учтённые впервые).

    Учтён впервые — файл, который лежал в «Формах» и раньше, но прошлый
    реестр его не считал: слот добавлен в SLOTS после прошлой проверки
    (title нет в prev_titles), расширение раньше не учитывалось (.txt/.rtf/
    .xml с 07.11.2026), определение слота изменилось и старое файл не видело
    («Табличка отходов» + «таблица»). Это не «новые бланки» — ни плашка
    проверки при запуске, ни ревизор не должны так их называть (ревью
    07.11.2026: «Протоколы» — 13 pdf 2025 года, текст № 633 и т. п.)."""
    added = d.get("added") or {}
    if d.get("first_run"):
        return {t: list(f) for t, f in added.items()}, {}
    prev_titles = set(d.get("prev_titles") or [])
    prev_exts = {str(e).lower() for e in (d.get("prev_exts") or [])}
    prev_slots = d.get("prev_slots") or {}
    fresh: dict[str, list[str]] = {}
    first: dict[str, list[str]] = {}
    for title, files in added.items():
        old = prev_slots.get(title)
        for f in files:
            if (title not in prev_titles or Path(f).suffix.lower() not in prev_exts
                    or (isinstance(old, dict) and not _seen_by(old, f))):
                first.setdefault(title, []).append(f)
            else:
                fresh.setdefault(title, []).append(f)
    return fresh, first


def readonly() -> bool:
    return os.environ.get(READONLY_ENV, "").strip() not in ("", "0")


def write_registry(now: dict) -> bool:
    """Записать снимок реестра {слот: [файлы]}. False — не записан (нет папки
    «Формы», режим ECODOC_FORMS_READONLY=1 или ошибка записи)."""
    p = state_path()
    if not p or readonly():
        return False
    # запись через временный файл: снимок лежит в общей папке OneDrive,
    # и его могут писать одновременно проверка при запуске и кнопка
    tmp = p.with_suffix(f".tmp{os.getpid()}")
    try:
        tmp.write_text(json.dumps({"checked": date.today().isoformat(),
                                   "exts": sorted(DOC_EXTS),
                                   "slots": slot_defs(),
                                   "forms": now}, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        atomic_replace(tmp, p)
        return True
    except OSError:
        return False
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def check_new() -> dict:
    """Сравнить с прошлой проверкой: что появилось/исчезло с прошлого запуска.

    `added` — только новые бланки; файлы, которые реестр учёл впервые
    (новый слот, новое расширение, расширенный слот — `split_added`), —
    отдельно в `first_counted`: плашка проверки при запуске и кнопка реестра
    показывают `added` как «новые бланки», и учтённые впервые туда не
    попадают. Реестр перезаписывается (кроме режима ECODOC_FORMS_READONLY=1)."""
    d = diff_registry()
    write_registry(d["now"])
    fresh, first = split_added(d)
    return {"added": fresh, "removed": d["removed"], "first_run": d["first_run"],
            "first_counted": first}


def summary() -> str:
    """Текстовый отчёт: какие бланки есть, каких нет."""
    base = root()
    if base is None:
        return ("Папка с формами не найдена. Ожидается "
                f"{roots()[0]} — положите туда бланки документов.")
    slots = scan()
    have = [s for s in slots if s.has_sample]
    miss = [s for s in slots if not s.has_sample]
    lines = [f"── Бланки документов ({base}) ──",
             f"есть образцы: {len(have)} из {len(slots)}"]
    for s in have:
        lines.append(f"  ✓ {s.title}: {len(s.files)} файл(ов) — {s.files[0]}")
    if miss:
        lines.append("нет образцов:")
        for s in miss:
            lines.append(f"  ○ {s.title}"
                         + (f" (папка {s.folder})" if s.folder else ""))
    return "\n".join(lines)
