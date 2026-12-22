"""Результаты расчёта рассеивания из текстовой части раздела ООС (ЗБ-9).

Автор раздела ООС сводит итог расчёта УПРЗА в таблицу «Максимальные приземные
концентрации вредных веществ в расчётных точках» (доли ПДК) — по ней
программа ПЭК проверяет п. 9.1.2 Требований (источники веществ с
концентрацией не более 0,1 ПДКмр можно не включать в план-график). Раньше
таблицу не читал никто: проверка работала только при ручном вводе
extra.ndv.dispersion_results.

Разбор — по тексту листа, без ИИ, осторожный:
  * таблица = строка «Таблица N.M», в шапке которой (до первой строки с
    кодом вещества) есть и «максимальн… приземн… концентрац…», и «дол… ПДК»,
    и графа «Код»; иначе лист не трогаем;
  * шапка граф (после «Код») должна быть о долях ПДК в расчётных точках и
    ни о чём другом. Таблица НЕ берётся (замечание в notes → журнал приёма),
    если в шапке: «мг/м3» (концентрации или значения ПДК в мг/м³ — доли от
    них по тексту не отделить); графа «ПДК» / «ОБУВ» вне слов «доли ПДК»
    (значение ПДК); класс опасности; вклад, %, координаты, ветер, источник;
    «фон» вне слов «без учёта фона» / «с учётом фона» (фоновая
    концентрация); подписи граф, не похожие на расчётные точки; несколько
    граф значений без подписей (ревью ЗБ-9: любая графа с дробным числом
    считалась расчётной точкой — «с учётом фона», значение ПДК и мг/м³
    уходили в программу как «доли ПДК без учёта фона»);
  * фон: графы «без учёта фона» / «с учётом фона» в шапке сопоставляются со
    значениями строки по порядку (число подписей = числу значений, иначе
    таблица не берётся); графа «с учётом фона» — это c_bg, а не точка.
    Сказано о фоне только в названии таблицы или в строке «…, доли ПДК» —
    относится ко всем графам. Запись получает bg: «без» — значение c без
    учёта фона (так сказано в шапке либо в таблице есть пара «0,35 / 0,79 с
    учётом фона»), «с» — в таблице только концентрации с учётом фона (c
    пусто, значение в c_bg), «» — о фоне не сказано;
  * строка = код вещества (4 цифры) с началом наименования, затем
    наименование (сколько угодно строк) и значения — по одному на графу
    («0,040», «<0,01», «0,03<0,1ПДК», «0,35 /0,79 с учетом фона <1 ПДК»);
    значение с иным хвостом («0,600 (0,12)») не разбирается — строка не
    берётся (замечание);
  * число граф — по большинству строк; строка с иным числом значений не
    берётся и попадает в замечания (notes), как и таблица без строк;
  * «Продолжение таблицы N» на следующем листе — строки той же таблицы с
    теми же графами (таблица N должна быть принята раньше);
  * стадия таблицы — по карте стадий листов ООС (oos_air_tables.page_stages),
    вид ПДК — из шапки («ПДК м.р.» / «ПДК с.с.»; не назван — пусто).

Запись: {code, name, point (номер графы-точки «1», «2» …), kind, c, c_bg,
less (True — «<0,01»: концентрация ниже записанного числа), bg, stage, page,
table, points (подпись граф из шапки), src}. Значения — строками, как в
документе (запятая), ничего не пересчитывается. В базу записи кладёт
intake._oos_dispersion_pass (extra.oos_dispersion); читает
pek_program.dispersion_shares.
"""
from __future__ import annotations

import re
from collections import Counter

_TABLE = re.compile(r"^\s*(?:(Продолжение|Окончание)\s+таблицы|Таблица)\s+"
                    r"(\d{1,2}(?:\.\d{1,2}){0,3})\s*\.?\s*(.*)$", re.I)
_CONT_LINE = re.compile(r"^\s*(?:Продолжение|Окончание)\s+таблицы\s+\d", re.I | re.M)
_TITLE = re.compile(r"максимальн\w*\s+приземн\w*\s+концентрац\w*", re.I)
_SHARE = re.compile(r"дол\w+\s+ПДК", re.I)
_CODE_HEAD = re.compile(r"^\s*Код\b", re.I)
_ROW = re.compile(r"^\s*(\d{4})(?:\s+(\D.*))?\s*$")
# значение графы: число с дробной частью в начале строки, после него — конец
# строки, пробел, «<» или «/» («2,5-диметил…» — наименование, не значение)
_VALUE = re.compile(r"^\s*(<)?\s*(\d{1,3}[.,]\d{1,6})(?=\s|$|<|/)")
_WITH_BG = re.compile(r"/\s*<?\s*(\d{1,3}[.,]\d{1,6})\s*с\s+уч[её]том\s+фона", re.I)
# допустимый хвост значения: « /0,79 с учетом фона», « < 0,1ПДК», «<1 ПДК»
_TAIL_OK = re.compile(
    r"^\s*(?:/\s*<?\s*\d{1,3}[.,]\d{1,6}\s*с\s+уч[её]том\s+фона)?"
    r"\s*(?:[<≤]\s*\d{1,3}(?:[.,]\d{1,6})?\s*ПДК\s*(?:м\.?\s*р\.?|с\.?\s*с\.?)?)?"
    r"\s*\.?\s*$", re.I)
_END = re.compile(r"^\s*(\*|(?:Продолжение\s+таблицы|Окончание\s+таблицы|Таблица)\b|Анализ\b|"
                  r"Согласно\b|В\s+соответствии\b|Выводы\b|Результаты\s+расч)", re.I)
_KIND_MR = re.compile(r"ПДК\s*м\.?\s*р|максимальн\w*\s+разов", re.I)
_KIND_SS = re.compile(r"ПДК\s*с\.?\s*с|среднесуточн|ПДК\s*с\.?\s*г|среднегодов", re.I)

# ── шапка граф ──────────────────────────────────────────────────────────────
_PDK_KIND = r"(?:\s*(?:м\.?\s*р\.?|с\.?\s*с\.?|с\.?\s*г\.?|ср\.?\s*г\.?))?"
# «доли ПДК», «в долях ПДК м.р, ОБУВ», «долях ПДК сс, ПДК сг»
_SHARE_PHRASE = re.compile(
    r"дол\w*\s+(?:ПДК|ОБУВ)" + _PDK_KIND
    + r"(?:\s*(?:,|/|и|или)\s*(?:ПДК|ОБУВ)" + _PDK_KIND + r")*", re.I)
_PDK_WORD = re.compile(r"ПДК|ОБУВ", re.I)
_MG = re.compile(r"мк?г\s*/\s*(?:м|куб)", re.I)
_CLASS = re.compile(r"класс\w*\s+опасн", re.I)
_BG_TOKEN = re.compile(r"(без\s+уч[её]та\s+фон\w*)|((?<![а-яё])с\s+уч[её]том\s+фон\w*)", re.I)
_BG_ANY = re.compile(r"фон", re.I)
_FOREIGN = re.compile(r"вклад|%|координат|ветр|скорост|направлен|источник|высот|критери", re.I)
_NAME_HEAD = re.compile(r"Наименование(?:\s+(?:загрязняющ\w+\s+)?веществ\w*)?", re.I)
_CODE_WORD = re.compile(r"\bКод(?:\s+(?:загрязняющ\w+\s+)?веществ\w*)?", re.I)
# подпись графы-точки: расчётная точка, застройка, граница, зона, территория …
_POINT = re.compile(r"РТ|точк|застройк|жил|границ|СЗЗ|зон[аеыу]|территори|площадк|ЗНОП|"
                    r"участ|объект|пост|дом\b|школ|детск|больниц|поликлиник|СНТ|рекреац", re.I)

_HEAD_WINDOW = 14           # строк шапки после «Таблица N» до первой строки с кодом
_NAME_LINES = 6             # строк наименования у одной строки таблицы
_IDLE = 4                   # строк подряд без кода и значения — таблица кончилась
_MAX_COLS = 6


def _num(text: str) -> str:
    return text.replace(".", ",")


def _kind(head: str) -> str:
    mr, ss = bool(_KIND_MR.search(head)), bool(_KIND_SS.search(head))
    if mr and not ss:
        return "ПДК м.р."
    if ss and not mr:
        return "ПДК с.с."
    return ""


def _columns(head: list[str]) -> dict:
    """Разбор шапки таблицы (строки от «Таблица N» до первой строки с кодом):
    {points — подписи граф-точек, tokens — подписи граф о фоне по порядку
    («без» / «с»), wide — сказанное о фоне на всю таблицу (название, строка
    «…, доли ПДК»), reject — причина, по которой таблицу брать нельзя}."""
    ci = next((k for k, x in enumerate(head) if _CODE_HEAD.match(x)), 0)
    title = " ".join(x for x in head[:ci] if x)
    col = " ".join(x for x in head[ci:] if x)
    ends = [m.end() for rx in (_SHARE_PHRASE, _TITLE, _NAME_HEAD, _CODE_WORD)
            for m in rx.finditer(col)]
    cut = max(ends, default=0)
    captions = col[cut:].strip(" ,.;:")
    tokens = [("без" if m.group(1) else "с", m.start()) for m in _BG_TOKEN.finditer(col)]
    wide = {"без" if m.group(1) else "с" for m in _BG_TOKEN.finditer(title)}
    wide |= {t for t, pos in tokens if pos < cut}
    plain = _BG_TOKEN.sub(" ", captions).strip(" ,.;:()")
    reject = ""
    if _MG.search(title + " " + col):
        reject = ("в шапке названы мг/м3 — доли ПДК от концентраций и значений ПДК по "
                  "тексту не отделить")
    elif _CLASS.search(col):
        reject = "в шапке есть графа класса опасности"
    elif _PDK_WORD.search(_SHARE_PHRASE.sub(" ", col)):
        reject = "в шапке есть графа «ПДК» / «ОБУВ» вне слов «доли ПДК» (значение ПДК)"
    elif _BG_ANY.search(_BG_TOKEN.sub(" ", col)):
        reject = ("в шапке граф есть «фон» вне слов «без учёта фона» / «с учётом фона» "
                  "(фоновая концентрация)")
    elif _FOREIGN.search(col):
        reject = (f"в шапке есть графы не о концентрациях в расчётных точках "
                  f"(«{_FOREIGN.search(col).group(0)}»)")
    elif plain and not _POINT.search(plain):
        reject = f"подписи граф не распознаны как расчётные точки: «{plain[:60]}»"
    return {"points": captions, "plain": plain, "wide": wide, "reject": reject,
            "tokens": [t for t, pos in tokens if pos >= cut]}


def _table_at(lines: list[str], i: int, carry: dict | None = None) -> dict | None:
    """Таблица рассеивания, начинающаяся в строке i («Таблица N» либо
    «Продолжение таблицы N» принятой раньше таблицы из carry), либо None.
    {table, title, kind, points, tokens, wide, reject, cont, rows: [(code,
    name, [значения])], end}."""
    m = _TABLE.match(lines[i])
    if not m:
        return None
    cont = bool(m.group(1))
    head, first = [m.group(3).strip()], None
    for j in range(i + 1, min(len(lines), i + 1 + _HEAD_WINDOW)):
        if _ROW.match(lines[j]) and not _VALUE.match(lines[j]):
            first = j
            break
        if _TABLE.match(lines[j]):
            return None
        head.append(lines[j].strip())
    if first is None:
        return None
    text = " ".join(x for x in head if x)
    if cont:
        base = (carry or {}).get(m.group(2))
        if base is None:                # продолжение не нашей таблицы
            return None
        meta = {k: base[k] for k in ("title", "kind", "points", "plain", "tokens",
                                     "wide", "reject")}
    else:
        if not (_TITLE.search(text) and _SHARE.search(text)
                and any(_CODE_HEAD.match(x) for x in head)):
            return None
        meta = dict(_columns(head), title=text, kind=_kind(text))
    rows, j, idle = [], first, 0
    while j < len(lines):
        ln = lines[j]
        r = _ROW.match(ln)
        if not r or _VALUE.match(ln):
            if _END.match(ln) or idle >= _IDLE:
                break
            idle += 1 if ln.strip() else 0
            j += 1
            continue
        idle = 0
        code, name, vals = r.group(1), [(r.group(2) or "").strip()], []
        j += 1
        while j < len(lines):
            ln = lines[j]
            if _ROW.match(ln) and not _VALUE.match(ln) or _END.match(ln):
                break
            if _VALUE.match(ln):
                vals.append(ln.strip())
            elif vals or len(name) > _NAME_LINES:
                break                       # текст после значений — строка кончилась
            elif ln.strip():
                name.append(ln.strip())
            j += 1
        rows.append((code, " ".join(x for x in name if x), vals))
    return dict(meta, table=m.group(2), cont=cont, rows=rows, end=j)


def _colmap(t: dict, cols: int) -> tuple[list[str], str]:
    """Что стоит в каждой из cols граф значений: «без» / «с» (учёт фона назван
    в шапке) / «» (не назван); вторым — причина отказа от таблицы."""
    tokens, wide = t["tokens"], t["wide"]
    if tokens:
        if len(tokens) != cols:
            return [], (f"граф «без учёта фона» / «с учётом фона» в шапке {len(tokens)}, "
                        f"значений в строке {cols} — графы не сопоставлены")
        return list(tokens), ""
    if cols > 1 and not t["plain"]:
        return [], f"значений в строке {cols}, а подписей граф в шапке нет"
    if wide == {"без", "с"}:
        return [], ("в шапке названы и «без учёта фона», и «с учётом фона», а графы не "
                    "подписаны")
    return [next(iter(wide)) if wide else ""] * cols, ""


def parse_page(text: str, carry: dict | None = None) -> tuple[list[dict], list[str]]:
    """Записи таблиц рассеивания одного листа и замечания разбора. carry —
    принятые таблицы документа {номер: шапка} (пополняется): по нему
    разбирается «Продолжение таблицы N» на следующих листах."""
    lines = str(text or "").splitlines()
    carry = carry if carry is not None else {}
    out: list[dict] = []
    notes: list[str] = []
    i = 0
    while i < len(lines):
        t = _table_at(lines, i, carry)
        if t is None:
            i += 1
            continue
        i = max(t["end"], i + 1)
        label = f"таблица {t['table']}" + (" (продолжение)" if t["cont"] else "")
        if t["reject"]:
            notes.append(f"{label}: {t['reject']} — таблица не взята")
            continue
        counts = Counter(len(v) for _, _, v in t["rows"] if v)
        if not counts:
            notes.append(f"{label}: строки с концентрациями не разобраны")
            continue
        cols = counts.most_common(1)[0][0]
        if cols > _MAX_COLS:
            notes.append(f"{label}: {cols} значений в строке — не разобрана")
            continue
        if t["cont"] and cols != carry[t["table"]].get("cols"):
            notes.append(f"{label}: значений в строке {cols}, у начала таблицы "
                         f"{carry[t['table']].get('cols')} — не взята")
            continue
        colmap, why = _colmap(t, cols)
        if why:
            notes.append(f"{label}: {why} — таблица не взята")
            continue
        recs: list[dict] = []
        pair = False                       # в таблице есть пара «без фона / с фоном»
        for code, name, vals in t["rows"]:
            if len(vals) != cols:
                notes.append(f"{label}: у вещества {code} {len(vals)} значений "
                             f"при {cols} графах — строка не взята")
                continue
            bad = next((raw for raw in vals
                        if not _TAIL_OK.match(raw[_VALUE.match(raw).end():])), None)
            if bad is not None:
                notes.append(f"{label}: у вещества {code} значение «{bad}» не разобрано — "
                             "строка не взята")
                continue
            point, prev = 0, None
            for col, raw in zip(colmap, vals):
                v = _VALUE.match(raw)
                val, less = _num(v.group(2)), bool(v.group(1))
                if col == "с" and prev is not None and prev["bg"] == "без" and not prev["c_bg"]:
                    prev["c_bg"] = val     # графа «с учётом фона» той же точки
                    pair, prev = True, None
                    continue
                point += 1
                bg = _WITH_BG.search(raw)
                rec = {"code": code, "name": name, "point": str(point), "kind": t["kind"],
                       "c": "" if col == "с" else val,
                       "c_bg": val if col == "с" else (_num(bg.group(1)) if bg else ""),
                       "less": less, "bg": col, "table": t["table"],
                       "points": t["points"], "src_text": raw}
                pair = pair or (col != "с" and bool(bg))
                recs.append(rec)
                prev = rec
        if pair:                           # пара в таблице: одиночные значения — без фона
            for r in recs:
                if r["bg"] == "":
                    r["bg"] = "без"
        out += recs
        if not t["cont"]:
            carry[t["table"]] = {k: t[k] for k in ("title", "kind", "points", "plain",
                                                   "tokens", "wide", "reject")}
            carry[t["table"]]["cols"] = cols
    return out, notes


# ── ПЛ-211 (волна ЗП-1, B13; Х-77 п. 2): ещё две формы таблиц результатов ──
# 1) «Выгрузка» УПРЗА (объект Б, табл. 42 «Результаты расчета приземных
#    и среднесуточных концентраций … в период строительства»): код,
#    наименование, класс, используемый критерий («ПДК м/р», «ПДК с/с»),
#    значение критерия, затем по сезонам («ЛЕТО», «ЗИМА») — максимальная
#    расчётная концентрация в долях ПДК, номер расчётной точки, опасное
#    направление и скорость ветра. Вид ПДК — из графы критерия строки.
# 2) Матрица по расчётным точкам (объект В, табл. 3.1.2.5 «Значение
#    концентраций загрязняющих веществ в расчетных точках»: «Код |
#    Наименование вещества | РТ1 … РТ7»), продолжение — на следующем листе
#    без строки «Продолжение таблицы». Единица в шапке не названа: таблица
#    берётся, только когда доли ПДК подтверждает сам документ — в шапке «доли
#    ПДК» либо в выводе под таблицей диапазон «0,3-0,86 ПДК», верхняя граница
#    которого — максимум строки таблицы; «(с учетом фона) по диоксид азоту» в
#    том же выводе — значения этой строки с фоном (bg «с»: c пусто, значение
#    в c_bg). Иначе — замечание, таблица не берётся.
# Значения — строками, как в документе; ничего не пересчитывается.
_EXPORT_HINT = re.compile(r"номер\w*\s+расч[её]тн\w*\s+точ", re.I)
_SEASON = re.compile(r"^\s*(лето|зима|т[её]пл\w+\s+период|холодн\w+\s+период)\s*$", re.I)
_CRIT = re.compile(r"^\s*(?:ПДК\s*[мс]\s*[/.]?\s*[рсг]\.?|ОБУВ)\s*$", re.I)
_DEC = re.compile(r"^\s*(<)?\s*(\d{1,5}(?:[.,]\d{1,14})?)\s*$")
_DASH_CELL = re.compile(r"^\s*[-–—]\s*$")
_CODE_ONLY = re.compile(r"^\s*(\d{4})\s*$")
_SUM_GROUPS = re.compile(r"^\s*групп\w*\s+суммац", re.I)
_RT_CAP = re.compile(r"^\s*РТ\s*-?\s*(\d{1,2})\s*$", re.I)
_RANGE_PDK = re.compile(r"(\d{1,3}[.,]\d{1,6})\s*[-–—]\s*(\d{1,3}[.,]\d{1,6})\s*ПДК", re.I)
_RANGE_BG = re.compile(r"(\d{1,3}[.,]\d{1,6})\s*[-–—]\s*(\d{1,3}[.,]\d{1,6})\s*ПДК\s*\(\s*с\s+уч[её]том\s+фона\s*\)"
                       r"\s*по\s+(?P<n>[а-яёa-z][а-яёa-z\s-]{2,40}?)(?=\s+и\s+\d|\s*[,;.)]|\s*$)", re.I)
_STAMP_LINE = 32            # строка штампа/колонтитула в начале листа-продолжения — не длиннее


def _kind_of(criterion: str) -> str:
    low = re.sub(r"[\s./]", "", str(criterion or "").lower())
    if low.startswith("пдкмр"):
        return "ПДК м.р."
    if low.startswith("пдксс"):
        return "ПДК с.с."
    if low.startswith("пдксг"):
        return "ПДК с.г."
    return "ОБУВ" if low.startswith("обув") else ""


def _fnum(s: str) -> float | None:
    m = _DEC.match(str(s or ""))
    return float(m.group(2).replace(",", ".")) if m else None


def _title_stage(title: str) -> str:
    low = str(title or "").lower().replace("ё", "е")
    if re.search(r"(?<![а-я])строител|(?<![а-я])демонтаж", low):
        return "" if "эксплуатац" in low else "строительство"
    return "эксплуатация" if "эксплуатац" in low else ""


def _export_table(lines: list[str], i: int) -> dict | None:
    """Таблица-выгрузка (форма 1 выше) со строки i либо None."""
    m = _TABLE.match(lines[i])
    if not m or m.group(1):
        return None
    head, first = [m.group(3).strip()], None
    for j in range(i + 1, min(len(lines), i + 50)):
        if _CODE_ONLY.match(lines[j]):
            first = j
            break
        if _TABLE.match(lines[j]):
            return None
        head.append(lines[j].strip())
    if first is None:
        return None
    text = " ".join(x for x in head if x)
    if not (re.search(r"концентрац", head[0], re.I) and _SHARE.search(text) and _EXPORT_HINT.search(text)):
        return None
    seasons = [x.strip().lower() for x in head[1:] if _SEASON.match(x)] or [""]
    per = 2 + bool(re.search(r"направлени\w*\s+ветра", text, re.I)) \
        + bool(re.search(r"скорост\w*\s+ветра", text, re.I))
    rows: list[tuple[str, str, list[str]]] = []
    j, idle = first, 0
    while j < len(lines):
        ln = lines[j].strip()
        cm = _CODE_ONLY.match(ln)
        if not cm:
            if not ln or _SUM_GROUPS.match(ln):
                j += 1
                continue
            if _END.match(ln) or len(ln) > 60 or idle >= _IDLE:
                break
            idle += 1
            j += 1
            continue
        idle = 0
        name: list[str] = []
        toks: list[str] = []
        j += 1
        while j < len(lines):
            t = lines[j].strip()
            if _CODE_ONLY.match(t) or _SUM_GROUPS.match(t) or _END.match(t):
                break
            if not t:
                j += 1
                continue
            cell = _DEC.match(t) or _CRIT.match(t) or _DASH_CELL.match(t)
            if not toks and not cell:
                if len(name) >= _NAME_LINES:
                    break
                name.append(t)
            elif cell:
                toks.append(t)
            else:
                break
            j += 1
        rows.append((cm.group(1), " ".join(name), toks))
    # фон — как назван в названии и шапке таблицы («… без учета фона …» —
    # Крж табл. 25, 41, 43; «… с учетом фона …» — табл. 27); не назван — «»
    bgs = {"без" if b.group(1) else "с" for b in _BG_TOKEN.finditer(text)}
    return {"table": m.group(2), "title": head[0], "seasons": seasons, "per": per, "rows": rows,
            "end": j, "stage": _title_stage(head[0]), "bg": next(iter(bgs)) if len(bgs) == 1 else ""}


def _export_records(t: dict, label: str, notes: list[str]) -> list[dict]:
    out: list[dict] = []
    need = len(t["seasons"]) * t["per"]
    for code, name, toks in t["rows"]:
        pre, vals = toks[:-need] if need else toks, toks[-need:] if need else []
        crit = next((x.strip() for x in pre if _CRIT.match(x)), "")
        ok = len(toks) > need and 1 <= len(pre) <= 3 and _fnum(pre[-1]) is not None \
            and not _CRIT.match(pre[-1])
        groups = [vals[s * t["per"]:(s + 1) * t["per"]] for s in range(len(t["seasons"]))]
        ok = ok and all(_DEC.match(g[0]) and re.search(r"[.,]", g[0]) and re.fullmatch(r"\d{1,4}", g[1].strip())
                        for g in groups)
        if not ok:
            notes.append(f"{label}: у вещества {code} графы не разобраны ({len(toks)} значений при "
                         f"{need} графах результатов) — строка не взята")
            continue
        for season, g in zip(t["seasons"], groups):
            v = _DEC.match(g[0])
            wind = [x.strip() for x in g[2:]]
            quote = (f"{code} {name}: {crit + ' ' if crit else ''}{pre[-1].strip()}; "
                     + (f"{season}: " if season else "") + f"{g[0].strip()} (точка {g[1].strip()}"
                     + (f", ветер {wind[0]}°" if wind and not _DASH_CELL.match(wind[0]) else "")
                     + (f", {wind[1]} м/с" if len(wind) > 1 and not _DASH_CELL.match(wind[1]) else "") + ")")
            val, bg = _num(v.group(2)), t.get("bg") or ""
            rec = {"code": code, "name": name, "point": g[1].strip(), "kind": _kind_of(crit),
                   "c": "" if bg == "с" else val, "c_bg": val if bg == "с" else "",
                   "less": bool(v.group(1)), "bg": bg,
                   "table": t["table"], "points": "номер расчётной точки" + (f" ({season})" if season else ""),
                   "src_text": quote[:200], "criterion": crit, "criterion_value": pre[-1].strip(),
                   "season": season}
            if wind:
                rec["wind_dir"] = "" if _DASH_CELL.match(wind[0]) else wind[0]
            if len(wind) > 1:
                rec["wind_speed"] = "" if _DASH_CELL.match(wind[1]) else wind[1]
            out.append(rec)
    return out


def _rt_head(lines: list[str], i: int) -> dict | None:
    """Шапка матрицы по расчётным точкам (форма 2 выше) со строки i."""
    m = _TABLE.match(lines[i])
    if not m or m.group(1) or not re.search(r"концентрац", m.group(3), re.I):
        return None
    head, first = [m.group(3).strip()], None
    for j in range(i + 1, min(len(lines), i + 1 + _HEAD_WINDOW + 6)):
        if _ROW.match(lines[j]) and not _VALUE.match(lines[j]):
            first = j
            break
        if _TABLE.match(lines[j]):
            return None
        head.append(lines[j].strip())
    if first is None:
        return None
    caps = [x for x in head[1:] if _RT_CAP.match(x)]
    other = [x for x in head[1:] if x and not _RT_CAP.match(x)]
    if len(caps) < 2 or _MG.search(" ".join(head)) \
            or any(not (_CODE_HEAD.match(x) or _NAME_HEAD.fullmatch(x)) for x in other):
        return None
    return {"table": m.group(2), "title": head[0], "caps": caps, "first": first,
            "share": bool(_SHARE.search(" ".join(head)))}


def _rt_rows(lines: list[str], j: int, cols: int) -> tuple[list[tuple[str, str, list[str]]], int, bool]:
    """Строки матрицы с j: [(код, наименование, значения)], конец, дошли ли
    до конца листа (таблица может продолжаться)."""
    rows: list[tuple[str, str, list[str]]] = []
    idle = 0
    while j < len(lines):
        ln = lines[j]
        r = _ROW.match(ln)
        if not r or _VALUE.match(ln):
            if _END.match(ln) or idle >= _IDLE or len(ln.strip()) > 60:
                return rows, j, False
            idle += 1 if ln.strip() else 0
            j += 1
            continue
        idle = 0
        code, name, vals = r.group(1), [(r.group(2) or "").strip()], []
        j += 1
        while j < len(lines):
            ln = lines[j]
            if (_ROW.match(ln) and not _VALUE.match(ln)) or _END.match(ln):
                break
            if _VALUE.match(ln):
                vals.append(ln.strip())
            elif vals or len(name) > _NAME_LINES * 2:
                break
            elif ln.strip():
                name.append(ln.strip())
            j += 1
        rows.append((code, " ".join(x for x in name if x), vals))
    return rows, j, True


def _skip_stamp(lines: list[str]) -> int:
    """Начало листа-продолжения: штамп и колонтитул (короткие строки) до
    первой строки таблицы; длинная строка текста — продолжения нет (-1)."""
    for k, ln in enumerate(lines[:40]):
        if _ROW.match(ln) and not _VALUE.match(ln):
            return k
        if len(ln.strip()) > _STAMP_LINE:
            return -1
    return -1


def _row_stems(text: str) -> set[str]:
    return {w[:4] for w in re.findall(r"[а-яёa-z]{3,}", str(text or "").lower().replace("ё", "е"))}


def _rt_tables(pages: list[str], notes: list[str]) -> list[dict]:
    """Матрицы по расчётным точкам документа (форма 2) → записи с листом."""
    out: list[dict] = []
    for pno, page in enumerate(pages, start=1):
        lines = str(page or "").splitlines()
        for i in range(len(lines)):
            h = _rt_head(lines, i)
            if h is None:
                continue
            cols = len(h["caps"])
            label = f"лист {pno}: таблица {h['table']}"
            rows, end, open_ = _rt_rows(lines, h["first"], cols)
            got = [(pno, r) for r in rows]
            after = "\n".join(lines[end:])
            if open_ and pno < len(pages):
                nxt = str(pages[pno] or "").splitlines()
                k = _skip_stamp(nxt)
                if k >= 0:
                    more, end2, _ = _rt_rows(nxt, k, cols)
                    got += [(pno + 1, r) for r in more]
                    after = "\n".join(nxt[end2:])
                else:
                    after = "\n".join(nxt)
            after = re.sub(r"\s+", " ", after)[:1500]
            maxes = {}
            for _, (code, _name, vals) in got:
                nums = [_fnum(v.lstrip("<").strip()) for v in vals if _VALUE.match(v)]
                nums = [x for x in nums if x is not None]
                if nums:
                    maxes[code] = max(nums)
            ranges = [(_fnum(a), _fnum(b)) for a, b in _RANGE_PDK.findall(after)]
            confirmed = h["share"] or any(b is not None and any(abs(b - v) < 1e-9 for v in maxes.values())
                                          for _, b in ranges)
            if not confirmed:
                notes.append(f"{label}: единица значений в шапке не названа и выводом под таблицей не "
                             "подтверждена (доли ПДК?) — таблица не взята")
                continue
            with_bg: set[str] = set()
            for bm in _RANGE_BG.finditer(after):
                b = _fnum(bm.group(2))
                stems = _row_stems(bm.group("n"))
                hit = [code for _, (code, name, _v) in got
                       if stems and stems <= _row_stems(name) and maxes.get(code) is not None
                       and b is not None and abs(maxes[code] - b) < 1e-9]
                if len(hit) == 1:
                    with_bg.add(hit[0])
            caps = ", ".join(h["caps"])
            stage = _title_stage(h["title"])
            for p, (code, name, vals) in got:
                if len(vals) != cols:
                    notes.append(f"{label}: у вещества {code} {len(vals)} значений при {cols} графах — "
                                 "строка не взята")
                    continue
                bad = next((v for v in vals if not _TAIL_OK.match(v[_VALUE.match(v).end():])), None)
                if bad is not None:
                    notes.append(f"{label}: у вещества {code} значение «{bad}» не разобрано — строка не взята")
                    continue
                for k, raw in enumerate(vals):
                    v = _VALUE.match(raw)
                    val = _num(v.group(2))
                    bg = "с" if code in with_bg else ""
                    out.append({"code": code, "name": name, "point": str(k + 1), "kind": "",
                                "c": "" if bg else val, "c_bg": val if bg else "", "less": bool(v.group(1)),
                                "bg": bg, "table": h["table"], "points": caps,
                                "src_text": f"{code} {name[:60]}: {h['caps'][k]} {raw}", "page": p,
                                "title_stage": stage})
            break                               # одна матрица на лист
    return out


def parse_pages(pages: list[str], notes: list[str] | None = None) -> list[dict]:
    """Записи таблиц рассеивания документа: к записям листа добавляются лист
    (page, с 1) и стадия раздела (stage; пусто — раздел листа не определён).
    ПЛ-211: ещё таблицы-выгрузки с критерием, точкой и ветром (Крж табл. 42)
    и матрицы по расчётным точкам «РТ1 … РТn» (Варш табл. 3.1.2.5); стадия,
    названная в заголовке самой таблицы («… в период строительства»),
    главнее карты стадий листов."""
    has_title = any(_TITLE.search(p or "") for p in pages)
    has_more = any(re.search(r"концентрац", p or "", re.I)
                   and (_EXPORT_HINT.search(p or "") or re.search(r"(?m)^\s*РТ\s*-?\s*\d", p or ""))
                   for p in pages)
    if not has_title and not has_more:
        return []
    try:
        from ecodoc.parsers.oos_air_tables import page_stages
        infos = page_stages([str(p or "") for p in pages])
    except Exception:                      # карта стадий — помощь, не условие
        infos = []

    def stage_of(pno: int) -> str:
        stages = infos[pno - 1]["stages"] if pno <= len(infos) else set()
        return next(iter(stages)) if len(stages) == 1 else ""
    out: list[dict] = []
    carry: dict = {}
    for pno, page in enumerate(pages, start=1):
        if has_title and page and (_TITLE.search(page) or (carry and _CONT_LINE.search(page))):
            recs, page_notes = parse_page(page, carry)
            for r in recs:
                out.append(dict(r, page=pno, stage=stage_of(pno)))
            if notes is not None:
                notes += [f"лист {pno}: {n}" for n in page_notes]
        if has_more and page and _EXPORT_HINT.search(page):
            lines = page.splitlines()
            i = 0
            while i < len(lines):
                t = _export_table(lines, i)
                if t is None:
                    i += 1
                    continue
                page_notes: list[str] = []
                for r in _export_records(t, f"таблица {t['table']}", page_notes):
                    out.append(dict(r, page=pno, stage=t["stage"] or stage_of(pno)))
                if notes is not None:
                    notes += [f"лист {pno}: {n}" for n in page_notes]
                i = max(t["end"], i + 1)
    if has_more:
        more_notes: list[str] = []
        for r in _rt_tables([str(p or "") for p in pages], more_notes):
            st = r.pop("title_stage") or stage_of(r["page"])
            out.append(dict(r, stage=st))
        if notes is not None:
            notes += more_notes
    return out


def extract(doc, notes: list[str] | None = None) -> list[dict]:
    """Записи таблиц рассеивания документа (ExtractedDoc: pages/text/path)."""
    if doc is None:
        return []
    text = getattr(doc, "text", "") or ""
    pages = list(getattr(doc, "pages", None) or []) or [text]
    recs = parse_pages(pages, notes)
    name = getattr(getattr(doc, "path", None), "name", "") or ""
    return [dict(r, src=name) for r in recs]


def tables(recs: list[dict]) -> list[dict]:
    """Сводка по таблицам для журнала приёма: [{table, page, stage, kind, bg,
    count (веществ)}]. Вид ПДК у строк разный (выгрузка: «ПДК м/р» и «ПДК
    с/с» по графе критерия) — перечисляются через «/»; фон у строк разный
    (матрица РТ: часть веществ с фоном) — bg «»."""
    out: dict[tuple, dict] = {}
    for r in recs:
        t = out.setdefault((r.get("page"), r.get("table")),
                           {"table": r.get("table"), "page": r.get("page"),
                            "stage": r.get("stage") or "", "kinds": [], "bgs": set(), "codes": set()})
        t["codes"].add(r["code"])
        if (r.get("kind") or "") not in t["kinds"]:
            t["kinds"].append(r.get("kind") or "")
        t["bgs"].add(r.get("bg") or "")
    res = []
    for t in out.values():
        kinds, bgs = t.pop("kinds"), t.pop("bgs")
        kind = kinds[0] if len(kinds) == 1 else "/".join(k for k in kinds if k)
        res.append(dict(t, kind=kind, bg=next(iter(bgs)) if len(bgs) == 1 else "", count=len(t["codes"])))
    return res


__all__ = ["extract", "parse_pages", "parse_page", "tables"]
