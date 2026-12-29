"""Сверка бланков-образцов с действующими НПА.

Требование ТЗ: найденную форму «проверить на соответствие нормам в интернете».
Машина не может юридически подтвердить соответствие, но может честно сделать
три проверки и назвать их своими именами:

  1. Структурная: в бланке есть обязательные признаки формы из НПА
     (заголовок формы, ключевые графы). Нет признаков — это не тот бланк.
  2. По датам: бланк старше действующей редакции НПА — предупреждаем,
     что форму могли поменять после того, как бланк был сохранён.
  3. По интернету (online=True): страницы-источники из watch/sources.json
     скачиваются и сравниваются со снимком — изменение страницы = сигнал
     «форму могли обновить, проверьте».

Итог каждой проверки — вердикт с формулировкой, а решение «пользоваться ли
бланком» остаётся за пользователем.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path




NORMS: dict[str, dict] = {



    "waste-movement": {
        "npa": "приказ Минприроды России от 08.12.2020 № 1028 в ред. от "
               "13.12.2023 № 825; с 01.09.2026 — приказ от 16.04.2026 № 227 "
               "(учёт отходов)",
        "effective": 2024,
        "switch_date": "2026-09-01",
        "marks": ["учет", "отход"],
    },
    "declaration-nvos": {
        "npa": "приказ Минприроды России от 10.12.2020 № 1043 в ред. от "
               "29.04.2025 № 241 (за 2025 г.); с 01.09.2026 — приказ от "
               "01.04.2026 № 182 — декларация о плате за НВОС",
        "effective": 2025,
        "switch_date": "2026-09-01",
        "marks": ["деклараци", "плат"],
    },
    "pek": {
        "npa": "приказ Минприроды России от 15.03.2024 № 173 в ред. от "
               "12.05.2025 № 262 — отчёт об организации и о результатах ПЭК",
        "effective": 2025,
        "marks": ["производственн", "контрол"],
    },
    "2tp-waste": {
        "npa": "приказ Росстата от 06.11.2025 № 614 — форма № 2-ТП (отходы), "
               "с отчёта за 2025 г.",
        "effective": 2026,
        "marks": ["2-тп", "отход"],
    },
    "2tp-air": {
        "npa": "приказ Росстата от 08.11.2018 № 661 — форма № 2-ТП (воздух), "
               "ОКУД 0609012",
        "effective": 2019,
        "marks": ["2-тп", "воздух"],
    },
    "2tp-water": {
        "npa": "приказ Росстата от 02.10.2024 № 445 в ред. от 06.08.2026 "
               "№ 473 — форма № 2-ТП (водхоз), ОКУД 0609060",
        "effective": 2025,
        "marks": ["2-тп", "водхоз"],
    },











    "4-oos": {
        "npa": "приказ Росстата от 13.07.2026 № 382 (прил. № 2; с 01.01.2027, "
               "отчёт за 2026 г. и далее); за 2025 г. — приказ от 22.07.2025 "
               "№ 346 (ред. от 02.02.2026; с изм. № 566 от 10.10.2025 и № 734 "
               "от 19.12.2025) — форма № 4-ОС, ОКУД 0609030",
        "effective": 2025,
        "switch_date": "2027-01-01",
        "marks": ["4-ос", "охран"],
    },
    "cadastre-spb": {
        "npa": "распоряжение Комитета по природопользованию СПб от 26.04.2023 "
               "№ 87-р в ред. от 14.02.2025 № 28-р — региональный кадастр "
               "отходов (срок 31 марта)",
        "effective": 2025,
        "marks": ["кадастр"],
    },
    "waste-passport": {
        "npa": "приказ Минприроды России от 15.05.2026 № 286 (с 01.09.2026; "
               "до неё — приказ от 08.12.2020 № 1026) — паспорт отходов "
               "I–IV классов",
        "effective": 2026,
        "switch_date": "2026-09-01",
        "marks": ["паспорт", "отход"],
    },

















    "nmu": {
        "npa": "приказы Минприроды России от 28.11.2025 № 662 (требования к "
               "плану мероприятий, в т. ч. его форма) и от 26.11.2025 № 651 "
               "(требования к мероприятиям), с 01.03.2026; № 811 утратил силу",
        "effective": 2025,
        "switch_date": "2026-03-01",
        "marks": ["нму", "мероприят"],
    },
    "pek-program": {
        "npa": "приказ Минприроды России от 18.02.2022 № 109 в ред. от "
               "12.05.2025 — программа ПЭК",
        "effective": 2025,
        "marks": ["программа", "контрол"],
    },












    "pnoolr": {
        "npa": "приказ Минприроды России от 16.04.2026 № 228 (с 01.09.2026; "
               "до неё — приказ от 07.12.2020 № 1021) — методические указания "
               "по разработке нормативов образования отходов и лимитов на их "
               "размещение",
        "title": "Методические указания по разработке нормативов образования "
                 "отходов и лимитов на их размещение",
        "reg": "зарегистрирован Минюстом России 02.06.2026 № 86834",
        "effective": 2026,
        "switch_date": "2026-09-01",
        "valid_until": "2032-09-01",
        "repealed": ["приказ Минприроды России от 07.12.2020 № 1021 "
                     "(зарег. 25.12.2020 № 61835)",
                     "приказ Минприроды России от 30.10.2024 № 634 "
                     "(зарег. 29.11.2024 № 80419)"],
        "old_title": "Методические указания по разработке проектов нормативов "
                     "образования отходов и лимитов на их размещение",
        "marks": ["норматив", "отход"],
    },














    "pnoolr-ker": {
        "npa": "приказ Минприроды России от 08.04.2026 № 194 (с 01.09.2026; "
               "до неё — приказ от 08.12.2020 № 1029) — порядок разработки и "
               "установления в составе комплексного экологического разрешения "
               "нормативов образования отходов производства и потребления и "
               "лимитов на их размещение",
        "title": "Порядок разработки и установления в составе комплексного "
                 "экологического разрешения нормативов образования отходов "
                 "производства и потребления и лимитов на их размещение",
        "reg": "зарегистрирован Минюстом России 29.05.2026 № 86719",
        "effective": 2026,
        "switch_date": "2026-09-01",
        "valid_until": "2032-09-01",
        "repealed": ["приказ Минприроды России от 08.12.2020 № 1029 "
                     "(зарег. 25.12.2020 № 61834)",
                     "приказ Минприроды России от 18.08.2022 № 540 "
                     "(зарег. 10.11.2022 № 70910)"],
        "marks": [],
    },




















    "pnoolr-634": {
        "npa": "приказ Минприроды России от 30.10.2024 № 634 (зарег. "
               "29.11.2024 № 80419)",
        "effective_from": "2024-12-13",
        "repealed_by": "№ 228 с 01.09.2026",
    },











    "nvos-application": {
        "npa": "приказ Минприроды России от 20.11.2025 № 633 (с 01.03.2026; до "
               "неё — приказ от 12.08.2022 № 532; зарег. Минюстом России "
               "18.12.2025 № 84655; срок действия — до 01.03.2028) — форма "
               "заявки о постановке объектов НВОС на государственный учёт",
        "effective": 2025,
        "switch_date": "2026-03-01",
        "marks": ["заявк", "учет"],
    },
    "waste-inventory": {
        "npa": "инвентаризация отходов — по объектовому перечню "
               "(единой федеральной формы нет)",
        "effective": 0,
        "marks": ["отход"],
    },
    "air-inventory": {
        "npa": "приказ Минприроды России от 19.11.2021 № 871 "
               "(инвентаризация выбросов)",
        "effective": 2022,
        "marks": ["инвентаризац", "выброс"],
    },








    "ww-declaration": {
        "npa": "постановление Правительства РФ от 29.07.2013 № 644 (ред. от "
               "28.11.2023) — Правила холодного водоснабжения и водоотведения, "
               "приложение № 1(1) (введено постановлением Правительства РФ от "
               "22.05.2020 № 728) — форма декларации о составе и свойствах "
               "сточных вод",
        "effective": 2020,
        "marks": ["состав", "свойств", "сточных вод"],
    },
}


@dataclass
class Verdict:
    code: str
    title: str
    file: str = ""
    npa: str = ""
    ok: bool = True
    level: str = "ok"
    notes: list = field(default_factory=list)


def _blank_text(path: Path, limit: int = 20000) -> str:
    """Текст бланка для структурной проверки (по возможности, без ИИ)."""
    suffix = path.suffix.lower()
    try:
        if suffix in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            parts = []
            for ws in wb.worksheets:
                for row in ws.iter_rows(values_only=True):
                    parts += [str(v) for v in row if v is not None]
                    if sum(len(p) for p in parts) > limit:
                        break
            wb.close()
            return " ".join(parts)[:limit]
        if suffix == ".xls":
            import xlrd
            book = xlrd.open_workbook(str(path))
            parts = []
            for sh in book.sheets():
                for r in range(sh.nrows):
                    parts += [str(sh.cell_value(r, c)) for c in range(sh.ncols)
                              if sh.cell_value(r, c)]
                    if sum(len(p) for p in parts) > limit:
                        break
            return " ".join(parts)[:limit]
        if suffix == ".docx":
            from docx import Document
            doc = Document(str(path))
            parts = [p.text for p in doc.paragraphs]
            for t in doc.tables:
                for row in t.rows:
                    parts += [c.text for c in row.cells]
            return " ".join(parts)[:limit]
        if suffix in (".html", ".htm"):


            raw = path.read_bytes()
            for enc in ("utf-8", "cp1251"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                text = raw.decode("utf-8", "replace")
            text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
            text = re.sub(r"(?s)<[^>]+>", " ", text)
            return re.sub(r"\s+", " ", text).strip()[:limit]
        from ecodoc.parsers.text_extract import extract
        return (extract(path, ocr=False).text or "")[:limit]
    except Exception:
        return ""


def _today() -> date:
    """Сегодняшняя дата (тесты подменяют её, чтобы закрепить время глагола
    в заметке о смене формы)."""
    return date.today()


def _new_act_numbers(code: str) -> list[str]:
    """Номера актов, которые действуют после даты смены формы
    (NORMS[code]['switch_date']), по строке NORMS[code]['npa']:
    «…; с 01.09.2026 — приказ от 01.04.2026 № 182 …» → [«182»];
    «приказ … от 16.04.2026 № 228 (с 01.09.2026; до неё — …)» → [«228»];
    «приказ … от 13.07.2026 № 382 (прил. № 2; с 01.01.2027, …)» → [«382»];
    «приказы … № 662 (…) и … № 651 (…), с 01.03.2026; …» → [«662», «651»]
    (все номера той части строки, что кончается датой смены).
    Не разобрать — [] (тогда исключения для бланка нового акта нет)."""
    norm = NORMS.get(code) or {}
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", str(norm.get("switch_date") or ""))
    if not m:
        return []
    day = re.escape(f"{m.group(3)}.{m.group(2)}.{m.group(1)}")
    npa = re.sub(r"\s+", " ", str(norm.get("npa") or ""))
    for rx in (rf"с\s+{day}\s+[—–-]\s+(?:приказ|постановление|распоряжение)[^;()]*?№\s*(\d+)",
               rf"№\s*(\d+)\s*\((?:[^()]*?;\s*)?с\s+{day}(?!\d)"):
        mm = re.search(rx, npa)
        if mm:
            return [mm.group(1)]
    mm = re.search(rf"(?:^|;)([^;]*?),\s*с\s+{day}(?!\d)", npa)
    if mm:
        return re.findall(r"№\s*(\d+)", re.sub(r"\([^()]*\)", " ", mm.group(1)))
    return []


def _new_acts(code: str) -> list[tuple[str, str]]:
    """Акты, действующие после смены формы: [(номер, дата подписания
    «ДД.ММ.ГГГГ» или "")] — номер из `_new_act_numbers`, дата — «от
    ДД.ММ.ГГГГ» перед «№ номер» в строке NORMS[code]['npa']."""
    npa = re.sub(r"\s+", " ", str((NORMS.get(code) or {}).get("npa") or ""))
    out = []
    for num in _new_act_numbers(code):
        m = re.search(rf"от\s+(\d{{2}}\.\d{{2}}\.\d{{4}})\s+№\s*{re.escape(num)}(?!\d)", npa)
        out.append((num, m.group(1) if m else ""))
    return out


_MONTHS_GEN = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля",
               "августа", "сентября", "октября", "ноября", "декабря")


def _old_act_numbers(code: str) -> list[str]:
    """Номера прежних актов формы — все «№ N» строки NORMS[code]['npa'] и
    списка NORMS[code]['repealed'], кроме актов после смены
    (`_new_act_numbers`), номера приложения («прил. № 2»), номера самой формы
    («форма № 4-ОС») и регистрационного номера Минюста («зарег. … 18.12.2025
    № 84655»). Нет смены формы — []."""
    norm = NORMS.get(code) or {}
    new = set(_new_act_numbers(code))
    if not new:
        return []
    out: list[str] = []
    for s in [str(norm.get("npa") or "")] + [str(x) for x in norm.get("repealed") or []]:
        s = re.sub(r"\s+", " ", s)
        for m in re.finditer(r"№\s*(\d+)", s):
            pre = s[max(0, m.start() - 60):m.start()]
            if re.search(r"(?:прил\.?|приложени\w*|форм\w*)\s*$", pre, re.I) or re.search(
                    r"зарег[^;()№]*$", pre, re.I):
                continue
            if m.group(1) not in new and m.group(1) not in out:
                out.append(m.group(1))
    return out










_ACT_WORD = (r"(?<![a-zа-я])(?:приказ\w*|постановлени\w*|распоряжени\w*|"
             r"утв(?:\.|ержд\w*)|в\s+ред(?:\.|акци\w*))")
_ACT_GAP = (r"(?:(?!№|(?<![a-zа-я0-9])n\s*\d|\bот\s+\d|[;()\n]|\.\s|\d[.,]\d)"
            r"[^\n]){0,90}?")








_ACT_GAP_ML = (r"(?:(?!№|(?<![a-zа-я0-9])n\s*\d|\bот\s+\d|[;()]|\.\s|\d[.,]\d|"
               r"\n[^\S\n]*\n)[\s\S]){0,90}?")
_ACT_GAP_ML_LINES = 3
_NUM_SIGN = r"(?:№|(?<![a-zа-я0-9])n)\s*"
_ANY_DATE = (r"от\s+(?:\d{1,2}\.\d{2}\.\d{4}|\d{1,2}\s+[а-я]+\s+\d{4})"
             r"\s*(?:г\.|года|г(?![a-zа-я]))?\s*")




_REPEAL_RX = re.compile(
    r"утрачива\w*|утратил\w*|утратив\w*|в\s+связи\s+с\s+(?:издани|приняти)\w*|"
    r"заменя\w*|замен[её]н\w*|взамен|отмен(?:ен|ён|я)\w*", re.I)


def _date_rx(day: str) -> str:
    """«от ДД.ММ.ГГГГ» цифрами или словами («от 13 июля 2026 г.»)."""
    dd, mm, yyyy = day.split(".")
    return (rf"от\s+(?:{re.escape(day)}|0?{int(dd)}\s+{_MONTHS_GEN[int(mm) - 1]}\s+{yyyy})"
            r"(?!\d)\s*(?:г\.|года|г(?![a-zа-я]))?")


def _switch_rx(code: str) -> str:
    """«с <даты смены формы>» цифрами или словами ("" — даты нет)."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", str((NORMS.get(code) or {}).get("switch_date") or ""))
    if not m:
        return ""
    y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
    return (rf"\bс\s+(?:0?{d}\.{mo:02d}\.{y}|0?{d}\s+{_MONTHS_GEN[mo - 1]}\s+{y})(?!\d)")


def _act_refs(hay: str, num: str, day: str = "", any_date: bool = False) -> list[tuple[int, int]]:
    """Ссылки на акт № num в контексте утверждения формы: [(начало слова
    акта, конец ссылки)]. С датой акта day ссылка — «от <day> № num», «№ num»
    или «от <day>» без другого номера следом; «№ num от <другой даты>» — не
    этот акт. any_date — перед номером допустима любая дата (прежний акт).

    Слово акта и ссылка в одной строке — промежуток `_ACT_GAP`. Через
    одиночные переводы строк (не больше `_ACT_GAP_ML_LINES`, не через пустую
    строку — `_ACT_GAP_ML`) ссылка засчитывается только с датой: «от <day> №
    num» или «от <day>» (any_date — «от <любой даты> № num»); голый «№ num»
    на другой строке не в счёт."""
    hay = re.sub(r"\r(?!\n)|[\u2028\u2029]", "\n", hay)
    num_rx = rf"{_NUM_SIGN}{re.escape(num)}(?!\d|[.,]\d)"
    if any_date:
        ref = rf"(?:{_ANY_DATE})?{num_rx}"
        ref_ml = rf"{_ANY_DATE}{num_rx}"
    elif day:
        dr = _date_rx(day)


        date_only = rf"{dr}(?!\s*(?:(?:г?\.|года|г)\s*)?{_NUM_SIGN}\d)"
        ref = rf"(?:(?:{dr}\s*)?{num_rx}|{date_only})"
        ref_ml = rf"(?:{dr}\s*{num_rx}|{date_only})"
    else:
        ref = num_rx
        ref_ml = ""
    pats = [(rf"{_ACT_WORD}{_ACT_GAP}{ref}", False)]
    if ref_ml:
        pats.append((rf"{_ACT_WORD}{_ACT_GAP_ML}{ref_ml}", True))
    out: list[tuple[int, int]] = []
    for pat, multiline in pats:



        for m in re.finditer(rf"(?=({pat}))", hay):
            part = m.group(1).rstrip()
            lines = part.count("\n")
            if bool(lines) != multiline or lines > _ACT_GAP_ML_LINES:
                continue
            if lines and re.search(r"\n[^\S\n]*\n", part):
                continue
            after = re.match(r"\s*от\s+(\d{2}\.\d{2}\.\d{4})", hay[m.end(1):])
            if day and not any_date and after and after.group(1) != day:
                continue
            if not out or out[-1][1] != m.end(1):
                out.append(m.span(1))
    return out


def _names_new_act(code: str, name: str, text: str) -> bool:
    """В имени файла или тексте бланка назван акт, которым утверждена новая
    форма (действует после смены формы), — в контексте утверждения
    (`_ACT_WORD` … «от <его даты>» / «№ <его номер>», см. `_act_refs`):
    «Утверждена приказом Росстата от 13.07.2026 № 382», «(приказ №382)»,
    «Приказ Росстата от 13.07.2026 — бланк.docx».

    Не в счёт: голое число без «№» (код ОКУД, номер графы или строки); номер
    или дата чужого документа («акт № 227», «договор от 16.04.2026 № 15»);
    ссылка в пределах 200 знаков после слов отмены и замены (`_REPEAL_RX`:
    «утрачивает силу … в связи с изданием Приказа … № 228», «заменяется
    приказом № 286») или после «с <даты смены>» — так пишут в тексте
    ПРЕЖНЕГО акта. Если в тексте назван прежний акт (`_old_act_numbers`, в
    том же контексте, не как отменённый) или его номер стоит в имени файла,
    а новый акт в имени не назван, — бланк прежней формы, заметка о смене
    остаётся (ревью ЗП-9, 27.11.2026)."""
    acts = _new_acts(code)
    if not acts:
        return False
    sw = _switch_rx(code)

    def _new_in(hay: str) -> bool:
        for num, day in acts:
            for s, e in _act_refs(hay, num, day):
                pre = hay[max(0, s - 200):e]
                if _REPEAL_RX.search(pre) or (sw and re.search(sw, pre)):
                    continue
                return True
        return False

    nm = str(name or "").lower().replace("ё", "е")
    tx = str(text or "").lower().replace("ё", "е")
    if _new_in(nm):
        return True
    old = _old_act_numbers(code)
    if any(re.search(rf"(?<![\d.]){re.escape(n)}(?!\d|\.\d)", nm) for n in old):
        return False
    if not _new_in(tx):
        return False
    for num in old:
        for s, e in _act_refs(tx, num, any_date=True):
            if not (_REPEAL_RX.search(tx[max(0, s - 200):e])
                    or _REPEAL_RX.search(tx[e:e + 80])):
                return False
    return True


_BLANK_MARKS = str.maketrans("‐‑‒–—―−", "-------", "\u00ad")


def check_blank(code: str, path: Path) -> Verdict:
    """Один бланк против своего НПА."""
    norm = NORMS.get(code) or {}
    v = Verdict(code=code, title=path.name, file=str(path),
                npa=norm.get("npa", ""))
    if not norm:
        v.notes.append("для этой формы НПА в реестре не описан — "
                       "проверка только вручную")
        v.level = "warn"
        return v

    text = _blank_text(path).lower().replace("ё", "е").translate(_BLANK_MARKS)


    if not re.search(r"[a-zа-я]", text):
        v.notes.append("в бланке нет текстового слоя (скан) — признаки формы "
                       "не проверить; смотрите глазами или прогоните OCR")
        v.level = "warn"
    else:
        missing = [m for m in norm.get("marks", []) if m not in text]
        if missing:
            v.ok = False
            v.level = "error"
            v.notes.append("в бланке не найдены обязательные признаки формы: "
                           + ", ".join(f"«{m}»" for m in missing)
                           + " — возможно, это другой документ")









    switch = norm.get("switch_date")
    if switch:
        try:
            switch_day = datetime.strptime(switch, "%Y-%m-%d")
            mtime = datetime.fromtimestamp(path.stat().st_mtime)
            if mtime < switch_day and not _names_new_act(code, path.name, text):
                v.level = "warn" if v.level == "ok" else v.level
                future = switch_day.date() > _today()
                v.notes.append(
                    f"бланк сохранён {mtime:%d.%m.%Y}, а с "
                    f"{switch_day:%d.%m.%Y} форма "
                    f"{'сменится' if future else 'сменилась'} ({norm.get('npa')}): "
                    + ("подготовьте бланк по новой редакции" if future
                       else "сверьте бланк с новой редакцией"))
        except (OSError, ValueError):
            pass

    eff = int(norm.get("effective") or 0)
    if eff:
        try:
            file_year = datetime.fromtimestamp(path.stat().st_mtime).year
            if file_year < eff:
                v.level = "warn" if v.level == "ok" else v.level
                v.notes.append(
                    f"файл бланка {file_year} года, а действующая редакция "
                    f"формы — {eff} года: сверьте бланк с НПА")
        except OSError:
            pass
    else:
        v.notes.append("форма обновляется ведомством — актуальность "
                       "подтверждается только по источнику (проверка онлайн)")
    return v


def _watch_sources_for(codes: set[str]) -> list[dict]:
    from ecodoc.watch import watcher
    try:
        return [s for s in watcher.load_sources()
                if set(s.get("forms") or []) & codes]
    except Exception:
        return []


def check_all(online: bool = False) -> dict:
    """Все бланки из папки «Формы» против НПА; online — ещё и по интернету."""
    from ecodoc.core import forms_registry
    base = forms_registry.root()
    verdicts: list[Verdict] = []
    codes: set[str] = set()
    if base is not None:
        for slot in forms_registry.scan():
            if not slot.code or not slot.files:
                continue
            codes.add(slot.code)
            for f in slot.files[:3]:
                verdicts.append(check_blank(slot.code, base / f))

    changed: list[str] = []
    online_errors: list[str] = []
    if online and codes:
        from ecodoc.watch import watcher
        for src in _watch_sources_for(codes):
            try:


                res = watcher.check_source(src, save=False)
            except Exception as e:
                online_errors.append(f"{src.get('id')}: {e}")
                continue
            if res.get("status") == "changed":
                changed.append(f"{res.get('name', res.get('id'))} — "
                               f"{res.get('detail') or 'страница изменилась'}")
            elif res.get("status") == "error":
                online_errors.append(f"{res.get('id')}: {res.get('detail')}")

    return {"verdicts": [vars(v) for v in verdicts],
            "changed": changed, "online_errors": online_errors,
            "checked_online": bool(online)}
