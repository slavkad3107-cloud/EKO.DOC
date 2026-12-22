"""Водный раздел ООС стройплощадки — детерминированно, без ИИ (этап 1, П12).

Из ООС объекта А (приёмочная проверка, СР-ПЭК № 15; СР-ЗАЯВ З11) программе ПЭК и заявке
НВОС нужны ответы: откуда вода на площадке (привозная / по договору / от
существующих сетей), есть ли мойка колёс и оборотная система, как решён
хоз-бытовой сток (биотуалеты с вывозом), что с ливневым стоком, есть ли
сброс в водные объекты и забор из них. Всё это — отдельные фразы текста:
«Обеспечение технической водой осуществляется привозной водой в цистернах»
(л. 36), «локальное сооружение марки «Мойдодыр» с системой оборотного
водоснабжения» (л. 49), «Временное канализование от санузлов – применение
биотуалетов», «Попадание ливневых сточных вод в водные объекты
исключается», «Забор водных ресурсов из водных объектов … не предусмотрен».

Чего в тексте нет — остаётся пустым (строка «», признак None). Отрицание в
той же части фразы («Система оборотного водоснабжения не предусматривается»
— объект В, л. 46, период эксплуатации) даёт False для оборотной системы и
мойки колёс и пропуск для воды/санузлов; утверждение в тексте всегда
сильнее отрицания. Каждое значение сопровождается листом и цитатой
(evidence) — для «Проверки данных».
"""
from __future__ import annotations

import re

FIELDS = ("supply", "recycled", "wheel_wash", "wheel_wash_note", "sanitary", "storm",
          "discharge_to_water_bodies", "intake_from_water_bodies")

_WHEEL = re.compile(r"мойк\w*\s+(?:\(очистк\w*\)\s+)?кол[её]с|пункт\w*\s+(?:мытья|мойки)|"
                    r"мойдодыр|нева\s*140|моечн\w+\s+пост", re.I)
_BRAND = re.compile(r"(?:марки\s+)?[«\"“]?(Мойдодыр(?:-[\w-]+)?|НЕВА\s*140\+?)[»\"”]?", re.I)
_RECYCLED = re.compile(r"оборотн\w+\s+(?:систем\w+\s+)?водоснабж|систем\w+\s+оборотн\w+\s+водоснабж|"
                       r"оборотн\w+\s+систем\w+|водооборотн", re.I)
_BIO = re.compile(r"биотуалет|мобильн\w+\s+туалетн\w+\s+кабин", re.I)
_SEPTIC = re.compile(r"септик|выгреб", re.I)
_SUPPLY = (
    (re.compile(r"привозн\w+\s+(?:питьев\w+\s+|техническ\w+\s+)?вод|водой\s+в\s+цистернах|"
                r"привоз\w*\s+воды", re.I), "привозная"),
    (re.compile(r"водоснабжени\w+[^.\n]{0,80}по\s+договору|по\s+договору[^.\n]{0,80}водоснабж", re.I),
     "по договору"),
    (re.compile(r"(?:водоснабжени\w+|водой|воды)[^.\n]{0,60}(?:от|из)\s+существующ\w+\s+"
                r"(?:сет\w+|водопровод\w*|источник\w*)", re.I), "от существующих сетей"),
)
_STORM = re.compile(r"[^.\n]{0,160}ливнев\w+[^.\n]{0,160}", re.I)
_STORM_KEY = re.compile(r"исключ|сброс|не\s+предусм|сбор\s+поверхностн|герметичн", re.I)
_NO_DISCHARGE = re.compile(
    r"(?:попадани\w+|сброс\w*)[^.\n]{0,100}в\s+водн\w+\s+объект\w*[^.\n]{0,60}(?:исключ|не\s+предусм)|"
    r"сброс\w*[^.\n]{0,80}(?:в\s+водн\w+\s+объект\w*|на\s+рельеф)[^.\n]{0,40}не\s+(?:предусм|производ|осуществл)|"
    r"сброс\w*\s+(?:сточных\s+вод\s+)?в\s+водн\w+\s+объект\w*\s+(?:отсутству|исключ|не\s+предусм)", re.I)
_NO_INTAKE = re.compile(r"забор\w*[^.\n]{0,80}(?:водн\w+\s+(?:объект|ресурс)\w*)[^.\n]{0,80}"
                        r"не\s+(?:предусм|производ|осуществл)|"
                        r"водозабор\w*[^.\n]{0,60}не\s+(?:предусм|производ)", re.I)
_CONSTRUCTION = re.compile(r"строительств|стройплощадк|строительн\w+\s+площадк|период\w*\s+(?:проведения\s+)?работ", re.I)
_SPAN = 220
# отрицание в той же части фразы, что и находка (объект В, л. 46: «Период
# эксплуатации. Система оборотного водоснабжения не предусматривается»).
# Часть фразы — до запятой/точки с запятой/скобки/точки: «в кабине биотуалета,
# что не требует дополнительного обустройства» (объект Б, л. 118) —
# отрицание относится к обустройству, а не к биотуалету, и не считается.
# «не требу…» отрицает саму находку только вплотную к ней («мойка колёс не
# требуется»); через другое сказуемое — нет: «Отходы при эксплуатации пункта
# мойки колес накапливаются непосредственно в корпусе установки и не требуют
# дополнительного обустройства» (объект Б, л. 98) — мойка есть.
_NEG = re.compile(r"не\s+предусм\w*|не\s+предусматр\w*|не\s+планир\w*|"
                  r"отсутств\w*|исключ\w*", re.I)
_NEG_NEAR = re.compile(r"не\s+требу\w*", re.I)
_NEG_NEAR_WORDS = 2
_CLAUSE_EDGE = re.compile(r"[.;:,()]|\n\s*\n")
_NEG_SPAN = 80


def _negated(text: str, a: int, b: int) -> bool:
    """Есть ли отрицание в пределах ±_NEG_SPAN знаков от находки text[a:b],
    не выходя за границу части фразы (запятая, точка, скобка); «не требу…» —
    только если между ним и находкой не больше _NEG_NEAR_WORDS слов."""
    lo = max(0, a - _NEG_SPAN)
    hi = min(len(text), b + _NEG_SPAN)
    edges = [m.end() for m in _CLAUSE_EDGE.finditer(text, lo, a)]
    if edges:
        lo = edges[-1]
    m = _CLAUSE_EDGE.search(text, b, hi)
    if m:
        hi = m.start()
    clause = text[lo:hi]
    if _NEG.search(clause):
        return True
    for nm in _NEG_NEAR.finditer(clause):
        s, e = lo + nm.start(), lo + nm.end()
        between = text[b:s] if s >= b else text[e:a]
        if len(re.findall(r"[а-яёa-z]{3,}", between, re.I)) <= _NEG_NEAR_WORDS:
            return True
    return False


def _sentence(text: str, pos: int) -> str:
    """Фраза вокруг позиции (от предыдущей точки до следующей), окно
    ≤ _SPAN знаков вокруг находки — чтобы ключевое слово было внутри цитаты."""
    a = max(0, text.rfind(".", 0, pos) + 1, pos - 120)
    b = text.find(".", pos)
    b = min(len(text), b + 1 if b >= 0 else pos + _SPAN, pos + _SPAN - 60)
    return re.sub(r"\s+", " ", text[a:b]).strip()


def empty() -> dict:
    return {"supply": "", "recycled": None, "wheel_wash": None, "wheel_wash_note": "",
            "sanitary": "", "storm": "", "discharge_to_water_bodies": None,
            "intake_from_water_bodies": None, "evidence": []}


_TOC_LINE = re.compile(r"\.{4,}|…{2,}")


def _is_toc(text: str, pos: int) -> bool:
    """Строка оглавления («… по оборотному водоснабжению ........ 46»)."""
    a = text.rfind("\n", 0, pos) + 1
    b = text.find("\n", pos)
    return bool(_TOC_LINE.search(text[a:b if b >= 0 else len(text)]))


def _prose_score(sentence: str) -> int:
    """Насколько фраза похожа на текст, а не на ячейки таблицы или обрывок:
    законченное предложение (с заглавной до точки) — +1, цифр больше 12 %
    (ячейки таблицы) — −2."""
    if not sentence:
        return -9
    digits = len(re.findall(r"\d", sentence))
    score = 0
    if re.match(r"^[А-ЯЁ]", sentence) and sentence.rstrip().endswith((".", ";")):
        score += 1
    if digits > len(sentence) * 0.12:
        score -= 2
    return score


def extract(doc) -> dict:
    """Водные решения по листам документа (ExtractedDoc). Среди находок
    каждого признака выбирается самая «текстовая» (фраза, а не ячейка
    таблицы и не строка оглавления), при равенстве — первая; у признака
    «вода» приоритет — привозная (стройплощадка), потом по договору, потом
    существующие сети (только в контексте строительства)."""
    out = empty()
    pages = list(getattr(doc, "pages", None) or []) or [getattr(doc, "text", "") or ""]
    # field → [(отрицание, −score, order, page, value, quote)]: утверждение
    # всегда выше отрицания (в ООС стройки «период эксплуатации: оборотное
    # водоснабжение не предусматривается» не отменяет мойку колёс стройки);
    # отрицание без утверждений даёт False с той же цитатой
    cands: dict[str, list[tuple]] = {}
    order = 0

    def add(field: str, value, page: int, quote: str, score: int, neg: bool = False) -> None:
        nonlocal order
        order += 1
        cands.setdefault(field, []).append((neg, -score, order, page, value, quote[:_SPAN]))

    brand = ""
    for pno, text in enumerate(pages, start=1):
        if not text:
            continue
        for m in _WHEEL.finditer(text):
            if _is_toc(text, m.start()):
                continue
            q = _sentence(text, m.start())
            neg = _negated(text, m.start(), m.end())
            near = text[max(0, m.start() - 300):m.end() + 400]
            sc = _prose_score(q) + (1 if _RECYCLED.search(near) else 0) \
                + (1 if re.search(r"кол[её]с", q, re.I) else 0)
            add("wheel_wash", not neg, pno, q, sc, neg)
            if not brand and not neg:
                bm = _BRAND.search(near)
                if bm:
                    brand = re.sub(r"\s+", " ", bm.group(1))
        for m in _RECYCLED.finditer(text):
            if _is_toc(text, m.start()):
                continue
            q = _sentence(text, m.start())
            neg = _negated(text, m.start(), m.end())
            add("recycled", not neg, pno, q, _prose_score(q), neg)
        m = next((x for x in _BIO.finditer(text)
                  if not _is_toc(text, x.start()) and not _negated(text, x.start(), x.end())), None)
        if m:
            near = text[m.start():m.start() + 500]
            val = "биотуалеты"
            if re.search(r"вывоз|обслуживаем\w+\s+специализирован|ассенизац", near, re.I):
                val += " с вывозом стоков"
            q = _sentence(text, m.start())
            add("sanitary", val, pno, q, _prose_score(q) + 1 + (1 if "вывоз" in val else 0))
        else:
            m = _SEPTIC.search(text)
            if m and _CONSTRUCTION.search(text[max(0, m.start() - 600):m.start() + 200]) \
                    and not _negated(text, m.start(), m.end()):
                q = _sentence(text, m.start())
                add("sanitary", "септик (выгреб) с вывозом", pno, q, _prose_score(q))
        for rank, (rx, label) in enumerate(_SUPPLY):
            m = rx.search(text)
            if not m or _is_toc(text, m.start()) or _negated(text, m.start(), m.end()):
                continue
            # «существующие сети» — только в контексте стройплощадки: для
            # здания в эксплуатации это сети самого объекта, не площадки
            if rank == 2 and not _CONSTRUCTION.search(text[max(0, m.start() - 800):m.start() + 300]):
                continue
            q = _sentence(text, m.start())
            add("supply", label, pno, q, 10 - rank * 3 + _prose_score(q))
        for sm in _STORM.finditer(text):
            s = sm.group(0)
            if not _STORM_KEY.search(s) or _is_toc(text, sm.start()):
                continue
            sc = _prose_score(s) + (3 if re.search(r"водн\w+\s+объект", s, re.I) else 0) \
                + (2 if re.search(r"исключ|не\s+предусм", s, re.I) else 0) \
                + (1 if re.search(r"сбор\s+поверхностн|герметичн|вывоз", s, re.I) else 0)
            add("storm", re.sub(r"\s+", " ", s).strip(" ;,"), pno, s, sc)
        m = _NO_DISCHARGE.search(text)
        if m and not _is_toc(text, m.start()):
            q = _sentence(text, m.start())
            add("discharge_to_water_bodies", False, pno, q, _prose_score(q))
        m = _NO_INTAKE.search(text)
        if m and not _is_toc(text, m.start()):
            q = _sentence(text, m.start())
            add("intake_from_water_bodies", False, pno, q, _prose_score(q))
    for field, lst in cands.items():
        lst.sort()
        _n, _s, _o, page, value, quote = lst[0]
        out[field] = value
        out["evidence"].append({"field": field, "page": page, "quote": quote})
    if out["wheel_wash"]:
        note = brand
        if out["recycled"]:
            note = (note + " " if note else "") + "с оборотной системой водоснабжения"
        out["wheel_wash_note"] = note.strip()
    out["evidence"].sort(key=lambda e: e["page"])
    return out


def has_data(water: dict) -> bool:
    return bool(water) and any(water.get(k) not in (None, "", []) for k in FIELDS)


def render_lines(water: dict, src_name: str) -> list[str]:
    if not has_data(water):
        return []
    parts = []
    if water.get("supply"):
        parts.append(f"вода: {water['supply']}")
    if water.get("wheel_wash"):
        parts.append("мойка колёс" + (f" ({water['wheel_wash_note']})" if water.get("wheel_wash_note") else ""))
    elif water.get("wheel_wash") is False:
        parts.append("мойки колёс нет")                 # отрицание в тексте — тоже факт
    if water.get("recycled") is False and not water.get("wheel_wash"):
        parts.append("оборотного водоснабжения нет")
    if water.get("sanitary"):
        parts.append(f"хоз-бытовой сток: {water['sanitary']}")
    if water.get("storm"):
        parts.append("ливневый сток: " + water["storm"][:80])
    if water.get("discharge_to_water_bodies") is False:
        parts.append("сброса в водные объекты нет")
    if water.get("intake_from_water_bodies") is False:
        parts.append("забора из водных объектов нет")
    pages = sorted({e["page"] for e in water.get("evidence") or []})
    if not parts:
        return []
    return [f"  ✓ {src_name}: водный раздел — " + "; ".join(parts)
            + (f" (листы {', '.join(map(str, pages[:6]))})" if pages else "")]


__all__ = ["FIELDS", "empty", "extract", "has_data", "render_lines"]
