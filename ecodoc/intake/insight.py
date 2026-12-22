"""Прозрачность приёма: что откуда взято, что сомнительно, чего не хватает.

Три ответа на три вопроса эколога после загрузки документов:
  * intake_map  — по каждому файлу: разобран ли, что из него взято и В КАКОЙ
                  раздел базы (Организация/Объект/Отходы/Выбросы/Сбросы), с
                  листом-источником (снимок листа открывается по ссылке);
  * data_issues — единая «Проверка данных» по категориям: не прочитанные
                  файлы, сомнительные значения, акты без периода, коды не
                  из ФККО, неправдоподобные массы/объёмы, мусорные лицензии,
                  паспорта не из паспортов — каждая позиция с файлом, листом и
                  подсказкой, что ввести/чем заменить; вещества и объект,
                  испорченные прежним автоприёмом (ЗП3-13), — с кнопкой
                  окна «удалить запись / снять лимит / удалить объект»;
  * form_gaps   — для каждой формы: чего не хватает для генерации и как это
                  закрыть (ввести значение, перейти во вкладку, определить
                  ОКТМО по адресу).
Ничего не выдумывается: подсказки — только из каталога ФККО, разбора
периода и справочников; решение остаётся за пользователем.
"""
from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

from ecodoc.core.models import ReportContext

SECTION_BY_COLL = {"organization": "Организация", "period": "Объект", "objects": "Объект",
                   "waste_acts": "Отходы", "wastes": "Отходы", "extra": "Прочее"}
TAB_BY_SECTION = {"Организация": "org", "Объект": "obj", "Отходы": "waste",
                  "Выбросы": "air", "Сбросы": "water", "Прочее": "obj"}


def _section_of(key: str) -> str:
    from ecodoc.intake.candidates import parse_key
    coll, sel, _attr = parse_key(key)
    if coll == "pollutants":
        return "Сбросы" if sel.get("medium") == "water" else "Выбросы"
    return SECTION_BY_COLL.get(coll, "Прочее")


def _image_url(org: str, site: str, doc: str, page: int) -> str:
    """Ссылка на снимок листа (страница /source уже умеет показывать)."""
    if not doc or not page:
        return ""
    from urllib.parse import quote
    return f"/source?org={quote(org)}&site={quote(site)}&doc={doc}&page={int(page)}"


# ── что откуда взято ────────────────────────────────────────────────────
def _ai_missing_reason(row: dict, pages_total=0) -> str:
    """ПЛ-44 (P6-36 п. 2): причина «не разобран / частично» по сведениям
    реестра приёма (intake.json: ai_missing_pages [[a, b], …] — [] значит
    документ целиком; ai_missing_reason) — «ИИ не обработал листы 216–228 из
    228 (лимит запросов провайдера исчерпан (HTTP 429)) — «Повторить анализ»
    доберёт остальное»."""
    from ecodoc.intake.intake import _pages_label
    where = _pages_label(row.get("ai_missing_pages"))
    try:
        total = int(pages_total or 0)
    except (TypeError, ValueError):
        total = 0
    why = str(row.get("ai_missing_reason") or "").strip()
    if where:
        head = f"ИИ не обработал {where}" + (f" из {total}" if total else "")
        tail = "«Повторить анализ» доберёт остальное"
    else:
        head = "ИИ не обработал документ целиком"
        tail = "«Повторить анализ», когда ИИ станет доступен"
    return head + (f" ({why})" if why else "") + f" — {tail}"


def intake_map(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> dict:
    from ecodoc.intake import candidates, sources
    from ecodoc.intake.candidates import ACCEPTED, MANUAL, NEW, REJECTED
    docs = sources.load(site_dir).get("docs") or {}
    store = candidates.Store(site_dir)
    by_file: dict[str, dict] = {}

    def slot(file: str, doc: str = "") -> dict:
        rec = docs.get(doc) or {}
        return by_file.setdefault(file, {
            "file": file, "doc": doc or sources.sha_by_name(site_dir, file) or "",
            "method": rec.get("method", ""), "pages_total": rec.get("pages_total", 0),
            "kind": rec.get("doc_type", ""),
            "batch": rec.get("batch", ""), "received": rec.get("received", ""),
            "status": "nodata", "reason": "", "taken": [], "doubts": [], "rejected": []})

    # Х-22: под одним именем бывают разные документы (два sha1) — строка карты
    # одна на имя и показывает ПОСЛЕДНИЙ принятый (как sources.sha_by_name: его
    # и разбирает «Переразобрать»); у значения лист-источник — по sha1 своего
    # документа, а не «документа с таким именем»
    last_of: dict[str, str] = {}
    for _when, _i, sha, rec in sorted(((str(rec.get("received") or ""), i, sha, rec)
                                       for i, (sha, rec) in enumerate(docs.items())
                                       if isinstance(rec, dict)), key=lambda t: t[:2]):
        last_of[rec.get("file", "")] = sha
    for sha, rec in docs.items():
        if isinstance(rec, dict) and last_of.get(rec.get("file", "")) == sha:
            slot(rec.get("file", ""), sha)
    for c in store.items:
        d = slot(c.file or "—", c.doc)
        doc = c.doc if c.doc in docs else (d["doc"] or c.doc)
        item = {"section": _section_of(c.key), "label": c.label or c.key,
                "value": c.value, "page": c.page, "key": c.key,
                "image": _image_url(org, site, doc, c.page) if (doc in docs and
                         str(c.page) in ((docs.get(doc) or {}).get("images") or {})) else ""}
        if c.state in (ACCEPTED, MANUAL):
            d["taken"].append(item)
        elif c.state == REJECTED:
            d["rejected"].append({**item, "reason": getattr(c, "reason", "") or
                                  "отклонено пользователем"})
        else:                                   # NEW — ждёт решения / сомнение
            d["doubts"].append({**item, "reason": "не подтверждено — выберите значение "
                                                  "во вкладке ЗАГРУЗКА → «что взять в базу»"})
    # файлы, оставшиеся в приёме (не прочитаны / ИИ не разобрал)
    att = Path(site_dir) / "attachments"
    if att.is_dir():
        from ecodoc.intake.intake import KEPT_LAB, KEPT_LAB_WHY, _load_registry
        reg, _s, _n = _load_registry(att)
        rows = {r.get("file"): r for r in reg}
        for p in att.iterdir():
            if p.is_file() and not p.name.startswith("приём_") and p.name != "intake.json":
                d = slot(p.name)
                row = rows.get(p.name) or {}
                d["batch"] = d.get("batch") or str(row.get("batch") or "")
                d["received"] = d.get("received") or str(row.get("received") or "")
                if row.get("kept") == KEPT_LAB:
                    # ПЛ-43: исходник протоколов оставлен для комплекта паспорта —
                    # разобран; статус по обычным правилам, причина хранения —
                    # отдельным полем
                    d["kept"] = KEPT_LAB
                    d["kept_reason"] = f"исходник оставлен в приёме: {KEPT_LAB_WHY}"
                    continue
                d["status"] = "unread"
                d["reason"] = "файл не разобран: не прочитался или ИИ не ответил — " \
                              "«Повторить анализ» или заведите данные вручную"
                if isinstance(row.get("ai_missing_pages"), list):
                    # ПЛ-44: приём запомнил, какие листы ИИ не обработал и почему
                    d["ai_missing_pages"] = row["ai_missing_pages"]
                    d["reason"] = _ai_missing_reason(row, d.get("pages_total"))
    from ecodoc.intake import textcache
    for d in by_file.values():
        d["reanalyze"] = bool(d.get("doc")) and textcache.has(site_dir, d["doc"]) \
            and d["status"] != "unread"
        if d["status"] == "unread" and (d["taken"] or d["doubts"]):
            # файл остался в приёме (ИИ не осилил часть листов), но что-то из
            # него уже взято — это «частично», а не «не прочитан»
            d["status"] = "partial"
            if "ai_missing_pages" not in d:            # ПЛ-44: причина из реестра — как есть
                d["reason"] = ("разобран частично: часть листов не прочиталась или ИИ не "
                               "ответил — «Повторить анализ» доберёт остальное")
        elif d["status"] != "unread":
            d["status"] = "ok" if d["taken"] else ("doubt" if d["doubts"] else "nodata")
        counts: dict[str, int] = {}
        for t in d["taken"]:
            counts[t["section"]] = counts.get(t["section"], 0) + 1
        d["sections"] = counts
    order = {"unread": 0, "partial": 1, "doubt": 2, "nodata": 3, "ok": 4}
    out = sorted(by_file.values(),
                 key=lambda d: (order[d["status"]], -len(d["taken"]), d["file"]))
    batches = sorted({d["batch"] for d in out if d.get("batch")}, reverse=True)
    excluded = [{"sha": sha, **(rec or {})}
                for sha, rec in (sources.excluded(site_dir) or {}).items()]
    return {"docs": out, "batches": batches[:30],
            "last_batch": batches[0] if batches else "",
            "excluded": excluded,
            "totals": {"ok": sum(1 for d in out if d["status"] == "ok"),
                       "partial": sum(1 for d in out if d["status"] == "partial"),
                       "unread": sum(1 for d in out if d["status"] == "unread"),
                       "nodata": sum(1 for d in out if d["status"] == "nodata"),
                       "taken": sum(len(d["taken"]) for d in out),
                       "doubts": sum(len(d["doubts"]) for d in out)}}


# ── документы с чужим кадастровым номером ──────────────────────────────
def foreign_docs(ctx: ReportContext, site_dir: Path) -> list[dict]:
    """Документы площадки, в которых кадастровый номер участка не наш.

    Проверка на объектах (объект А): экспертное заключение по грунту объекта В
    (кадастр другого участка) попало в базу объекта А молча. В отчёте приёма это уже
    видно (intake.foreign_doc_lines), но отчёт читают один раз — а «Проверка
    данных» открывается всегда. Текст — из кэша текстов (исходники после
    анализа удалены), кадастр площадки — objects[].cadastral; документ без
    номера или с номером того же квартала чужим не считается."""
    from ecodoc.intake import sources, textcache
    from ecodoc.intake.intake import cadastral_numbers, foreign_cadastral, site_cadastrals
    ours = site_cadastrals(ctx)
    if not ours:
        return []
    out = []
    for sha, rec in (sources.load(site_dir).get("docs") or {}).items():
        doc = textcache.load(site_dir, sha)
        if doc is None:
            continue
        alien = foreign_cadastral(cadastral_numbers(doc.text), ours)
        if alien:
            out.append({"file": str(rec.get("file") or doc.path.name), "doc": sha,
                        "cadastral": alien, "ours": sorted(ours)[0]})
    return sorted(out, key=lambda r: r["file"])


# ── единая проверка данных по категориям ────────────────────────────────
def _act_source(store_items, act) -> tuple[str, str, int]:
    """Файл/документ/лист акта — по кандидату с тем же ФККО и массой."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake.candidates import _norm_value, parse_key
    code = norm_fkko(act.fkko_code)
    m = _norm_value("x.mass", act.mass)
    for c in store_items:
        coll, sel, _a = parse_key(c.key)
        if coll == "waste_acts" and sel.get("fkko") == code and sel.get("m") == m:
            return c.file, c.doc, c.page
    return "", "", 0


# ── Х-55: следы ошибки записи масс прежних версий (исправлена 500f393) ──────
# С v0.47.0 по 13.11.2026 масса кандидата шла в запись как str(Decimal.
# normalize()) — у круглых и очень малых чисел это запись с экспонентой
# («350» → «3.5E+2», «0.0000009» → «9E-7»), и в базу ложилось её первое число:
# 350 т → 3,5 т, 100 т → 1 т, 0,0000009 т → 9 т. А по ключу кандидата «масса
# акта», которому не нашлось акта в базе, заводилась запись акта из обрывков
# ключа: без названия, класса и периода, дата — цифры ключа («30062026»),
# получатель строчными. Код исправлен, но в заведённых площадках такие записи
# остались (объект Б, прогон 11: 29 «актов» по 3,5 т; объект А: 0322 — в
# документе 0,0000009 т, в базе 9 т). «Проверка данных» их показывает и
# предлагает исправить; молча база не меняется.
# текст для пользователя — без даты версии (ЗП-6, INT-6: служебные даты и
# номера задач в карточках «Проверки данных» не печатаются)
LEGACY_WRITE = "ошибка записи прежних версий программы"


def _plain_num(d) -> str:
    """Число обычной записью, без экспоненты и хвостовых нулей."""
    from ecodoc.intake.candidates import plain_decimal
    try:
        return plain_decimal(Decimal(str(d)))
    except Exception:                               # noqa: BLE001
        return str(d)


def old_written(value: Decimal) -> Decimal | None:
    """Что прежний код записал бы в базу вместо value: первое число записи
    str(value.normalize()). У числа, запись которого без экспоненты, — оно же."""
    m = re.search(r"-?\d+(?:\.\d+)?", str(value.normalize()))
    try:
        return Decimal(m.group(0)) if m else None
    except Exception:                               # noqa: BLE001
        return None


def _act_key_head(fkko_code, date, receiver) -> str:
    """Ключ акта без массы: «waste_acts[fkko=…;d=…;r=…»."""
    from ecodoc.intake.candidates import act_key
    return act_key(fkko_code, date, receiver, 0).rsplit(";m=", 1)[0]


def acts_from_candidate_key(ctx: ReportContext, store_items) -> list[dict]:
    """Записи актов, заведённые по ключу кандидата, а не по документу (Х-55):
    без названия отхода, дата — одни цифры (4–8, без точек), и либо в
    хранилище есть кандидат поля акта с тем же ключом (код, цифры даты,
    получатель), либо запись целиком как из ключа: восемь цифр даты, периода
    нет, получатель строчными буквами. Одинаковые записи — одной группой:
    [{indexes, act, count, cand (кандидат-источник | None), twin (настоящий акт
    того же кода, периода и получателя | None)}]. Акт с названием, с датой
    «30.06.2026» / «2 квартал 2026» или внесённый вручную сюда не попадает."""
    from ecodoc.core.waste_agg import norm_fkko, parse_period
    from ecodoc.intake.candidates import _period_of_digits, _receiver_core, parse_key
    heads: dict[str, object] = {}
    for c in store_items or []:
        coll, _sel, _attr = parse_key(c.key)
        if coll == "waste_acts":
            heads.setdefault(c.key.rsplit(";m=", 1)[0], c)
    groups: dict[tuple, dict] = {}
    for i, a in enumerate(ctx.waste_acts):
        date = str(a.date or "").strip()
        if str(a.name or "").strip() or not re.fullmatch(r"\d{4,8}", date):
            continue
        cand = heads.get(_act_key_head(a.fkko_code, a.date, a.receiver))
        receiver = str(a.receiver or "")
        as_key = len(date) == 8 and not (a.year or a.quarter or a.month) and receiver == receiver.lower()
        if cand is None and not as_key:
            continue
        g = groups.setdefault((norm_fkko(a.fkko_code), date, receiver, _plain_num(a.mass)),
                              {"indexes": [], "act": a, "cand": cand, "twin": None})
        g["indexes"].append(i)
    for g in groups.values():
        a = g["act"]
        g["count"] = len(g["indexes"])
        year, quarter = _period_of_digits(a.date)
        core = _receiver_core(a.receiver)
        for b in ctx.waste_acts:
            if not str(b.name or "").strip() or norm_fkko(b.fkko_code) != norm_fkko(a.fkko_code):
                continue
            by, bq = int(b.year or 0), int(b.quarter or 0)
            if not (by and bq):
                py, pq, _pm = parse_period(str(b.date or ""))
                by, bq = by or int(py or 0), bq or int(pq or 0)
            bcore = _receiver_core(b.receiver)
            if year and by == year and (not quarter or not bq or bq == quarter) \
                    and (not core or not bcore or core in bcore or bcore in core):
                g["twin"] = b
                break
    return list(groups.values())


def _legacy_act_index(ctx: ReportContext, key: str, attr: str, bad: Decimal, skip_acts=()) -> int | None:
    """Номер акта базы, которому принадлежит ключ кандидата поля акта
    («waste_acts[fkko=…;d=…;r=…;m=…].attr»), если в его поле attr стоит bad —
    «первое число» значения документа. None — такого акта нет или их несколько
    (не угадываем).

    Акт ищется не дословно по ключу (второй заход, ревью B9): дата «30.06.2026»
    в базе превращается в период при первом же сохранении формы GUI (date
    пуст, year/quarter заданы), а разбор текста акта пишет «2 квартал 2026» —
    голова ключа кандидата («d=30062026») с такой записью не совпадает, и
    испорченная масса не показывалась вовсе. Порядок:
      1) акт документа есть в базе со своей массой (candidates.find_act) —
         следа ошибки в массе нет; другое поле (объём) сверяется у него;
      2) та же голова ключа (код, цифры даты, получатель) — как раньше;
      3) ТОТ ЖЕ акт, записанный иначе, — правило candidates.find_act: тот же
         код, год и квартал (из цифр даты ключа ↔ year/quarter либо разбор
         date), ядро получателя одного входит в другое; полные даты, если
         обе известны и разные, — разные акты."""
    from ecodoc.core.waste_agg import norm_fkko, parse_period
    from ecodoc.intake import candidates, crosscheck
    from ecodoc.intake.candidates import _period_of_digits, _receiver_core, parse_key
    acts = list(ctx.waste_acts or [])

    def is_bad(a) -> bool:
        cur = crosscheck._as_decimal(getattr(a, attr, None))
        return cur is not None and cur == bad

    own = candidates.find_act(ctx, key)
    if own is not None:
        i = next((n for n, a in enumerate(acts) if a is own), -1)
        return i if attr != "mass" and i >= 0 and i not in skip_acts and is_bad(own) else None
    head = key.rsplit(";m=", 1)[0]
    exact = [i for i, a in enumerate(acts)
             if i not in skip_acts and is_bad(a) and _act_key_head(a.fkko_code, a.date, a.receiver) == head]
    if exact:
        return exact[0] if len(exact) == 1 else None
    coll, sel, _attr = parse_key(key)
    if coll != "waste_acts" or not sel.get("fkko"):
        return None
    digits = re.sub(r"\D", "", sel.get("d", ""))
    year, quarter = _period_of_digits(digits)
    if not (year and quarter):
        return None
    code, core = norm_fkko(sel["fkko"]), _receiver_core(sel.get("r", ""))
    hits = []
    for i, a in enumerate(acts):
        if i in skip_acts or norm_fkko(a.fkko_code) != code or not is_bad(a):
            continue
        ay, aq = int(a.year or 0), int(a.quarter or 0)
        if not (ay and aq):
            py, pq, _pm = parse_period(str(a.date or ""))
            ay, aq = ay or int(py or 0), aq or int(pq or 0)
        if ay != year or aq != quarter:
            continue
        adigits = re.sub(r"\D", "", str(a.date or ""))
        if len(digits) == 8 and len(adigits) == 8 and adigits != digits:
            continue                                # другой день — другой акт
        acore = _receiver_core(a.receiver)
        if core and acore:
            if not (core == acore or core in acore or acore in core):
                continue
        elif core != acore:
            continue
        hits.append(i)
    return hits[0] if len(hits) == 1 else None


def masses_written_by_exponent(ctx: ReportContext, store_items, skip_acts=()) -> list[dict]:
    """Массы базы, равные «первому числу экспоненциальной записи» значения
    принятого кандидата (Х-55): у поля есть принятые кандидаты (не ручной
    ввод), все они называют одно значение X (в тоннах), X записывается с
    экспонентой, а в базе стоит ровно old_written(X) ≠ X. Поле, у которого есть
    кандидат ручного ввода, и поле, значение которого с тех пор изменили (в
    базе не old_written(X)), не показываются. skip_acts — индексы записей
    актов из ключа кандидата (их предлагают удалить, а не править). Акт
    кандидата ищется как тот же акт, а не дословно по ключу (_legacy_act_index);
    два ключа одного поля одного акта (дата документа и дата-период) — одна
    позиция, второй ключ — в also.
    → [{key, cand, doc_value, base_value, path, index (акт) | None, also}]"""
    from ecodoc.intake import candidates, crosscheck
    from ecodoc.intake.candidates import ACCEPTED, MANUAL, parse_key
    by_key: dict[str, list] = {}
    for c in store_items or []:
        by_key.setdefault(c.key, []).append(c)
    out = []
    by_path: dict[str, dict] = {}
    for key, items in by_key.items():
        coll, _sel, attr = parse_key(key)
        if attr not in crosscheck._MASS_ATTRS:
            continue
        if any(c.method == MANUAL or c.state == MANUAL for c in items):
            continue                                # поле вводил пользователь — не трогаем
        acc = [c for c in items if c.state == ACCEPTED]
        vals = {crosscheck._as_decimal(crosscheck.to_tonnes(c.value, c.unit)) for c in acc}
        if len(vals) != 1 or None in vals:
            continue
        doc_value = vals.pop()
        bad = old_written(doc_value)
        if bad is None or bad == doc_value:
            continue                                # запись без экспоненты — ошибка значения не касалась
        index = None
        if coll == "waste_acts":
            index = _legacy_act_index(ctx, key, attr, bad, skip_acts)
            if index is None:
                continue
            path = f"waste_acts[{index}].{attr}"
            if path in by_path:
                if by_path[path]["doc_value"] == doc_value:
                    by_path[path]["also"].append(key)
                continue
        else:
            cur = crosscheck._as_decimal(candidates.read(ctx, key))
            if cur is None or cur != bad:
                continue                            # в базе не «первое число» — значение меняли либо оно верное
            path = candidates.resolve(ctx, key) or ""
        rec = {"key": key, "cand": acc[0], "doc_value": doc_value, "base_value": bad, "path": path,
               "index": index, "also": []}
        if index is not None:
            by_path[path] = rec
        out.append(rec)
    return out


# ── ЗП3-13: испорченные вещества и объект-фантом в «Проверке данных» ──────
# Базы, принятые до ЗП-1 / ЗП3-1, уже содержат то, что новый приём не заводит:
# фон и доли ПДК таблиц ООС — веществами без кода (объект А, прогон 7:
# «Взвешенные вещества» 320 т, объект В, прогон 7 — 476 т), т/год проекта — в
# лимите ВСВ (объект Б, прогон 15 — у всех 10 веществ, объект А, прогон 7 —
# 0301 0,88), дождевой сток стройплощадки и коды атмосферного воздуха — во
# вкладке СБРОСЫ, объект «Проектируемое здание» из пересказа тома ООС (объект
# Б, прогон 15). Прежняя «Проверка
# данных» их не видела: вещества — только по санитару кода и ПДК
# (sanitize.audit_context), объект — общей фразой «код не в формате НВОС».
# Признаки — sanitize_sources.ai_pollutant_suspects (ЗП3-5) и
# sanitize_records.project_phantom_objects (ЗП3-10); здесь только карточки,
# база НЕ меняется — убирает пользователь кнопкой окна (ЗП3-14).
# Формат fix — КОНТРАКТ для окна: drop — {"type": "drop", "collection",
# "count": 1, "match", "paths": ["<коллекция>[i]"]}; clear — {"type": "clear",
# "path": "pollutants[i].<поле>", "match"}. Окно сверяет запись по адресу с
# match (база могла измениться после проверки) и меняет её только по нажатию,
# с подтверждением.
SUSPECT_POLLUTANT = "ai_suspect_pollutant"
PHANTOM_OBJECT = "phantom_object"
_SUSPECT_FIELD = {"record": "Σ масс записи", "mass_limit": "лимит ВСВ", "mass_over": "масса сверх лимита"}
_SUSPECT_SUGGEST = {"record": "удалить запись", "mass_limit": "снять лимит",
                    "mass_over": "снять массу сверх лимита"}
_SRC_PAGE = re.compile(r"\(\s*лист\w*\s*(\d+)", re.I)
_MASS_ATTRS = ("mass_norm", "mass_limit", "mass_over")


def _mass_sum(p) -> Decimal:
    """Σ трёх масс записи вещества (пусто — 0; запятая — точка), как value
    признака record в sanitize_sources.ai_pollutant_suspects."""
    total = Decimal(0)
    for attr in _MASS_ATTRS:
        v = getattr(p, attr, None)
        try:
            d = Decimal("".join(str(v).split()).replace(",", ".")) \
                if v not in (None, "") else Decimal(0)  # split() — и неразрывный пробел
        except Exception:                           # noqa: BLE001 — не число — как пусто
            d = Decimal(0)
        total += d if d.is_finite() else Decimal(0)
    return total


def ai_suspect_pollutant_cards(ctx: ReportContext, site_dir=None) -> list[tuple[str, int, dict]]:
    """Карточки «Проверки данных» по веществам, испорченным прежним
    автоприёмом: [(раздел «Выбросы» / «Сбросы», номер записи в
    ctx.pollutants, карточка)]. Признаки — ai_pollutant_suspects с папкой
    площадки (признаки по кандидатам приёма _база\\candidates.json /
    candidates.json рядом с базой). ctx не меняется.

    Карточка: kind ai_suspect_pollutant; label «<код или —> <имя>»; value
    «<поле> = <значение> т» (вся запись — Σ трёх масс); reason — причина
    признака; suggest «удалить запись» / «снять лимит»; fix — drop записи
    (match: код, имя, среда, mass_norm и value — Σ mass_norm + mass_limit +
    mass_over, как в базе) или clear поля mass_limit / mass_over (match: код,
    имя, среда, value — значение поля)."""
    from ecodoc.core.sanitize_sources import SUSPECT_DROP, ai_pollutant_suspects
    pols = list(getattr(ctx, "pollutants", None) or [])
    out: list[tuple[str, int, dict]] = []
    for s in ai_pollutant_suspects(ctx, site_dir=site_dir):
        i, field, medium = s.get("index", -1), s.get("field", ""), s.get("medium", "")
        if not (isinstance(i, int) and 0 <= i < len(pols)) or medium not in ("air", "water"):
            continue
        p = pols[i]
        code = str(getattr(p, "code", "") or "")
        name = str(getattr(p, "name", "") or "")
        if s.get("action") == SUSPECT_DROP:
            # value — Σ трёх масс записи (как value признака): лимит или
            # сверхлимит, вписанный после проверки, карточку «устаревает»
            # (сервер сверяет value у drop как сумму), а не уходит молча
            # вместе с записью (Х-241)
            fix = {"type": "drop", "collection": "pollutants", "count": 1,
                   "match": {"code": code, "name": name, "medium": medium,
                             "mass_norm": _plain_num(getattr(p, "mass_norm", 0) or 0),
                             "value": _plain_num(_mass_sum(p))},
                   "paths": [f"pollutants[{i}]"]}
            suggest = _SUSPECT_SUGGEST["record"]
        elif field in ("mass_limit", "mass_over"):
            fix = {"type": "clear", "path": f"pollutants[{i}].{field}",
                   "match": {"code": code, "name": name, "medium": medium,
                             "value": _plain_num(getattr(p, field, 0) or 0)}}
            suggest = _SUSPECT_SUGGEST[field]
        else:
            continue                                # неизвестное действие — кнопки не будет
        out.append(("Сбросы" if medium == "water" else "Выбросы", i, {
            "kind": SUSPECT_POLLUTANT,
            "label": f"{s.get('code') or '—'} {s.get('name') or name}".strip(),
            "value": f"{_SUSPECT_FIELD.get(field, field)} = {_plain_num(s.get('value', ''))} т",
            "reason": s.get("reason", ""), "suggest": suggest,
            "file": "", "doc": "", "page": 0, "image": "", "fix": fix}))
    return out


def phantom_object_cards(ctx: ReportContext, site_dir=None, img=None) -> list[tuple[int, dict]]:
    """Карточки «Проверки данных» по объектам-фантомам из пересказа
    проектного документа (project_phantom_objects): [(номер в ctx.objects,
    карточка)]. label — наименование, value — адрес, reason — причина
    признака, файл и лист — документ пересказа (по его имени в реестре
    площадки), fix — drop объекта (match: пустой код, наименование, адрес).
    ctx не меняется; img(doc, page) — ссылка на снимок листа."""
    from ecodoc.core.sanitize_records import project_phantom_objects
    from ecodoc.intake import sources
    out: list[tuple[int, dict]] = []
    for ph in project_phantom_objects(ctx):
        i = ph.get("index", -1)
        src = str(ph.get("src") or "").strip()
        file, page = _src_file_page(src)            # скобки в имени файла — часть имени (SEAM6-5)
        doc = ""
        if file and site_dir:
            try:
                doc = sources.sha_by_name(site_dir, file)
            except Exception:                       # noqa: BLE001 — нет реестра — без ссылки на лист
                doc = ""
        name, address = str(ph.get("name") or ""), str(ph.get("address") or "")
        out.append((i, {
            "kind": PHANTOM_OBJECT, "label": name or "объект без наименования", "value": address,
            "reason": ph.get("reason", ""), "suggest": "удалить объект",
            "file": file, "doc": doc, "page": page, "image": img(doc, page) if (img and doc) else "",
            "fix": {"type": "drop", "collection": "objects", "count": 1,
                    "match": {"code": "", "name": name, "address": address},
                    "paths": [f"objects[{i}]"]}}))
    return out


# ── П4-25 / Х-299 (волна ЗП-5): масса движения отхода, записанная ИИ-строкой акта ──
# До Х-281 (ЗП-4) строка перечня отходов wastes[] из ДОКУМЕНТА-АКТА писалась ИИ
# в массы позиции (образовано / передано / утилизировано / обезврежено) — поверх
# движения по самим актам (apply_acts). Новый приём так не пишет, но базы,
# принятые раньше (живая установка v0.66.x, снимки до ЗП-4), такие массы
# содержат: объект Б, прогон 16 — provenance.ai_values «отход 81111112495.
# transferred / .used = 350.00» из «акт отходов 2 кв 26.docx»; у позиции
# образовано 350, передано 350, утилизировано 350 (выбыло 700 т при 350 т
# образованных). Молча такие массы не обнуляются: карточка «Проверки данных»
# с кнопкой «снять значение» — только пока значение поля равно записанному ИИ
# и пользователь поле не подтверждал; иначе — переход во вкладку ОТХОДЫ
# (законную массу одним нажатием не обнулять).
# Формат fix — КОНТРАКТ для окна и сервера (зона GU, П4-25-GU):
#   {"type": "clear", "path": "wastes[i].<поле>", "match": {"fkko": код без
#    пробелов, "field": поле записи provenance.ai_values дословно («отход
#    81111112495.used»), "value": значение поля обычной записью («350»)}} —
#   сервер сверяет код позиции и значение поля с match (база могла измениться
#   после проверки), ставит 0 и снимает записи ai_values с тем же field и
#   равным value; запись пользователя по полю — {"type": "tab", "tab": "waste",
#   "path": "wastes[i].<поле>"}.
# Действие «подтвердить значение» (ЗП-6, М5-17-IN; обработчик и кнопка — зона
# GU): у карточки (fix clear и tab) — "actions": [{"type": "confirm_value",
# "kind": "confirm_value", "key": «wastes[fkko=<код без пробелов>].<поле>»
# (ключ кандидата / provenance), "value": значение поля обычной записью
# («350»), "path": «wastes[i].<поле>», "label": «подтвердить значение»}]; то же
# действие — полем "confirm_value" карточки. Сервер сверяет код и значение
# поля и пишет provenance[key] = {…, "by": "user-accepted" | "user", "value":
# значение}: запись пользователя СО ЗНАЧЕНИЕМ, равным нынешнему значению поля
# (_waste_value_user_confirmed), карточку снимает; запись без значения (ввод в
# «Найденных данных» прежних версий) — как раньше, переход во вкладку.
# Документ-акт — is_act_doc (ЗП-6, М5-15): по имени, по виду документа в
# реестре площадки или по записям актов файла и воротам приёма (AI-1).
AI_ACT_WASTE = "ai_act_waste_value"
CONFIRM_VALUE = "confirm_value"
_AI_WASTE_FIELD = re.compile(r"^\s*отход\s+([\d\s]{11,20}?)\s*\.\s*(generated|transferred|used|neutralized)\s*$",
                             re.I)
_WASTE_MOVE_LABEL = {"generated": "образовано", "transferred": "передано", "used": "утилизировано",
                     "neutralized": "обезврежено"}
# Текст для пользователя — без служебных номеров задач и дат версий (ЗП-6,
# INT-6 / М5-14: было «прежние версии программы (до 15.11.2026, Х-281)»)
AI_ACT_WASTE_WHY = ("акт учитывается через акты (вкладка ОТХОДЫ → акты), а не ИИ-строкой перечня отходов: "
                    "прежние версии программы записывали массу из строки перечня "
                    "документа-акта ещё раз — поверх движения по актам")


def _dec_or_none(v) -> Decimal | None:
    """Число из записи базы / provenance («350.00», «0,5», Decimal) или None."""
    if v is None or str(v).strip() == "":
        return None
    try:
        d = Decimal("".join(str(v).split()).replace(",", "."))
    except Exception:                               # noqa: BLE001 — не число
        return None
    return d if d.is_finite() else None


# Хвост источника — только в КОНЦЕ строки: метка листов «(лист N)» / «(листы
# N–M)» (то же правило, что sanitize_sources.doc_of) и служебная «(таблицы)»
# (строки детерминированного разбора таблиц документа). Скобки в имени файла
# («2-ТП (отходы) 2026.pdf», «Акт (копия).pdf», «Раздел 8 (ООС).pdf») — часть
# имени (волна ЗП-7, SEAM6-5 / М6-17: имя резалось по первой « (» — форма
# воздуха и форма другого года становились «2-ТП» вида other и «подтверждали»
# массу акта, акт из реестра со скобками в имени не находился). Метка — слово
# «лист» / «листы» / «листа» целиком (волна ЗП-9, М7-39): собственная скобка
# имени со словом на «лист…» («Отчёт (листок учёта)») — часть имени
_SRC_TAIL = re.compile(r"\s*\(\s*(?:лист(?:ы|а)?(?![а-яё])[^()]*|таблицы)\)\s*$", re.I)


def _src_file_page(src: str) -> tuple[str, int]:
    """«файл (лист N)» / «файл (листы 5–9)» / «файл (таблицы)» → (файл, N);
    срезается только хвост метки в конце строки, скобки внутри имени файла
    остаются («2-ТП (отходы) 2026.pdf (лист 2)» → («2-ТП (отходы) 2026.pdf», 2))."""
    file, page = str(src or "").strip(), 0
    while True:
        m = _SRC_TAIL.search(file)
        if m is None or m.start() == 0:
            break
        if not page:
            p = _SRC_PAGE.search(m.group(0))
            page = int(p.group(1)) if p else 0
        file = file[:m.start()].rstrip()
    return file, page


# Привязка записи ручного ввода к позиции (волна ЗП-7, OBJUI6-7). Ключ записи
# provenance «wastes[fkko=<код>].<поле>» общий у позиций одного кода: правка
# ВТОРОЙ позиции кода снимала «снять значение» с ИИ-массы ПЕРВОЙ («поле вводил
# пользователь» — неправда для неё), а при том же числе карточка первой
# пропадала совсем. КОНТРАКТ для зоны GU (пишет записи — gui/server.
# _note_user_waste_edits, обработчик «подтвердить значение»): необязательные
# поля записи "pos" — номер позиции среди позиций ЭТОГО кода в ctx.wastes (с
# нуля, по порядку перечня; waste_position) и/или "name" — наименование
# позиции. Запись с привязкой относится только к своей позиции (все заданные
# поля привязки совпадают; наименование — без регистра, ё/е и лишних
# пробелов); запись без привязки (старые базы, решение в «Найденных данных») —
# ко всем позициям кода, как прежде. Вызов без позиции (pos и name None) —
# прежнее правило.
def waste_position(ctx: ReportContext, i: int) -> tuple[int | None, str]:
    """(номер позиции ctx.wastes[i] среди позиций её кода ФККО — с нуля, по
    порядку перечня; наименование позиции) — привязка записи ручного ввода к
    позиции (контракт выше). Нет такой позиции — (None, '')."""
    from ecodoc.core.waste_agg import norm_fkko
    rows = list(getattr(ctx, "wastes", None) or [])
    if not (isinstance(i, int) and 0 <= i < len(rows)) or rows[i] is None:
        return None, ""
    code = norm_fkko(getattr(rows[i], "fkko_code", "") or "")
    pos = sum(1 for w in rows[:i] if w is not None and norm_fkko(getattr(w, "fkko_code", "") or "") == code)
    return pos, str(getattr(rows[i], "name", "") or "")


def _pos_name(name) -> str:
    return re.sub(r"\s+", " ", str(name or "").lower().replace("ё", "е")).strip()


def _user_rec_for_position(rec: dict, pos=None, name=None) -> bool:
    """Запись ручного ввода rec относится к позиции (pos, name) — контракт
    привязки выше: заданные поля привязки записи ("pos", "name") совпадают с
    позицией; запись без привязки или вызов без позиции — True."""
    if pos is not None and rec.get("pos") not in (None, ""):
        try:
            if int(rec.get("pos")) != int(pos):
                return False
        except (TypeError, ValueError):
            pass                                    # номер не число — привязки по номеру нет
    rname = _pos_name(rec.get("name"))
    if name is not None and rname and rname != _pos_name(name):
        return False
    return True


def _waste_field_by_user(ctx: ReportContext, store_items, code: str, attr: str,
                         pos: int | None = None, name: str | None = None) -> bool:
    """Поле позиции отхода вводил или подтверждал пользователь: запись
    источника provenance[«wastes[fkko=<код>].<поле>»] by user / user-accepted
    (crosscheck.manual / decide) либо кандидат ручного ввода того же поля.
    pos / name — позиция (waste_position): запись с привязкой к другой позиции
    того же кода не в счёт (ЗП-7, OBJUI6-7; контракт привязки — выше)."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake.candidates import MANUAL, parse_key
    from ecodoc.intake.crosscheck import PROV_BY_USER, PROV_BY_USER_ACCEPTED

    def same(key) -> bool:
        coll, sel, a = parse_key(str(key or ""))
        return coll == "wastes" and a == attr and norm_fkko(sel.get("fkko", "")) == code

    prov = ctx.provenance if isinstance(getattr(ctx, "provenance", None), dict) else {}
    for key, rec in prov.items():
        if isinstance(rec, dict) and rec.get("by") in (PROV_BY_USER, PROV_BY_USER_ACCEPTED) \
                and str(key).startswith("wastes[") and same(key) and _user_rec_for_position(rec, pos, name):
            return True
    return any(same(c.key) and (c.method == MANUAL or c.state == MANUAL) for c in store_items or [])


def _waste_value_user_confirmed(ctx: ReportContext, code: str, attr: str, val,
                                pos: int | None = None, name: str | None = None) -> bool:
    """Значение val поля attr позиции отхода code подтвердил пользователь:
    запись источника provenance[«wastes[fkko=<код>].<поле>»] by user /
    user-accepted со значением ("value"), равным val (действие «подтвердить
    значение» карточки, ввод во вкладке ОТХОДЫ — зона GU, М5-17). Запись без
    значения (решение в «Найденных данных») о том, какое значение
    подтверждено, не говорит — False (карточка остаётся с переходом во
    вкладку, _waste_field_by_user). pos / name — позиция (waste_position):
    запись с привязкой к другой позиции того же кода не в счёт (ЗП-7,
    OBJUI6-7)."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake.candidates import parse_key
    from ecodoc.intake.crosscheck import PROV_BY_USER, PROV_BY_USER_ACCEPTED
    want = _dec_or_none(val)
    if want is None:
        return False
    prov = ctx.provenance if isinstance(getattr(ctx, "provenance", None), dict) else {}
    for key, rec in prov.items():
        if not (isinstance(rec, dict) and str(key).startswith("wastes[")
                and rec.get("by") in (PROV_BY_USER, PROV_BY_USER_ACCEPTED) and "value" in rec):
            continue
        coll, sel, a = parse_key(str(key))
        if coll == "wastes" and a == attr and norm_fkko(sel.get("fkko", "")) == code \
                and _dec_or_none(rec.get("value")) == want and _user_rec_for_position(rec, pos, name):
            return True
    return False


def _doc_head(site_dir, file: str, pages: int = 3, sha: str = "") -> str:
    """Начало текста документа file из кэша текстов площадки (первые pages
    листов; sha — документ кандидата, иначе по имени в реестре площадки) — для
    заголовка документа; нет кэша или реестра — ''."""
    if not (site_dir and (file or sha)):
        return ""
    try:
        from ecodoc.intake import sources, textcache
        sha = sha or sources.sha_by_name(site_dir, file)
        doc = textcache.load(site_dir, sha) if sha else None
    except Exception:                               # noqa: BLE001 — нет кэша — без заголовка
        return ""
    got = list(getattr(doc, "pages", None) or []) if doc is not None else []
    return "\n".join(str(p or "") for p in got[:pages])


def _doc_movement_problem(ctx: ReportContext, file: str, site_dir=None, sha: str = "") -> str:
    """Правило движения отходов (crosscheck.movement_source_problem) для
    документа file так же, как у сверки и приёма (crosscheck._cand_movement_
    problem, analyzer._merge_wastes): с отчётным годом базы (ctx.period.year) и
    текстом первых двух листов из кэша площадки (sha — документ кандидата,
    иначе по имени) у формы 2-ТП и документа, вид которого по имени не
    распознан (год формы и сама форма — по тексту). Форма 2-ТП (отходы) года
    базы — учётный документ (волна ЗП-6 Q-2; ЗП-7, М6-17 / SEAM6-1: «Проверка
    данных» звала правило без года — форма года базы массу не подтверждала, и
    карточка предлагала «снять значение»). → причина или '' (учётный)."""
    from ecodoc.intake import crosscheck
    text = ""
    if crosscheck._name_kind(file)[0] in ("stat_report", "other"):
        text = _doc_head(site_dir, file, pages=2, sha=sha)
    return crosscheck.movement_source_problem(file, base_year=crosscheck._base_year(ctx), text=text)


def is_act_doc(ctx: ReportContext, src, site_dir=None) -> bool:
    """Документ src («файл (лист N)») — акт / справка о передаче отхода (ЗП-6,
    М5-15): одно правило для карточки ai_act_waste_value («масса движения
    взята ИИ из акта») и для подтверждения той же массы учётным документом
    (_waste_value_confirmed) — то же, по которому приём не пишет массы перечня
    документа-акта (ai/analyzer, ворота Х-281 / AI-1):
      1) вид по имени — акт (analyzer.source_kind(src, '')[0] == 'act');
      2) имя вида не дало (other: «СПР_отходы_3 кв.pdf», «АВР 15.pdf»), а вид
         документа в реестре площадки (sources.json — классификация по тексту
         при приёме) — 'act' (акт отбора проб 'act_sampling' — нет);
      3) имя вида не дало, у файла есть записи актов, акт которых в базе
         (extra.disposal_acts с _src этого файла и кодом из ctx.waste_acts —
         analyzer._file_act_codes), и ворота приёма AI-1 (analyzer.
         _other_doc_is_act: записи разбора текста, заголовок в голове текста
         документа из кэша площадки, имя учётного документа, перечень отходов
         модели по файлу из provenance.ai_values — _ai_waste_rows: справка с
         «образовано ≠ передано» — учётный документ) признают его актом. Журнал учёта под нейтральным именем (заголовок «Журнал
         учёта…») — не акт: его массы законны; записи ИИ без заголовка и
         вида — не акт (как у приёма).
    Журнал, договор, ООС, протокол по имени — не акт. Вид не определён — не
    акт.
    Бухгалтерский документ по имени (вид 'accounting': «Счет-фактура 15.pdf»,
    «Счёт № 15.pdf»; волна ЗП-9, REV7-INT-1) — по тому же признаку, что ворота
    приёма (analyzer._merge_wastes, Х-281 у вида accounting): у файла есть
    записи акта, акт которых в базе (analyzer._file_act_codes), — акт (масса —
    через акты); иначе — не акт, а причину, по которой его масса движения не
    берётся, даёт accounting_doc_reason (та же, что в отчёте приёма). Вид
    'act' в реестре площадки для бухгалтерского документа не в счёт:
    классификатор по тексту пишет актом почти любую счёт-фактуру с кодом ФККО
    и массой, а приём на реестр не смотрит — карточка отсылала бы к актам,
    которых в базе нет. Было: accounting — сразу «не акт». ctx не меняется."""
    src = str(src or "").strip()
    file = _src_file_page(src)[0]
    if not file:
        return False
    try:
        from ecodoc.ai import analyzer
        kind = analyzer.source_kind(src, "")[0]
    except Exception:                               # noqa: BLE001 — вид не определён — не акт
        return False
    if kind == "act":
        return True
    if kind not in ("other", "accounting"):
        return False
    if site_dir and kind == "other":                # реестр — только для вида «other» (ворота приёма
        try:                                        # accounting на реестр не смотрят)
            from ecodoc.intake import sources
            sha = sources.sha_by_name(site_dir, file)
            rec = sources.doc_by_sha(site_dir, sha) if sha else None
            if isinstance(rec, dict) and str(rec.get("doc_type") or "") == "act":
                return True
        except Exception:                           # noqa: BLE001 — нет реестра — по записям актов
            pass
    try:
        codes = analyzer._file_act_codes(ctx, {}, src)
        if not codes:
            # записей акта файла нет: вид «other» с заголовком акта / справки о
            # передаче / УПД / накладной в голове текста (без строк учётного
            # документа в перечне модели) — актовый, как у ворот приёма
            # (analyzer._other_head_gate → «акт не разобран как акт»); счёт-
            # фактура и справка о стоимости работ — не акт (волна ЗП-10)
            gate = getattr(analyzer, "_other_head_gate", None)
            if kind != "other" or not callable(gate):
                return False
            head = _doc_head(site_dir, file)
            return bool(head) and gate(head, _ai_waste_rows(ctx, file) or None) == analyzer.ACT_WASTE_NOT_PARSED
        if kind == "accounting":
            return True                             # записи акта файла в базе — масса через акты (Х-281)
        # ЗП-7 (М6-43): перечень отходов модели по этому файлу — как у приёма
        # (F:AI-F2: справка с «образовано ≠ передано» — учётный документ)
        return bool(analyzer._other_doc_is_act(ctx, src, "", codes, head=_doc_head(site_dir, file),
                                               wastes=_ai_waste_rows(ctx, file) or None))
    except Exception:                               # noqa: BLE001 — ворота недоступны — не акт
        return False


def accounting_doc_reason(ctx: ReportContext, src, site_dir=None) -> str:
    """Бухгалтерский документ по имени (analyzer.source_kind — 'accounting':
    «Счет-фактура 15.pdf», «Счёт № 15.pdf (лист 2)»), который не акт
    (is_act_doc — False: записей акта файла в базе нет; вид 'act' в реестре
    площадки не в счёт, как у приёма), — причина, по которой масса движения
    отходов из него не берётся, та же функция, что у ворот приёма без
    записей акта (analyzer._accounting_waste_reason): crosscheck.
    accounting_mass_reason по заголовку документа в имени («счёт-фактура:
    масса движения — только через акт; заведите акт (вкладка ОТХОДЫ →
    акты)»); заголовка в имени нет — причина правила движения
    (crosscheck.movement_source_problem). '' — документ не бухгалтерский по
    имени, вид не определён или он акт (is_act_doc). Волна ЗП-9 (REV7-INT-1).
    ctx не меняется."""
    src = str(src or "").strip()
    file = _src_file_page(src)[0]
    if not file:
        return ""
    try:
        from ecodoc.ai import analyzer
        if analyzer.source_kind(src, "")[0] != "accounting":
            return ""
    except Exception:                               # noqa: BLE001 — вид не определён
        return ""
    if is_act_doc(ctx, src, site_dir):
        return ""
    from ecodoc.intake import crosscheck
    fallback = crosscheck.movement_source_problem(file, base_year=crosscheck._base_year(ctx))
    try:
        return analyzer._accounting_waste_reason(src, [], "", "", fallback)
    except Exception:                               # noqa: BLE001 — ворота недоступны — по заголовку имени
        return crosscheck.accounting_mass_reason(file) or fallback


def _ai_waste_rows(ctx: ReportContext, file: str) -> list[dict]:
    """Перечень отходов ответа модели по документу file, восстановленный из
    provenance.ai_values (записи «отход <код>.<generated|transferred|used|
    neutralized>» с источником этого файла): строка на (источник с листами,
    код) — {fkko, generated?, transferred?, used?, neutralized?} в форме
    wastes[] ответа ИИ. Для ворот акта (analyzer._other_doc_is_act, правило
    F:AI-F2 — строки учётного документа), чтобы карточка и приём решали «акт
    ли документ» одинаково (ЗП-7, М6-43). ctx не меняется."""
    key = str(file or "").strip().lower()
    if not key:
        return []
    prov = ctx.provenance if isinstance(getattr(ctx, "provenance", None), dict) else {}
    rows: dict[tuple[str, str], dict] = {}
    for r in prov.get("ai_values") or []:
        if not isinstance(r, dict):
            continue
        m = _AI_WASTE_FIELD.match(str(r.get("field") or ""))
        src = str(r.get("src") or "").strip()
        if not m or _src_file_page(src)[0].lower() != key:
            continue
        code = re.sub(r"\D", "", m.group(1))
        rows.setdefault((src.lower(), code), {"fkko": code})[m.group(2).lower()] = r.get("value")
    return list(rows.values())


def _act_backed_values(ctx: ReportContext) -> dict[str, dict[str, set]]:
    """Значения полей движения, которые даёт пересчёт актов отчётного периода
    (waste_agg.apply_acts — он идёт при КАЖДОЙ загрузке базы, serialize.
    from_dict): {код позиции (после свёртки кода акта в проектный,
    act_code_map): {поле из waste_agg._ACT_FIELDS: {значение свёртки, Σ
    свёрток}}}. Поле позиции, равное такому значению, подтверждено актом —
    запись ИИ о нём ничего не решает (обнулённое, оно вернулось бы при
    следующей загрузке, а законная масса пропала бы до неё — Х-299)."""
    from ecodoc.core import waste_agg
    from ecodoc.core.waste_agg import norm_fkko
    acts = list(getattr(ctx, "waste_acts", None) or [])
    if not acts:
        return {}
    year, quarter = waste_agg.report_period(ctx)
    flows, _r = waste_agg.aggregate_acts(acts, year=year, quarter=quarter, carrier=waste_agg.carrier_rule(ctx))
    mapping = waste_agg.act_code_map(ctx)
    by_code: dict[str, list] = {}
    for w in flows:
        code = norm_fkko(getattr(w, "fkko_code", ""))
        by_code.setdefault(mapping.get(code, code), []).append(w)
    out: dict[str, dict[str, set]] = {}
    for code, ws in by_code.items():
        fields = out.setdefault(code, {})
        for f in waste_agg._ACT_FIELDS:
            vals = [_dec_or_none(getattr(w, f, None)) or Decimal(0) for w in ws]
            fields[f] = set(vals) | {sum(vals, Decimal(0))}
    return out


def _waste_value_confirmed(ctx: ReportContext, store_items, code: str, attr: str, val,
                           site_dir=None) -> str:
    """Документ, кроме акта, который даёт ту же массу val поля attr позиции
    отхода code (ревью ЗП-5, второй заход зоны GU — точечная вставка; одно
    правило для карточки и сервера, gui/server._fix_plan_waste): запись ИИ
    provenance.ai_values «отход <код>.<поле>» с тем же значением из учётного
    документа, не акта (журнал, отчёт ПЭК, декларация, форма 2-ТП (отходы)
    года базы — вид по имени analyzer.source_kind не «act» и правило движения
    _doc_movement_problem — с годом базы и текстом формы — пусто);
    запись источника поля provenance[«wastes[fkko=<код>].<поле>»] — разбор
    текста (by regex, любой документ) или ИИ из такого документа (значение
    записи, если оно в ней есть, — то же; запись пользователя — отдельное
    правило _waste_field_by_user); кандидат хранилища (не отклонённый, не
    ручной ввод) того же поля с тем же значением — разбор текста или учётный
    документ, не акт. Тогда масса — не одна ИИ-строка акта: «снять значение»
    не предлагается и сервер его не выполняет. Проектный и лабораторный
    документ движение не подтверждают (П4-4). Акт ли документ — is_act_doc
    (ЗП-6, М5-15: справка-акт с нейтральным именем — тоже акт; site_dir —
    реестр и кэш текстов площадки). → имя документа или ''."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake.candidates import MANUAL, REJECTED, parse_key, site_of
    from ecodoc.intake.crosscheck import (PROV_BY_REGEX, PROV_BY_USER, PROV_BY_USER_ACCEPTED,
                                          _base_year, _cand_movement_problem, to_tonnes)
    want = _dec_or_none(val)
    if want is None:
        return ""

    def accounting_not_act(src, cand=None) -> bool:
        file = _src_file_page(src)[0]
        if not file:
            return False
        try:
            from ecodoc.ai.analyzer import source_kind
            source_kind(str(src), "")               # вид не определяется — не подтверждение (is_act_doc
        except Exception:                           # noqa: BLE001 — в этом случае скажет «не акт»)
            return False
        if is_act_doc(ctx, src, site_dir):
            return False
        # правило движения — с годом базы и текстом формы (М6-17 / SEAM6-1):
        # у кандидата хранилища — его же правило сверки (кэш текста по его
        # документу), у записи provenance — кэш площадки по имени
        if cand is not None and site_of(cand) is not None:
            return not _cand_movement_problem(cand, _base_year(ctx))
        return not _doc_movement_problem(ctx, file, site_dir,
                                         sha=str(getattr(cand, "doc", "") or "") if cand is not None else "")

    def same(key) -> bool:
        coll, sel, a = parse_key(str(key or ""))
        return coll == "wastes" and a == attr and norm_fkko(sel.get("fkko", "")) == code

    prov = ctx.provenance if isinstance(getattr(ctx, "provenance", None), dict) else {}
    for r in prov.get("ai_values") or []:
        if not isinstance(r, dict):
            continue
        m = _AI_WASTE_FIELD.match(str(r.get("field") or ""))
        if not m or norm_fkko(m.group(1)) != code or m.group(2).lower() != attr \
                or _dec_or_none(r.get("value")) != want:
            continue
        src = str(r.get("src") or "").strip()
        if src and accounting_not_act(src):
            return _src_file_page(src)[0]
    for key, rec in prov.items():
        if not (isinstance(rec, dict) and str(key).startswith("wastes[") and same(key)):
            continue
        if rec.get("by") in (PROV_BY_USER, PROV_BY_USER_ACCEPTED):
            continue
        if "value" in rec and _dec_or_none(rec.get("value")) != want:
            continue
        src = str(rec.get("src") or "").strip()
        if rec.get("by") == PROV_BY_REGEX or (src and accounting_not_act(src)):
            return _src_file_page(src)[0] or "разбор текста документа"
    for c in store_items or []:
        if c.state == REJECTED or c.state == MANUAL or c.method == MANUAL or not same(c.key):
            continue
        if _dec_or_none(to_tonnes(c.value, c.unit)) != want:
            continue
        if c.method == "regex" or accounting_not_act(c.file, c):
            return str(c.file or "").strip() or "разбор текста документа"
    return ""


def ai_act_waste_cards(ctx: ReportContext, store_items=(), site_dir=None, img=None) -> list[tuple[int, dict]]:
    """Карточки «Проверки данных» по массам движения отхода, взятым ИИ из
    документа-акта (П4-25 / Х-299): [(номер позиции в ctx.wastes, карточка)].

    Запись provenance.ai_values {field «отход <код>.<generated|transferred|
    used|neutralized>», value, src}, src которой — документ-акт (is_act_doc:
    по имени, по виду в реестре площадки или по записям актов файла и
    воротам приёма AI-1 — то же правило, по которому приём больше не пишет
    такие массы; ЗП-6, М5-15: справка-акт с нейтральным именем — тоже акт), и
    у позиции <код> в ctx.wastes значение поля всё ещё равно value (иначе
    пользователь уже поправил — карточки нет); значение, которое подтвердил
    пользователь (запись provenance by user / user-accepted с тем же
    значением — действие «подтвердить значение», ЗП-6 М5-17), — карточки нет.
    Журнал, отчёт ПЭК, договор, ООС — не акт: карточки нет;
    ту же массу, кроме записи ИИ из акта, даёт учётный документ или разбор
    текста (_waste_value_confirmed, ревью ЗП-5 зоны GU) — карточки нет.
    Поле, значение которого даёт пересчёт актов периода (образовано /
    передано — _act_backed_values; объект Б, прогон 16: «передано 350» = акт
    81111112495 на 350 т, apply_acts кладёт его при каждой загрузке базы), —
    подтверждено актом, карточки нет: детерминированное главнее ИИ, а
    «снять» вернулось бы при следующей загрузке. Утилизировано / обезврежено
    акт не даёт — ИИ-строка акта (там же: «утилизировано 350») карточку даёт.
    kind ai_act_waste_value, раздел «Отходы»; fix — clear (кнопка «снять
    значение») или tab, если поле вводил/подтверждал пользователь
    (_waste_field_by_user); у обеих — действие «подтвердить значение»
    (actions / confirm_value); контракт — в комментарии над AI_ACT_WASTE.
    ctx не меняется."""
    from ecodoc.core import fkko
    from ecodoc.core.waste_agg import norm_fkko
    prov = ctx.provenance if isinstance(getattr(ctx, "provenance", None), dict) else {}
    recs = [r for r in (prov.get("ai_values") or []) if isinstance(r, dict)]
    wastes = list(getattr(ctx, "wastes", None) or [])
    out: list[tuple[int, dict]] = []
    seen: set[tuple[int, str]] = set()
    by_acts: dict[str, dict[str, set]] | None = None
    # акт ли файл и причина бухгалтерского документа — один раз на файл
    act_files: dict[str, tuple[bool, str]] = {}

    def act_doc(src: str) -> tuple[bool, str]:
        key = _src_file_page(src)[0].lower()
        if key not in act_files:
            is_act = is_act_doc(ctx, src, site_dir)
            act_files[key] = (is_act, "" if is_act else accounting_doc_reason(ctx, src, site_dir))
        return act_files[key]

    for r in recs:
        m = _AI_WASTE_FIELD.match(str(r.get("field") or ""))
        if not m:
            continue
        code, attr = norm_fkko(m.group(1)), m.group(2).lower()
        val = _dec_or_none(r.get("value"))
        src = str(r.get("src") or "").strip()
        if not code or val is None or val == 0 or not src:
            continue
        # волна ЗП-9 (REV7-INT-1): бухгалтерский документ по имени без записей
        # акта («Счет-фактура 15.pdf») — та же причина, что в отчёте приёма
        # («счёт-фактура: масса движения — только через акт; заведите акт»):
        # карточка с переходом во вкладку ОТХОДЫ («снять значение» — только у акта)
        is_act, acc_why = act_doc(src)
        if not (is_act or acc_why):
            continue
        for i, w in enumerate(wastes):
            if norm_fkko(getattr(w, "fkko_code", "")) != code or (i, attr) in seen:
                continue
            cur = _dec_or_none(getattr(w, attr, None))
            if cur is None or cur != val:
                continue                            # значение поля уже другое — поправлено
            pos, pname = waste_position(ctx, i)     # запись ручного ввода другой позиции кода — не в счёт
            if _waste_value_user_confirmed(ctx, code, attr, cur, pos=pos, name=pname):
                continue                            # значение подтвердил пользователь (М5-17)
            if by_acts is None:
                by_acts = _act_backed_values(ctx)
            if cur in by_acts.get(code, {}).get(attr, ()):
                continue                            # значение даёт сам акт (apply_acts) — не ИИ
            if _waste_value_confirmed(ctx, store_items, code, attr, cur, site_dir):
                continue                            # ту же массу даёт документ, кроме акта (ревью ЗП-5, GU)
            seen.add((i, attr))
            file, page = _src_file_page(src)
            doc = ""
            if file and site_dir:
                try:
                    from ecodoc.intake import sources
                    doc = sources.sha_by_name(site_dir, file)
                except Exception:                   # noqa: BLE001 — нет реестра — без ссылки на лист
                    doc = ""
            user = _waste_field_by_user(ctx, store_items, code, attr, pos=pos, name=pname)
            moves = {a: _dec_or_none(getattr(w, a, None)) or Decimal(0) for a in _WASTE_MOVE_LABEL}
            now = ", ".join(f"{_WASTE_MOVE_LABEL[a]} {_plain_num(moves[a])} т" for a in _WASTE_MOVE_LABEL
                            if a != "neutralized" or moves[a])
            came = moves["generated"] + sum((_dec_or_none(getattr(w, a, None)) or Decimal(0)
                                             for a in ("accumulated_start", "accumulated_start_nakopl",
                                                       "received")), Decimal(0))
            went = moves["transferred"] + moves["used"] + moves["neutralized"]
            plain = _plain_num(val)
            where = (f"«{file}»" + (f", л. {page}" if page else ""))
            reason = ((f"масса движения отхода {fkko.fmt(code)} ({_WASTE_MOVE_LABEL[attr]}) взята ИИ из акта "
                       f"{where} — сверьте с актами; {AI_ACT_WASTE_WHY}. " if is_act else
                       f"масса движения отхода {fkko.fmt(code)} ({_WASTE_MOVE_LABEL[attr]}) взята ИИ из документа "
                       f"{where} — {acc_why}. ")
                      + f"Сейчас в позиции: {now}"
                      + (f" — выбыло {_plain_num(went)} т при {_plain_num(came)} т образованных, принятых и "
                         "числившихся на начало периода" if went > came else ""))
            if not is_act:
                # не акт — «снять значение» сервер не выполнит (правило акта
                # gui/server._fix_is_act = is_act_doc): переход во вкладку
                fix = {"type": "tab", "tab": "waste", "path": f"wastes[{i}].{attr}"}
            elif user:
                reason += (". Поле вводил или подтверждал пользователь — значение не снимается одним "
                           "нажатием, проверьте во вкладке ОТХОДЫ")
                fix = {"type": "tab", "tab": "waste", "path": f"wastes[{i}].{attr}"}
            else:
                fix = {"type": "clear", "path": f"wastes[{i}].{attr}",
                       "match": {"fkko": code, "field": str(r.get("field") or ""), "value": plain}}
            # М5-17 (ЗП-6): масса проверена и верна — «подтвердить значение»
            # (обработчик — зона GU: запись provenance пользователя со значением)
            confirm = {"type": CONFIRM_VALUE, "kind": CONFIRM_VALUE, "key": f"wastes[fkko={code}].{attr}",
                       "value": plain, "path": f"wastes[{i}].{attr}", "label": "подтвердить значение"}
            out.append((i, {
                "kind": AI_ACT_WASTE,
                "label": f"{fkko.fmt(code)} {str(getattr(w, 'name', '') or '')[:50]}".strip(),
                "value": f"{_WASTE_MOVE_LABEL[attr]} = {plain} т",
                "reason": reason,
                "suggest": ("проверить во вкладке ОТХОДЫ" if user else "снять значение") if is_act else
                           "завести акт или проверить во вкладке ОТХОДЫ",
                "file": file, "doc": doc, "page": page, "image": img(doc, page) if (img and doc) else "",
                "fix": fix, "actions": [confirm], CONFIRM_VALUE: dict(confirm)}))
    return out


# ── ПЛ-90 шаг 2 (волна ЗП-5): грунт по изысканиям рядом с отходом грунта V класса ──
# Категория загрязнения почвы по изысканиям (extra.soil, parsers/survey_soil —
# ПЛ-90 шаг 1) и класс опасности отхода — разные характеристики: грунт,
# переданный по акту как отход V класса целиком, по изысканиям может быть
# «чрезвычайно опасным» в верхнем слое (объект Б, отчёт ИЭИ: 0–0,2 м —
# Pb 145 и Zn 259 при нормативе таблицы 130 и 220). Если в extra.soil есть слой
# (или проба) «опасная» / «чрезвычайно опасная», а в базе — отход грунта
# (ФККО группы 8 11) V класса или акт на него, — предупреждение раздела
# «Отходы». Числа, нормативы и протоколы — только из самой записи extra.soil.
SOIL_CATEGORY = "soil_category"
_SOIL_DANGER = ("опасная", "чрезвычайно опасная")
_SOIL_EPS = 1e-6
_SOIL_MAX_SUBST = 6


def _soil_cat(x) -> str:
    return re.sub(r"\s+", " ", str(x or "").lower().replace("ё", "е")).strip()


def _soil_float(x) -> float | None:
    try:
        return float(str(x).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _soil_num(x) -> str:
    """Число записи изысканий для текста: запятая, без лишних нулей."""
    d = _dec_or_none(x)
    return _plain_num(d).replace(".", ",") if d is not None else str(x or "")


def _soil_depth(a: float, b: float) -> str:
    try:
        from ecodoc.parsers.survey_soil import layer_label
        return layer_label(a, b)
    except Exception:                               # noqa: BLE001 — модуль изысканий недоступен
        return f"{_soil_num(a)}–{_soil_num(b)} м"


def _soil_v_class(code: str, hazard) -> bool:
    """V класс отхода: 11-й знак кода ФККО (класс по коду), без кода — поле класса."""
    if len(code) == 11 and code.isdigit():
        return code[10] == "5"
    try:
        return int(hazard or 0) == 5
    except (TypeError, ValueError):
        return False


def _soil_period_label(year, quarter) -> str:
    """Подпись периода массы по актам: «за 2026 г.» / «за 3 кв. 2026 г.» /
    «за все периоды» (год базы не задан)."""
    if not year:
        return "за все периоды"
    return f"за {quarter} кв. {year} г." if quarter else f"за {year} г."


def _soil_loose_text(n: int) -> str:
    """«1 акт без квартала — укажите дату акта» / «2 акта без квартала — укажите
    даты актов» / «5 актов …»: акты кода, не вошедшие в квартальную базу только
    потому, что квартал не определён (waste_agg.unassigned_quarter)."""
    word = "акт" if n % 10 == 1 and n % 100 != 11 else (
        "акта" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "актов")
    return f"{n} {word} без квартала — " + ("укажите дату акта" if n == 1 else "укажите даты актов")


def _soil_wastes(ctx: ReportContext) -> tuple[str, bool]:
    """Отходы грунта (ФККО 8 11…) V класса: акты на них (код — масса по актам)
    или, если актов нет, позиции перечня. → («8 11 111 12 49 5 (350 т по
    акту за 2026 г.)» | «8 11 100 01 49 5, 8 11 123 12 39 5 (в перечне отходов
    площадки)» | «», есть ли акты).

    ЗП-6 (М5-16): масса и число актов — тем же отбором, что у движения отхода
    (waste_agg.aggregate_acts): акты отчётного периода базы (report_period;
    без года — все, подпись «за все периоды»), без акта перевозчика при акте
    полигона на ту же передачу (carrier_rule базы — умолчание «не суммировать»).
    Было: сумма всех актов всех лет вместе с дублем перевозчика (800 т по 3
    актам при движении 350 т). Акты кода есть, но вне периода — «за 2026 г.
    актов нет». Двойник перевозчика снимается ОДИН раз — aggregate_acts по
    всем актам кода, как движение (ревью ЗП-6: предварительный отбор и
    повторное снятие внутри aggregate_acts давали второму акту перевозчика
    пару с уже «освобождённым» актом полигона — «10 т по 2 актам» при
    движении 20 т); число актов — те же акты периода без двойников.
    ЗП-7 (М6-42): квартальная база, акт отчётного года без даты и квартала —
    «1 акт без квартала — укажите дату акта» вместо «актов нет», при актах
    квартала — «…; ещё 1 акт без квартала — …»."""
    from ecodoc.core import fkko, waste_agg
    from ecodoc.core.waste_agg import norm_fkko
    acts: dict[str, list] = {}
    for a in getattr(ctx, "waste_acts", None) or []:
        code = norm_fkko(getattr(a, "fkko_code", ""))
        if code.startswith("811") and _soil_v_class(code, getattr(a, "hazard_class", 0)):
            acts.setdefault(code, []).append(a)
    if acts:
        year, quarter = waste_agg.report_period(ctx)
        carrier = waste_agg.carrier_rule(ctx)
        when = _soil_period_label(year, quarter)
        out = []
        for code, items in acts.items():
            dups = waste_agg.carrier_duplicates(items) if carrier != "sum" else {}
            taken = [a for a in items if waste_agg.act_in_period(a, year, quarter) and id(a) not in dups]
            # волна ЗП-7 (М6-42): квартальная база — акт отчётного года (или без
            # года) без даты и квартала в квартал не входит (как у движения), но
            # и «актов нет» о нём — неправда: просьба указать дату акта
            loose = [a for a in items if waste_agg.unassigned_quarter(a, year, quarter) and id(a) not in dups]
            if not taken:
                out.append(f"{fkko.fmt(code)} ({_soil_loose_text(len(loose)) if loose else when + ' актов нет'})")
                continue
            # все акты кода — двойники снимает сама свёртка, один раз (как движение)
            flows, _r = waste_agg.aggregate_acts(items, year=year, quarter=quarter, carrier=carrier)
            total = sum((_dec_or_none(getattr(w, "transferred", None)) or Decimal(0) for w in flows), Decimal(0))
            n = len(taken)
            what = (f"{_plain_num(total).replace('.', ',')} т " if total else "") + \
                   ("по акту" if n == 1 else f"по {n} актам") + f" {when}"
            if loose:
                what += f"; ещё {_soil_loose_text(len(loose))}"
            out.append(f"{fkko.fmt(code)} ({what})")
        return ", ".join(out), True
    out, seen = [], set()
    for w in getattr(ctx, "wastes", None) or []:
        code = norm_fkko(getattr(w, "fkko_code", ""))
        if not code.startswith("811") or code in seen or not _soil_v_class(code, getattr(w, "hazard_class", 0)):
            continue
        seen.add(code)
        gen = _dec_or_none(getattr(w, "generated", None)) or Decimal(0)
        out.append(fkko.fmt(code) + (f" — образовано {_plain_num(gen).replace('.', ',')} т" if gen else ""))
    return (", ".join(out) + " (в перечне отходов площадки)" if out else ""), False


def _soil_groups(soil: dict) -> list[dict]:
    """Опасные слои записи изысканий: слои layers с категорией «опасная» /
    «чрезвычайно опасная» и пробы с такой категорией вне этих слоёв (слоёв по
    пробам нет — интервалы перекрываются; категория таблицы у пробы, которой
    слой не нашёлся). → [{from, to, category, page, samples, by_samples}]."""
    samples = [s for s in (soil.get("samples") or []) if isinstance(s, dict)]

    def inside(s, a, b) -> bool:
        sa, sb = _soil_float(s.get("depth_from")), _soil_float(s.get("depth_to"))
        return sa is not None and sb is not None and sa >= a - _SOIL_EPS and sb <= b + _SOIL_EPS

    groups: list[dict] = []
    for ly in soil.get("layers") or []:
        if not isinstance(ly, dict) or _soil_cat(ly.get("category")) not in _SOIL_DANGER:
            continue
        a, b = _soil_float(ly.get("depth_from")), _soil_float(ly.get("depth_to"))
        if a is None or b is None:
            continue
        cat = _soil_cat(ly.get("category"))
        groups.append({"from": a, "to": b, "category": cat, "page": ly.get("page") or 0,
                       "samples": [s for s in samples if inside(s, a, b)], "by_samples": False})
    for s in samples:
        cat = _soil_cat(s.get("category"))
        if cat not in _SOIL_DANGER:
            continue
        a, b = _soil_float(s.get("depth_from")), _soil_float(s.get("depth_to"))
        if a is None or b is None:
            continue
        if any(g["category"] == cat and inside(s, g["from"], g["to"]) for g in groups if not g["by_samples"]):
            continue
        g = next((g for g in groups if g["by_samples"] and g["category"] == cat
                  and abs(g["from"] - a) < _SOIL_EPS and abs(g["to"] - b) < _SOIL_EPS), None)
        if g is None:
            g = {"from": a, "to": b, "category": cat, "page": s.get("category_page") or s.get("page") or 0,
                 "samples": [], "by_samples": True}
            groups.append(g)
        g["samples"].append(s)
    return groups


def _soil_group_text(g: dict) -> str:
    """«слой 0–0,2 м — «чрезвычайно опасная» (Pb 145 при 130 мг/кг, Zn 259 при
    220 мг/кг — норматив «ПДК, ОДК»; протокол № N)»."""
    head = f"слой {_soil_depth(g['from'], g['to'])}"
    if g["by_samples"]:
        names = [str(s.get("sample_no") or s.get("point") or "").strip() for s in g["samples"]]
        names = [n for n in dict.fromkeys(names) if n]
        if names:
            head += f" (проб{'а' if len(names) == 1 else 'ы'} {', '.join(names)})"
    head += f" — «{g['category']}»"
    # превышения: по веществу — наибольшее значение слоя с его нормативом
    best: dict[str, dict] = {}
    for s in g["samples"]:
        units = s.get("units") if isinstance(s.get("units"), dict) else {}
        for sub, e in (s.get("exceed") or {}).items():
            if not isinstance(e, dict):
                continue
            v = _soil_float(e.get("value"))
            if v is None:
                continue
            if sub not in best or v > best[sub]["v"]:
                best[sub] = {"v": v, "value": e.get("value"), "norm": e.get("norm"),
                             "label": str(e.get("norm_label") or "").strip(), "unit": str(units.get(sub) or "")}
    parts: list[str] = []
    if best:
        by_label: dict[str, list[str]] = {}
        subs = list(best)[:_SOIL_MAX_SUBST]
        for sub in subs:
            e = best[sub]
            by_label.setdefault(e["label"], []).append(
                f"{sub} {_soil_num(e['value'])} при {_soil_num(e['norm'])}" + (f" {e['unit']}" if e["unit"] else ""))
        for label, items in by_label.items():
            parts.append(", ".join(items) + (f" — норматив «{label}»" if label else ""))
        if len(best) > len(subs):
            parts[-1] += f" и ещё {len(best) - len(subs)}"
    prots = []
    for s in g["samples"]:
        for p in re.split(r"\s*,\s*", str(s.get("protocol") or "").strip()):
            if p and p not in prots:
                prots.append(p)
    if prots:
        parts.append(("протокол № " if len(prots) == 1 else "протоколы № ") + ", ".join(prots))
    return head + (f" ({'; '.join(parts)})" if parts else "")


def soil_survey_cards(ctx: ReportContext, site_dir=None, img=None) -> list[dict]:
    """Предупреждение «Проверки данных» (ПЛ-90 шаг 2): по изысканиям слой
    «опасная» / «чрезвычайно опасная», а грунт (ФККО 8 11…) V класса — по
    акту или в перечне — целиком отход V класса. Без extra.soil, без опасных
    слоёв или без отхода грунта V класса — пусто (общий случай заводов не
    меняется). kind soil_category, раздел «Отходы», fix — вкладка ОТХОДЫ;
    файл и лист — документ изысканий (source.file) и лист вывода о слое.
    ctx не меняется."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    soil = extra.get("soil")
    if not isinstance(soil, dict):
        return []
    groups = _soil_groups(soil)
    if not groups:
        return []
    wastes, by_act = _soil_wastes(ctx)
    if not wastes:
        return []
    source = soil.get("source") if isinstance(soil.get("source"), dict) else {}
    file = str(source.get("file") or "").strip()
    cipher = str(source.get("cipher") or "").strip() or (f"«{file}»" if file else "")
    danger = {(round(g["from"], 4), round(g["to"], 4)) for g in groups}
    # ниже опасного слоя есть слой / проба другой категории — опасен только верх
    deeper = [ly for ly in (soil.get("layers") or []) + (soil.get("samples") or [])
              if isinstance(ly, dict) and _soil_cat(ly.get("category"))
              and _soil_cat(ly.get("category")) not in _SOIL_DANGER
              and (_soil_float(ly.get("depth_from")) or 0) >= groups[0]["to"] - _SOIL_EPS]
    if len(danger) == 1 and groups[0]["from"] < _SOIL_EPS and deeper:
        tail = "верхним слоем"
    else:
        tail = "грунтом этого слоя" if len(danger) == 1 else "грунтом этих слоёв"
    text = (f"по изысканиям {cipher} " if cipher else "по изысканиям ") + \
        ", ".join(_soil_group_text(g) for g in groups) + \
        f", а грунт {wastes} {'передаётся' if by_act else 'учитывается'} как отход V класса " \
        f"целиком — проверьте раздельное обращение с {tail}"
    bio = soil.get("biotest") if isinstance(soil.get("biotest"), dict) else None
    if bio and bio.get("hazard_class"):
        text += (f". Класс отхода по биотесту" + (f" (протокол № {bio['protocol']})" if bio.get("protocol") else "")
                 + f" — {bio['hazard_class']}; категория загрязнения почвы и класс опасности отхода — "
                   "разные характеристики")
    page = int(groups[0].get("page") or 0) if str(groups[0].get("page") or "").isdigit() else 0
    doc = ""
    if file and site_dir:
        try:
            from ecodoc.intake import sources
            doc = sources.sha_by_name(site_dir, file)
        except Exception:                           # noqa: BLE001 — нет реестра — без ссылки на лист
            doc = ""
    return [{"kind": SOIL_CATEGORY, "label": f"грунт по изысканиям {cipher}".strip(),
             "value": "; ".join(f"слой {_soil_depth(g['from'], g['to'])} — «{g['category']}»" for g in groups),
             "reason": text, "suggest": f"проверьте раздельное обращение с {tail}",
             "file": file, "doc": doc, "page": page, "image": img(doc, page) if (img and doc) else "",
             "fix": {"type": "tab", "tab": "waste"}}]


# ── П4-9 (волна ЗП-5): объект стройки без кода — пометка, а не проблема ──────
# Объект до постановки на учёт (sanitize_records.UNREGISTERED_OBJECT_NOTE) —
# законное состояние базы; его карточка — информационная пометка kind
# object_note с "info": True: в totals (и totals["all"]) не считается, раздел
# не «красит»; действие — заявка о постановке на учёт (вкладка РАЗРАБОТКА,
# форма nvos-application), а не вкладка ОБЪЕКТ с удалением. Решение
# пользователя не принято — это умолчание (вопрос — ACC3/questions.json).
# Показ серым без счёта — окно (зона GU, П4-9-GU).
OBJECT_NOTE = "object_note"


# ── ЗП-6 (docs-F5-IN): вещество воздуха с массой 0, у ИЗАВ проекта т/год = 0 ──
# при г/с > 0 (таблица УПРЗА печатает т/год с 6 знаками: «0,000000»), сводного
# значения нет. Пересчёт масс говорит об этом один раз за всё время базы
# (сомнение-факт, метка extra.air_mass_checks — правило «факт — один раз» не
# меняется), а «Проверка данных» показывала общую причину «нет ни одной массы
# — позиция ничего не даёт отчётности». Теперь у такой карточки — причина
# пересчёта (sanitize_sources._rounded_zero_note): 0 — не рассчитанное значение.
_NO_MASS_REASON = "нет ни одной массы — позиция ничего не даёт отчётности"


def _air_zero_notes(ctx: ReportContext) -> dict[str, str]:
    """{код вещества: причина} — у ИЗАВ проекта отчётной стадии т/год = 0 при
    г/с > 0 и сводного значения стадии нет (sanitize_sources.source_totals
    't_zero', _stage_summary, _rounded_zero_note без сводного). Считается на
    копии базы (как пересчёт масс: сначала стадия сводных строк по соседям —
    _near_stage); ctx не меняется. Сбой — {} (карточки как раньше)."""
    import copy
    from ecodoc.core import sanitize_sources as ss
    try:
        c = copy.deepcopy(ctx)
        ss._near_stage(c)
        stage, totals, _skipped, fact_only = ss._mass_context(c)
        summ, _excluded = ss._stage_summary(c, stage, fact_only, totals, lambda *a, **k: None)
    except Exception:                               # noqa: BLE001 — признак недоступен — общая причина
        return {}
    out: dict[str, str] = {}
    for code, info in totals.items():
        try:
            if ss._summary_t(summ.get(code), info) is not None:
                continue                            # сводное есть — масса берётся из него
            note = ss._rounded_zero_note(code, info, totals, summ, None)
        except Exception:                           # noqa: BLE001 — по веществу — общая причина
            note = ""
        if note:
            out[ss.norm_code(code) or code] = note
    return out


# ── уровень надзора (волна ЗП-7, умолчание В-006 п. 4) ──────────────────────
# Уровень государственного экологического надзора берётся по коду объекта
# (вторая группа «01» — федеральный, «02» — региональный); ручной ввод
# (pek.supervision_level) главнее и не меняется, а расхождение ручного ввода,
# кода объекта и органа, выдавшего выписку, — карточка раздела «Объект» с
# текстом строки pek_program.supervision_conflicts (одно правило с пробелами
# программы ПЭК). Переход — к карточке программы ПЭК во вкладке РАЗРАБОТКА.
SUPERVISION_CONFLICT = "supervision_conflict"


def _supervision_by_object(ctx: ReportContext) -> list[str]:
    """Уровень надзора КАЖДОГО объекта программы по его данным — строки
    «Объект» — уровень (основание)» для значения карточки; объект без данных
    об уровне не называется. Строки по объектам программы ПЭК
    (pek_program.supervision_rows), когда она есть, иначе — данные объекта
    (pek_program._object_supervision); имя — название объекта, без названия —
    код. ctx не меняется."""
    from ecodoc.development import pek_program
    rows = getattr(pek_program, "supervision_rows", None)
    out: list[str] = []
    if callable(rows):
        try:
            for r in rows(ctx) or []:
                if not isinstance(r, dict) or not str(r.get("level") or "").strip():
                    continue
                name = str(r.get("name") or r.get("code") or "").strip() or "объект без названия"
                basis = r.get("basis")
                basis = "; ".join(basis) if isinstance(basis, (list, tuple)) else str(basis or "")
                out.append(f"«{name}» — {r['level']}" + (f" ({basis})" if basis else ""))
            return out
        except Exception:               # noqa: BLE001 — другой вид строк: данные объектов
            out = []
    for o in getattr(ctx, "objects", None) or []:
        f = pek_program._object_supervision(o)
        if not f.get("level"):
            continue
        name = (str(getattr(o, "name", "") or "").strip() or str(getattr(o, "code", "") or "").strip()
                or "объект без названия")
        basis = "; ".join(f.get("basis") or [])
        out.append(f"«{name}» — {f['level']}" + (f" ({basis})" if basis else ""))
    return out


def supervision_cards(ctx: ReportContext) -> list[dict]:
    """Карточки «Проверки данных» по расхождениям в данных об уровне надзора:
    по карточке на строку pek_program.supervision_conflicts(ctx); value —
    уровни, которые дают ручной ввод и данные объекта. ctx не меняется."""
    from ecodoc.development import pek_program
    lines = pek_program.supervision_conflicts(ctx)
    if not lines:
        return []
    manual = pek_program.manual_supervision_level(ctx)
    derived = pek_program.derived_supervision(ctx)[0]
    # объекты дают разные уровни — общего уровня нет (derived пуст): значение
    # карточки называет каждый объект с его уровнем, а не пустую строку
    # (волна ЗП-10)
    per_obj = [] if derived else _supervision_by_object(ctx)
    value = " · ".join(([f"задан вручную: {manual}"] if manual else [])
                       + ([f"по данным объекта: {derived}"] if derived else [])
                       + ([f"по данным объектов: {'; '.join(per_obj)}"] if per_obj else []))
    return [{"kind": SUPERVISION_CONFLICT, "label": "Уровень экологического надзора", "value": value,
             "reason": line, "suggest": "программа ПЭК (вкладка РАЗРАБОТКА)",
             "file": "", "doc": "", "page": 0, "image": "",
             "fix": {"type": "tab", "tab": "dev", "form": "pek-program"}} for line in lines]


# ── падеж ФИО руководителя в карточке организации (волна ЗП-9, GEN7-1) ────────
# Приём кладёт ФИО как в документе: «в лице генерального директора Зверева
# Евгения Николаевича» даёт director_name в родительном падеже. Документы
# разработки печатают краткую форму в именительном падеже, формы отчётности —
# ФИО как в карточке (core/approver.head_fio): одна карточка раздела
# «Организация» о самой карточке, текст — пробел того же правила падежа.
DIRECTOR_CASE = "director_case"


def director_case_cards(ctx: ReportContext) -> list[dict]:
    """Карточка «Проверки данных» о падеже organization.director_name: ФИО в
    родительном падеже — одна карточка (reason — пробел approver.head_fio(ctx,
    'в документах')[1]: «ФИО руководителя в карточке — в родительном падеже
    (…): в документах приведено к «Зверев Е.Н.»; сверьте и впишите …», при
    неоднозначной фамилии — «…проверьте падеж ФИО…»); ФИО в именительном
    падеже или пустое — карточек нет. Подписант филиала (extra.approver)
    карточку о руководителе не снимает — пробел того же разбора о самой
    карточке (waste_passport.fio_case_gap). Значение не меняется: ввод — по
    кнопке (полного ФИО в именительном падеже программа не строит и не
    предлагает). ctx не меняется."""
    from ecodoc.core import approver
    org = getattr(ctx, "organization", None)
    name = re.sub(r"\s+", " ", str(getattr(org, "director_name", "") or "")).strip()
    if not name:
        return []
    if approver.approver(ctx) is None:
        gap = approver.head_fio(ctx, "в документах", fio=name)[1]
    else:
        from ecodoc.development.waste_passport import fio_case_gap
        gap = fio_case_gap(name, "в документах")
    if not gap:
        return []
    return [{"kind": DIRECTOR_CASE, "label": "ФИО руководителя", "value": name, "reason": gap,
             "suggest": "впишите ФИО в именительном падеже", "file": "", "doc": "", "page": 0, "image": "",
             "fix": {"type": "input", "key": "organization.director_name", "path": "organization.director_name",
                     "placeholder": "Фамилия Имя Отчество (именительный падеж)"}}]


# ── пункт внутри города федерального значения назван у одного адреса ─────────
# Волна ЗП-9 (умолчание (в) вопроса о площадках: одна площадка, но сомнение):
# «Санкт-Петербург, г. Колпино, ул. Заводская, д. 5» у объекта и «г.
# Санкт-Петербург, ул. Заводская, д. 5» в разрешении на строительство,
# сведения которого влиты в этот объект, — одна площадка по правилу приёма
# (sanitize_records.same_site_problem), но одноимённые улицы пункта внутри
# города и самого города — разные адреса: карточка раздела «Объект» с той же
# строкой, что в отчёте приёма (sanitize_records.TOWN_ONE_SIDE_DOUBT).
SITE_TOWN_ONE_SIDE = "site_town_one_side"


def _merged_permits(ctx: ReportContext) -> list[dict]:
    """Разрешения на строительство, сведения которых влиты в объект: записи
    extra.permits (кроме РНС на другой участок — merged False) и
    extra.permit_extract (первый влитый РНС), без повторов по номеру."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    rows = [p for p in (extra.get("permits") or []) if isinstance(p, dict) and p.get("merged", True)]
    pe = extra.get("permit_extract")
    if isinstance(pe, dict) and pe:
        no = str(pe.get("permit_number") or "").strip()
        if not any(no and str(p.get("permit_number") or "").strip() == no for p in rows):
            rows.append(pe)
    return rows


def town_one_side_cards(ctx: ReportContext, site_dir=None) -> list[dict]:
    """Карточки «Проверки данных»: объект площадки и разрешение на
    строительство, сведения которого в него влиты (тот же № РНС или кадастр;
    единственный объект площадки — он), а пункт внутри города федерального
    значения назван только у одного из двух адресов (sanitize_records.
    town_named_one_side) — карточка раздела «Объект» с reason sanitize_records.
    TOWN_ONE_SIDE_DOUBT («пункт «…» назван только у одного адреса — проверьте,
    одна ли это площадка»); value — оба адреса. Одна карточка на (объект,
    пункт). Адреса совпадают, пункт назван у обоих или ни у одного, адрес без
    города федерального значения — карточки нет. ctx не меняется."""
    from ecodoc.core.sanitize_records import TOWN_ONE_SIDE_DOUBT, town_named_one_side
    objs = list(getattr(ctx, "objects", None) or [])
    out: list[dict] = []
    seen: set[tuple[int, str]] = set()
    for p in _merged_permits(ctx):
        addr = str(p.get("address") or "").strip()
        if not addr:
            continue
        no = str(p.get("permit_number") or "").strip()
        cad = str(p.get("cadastral") or "").strip()
        targets = [i for i, o in enumerate(objs)
                   if (no and str(getattr(o, "permit_number", "") or "").strip() == no)
                   or (cad and str(getattr(o, "cadastral", "") or "").strip() == cad)]
        if not targets and len(objs) == 1:
            targets = [0]
        for i in targets:
            o = objs[i]
            cur = str(getattr(o, "address", "") or "").strip()
            town = town_named_one_side(cur, addr) if cur else ""
            if not town or (i, town) in seen:
                continue
            seen.add((i, town))
            code = str(getattr(o, "code", "") or "").strip()
            label = (f"объект {code}" if code else
                     f"объект «{str(getattr(o, 'name', '') or getattr(o, 'cadastral', '') or '—')[:60]}»")
            file = str(p.get("src") or "").strip()
            doc = ""
            if file and site_dir:
                try:
                    from ecodoc.intake import sources
                    doc = sources.sha_by_name(site_dir, file)
                except Exception:                   # noqa: BLE001 — нет реестра — без ссылки на документ
                    doc = ""
            out.append({"kind": SITE_TOWN_ONE_SIDE, "label": label,
                        "value": f"адрес объекта «{cur}»; в разрешении на строительство"
                                 + (f" № {no}" if no else "") + f" — «{addr}»",
                        "reason": TOWN_ONE_SIDE_DOUBT.format(town=town)
                                  + "; сведения разрешения внесены в этот объект как в одну площадку",
                        "suggest": "сверьте адреса во вкладке ОБЪЕКТ",
                        "file": file, "doc": doc, "page": 0, "image": "",
                        "fix": {"type": "tab", "tab": "obj", "path": f"objects[{i}].address"}})
    return out


def _issue_totals(cats: dict) -> dict:
    """Счёт карточек по разделам: информационные пометки (info) не считаются."""
    totals = {k: sum(1 for it in v if not (isinstance(it, dict) and it.get("info"))) for k, v in cats.items()}
    totals["all"] = sum(totals.values())
    return totals


def data_issues(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> dict:
    from ecodoc.core import fkko, sanitize
    from ecodoc.core import sanitize_records as recs
    from ecodoc.core.waste_agg import act_period, norm_fkko
    from ecodoc.intake import candidates, crosscheck, sources
    cats: dict[str, list] = {k: [] for k in ("Отходы", "Выбросы", "Сбросы", "Объект", "Организация")}
    docs = sources.load(site_dir).get("docs") or {}
    store = candidates.Store(site_dir)

    def img(doc, page):
        return _image_url(org, site, doc, page) if (doc in docs and str(page) in
                                                    ((docs.get(doc) or {}).get("images") or {})) else ""

    # 0) Х-55: следы ошибки записи масс прежних версий — записи актов из ключа
    #    кандидата (предложить удалить) и массы «первым числом экспоненты»
    #    (предложить значение документа). Считается до сведения кандидатов.
    phantom_idx: set[int] = set()
    legacy_keys: set[str] = set()
    try:
        for g in acts_from_candidate_key(ctx, store.items):
            a, c, twin, n = g["act"], g["cand"], g["twin"], g["count"]
            phantom_idx.update(g["indexes"])
            mass = _plain_num(a.mass)
            cdoc, cpage = (c.doc, c.page) if c is not None else ("", 0)
            cats["Отходы"].append({
                "kind": "act_from_key",
                "label": f"акт {fkko.fmt(a.fkko_code)} без названия отхода — {mass} т" + (f" × {n}" if n > 1 else ""),
                "value": f"дата «{a.date}», получатель «{a.receiver or '—'}»",
                "reason": (f"{LEGACY_WRITE}: запись акта без названия отхода и периода, дата — цифры без точек; "
                           "её завёл не документ, а найденное значение «масса акта»"
                           + (f" (из «{c.file}»" + (f", л. {c.page}" if c.page else "") + ")"
                              if c is not None and c.file else "")
                           + (f". Настоящий акт этого отхода за тот же период в базе есть: «{twin.date}», "
                              f"{_plain_num(twin.mass)} т" if twin is not None else
                              ". Настоящего акта этого отхода за тот же период в базе нет — после удаления "
                              "внесите акт по документу")
                           + (f". Сейчас запись добавляет в движение отходов {_plain_num(Decimal(str(a.mass)) * n)} т"
                              if crosscheck._as_decimal(a.mass) else "")),
                "suggest": "удалить запись" + (f" ({n})" if n > 1 else ""),
                "file": c.file if c is not None else "", "doc": cdoc, "page": cpage, "image": img(cdoc, cpage),
                "fix": {"type": "drop", "collection": "waste_acts", "count": n,
                        "match": {"fkko_code": a.fkko_code, "date": a.date, "receiver": a.receiver, "mass": mass},
                        "paths": [f"waste_acts[{i}]" for i in g["indexes"]]}})
        for m in masses_written_by_exponent(ctx, store.items, phantom_idx):
            c, key = m["cand"], m["key"]
            _coll, _sel, attr = candidates.parse_key(key)
            unit = "м³" if attr == "volume_m3" else "т"
            x, y = _plain_num(m["doc_value"]), _plain_num(m["base_value"])
            legacy_keys.add(key)
            legacy_keys.update(m["also"])
            act = ctx.waste_acts[m["index"]] if m["index"] is not None else None
            cats.setdefault(_section_of(key), []).append({
                "kind": "mass_notation", "label": c.label or key,
                "value": f"в документе {x} {unit}, в базе {y} {unit}",
                "reason": (f"в документе {x}, в базе {y} — похоже на ошибку записи прежних версий программы: "
                           "круглые и очень малые массы записывались первым числом своей "
                           "экспоненциальной записи (350 → 3.5; 0.0000009 → 9). Сверьте с документом и "
                           "возьмите его значение"),
                "suggest": f"{x} {unit}", "file": c.file, "doc": c.doc, "page": c.page, "image": img(c.doc, c.page),
                # отходы и вещества — кнопкой «Взять» (запись через кандидата); масса
                # акта — по адресу записи (ключ акта содержит массу документа).
                # expect — что стояло в записи при проверке (код и прежнее
                # значение): адрес — номер строки, а база после проверки могла
                # измениться; окно сверяет запись перед тем, как писать
                "fix": ({"type": "input", "key": key, "path": m["path"],
                         "options": [{"value": x, "label": "как в документе"}],
                         "expect": {"fkko_code": act.fkko_code, "value": y}} if act is not None else
                        {"type": "decide", "key": key, "path": m["path"],
                         "options": [{"value": x, "label": c.file or "документ"}]})})
    except Exception as e:                          # noqa: BLE001 — диагностика, не остановка
        cats["Отходы"].append({"kind": "check_failed", "label": "следы ошибки записи масс", "value": "",
                               "reason": f"проверка не выполнена: {e}", "suggest": "",
                               "file": "", "doc": "", "page": 0, "image": "",
                               "fix": {"type": "tab", "tab": "intake"}})

    # 1) не прочитанные файлы — во все категории попадать не должны: одна запись «Объект»
    im = intake_map(ctx, site_dir, org, site)
    for d in im["docs"]:
        if d["status"] == "unread":
            cats["Объект"].append({"kind": "unread", "label": d["file"], "value": "",
                                   "reason": d["reason"], "suggest": "", "file": d["file"],
                                   "doc": d["doc"], "page": 0, "image": "",
                                   "fix": {"type": "tab", "tab": "intake"}})
    # 1а) ПЛ-45: новый юридический адрес из более свежих документов — один
    #      вопрос с датами и источниками (тогда сводная позиция кандидатов адреса
    #      ниже не нужна: тот же выбор)
    try:
        addr_items = org_address_issues(ctx, site_dir, org, site)
    except Exception as e:                          # noqa: BLE001 — диагностика, не остановка
        addr_items = [{"kind": "check_failed", "label": "org_address_issues", "value": "",
                       "reason": f"проверка не выполнена: {e}", "suggest": "",
                       "file": "", "doc": "", "page": 0, "image": "",
                       "fix": {"type": "tab", "tab": "org"}}]
    cats["Организация"] += addr_items
    if any(i.get("kind") == ADDRESS_CHANGED for i in addr_items):
        legacy_keys.add("organization.address")
    # 2) неподтверждённые/спорные кандидаты
    base_codes = {norm_fkko(w.fkko_code) for w in ctx.wastes} | \
                 {norm_fkko(a.fkko_code) for a in ctx.waste_acts}
    for g in crosscheck.group(store.items, ctx):
        if g.key in legacy_keys:
            continue                    # показано выше позицией «масса записана с ошибкой» (Х-55) / ПЛ-45
        # сомнения по отходам, которых нет в базе и нет в каталоге ФККО
        # (шум распознавания) — не «проблемы исходников» (эколог 08.09)
        _coll, _sel, _attr = candidates.parse_key(g.key)
        if _coll in ("wastes", "waste_acts") and _sel.get("fkko"):
            _code = norm_fkko(_sel["fkko"])
            if _code not in base_codes and not sanitize.check_waste(_code).ok:
                continue
        if not g.is_question and g.current:
            continue
        sec = _section_of(g.key)
        vals = g.values or []
        first = vals[0] if vals else {}
        doc = (first.get("docs") or [""])[0] if isinstance(first.get("docs"), list) else ""
        page = (first.get("pages") or [0])[0] if isinstance(first.get("pages"), list) else 0
        cats.setdefault(sec, []).append({
            "kind": "doubt", "label": g.label, "value": " / ".join(str(v.get("value")) for v in vals[:3]),
            "reason": g.hint or ("разные значения в документах" if g.is_question else "ждёт подтверждения"),
            "suggest": str(first.get("value", "")), "file": "", "doc": doc, "page": page,
            "image": img(doc, page),
            "fix": {"type": "decide", "key": g.key,
                    "options": [{"value": str(v.get("value")), "label": ", ".join(v.get("docs") or [])[:60]}
                                for v in vals[:4]]}})
    # 3) отходы: коды не из ФККО, акты без периода, неправдоподобные т/м³, лицензии
    for r in fkko.check_context(ctx):
        if r["ok"] and not r.get("name_mismatch"):
            continue
        sug = (r.get("suggest") or [])
        # объект Б: штукатурке 8 24 911… предлагались «отходы силоса»
        # 1 14 211… — подсказка только внутри группы (3, затем 2 знака)
        code3 = str(r["code"] or "")[:3]
        sug = ([s for s in sug if str(s.get("code", "")).startswith(code3)]
               or [s for s in sug if str(s.get("code", "")).startswith(code3[:2])])
        cats["Отходы"].append({
            "kind": "bad_code", "label": f"{fkko.fmt(r['code'])} {r['our_name'] or ''}"[:80],
            "value": r["code"], "reason": r["problem"] or r["note"] or "наименование расходится с каталогом",
            "suggest": (sug[0]["code_fmt"] + " " + sug[0]["name"][:50]) if sug else "",
            "file": "", "doc": "", "page": 0, "image": "",
            "fix": {"type": "replace", "key": r["code"],
                    "options": [{"value": s["code"], "label": f"{s['code_fmt']} {s['name'][:50]}"} for s in sug]}})
    for i, a in enumerate(ctx.waste_acts):
        if i in phantom_idx:
            continue                    # запись из ключа кандидата: её предлагают удалить, а не дополнять (Х-55)
        y, q, mo = act_period(a)
        f, doc, page = _act_source(store.items, a)
        label = f"акт {fkko.fmt(a.fkko_code)} {(a.name or '')[:30]} — {a.mass} т"
        akey = candidates.act_key(a.fkko_code, a.date, a.receiver, a.mass)
        if not y:
            cats["Отходы"].append({
                "kind": "missing_period", "label": label, "value": a.date or "",
                "reason": "период акта не распознан — без него масса не попадает в разбивку "
                          "и годовые формы", "suggest": "",
                "file": f, "doc": doc, "page": page, "image": img(doc, page),
                "fix": {"type": "input", "key": akey + ".date", "path": f"waste_acts[{i}].date",
                        "placeholder": "15.03.2025 / 3 кв 2025 / март 2025"}})
        prob = recs.act_plausibility_problem(a)
        if prob:
            cats["Отходы"].append({
                "kind": "implausible", "label": label, "value": f"{a.mass} т / {a.volume_m3} м³",
                "reason": prob, "suggest": "", "file": f, "doc": doc, "page": page,
                "image": img(doc, page),
                "fix": {"type": "tab", "tab": "waste", "path": f"waste_acts[{i}].mass"}})
        for fld in ("license", "carrier_license"):
            lp = recs.license_problem(getattr(a, fld))
            if lp:
                cats["Отходы"].append({
                    "kind": "license", "label": label, "value": getattr(a, fld), "reason": lp,
                    "suggest": "", "file": f, "doc": doc, "page": page, "image": img(doc, page),
                    "fix": {"type": "input", "key": akey + "." + fld,
                            "path": f"waste_acts[{i}].{fld}", "placeholder": "№ лицензии, дата"}})
    # П4-25 / Х-299: масса движения отхода, записанная ИИ-строкой документа-акта
    # прежними версиями (старые базы), — карточка с кнопкой «снять значение»;
    # ПЛ-90 шаг 2: грунт по изысканиям «опасная» / «чрезвычайно опасная» рядом
    # с отходом грунта V класса — предупреждение. База не меняется
    for fn, what in ((lambda: [it for _i, it in ai_act_waste_cards(ctx, store.items, site_dir, img)],
                      "масса движения из акта от ИИ"),
                     (lambda: soil_survey_cards(ctx, site_dir, img), "грунт по изысканиям")):
        try:
            cats["Отходы"] += fn()
        except Exception as e:                      # noqa: BLE001 — диагностика, не остановка
            cats["Отходы"].append({"kind": "check_failed", "label": what, "value": "",
                                   "reason": f"проверка не выполнена: {e}", "suggest": "",
                                   "file": "", "doc": "", "page": 0, "image": "",
                                   "fix": {"type": "tab", "tab": "waste"}})
    # нормативы из ООС: эксплуатационные отходы ждут решения; акты с
    # плотностью, далёкой от ООС (т/м³), — под вопросом
    try:
        from ecodoc.ai.analyzer import oos_norm_for
        oos = [x for x in ((ctx.extra or {}).get("oos_wastes") or []) if isinstance(x, dict)]
    except Exception:
        oos, oos_norm_for = [], None
    for i, x in enumerate(oos):
        if x.get("stage") == "эксплуатация" and not x.get("decision"):
            # имя файла — тем же правилом хвоста источника, что у остальных
            # карточек: «ООС.pdf (таблицы)» → «ООС.pdf» (волна ЗП-9, М7-38: резалось
            # только «(лист…», карточка строки таблиц ООС оставалась без документа)
            f = _src_file_page(str(x.get("src") or ""))[0]
            cats["Отходы"].append({
                "kind": "oos_stage", "label": f"{fkko.fmt(x.get('fkko', ''))} {x.get('name', '')}",
                "value": f"{x.get('mass_t') or '—'} т / {x.get('volume_m3') or '—'} м³",
                "reason": "эксплуатационный отход из ООС — уточните, добавлять ли его в перечень "
                          "(основа перечня — строительные отходы ООС)",
                "suggest": "", "file": f, "doc": sources.sha_by_name(site_dir, f) if f else "",
                "page": 0, "image": "",
                "fix": {"type": "tab", "tab": "waste", "path": f"extra.oos_wastes[{i}].decision"}})
    # Волна ЗП-7 (умолчание В-006 п. 11, подтверждено 26.11.2026: база — акт,
    # расхождение подсвечивать): расхождение — плотности акта и ООС, округлённые
    # до точности формы АКТЫ (0,01 т/м³), различаются — одно правило с матрицей
    # периодов и окном (core/waste_table.density_level); до порога доли
    # (waste_table.DENSITY_GROSS_SHARE) — сомнение «плотность ≠ ООС (1,75 /
    # 1,60)», свыше — «проверьте массу или объём», как прежде. Было: только
    # свыше 30 % (акт 350 т / 200 м³ = 1,75 при 1,60 по ООС не показывался)
    if oos_norm_for is not None:
        from ecodoc.core import waste_table
        share = _plain_num(waste_table.DENSITY_GROSS_SHARE * 100)
        for i, a in enumerate(ctx.waste_acts):
            norm = oos_norm_for(ctx, a.fkko_code)
            if not norm or not norm.get("density"):
                continue
            try:
                m, v, d0 = Decimal(str(a.mass)), Decimal(str(a.volume_m3)), Decimal(str(norm["density"]))
            except Exception:
                continue
            if m <= 0 or v <= 0 or d0 <= 0:
                continue
            dens = m / v
            level = waste_table.density_level(dens, d0)
            if not level:
                continue
            f, doc, page = _act_source(store.items, a)
            d_act = str(waste_table.density_round(dens)).replace('.', ',')
            d_oos = str(waste_table.density_round(d0)).replace('.', ',')
            pair = f"{d_act} / {d_oos}"
            if level == waste_table.DENSITY_GROSS:
                reason = (f"плотность по акту отличается от ООС ({norm['density']} т/м³) "
                          f"более чем на {share} % — проверьте массу или объём")
            else:
                reason = (f"плотность ≠ ООС ({pair}) — сомнение: плотность по акту (масса / объём) "
                          "и по ООС, т/м³ с точностью формы 0,00, не совпадают; база — акт, "
                          "проверьте массу и объём акта")
            # плотности акта и ООС — отдельными полями (строки, как в тексте
            # карточки «плотность ≠ ООС (3,50 / 1,60)») у обоих уровней: окно
            # ставит пару у графы «Плотн.» и при грубом расхождении, где в
            # reason пары нет (волна ЗП-9, М7-49)
            cats["Отходы"].append({
                "kind": "density_oos", "level": level, "density_act": d_act, "density_oos": d_oos,
                "label": f"акт {a.date or 'без даты'} · {fkko.fmt(a.fkko_code)} {a.name}",
                "value": f"{a.mass} т / {a.volume_m3} м³ = {dens.quantize(Decimal('0.001'))} т/м³",
                "reason": reason, "suggest": "",
                "file": f, "doc": doc, "page": page, "image": img(doc, page),
                "fix": {"type": "tab", "tab": "waste", "path": f"waste_acts[{i}].mass"}})
    # П14 (этап 1): протокол на другое лицо, два пакета протоколов с одним
    # составом, акт ↔ норматив ООС под другим кодом, код ООС ≠ код протокола,
    # техника ООС ≠ ПОС — каждое с файлом/листом и подсказкой; сбой любой
    # проверки не рушит «Проверку данных»
    for fn, sec in ((protocol_customer_issues, "Отходы"), (protocol_twin_issues, "Отходы"),
                    (crosscheck_issues, "Отходы"), (oos_code_conflict_issues, "Отходы"),
                    (oos_doubt_issues, "Отходы"), (machinery_brand_issues, "Выбросы"),
                    (machinery_issues, "Выбросы"), (air_request_issues, "Выбросы")):
        try:
            cats[sec] += fn(ctx, site_dir, org, site)
        except Exception as e:                      # noqa: BLE001 — диагностика, не остановка
            cats[sec].append({"kind": "check_failed", "label": fn.__name__, "value": "",
                              "reason": f"проверка не выполнена: {e}", "suggest": "",
                              "file": "", "doc": "", "page": 0, "image": "",
                              "fix": {"type": "tab", "tab": "intake"}})
    for r in recs.check_passports(ctx):
        if not r["problems"]:
            continue
        cats["Отходы"].append({
            "kind": "passport_source", "label": f"паспорт {r['fkko_fmt']} {r['name'][:40]}",
            "value": r["src"], "reason": "; ".join(r["problems"]), "suggest": "",
            "file": r["src"], "doc": "", "page": 0, "image": "",
            "fix": {"type": "clean", "only": "passports"} if not r["src_ok"] else {"type": "tab", "tab": "waste"}})
    # 4а) ЗП3-13: вещества, испорченные прежним автоприёмом (фон / доли ПДК без
    #      кода, т/год проекта в лимите ВСВ, сток стройплощадки и коды воздуха
    #      в сбросах) — карточка с кнопкой окна; база не меняется
    dropped_pol: set[int] = set()
    try:
        for sec, i, item in ai_suspect_pollutant_cards(ctx, site_dir):
            cats[sec].append(item)
            if item["fix"]["type"] == "drop":
                dropped_pol.add(i)
    except Exception as e:                          # noqa: BLE001 — диагностика, не остановка
        cats["Выбросы"].append({"kind": "check_failed", "label": "испорченные вещества", "value": "",
                                "reason": f"проверка не выполнена: {e}", "suggest": "",
                                "file": "", "doc": "", "page": 0, "image": "",
                                "fix": {"type": "tab", "tab": "air"}})
    # 4) вещества: подозрительные/отклонённые по санитару
    aud = sanitize.audit_context(ctx)
    zero_notes: dict[str, str] | None = None
    for row in aud["pollutants"]:
        if row["ok"] and not row.get("suspect"):
            continue
        if row.get("index") in dropped_pol:
            continue                    # запись уже предложено удалить карточкой выше (ЗП3-13)
        sec = "Сбросы" if row["medium"] == "water" else "Выбросы"
        reason = row["reason"]
        if row["medium"] == "air" and _NO_MASS_REASON in str(reason or ""):
            # docs-F5-IN (ЗП-6): масса 0, потому что т/год ИЗАВ проекта
            # напечатан нулём при г/с > 0 и сводного нет — причина пересчёта,
            # а не общая «нет ни одной массы»
            if zero_notes is None:
                zero_notes = _air_zero_notes(ctx)
            note = zero_notes.get(row.get("norm_code") or sanitize.norm_code(row.get("code")) or "")
            if note:
                reason = str(reason).replace(_NO_MASS_REASON, note)
        cats[sec].append({
            "kind": "doubt", "label": f"{row['code'] or '—'} {row['name'][:50]}", "value": row.get("mass", ""),
            "reason": reason, "suggest": row.get("norm_code", ""), "file": "", "doc": "",
            "page": 0, "image": "",
            "fix": {"type": "clean", "only": "pollutants"} if not row["ok"] else
                   {"type": "tab", "tab": TAB_BY_SECTION[sec]}})
    # 5) объект и организация; ЗП3-13: объект-фантом из пересказа проектного
    #    документа (ЗП3-10) — карточка с кнопкой «Удалить объект» вместо общей
    #    «код не в формате НВОС»
    phantom_obj: set[int] = set()
    try:
        for i, item in phantom_object_cards(ctx, site_dir, img):
            phantom_obj.add(i)
            cats["Объект"].append(item)
    except Exception as e:                          # noqa: BLE001 — диагностика, не остановка
        cats["Объект"].append({"kind": "check_failed", "label": "объект-фантом", "value": "",
                               "reason": f"проверка не выполнена: {e}", "suggest": "",
                               "file": "", "doc": "", "page": 0, "image": "",
                               "fix": {"type": "tab", "tab": "obj"}})
    for oi, ob in enumerate(aud.get("objects") or []):
        if oi in phantom_obj:
            continue                    # объект уже показан карточкой фантома (ЗП3-13)
        if ob.get("problem") == recs.UNREGISTERED_OBJECT_NOTE:
            # П4-9: стройка до постановки на учёт — пометка (info), не проблема
            o = ctx.objects[oi] if oi < len(ctx.objects) else None
            name = str(ob.get("name") or "").strip()
            cad = str(getattr(o, "cadastral", "") or "").strip()
            cats["Объект"].append({
                "kind": OBJECT_NOTE, "info": True,
                "label": name or (f"участок {cad}" if cad else "объект без кода НВОС"),
                "value": str(getattr(o, "address", "") or "").strip(),
                "reason": ob["problem"], "suggest": "заявка о постановке на учёт",
                "file": "", "doc": "", "page": 0, "image": "",
                "fix": {"type": "tab", "tab": "dev", "form": "nvos-application"}})
        elif ob.get("problem"):
            cats["Объект"].append({"kind": "object_code", "label": ob["code"], "value": ob.get("name", ""),
                                   "reason": ob["problem"], "suggest": "", "file": "", "doc": "",
                                   "page": 0, "image": "", "fix": {"type": "tab", "tab": "obj"}})
    # 5а) уровень экологического надзора: ручной ввод, код объекта и орган,
    #      выдавший выписку, дают разные уровни (умолчание В-006 п. 4,
    #      подтверждено 26.11.2026: уровень — по коду, расхождение — в «Проверке
    #      данных»; ручной ввод не меняется) — строки pek_program.
    #      supervision_conflicts, по карточке на строку
    try:
        cats["Объект"] += supervision_cards(ctx)
    except Exception as e:                          # noqa: BLE001 — диагностика, не остановка
        cats["Объект"].append({"kind": "check_failed", "label": "уровень надзора", "value": "",
                               "reason": f"проверка не выполнена: {e}", "suggest": "",
                               "file": "", "doc": "", "page": 0, "image": "",
                               "fix": {"type": "tab", "tab": "dev", "form": "pek-program"}})
    # 5б) пункт внутри города федерального значения назван только у одного из
    #     адресов объекта и влитого в него разрешения — та же строка, что в
    #     отчёте приёма (волна ЗП-9; слияние площадок остаётся)
    try:
        cats["Объект"] += town_one_side_cards(ctx, site_dir)
    except Exception as e:                          # noqa: BLE001 — диагностика, не остановка
        cats["Объект"].append({"kind": "check_failed", "label": "адреса площадки", "value": "",
                               "reason": f"проверка не выполнена: {e}", "suggest": "",
                               "file": "", "doc": "", "page": 0, "image": "",
                               "fix": {"type": "tab", "tab": "obj"}})
    for row in foreign_docs(ctx, site_dir):
        cats["Объект"].append({
            "kind": "foreign_doc", "label": row["file"], "value": row["cadastral"],
            "reason": f"кадастровый номер {row['cadastral']} не совпадает с участком площадки "
                      f"({row['ours']}) — возможно, чужой документ",
            "suggest": "удалить в ЗАГРУЗКЕ", "file": row["file"], "doc": row["doc"],
            "page": 0, "image": "", "fix": {"type": "tab", "tab": "intake"}})
    if not ctx.period.year:
        cats["Объект"].append({"kind": "doubt", "label": "Отчётный год", "value": "",
                               "reason": "не указан — без него не собирается ни одна годовая форма",
                               "suggest": "", "file": "", "doc": "", "page": 0, "image": "",
                               "fix": {"type": "input", "key": "period.year", "path": "period.year",
                                       "placeholder": "2025"}})
    orgp = (aud.get("organization") or {}).get("short_name_problem")
    if orgp:
        cats["Организация"].append({"kind": "short_name", "label": "Краткое наименование",
                                    "value": ctx.organization.short_name, "reason": orgp,
                                    "suggest": aud["organization"].get("short_name_suggest", ""),
                                    "file": "", "doc": "", "page": 0, "image": "",
                                    "fix": {"type": "input", "key": "organization.short_name",
                                            "path": "organization.short_name",
                                            "options": [{"value": aud["organization"].get("short_name_suggest", ""),
                                                         "label": "предложение"}]}})
    # ФИО руководителя в карточке в родительном падеже — одна карточка (то же
    # правило падежа, что у грифа и подписей документов; волна ЗП-9)
    try:
        cats["Организация"] += director_case_cards(ctx)
    except Exception as e:                          # noqa: BLE001 — диагностика, не остановка
        cats["Организация"].append({"kind": "check_failed", "label": "падеж ФИО руководителя", "value": "",
                                    "reason": f"проверка не выполнена: {e}", "suggest": "",
                                    "file": "", "doc": "", "page": 0, "image": "",
                                    "fix": {"type": "tab", "tab": "org"}})
    # П4-9: информационные пометки (info — объект до постановки на учёт) в
    # разделе видны, но в счёт не идут
    return {"categories": cats, "totals": _issue_totals(cats)}


# ── П14: сверки между документами (этап 1, зона B1) ────────────────────
_CUSTOMER_BLOCK = re.compile(r"сведени\w*\s*[о0]\s*заказчик\w*[^\n]{0,30}?[:;]?(?P<blk>.{0,900})", re.I | re.S)
_ORG_WITH_INN = re.compile(
    r"(?P<opf>ООО|ЗАО|АО|ОАО|ПАО|ИП|000|OOO|3АО)\s*[«\"“]?\s*(?P<name>[^»\"”(\n]{2,60}?)\s*[»\"”]?\s*"
    r"\((?P<par>[^)]{0,300}?)\)", re.I | re.S)
_INN_ANY = re.compile(r"(?:ИНН|ИHH|HHH|AHH|AHA|WINE)\s*[:]?\s*(\d{10}|\d{12})")
# «ООО "Лаборатория" (…) для ООО "Заказчик" (…)»: заказчик — организация после
# «для» (OCR: «ana», «лля»); имя до закрывающей кавычки, скобки или индекса
_CUSTOMER_FOR = re.compile(
    r"(?:для|ana|лля|дя)\s+(?P<opf>ООО|OOO|000|ЗАО|3АО|АО|ОАО|ПАО|ИП)\s*[«\"“”]\s*"
    r"(?P<name>[^»\"”“\n(]{2,40}?)\s*(?:[»\"”“]|\s\(|\s\d{6}\b)", re.I)
_PROTOCOL_KINDS = ("protocol_kha", "biotest")


def _same_org(a: str, b: str) -> bool:
    """Ключи организаций совпадают с поправкой на OCR («ромаш1а» ↔
    «ромашка»): равны, один внутри другого или схожесть ≥ 0,8."""
    if not a or not b:
        return False
    if a == b or (len(a) >= 6 and len(b) >= 6 and (a in b or b in a)):
        return True
    from difflib import SequenceMatcher
    return len(a) >= 6 and SequenceMatcher(None, a, b).ratio() >= 0.8


def _org_key(name) -> str:
    s = str(name or "").lower().replace("ё", "е")
    s = re.sub(r"общество\s+с\s+ограниченной\s+ответственностью|закрытое\s+акционерное\s+общество|"
               r"акционерное\s+общество|индивидуальный\s+предприниматель|\b(ооо|зао|оао|пао|ао|ип)\b",
               " ", s)
    return re.sub(r"[^а-яa-z0-9]+", "", s)


# ПЛ-45: адрес организации в скобках блока заказчика — до ИНН (OCR: «HHH», «AHH»)
_INN_MARK = re.compile(r"(?:ИНН|ИHH|HHH|AHH|AHA|WINE)(?![а-яa-z])", re.I)
# подписи граф бланка, вклеенные распознаванием в текст скобок («наименование
# юридического лица, юридический адрес, ИНН, ОГРН»)
_FORM_LABEL = re.compile(r"наименов\w*\s+юри\w*\s+\S+|юри\w*\s+адрес\w*[,\s]*(?:ИНН|HHH|AHH)?[,\s]*(?:ОГРН)?",
                         re.I)


def _customer_address(par: str) -> str:
    """Адрес организации из текста её скобок в блоке заказчика: до «ИНН»
    (или до закрывающей скобки), без подписей граф бланка. Пусто — в тексте
    нет и цифр, и слов адреса."""
    t = str(par or "")
    m = _INN_MARK.search(t)
    if m:
        t = t[:m.start()]
    close = t.find(")")
    if close >= 0:
        t = t[:close]
    t = _FORM_LABEL.sub(" ", t.lstrip(" \t\n«»\"“”("))
    t = re.sub(r"\s+", " ", t).strip(" ,.;:«»\"“”(")
    if len(t) < 10 or not re.search(r"\d", t) or len(re.findall(r"[а-яёa-z]", t, re.I)) < 6:
        return ""
    return t


def protocol_customer(text: str, with_address: bool = False) -> dict:
    """Заказчик протокола лаборатории по блоку «Сведения о заказчике»:
    {name, inn}. У лаборатории-посредника блок — «ООО "Лаборатория" (… ИНН
    лаборатории …) для ООО "Заказчик" (… ИНН заказчика …)»: заказчик — последняя организация с
    ИНН в блоке (первая — лаборатория-посредник). Пусто — блока нет.

    with_address (ПЛ-45) — ещё и address: текст в скобках ЭТОЙ организации до
    «ИНН» (адрес лаборатории-посредника сюда не попадает); не прочитан — ""."""
    m = _CUSTOMER_BLOCK.search(text or "")
    if not m:
        return {}
    blk = m.group("blk")
    cut = re.search(r"контактн\w+\s+данн|конча\w+\s+\w+\s+данн|объект\w*\s+исслед|место\s+образован|"
                    r"фактическ\w+\s+адрес", blk, re.I)
    if cut:
        blk = blk[:cut.start() + 1]
    fm = _CUSTOMER_FOR.search(blk)
    if fm:
        opf = {"000": "ООО", "OOO": "ООО", "3АО": "ЗАО"}.get(fm.group("opf"), fm.group("opf").upper())
        name = re.sub(r"\s+", " ", fm.group("name")).strip(" «»\"“”,")
        im = _INN_ANY.search(blk[fm.end():fm.end() + 400])
        if re.search(r"[а-яёa-z]", name, re.I):
            out = {"name": f"{opf} «{name}»", "inn": im.group(1) if im else ""}
            if with_address:
                # текст сразу за наименованием: «(198510, г. Санкт-Петербург, …, ИНН …»
                # (шаблон наименования мог съесть « (» или индекс — берём от конца имени)
                out["address"] = _customer_address(blk[fm.end("name"):fm.end("name") + 400])
            return out
    orgs = []
    for om in _ORG_WITH_INN.finditer(blk):
        im = _INN_ANY.search(om.group("par"))
        opf = {"000": "ООО", "OOO": "ООО", "3АО": "ЗАО"}.get(om.group("opf"), om.group("opf").upper())
        name = re.sub(r"\s+", " ", om.group("name")).strip(" «»\"“”")
        org = {"name": f"{opf} «{name}»", "inn": im.group(1) if im else ""}
        if with_address:
            org["address"] = _customer_address(om.group("par"))
        orgs.append(org)
    if not orgs:
        return {}
    with_inn = [o for o in orgs if o["inn"]]
    return (with_inn or orgs)[-1]


def protocol_customer_issues(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> list[dict]:
    """«Протокол выписан на другое лицо»: заказчик протокола (по ИНН, иначе по
    наименованию) ≠ наша организация — одна позиция на файл, с листом.
    Объект Б: пакет протоколов лаборатории Л № N1/N2 «для ООО «Заказчик»» лежит
    в площадке другой организации (СР-СОСТ D1; вопрос В-006 п. 22)."""
    from ecodoc.intake import sources, textcache
    our_inn = re.sub(r"\D", "", str(ctx.organization.inn or ""))
    our_names = {_org_key(ctx.organization.name), _org_key(ctx.organization.short_name)} - {""}
    if not our_inn and not our_names:
        return []
    out: list[dict] = []
    docs = sources.load(site_dir).get("docs") or {}
    for sha, rec in docs.items():
        if rec.get("doc_type") not in _PROTOCOL_KINDS:
            continue
        doc = textcache.load(site_dir, sha)
        if doc is None:
            continue
        for pno, page in enumerate(doc.pages, start=1):
            cust = protocol_customer(page)
            if not cust:
                continue
            inn, key = cust.get("inn", ""), _org_key(cust.get("name"))
            if inn and our_inn:
                if inn == our_inn:
                    break
                reason = (f"протокол выписан на другое лицо: заказчик {cust['name']} (ИНН {inn}) ≠ "
                          f"организация {ctx.organization.short_name or ctx.organization.name} (ИНН {our_inn})")
            elif key and our_names and len(key) >= 5 and not any(_same_org(key, n) for n in our_names):
                reason = (f"протокол выписан на другое лицо (по наименованию): заказчик {cust['name']} ≠ "
                          f"организация {ctx.organization.short_name or ctx.organization.name}")
            else:
                break
            file = str(rec.get("file") or doc.path.name)
            out.append({"kind": "protocol_customer", "label": file, "value": cust["name"],
                        "reason": reason + f" (лист {pno})",
                        "suggest": "исключить файл в ЗАГРУЗКЕ или подтвердить, что протоколы "
                                   "относятся к площадке; в документы организации чужую серию не печатать",
                        "file": file, "doc": sha, "page": pno,
                        "image": _image_url(org, site, sha, pno) if str(pno) in ((rec.get("images") or {})) else "",
                        "fix": {"type": "tab", "tab": "intake"}})
            break
    return out


# ── ПЛ-45 (сверка P1-9; волна ЗП-2, зона B9): новый юридический адрес ────
# Объекты А и В (прогон 6): в карточке — адрес, устаревший с даты записи
# ЕГРЮЛ (лист записи: индекс, ул. Озёрная, д. 2), а рядом с ИНН организации в
# протоколах лаборатории Л следующего года стоит новый адрес (14 и 13
# кандидатов, все отклонены гейтом лабораторного документа — и правильно: в
# карточку молча не идут). «Проверка данных» об этом молчала. Теперь — ОДИН
# вопрос с датами и источниками; выбор пишет crosscheck.decide, «оставить» —
# помнится (extra.org_decisions) до более свежего документа.
ADDRESS_CHANGED = "address_changed"
ORG_DECISIONS_KEY = "org_decisions"
_LAT2CYR = str.maketrans("aeopcxykmhtbAEOPCXYKMHTB", "аеорсхукмнтвАЕОРСХУКМНТВ")
_ADDR_TYPE = re.compile(r"(?<![а-я])(?:ул|улица|пр-кт|просп|проспект|пр|наб|набережная|пер|переулок|ш|шоссе|"
                        r"б-р|бульвар|пл|площадь|проезд|линия|аллея|тупик|дорога)(?![а-я])\.?")
_ADDR_HOUSE = re.compile(r"(?<![а-я])(?:д|дом)\.?\s*№?\s*(\d{1,4})")
_ADDR_INDEX = re.compile(r"(?<!\d)(\d{6})(?!\d)")
_DATE_RX = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)")


def _addr_parts(addr) -> tuple[str, str, str]:
    """(индекс, основа названия улицы, номер дома) адреса. Регистр, «ул.» /
    «улица», латинские двойники букв (OCR: «литера A») не важны; основа улицы —
    буквы части адреса с типом улицы (или части перед «д. N»)."""
    s = str(addr or "").translate(_LAT2CYR).lower().replace("ё", "е")
    ix = _ADDR_INDEX.search(s)
    hm = _ADDR_HOUSE.search(s)
    parts = [p for p in re.split(r"[,;]", s) if p.strip()]
    street_part = next((p for p in parts if _ADDR_TYPE.search(p) and not _ADDR_HOUSE.match(p.strip())), "")
    if not street_part and hm:
        for i, p in enumerate(parts):
            h = _ADDR_HOUSE.search(p)
            if not h:
                continue
            before = p[:h.start()]
            street_part = before if re.search(r"[а-я]{4}", before) else (parts[i - 1] if i else "")
            break
    letters = "".join(re.findall(r"[а-я]+", _ADDR_TYPE.sub(" ", street_part)))
    return (ix.group(1) if ix else ""), letters[:12], (hm.group(1) if hm else "")


def _similar_street(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a[:7] == b[:7]:
        return True
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a[:10], b[:10]).ratio() >= 0.8


def same_address(a, b) -> bool | None:
    """Один ли это адрес (ПЛ-45): улица и дом заданы у обоих — по ним (индекс
    мог быть прочитан с ошибкой); иначе по почтовому индексу; иначе по
    улице. None — сравнить не по чему."""
    ia, sa, ha = _addr_parts(a)
    ib, sb, hb = _addr_parts(b)
    if sa and sb and ha and hb:
        return _similar_street(sa, sb) and ha == hb
    if ia and ib:
        return ia == ib
    if sa and sb:
        return _similar_street(sa, sb)
    return None


def _date_key(d) -> tuple:
    m = _DATE_RX.search(str(d or ""))
    return (int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else ()


def _lab_page_record(labs: list, file: str, page: int) -> dict | None:
    """Запись протокола extra.lab_results листа page файла file: лист внутри
    «(листы a–b)» записи, иначе ближайшая следующая запись не дальше 4 листов
    (блок заказчика — на первом листе протокола, таблица состава — дальше)."""
    best, best_d = None, 99
    for lab in labs:
        src = str(lab.get("_src") or "")
        if src.split(" (лист")[0] != file:
            continue
        nums = [int(x) for x in re.findall(r"\d+", src[len(file):])]
        if not nums:
            continue
        a, b = nums[0], nums[-1]
        if a <= page <= b:
            return lab
        if 0 <= a - page < best_d and a - page <= 4:
            best, best_d = lab, a - page
    return best


# Ревью ПЛ-45: кандидат адреса, отклонённый гейтом лабораторного документа, —
# свидетельство адреса ОРГАНИЗАЦИИ, только когда адрес стоит при ней. На
# листе протокола лаборатории Л два адреса: лаборатории («ООО "Лаборатория"
# (индекс, … ул. Заводская, д. 1, ИНН лаборатории)») и заказчика («для ООО
# "Заказчик" (индекс, … ул. Озёрная, д. 2, ИНН заказчика)»); раньше брался любой —
# и при верном адресе карточки адрес лаборатории (два протокола) предлагался
# «новым юридическим адресом». Принадлежность — по тексту листа (первый ИНН /
# ОГРН после адреса, без начала другой организации между ними), без текста —
# по реквизитам, прочитанным с того же листа (кандидаты ИНН / ОГРН /
# наименования): только наши — «ours», только чужие — «foreign», иначе — не
# известно.
_ID_LOW = re.compile(r"(?<![а-яa-z])(?P<kind>инн|ннн|анн|ана|winе|wine|огрнип|огрн)(?:\s*/\s*кпп)?\s*[:№]?\s*"
                     r"(?P<num>\d{10,15})(?!\d)")
_ORG_START_LOW = re.compile(r"(?<![а-я])(?:ооо|зао|оао|пао|ао|ип)\s*[«\"“'‘]|(?<![а-я])для\s+(?:ооо|зао|оао|пао|ао|ип)"
                            r"(?![а-я])|сведени[а-я]*\s+о\s+заказчик")
_ORG_ID_KEYS = ("organization.inn", "organization.ogrn", "organization.name", "organization.short_name")


def _norm_low(text) -> str:
    return str(text or "").translate(_LAT2CYR).lower().replace("ё", "е")


def _owner_by_text(page_text: str, address: str, our_inn: str, our_ogrn: str) -> str:
    """«ours» / «foreign» / "" — чей адрес на листе: у каждого вхождения адреса
    (индекс или основа улицы) первый ИНН/ОГРН после него в пределах 450 знаков;
    наш и между ними не начинается другая организация — «ours»; чужой или
    «… для ООО …» между ними — «foreign»; адрес не найден или реквизита за ним
    нет — ""."""
    low = _norm_low(page_text)
    idx, street, _house = _addr_parts(address)
    anchors: set[int] = set()
    if idx:
        anchors |= {m.start() for m in re.finditer(rf"(?<!\d){idx}(?!\d)", low)}
    if len(street) >= 5:
        anchors |= {m.start() for m in re.finditer(r"(?<![а-я])" + re.escape(street[:6]), low)}
    verdict = ""
    for pos in sorted(anchors):
        win = low[pos:pos + 450]
        m = _ID_LOW.search(win)
        if not m:
            continue
        num, kind = m.group("num"), m.group("kind")
        ours = (num == our_inn) if not kind.startswith("огрн") else (num == our_ogrn)
        if ours and not _ORG_START_LOW.search(win[:m.start()]) and (our_inn or our_ogrn):
            return "ours"
        verdict = "foreign"
    return verdict


def _owner_by_siblings(sibs: list, our_inn: str, our_ogrn: str, our_names: set) -> str:
    """Чей лист по реквизитам, прочитанным с него (кандидаты ИНН / ОГРН /
    наименования): только наши — «ours», только чужие — «foreign», иначе ""."""
    ours = foreign = False
    for c in sibs:
        v = str(c.value or "")
        if c.key == "organization.inn":
            d = re.sub(r"\D", "", v)
            if len(d) not in (10, 12):
                continue                        # «ИНН 198099» — индекс, не ИНН
            ours, foreign = ours or d == our_inn, foreign or (bool(our_inn) and d != our_inn)
        elif c.key == "organization.ogrn":
            d = re.sub(r"\D", "", v)
            if len(d) not in (13, 15):
                continue
            ours, foreign = ours or d == our_ogrn, foreign or (bool(our_ogrn) and d != our_ogrn)
        else:
            k = _org_key(v)
            if len(k) < 4 or not our_names:
                continue
            same = any(_same_org(k, n) for n in our_names)
            ours, foreign = ours or same, foreign or not same
    return "ours" if ours and not foreign else "foreign" if foreign and not ours else ""


def note_org_decision(ctx: ReportContext, key: str, value) -> None:
    """Выбор пользователя по реквизиту организации (crosscheck.decide):
    extra.org_decisions[key] = {value, at: «ГГГГММДД_ЧЧММ»} — вопрос «адрес
    изменился?» после «оставить» не повторяется, пока не придёт документ
    свежее выбора (ПЛ-45)."""
    from datetime import datetime
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    dec = ctx.extra.get(ORG_DECISIONS_KEY)
    dec = dec if isinstance(dec, dict) else {}
    dec[str(key)] = {"value": str(value or ""), "at": datetime.now().strftime("%Y%m%d_%H%M")}
    ctx.extra[ORG_DECISIONS_KEY] = dec


def _address_evidence(ctx: ReportContext, site_dir: Path) -> list[dict]:
    """Свидетельства адреса организации: [{address, date, file, doc, page,
    kind, unit, batch, strong}]:
      * lab — блок «Сведения о заказчике» протокола, когда ИНН заказчика —
        ИНН организации (текст скобок организации, не лаборатории);
      * cand — кандидаты organization.address хранилища в любом состоянии,
        кроме отказов программы по другой причине (чужой ИНН рядом, блок
        другой стороны договора, «только из ЕГРЮЛ»): отказ гейта лабораторного
        документа (адрес — контакт заказчика) свидетельством считается;
      * egrul — лист записи (extra.egrul_records, ОГРН сверен) и выписка ЕГРЮЛ
        (extra.egrul, ИНН наш) — strong.
    unit — «документ» для счёта: протокол (файл + номер), иначе файл + лист.
    owner (ревью ПЛ-45) — «ours» (стоит при нашей организации) или «unknown»
    (кандидат гейта на листе без читаемых реквизитов либо с реквизитами обеих
    организаций); кандидат на листе другой организации и такой же адрес, как
    у организации с чужим ИНН, в свидетельства не попадают."""
    from ecodoc.ai.analyzer import _lab_contact_reason
    from ecodoc.intake import candidates, sources, textcache
    from ecodoc.intake.candidates import REJECTED
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    labs = [x for x in (extra.get("lab_results") or []) if isinstance(x, dict)]
    our_inn = re.sub(r"\D", "", str(ctx.organization.inn or ""))
    docs = sources.load(site_dir).get("docs") or {}
    batch_of = {}
    for sha, rec in docs.items():
        batch_of[sha] = str(rec.get("batch") or "")
        batch_of.setdefault(str(rec.get("file") or ""), str(rec.get("batch") or ""))
    out: list[dict] = []

    def add(address, *, date="", file="", doc="", page=0, kind="", unit=None, strong=False, owner="ours"):
        address = re.sub(r"\s+", " ", str(address or "")).strip()
        if not address:
            return
        dm = _DATE_RX.search(str(date or ""))       # «06.08.2026–15.08.2026» — первая дата
        date = f"{int(dm.group(1)):02d}.{int(dm.group(2)):02d}.{dm.group(3)}" if dm else ""
        doc = doc or (sources.sha_by_name(site_dir, file) if file else "")
        out.append({"address": address, "date": date, "file": file, "doc": doc, "page": int(page or 0),
                    "kind": kind, "unit": unit or (file, page), "strong": strong, "owner": owner,
                    "batch": batch_of.get(doc) or batch_of.get(file) or ""})

    def lab_unit(file, page, text=""):
        lab = _lab_page_record(labs, file, page)
        if lab is not None:
            return str(lab.get("date") or ""), (file, str(lab.get("protocol_no") or page))
        if text:
            from ecodoc.parsers.protocol_tables import _protocol_no
            no, date = _protocol_no(text)
            if no:
                return date, (file, no)
        return "", (file, page)

    own_ogrn = re.sub(r"\D", "", str(ctx.organization.ogrn or ""))
    our_names = {_org_key(ctx.organization.name), _org_key(ctx.organization.short_name)} - {""}
    seen_pages: dict[tuple, str] = {}           # (файл, лист) → адрес по блоку заказчика
    foreign: list[str] = []                     # адреса других организаций (лаборатория, посредник)
    page_texts: dict[str, list[str]] = {}       # sha → листы (кэш текстов площадки)
    if our_inn:
        for sha, rec in docs.items():
            if rec.get("doc_type") not in _PROTOCOL_KINDS:
                continue
            doc = textcache.load(site_dir, sha)
            if doc is None:
                continue
            page_texts[sha] = [str(p or "") for p in (doc.pages or [])]
            file = str(rec.get("file") or doc.path.name)
            for pno, page in enumerate(doc.pages, start=1):
                # ревью ПЛ-45: адреса организаций с ЧУЖИМ ИНН на листе протокола
                # («ООО "Лаборатория" (индекс, … ул. Заводская, … ИНН лаборатории)»)
                for om in _ORG_WITH_INN.finditer(page):
                    im = _INN_ANY.search(om.group("par"))
                    if im and im.group(1) != our_inn:
                        fa = _customer_address(om.group("par"))
                        if fa:
                            foreign.append(fa)
                cust = protocol_customer(page, with_address=True)
                if not cust or cust.get("inn") != our_inn or not cust.get("address"):
                    continue
                date, unit = lab_unit(file, pno, page)
                seen_pages[(file, pno)] = cust["address"]
                add(cust["address"], date=date, file=file, doc=sha, page=pno, kind="lab", unit=unit)

    def page_text(sha, file, pno) -> str:
        sha = sha or (sources.sha_by_name(site_dir, file) if file else "")
        if not sha:
            return ""
        if sha not in page_texts:
            d = textcache.load(site_dir, sha)
            page_texts[sha] = [str(p or "") for p in (d.pages or [])] if d is not None else []
        pages = page_texts[sha]
        return pages[pno - 1] if 1 <= pno <= len(pages) else ""

    lab_gate = _lab_contact_reason("address")
    rs_dates = {str(r.get("_src") or ""): str(r.get("record_date") or "")
                for r in (extra.get("egrul_records") or []) if isinstance(r, dict)}
    items = list(candidates.Store(site_dir).items)
    sibs: dict[tuple, list] = {}
    for c in items:
        if c.key in _ORG_ID_KEYS:
            sibs.setdefault((c.file, int(c.page or 0)), []).append(c)

    def owner_of(c) -> str:
        page = int(c.page or 0)
        text = page_text(c.doc, c.file, page) if page else ""
        who = _owner_by_text(text, c.value, our_inn, own_ogrn) if text else ""
        return who or _owner_by_siblings(sibs.get((c.file, page)) or [], our_inn, own_ogrn, our_names)

    gated: list[tuple] = []
    for c in items:
        if c.key != "organization.address":
            continue
        if c.state == REJECTED:
            # адрес отклонённого кандидата на листе другой организации — чужой
            # адрес (свидетельства не даёт, а такой же адрес на листе без
            # реквизитов — тоже не наш)
            who = owner_of(c)
            if who == "foreign":
                foreign.append(str(c.value or ""))
            if str(c.reason or "") == lab_gate and who != "foreign":
                gated.append((c, who))
            continue
        gated.append((c, "ours"))
    # адрес, который хоть где-то стоит при нашей организации, чужим не считается
    # (реквизиты листа, прочитанные ИИ, бывают перепутаны: лаборатория на листе с
    # блоком заказчика) — иначе один такой лист вычеркнул бы все листы без
    # реквизитов с нашим адресом
    ours_addr = [e["address"] for e in out] + [str(c.value or "") for c, w in gated if w == "ours"]
    for c, who in gated:
        page = int(c.page or 0)
        known = seen_pages.get((c.file, page))
        if known is not None:
            continue                # лист уже прочитан по блоку заказчика — адрес лаборатории не берём
        if who != "ours" and any(same_address(c.value, f) for f in foreign if f) \
                and not any(same_address(c.value, a) for a in ours_addr if a):
            continue                # тот же адрес стоит при другой организации, при нашей — нигде
        if c.file in rs_dates:
            date, unit = rs_dates[c.file], (c.file, "лист записи")
        else:
            date, unit = lab_unit(c.file, page)
        add(c.value, date=date, file=c.file, doc=c.doc, page=page, kind="cand", unit=unit,
            owner=who or "unknown")
    for r in extra.get("egrul_records") or []:
        if not isinstance(r, dict) or not (r.get("changes") or {}).get("address"):
            continue
        ok = bool(r.get("verified")) and (not own_ogrn or re.sub(r"\D", "", str(r.get("ogrn") or "")) == own_ogrn)
        file = str(r.get("_src") or "")
        add(r["changes"]["address"], date=str(r.get("record_date") or ""), file=file, page=1,
            kind="egrul", unit=(file, "лист записи"), strong=ok, owner="ours" if ok else "unknown")
    eg = extra.get("egrul")
    if isinstance(eg, dict) and eg.get("address") and (not our_inn or str(eg.get("inn") or "") == our_inn):
        file = str(eg.get("_src") or "")
        add(eg["address"], date=str(eg.get("extract_date") or ""), file=file, page=1, kind="egrul",
            unit=(file, "выписка"), strong=True)
    return out


def _n_docs(n: int) -> str:
    tail = "документов" if 11 <= n % 100 <= 14 else {1: "документ", 2: "документа", 3: "документа",
                                                        4: "документа"}.get(n % 10, "документов")
    return f"{n} {tail}"


def org_address_issues(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> list[dict]:
    """ПЛ-45: адрес карточки организации расходится с адресом, который стоит
    рядом с её ИНН / ОГРН в документах (_address_evidence), — ОДНА позиция
    «address_changed» с датами и источниками и выбором (crosscheck.decide):
    новый адрес или «оставить адрес карточки». Молча адрес не меняется.

    Позиция — когда группа другого адреса подтверждена листом записи /
    выпиской ЕГРЮЛ или не меньше чем двумя документами (протоколами) и хотя
    бы одно её свидетельство стоит при нашей организации (owner «ours»:
    блок заказчика с нашим ИНН, первый ИНН/ОГРН после адреса на листе — наш,
    реквизиты листа — только наши; ревью ПЛ-45 — адрес лаборатории не
    предлагается); не
    строится, если адрес карточки подтверждён ЕГРЮЛ позже самого свежего
    документа группы, и если пользователь уже выбрал адрес карточки
    (extra.org_decisions) — пока не придёт документ, загруженный после выбора."""
    card = str(ctx.organization.address or "").strip()
    if not card:
        return []                   # пустой адрес — вопрос «нет адреса» задают другие проверки
    ev = [e for e in _address_evidence(ctx, site_dir) if same_address(e["address"], card) is not None]
    if not ev:
        return []
    mine = [e for e in ev if same_address(e["address"], card)]
    card_date = max((_date_key(e["date"]) for e in mine if e["strong"]), default=())
    dec = ((ctx.extra or {}).get(ORG_DECISIONS_KEY) or {}).get("organization.address") \
        if isinstance(ctx.extra, dict) else None
    kept_at = str(dec.get("at") or "") if isinstance(dec, dict) and same_address(dec.get("value"), card) else ""
    groups: list[list[dict]] = []
    for e in ev:
        if same_address(e["address"], card):
            continue
        g = next((g for g in groups if any(same_address(e["address"], x["address"]) for x in g)), None)
        if g is None:
            groups.append([e])
        else:
            g.append(e)
    best = None
    for g in groups:
        units = {e["unit"] for e in g}
        strong = any(e["strong"] for e in g)
        if not strong and len(units) < 2:
            continue
        if not any(e.get("owner", "ours") == "ours" for e in g):
            continue                # ревью ПЛ-45: ни одно свидетельство не стоит при нашей организации
        newest = max((_date_key(e["date"]) for e in g), default=())
        if card_date and newest and newest <= card_date:
            continue                # ЕГРЮЛ подтверждает адрес карточки позже — документы старше
        if kept_at and not any(e["batch"] and e["batch"] > kept_at for e in g):
            continue                # «оставить адрес карточки» — нового документа после выбора нет
        rank = (strong, len(units), newest)
        if best is None or rank > best[0]:
            best = (rank, g, units)
    if best is None:
        return []
    _rank, g, units = best
    rep = next((e for e in g if e["kind"] == "egrul"), None)
    if rep is None:
        from collections import Counter
        cnt = Counter(e["address"] for e in g)
        # написание как в документе (не «исправляется»): с индексом, без латинских
        # двойников букв распознавания («литера A»), самое частое, самое полное
        rep = max(g, key=lambda e: (bool(_addr_parts(e["address"])[0]),
                                    not re.search(r"[A-Za-z]", e["address"]), cnt[e["address"]],
                                    len(e["address"])))
    # латинские двойники OCR в литере / помещении («литера A», «1-H») и хвост
    # «e-mail / тел. …» — как у любого адреса, который идёт в карточку
    # (clean_org_address: приём ИИ, extractor); слова адреса не меняются
    from ecodoc.core.sanitize_records import clean_org_address
    new_addr = clean_org_address(rep["address"]) or rep["address"]
    dated = sorted((e for e in g if _date_key(e["date"])), key=lambda e: _date_key(e["date"]))
    fresh = dated[-1] if dated else rep
    span = (f"с {dated[0]['date']} по {dated[-1]['date']}" if len(dated) > 1 and
            dated[0]["date"] != dated[-1]["date"] else f"от {dated[-1]['date']}" if dated else "даты не определены")
    prov = (ctx.provenance or {}).get("address") if isinstance(ctx.provenance, dict) else None
    prov_s = (str(prov.get("src") or prov.get("by") or "") if isinstance(prov, dict) else str(prov or "")) \
        or "не записан"
    egr = [e for e in g if e["kind"] == "egrul" and e["strong"]]
    from ecodoc.intake import sources
    docs = sources.load(site_dir).get("docs") or {}
    doc, page = fresh["doc"], fresh["page"]
    has_img = doc in docs and str(page) in ((docs.get(doc) or {}).get("images") or {})
    label_new = ", ".join(x for x in (fresh["file"], fresh["date"]) if x) or "документы"
    return [{
        "kind": ADDRESS_CHANGED, "label": "юридический адрес организации",
        "value": (f"в карточке: {card} (источник: {prov_s}); в документах: {new_addr} — "
                  f"{_n_docs(len(units))} {span}"
                  + (f"; лист записи / выписка ЕГРЮЛ: {egr[0]['file']}"
                     + (f" от {egr[0]['date']}" if egr[0]["date"] else "") if egr else "")),
        "reason": "рядом с ИНН организации в более свежих документах стоит другой адрес — возможно, адрес изменился",
        "suggest": new_addr, "file": fresh["file"], "doc": doc, "page": page,
        "image": _image_url(org, site, doc, page) if has_img else "",
        "fix": {"type": "decide", "key": "organization.address",
                "options": [{"value": new_addr, "label": label_new},
                            {"value": card, "label": "оставить адрес карточки"}]}}]


def _composition_signature(lab: dict) -> tuple | None:
    """Подпись состава — отсортированные числовые доли (≥ 3): имена
    компонентов в разных форматах одного пакета читаются по-разному
    («показатель 1» в скане против «Бумага» в docx), а числа совпадают."""
    subs = [s for s in (lab.get("substances") or []) if isinstance(s, dict)]
    vals = []
    for s in subs:
        try:
            vals.append(round(float(str(s.get("value")).replace(",", ".")), 3))
        except (TypeError, ValueError):
            continue
    if len(vals) < 3:
        return None
    return tuple(sorted(vals))


def protocol_twin_issues(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> list[dict]:
    """«Два пакета протоколов с одинаковым составом»: записи lab_results из
    разных файлов с разными номерами протоколов и дословно одинаковым
    составом (≥ 3 компонентов) — объект Б: лаборатория Л, № N1/N2 «для
    ООО «Заказчик»» и № N3/N4 «для ООО «Заказчик-2»» (СР-ПАСП № 19). Одна позиция
    на пару файлов, с числом совпадений и номерами."""
    from ecodoc.intake import sources
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    groups: dict[tuple, list[dict]] = {}
    for lab in extra.get("lab_results") or []:
        if not isinstance(lab, dict):
            continue
        sig = _composition_signature(lab)
        if sig is None:
            continue
        groups.setdefault(sig, []).append(lab)
    pairs: dict[tuple[str, str], dict] = {}
    for sig, labs in groups.items():
        by_file: dict[str, list[dict]] = {}
        for lab in labs:
            by_file.setdefault(str(lab.get("_src") or "").split(" (лист")[0], []).append(lab)
        files = sorted(f for f in by_file if f)
        for i, fa in enumerate(files):
            for fb in files[i + 1:]:
                na = {str(x.get("protocol_no") or "") for x in by_file[fa]}
                nb = {str(x.get("protocol_no") or "") for x in by_file[fb]}
                if na and nb and na == nb:
                    continue                # тот же протокол в двух форматах файла — не близнецы
                p = pairs.setdefault((fa, fb), {"n": 0, "a": set(), "b": set()})
                p["n"] += 1
                p["a"] |= na - {""}
                p["b"] |= nb - {""}
    out: list[dict] = []
    for (fa, fb), p in sorted(pairs.items()):
        out.append({"kind": "protocol_twins", "label": f"{fa} ↔ {fb}",
                    "value": f"{p['n']} одинаковых состав(а/ов)",
                    "reason": f"два пакета протоколов с одинаковым составом: {fa} (№ "
                              f"{', '.join(sorted(p['a'])[:4]) or '—'}) и {fb} (№ {', '.join(sorted(p['b'])[:4]) or '—'})"
                              f" — {p['n']} совпадений дословно",
                    "suggest": "оставить серию, выписанную на организацию; чужую исключить в ЗАГРУЗКЕ",
                    "file": fa, "doc": sources.sha_by_name(site_dir, fa), "page": 0, "image": "",
                    "fix": {"type": "tab", "tab": "intake"}})
    return out


def crosscheck_issues(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> list[dict]:
    """Из сверки отходов (core/waste_crosscheck.build) в «Проверку данных»:
    акт ↔ норматив ООС под разными кодами одного подтипа (350 т грунта
    8 11 111 12 49 5 против 179,2 т 8 11 100 01 49 5 — СР-ЗАЯВ И2) и код в
    протоколе ≠ коду в ООС/базе (7 23 101 01 39 4 ↔ 7 23 102 02 39 4)."""
    from ecodoc.core import fkko
    from ecodoc.core import waste_crosscheck as wc
    from ecodoc.intake import sources
    res = wc.build(ctx, site_dir)
    out: list[dict] = []
    for p in res.get("cross_code") or []:
        fact = p.get("fact_t")
        norm = p.get("norm_t")
        file = (p.get("act_files") or [""])[0]
        ofile = (p.get("oos_files") or [""])[0]
        over = bool(p.get("over"))
        out.append({
            "kind": "act_over_norm" if over else "act_other_code",
            "label": f"акт {fkko.fmt(p['act'])} ↔ ООС {fkko.fmt(p['oos'])}",
            "value": f"{fact if fact is not None else '—'} т по акту / {norm if norm is not None else '—'} т по ООС",
            "reason": (f"факт по акту {fact:g} т {'превышает' if over else 'против'} норматив{'' if over else 'а'} "
                       f"ООС {norm:g} т" + (" более чем на 10 %" if over else "")
                       if fact is not None and norm is not None else
                       "акт и норматив ООС под разными кодами одного подтипа")
                      + f": в акте код {fkko.fmt(p['act'])} ({file or 'акт'}), в ООС — {fkko.fmt(p['oos'])} "
                        f"({ofile or 'ООС'}); по наименованию это тот же отход",
            "suggest": "уточните код ФККО в акте или в ООС; при подтверждении превышения — "
                       "корректировка норматива/объяснение в отчётности",
            "file": file, "doc": sources.sha_by_name(site_dir, file) if file else "", "page": 0,
            "image": "", "fix": {"type": "tab", "tab": "waste"}})
    # похожий отход, но другой класс опасности — не пара, а сомнение
    act_rows = {r["fkko"]: r for r in res.get("rows") or []}
    for d in res.get("cross_class") or []:
        af = ((act_rows.get(d["act"], {}).get("sources") or {}).get("act") or {}).get("files") or [""]
        file = af[0]
        out.append({
            "kind": "act_class_doubt",
            "label": f"акт {fkko.fmt(d['act'])} ↔ ООС {fkko.fmt(d['oos'])}",
            "value": f"{d['act_class']} класс в акте / {d['oos_class']} класс в ООС",
            "reason": f"в акте {fkko.fmt(d['act'])} «{d['act_name']}» ({file or 'акт'}), в ООС похожий отход "
                      f"{fkko.fmt(d['oos'])} «{d['oos_name']}» — класс опасности разный, это не тот же отход",
            "suggest": "уточните код ФККО: отход другого класса в ООС не предусмотрен, либо код в акте неверен",
            "file": file, "doc": sources.sha_by_name(site_dir, file) if file else "", "page": 0,
            "image": "", "fix": {"type": "tab", "tab": "waste"}})
    for r in res.get("rows") or []:
        for issue in r.get("issues") or []:
            if not issue.startswith("код в протоколе"):
                continue
            pf = ((r.get("sources") or {}).get("protocol") or {}).get("files") or [""]
            out.append({"kind": "code_conflict", "label": f"{r['fkko_fmt']} {r.get('name', '')[:50]}",
                        "value": issue.split("(")[0].replace("код в протоколе", "").strip(),
                        "reason": issue, "suggest": "выберите код: по ООС или по протоколу/паспорту "
                                                    "(расхождение показать, не решать — код выбираете вы)",
                        "file": pf[0], "doc": sources.sha_by_name(site_dir, pf[0]) if pf[0] else "",
                        "page": 0, "image": "", "fix": {"type": "tab", "tab": "waste"}})
    return out


_OOS_KINDS = ("oos", "pnoolr", "inventory_waste")


def _digits(code) -> str:
    return re.sub(r"\D", "", str(code or ""))


def _same_waste(a, b) -> bool:
    """Один отход по наименованию: равные имена или oos_tables.same_waste_name
    (как сверяет выбор и приём — analyzer._merge_accumulation_sites)."""
    from ecodoc.parsers import oos_tables
    na = re.sub(r"[^а-яa-z0-9%]+", " ", str(a or "").lower().replace("ё", "е")).strip()
    nb = re.sub(r"[^а-яa-z0-9%]+", " ", str(b or "").lower().replace("ё", "е")).strip()
    return bool(na and nb) and (na == nb or oos_tables.same_waste_name(str(a), str(b)))


def _oos_code_choice(c: dict, rows: list[tuple[int, dict]], file: str) -> str:
    """Код, выбранный пользователем для отхода с конфликтом кодов в ООС
    (ЗА-64): строка ООС этого отхода (та же стадия) с меткой fkko_chosen —
    выбор по карточке, в том числе кода таблицы (раньше он был неотличим от
    «не выбрано»), — или с кодом-кандидатом из текста (не код таблицы), в
    строке таблиц этого документа либо ручной (так выбор понимает и приём,
    analyzer._merge_accumulation_sites). Два разных кода — не выбор: ''."""
    cand = {_digits(x["fkko"]) for x in c.get("codes") or []}
    texts = {_digits(x["fkko"]) for x in c.get("codes") or [] if x.get("kind") != "таблица"}
    stage = str(c.get("stage") or "")
    picked: list[str] = []
    for _i, x in rows:
        if stage and x.get("stage") and str(x["stage"]) != stage:
            continue
        if not _same_waste(x.get("name"), c.get("name")):
            continue
        code, src = _digits(x.get("fkko")), str(x.get("src") or "").strip().lower()
        mark = _digits(x.get("fkko_chosen"))
        if mark in cand and mark == code:         # метка — пока код строки тот же (не правлен руками)
            picked.append(mark)
            continue
        if code in texts and code != c["row_fkko"] and (not src or src == f"{file} (таблицы)".lower()):
            picked.append(code)
    codes = list(dict.fromkeys(picked))
    return codes[0] if len(codes) == 1 else ""


def _oos_code_targets(c: dict, sites: list, chosen: str = "") -> list[dict]:
    """Строки мест накопления этого отхода, куда ляжет выбор кода: ждущие
    выбора (ЗА-8: fkko '' + fkko_candidates из кодов конфликта) и — ревью
    U1 — записанные другим кодом этого конфликта (базы до ЗА-8: МВНО № 3
    снимка ЭКОДОК-9 с кодом таблицы 7 23 102 02 39 4 — выбор кода текста его
    не трогал, позиция пропадала, место оставалось под отвергнутым кодом).
    После выбора — только с кодом, отличным от выбранного; место другой
    стадии — не цель. fkko — код места сейчас ('' — ждёт выбора)."""
    cand = {_digits(x["fkko"]) for x in c.get("codes") or []}
    stage = str(c.get("stage") or "")
    out: list[dict] = []
    for i, s in enumerate(sites):
        if not isinstance(s, dict):
            continue
        if stage and s.get("stage") and str(s["stage"]) != stage:
            continue
        for j, w in enumerate(s.get("wastes") or []):
            if not isinstance(w, dict):
                continue
            code = _digits(w.get("fkko"))
            if code:
                if code not in cand or code == chosen:
                    continue
            elif not ({_digits(x) for x in w.get("fkko_candidates") or []} & cand):
                continue
            if w.get("name") and c.get("name") and not _same_waste(w["name"], c["name"]):
                continue
            out.append({"path": f"extra.accumulation_sites[{i}].wastes[{j}]",
                        "site": str(s.get("number") or ""), "name": str(w.get("name") or ""), "fkko": code})
    return out


def _oos_code_listed(c: dict, wastes: list) -> list[dict]:
    """Позиции перечня отходов (ctx.wastes) этого отхода под кодами
    конфликта — [{fkko, name}] (наименование — тот же отход или пустое): по
    перечню идут паспорта и отчётность, отвергнутый код там — расхождение с
    выбором (ревью U1)."""
    cand = {_digits(x["fkko"]) for x in c.get("codes") or []}
    out: dict[str, dict] = {}
    for w in wastes or []:
        code, name = _digits(getattr(w, "fkko_code", "")), str(getattr(w, "name", "") or "")
        if code in cand and (not name or not c.get("name") or _same_waste(name, c["name"])):
            out.setdefault(code, {"fkko": code, "name": name})
    return list(out.values())


def oos_code_conflict_issues(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> list[dict]:
    """«В ООС разные коды одного отхода» (К8, В-006 п. 3): внутри одного
    проектного документа один и тот же отход назван разными кодами ФККО —
    объект Б: табл. 7.5 (л. 62) 7 23 102 02 39 4 против заголовка
    расчёта на л. 60 (расчёт к табл. 7.4) 7 23 101 01 39 4 «Осадок (шлам)
    …, обводненный». Текст — из кэша текстов площадки (исходники после
    разбора удалены), сверка — parsers/oos_tables.code_conflicts. Одна
    позиция на пару кодов, с листами обоих мест (снимок листа, если есть)
    и подсказкой «выберите код»; конфликт показывается, не решается.

    Выбор (ЗА-64): fix — переход во вкладку Отходы (type 'tab') и коды на
    выбор (options); GUI рисует по кнопке «Взять код …» и пишет выбор в
    строку ООС fix.path (extra.oos_wastes[i].fkko + метка fkko_chosen) и в
    места накопления fix.targets — ждущие выбора (ЗА-8) и записанные другим
    кодом конфликта; повторы строки этого отхода (fix.dupes) убирает; перечень
    (fix.listed) меняет только с отдельного согласия. Позиция снимается,
    только когда выбор сделан (fix.chosen) и нигде не осталось отвергнутого
    кода (ревью U1): ни в местах накопления, ни в перечне отходов, ни повтором
    строки ООС (следующий приём заводит рядом строку с кодом таблицы —
    analyzer._merge_oos_wastes ищет запись по коду; документы назвали бы
    отход дважды). Иначе — позиция с выбранным кодом и тем, что осталось."""
    from ecodoc.core import fkko
    from ecodoc.intake import sources, textcache
    from ecodoc.parsers import oos_tables
    out: list[dict] = []
    docs = sources.load(site_dir).get("docs") or {}
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    # индексы — как в самом списке extra.oos_wastes (путь fix.path ведёт в него)
    oos_rows = [(i, x) for i, x in enumerate(extra.get("oos_wastes") or []) if isinstance(x, dict)]
    sites = list(extra.get("accumulation_sites") or [])
    wastes = list(getattr(ctx, "wastes", None) or [])
    for sha, rec in docs.items():
        if rec.get("doc_type") not in _OOS_KINDS:
            continue
        doc = textcache.load(site_dir, sha)
        if doc is None or not oos_tables.is_project_doc(doc):
            continue
        file = str(rec.get("file") or doc.path.name)
        images = rec.get("images") or {}

        def img(page: int) -> str:
            return _image_url(org, site, sha, page) if str(page) in images else ""

        for c in oos_tables.code_conflicts(doc):
            codes = c.get("codes") or []
            first = codes[0] if codes else {"page": 0}
            cand = [_digits(x["fkko"]) for x in codes]
            stage = str(c.get("stage") or "")
            chosen = _oos_code_choice(c, oos_rows, file)
            targets = _oos_code_targets(c, sites, chosen)
            listed = _oos_code_listed(c, wastes)
            stale = [x for x in listed if chosen and x["fkko"] != chosen]
            # строки ООС этого отхода (та же стадия) под кодами конфликта:
            # одна — адрес выбора (с меткой выбора, иначе с выбранным кодом,
            # иначе строка таблицы), остальные — повторы
            mine = [(i, x) for i, x in oos_rows
                    if _digits(x.get("fkko")) in cand
                    and (not stage or not x.get("stage") or str(x["stage"]) == stage)
                    and (_digits(x.get("fkko")) == c["row_fkko"] or _same_waste(x.get("name"), c.get("name")))]
            idx = None
            if chosen:
                idx = next((i for i, x in mine if _digits(x.get("fkko_chosen")) == chosen
                            and _digits(x.get("fkko")) == chosen), None)
                if idx is None:
                    idx = next((i for i, x in mine if _digits(x.get("fkko")) == chosen), None)
            if idx is None:
                idx = next((i for i, x in mine if _digits(x.get("fkko")) == c["row_fkko"]), None)
            if idx is None and mine:
                idx = mine[0][0]
            dupes = [(i, x) for i, x in mine if i != idx]
            if chosen and not targets and not stale and not dupes:
                continue                    # выбор сделан и дошёл до мест и перечня — конфликт решён
            left: list[str] = []
            if chosen:
                wait = [t for t in targets if not t["fkko"]]
                other = [t for t in targets if t["fkko"]]
                if wait:
                    left.append(f"места накопления № {', '.join(t['site'] or '—' for t in wait)} ещё без кода")
                if other:
                    left.append("в МВНО " + ", ".join(f"№ {t['site'] or '—'} — {fkko.fmt(t['fkko'])}"
                                                      for t in other))
                if stale:
                    left.append("в перечне отходов — " + ", ".join(fkko.fmt(x["fkko"]) for x in stale))
            if dupes:
                left.append("в ООС повтор этого отхода — строка с кодом "
                            + ", ".join(fkko.fmt(x.get("fkko")) for _i, x in dupes)
                            + " (документы назовут отход дважды)")
            reason = oos_tables.conflict_text(c) + f" ({file})"
            if chosen:
                reason += f"; выбран код {fkko.fmt(chosen)}, а " + "; ".join(left)
            elif left:
                reason += "; " + "; ".join(left)
            out.append({
                "kind": "code_conflict_oos",
                "label": f"{fkko.fmt(c['row_fkko'])} {str(c.get('name') or '')[:50]}",
                "value": " / ".join(fkko.fmt(x["fkko"]) for x in codes),
                "reason": reason,
                "suggest": "выберите код: " + "; ".join(f"{fkko.fmt(x['fkko'])} — {x['where']}" for x in codes)
                           + " (расхождение показать, не решать — код выбираете вы)",
                "file": file, "doc": sha, "page": int(first.get("page") or 0),
                "image": img(int(first.get("page") or 0)),
                "pages": [{"fkko": x["fkko"], "fkko_fmt": fkko.fmt(x["fkko"]), "page": x["page"],
                           "where": x["where"], "quote": x.get("quote", ""), "image": img(x["page"])}
                          for x in codes],
                "fix": {"type": "tab", "tab": "waste",
                        **({"path": f"extra.oos_wastes[{idx}].fkko"} if idx is not None else {}),
                        "options": [{"value": x["fkko"], "label": x["where"], "fkko_fmt": fkko.fmt(x["fkko"])}
                                    for x in codes],
                        "row_fkko": c["row_fkko"], "name": str(c.get("name") or ""),
                        "chosen": chosen, "targets": targets,
                        "dupes": [{"path": f"extra.oos_wastes[{i}]", "fkko": _digits(x.get("fkko")),
                                   "src": str(x.get("src") or "")} for i, x in dupes],
                        "listed": listed}})
    return out


def air_request_issues(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> list[dict]:
    """Сомнения-просьбы пересчёта выбросов — постоянной позицией «Проверки
    данных» (передача волны ЗА-1 (а), зоны ZA-S/ZA-A): вещество остаётся в
    перечне, пока пользователь не уберёт его ОЧИСТКОЙ или не задаст стадию
    площадки («масса заведена пересчётом, когда стадия ещё не была известна
    — уберите кнопкой ОЧИСТКА», введённое руками при снятой сводной строке,
    масса из проекта при учётных источниках), и вопрос о стадии площадки
    (стройка по умолчанию у объекта с кодом НВОС и РНС, ЗА-31; обе стадии в
    базе без extra.site_stage; стройка или реконструкция). В отчётах
    приёма/ОЧИСТКИ они повторяются до действия, а между приёмами здесь их не
    было. Пересчёт — на копии базы (rebuild_air_masses меняет массы и
    метки), отметки «уже спрошено» на копии сняты: позиция держится, пока
    причина есть. Факты пересчёта (г/с вместо массы, расхождения) сюда не
    идут — они в отчёте приёма один раз."""
    import copy
    from ecodoc.core import sanitize
    from ecodoc.core import sanitize_sources as ss
    from ecodoc.core.models import Medium
    c = copy.deepcopy(ctx)
    e = c.extra if isinstance(c.extra, dict) else {}
    # вопрос о стадии площадки — пока extra.site_stage не задан (его метка в
    # air_mass_checks прятала вопрос после первого показа)
    if isinstance(e.get("air_mass_checks"), list):
        e["air_mass_checks"] = [m for m in e["air_mass_checks"] if not str(m).startswith("site_stage|")]
    ss.reset_stage_question(c)
    stage_q = [d for d in ss.rebuild_air_masses(c)["doubts"] if d[0] == "стадия площадки"]
    ss.reset_stage_question(c)              # второй пересчёт: факты уже отмечены, остаются просьбы
    asks = [d for d in ss.rebuild_air_masses(c)["doubts"] if d[0] != "стадия площадки"]
    names = {ss.norm_code(p.code): p.name for p in ctx.pollutants if p.medium == Medium.AIR}
    # что сделает ОЧИСТКА (проба на копии): вещество чужой стадии с массой
    # пересчёта она снимает, введённое руками (масса, лимит) — нет, его
    # убирают во вкладке ВЫБРОСЫ (подсказка не обещает того, чего кнопка не делает)
    kept: set = set()
    if asks:
        probe = copy.deepcopy(ctx)
        sanitize.clean_context(probe)
        kept = {ss.norm_code(p.code) for p in probe.pollutants if p.medium == Medium.AIR}
    out: list[dict] = []
    for field, value, reason in asks:
        label = re.sub(r"^вещество \(воздух\)\s*", "", str(field)).replace(".mass_norm", "").strip()
        m = re.match(r"(\d{3,4})(?:\s|$)", label)
        code = ss.norm_code(m.group(1)) if m else ""
        if m and label == m.group(1):
            label = f"{label} {names.get(code, '')}".strip()
        cleans = bool(code) and code not in kept
        out.append({"kind": "air_request", "label": label[:80],
                    "value": f"{value} т/год" if str(value or "").strip() else "",
                    "reason": reason,
                    "suggest": ("ОЧИСТКА уберёт вещество из перечня (копия базы сохраняется), либо задайте "
                                "стадию площадки (extra.site_stage) — решение за вами") if cleans else
                               ("ОЧИСТКА введённое руками не убирает: если вещество не нужно, удалите его во "
                                "вкладке ВЫБРОСЫ, либо задайте стадию площадки (extra.site_stage) — решение за вами"),
                    "file": "", "doc": "", "page": 0, "image": "",
                    "fix": {"type": "clean", "only": "air"} if cleans else {"type": "tab", "tab": "air"}})
    if stage_q:
        now = ss.site_stage(ctx)
        out.append({"kind": "site_stage", "label": "Стадия площадки",
                    "value": {"": "не задана", ss.STAGE_ALL: "все"}.get(now, now)
                    + ("" if str((ctx.extra or {}).get("site_stage") or "").strip() else " (не подтверждена)"),
                    "reason": stage_q[0][2],
                    "suggest": "строительство — подтвердить стройплощадку; эксплуатация — действующий "
                               "объект; все — реконструкция (все стадии в отчётность)",
                    "file": "", "doc": "", "page": 0, "image": "",
                    "fix": {"type": "input", "path": "extra.site_stage",
                            "placeholder": "строительство / эксплуатация / все",
                            "options": [{"value": ss.STAGE_BUILD, "label": "стройплощадка (подтвердить)"},
                                        {"value": ss.STAGE_OPER, "label": "действующий объект"},
                                        {"value": "все", "label": "реконструкция: все стадии"}]}})
    return out


# Х-97 (волна ЗП-2): сомнения таблиц ООС, записанные приёмом в extra.oos_doubts
# (intake._oos_tables_pass). Коды ФККО (К8) показывает oos_code_conflict_issues,
# эксплуатационные отходы — позиция oos_stage, места накопления — свои
# позиции; сюда идут количество, обращение и получатель.
_OOS_DOUBT_LABEL = {"qty": "количество", "handling": "обращение с отходом", "receiver": "получатель"}


def _same_number(a, b) -> bool:
    """Одно ли число записано («15» = «15.0» = «15,0»); не числа — как текст."""
    from decimal import Decimal, InvalidOperation
    sa, sb = str(a or "").strip().replace(",", "."), str(b or "").strip().replace(",", ".")
    try:
        return Decimal(sa) == Decimal(sb)
    except (InvalidOperation, ValueError):
        return sa == sb


def oos_doubt_issues(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> list[dict]:
    """Х-97: сомнения таблиц ООС из приёма — по позиции на сомнение (одно и то
    же сомнение двух экземпляров тома — одна позиция):
      * количество (qty_doubt — одна графа из двух, малое целое: номер строки
        или объём) — пока в строке ООС стоит прочитанное значение (поправили —
        снимается);
      * обращение (handling_doubt — матрица «Мероприятия по обращению»
        противоречит таблице) — пока у строк сомнения операция пуста;
      * получатель (назван для одного вида отходов; абзац вне стадии; назван,
        но ни одной строке не проставлен).
    Значения не выдумываются: позиция ведёт во вкладку ОТХОДЫ."""
    from ecodoc.intake import sources
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    rows = [x for x in (extra.get("oos_wastes") or []) if isinstance(x, dict)]
    docs = sources.load(site_dir).get("docs") or {}
    out: list[dict] = []
    seen: set = set()
    for d in extra.get("oos_doubts") or []:
        if not isinstance(d, dict) or d.get("kind") not in _OOS_DOUBT_LABEL:
            continue
        kind = d["kind"]
        codes = d.get("fkko") if isinstance(d.get("fkko"), list) else [d.get("fkko")] if d.get("fkko") else []
        if kind == "qty":
            row = next((r for r in rows if r.get("fkko") == codes[0]
                        and (not d.get("stage") or r.get("stage") == d.get("stage"))), None) if codes else None
            if row is None:
                continue                # строка в базу не попала (отказ) — её состояние в отчёте приёма
            if not (_same_number(row.get("volume_m3"), d.get("volume_m3"))
                    and _same_number(row.get("mass_t"), d.get("mass_t"))):
                continue                # количество в строке поправлено
        if kind == "handling" and codes:
            mine = [r for r in rows if r.get("fkko") in codes
                    and (not d.get("stage") or r.get("stage") == d.get("stage"))]
            if mine and all(str(r.get("handling") or "").strip() for r in mine):
                continue                # операцию строкам задали
        key = (kind, str(d.get("reason") or ""))
        if key in seen:
            continue
        seen.add(key)
        file = str(d.get("_src") or "")
        doc = str(d.get("doc") or "") or (sources.sha_by_name(site_dir, file) if file else "")
        page = int(d.get("page") or 0) if str(d.get("page") or "").isdigit() else 0
        value = str(d.get("value") or "")
        out.append({"kind": "oos_doubt", "label": f"ООС: {_OOS_DOUBT_LABEL[kind]}" + (f" — {value}" if value else ""),
                    "value": value, "reason": str(d.get("reason") or ""),
                    "suggest": "сверьте с проектом (ООС) и поправьте строку во вкладке ОТХОДЫ → «Отходы из ООС»",
                    "file": file, "doc": doc, "page": page,
                    "image": _image_url(org, site, doc, page)
                    if page and doc in docs and str(page) in ((docs.get(doc) or {}).get("images") or {}) else "",
                    "fix": {"type": "tab", "tab": "waste"}})
    return out


def _machine_tokens(rec) -> set[str]:
    if isinstance(rec, dict):
        text = " ".join(str(rec.get(k) or "") for k in ("brand", "model", "mark", "name", "type"))
    else:
        text = str(rec or "")
    return {t for t in re.findall(r"[A-Za-z][\w-]{1,}|\d[\w-]{2,}|[А-ЯЁа-яё-]{4,}", text.lower())
            if t not in ("тип", "марка", "работы")}


def _type_stems(name: str) -> set[str]:
    """Основы слов типа машины («экскаватор-погрузчик» → экскават, погрузч;
    «Каток грунтовый вибрационный» → каток, грунтов, вибрац) — для сверки
    перечней, где марок нет (катки в ООС без марки)."""
    out = set()
    for w in re.findall(r"[А-ЯЁа-яё]{4,}", str(name or "").lower()):
        if w in ("работы", "типа", "ручного", "установка"):
            continue
        out.add(w[:6])
    return out


def _oos_machine_records(ctx: ReportContext) -> list[dict]:
    """Техника ООС для чтения: через oos_tables.machinery_record (ЗБ-112, Х-75
    п. 3) — в базе, собранной до правки разбора, название разрезано по строкам
    ячейки («Самоходный» | «виброкаток ДУ-85»); копии, база не меняется."""
    from ecodoc.parsers import oos_tables
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    return [oos_tables.machinery_record(x) for x in (extra.get("oos_machinery") or []) if isinstance(x, dict)]


def _machine_doc(site_dir: Path, rec: dict) -> str:
    """Документ записи техники — по её sha1 («doc», ЗБ-112), а не по имени файла
    (под одним именем бывают разные тома — Х-22); записи старых баз без «doc»
    — по имени, как раньше."""
    from ecodoc.intake import sources
    sha = str(rec.get("doc") or "")
    if re.fullmatch(r"[0-9a-f]{40}", sha):
        return sha
    src = str(rec.get("src") or "")
    return sources.sha_by_name(site_dir, src) if src else ""


def _is_operation(rec: dict) -> bool:
    return str(rec.get("stage") or "").strip().lower().startswith("эксплуат")


_BRAND_DOUBT_OF = re.compile(r"марка «(?P<b>[^»]*)» похожа на обрезанную")


def machinery_brand_issues(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> list[dict]:
    """ЗБ-113 (ПЛ-231): марка техники ООС, похожая на обрезанную («John De»
    при «John Deere 750 J» в том же томе — oos_tables.truncated_brand; текст
    сомнения в поле brand_doubt записи), — сомнение «Проверки данных», по
    позиции на машину; марка не достраивается. Снимается, когда марку в
    записи поправили (она уже не та, о которой сомнение)."""
    from ecodoc.intake import sources
    from ecodoc.parsers import oos_tables
    docs = sources.load(site_dir).get("docs") or {}
    out: list[dict] = []
    for m in _oos_machine_records(ctx):
        why = str(m.get("brand_doubt") or "").strip()
        brand = str(m.get("brand") or "").strip()
        if not why:
            continue
        was = _BRAND_DOUBT_OF.search(why)
        if was and oos_tables.brand_key(was.group("b")) != oos_tables.brand_key(brand):
            continue                    # марку поправили
        doc = _machine_doc(site_dir, m)
        page = int(m.get("page") or 0) if str(m.get("page") or "").isdigit() else 0
        out.append({"kind": "machinery_brand", "label": f"техника ООС: {m.get('type') or ''} «{brand}»".strip(),
                    "value": brand, "reason": why,
                    "suggest": "сверьте марку с документом и поправьте во вкладке ВЫБРОСЫ → техника ООС",
                    "file": str(m.get("src") or ""), "doc": doc, "page": page,
                    "image": _image_url(org, site, doc, page)
                    if doc in docs and str(page) in ((docs.get(doc) or {}).get("images") or {}) else "",
                    "fix": {"type": "tab", "tab": "air"}})
    return out


def machinery_issues(ctx: ReportContext, site_dir: Path, org: str = "", site: str = "") -> list[dict]:
    """«Техника ООС ≠ ПОС»: марки техники из блоков АТП в ООС (extra.
    oos_machinery: Hitachi X330-5G, Kubota U48-4, John Deere 750 J, УБГ-С-30)
    не находятся в ведомости ПОС п. 11.1 (extra.machinery — парсер ПОС
    parsers/pos_equipment, П10: 22 позиции объекта Б), и обратно — машины
    с двигателем из ПОС, типа которых в расчёте ООС нет (автокран,
    автосамосвал, асфальтоукладчик). Проверка идёт только когда есть ОБЕ
    ведомости; одна сгруппированная позиция (СР-ИНВ §5 п. 16; СР-ПЭК № 12;
    В-006 п. 5 — расхождение показать, не решать).

    Х-98 / ПЛ-231 (волна ЗП-2): машина ООС, у которой в ПОС есть машина того
    же типа, сверяется МАРКОЙ ЦЕЛИКОМ (oos_tables.same_brand): «ДУ-96» против
    «ДУ-47» — расхождение (раньше короткая марка слов для сверки не давала и
    сверялась только по типу); в ПОС у машины этого типа марки нет —
    сомнение. Машины расчёта ЭКСПЛУАТАЦИИ (stage «эксплуатация») с ведомостью
    ПОС стройки не сверяются. Документ позиции — по sha1 записи техники."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    from ecodoc.parsers import oos_tables
    oos = [m for m in _oos_machine_records(ctx) if not _is_operation(m)]
    pos = [x for x in (extra.get("machinery") or []) if isinstance(x, dict)]
    if not oos or not pos:
        return []
    pos_tokens: set[str] = set()
    pos_stems: set[str] = set()
    for p in pos:
        pos_tokens |= _machine_tokens(p)
        pos_stems |= _type_stems(p.get("name") or p.get("type"))
    missing = []                    # ООС → нет в ПОС (по марке; без марки — по типу)
    unsure = []                     # в ПОС машина того же типа без марки — сверить нечем
    for m in oos:
        brand = str(m.get("brand") or "").strip()
        typ = str(m.get("type") or "").strip()
        stems = _type_stems(typ)
        same_type = [p for p in pos if stems & _type_stems(p.get("name") or p.get("type"))] if stems else []
        if brand and same_type:
            verdicts = [oos_tables.same_brand(brand, p.get("brand") or p.get("model")) for p in same_type]
            if any(v is True for v in verdicts):
                continue
            if any(v is None for v in verdicts):
                unsure.append(f"{typ} {brand}".strip())
            else:
                theirs = "; ".join(dict.fromkeys(str(p.get("brand") or p.get("model") or "").strip()
                                                 for p in same_type))
                missing.append(f"{typ} {brand}".strip() + (f" (в ПОС — {theirs})" if theirs else ""))
            continue
        toks = {t for t in _machine_tokens({"brand": brand}) if len(t) >= 3} if brand else set()
        if toks:
            if not (toks & pos_tokens):
                missing.append(f"{typ} {brand}".strip())
        # марки нет либо марка короткая и слов для сверки не дала («ДУ-85»,
        # «ДУ-96», «ДЗ-98», «25 т») — машина сверяется по типу, как запись без
        # марки: раньше такая машина не сверялась вовсе, и каток, которого в
        # ПОС нет, из карточки пропадал (ревью ЗБ-112)
        elif typ and not (stems & pos_stems):
            missing.append(f"{typ} {brand}".strip())
    oos_stems: set[str] = set()
    for m in oos:
        oos_stems |= _type_stems(m.get("type"))
    extra_pos = []                  # ПОС → нет в ООС (машины с двигателем, по типу)
    for p in pos:
        eng = str(p.get("engine") or "")
        # электро, не источник, привод по тексту не определён (бетононасос,
        # трамбовка «2,2 кВт») — «с двигателем» не утверждаем
        if eng == "электро" or p.get("emits") is False or (not eng and p.get("emits") is not True):
            continue
        name = str(p.get("name") or "")
        if name and not (_type_stems(name) & oos_stems):
            extra_pos.append(f"{name} {p.get('brand') or p.get('model') or ''}".strip())
    if not missing and not extra_pos and not unsure:
        return []
    first = next((m for m in oos if m.get("brand")), oos[0])
    src = str(first.get("src") or "")
    reason = ""
    if missing:
        reason += (f"техника из расчётов выбросов ООС ({len(missing)} из {len(oos)} единиц) не найдена в "
                   f"ведомости ПОС ({len(pos)} позиций): {'; '.join(missing[:4])}"
                   + (" …" if len(missing) > 4 else ""))
    if extra_pos:
        reason += ("; " if reason else "") + (
            f"машин ПОС с двигателем, типа которых нет в расчёте ООС: {len(extra_pos)} "
            f"({'; '.join(extra_pos[:4])}" + (" …" if len(extra_pos) > 4 else "") + ")")
    if unsure:
        reason += ("; " if reason else "") + (
            f"марку сверить нечем — в ПОС у машины того же типа марка не указана: {len(unsure)} "
            f"({'; '.join(unsure[:4])}" + (" …" if len(unsure) > 4 else "") + ")")
    return [{"kind": "machinery_oos_pos", "label": "техника ООС ≠ ПОС" if missing or extra_pos
             else "техника ООС и ПОС: сверьте марки",
             "value": ("; ".join(missing[:8]) + (" …" if len(missing) > 8 else "")) if missing
             else f"в ПОС {len(pos)} позиций, в ООС {len(oos)} единиц",
             "reason": reason,
             "suggest": "инвентаризацию/НДВ делать по ведомости ПОС (режим «по вводу») или по ООС — "
                        "выберите источник; расхождение показать, не решать — источник выбираете вы",
             "file": src, "doc": _machine_doc(site_dir, first),
             "page": int(first.get("page") or 0), "image": "", "fix": {"type": "tab", "tab": "air"}}]


# ── чего не хватает формам ──────────────────────────────────────────────
def _fix_for(path: str) -> dict:
    """Как закрыть пробел: по адресу поля понятно, куда вести пользователя."""
    p = path.split("|")[0]
    if p == "organization.oktmo":
        return {"type": "action", "action": "oktmo", "path": p}
    if p.startswith("organization."):
        return {"type": "input", "path": p, "tab": "org"}
    if p == "period.year":
        return {"type": "input", "path": p, "tab": "obj", "placeholder": "2025"}
    if p.startswith("objects"):
        return {"type": "tab", "tab": "obj", "path": p}
    if p.startswith(("wastes", "waste_acts")):
        return {"type": "tab", "tab": "waste", "path": p}
    if p.startswith("pollutants") or p.startswith("extra.air"):
        return {"type": "tab", "tab": "air", "path": p}
    if p.startswith("extra.water") or p.startswith("extra.discharge"):
        return {"type": "tab", "tab": "water", "path": p}
    return {"type": "input", "path": p}


def form_gaps(ctx: ReportContext) -> dict:
    from ecodoc.core import registry
    from ecodoc.intake import requirements
    registry.load_all()
    out = {}
    for code, cls in registry.all_reports().items():
        req = requirements.REQUIREMENTS.get(code) or {}
        missing = []
        for entry in req.get("fields") or []:
            path, label = entry[0], entry[1]
            hint = entry[2] if len(entry) > 2 else ""
            if any(requirements._filled(requirements._get_path(ctx, p)) for p in path.split("|")):
                continue
            missing.append({"label": label, "path": path.split("|")[0], "hint": hint,
                            "fix": _fix_for(path)})
        errors, warnings = [], []
        try:
            rep = cls(ctx)
            for i in rep.validate() or []:
                (errors if i.level == "error" else warnings).append(f"[{i.field}] {i.message}")
        except Exception as e:                     # форма не собирается на пустых данных
            errors.append(f"проверка не выполнена: {e}")
        from ecodoc.core import applicability
        app = applicability.check(ctx, code)
        out[code] = {"title": getattr(cls, "title", code),
                     "domain": getattr(cls, "domain", "reporting"),
                     "applicable": app["applicable"], "applicability": app["reason"],
                     "applicability_norm": app["norm"],
                     "ok": not missing and not errors, "missing": missing,
                     "errors": errors, "warnings": warnings, "docs": req.get("docs") or []}
    return {"forms": out}
