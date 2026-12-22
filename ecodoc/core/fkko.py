"""Каталог ФККО: проверка кодов отходов по действующему классификатору.

Требование ТЗ: «нужно проверить данные по ФККО, взятые из ДАННЫХ, по
действующему ФККО по внешним официальным источникам автоматом».

Как устроено:
  * оффлайн-справочник `data/fkko.json` — то, с чем сверяемся всегда;
  * обновление — командой/кнопкой: качаем открытые данные ФККО (Росприроднадзор
    публикует каталог; ссылки настраиваются в `SOURCES`), разбираем и
    перезаписываем справочник;
  * если каталога нет или кода в нём нет — не выдумываем: говорим «в каталоге
    не найден», а формат проверяем структурно (11 цифр, класс 1–5).

Структура файла:
    {"updated": "2026-07-31", "source": "…", "codes":
        {"47110101521": {"name": "…", "class": 1}, …}}
"""
from __future__ import annotations

from ecodoc.core.atomic import atomic_replace

import json
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

BUILTIN_FILE = Path(__file__).resolve().parents[1] / "data" / "fkko.json"


def user_file() -> Path:
    """Куда пишется каталог, загруженный пользователем.

    В общую базу, а не в папку программы: базой пользуются все компьютеры, и
    при переходе на новую версию каталог не теряется вместе со старой папкой.
    Путь берётся функцией (не константой), иначе тесты писали бы в живую базу."""
    import os
    env = os.environ.get("ECODOC_FKKO", "")
    if env:
        return Path(env)
    from ecodoc.core import workspace
    return workspace.root() / "справочники" / "fkko.json"


def data_file() -> Path:
    """Действующий файл каталога — более СВЕЖИЙ из двух.

    Пользовательский каталог лежит в общей базе и живёт дольше программы;
    встроенный обновляется с новой версией. Если в поставку пришёл каталог
    новее того, что в базе, работать надо по нему — иначе обновление
    программы не доносило бы до пользователя новые коды ФККО."""
    u = user_file()
    if not u.exists():
        return BUILTIN_FILE
    if not BUILTIN_FILE.exists():
        return u
    return u if _stamp_of(u) >= _stamp_of(BUILTIN_FILE) else BUILTIN_FILE


def _stamp_of(path: Path) -> str:
    """Дата снимка каталога («updated») — по ней сравниваем свежесть."""
    try:
        head = path.read_text(encoding="utf-8-sig")[:200]
        m = re.search(r'"updated"\s*:\s*"([^"]*)"', head)
        return m.group(1) if m else ""
    except OSError:
        return ""

# Каталог берём с сайта Росприроднадзора: открытых данных (xlsx/csv/json) он не
# публикует, но каталог отдаётся постранично — это единственный машиночитаемый
# путь получить действующую редакцию целиком.
RPN_PAGE = "https://rpn.gov.ru/fkko/"
RPN_MORE = "https://rpn.gov.ru/fkko/nav-more-fkko/page-{n}/"
SOURCES = [RPN_PAGE]

# Действующая редакция — для реквизитов в документах и проверки свежести файла.
CURRENT_EDITION = ("приказ Росприроднадзора от 22.05.2017 № 242 "
                   "(в ред. приказа от 08.06.2026 № 341)")
# Коды, введённые последними приказами: если их нет — каталог устарел.
FRESH_MARKERS = ("31211471201",   # приказ № 723 от 20.12.2024
                 "22241112205",   # приказ № 341 от 08.06.2026
                 "31313411313")   # приказ № 341 от 08.06.2026

_CACHE: dict = {}


@dataclass
class Check:
    code: str                 # нормализованный код (11 цифр)
    ok: bool                  # код годен (структура верна и каталог не против)
    verified: bool = False    # подтверждён действующим каталогом
    name: str = ""            # наименование по каталогу
    hazard: int = 0           # класс опасности по каталогу
    problem: str = ""         # что не так, если не ok
    note: str = ""            # пояснение, когда проверить нечем
    name_mismatch: str = ""   # наше наименование разошлось с каталогом
    stale: str = ""           # каталог, по которому сверяли, устарел (текст is_stale)


def catalog() -> dict:
    """Каталог из файла (кэш по пути и времени изменения)."""
    path = data_file()
    if not path.exists():
        return {}
    key = (str(path), path.stat().st_mtime)
    if _CACHE.get("key") != key:
        try:
            _CACHE["data"] = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            _CACHE["data"] = {}
        _CACHE["key"] = key
    return _CACHE.get("data") or {}


def codes() -> dict:
    return catalog().get("codes") or {}


def updated() -> str:
    return catalog().get("updated", "")


def norm(code) -> str:
    return re.sub(r"\D", "", str(code or ""))


def structure_problem(code: str) -> str:
    """Структурная проверка кода — работает и без каталога."""
    d = norm(code)
    if not d:
        return "код ФККО не заполнен"
    if len(d) != 11:
        return f"в коде ФККО должно быть 11 цифр, а здесь {len(d)}"
    if d[0] == "0":
        return "код ФККО не может начинаться с нуля"
    if d[-1] not in "12345":
        return ("последняя цифра — класс опасности (1–5); «0» бывает только у "
                "групповых заголовков каталога, в отчётность они не идут")
    return ""


def _current_stale() -> str:
    """is_stale() действующего каталога — с кэшем по тому же ключу, что и сам
    каталог: check() зовут на каждый код, а обход 9 тыс. записей на каждый
    вызов — лишняя работа. Пустой каталог здесь не «устаревший» (про это —
    отдельная подсказка «каталог не загружен»)."""
    cat = catalog()
    if not cat.get("codes"):
        return ""
    key = _CACHE.get("key")
    if _CACHE.get("stale_key") != key or "stale" not in _CACHE:
        _CACHE["stale"] = is_stale(cat)
        _CACHE["stale_key"] = key
    return _CACHE["stale"]


def _stale_note(why: str) -> str:
    return (f"⚠ каталог ФККО, по которому идёт сверка, устарел: {why} — обновите "
            f"каталог кнопкой «Обновить каталог ФККО»") if why else ""


def check(code, name: str = "") -> Check:
    """Проверить код по действующему каталогу (и наименование, если задано).

    Если сам действующий каталог — устаревшая редакция (is_stale), каждая
    проверка несёт об этом предупреждение (поля stale и note): «код найден» в
    отменённом ФККО ещё не значит «код действует», а «кода нет» — что код
    неверен. Позиция «Исключен. - Приказ …» кода не подтверждает (ok=False)."""
    d = norm(code)
    problem = structure_problem(d)
    if problem:
        return Check(code=d, ok=False, problem=problem)
    cat = codes()
    if not cat:
        # каталога нет — код не виноват: структура верна, сверить просто нечем
        return Check(code=d, ok=True, verified=False,
                     note="каталог ФККО не загружен — нажмите «Обновить каталог ФККО»")
    stale = _current_stale()
    rec = cat.get(d)
    if not rec:
        if catalog().get("partial"):
            # частичный каталог: отсутствие кода ещё ничего не доказывает
            return Check(code=d, ok=True, verified=False,
                         note="кода нет в загруженном (частичном) каталоге — "
                              "загрузите полный ФККО, чтобы проверить")
        # каталог — снимок на дату: код, внесённый в ФККО позже, здесь не
        # найдётся, поэтому дату называем и подсказываем обновление
        when = catalog().get("updated", "")
        return Check(code=d, ok=False, verified=False,
                     problem="кода нет в каталоге ФККО"
                             + (f" (снимок от {when})" if when else "")
                             + " — проверьте код; если он новый, обновите "
                               "каталог кнопкой «Обновить каталог ФККО»",
                     note=_stale_note(stale), stale=stale)
    if _excluded(rec):
        # позиция «Исключен. - Приказ …» (сводная редакция или старый снимок):
        # код в каталоге есть, но не действует — это не подтверждение
        return Check(code=d, ok=False, verified=False,
                     problem=f"код исключён из ФККО ({str(rec.get('name', '')).strip()[:90]}) "
                             f"— подберите действующий код",
                     note=_stale_note(stale), stale=stale)
    chk = Check(code=d, ok=True, verified=True, name=rec.get("name", ""),
                hazard=int(rec.get("class") or 0),
                note=_stale_note(stale), stale=stale)
    if name and chk.name:
        ours = re.sub(r"\s+", " ", name).strip().lower().replace("ё", "е")
        theirs = re.sub(r"\s+", " ", chk.name).strip().lower().replace("ё", "е")
        if ours and theirs and ours[:40] != theirs[:40]:
            chk.name_mismatch = chk.name
            # расхождение наименования — главное сообщение строки: потребители
            # берут «problem or note or …» (intake/insight.py), и предупреждение
            # об устаревшем каталоге его заслоняло; оно остаётся в поле stale
            chk.note = ""
    return chk


def _words(text: str) -> set:
    s = str(text or "").lower().replace("ё", "е")
    s = re.sub(r"\([^)]*\)", " ", s)
    return {w for w in re.findall(r"[а-яa-z0-9]+", s) if len(w) > 3}


def suggest_by_name(name: str, limit: int = 3) -> list[dict]:
    """Подобрать код ФККО по наименованию отхода.

    Когда код из документа не найден в каталоге, чаще всего наименование
    написано верно — по нему и ищем. Возвращаем несколько вариантов с мерой
    совпадения: выбирает всё равно пользователь, программа не подставляет
    код молча."""
    target = _words(name)
    if not target:
        return []
    out = []
    for code, rec in codes().items():
        if code[-1] == "0" or _excluded(rec):   # заголовки и исключённые не предлагаем
            continue
        cand = _words(rec.get("name", ""))
        if not cand:
            continue
        common = target & cand
        if not common:
            continue
        score = len(common) / max(len(target | cand), 1)
        out.append({"code": code, "name": rec.get("name", ""),
                    "class": rec.get("class", 0), "score": round(score, 3)})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def check_context(ctx) -> list[dict]:
    """Проверить все отходы объекта: движение и справки-акты."""
    seen, out = set(), []
    for w in list(ctx.wastes) + list(ctx.waste_acts):
        code = norm(getattr(w, "fkko_code", ""))
        if not code or code in seen:
            continue
        seen.add(code)
        c = check(code, getattr(w, "name", ""))
        row = {"code": code, "ok": c.ok, "verified": c.verified,
               "problem": c.problem, "note": c.note,
               "catalog_name": c.name, "our_name": getattr(w, "name", ""),
               "name_mismatch": c.name_mismatch, "stale": c.stale,
               "catalog_class": c.hazard,
               "our_class": int(getattr(w, "hazard_class", 0) or 0)}
        row["class_mismatch"] = bool(c.ok and c.hazard
                                     and row["our_class"]
                                     and c.hazard != row["our_class"])
        # кода нет в каталоге — почти всегда это опечатка распознавания
        # настоящего кода (43110001515 вместо 43111001515): подбираем по
        # наименованию, чтобы в GUI была кнопка «Заменить», а не одно замечание
        row["suggest"] = []
        if not c.ok or c.name_mismatch:
            row["suggest"] = [{"code": s["code"], "code_fmt": fmt(s["code"]),
                               "name": s["name"], "score": round(float(s["score"]), 2)}
                              for s in suggest_by_name(getattr(w, "name", ""), 3)
                              if s["code"] != code]
        out.append(row)
    return out


def save(records: dict, source: str = "", partial: bool = False,
         stamp: str = "", origin: str = "manual") -> Path:
    """Записать каталог (код → {name, class}).

    partial=True — набор заведомо неполный (встроенный минимум или выборка):
    тогда отсутствие кода не считается ошибкой.
    stamp — отпечаток файла-источника, чтобы не перечитывать его каждый запуск.
    origin — «forms» (подхвачен автоматически из папки «Формы»), «builtin»
    (встроенный минимум seed_builtin) или «manual» (пользователь загрузил
    файл/скачал сам). Автосинхронизация ручной каталог не трогает: явное
    действие пользователя автоматика отменять не должна."""
    path = user_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"updated": date.today().isoformat(), "source": source,
               "partial": bool(partial), "stamp": stamp, "origin": origin,
               "codes": records}
    # временный файл уникален на процесс: сохранение может идти одновременно
    # из фонового потока запуска и из обработчика кнопки
    tmp = path.with_suffix(f".tmp{os.getpid()}")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        atomic_replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    _CACHE.clear()
    return path


def parse(text: str) -> dict:
    """Разобрать каталог из открытых данных: JSON-массив либо текст/CSV.

    Форматы публикации меняются, поэтому берём общее: пары «11-значный код +
    наименование» в любой структуре."""
    records: dict = {}
    text = (text or "").strip()
    if text.startswith("[") or text.startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        rows = data if isinstance(data, list) else (
            data.get("codes") or data.get("data") or [] if isinstance(data, dict) else [])
        if isinstance(rows, dict):                    # уже готовый {код: {...}}
            for code, rec in rows.items():
                d = norm(code)
                if len(d) == 11:
                    records[d] = {"name": (rec or {}).get("name", "") if isinstance(rec, dict) else str(rec),
                                  "class": int(d[-1]) if d[-1].isdigit() else 0}
            return records
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            code = norm(row.get("code") or row.get("fkko") or row.get("КОД") or "")
            name = (row.get("name") or row.get("наименование")
                    or row.get("НАИМЕНОВАНИЕ") or "")
            if len(code) == 11:
                records[code] = {"name": str(name).strip(),
                                 "class": int(code[-1]) if code[-1].isdigit() else 0}
        if records:
            return records
    # текст/CSV/HTML: «4 71 101 01 52 1  Лампы ртутные…»
    for m in re.finditer(r"(\d[\d\s]{9,15}\d)[\s|;,\t]+([^\n\r|;]{5,300})", text):
        code = norm(m.group(1))
        if len(code) != 11:
            continue
        name = re.sub(r"\s+", " ", m.group(2)).strip(" ;|,\t")
        records.setdefault(code, {"name": name,
                                  "class": int(code[-1]) if code[-1].isdigit() else 0})
    return records


_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}


def _hazard_from(value, code: str) -> int:
    """Класс опасности: римская цифра из каталога, иначе последняя цифра кода."""
    s = str(value or "").strip().upper().replace("КЛАСС", "").strip(" .")
    if s in _ROMAN:
        return _ROMAN[s]
    if s in ("1", "2", "3", "4", "5"):     # именно одна цифра, не подстрока
        return int(s)
    return int(code[-1]) if code and code[-1] in "12345" else 0


def _code_from(value) -> str:
    """Код ФККО из ячейки: числа приходят как 11101011495.0."""
    s = str(value or "").strip()
    if s.endswith(".0"):
        s = s[:-2]
    return re.sub(r"\D", "", s)


def parse_table(path: Path) -> dict:
    """Каталог из таблицы Excel: колонки «Код», «Наименование», «Класс опасности».

    Читаем ячейки напрямую, а не текстовое представление: в выгрузках ФККО
    коды хранятся числами (11101011495.0), а класс — римскими цифрами, и по
    тексту это разбирается ненадёжно."""
    rows: list[list] = []
    suffix = path.suffix.lower()
    if suffix == ".xls":
        import xlrd
        book = xlrd.open_workbook(str(path))
        for sh in book.sheets():
            rows += [[sh.cell_value(r, c) for c in range(sh.ncols)]
                     for r in range(sh.nrows)]
    else:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            rows += [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()

    records: dict = {}
    col_code = col_name = col_class = None
    for row in rows:
        cells = [str(c or "").strip() for c in row]
        low = [c.lower() for c in cells]
        # строка заголовков — запоминаем, где какая колонка
        if col_code is None and any(c.startswith("код") for c in low):
            for i, c in enumerate(low):
                if c.startswith("код"):
                    col_code = i
                elif c.startswith("наимен"):
                    col_name = i
                elif "класс" in c:
                    col_class = i
            continue
        if col_code is None or col_code >= len(row):
            continue
        code = _code_from(row[col_code])
        if len(code) != 11:
            continue
        name = cells[col_name] if col_name is not None and col_name < len(cells) else ""
        hazard = _hazard_from(row[col_class] if col_class is not None
                              and col_class < len(row) else "", code)
        rec = {"name": name, "class": hazard}
        if code[-1] == "0":            # групповой заголовок каталога, не позиция
            rec["group"] = True
        records[code] = rec
    return records


def load_file(path: str | Path) -> tuple[int, str]:
    """Загрузить каталог из файла пользователя (xls/xlsx/csv/json/txt).

    Открытого машиночитаемого ФККО в сети нет (Росприроднадзор публикует
    каталог страницей и файлами), поэтому это основной путь получить полный
    справочник: скачали файл — указали его здесь."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Файл не найден: {p}")
    if p.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
        records = parse_table(p)
        if not records:                       # вдруг это не таблица, а текст
            from ecodoc.parsers.text_extract import extract
            records = parse(extract(p, ocr=False).text)
    else:
        records = parse(p.read_text(encoding="utf-8-sig", errors="replace"))
    if not records:
        raise ValueError("В файле не найдено ни одной пары «код ФККО + наименование»")
    # в справочник пишем только имя файла: сам справочник лежит в публичном
    # репозитории, полные пути с диска пользователя туда попадать не должны
    save(records, source=p.name, partial=len(records) < 1000)
    _LAST_SYNC.clear()          # явная загрузка: «файл не применён» больше не так
    return len(records), str(p)


def find_in_forms() -> Path | None:
    """Файл каталога ФККО в папке «Формы» пользователя (если он там есть).

    Пользователь держит там бланки документов — там же лежит и выгрузка ФККО."""
    from ecodoc.core import forms_registry
    base = forms_registry.root()
    if base is None:
        return None
    exts = (".xls", ".xlsx", ".xlsm", ".csv", ".json", ".txt")
    hits = [f for f in base.rglob("*")
            if f.is_file() and f.suffix.lower() in exts
            and "фкко" in f.name.lower()]
    if not hits:
        return None
    # файлов может быть несколько (старая выгрузка + свежая) — берём свежайший
    return max(hits, key=lambda f: f.stat().st_mtime)


class StaleFormsFile(RuntimeError):
    """Файл ФККО из «Форм» — устаревшая редакция: кнопка его сама не
    применяет. Поднимается только from_forms_folder(ask=True) — для окна,
    которое умеет спросить; текст — вопрос с обоими путями (скачать
    действующий каталог с сайта РПН или применить файл явно). note — причина
    без вопроса, path — файл, can_download — сеть ещё не пробовали."""

    can_download = True

    def __init__(self, note: str, path: str = "", why: str = "", kept: str = ""):
        self.note = note
        self.path = path
        # что делать и путь — в начале: ответ кнопки сервер обрезает (400
        # знаков), и обрезаться должен хвост причины, а не выбор
        name = Path(path).name if path else "ФККО"
        super().__init__(
            f"Файл «{name}» из «Форм» — устаревшая редакция ФККО, не применён. "
            f"Скачать действующий каталог с сайта Росприроднадзора или применить файл "
            f"всё равно? Явно: укажите путь в окне «Обновить каталог ФККО»"
            + (f": {path}" if path else "") + ". "
            + (f"Оставлен {kept}. " if kept else "") + f"Причина: {why or note}")


# Итог последней сверки с «Формами» (для плашки запуска): почему файл не
# применён или что применён устаревший. Сбрасывается каждым sync_from_forms.
_LAST_SYNC: dict = {}


def last_sync_note() -> str:
    """Причина, по которой последний sync_from_forms не применил файл ФККО из
    «Форм» («файл «…» из папки «Формы» не применён: …; работаем по каталогу
    программы от … (N кодов)»), или предупреждение, что применённый файл —
    устаревшая редакция (первый запуск, действующий каталог был не лучше).
    Пустая строка — сказать нечего."""
    return str(_LAST_SYNC.get("note") or "")


def _held_hint() -> str:
    """Подсказка про файл из «Форм», который последняя сверка не применила
    (устаревшая редакция), — для ошибок update(): без неё совет «положите
    выгрузку в «Формы»» уводил бы к тому же самому файлу."""
    held = str(_LAST_SYNC.get("held") or "")
    if not held or not Path(held).exists():
        return ""
    what = _LAST_SYNC.get("what") or ""
    return (f"Файл «{Path(held).name}» из «Форм» — устаревшая редакция ФККО, не применён; "
            f"нужен именно он — укажите путь в окне «Обновить каталог ФККО»: {held}. "
            f"Иначе замените его действующей выгрузкой. "
            + (f"Работаем по каталогу {what}." if what else "Каталог ФККО не загружен.")
            + (f" Причина: {_LAST_SYNC['why']}" if _LAST_SYNC.get("why") else ""))


def from_forms_folder(confirm: bool = False, ask: bool = False) -> tuple[int, str] | None:
    """Загрузить каталог из папки «Формы», если файл там нашёлся (кнопка
    «Обновить каталог ФККО», gui/server.py::api_fkko_update).

    Файл — устаревшая редакция (is_stale): без confirm=True он кнопкой не
    применяется — ни поверх полного и свежего каталога (молча откатил бы его
    к отменённому ФККО), ни поверх частичного/устаревшего (тот же файл
    применялся бы при каждом нажатии, и до сети кнопка не доходила бы
    никогда). Тогда возвращаем None, как будто годного файла в «Формах» нет:
    кнопка идёт дальше — качать действующий каталог с сайта РПН (update()),
    как и обещает её окно; причина — в last_sync_note(), а если и сеть не
    выручит, ошибка update() назовёт файл и как применить его явно.
    ask=True — вместо None поднять StaleFormsFile с вопросом (оба пути) — для
    окна, которое умеет спросить. Явное «да» — путь к файлу в окне кнопки
    (load_file, ручная загрузка) или вызов с confirm=True."""
    f = find_in_forms()
    if f is None:
        return None
    n = sync_from_forms(force=True, confirm=confirm)
    if not n and _LAST_SYNC.get("held") and ask:
        raise StaleFormsFile(_LAST_SYNC.get("note", ""), _LAST_SYNC["held"],
                             why=_LAST_SYNC.get("why", ""), kept=_LAST_SYNC.get("kept", ""))
    return (n, str(f)) if n else None


def sync_from_forms(force: bool = False, confirm: bool = False) -> int:
    """Подхватить каталог из «Форм», если он новее загруженного.

    Вызывается при запуске: пользователь кладёт свежую выгрузку ФККО в папку
    с бланками, и она должна применяться сама, без кнопок. Возвращает число
    загруженных кодов (0 — если перечитывать нечего).

    Каталог, загруженный пользователем вручную (кнопкой или из сети), сама
    не трогает — иначе свежий справочник затирался бы старым файлом из
    «Форм» при каждом запуске. Кнопка «Обновить каталог» зовёт с force=True.

    Свежая дата файла ещё не значит свежее содержимое: у пользователя в
    «Формах» лежит ФККО-2014 (7 499 кодов, позиции «Исключен. - Приказ …»).
    Поэтому разобранный файл проверяется is_stale(); устаревшая редакция НЕ
    заменяет полный и свежий действующий каталог при запуске, а кнопкой
    (force) без confirm=True не применяется вовсе (кнопка идёт в сеть, см.
    from_forms_folder); причина — в last_sync_note(). При запуске, когда
    каталога нет или он сам частичный/устаревший, файл применяется, как
    раньше, но его устаревание тоже попадает в last_sync_note(). Выборка
    (меньше 1000 кодов) применяется, как раньше (is_stale частичный набор не
    судит), но замену полного каталога выборкой last_sync_note() тоже
    называет."""
    _LAST_SYNC.clear()
    f = find_in_forms()
    if f is None:
        return 0
    cat = catalog()
    # «builtin» — встроенный минимум seed_builtin: явного выбора пользователя
    # в нём нет, полная выгрузка из «Форм» должна его заменять сама
    if not force and cat.get("codes") and cat.get("origin", "forms") not in ("forms", "builtin"):
        return 0                       # ручной каталог автоматом не заменяем
    try:
        st = f.stat()
        # в отпечатке и размер: подменённый в ту же секунду файл тоже должен
        # считаться новым
        stamp = f"{f.name}@{int(st.st_mtime)}@{st.st_size}"
    except OSError:
        return 0
    if not force and cat.get("stamp") == stamp:
        return 0                       # тот же файл — уже загружен
    current = cat.get("codes") or {}
    # действующий каталог полный и не устаревший — его есть что терять
    current_good = bool(current) and not cat.get("partial") and _current_stale() == ""
    older = False
    if not force and current:
        # применяем только файл, который ДЕЙСТВИТЕЛЬНО новее действующего
        # каталога: выгрузка в «Формах» бывает древним снимком (у пользователя
        # лежал ФККО-2014 на 7499 кодов), и она не должна затирать свежий
        # каталог, пришедший с обновлением программы (9146 кодов)
        from datetime import date as _date
        file_day = _date.fromtimestamp(st.st_mtime).isoformat()
        # строго старше: файл того же дня — это свежая подмена, её принимаем
        # (изменение того же файла в тот же день ловится штампом выше)
        older = str(cat.get("updated", "")) > file_day
        if older and current_good:
            return 0
    try:
        records = parse_table(f) if f.suffix.lower() in (".xls", ".xlsx", ".xlsm") \
            else parse(f.read_text(encoding="utf-8-sig", errors="replace"))
    except Exception:
        return 0
    if not records:
        return 0
    partial = len(records) < 1000
    # дата файла свежая, а содержимое? Смотрим на суть, как у действующего
    # каталога: снимок отменённой редакции молча откатил бы 9 тыс. кодов
    # к ФККО-2014, и коды отходов сверялись бы со старым перечнем
    why = is_stale({"codes": records, "partial": partial})
    if older and (why or partial):
        # файл старше частичного/устаревшего действующего каталога берём только
        # полным и свежим по содержимому — иначе это не улучшение
        return 0
    # кнопка (force) устаревший файл без confirm не применяет никогда: она — за
    # действующим каталогом, и при частичном/устаревшем текущем каталоге тот же
    # файл применялся бы на каждое нажатие, а до сети дело не доходило бы
    if why and not confirm and (current_good or force):
        what = ""
        if current:
            flags = ", ".join(x for x in (("частичный" if cat.get("partial") else ""),
                                          ("устаревший" if _current_stale() else "")) if x)
            what = (f"программы от {cat.get('updated') or '—'} ({len(current)} кодов"
                    + (f", {flags}" if flags else "") + ")")
        _LAST_SYNC.update(
            note=f"файл «{f.name}» из папки «Формы» не применён: {why}; "
                 + (f"работаем по каталогу {what}" if what else "каталог ФККО не загружен"),
            held=str(f), why=why, what=what, kept=f"каталог {what}" if what else "")
        return 0
    save(records, source=f.name, partial=partial, stamp=stamp, origin="forms")
    if partial and current_good:
        # выборку is_stale не судит, и применяется она, как раньше (так задумано
        # для «Форм»), но полный каталог ею заменён — говорим об этом
        _LAST_SYNC["note"] = (f"каталог ФККО взят из файла «{f.name}» папки «Формы»: в нём "
                              f"{len(records)} кодов — это выборка, а не полный каталог "
                              f"(в действующем ФККО их около 9150); коды вне выборки "
                              f"не проверяются")
    elif why:
        # применили, потому что лучше нет (первый запуск или действующий сам
        # устарел), но говорим об этом — плашка запуска
        _LAST_SYNC["note"] = (f"каталог ФККО взят из файла «{f.name}» папки «Формы» "
                              f"({len(records)} кодов), но {why} — замените файл "
                              f"действующей выгрузкой ФККО")
    return len(records)


def seed_builtin() -> int:
    """Подготовить каталог, если его ещё нет.

    Сначала ищем полную выгрузку ФККО в папке «Формы» пользователя (он держит
    её там вместе с бланками), и только если не нашли — ставим встроенный
    минимум из справочника частых отходов (помечается как частичный)."""
    if codes():
        return 0
    try:
        # каталога нет — сравнивать не с чем: файл из «Форм» берём и устаревший
        # (confirm), но его устаревание — в last_sync_note() и в каждой проверке
        n = sync_from_forms(force=True, confirm=True)
        if n:
            return n
    except Exception:
        pass
    try:
        from ecodoc.core.refdata import common_wastes
        records = {norm(w["fkko"]): {"name": w.get("name", ""),
                                     "class": int(w.get("class") or 0)}
                   for w in common_wastes() if norm(w.get("fkko", ""))}
    except Exception:
        records = {}
    if records:
        # origin «builtin», не «manual»: минимум ставит программа, а не
        # пользователь, — полная выгрузка в «Формах» заменит его при запуске
        save(records, source="встроенный справочник частых отходов", partial=True,
             origin="builtin")
    return len(records)


def _excluded(rec) -> bool:
    """Позиция каталога — «Исключен. - Приказ …», а не вид отхода."""
    name = str((rec or {}).get("name", "") if isinstance(rec, dict) else rec)
    return "исключен" in name.lower().replace("ё", "е")[:12]


def is_stale(cat: dict | None = None) -> str:
    """Признаки того, что каталог — старая редакция. Пустая строка = свежий.

    Каталог из файла пользователя может быть снимком отменённой редакции:
    дата файла свежая, а содержимое — многолетней давности. Смотрим на суть:
    объём и маркеры последних приказов. Строки «Исключен» (так помечены
    позиции в ФККО-2014, отменённом приказом № 242) сами по себе не довод:
    сводная редакция действующего ФККО в справочных системах тоже показывает
    позиции, исключённые поздними приказами, — и полная свежая выгрузка с ними
    не должна отвергаться как «отменённая». Они уточняют диагноз, только когда
    есть и другой признак (мало кодов или нет кодов последних приказов)."""
    cat = catalog() if cat is None else cat
    rec = cat.get("codes") or {}
    if not rec:
        return "каталог не загружен"
    if cat.get("partial"):
        return ""                       # частичный — про свежесть не судим
    missing = [c for c in FRESH_MARKERS if c not in rec]
    excluded = sum(1 for v in rec.values() if _excluded(v))
    if excluded and (missing or len(rec) < 9000):
        return (f"это снимок ОТМЕНЁННОГО каталога: в нём {excluded} позиций "
                f"помечены «Исключен. — Приказ …». Действующий — "
                f"{CURRENT_EDITION}")
    if len(rec) < 9000:
        return (f"в каталоге {len(rec)} кодов, а в действующем ФККО их около "
                f"9150 — похоже на устаревшую или неполную выгрузку")
    if missing:
        return (f"нет кодов из последних приказов ({', '.join(missing)}) — "
                f"каталог старее редакции {CURRENT_EDITION}")
    return ""


def fetch_rpn(timeout: int = 30, progress=None) -> dict:
    """Выкачать действующий каталог с сайта Росприроднадзора.

    Каталог отдаётся постранично по 20 позиций (~460 страниц). Открытых
    данных РПН не публикует, поэтому это единственный способ получить
    действующую редакцию машиной."""
    import urllib.parse
    import urllib.request

    hdr = {"User-Agent": "Mozilla/5.0 (compatible; EcoDoc)",
           "X-Requested-With": "XMLHttpRequest",
           "Content-Type": "application/x-www-form-urlencoded"}

    def get(url: str, post: bool = False) -> str:
        data = urllib.parse.urlencode({"AJAX": "Y"}).encode() if post else None
        req = urllib.request.Request(url, data=data, headers=hdr)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")

    first = get(RPN_PAGE)
    total = 0
    m = re.search(r"Показано\s*\d+\s*-\s*\d+\s*из\s*(\d+)", first)
    if m:
        total = int(m.group(1))
    records: dict = {}

    # на первой странице каталог отдан готовым JSON-списком в инициализаторе
    for code, name in re.findall(
            r"'CODE'\s*:\s*'(\d{11})'\s*,\s*'NAME'\s*:\s*'((?:[^'\\]|\\.)*)'",
            first):
        records[code] = _rec(code, name.replace("\\'", "'"))

    pages = (total + 19) // 20 if total else 500
    row = re.compile(r'href="/fkko/(\d{11})/"[^>]*>(.*?)</a>', re.S)
    empty = 0
    for n in range(1, pages + 1):
        try:
            html = get(RPN_MORE.format(n=n), post=True)
        except Exception:
            empty += 1
            if empty >= 3:
                break
            continue
        found = row.findall(html)
        if not found:
            empty += 1
            if empty >= 3:               # три пустые подряд — каталог кончился
                break
            continue
        empty = 0
        for code, name in found:
            name = re.sub(r"<[^>]+>", " ", name)
            records[code] = _rec(code, name)
        if progress and n % 25 == 0:
            progress(len(records), total)
    return records


def _rec(code: str, name: str) -> dict:
    """Запись каталога: наименование чистим от разметки, класс — из кода."""
    name = re.sub(r"&[a-z]+;", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    rec = {"name": name,
           "class": int(code[-1]) if code[-1] in "12345" else 0}
    if code[-1] == "0":
        rec["group"] = True
    return rec


def update(timeout: int = 30, progress=None) -> tuple[int, str]:
    """Скачать действующий каталог с сайта РПН и сохранить.

    Если перед этим кнопка не применила устаревший файл из «Форм»
    (from_forms_folder), ошибка называет этот файл и как применить его явно:
    совет «положите выгрузку в «Формы»» тут вёл бы по кругу. Подсказка идёт
    сразу за сутью ошибки — ответ кнопки сервер обрезает до 400 знаков."""
    hint = _held_hint()
    try:
        records = fetch_rpn(timeout=timeout, progress=progress)
    except Exception as e:
        if hint:
            raise RuntimeError(f"Каталог ФККО не обновлён: сайт Росприроднадзора не "
                               f"ответил ({str(e)[:60]}). {hint}")
        raise RuntimeError(
            f"Не удалось скачать каталог ФККО с сайта Росприроднадзора "
            f"({RPN_PAGE}): {str(e)[:160]}. Проверьте интернет или положите "
            f"выгрузку ФККО в папку «Формы» — программа подхватит её сама.")
    if len(records) < 1000:
        if hint:
            raise RuntimeError(f"Каталог ФККО не обновлён: с сайта Росприроднадзора "
                               f"получено всего {len(records)} кодов. {hint}")
        raise RuntimeError(
            f"С сайта Росприроднадзора получено всего {len(records)} кодов — "
            f"похоже, изменилась разметка страницы каталога. Загрузите "
            f"каталог файлом или сообщите разработчику.")
    save(records, source=f"rpn.gov.ru ({CURRENT_EDITION})",
         partial=False, stamp=f"rpn@{date.today().isoformat()}")
    _LAST_SYNC.clear()          # «работаем по каталогу программы от …» больше не так
    return len(records), RPN_PAGE


# ── печатное представление (общее для всех форм) ────────────────────────
# В бланках, ФККО и принятых отчётах код пишется с пробелами по блокам
# («7 33 100 01 72 4»), а класс — римской цифрой. В базе храним 11 цифр
# и int, а в документы выводим через эти две функции — чтобы все формы
# печатали одинаково.
_ROMAN_BY_CLASS = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}


def fmt(code) -> str:
    """11 цифр → «7 33 100 01 72 4»; не код — как есть."""
    d = norm(code)
    if len(d) != 11:
        return str(code or "")
    return f"{d[0]} {d[1:3]} {d[3:6]} {d[6:8]} {d[8:10]} {d[10]}"


def roman(hazard_class) -> str:
    """Класс опасности римской цифрой: 4 → «IV»; неизвестный — пусто."""
    try:
        return _ROMAN_BY_CLASS.get(int(hazard_class or 0), "")
    except (TypeError, ValueError):
        return ""
