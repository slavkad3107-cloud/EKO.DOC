"""Грунт по инженерно-экологическим изысканиям (ИЭИ) — без ИИ.

ПЛ-90 шаг 1 (волна ЗП-5, зона SV; задание P6-20, сводка ТХС С20). Технический
отчёт по результатам инженерно-экологических изысканий (вид документа
`survey`, intake/classify) несёт то, чего нет ни в одном другом документе
площадки: пробы почвы (грунта) по глубинам, содержание загрязнителей, Zc,
категорию загрязнения по СанПиН 1.2.3685-21 по слоям, биотест грунта (класс
опасности отхода) и рекомендации по использованию. Категория загрязнения и
класс опасности отхода — РАЗНЫЕ сущности (вердикт dex В8, a10): грунт,
сданный по акту как отход V класса, по изысканиям может быть «чрезвычайно
опасным» в верхнем слое.

Разбор — по листам PDF: `page.find_tables()` PyMuPDF только на листах-
кандидатах (интервал глубины «0,0-0,2» + проба/точка + мг/кг / категория / Zc
/ ПДК), для docx — таблицы python-docx; выводы — по тексту листов. Ничего не
подставляется: нормативы — только строки «ПДК, ОДК» / «Допустимый уровень»
самой таблицы, категории — только из таблиц и выводов документа.

Таблица проб бывает двух вёрсток: проба — строка (большинство отчётов) и
проба — столбец («Маркировка пробы»,
«Тип почвы», «глубина отбора, м» строками над пробами, вещества строками ниже;
_column_layout / _column_table). Таблица кратностей превышения без граф
категории и Zc — производная, не читается; графы
«Кратность превышения …» в таблице категорий пропускаются. Неразобранные
строки — одним сомнением на таблицу.

Запись `ctx.extra["soil"]` (один документ ИЭИ на площадку; повторный приём
того же файла запись заменяет, не дублирует; запись с пометкой `manual`
(ручная правка) не перезаписывается — сомнение в отчёте приёма):

  source:   {file, cipher, page}           — файл и шифр отчёта («12-34-ИЭИ»)
  samples:  [{point, sample_no, lab_no (лабораторный номер, если в таблице
              есть и он, и маркировка), depth_from, depth_to, soil_type, ph,
              values {вещество: число | «<0,05»}, units {вещество: «мг/кг»},
              zc, zc_text, category, category_from («table» | «layer»),
              category_page, category_zc, degree, exceed {вещество: {value,
              norm, norm_label, ratio, page}}, protocol, page, src_pages}]
  layers:   [{depth_from, depth_to, category, quote, page, basis («text» —
              вывод документа; «samples» — сводка таблицы проб), samples}]
  layers_zc:[{depth_from, depth_to, category, quote, page}] — по Zc
  biotest:  {protocol, protocols, hazard_class («V»), quote, page} | None
  recommendations: [{point, depth_from, depth_to, category, text, condition, page}]
  norms_in_doc:    [{label, kind («norm» | «kmax» | «background»), soil_type,
                     values {вещество: число}, basis {вещество: сноска}, page}]
  protocols: [{no, date, subject, topic, tables, quote, page}] — протоколы
             почвы/грунта, радиационных измерений и биотеста, на которые
             ссылается отчёт (Х-298: 11ри-12-34, 12ри-12-34 — сюда, а не в
             lab_results)
  doubts:   [строка] — таблица найдена, строка не разобрана; расхождения
  method:   «text»

Категории приводятся к словам таблицы 4.5 СанПиН 1.2.3685-21 в нижнем
регистре: «чистая», «допустимая», «умеренно опасная», «опасная»,
«чрезвычайно опасная»; цитата (quote) — как в документе. Лист — номер
страницы PDF (1-based), как во всём приёме.
"""
from __future__ import annotations

import re
from pathlib import Path

SOIL_KEY = "soil"
MANUAL_KEY = "manual"

CATEGORIES = ("чистая", "допустимая", "умеренно опасная", "опасная", "чрезвычайно опасная")
# темы протоколов, которые относятся к грунту участка (Х-298)
SOIL_TOPICS = ("почва/грунт", "радиационные измерения", "биотестирование")

_EPS = 1e-6

# ── нормализация текста ячеек ───────────────────────────────────────────────
# символьный шрифт Symbol в PDF: «» — «<», «» — «γ» и т. п.
_SYMBOL_GREEK = {"a": "α", "b": "β", "g": "γ", "d": "δ", "m": "μ"}


def _sym(ch: str) -> str:
    code = ord(ch)
    if code == 0xAD:                       # мягкий перенос вместо дефиса («0,0\xad0,2»)
        return "-"
    if 0xF020 <= code <= 0xF07E:
        c = chr(code - 0xF000)
        return _SYMBOL_GREEK.get(c, c)
    return ch


def _cell(c) -> str:
    """Текст ячейки: None → «», пробелы схлопнуты, «˂» / «‹» / Symbol → обычные знаки."""
    if c is None:
        return ""
    s = "".join(_sym(ch) for ch in str(c))
    s = s.replace("˂", "<").replace("‹", "<").replace("˃", ">").replace("›", ">")
    return re.sub(r"\s+", " ", s).strip()


def _low(s: str) -> str:
    return str(s or "").lower().replace("ё", "е")


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", "".join(_sym(ch) for ch in str(text or ""))).strip()


def _num(s) -> float | None:
    t = str(s or "").strip().replace(" ", "").replace(" ", "").replace(",", ".")
    if re.fullmatch(r"-?\d+(?:\.\d+)?", t):
        return float(t)
    return None


def fmt_num(x) -> str:
    """Число для отчёта: запятая, без лишних нулей (22.4 → «22,4», 145.0 → «145»)."""
    if isinstance(x, float):
        s = f"{x:.6f}".rstrip("0").rstrip(".")
        return s.replace(".", ",")
    return str(x)


def fmt_depth(x: float, plain_zero: bool = True) -> str:
    """Глубина: 0 → «0», 0.2 → «0,2», 3.0 → «3,0», 0.05 → «0,05»."""
    if plain_zero and abs(x) < _EPS:
        return "0"
    s = f"{x:.2f}"
    if s.endswith("0"):
        s = s[:-1]
    return s.replace(".", ",")


def layer_label(depth_from: float, depth_to: float) -> str:
    return f"{fmt_depth(depth_from)}–{fmt_depth(depth_to)} м"


def category(text) -> str | None:
    """Категория загрязнения по словам СанПиН 1.2.3685-21 (табл. 4.5) или None."""
    s = _low(_cell(text)).strip(" «»\"'*")
    if not s:
        return None
    if "чрезвычайно" in s:
        return "чрезвычайно опасная"
    if "умеренно" in s:
        return "умеренно опасная"
    if re.match(r"опасн", s):
        return "опасная"
    if re.match(r"допустим", s):
        return "допустимая"
    if re.match(r"чист", s):
        return "чистая"
    return None


_SOIL_WORDS = (("супес", "супесь"), ("суглин", "суглинок"), ("песо", "песок"), ("песч", "песок"),
               ("глин", "глина"), ("торф", "торф"), ("насыпн", "насыпной грунт"))


def soil_type(text) -> str:
    """Тип грунта по слову документа («для супеси» → «супесь»); «» — не назван."""
    s = _low(text)
    for stem, word in _SOIL_WORDS:
        if stem in s:
            return word
    return ""


# ── интервалы глубины ───────────────────────────────────────────────────────
_INTERVAL_RX = re.compile(r"^(\d+(?:[.,]\d+)?)\s*[-–—]\s*(\d+(?:[.,]\d+)?)\s*(?:м\.?)?$")
_INTERVAL_ANY_RX = re.compile(r"\d+[.,]\d+\s*[-–—]\s*\d+[.,]\d+")


def _interval(cell: str) -> tuple[float, float] | None:
    m = _INTERVAL_RX.match(_cell(cell))
    if not m:
        return None
    a, b = _num(m.group(1)), _num(m.group(2))
    if a is None or b is None or b <= a:
        return None
    return a, b


# ── листы-кандидаты и чтение таблиц ─────────────────────────────────────────
_SAMPLE_WORD_RX = re.compile(r"проб|точк")
_DATA_WORD_RX = re.compile(r"мг/кг|категори|(?<![a-zа-я])z[cс](?![a-zа-я])|пдк|одк|содержани")
_RECOMMEND_RX = re.compile(r"рекомендаци\w*\s+по\s+использовани")


def table_page(text: str) -> bool:
    """Лист, где может быть таблица проб грунта или рекомендаций по
    использованию: find_tables только на таких (отчёт ИЭИ — 100–300 листов)."""
    low = _low(_flat(text))
    if _RECOMMEND_RX.search(low):
        return True
    return bool(_INTERVAL_ANY_RX.search(low) and _SAMPLE_WORD_RX.search(low) and _DATA_WORD_RX.search(low))


def _frame_table(rows, bbox, page_rect) -> bool:
    """Рамка листа со штампом (find_tables видит её таблицей во весь лист)."""
    joined = _low(" ".join(_cell(c) for r in rows for c in r))
    if re.search(r"инв\.?\s*№\s*подп|взам\.?\s*инв", joined):
        return True
    try:
        return (bbox[3] - bbox[1]) > 0.8 * (page_rect[3] - page_rect[1])
    except Exception:
        return False


def pdf_tables(path, pages: list[int]) -> dict[int, list[dict]]:
    """Таблицы листов pages PDF: {лист: [{rows, head}]}; head — текст между
    предыдущей таблицей (или верхом листа) и этой таблицей (подпись
    «Таблица N – …», «Протокол № …»). Рамка листа со штампом отбрасывается."""
    import fitz

    out: dict[int, list[dict]] = {}
    with fitz.open(str(path)) as pdf:
        for n in pages:
            if not 1 <= n <= len(pdf):
                continue
            page = pdf[n - 1]
            try:
                found = page.find_tables().tables
            except Exception:
                continue
            rect = tuple(page.rect)
            content = []
            for t in found:
                rows = t.extract()
                if not rows or _frame_table(rows, tuple(t.bbox), rect):
                    continue
                content.append((tuple(t.bbox), rows))
            content.sort(key=lambda x: x[0][1])
            prev_y = rect[1]
            items = []
            for bbox, rows in content:
                head = ""
                if bbox[1] > prev_y:
                    try:
                        head = page.get_text("text", clip=fitz.Rect(rect[0], prev_y, rect[2], bbox[1])) or ""
                    except Exception:
                        head = ""
                items.append({"rows": rows, "head": head})
                prev_y = max(prev_y, bbox[3])
            if items:
                out[n] = items
    return out


def docx_tables(path) -> list[dict]:
    """Таблицы docx (python-docx) в форме таблиц PyMuPDF: ячейка, объединённая
    с левой или верхней, — None; head — абзацы над таблицей."""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = Document(str(path))
    out, buf = [], []
    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            buf.append(Paragraph(child, d).text)
        elif tag == "tbl":
            table = Table(child, d)
            rows, above = [], []
            for row in table.rows:
                cur, prev_tc = [], None
                for j, c in enumerate(row.cells):
                    tc = c._tc
                    if tc is prev_tc or (j < len(above) and above[j] is tc):
                        cur.append(None)
                    else:
                        cur.append(c.text)
                    prev_tc = tc
                above = [c._tc for c in row.cells]
                rows.append(cur)
            out.append({"rows": rows, "head": "\n".join(buf)})
            buf = []
    return out


TABLES_MISSING_KEY = "_tables_missing"


def pages_label(pages) -> str:
    """Листы списком с диапазонами: [47, 51, 52, 87, 88, 89, 90] → «47, 51–52, 87–90»."""
    nums = sorted({int(p) for p in pages or [] if str(p).isdigit()})
    parts: list[str] = []
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        parts.append(str(nums[i]) if i == j else f"{nums[i]}–{nums[j]}")
        i = j + 1
    return ", ".join(parts)


def page_models(doc) -> list[dict]:
    """Листы документа для разбора: [{page, text, tables}]. Текст — листы
    ExtractedDoc; таблицы — PDF (исходник или распознанный FineReader'ом
    ocr_path) только на листах-кандидатах, docx — все таблицы (лист None).
    Исходника нет (повторный разбор из кэша текстов) — только текст; если
    при этом есть листы-кандидаты таблиц проб, а ни исходного PDF, ни
    распознанного ocr_path нет, — models[0]["_tables_missing"] = [листы]
    (extract ставит сомнение, а не молчит; волна ЗП-6, INT-5)."""
    texts = list(getattr(doc, "pages", None) or []) or [str(getattr(doc, "text", "") or "")]
    models = [{"page": i, "text": t or "", "tables": []} for i, t in enumerate(texts, 1)]
    path = Path(getattr(doc, "path", "") or "")
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            cand = [m["page"] for m in models if table_page(m["text"])]
            if cand:
                src = path if path.is_file() else None
                ocr = getattr(doc, "ocr_path", None)
                if src is None and not (ocr and Path(ocr).is_file()):
                    models[0][TABLES_MISSING_KEY] = cand
                tables = pdf_tables(src, cand) if src is not None else {}
                if not tables and ocr and Path(ocr).is_file():
                    tables = pdf_tables(ocr, cand)
                for m in models:
                    m["tables"] = tables.get(m["page"], [])
        elif suffix == ".docx" and path.is_file():
            models.append({"page": None, "text": "", "tables": docx_tables(path)})
    except Exception:
        pass                               # таблицы не прочитались — разбор по тексту
    return models


# ── протоколы, на которые ссылается отчёт ───────────────────────────────────
# конец предложения: точка и прописная буква или номер раздела («…». 7.10 Результаты»)
_SENT_END_RX = re.compile(r"\.\s+(?=[А-ЯЁA-Z])|(?<=[»)\"])\.\s+(?=\d+(?:\.\d+)+\.?\s+[А-ЯЁ])")
# начало фразы-вывода внутри «предложения», которому предшествуют ячейки таблицы без точек
_PHRASE_START_RX = re.compile(r"(?<![а-яА-ЯёЁ])(?:По\s+(?:результатам|данным|степени|величине|содержанию)|"
                              r"Согласно|В\s+соответствии|Таким\s+образом|Вывод)")
_RESULT_RX = re.compile(r"(?<![а-яА-ЯёЁ])Результат\w*")
_PROTO_RX = re.compile(r"протокол\w*\s*(?=№|n\s*\d|\d)", re.I)
_PROTO_ITEM_RX = re.compile(
    r"\s*(?:,|;|\bи\b)?\s*(?:№|N(?=\s*\d))?\s*"
    r"(?P<no>[0-9A-Za-zА-Яа-яЁё][0-9A-Za-zА-Яа-яЁё\-/.]*[0-9A-Za-zА-Яа-яЁё])(?=[\s,;).]|$)"
    r"(?:\s*от\s*(?P<date>\d{1,2}\.\d{1,2}\.\d{2,4})\s*(?:г\.?|года)?)?")
_TABLE_REF_RX = re.compile(r"таблиц\w*\s*№?\s*((?:\d+\.)*\d+)(?:\s*[-–—]\s*((?:\d+\.)*\d+))?", re.I)
_CAPTION_RX = re.compile(r"(?:продолжение\s+)?таблиц[аы]\s*№?\s*((?:\d+\.)*\d+)", re.I)


def _sentence(flat: str, pos: int, end: int | None = None) -> tuple[int, int]:
    """Границы предложения вокруг позиции pos (конец — после end, если дан)."""
    start = 0
    for m in _SENT_END_RX.finditer(flat, 0, pos):
        start = m.end()
    m = _SENT_END_RX.search(flat, end if end is not None else pos)
    return start, (m.start() + 1 if m else len(flat))


def _quote_start(flat: str, s: int, pos: int) -> int:
    """Начало цитаты: последняя фраза-вывод («По результатам…», «По степени…»)
    между началом «предложения» s и позицией pos; иначе s."""
    last = None
    for m in _PHRASE_START_RX.finditer(flat, s, pos):
        last = m
    return last.start() if last else s


def _topic(subject: str) -> str:
    s = _low(subject)
    if re.search(r"грунтов\w*\s+вод|поверхностн\w*\s+вод|подземн\w*\s+вод|питьев|сточн|донн\w*\s+отлож", s):
        return "вода"
    if re.search(r"шум|вибрац|электромагн|(?<![а-я])эм[ип](?![а-я])|инфразвук", s):
        return "физические факторы"
    if re.search(r"радиац|радиолог|гамма|радон|(?<![а-я])мэд(?![а-я])|радионукл|(?<![а-я])ерн(?![а-я])|эроа", s):
        return "радиационные измерения"
    if "биотест" in s:
        return "биотестирование"
    if re.search(r"атмосфер|воздух", s):
        return "атмосферный воздух"
    if re.search(r"морфолог|отход", s):
        return "отходы"
    if re.search(r"почв|грунт", s):
        return "почва/грунт"
    return ""


def _expand_tables(a: str, b: str | None) -> list[str]:
    if not b:
        return [a]
    pa, pb = a.rsplit(".", 1), b.rsplit(".", 1)
    if len(pa) == 2 and len(pb) == 2 and pa[0] == pb[0] and pa[1].isdigit() and pb[1].isdigit():
        lo, hi = int(pa[1]), int(pb[1])
        if 0 <= hi - lo <= 20:
            return [f"{pa[0]}.{k}" for k in range(lo, hi + 1)]
    return [a, b]


def norm_protocol_no(no: str) -> str:
    return re.sub(r"\s+", "", _low(no))


def protocols_in_text(models: list[dict]) -> list[dict]:
    """Протоколы, на которые ссылается текст отчёта: «Таблица 3.1.5 – … Протокол
    № 12-1/24 от 01.02.2024 г.», «Результаты радиационных измерений на основании
    протоколов № 11ри-12-34 от 01.02.2024г., 12ри-12-34 от … приведены в
    таблицах 7.7.4-7.7.7». → [{no, date, subject, topic, tables, quote, page,
    _pos}] без повторов по номеру (таблицы объединяются)."""
    out: list[dict] = []
    seen: dict[str, dict] = {}
    for m in models:
        flat = _flat(m.get("text"))
        for p in _PROTO_RX.finditer(flat):
            s, e = _sentence(flat, p.start(), p.end())
            sent = flat[s:e]
            pos, items = p.end(), []
            while True:
                it = _PROTO_ITEM_RX.match(flat, pos)
                if not it or not re.search(r"\d", it.group("no")):
                    break
                if items and not it.group("date") and not re.match(r"\s*(?:,|;|\bи\b)?\s*№", flat[pos:it.end()]):
                    break                      # продолжение списка — только «, № …» или с датой
                items.append((it.group("no"), it.group("date") or ""))
                pos = it.end()
                if not it.group("date"):
                    break
            if not items:
                continue
            # «предложение» без точек тянет за собой ячейки таблицы выше: тема
            # и ссылки на таблицы — с подписи «Таблица N –» или с «Результаты …»
            prefix = flat[s:p.start()]
            caps = list(_CAPTION_RX.finditer(prefix))
            res_ = list(_RESULT_RX.finditer(prefix))
            cap = caps[-1] if caps else None
            r_ = res_[-1] if res_ else None
            if r_ is not None and (cap is None or r_.start() - cap.end() > 30):
                s2 = s + r_.start()
            elif cap is not None:
                s2 = s + cap.start()
            else:
                s2 = s
            sent = flat[s2:e]
            prefix = flat[s2:p.start()]
            subject = re.sub(r"^\s*(?:продолжение\s+)?таблиц[аы]\s*№?\s*(?:\d+\.)*\d+\s*[-–—]?\s*", "",
                             prefix, flags=re.I)
            subject = re.sub(r"\s*(?:на\s+основании|согласно|по\s+данным)\s*$", "", subject, flags=re.I).strip(" ,.")
            if not subject:
                subject = sent
            tables = []
            for t in _TABLE_REF_RX.finditer(sent):
                tables += _expand_tables(t.group(1), t.group(2))
            for no, date in items:
                key = norm_protocol_no(no)
                if key in seen:
                    rec = seen[key]
                    rec["tables"] = list(dict.fromkeys(rec["tables"] + tables))
                    if not rec["date"] and date:
                        rec["date"] = date
                    continue
                rec = {"no": no, "date": date, "subject": subject[:200], "topic": _topic(subject),
                       "tables": list(dict.fromkeys(tables)), "quote": sent[:400], "page": m.get("page"),
                       "_pos": (m.get("page") or 0, p.start())}
                seen[key] = rec
                out.append(rec)
    return out


# ── протоколы — заголовки листов (том приложений ИЭИ) ───────────────────────
# Волна ЗП-6 (H-5 / М5-13): в томе приложений ИЭИ протоколы лабораторий вшиты
# листами, и в тексте нет фраз-ссылок «на основании протоколов № …» — номер
# стоит в заголовке листа: «ПРОТОКОЛ ИСПЫТАНИЙ (ПОЧВЫ/ГРУНТА) № 100-1/24»,
# «Протокол № 11ри-12-34 радиационных измерений», «ПРОТОКОЛ ИСПЫТАНИЙ
# (ОТХОДОВ …) ⏎ № 3т00-1/24» (биотест грунта: смертность Daphnia magna).
# Тема — по заголовку (и строке за ним); заголовок «отходов» или без темы на
# листе с биотестом (токсичность, тест-объекты) — биотестирование; тема не
# названа — протокол в данные грунта не идёт (не выдумываем).
_PROTO_HEAD_RX = re.compile(
    r"(?:^|\n)[^\S\n]*протокол\w*(?P<head>[^\n№]{0,100}?)[^\S\n]*\n?[^\S\n]*"
    r"(?:№|N[sо°o]?(?=\s*\d))\s*(?P<no>[0-9A-Za-zА-Яа-яЁё][0-9A-Za-zА-Яа-яЁё\-/.]*[0-9A-Za-zА-Яа-яЁё])"
    r"(?P<tail>[^\n]{0,120})(?:\n(?P<next>[^\n]{0,120}))?", re.I)
_BIOTEST_PAGE_RX = re.compile(r"токсичн|daphnia|chlorella|ceriodaphnia|paramecium|биотест|"
                              r"кратност\w*\s+разбавлен", re.I)
_DATE_RX = re.compile(r"от\s*(\d{1,2}\.\d{1,2}\.\d{2,4})")
# номер для сравнения: путаница распознавания латиница / кириллица («11pu-l2-34»
# ≡ «11ри-12-34»), «т» / «1» («3100-1/24» ≡ «3т00-1/24»), «о» / «0»
_NO_SKELETON = str.maketrans({"p": "р", "u": "и", "a": "а", "e": "е", "c": "с", "x": "х", "y": "у",
                              "k": "к", "m": "м", "h": "н", "b": "в", "t": "1", "т": "1", "l": "1",
                              "i": "1", "|": "1", "o": "0", "о": "0"})


def protocol_skeleton(no: str) -> str:
    """Номер протокола для сравнения с учётом путаницы распознавания (OCR)."""
    return norm_protocol_no(no).translate(_NO_SKELETON)


def _ocr_noise(no: str) -> int:
    """Сколько знаков номера похожи на ошибку распознавания (латиница среди
    кириллицы, «о» вместо нуля, «l» вместо единицы); «т» — законная буква
    номера лаборатории («3т00-1/24»)."""
    low = norm_protocol_no(no)
    return sum(1 for ch in low if ch != "т" and ch.translate(_NO_SKELETON) != ch)


def dedupe_protocols(protocols: list[dict]) -> list[dict]:
    """Один протокол — одна запись: номера, совпавшие с учётом путаницы
    распознавания («11pu-l2-34» и «11ри-12-34» на соседних листах одного
    протокола), сливаются; остаётся написание с меньшим числом «ошибочных»
    знаков (при равенстве — первое), пустые тема, дата и таблицы
    дополняются из повтора."""
    out: list[dict] = []
    by: dict[str, dict] = {}
    for p in protocols:
        key = protocol_skeleton(p.get("no"))
        q = by.get(key)
        if q is None:
            by[key] = p
            out.append(p)
            continue
        if _ocr_noise(p.get("no")) < _ocr_noise(q.get("no")):
            q["no"] = p["no"]
        for k in ("topic", "date", "subject"):
            if not q.get(k) and p.get(k):
                q[k] = p[k]
        q["tables"] = list(dict.fromkeys(list(q.get("tables") or []) + list(p.get("tables") or [])))
    return out


def header_protocols(models: list[dict], known: list[dict] | None = None) -> list[dict]:
    """Протоколы по заголовкам листов (том приложений ИЭИ) → записи того же
    вида, что у protocols_in_text ({no, date, subject, topic, tables, quote,
    page, _pos}); номера, уже известные (known — ссылки текста) или
    повторённые на следующих листах (продолжение протокола, нижний
    колонтитул «Протокол № … Страница 2»), — один раз. У известного протокола
    без темы (ссылка-заголовок без фразы о результатах) тема берётся из
    заголовка листа; названная тема не заменяется."""
    known_by = {protocol_skeleton(p.get("no")): p for p in known or []}
    seen = set(known_by)
    out: list[dict] = []
    for m in models:
        text = "".join(_sym(ch) for ch in str(m.get("text") or ""))
        for h in _PROTO_HEAD_RX.finditer(text):
            s = h.group(0)
            if not text[h.start() + len(s) - len(s.lstrip())].isupper():
                continue                       # «…данные ⏎ протоколов № …» — продолжение фразы, не заголовок
            no = h.group("no")
            if not re.search(r"\d", no) or len(no) < 2:
                continue
            key = protocol_skeleton(no)
            line = _flat(f"{h.group('head')} {h.group('tail')} {h.group('next') or ''}")
            topic = _topic(_flat(f"{h.group('head')} {h.group('tail')}")) or _topic(line)
            if topic in ("", "отходы") and _BIOTEST_PAGE_RX.search(text):
                topic = "биотестирование"
            d = _DATE_RX.search(f"{h.group('tail')} {h.group('next') or ''}")
            if key in seen:
                k = known_by.get(key)
                if k is not None and not k.get("topic") and topic:
                    k["topic"] = topic
                    if not k.get("date") and d:
                        k["date"] = d.group(1)
                if k is not None and _ocr_noise(no) < _ocr_noise(k.get("no")):
                    k["no"] = no                   # заголовок прочитан чище ссылки
                continue
            seen.add(key)
            out.append({"no": no, "date": d.group(1) if d else "", "subject": _flat(h.group("head")).strip(" ,.")[:200],
                        "topic": topic, "tables": [], "quote": _flat(h.group(0))[:400], "page": m.get("page"),
                        "_pos": (m.get("page") or 0, h.start())})
    return out


# ── шапка таблицы ───────────────────────────────────────────────────────────
_NORM_LABEL_RX = re.compile(r"пдк|одк|допустим\w*\s+уров|[kк]\s*(?:max|мах)|фонов|(?<![а-я])фон(?![а-я])")


def _norm_kind(label: str) -> str:
    """Вид строки (графы) нормативов: kmax — «Кmax»; background — «Фон» /
    «фоновое»; norm — «ПДК, ОДК» / «Допустимый уровень» (только по ним
    считаются превышения)."""
    low = _low(label)
    if re.search(r"[kк]\s*(?:max|мах)", low):
        return "kmax"
    if re.search(r"фонов|(?<![а-я])фон(?![а-я])", low):
        return "background"
    return "norm"
_FOOT_RX = re.compile(r"(?:^|[;\s])(\d)\)\s*([^;]+)")
_UNIT_RX = re.compile(r",?\s*(мкг/кг|мг/кг|ммоль/100\s*г|г/кг|%|ед\.\s*р[нh])\s*\*?\s*$")


def _header(rows: list[list]) -> tuple[int | None, list[list[str]]]:
    """Индекс первой строки данных (ячейка — один интервал глубины) и подписи
    колонок: части шапки сверху вниз; ячейка верхней строки, объединённая по
    горизонтали (None, а под ней — подпись), берёт подпись группы слева."""
    h = None
    for i, r in enumerate(rows):
        if any(_interval(c) for c in r):
            h = i
            break
    head_rows = rows[:h] if h is not None else rows[:3]
    ncols = max((len(r) for r in rows), default=0)
    labels: list[list[str]] = [[] for _ in range(ncols)]
    for ri, r in enumerate(head_rows):
        r = list(r) + [None] * (ncols - len(r))
        nxt = list(head_rows[ri + 1]) + [None] * ncols if ri + 1 < len(head_rows) else None
        for j in range(ncols):
            c = r[j]
            if c is None and nxt is not None and _cell(nxt[j]):
                k = j - 1
                while k >= 0 and r[k] is None:
                    k -= 1
                c = r[k] if k >= 0 else None
            t = _cell(c)
            if t and (not labels[j] or labels[j][-1] != t):
                labels[j].append(t)
    return h, labels


_ZC_RX = re.compile(r"(?<![a-zа-я])z[cс](?![a-zа-я])")
_PH_RX = re.compile(r"(?<![а-яa-z])(?:p|р)(?:h|н)(?![а-яa-z])")
_LAB_NO_RX = re.compile(r"лаборатор\w*\s+(?:номер|№|шифр|код)")
_SAMPLE_NO_RX = re.compile(r"№\s*проб|номер\s+проб|проба\s*№|код\s+проб|шифр\s+проб|маркировк\w*\s+проб|^проба$")
_POINT_RX = re.compile(r"точк|площадк|скважин|шурф")
_SOIL_TYPE_RX = re.compile(r"тип\s+(?:почв|грунт)|вид\s+грунт")
# слова типа грунта — не вещество (перевёрнутая таблица дала «вещество супесь»)
_SOIL_NAMES = {w for _s, w in _SOIL_WORDS} | {"почва", "грунт"}


def _category_field(lab: str, has_zc: bool) -> str:
    """Поле записи для графы категории загрязнения с подписью lab (нижний
    регистр): «итоговая» — category; по Zc вместе с кратностью превышения
    фона / ПДК / ОДК («Категория загрязнения по величине Zc и кратности
    превышения фоновых значений») — category (комплексная); только по
    Zc — category_zc; без уточнения — category_zc, если в таблице есть графа Zc,
    иначе category."""
    if "итогов" in lab:
        return "category"
    if _ZC_RX.search(lab):
        return "category" if re.search(r"кратност|пдк|одк|фонов", lab) else "category_zc"
    return "category_zc" if has_zc else "category"


def _roles(labels: list[list[str]]) -> tuple[dict, dict, bool, bool]:
    """Роли колонок: depth, sample_no, lab_no, point, soil_type, ph, zc,
    category, category_zc, degree → индекс; вещества {j: (имя, единица)};
    признак таблицы концентраций; признак таблицы кратностей превышения.
    Графы «Кратность превышения …» — производные, не вещества и не роли."""
    roles: dict[str, int] = {}
    subs: dict[int, tuple[str, str | None]] = {}
    joined = [_low(" / ".join(parts)) for parts in labels]
    exceed_table = any("кратност" in j for j in joined)
    conc_table = any(re.search(r"содержан|мг/кг|мкг/кг|концентрац", j) for j in joined)
    has_zc = any(_ZC_RX.search(j) and "категори" not in j for j in joined)
    cat_fields: dict[str, list[int]] = {}
    for j, parts in enumerate(labels):
        if not parts:
            continue
        lab = joined[j]
        if "глубин" in lab and "depth" not in roles:
            roles["depth"] = j
        elif _LAB_NO_RX.search(lab) and "lab_no" not in roles:
            roles["lab_no"] = j
        elif _SAMPLE_NO_RX.search(lab) and "sample_no" not in roles:
            roles["sample_no"] = j
        elif _POINT_RX.search(lab) and "point" not in roles:
            roles["point"] = j
        elif _SOIL_TYPE_RX.search(lab) and "soil_type" not in roles:
            roles["soil_type"] = j
        elif _PH_RX.search(lab) and "ph" not in roles:
            roles["ph"] = j
        elif _ZC_RX.search(lab) and "категори" not in lab and "zc" not in roles:
            roles["zc"] = j
        elif "категори" in lab and ("итогов" in lab or len(parts) == 1):
            cat_fields.setdefault(_category_field(lab, has_zc), []).append(j)
        elif "категори" in lab:
            continue                       # категория по отдельному веществу (Ч/Д/О/ЧО)
        elif "степен" in lab and "загрязн" in lab:
            roles["degree"] = j
        elif "кратност" in lab or re.search(r"ед\.?\s*изм|уровень\s+загрязн|примечан", lab):
            continue
        elif conc_table:
            name = _UNIT_RX.sub("", parts[-1]).strip(" ,")
            unit = None
            for part in (parts[-1], parts[0]):
                u = re.search(r"(мкг/кг|мг/кг|ммоль/100\s*г|г/кг)", _low(part))
                if u:
                    unit = u.group(1)
                    break
            if name and not re.fullmatch(r"[\d\s.,]+", name) and _low(name) not in _SOIL_NAMES:
                subs[j] = (name, unit)
    for field, cands in cat_fields.items():
        final = [j for j in cands if "итогов" in joined[j]]
        roles.setdefault(field, (final or cands)[0])  # «итоговая» важнее графы без уточнения
    return roles, subs, conc_table, exceed_table


def _value(cell: str):
    s = _cell(cell)
    if not s or s in ("-", "–", "—"):
        return None
    n = _num(s)
    if n is not None:
        return n
    return s


def _norm_value(cell: str) -> tuple[float | None, str]:
    """Значение норматива и номер сноски («22)» → 2, «2»; «0,52)» → 0,5, «2»)."""
    s = _cell(cell)
    m = re.fullmatch(r"(.*\d)(\d)\)", s)
    if m:
        return _num(m.group(1)), m.group(2)
    return _num(s), ""


def _protocol_for_table(head: str, refs: dict[str, list[str]]) -> str:
    """Протокол таблицы: «Протокол № …» в подписи над ней или протоколы,
    на которые текст отчёта ссылается для таблицы с этим номером."""
    flat = _flat(head)
    caps = list(_CAPTION_RX.finditer(flat))
    tail = flat[caps[-1].end():] if caps else flat
    m = re.search(r"протокол\w*\s*№\s*([0-9A-Za-zА-Яа-яЁё][0-9A-Za-zА-Яа-яЁё\-/.]*[0-9A-Za-zА-Яа-яЁё])", tail, re.I)
    if m:
        return m.group(1)
    if caps:
        nos = refs.get(caps[-1].group(1)) or []
        return ", ".join(nos)
    return ""


# ── разбор таблиц ───────────────────────────────────────────────────────────
class _State:
    def __init__(self):
        self.samples: dict[tuple, dict] = {}
        self.order: list[tuple] = []
        self.norms: list[dict] = []
        self.recs: list[dict] = []
        self.doubts: list[str] = []
        self.sample_tables = 0


def _where(page) -> str:
    return f"лист {page}" if page else "таблица docx"


def _put_sample(st: _State, page, sample_no: str, point: str, iv: tuple[float, float], *, lab_no: str = "",
                soil: str = "", ph: str | None = None, zc: str | None = None, cats=(), degree: str = "",
                values=(), protocol: str = "", zc_role: bool = False) -> None:
    """Одна проба (строка таблицы или столбец таблицы «в столбцах») → st.samples
    (та же проба из другой таблицы дополняется). ph / zc — текст ячейки или None
    (графы нет); cats — [(поле, текст ячейки)]; values — [(вещество, единица,
    текст ячейки)]. Расхождения между таблицами — сомнением."""
    key = (sample_no or f"точка {point}", iv[0], iv[1])
    s = st.samples.get(key)
    if s is None:
        s = {"point": point, "sample_no": sample_no, "lab_no": "", "depth_from": iv[0], "depth_to": iv[1],
             "soil_type": "", "ph": None, "values": {}, "units": {}, "zc": None, "zc_text": "",
             "category": None, "category_from": "", "category_page": None, "category_zc": None,
             "degree": "", "exceed": {}, "protocol": "", "page": page, "src_pages": {}}
        st.samples[key] = s
        st.order.append(key)
    sp = s["src_pages"]
    who = f"{key[0]} {layer_label(iv[0], iv[1])}"
    if lab_no and not s["lab_no"]:
        s["lab_no"] = lab_no
    if soil and not s["soil_type"]:
        s["soil_type"] = soil_type(soil) or _low(soil)
    if ph is not None and s["ph"] is None:
        s["ph"] = _num(ph)
    if zc is not None and zc not in ("", "-", "–", "—"):
        n = _num(zc)
        if n is None:
            inner = re.search(r"\((\d+(?:[.,]\d+)?)\)", zc)
            n = _num(inner.group(1)) if inner else None
            s["zc_text"] = zc
        if n is not None:
            s["zc"] = n
            sp["zc"] = page
    for field, text in cats:
        if not text:
            continue
        cat = category(text)
        if cat is None:
            st.doubts.append(f"{_where(page)}: категория «{text}» у пробы {who} не распознана")
            continue
        if s[field] and s[field] != cat:
            st.doubts.append(f"{_where(page)}: у пробы {who} в таблицах разные категории: «{s[field]}» и «{cat}»")
            continue
        s[field] = cat
        sp[field] = page
        if field == "category":
            s["category_from"], s["category_page"] = "table", page
    if degree and not s["degree"]:
        s["degree"] = degree
    got = False
    for name, unit, cell in values:
        v = _value(cell)
        if v is None:
            continue
        if name in s["values"] and s["values"][name] != v:
            st.doubts.append(f"{_where(page)}: у пробы {who} {name} в таблицах разный: {s['values'][name]} и {v}")
            continue
        s["values"][name] = v
        if unit:
            s["units"][name] = unit
        got = True
    if got:
        sp.setdefault("values", [])
        if page not in sp["values"]:
            sp["values"].append(page)
    if protocol and not s["protocol"] and (got or zc_role):
        s["protocol"] = protocol


def _bad_rows_doubt(st: _State, where: str, bad: list[str], parsed: int) -> None:
    """Одно сводное сомнение на таблицу (не по сомнению на строку)."""
    if not parsed:
        tail = f" (строк {len(bad)}, первая: «{bad[0][:120]}»)" if bad else ""
        st.doubts.append(f"{where} найдена, но ни одна проба не разобрана{tail}")
    elif bad:
        more = f" и ещё {len(bad) - 1}" if len(bad) > 1 else ""
        st.doubts.append(f"{where}: строка не разобрана — «{bad[0][:120]}»{more}")


# ── таблица «в столбцах»: пробы — столбцы, вещества — строки ────────────────
_DEPTH_LABEL_RX = re.compile(r"глубин|(?:горизонт|интервал)\w*\s+(?:отбор|опробован)")
_POINT_HINT_RX = re.compile(r"(?:точк|скважин|шурф)\w*\s*№?\s*(\d[\w.\-/]*)", re.I)
_NAME_COL_RX = re.compile(r"показател|веществ|компонент|наименован|загрязнител|элемент|ингредиент|параметр")
_UNIT_ANY_RX = re.compile(r"(мкг/кг|мг/кг|ммоль/100\s*г|г/кг)")
_SKIP_ATTR_RX = re.compile(r"координат|дата|время|описани|цвет")


def _column_layout(rows: list[list]) -> tuple[int, list[int]] | None:
    """Таблица проб «в столбцах»: строка глубин с двумя и больше интервалами,
    подпись «глубина отбора» — в той же строке левее интервалов или в строке
    над первым интервалом (объединённая во всю ширину столбцов проб: над
    остальными интервалами пусто). → (индекс строки глубин, столбцы проб) или
    None (обычная таблица: проба — строка)."""
    for i, r in enumerate(rows):
        cells = [_cell(c) for c in r]
        ivs = [j for j, c in enumerate(cells) if _interval(c)]
        if len(ivs) < 2:
            continue
        if _DEPTH_LABEL_RX.search(_low(" ".join(cells[:ivs[0]]))):
            return i, ivs
        if i > 0:
            prev = [_cell(c) for c in rows[i - 1]] + [""] * len(cells)
            if _DEPTH_LABEL_RX.search(_low(prev[ivs[0]])) and not any(prev[j] for j in ivs[1:]):
                return i, ivs
    return None


def _attr_role(lab: str) -> str | None:
    """Роль строки-признака пробы таблицы «в столбцах» по подписи (нижний регистр)."""
    if _DEPTH_LABEL_RX.search(lab):
        return "depth"
    if _LAB_NO_RX.search(lab):
        return "lab_no"
    if _SAMPLE_NO_RX.search(lab) or "маркировк" in lab:
        return "sample_no"
    if _SOIL_TYPE_RX.search(lab):
        return "soil_type"
    if _POINT_RX.search(lab):
        return "point"
    if _SKIP_ATTR_RX.search(lab):
        return "skip"
    return None


def _column_table(rows: list[list], lay: tuple[int, list[int]], t: dict, page, refs: dict, st: _State) -> None:
    """Разбор таблицы «в столбцах»: над строкой глубин — строки-признаки
    («Маркировка пробы», «Тип почвы», «Лабораторный номер пробы»: подпись во
    всю ширину столбцов проб, под ней значения по пробам, или подпись левее
    значений); ниже — строки показателей (pH, вещества, Zc, категория);
    графы «ПДК/ОДК» / «Фон» слева от проб — нормативы. Точка — из подписи
    группы («Точка 1. Координаты …»). Неразобранные строки — одним сомнением
    на таблицу."""
    d, cols = lay
    ncols = max(len(r) for r in rows)
    raw = [list(r) + [None] * (ncols - len(r)) for r in rows]
    grid = [[_cell(c) for c in r] for r in raw]
    first = cols[0]
    other = [c for c in range(ncols) if c not in cols]
    where = f"{_where(page)}: таблица проб в столбцах"
    st.sample_tables += 1
    bad: list[str] = []
    attrs: dict[str, list[str]] = {}
    group: list[str] = []
    pending, point_hint = "", ""
    for r in grid[:d]:
        vals = [r[j] for j in cols]
        if not any(vals[1:]):
            if vals[0]:                    # подпись во всю ширину столбцов проб
                if pending:
                    group.append(pending)
                pending = vals[0]
                m = _POINT_HINT_RX.search(vals[0])
                if m and not point_hint:
                    point_hint = m.group(1).rstrip(".")
            continue
        lab = pending or " ".join(r[c] for c in other if c < first and r[c])
        pending = ""
        role = _attr_role(_low(lab))
        if role is None:
            bad.append(f"{lab or '—'}: {' | '.join(v for v in vals if v)}")
        elif role != "skip":
            attrs.setdefault(role, vals)
    if pending:
        group.append(pending)
    hdr = {c: " / ".join(dict.fromkeys(grid[i][c] for i in range(d + 1) if grid[i][c])) for c in other}
    name_col = next((c for c in other if c < first and _NAME_COL_RX.search(_low(hdr[c]))), None)
    norm_cols = {c: _norm_kind(hdr[c]) for c in other
                 if c != name_col and hdr[c] and _NORM_LABEL_RX.search(_low(hdr[c]))}
    unit_col = next((c for c in other if c != name_col and re.search(r"ед\.?\s*изм|единиц\w*\s+измер", _low(hdr[c]))),
                    None)
    unit_all = None
    for txt in group + ([hdr[name_col]] if name_col is not None else []):
        u = _UNIT_ANY_RX.search(_low(txt))
        if u:
            unit_all = u.group(1)
            break

    def row_name(r: list[str]) -> str:
        if name_col is not None and r[name_col]:
            return r[name_col]
        for c in range(first):
            if c in norm_cols or c == unit_col:
                continue
            if r[c] and not re.fullmatch(r"[\d\s.,)]+", r[c]):
                return r[c]
        return ""

    names = [_low(row_name(r)) for r in grid[d + 1:]]
    has_zc = any(_ZC_RX.search(n) and "категори" not in n for n in names)
    per = [{"ph": None, "zc": None, "cats": [], "degree": "", "values": [], "protocol": ""} for _ in cols]
    norms = {c: {"label": hdr[c], "kind": kind, "soil_type": soil_type(hdr[c]), "values": {}, "basis": {},
                 "page": page} for c, kind in norm_cols.items()}
    foot: dict[str, str] = {}
    for i in range(d + 1, len(grid)):
        r = grid[i]
        filled = [c for c in r if c]
        if not filled:
            continue
        vals: list[str] = []
        for k, j in enumerate(cols):
            v = r[j]
            if raw[i][j] is None and k > 0:        # ячейка объединена с левой — то же значение
                v = vals[-1]
            vals.append(v)
        if not any(vals):
            if len(set(filled)) == 1:
                for fm in _FOOT_RX.finditer(filled[0]):     # сноски «1) ПДК согласно …»
                    foot[fm.group(1)] = fm.group(2).strip(" .")
                continue                           # подзаголовок / примечание одной ячейкой
            bad.append(" | ".join(filled))
            continue
        name = row_name(r)
        nl = _low(name).strip(" =:*")
        if not nl:
            bad.append(" | ".join(filled))
            continue
        role = _attr_role(nl)
        if "категори" in nl:
            field = _category_field(nl, has_zc)
            for k in range(len(cols)):
                per[k]["cats"].append((field, vals[k]))
        elif _ZC_RX.search(nl):
            for k in range(len(cols)):
                per[k]["zc"] = vals[k]
        elif _PH_RX.search(nl):
            for k in range(len(cols)):
                per[k]["ph"] = vals[k]
        elif "степен" in nl and "загрязн" in nl:
            for k in range(len(cols)):
                per[k]["degree"] = vals[k]
        elif re.match(r"протокол", nl):            # «Протокол №» по пробам — протокол пробы, не вещество
            for k in range(len(cols)):
                per[k]["protocol"] = re.sub(r"^№\s*", "", vals[k]).strip()
        elif "кратност" in nl or role == "skip":
            continue
        elif role is not None:
            attrs.setdefault(role, vals)           # признак пробы ниже строки глубин
        else:
            sub = _UNIT_RX.sub("", name).strip(" ,")
            if not sub or _low(sub) in _SOIL_NAMES:
                bad.append(" | ".join(filled))
                continue
            u = _UNIT_ANY_RX.search(_low(name)) or (
                _UNIT_ANY_RX.search(_low(r[unit_col])) if unit_col is not None else None)
            unit = u.group(1) if u else unit_all
            for k in range(len(cols)):
                per[k]["values"].append((sub, unit, vals[k]))
            for c, nrm in norms.items():
                v, fn = _norm_value(r[c])
                if v is not None:
                    nrm["values"][sub] = v
                    if fn:
                        nrm["basis"][sub] = fn
    ids, labs = attrs.get("sample_no"), attrs.get("lab_no")
    pts, soils = attrs.get("point"), attrs.get("soil_type")
    protocol = _protocol_for_table(t.get("head") or "", refs)
    made = 0
    for k, j in enumerate(cols):
        iv = _interval(grid[d][j])
        ln = labs[k] if labs else ""
        sn = (ids[k] if ids else "") or ln
        pt = (pts[k] if pts else "") or point_hint
        if (sn and _interval(sn)) or (pt and _interval(pt)):
            bad.append(f"столбец {layer_label(*iv)}: номер пробы «{sn or pt}» — интервал глубины")
            continue
        if not sn and not pt:
            bad.append(f"столбец {layer_label(*iv)}: нет ни номера пробы, ни точки")
            continue
        p = per[k]
        _put_sample(st, page, sn, pt, iv, lab_no=ln if ln != sn else "",
                    soil=soils[k] if soils else "", ph=p["ph"], zc=p["zc"], cats=p["cats"], degree=p["degree"],
                    values=p["values"], protocol=p["protocol"] or protocol, zc_role=p["zc"] is not None)
        made += 1
    for nrm in norms.values():
        if nrm["values"]:
            nrm["basis"] = {k: foot.get(fn, fn) for k, fn in nrm["basis"].items()}
            st.norms.append(nrm)
    _bad_rows_doubt(st, where, bad, made)


def _sample_table(t: dict, page, refs: dict, st: _State) -> None:
    rows = [list(r) for r in (t.get("rows") or [])]
    lay = _column_layout(rows)
    if lay is not None:
        _column_table(rows, lay, t, page, refs, st)
        return
    h, labels = _header(rows)
    roles, subs, conc, exceed = _roles(labels)
    if exceed and not ({"category", "category_zc", "zc"} & set(roles)):
        return                             # таблица кратностей превышения — производная
    if "depth" not in roles or not ({"sample_no", "lab_no", "point"} & set(roles)):
        return
    if not (subs or {"ph", "zc", "category", "category_zc"} & set(roles)):
        return
    st.sample_tables += 1
    protocol = _protocol_for_table(t.get("head") or "", refs)
    if h is None:
        st.doubts.append(f"{_where(page)}: таблица проб грунта найдена, но строки проб не разобраны "
                         f"(нет ячейки с интервалом глубины «0,0-0,2»)")
        return
    ncols = max(len(r) for r in rows)
    point = ""
    last_norm: dict | None = None
    foot: dict[str, str] = {}
    table_norms: list[dict] = []
    parsed = 0
    bad: list[str] = []
    for r in rows[h:]:
        cells = [_cell(c) for c in r] + [""] * (ncols - len(r))
        filled = [c for c in cells if c]
        if not filled:
            continue
        first = cells[0]
        if len(set(filled)) == 1 and re.match(r"^(?:\d\)|\*|«-»|-\s*-)", filled[0]):
            for fm in _FOOT_RX.finditer(filled[0]):     # сноски «1) ПДК согласно …; 2) ОДК …»
                foot[fm.group(1)] = fm.group(2).strip(" .")
            continue
        depth_cell = cells[roles["depth"]]
        iv = _interval(depth_cell)
        id_cells = " ".join(cells[roles[k]] for k in ("sample_no", "point", "depth", "soil_type") if k in roles)
        is_norm = bool(_NORM_LABEL_RX.search(_low(first))) and not iv
        cont_norm = (not first and last_norm is not None and not iv and bool(soil_type(id_cells)))
        if is_norm or cont_norm:
            label = first if is_norm else last_norm["label"]
            kind = ("kmax" if re.search(r"[kк]\s*(?:max|мах)", _low(label))
                    else "background" if "фонов" in _low(label) else "norm")
            vals, basis = {}, {}
            for j, (name, _u) in subs.items():
                v, fn = _norm_value(cells[j])
                if v is not None:
                    vals[name] = v
                    if fn:
                        basis[name] = fn
            row = {"label": label, "kind": kind,
                   "soil_type": soil_type(id_cells.replace(first, "") if is_norm else id_cells) or soil_type(label),
                   "values": vals, "basis": basis, "page": page}
            table_norms.append(row)
            last_norm = row
            continue
        if not iv:
            if len(set(filled)) == 1 and len(filled[0]) > 25:
                continue                       # примечание под таблицей одной объединённой ячейкой
            bad.append(" | ".join(filled))
            continue
        last_norm = None
        if "point" in roles and cells[roles["point"]]:
            point = cells[roles["point"]]
        lab_no = cells[roles["lab_no"]] if "lab_no" in roles else ""
        sample_no = (cells[roles["sample_no"]] if "sample_no" in roles else "") or lab_no
        pt = point if "point" in roles else ""
        if (sample_no and _interval(sample_no)) or (pt and _interval(pt)):
            bad.append(f"номер пробы «{sample_no or pt}» — интервал глубины: {' | '.join(filled)}")
            continue                           # не проба: таблица свёрстана иначе
        if not sample_no and not pt:
            bad.append(f"нет номера пробы и точки: {' | '.join(filled)}")
            continue
        parsed += 1
        cats = [(f, cells[roles[f]]) for f in ("category", "category_zc") if f in roles]
        _put_sample(st, page, sample_no, pt, iv, lab_no=lab_no if lab_no != sample_no else "",
                    soil=cells[roles["soil_type"]] if "soil_type" in roles else "",
                    ph=cells[roles["ph"]] if "ph" in roles else None,
                    zc=cells[roles["zc"]] if "zc" in roles else None, cats=cats,
                    degree=cells[roles["degree"]] if "degree" in roles else "",
                    values=[(name, unit, cells[j]) for j, (name, unit) in subs.items()],
                    protocol=protocol, zc_role="zc" in roles)
    for row in table_norms:
        row["basis"] = {k: foot.get(fn, fn) for k, fn in row["basis"].items()}
        st.norms.append(row)
    _bad_rows_doubt(st, f"{_where(page)}: таблица проб грунта", bad, parsed)


_POINT_DEPTH_RX = re.compile(r"точк\w*\s*№?\s*(\d+)\D{0,6}?(\d+[.,]\d+)\s*[-–—]\s*(\d+[.,]\d+)\s*м", re.I)


def _recommend_table(t: dict, page, st: _State) -> None:
    rows = [[_cell(c) for c in r] for r in (t.get("rows") or [])]
    if not any("использовани" in _low(c) for r in rows for c in r):
        return
    for r in rows:
        cells = [c for c in r if c]
        if not cells:
            continue
        pd = next((_POINT_DEPTH_RX.search(c) for c in cells if _POINT_DEPTH_RX.search(c)), None)
        use = [c for c in cells if re.search(r"использовани|вывоз|утилизац|отсыпк", _low(c))
               and not _POINT_DEPTH_RX.search(c)]
        if pd and use:
            text = next((c for c in use if not _low(c).startswith("содержание")), use[-1])
            cond = next((c for c in cells if c != text and not _POINT_DEPTH_RX.search(c)), "")
            st.recs.append({"point": pd.group(1), "depth_from": _num(pd.group(2)), "depth_to": _num(pd.group(3)),
                            "category": None, "text": text, "condition": cond, "page": page})
            continue
        cat = category(cells[0]) if len(cells) >= 2 else None
        if cat and use and cells[0] not in use and len(_low(cells[0])) <= 30:
            st.recs.append({"point": "", "depth_from": None, "depth_to": None, "category": cat,
                            "text": use[0], "condition": "", "page": page})


# ── выводы текстом ──────────────────────────────────────────────────────────
_CAT_TEXT_RX = re.compile(r"категори\w*\s+загрязнени\w*\s*[«\"„“]\s*([^»\"“”]{3,40}?)\s*[»\"“”]", re.I)
_CAT_ZC_RX = re.compile(r"к[оo]?\s*(\d)\s+категори\w*\s+загрязнени\w*\s*\(\s*([^)]{3,40}?)\s*\)", re.I)
_DEPTH_EXPR_RX = re.compile(r"(?:(?<![а-яa-z])(?:с|от)\s+(\d+(?:[.,]\d+)?)\s*м?\s*)?"
                            r"(?<![а-яa-z])до\s+(\d+(?:[.,]\d+)?)\s*м(?![а-яa-z])", re.I)


def _text_layers(models: list[dict], rx, zc: bool) -> list[dict]:
    """Слои из выводов: «почвы участка до 0,2 м … относятся к категории
    загрязнения «Чрезвычайно опасная», почвы участка с 0,2 м до 3,0 м … «Допустимая»»;
    zc — вывод по Zc «… до 0,2 м относятся ко 2 категории загрязнения (умеренно
    опасное)». Глубина — последнее «(с|от) X м до Y м» / «до Y м» между
    предыдущей категорией (или началом предложения) и этой."""
    out: list[dict] = []
    for m in models:
        flat = _flat(m.get("text"))
        prev_end = 0
        for c in rx.finditer(flat):
            s, e = _sentence(flat, c.start(), c.end())
            low_sent = _low(flat[s:e])
            if zc and not re.search(r"(?<![a-zа-я])z[cс](?![a-zа-я])|суммарн", low_sent):
                prev_end = c.end()
                continue
            win_start = max(s, prev_end)
            window = flat[win_start:c.start()]
            prev_end = c.end()
            if not re.search(r"почв|грунт", _low(window)) and not re.search(r"почв|грунт", low_sent):
                continue
            depths = list(_DEPTH_EXPR_RX.finditer(window))
            if not depths:
                continue
            d = depths[-1]
            a = _num(d.group(1)) if d.group(1) else 0.0
            b = _num(d.group(2))
            cat = category(c.group(2) if zc else c.group(1))
            if a is None or b is None or b <= a or cat is None:
                continue
            q = _quote_start(flat, s, win_start)
            out.append({"depth_from": a, "depth_to": b, "category": cat,
                        "quote": flat[q:c.end() + 1].strip(" ,")[:400], "page": m.get("page")})
    return out


# ── выводы текстом по пробам, точкам и участку (волна ЗП-6, INT-4) ──────────
# «…уровень загрязнения почвы в исследованных пробах №№ 2.1/1-2.1/4, 3.1/1-3.1/4
# относится к категории «опасная», в пробах №№ 1.1/1-1.1/4 относится к категории
# «чистая»», «В точках отбора № 2 и № 3 грунт относится к категории «опасная»»,
# «…степень загрязнения почвогрунтов относится к категории «чистая» на всей
# глубине» — категория без слова «загрязнения» (_CAT_TEXT_RX его требует)
# Вывод — только сказуемое: «относится / относятся», краткое «отнесена /
# отнесены / отнесено / отнесён». Причастие («Почвы, отнесённые к категории
# «опасная», подлежат вывозу», «Грунт, относящийся к категории «допустимая»,
# может использоваться…») — текст рекомендаций по СанПиН, не вывод о пробах
# (ревью ЗП-6, INT-4: давало ложное «вывод по участку … а у проб …»)
_CAT_VERDICT_RX = re.compile(r"(?<![а-яё])(?:относ(?:ит|ят)ся|отнес[её]н[аыо]?(?![а-яё]))\s+к\s+категори\w*\s*"
                             r"(?:загрязнени\w*\s*)?[«\"„“]\s*([^»\"“”]{3,40}?)\s*[»\"“”]", re.I)
# условная фраза-определение: «Почвы относятся к категории «чистая», если
# содержание … не превышает ПДК», «В случае превышения … относятся к …»,
# «… при содержании …» — норма, а не вывод по участку
_VERDICT_COND_PRE_RX = re.compile(r"(?<![а-яё])(?:если|в\s+случае|при\s+условии|при\s+(?:содержани|превышени|"
                                  r"уровн)\w*|с\s+(?:содержани|уровн)\w*)(?![а-яё])", re.I)
_VERDICT_COND_POST_RX = re.compile(r"^[^\w«]{0,4}(?:если|в\s+случае|при\s+условии|при\s+(?:содержани|превышени|"
                                   r"отсутстви|наличи|соблюдени|уровн)\w*|в\s+зависимости)(?![а-яё])", re.I)
_SAMPLE_LIST_RX = re.compile(r"проб\w*\s*(?:№\s*№|№|nn?\s*(?=\d))\s*", re.I)
_POINT_WORD_RX = re.compile(r"(?<![а-яё])точк\w*", re.I)
# «В точках 1–4» — диапазон номеров точек
_POINT_RANGE_RX = re.compile(r"(?<![\d.,])(\d{1,3})\s*[-–—]\s*(\d{1,3})(?![\d.,])")
# категория эпидемической опасности (микробиология, паразитология) — другая
# шкала, не химическое загрязнение; категория по Zc — отдельная характеристика
# (category_zc, _CAT_ZC_RX): выводы о них сюда не идут
_EPIDEMIC_RX = re.compile(r"эпидеми\w*|микробиолог\w*|паразитолог\w*|бактериолог\w*", re.I)
_ZC_WORD_RX = re.compile(r"(?<![a-zа-яё])z[cс](?![a-zа-яё])|суммарн\w*\s+показател", re.I)


def _range_items(a: str, b: str) -> list[str]:
    """«2.1001/1» … «2.1001/4» → четыре номера: у номеров одна вёрстка, и
    различается одно число (не больше 50 шагов); иначе []."""
    pa, pb = re.split(r"(\d+)", a), re.split(r"(\d+)", b)
    if len(pa) != len(pb) or len(pa) < 2:
        return []
    diff = [i for i in range(len(pa)) if pa[i] != pb[i]]
    if len(diff) != 1 or diff[0] % 2 == 0:
        return []
    i = diff[0]
    lo, hi = int(pa[i]), int(pb[i])
    if not 0 < hi - lo <= 50:
        return []
    width = len(pa[i]) if pa[i].startswith("0") else 0
    return ["".join(pa[:i]) + str(k).zfill(width) + "".join(pa[i + 1:]) for k in range(lo, hi + 1)]


def _sample_list(text: str) -> list[str]:
    """Номера проб из перечня «2.1001/1-2.1001/4, 1.1002/3- 1.1002/4 и П-7»
    (диапазон раскрывается по общей вёрстке номера)."""
    out: list[str] = []
    for item in re.split(r"\s*[,;]\s*|\s+и\s+", text.strip(" ,;.")):
        # «12-1/24 почва» — номер и слово фразы за ним: слово не часть номера
        item = re.sub(r"\s+[а-яёa-z]{3,}(?:\s.*)?$", "", item.strip(), flags=re.I)
        item = re.sub(r"\s*([-–—])\s*", r"\1", item.strip(" ()"))
        if not re.search(r"\d", item):
            continue
        got: list[str] = []
        for i, ch in enumerate(item):
            if ch in "-–—":
                got = _range_items(item[:i], item[i + 1:])
                if got:
                    break
        out += got or [item]
    return out


def _sample_key(no) -> str:
    return re.sub(r"\s+", "", _low(no))


def _text_verdicts(models: list[dict]) -> list[dict]:
    """Выводы о категории загрязнения «… относится к категории «X»» по
    перечню проб (kind samples: номера проб), по точкам (points: номера
    точек) и по участку (site: без номеров проб, точек и глубин). Вывод с
    глубиной («до 0,2 м …») — слой (_text_layers), категория эпидемической
    опасности — другая шкала: оба сюда не идут. → [{kind, category, samples |
    points, quote, page}]."""
    out: list[dict] = []
    for m in models:
        flat = _flat(m.get("text"))
        prev_end = 0
        for c in _CAT_VERDICT_RX.finditer(flat):
            cat = category(c.group(1))
            s, e = _sentence(flat, c.start(), c.end())
            win_start = max(s, prev_end)
            window = flat[win_start:c.start()]
            prev_end = c.end()
            if cat is None:
                continue
            # цитата — от последней фразы-вывода («Выводы:», «По результатам…») до категории
            q = _quote_start(flat, s, c.start())
            quote = flat[q:c.end() + 1].strip(" ,")
            quote = quote if len(quote) <= 400 else "…" + quote[-399:]
            sent = flat[s:e]
            own = flat[max(q, win_start):c.end()]        # сама фраза-вывод (без ячеек таблицы перед ней)
            if _EPIDEMIC_RX.search(own) or _ZC_WORD_RX.search(own):
                continue
            # условная фраза-норма («…относятся к категории «чистая», если…») — не вывод
            if _VERDICT_COND_PRE_RX.search(window) or _VERDICT_COND_POST_RX.search(flat[c.end():e]):
                continue
            soil = bool(re.search(r"почв|грунт", _low(sent)))
            lst = list(_SAMPLE_LIST_RX.finditer(window))
            if lst:
                last = lst[-1]
                tail = window[last.end():]
                # «все пробы, кроме пробы № 5, относятся к …» — вывод не о пробе 5
                if re.search(r"кроме\W{0,3}$", window[max(0, last.start() - 12):last.start()], re.I) and \
                        not re.search(r"котор", tail, re.I):
                    continue
                nos = _sample_list(re.split(r"\s+котор\w*", tail, flags=re.I)[0])
                if nos:
                    # «согласно протоколу испытаний проб № 12-1/24 почва относится…» —
                    # номер протокола: проб с таким номером нет — вывод по участку
                    # (_apply_sample_verdicts), а не молча пропавший перечень
                    proto = bool(re.search(r"протокол\w*(?:\s+\S+){0,3}\s*$", window[:last.start()], re.I))
                    out.append({"kind": "samples", "category": cat, "samples": nos, "quote": quote,
                                "page": m.get("page"), "protocol_ref": proto, "soil": soil})
                continue
            # «Пробы №№ 1-1, 2-1 — «Чрезвычайно опасная», остальные пробы — «Опасная»»
            listed = [n for v in out if v["kind"] == "samples" and v["page"] == m.get("page") for n in v["samples"]]
            if listed and re.search(r"(?:остальн|прочи|други)\w*\s+проб", window, re.I):
                out.append({"kind": "samples", "category": cat, "samples": [], "except": listed,
                            "quote": quote, "page": m.get("page")})
                continue
            if not soil:
                continue
            pt = list(_POINT_WORD_RX.finditer(window))
            if pt:
                seg = window[pt[-1].end():]
                pts = set(re.findall(r"(?<!\d)(?<!\d[.,])(\d{1,3})(?!\d)(?![.,]\d)", seg))
                for a, b in _POINT_RANGE_RX.findall(seg):       # «в точках 1–4» — 1, 2, 3, 4
                    if 0 < int(b) - int(a) <= 50:
                        pts.update(str(k) for k in range(int(a), int(b) + 1))
                if pts:
                    out.append({"kind": "points", "category": cat, "points": sorted(pts, key=int),
                                "quote": quote, "page": m.get("page")})
                continue
            if _DEPTH_EXPR_RX.search(window) or _DEPTH_EXPR_RX.search(flat[c.end():e]):
                continue                          # вывод по слою — _text_layers
            out.append({"kind": "site", "category": cat, "quote": quote, "page": m.get("page")})
    return out


def _sample_label(s: dict) -> str:
    return s["sample_no"] or f"точка {s['point']}"


def _tail(q: str, n: int = 160) -> str:
    """Конец цитаты (там категория): «…» + последние n знаков."""
    q = str(q or "")
    return q if len(q) <= n else "…" + q[-n:].lstrip()


def _cat_source(s: dict, quotes: dict) -> str:
    """Откуда категория пробы — для сомнения с цитатой листа."""
    page = s.get("category_page")
    if s.get("category_from") == "text" and quotes.get(id(s)):
        return f"лист {page}: «{_tail(quotes[id(s)])}»"
    if s.get("category_from") == "table":
        return f"таблица проб, лист {page}"
    if s.get("category_from") == "layer":
        return f"вывод по слоям, лист {page}"
    return f"лист {page}" if page else "таблица проб"


def _short_list(items: list[str], n: int = 8) -> str:
    return ", ".join(items[:n]) + (f" и ещё {len(items) - n}" if len(items) > n else "")


def _apply_sample_verdicts(samples: list[dict], verdicts: list[dict], st: _State, quotes: dict) -> None:
    """Вывод по перечню проб: пробе без категории — категория вывода
    (category_from «text», лист вывода); категория таблицы, расходящаяся с
    выводом, и проба в двух выводах с разными категориями — сомнение, не
    перезапись. «Остальные пробы …» (except) — пробы, не названные в
    перечнях того же листа."""
    def keys(s: dict) -> set:
        return {_sample_key(s.get("sample_no")), _sample_key(s.get("lab_no"))} - {""}
    by_key: dict[str, list[dict]] = {}
    for s in samples:
        for k in keys(s):
            by_key.setdefault(k, []).append(s)
    for v in verdicts:
        if v["kind"] != "samples":
            continue
        if v.get("except") is not None:
            skip = {_sample_key(n) for n in v["except"]}
            targets = [s for s in samples if not keys(s) & skip]
        else:
            targets = [s for no in v["samples"] for s in by_key.get(_sample_key(no), [])]
            if not targets and samples:
                # ни один номер перечня не совпал с пробой таблицы: номер протокола
                # («по протоколу испытаний проб № 12-1/24 почва относится…») — вывод
                # по участку (сверка в _check_point_and_site_verdicts); иначе —
                # сомнение, не молча (ревью ЗП-6, INT-4)
                if v.get("protocol_ref") and v.get("soil"):
                    v["kind"] = "site"
                else:
                    st.doubts.append(f"лист {v['page']}: вывод о категории «{v['category']}» по пробам № "
                                     f"{_short_list(v['samples'])} — проб с такими номерами в таблице нет: "
                                     f"«{_tail(v['quote'])}»")
                continue
        for s in targets:
            if s["category"] is None:
                s["category"], s["category_from"], s["category_page"] = v["category"], "text", v["page"]
                quotes[id(s)] = v["quote"]
            elif s["category"] != v["category"]:
                st.doubts.append(f"проба {_sample_label(s)} {layer_label(s['depth_from'], s['depth_to'])}: "
                                 f"«{s['category']}» ({_cat_source(s, quotes)}), а в выводе лист {v['page']} — "
                                 f"«{v['category']}»: «{_tail(v['quote'])}»")


def _check_point_and_site_verdicts(samples: list[dict], verdicts: list[dict], st: _State, quotes: dict) -> None:
    """Вывод по точкам и по участку сверяется с категориями проб; расхождение
    — сомнение с цитатами обоих листов (категория пробы не меняется). Вывод
    по точке («в точке № 2 грунт относится к категории «опасная»») говорит о
    грунте точки, не о каждом её слое: расхождение — когда ни у одной пробы
    этой точки с категорией нет категории вывода. Вывод по участку («…на
    всей глубине … «чистая»») — о всех пробах: расходится любая проба с
    другой категорией."""
    for v in verdicts:
        if v["kind"] == "points":
            bad = []
            for pt in v["points"]:
                at = [s for s in samples if str(s.get("point") or "") == pt and s["category"]]
                if at and all(s["category"] != v["category"] for s in at):
                    bad += at
        elif v["kind"] == "site":
            bad = [s for s in samples if s["category"] and s["category"] != v["category"]]
        else:
            continue
        if not bad:
            continue
        what = (f"вывод по точкам № {', '.join(v['points'])}" if v["kind"] == "points" else "вывод по участку")
        by_cat: dict[str, list[dict]] = {}
        for s in bad:
            by_cat.setdefault(s["category"], []).append(s)
        for cat, ss in by_cat.items():
            st.doubts.append(f"лист {v['page']}: {what} — «{v['category']}» («{_tail(v['quote'])}»), а у проб "
                             f"{_short_list([_sample_label(s) for s in ss])} — «{cat}» ({_cat_source(ss[0], quotes)})")


def _dedupe_layers(layers: list[dict], doubts: list[str], what: str) -> list[dict]:
    out: list[dict] = []
    for ly in layers:
        same = [x for x in out if abs(x["depth_from"] - ly["depth_from"]) < _EPS
                and abs(x["depth_to"] - ly["depth_to"]) < _EPS]
        if not same:
            out.append(ly)
        elif same[0]["category"] != ly["category"]:
            doubts.append(f"лист {ly['page']}: {what} {layer_label(ly['depth_from'], ly['depth_to'])} — "
                          f"«{ly['category']}», а на листе {same[0]['page']} — «{same[0]['category']}»")
    return out


_BIOTEST_RX = re.compile(r"отнести\s+к\s+(?:отходу\s+)?([IVХ]{1,3}|[1-5])(?:-?(?:му|м|ому))?\s+класс\w*\s+опасност",
                         re.I)
_ROMAN = {"1": "I", "2": "II", "3": "III", "4": "IV", "5": "V"}


def _biotest(models: list[dict], protocols: list[dict]) -> dict | None:
    """«По результатам биотестирования исследованный грунт можно отнести к
    отходу V класса опасности (… Приказом … № 536)» / «пробу грунта можно
    отнести к V классу опасности для окружающей среды» → класс отхода; протокол
    — последние протоколы биотеста, на которые отчёт сослался до этого вывода.
    Санитарный класс по СП 2.1.7.1386-03 («IV классу опасности – малоопасный»)
    — не класс отхода и сюда не берётся."""
    for m in models:
        flat = _flat(m.get("text"))
        for b in _BIOTEST_RX.finditer(flat):
            s, e = _sentence(flat, b.start(), b.end())
            s = _quote_start(flat, s, b.start())
            sent = flat[s:e].strip()
            low = _low(sent)
            if "1386" in low or not re.search(r"отход|окружающ", low):
                continue
            cls = b.group(1).upper().replace("Х", "X")
            cls = _ROMAN.get(cls, cls)
            pos = (m.get("page") or 0, b.start())
            bio = [p for p in protocols if p["topic"] == "биотестирование" and p["_pos"] <= pos]
            nos: list[str] = []
            if bio:
                last = max(bio, key=lambda p: p["_pos"])
                nos = [p["no"] for p in bio if p["quote"] == last["quote"] and p["page"] == last["page"]]
            return {"protocol": ", ".join(nos), "protocols": nos, "hazard_class": cls,
                    "quote": sent[:400], "page": m.get("page")}
    return None


_CIPHER_RX = re.compile(r"(?<![\w-])(\d[\dА-Яа-яA-Za-z./-]*?-ИЭИ)(?![А-Яа-яA-Za-z])")


def _cipher(name: str, models: list[dict]) -> tuple[str, int | None]:
    m = _CIPHER_RX.search(name or "")
    if m:
        return m.group(1), None
    for md in models[:5]:
        m = _CIPHER_RX.search(_flat(md.get("text")))
        if m:
            return m.group(1), md.get("page")
    return "", None


def _covering(layers: list[dict], a: float, b: float) -> dict | None:
    for ly in layers:
        if ly["depth_from"] - _EPS <= a and b <= ly["depth_to"] + _EPS:
            return ly
    return None


def _layers_from_samples(samples: list[dict]) -> list[dict]:
    """Нет вывода текстом — сводка таблицы проб: интервал, у всех проб
    которого одна категория; соседние интервалы с одной категорией — один слой.
    Интервалы проб перекрываются (у каждой пробы своя глубина: «0,05-0,2»,
    «0,0-0,2», «0,5-0,84») — слоёв нет: разбить грунт на слои
    по таким пробам — уже вывод, которого в документе нет."""
    by_iv: dict[tuple, list[dict]] = {}
    for s in samples:
        by_iv.setdefault((s["depth_from"], s["depth_to"]), []).append(s)
    keys = sorted(by_iv)
    if any(b[0] < a[1] - _EPS for a, b in zip(keys, keys[1:])):
        return []
    ivs = []
    for (a, b), ss in sorted(by_iv.items()):
        cats = {s["category"] for s in ss}
        if len(cats) != 1 or None in cats:
            return []
        ivs.append({"depth_from": a, "depth_to": b, "category": cats.pop(),
                    "samples": [s["sample_no"] or f"точка {s['point']}" for s in ss],
                    "page": ss[0].get("category_page") or ss[0].get("page")})
    out: list[dict] = []
    for iv in ivs:
        if out and out[-1]["category"] == iv["category"] and abs(out[-1]["depth_to"] - iv["depth_from"]) < _EPS:
            out[-1]["depth_to"] = iv["depth_to"]
            out[-1]["samples"] += iv["samples"]
            continue
        out.append(dict(iv))
    for ly in out:
        ly["quote"] = (f"таблица проб: {', '.join(ly['samples'])} — «{ly['category']}»")[:400]
        ly["basis"] = "samples"
    return out


def _exceedances(samples: list[dict], norms: list[dict]) -> None:
    """Превышения — только по строкам «ПДК, ОДК» / «Допустимый уровень» самой
    таблицы для типа грунта пробы (своих нормативов не подставляем)."""
    usable = [n for n in norms if n["kind"] == "norm" and n["values"]]
    for s in samples:
        for name, v in s["values"].items():
            if not isinstance(v, float):
                continue
            norm = next((n for n in usable if name in n["values"]
                         and (not n["soil_type"] or n["soil_type"] == s["soil_type"])), None)
            if norm is None:
                continue
            limit = norm["values"][name]
            if limit and v > limit + _EPS:
                s["exceed"][name] = {"value": v, "norm": limit,
                                     "norm_label": norm["basis"].get(name) or norm["label"],
                                     "ratio": round(v / limit, 2), "page": norm["page"]}


def extract(doc, pages: list[dict] | None = None) -> dict | None:
    """Запись ctx.extra["soil"] по документу ИЭИ или None (ни проб, ни
    категорий по слоям, ни биотеста, ни протоколов грунта, ни сомнений не
    найдено). Таблица проб найдена, но не разобрана — запись без данных с
    одними сомнениями (is_empty: в базу не пишется).
    pages — готовые листы [{page, text, tables: [{rows, head}]}] (тесты,
    фикстуры), иначе page_models(doc)."""
    models = pages if pages is not None else page_models(doc)
    name = Path(getattr(doc, "path", "") or "").name
    st = _State()
    protocols = dedupe_protocols(protocols_in_text(models))
    protocols += header_protocols(models, protocols)          # листы-протоколы тома приложений (H-5)
    refs: dict[str, list[str]] = {}
    for p in protocols:
        for t in p["tables"]:
            refs.setdefault(t, [])
            if p["no"] not in refs[t]:
                refs[t].append(p["no"])
    for m in models:
        for t in m.get("tables") or []:
            try:
                _sample_table(t, m.get("page"), refs, st)
                _recommend_table(t, m.get("page"), st)
            except Exception as e:             # одна таблица не рушит разбор документа
                st.doubts.append(f"{_where(m.get('page'))}: таблица не разобрана ({str(e)[:80]})")
    samples = [st.samples[k] for k in st.order]
    missing = (models[0].get(TABLES_MISSING_KEY) if models and isinstance(models[0], dict) else None) or []
    if missing and not samples:
        # первый разбор из кэша текстов без исходника (переход со старой базы):
        # пробы не прочитаны — не молча (INT-5)
        st.doubts.append(f"таблицы проб на листах {pages_label(missing)} не прочитаны: {_NO_SOURCE_PDF}")
    layers = _dedupe_layers(_text_layers(models, _CAT_TEXT_RX, zc=False), st.doubts, "слой")
    for ly in layers:
        ly["basis"] = "text"
        ly["samples"] = []
    layers_zc = _dedupe_layers(_text_layers(models, _CAT_ZC_RX, zc=True), st.doubts, "слой по Zc")
    # выводы по перечню проб — до слоёв (точнее слоя); по точкам и участку — сверка (INT-4)
    verdicts = _text_verdicts(models)
    quotes: dict = {}
    _apply_sample_verdicts(samples, verdicts, st, quotes)
    for s in samples:
        ly = _covering(layers, s["depth_from"], s["depth_to"])
        if s["category"] is None and ly is not None:
            s["category"], s["category_from"], s["category_page"] = ly["category"], "layer", ly["page"]
        elif s["category"] is not None and ly is not None and ly["category"] != s["category"]:
            where = ("в таблице" if s.get("category_from") != "text"
                     else f"в выводе по пробам (лист {s['category_page']})")
            st.doubts.append(f"проба {s['sample_no'] or 'точка ' + s['point']} "
                             f"{layer_label(s['depth_from'], s['depth_to'])}: {where} «{s['category']}», "
                             f"в выводе (лист {ly['page']}) — «{ly['category']}»")
        elif s["category"] is None and layers:
            # в таблице — только категория по Zc: «ни в таблице» неверно (волна ЗП-7)
            where = (f"по химическим веществам нет в выводах по слоям (в таблице — только по Zc "
                     f"«{s['category_zc']}»)" if s["category_zc"] is not None
                     else "нет ни в таблице, ни в выводах по слоям")
            st.doubts.append(f"проба {s['sample_no'] or 'точка ' + s['point']} "
                             f"{layer_label(s['depth_from'], s['depth_to'])}: категории загрязнения {where}")
        if ly is not None:
            ly["samples"].append(s["sample_no"] or f"точка {s['point']}")
        zly = _covering(layers_zc, s["depth_from"], s["depth_to"])
        if s["category_zc"] is None and zly is not None:
            s["category_zc"] = zly["category"]
    _check_point_and_site_verdicts(samples, verdicts, st, quotes)
    # проба без категории и без выводов по слоям — одним сводным сомнением, не
    # молча (по слоям — сомнение на пробу выше). Проба с категорией по Zc
    # (отчёт по прежнему СанПиН с одной графой «Категория загрязнения по Zc»)
    # — своим сомнением: категории по химическим веществам нет, а «ни в
    # таблице» неверно (волна ЗП-7)
    nocat = [s for s in samples if s["category"] is None and s["category_zc"] is None]
    if nocat and not layers:
        st.doubts.append(f"у {len(nocat)} проб категория загрязнения не определена ни в таблице, ни в выводах: "
                         f"{_short_list([_sample_label(s) for s in nocat])}")
    zc_only = [s for s in samples if s["category"] is None and s["category_zc"] is not None]
    if zc_only and not layers:
        st.doubts.append(f"у {len(zc_only)} проб категория загрязнения по химическим веществам не определена "
                         f"(есть только категория по Zc): {_short_list([_sample_label(s) for s in zc_only])}")
    if not layers and samples:
        layers = _layers_from_samples(samples)
    _exceedances(samples, st.norms)
    biotest = _biotest(models, protocols)
    soil_protocols = [{k: v for k, v in p.items() if not k.startswith("_")}
                      for p in protocols if p["topic"] in SOIL_TOPICS]
    recs, seen = [], set()
    for r in st.recs:
        key = (r["point"], r["depth_from"], r["depth_to"], r["category"], r["text"])
        if key not in seen:
            seen.add(key)
            recs.append(r)
    if not (samples or layers or biotest or soil_protocols or st.doubts):
        return None                        # таблица найдена, но не разобрана — запись с одними сомнениями
    cipher, cipher_page = _cipher(name, models)
    return {"source": {"file": name, "cipher": cipher, "page": cipher_page},
            "samples": samples, "layers": layers, "layers_zc": layers_zc, "biotest": biotest,
            "recommendations": recs, "norms_in_doc": st.norms, "protocols": soil_protocols,
            "doubts": list(dict.fromkeys(st.doubts)), "method": "text"}


# ── запись в базу и строка отчёта приёма ────────────────────────────────────
_NO_SOURCE_PDF = "нет исходного PDF — загрузите отчёт ИЭИ заново"


def missing_pdf_doubt(rec) -> str:
    """Сомнение записи rec «таблицы проб на листах … не прочитаны: нет
    исходного PDF…» (разбор из кэша текстов без исходника) или "" — причина
    пустой записи другая, чем «таблицы найдены, но не разобраны» (волна ЗП-7)."""
    if not isinstance(rec, dict):
        return ""
    return next((d for d in rec.get("doubts") or [] if isinstance(d, str) and d.endswith(_NO_SOURCE_PDF)), "")


def is_empty(rec) -> bool:
    """В записи нет данных (ни проб, ни слоёв, ни биотеста, ни протоколов) —
    только сомнения: в базу не пишется, сомнения — в отчёт приёма."""
    return not isinstance(rec, dict) or not (rec.get("samples") or rec.get("layers") or rec.get("biotest")
                                             or rec.get("protocols"))


def is_manual(rec) -> bool:
    """Запись (или её проба) правлена вручную — приём её молча не заменяет."""
    if not isinstance(rec, dict):
        return False
    if rec.get(MANUAL_KEY):
        return True
    return any(isinstance(s, dict) and s.get(MANUAL_KEY) for s in rec.get("samples") or [])


def _merge_protocols(dst: list, extra, file: str) -> int:
    """Добавить в dst протоколы extra, номеров которых в dst ещё нет (с учётом
    путаницы распознавания, protocol_skeleton); у добавленных — file (из
    какого документа: том приложений ИЭИ). → число добавленных."""
    have = {protocol_skeleton(p.get("no")) for p in dst if isinstance(p, dict)}
    n = 0
    for p in extra or []:
        if not isinstance(p, dict):
            continue
        key = protocol_skeleton(p.get("no"))
        if key in have:
            continue
        have.add(key)
        q = dict(p)
        q.setdefault("file", file)
        dst.append(q)
        n += 1
    return n


def _same_survey(a: dict, b: dict) -> bool:
    """Записи одного отчёта ИЭИ: шифры обеих названы и совпадают (основной
    том и том его приложений: «12-34-ИЭИ» и штамп «12-34-ИЭИ-Т»)."""
    ca = norm_protocol_no((a.get("source") or {}).get("cipher") or "")
    cb = norm_protocol_no((b.get("source") or {}).get("cipher") or "")
    return bool(ca) and ca == cb


def merge_into(ctx, rec: dict) -> dict:
    """Записать rec в ctx.extra["soil"]. → {status, note[, info]}: added —
    записи не было; updated — повторный приём того же файла (запись заменена,
    не дублируется); kept — повторный разбор без таблиц (исходник удалён) не
    затирает пробы прежнего разбора; manual — запись правлена вручную, не
    перезаписана; other — в базе изыскания из другого файла (не заменены);
    merged — том приложений того же отчёта ИЭИ (тот же шифр, своих проб и
    слоёв нет): его протоколы грунта и биотест (если в записи биотеста нет;
    другой класс — сомнение) добавлены к записи основного тома, пробы
    основного тома на месте (волна ЗП-6, H-5 / М5-13). note — сомнение, info
    — справка без сомнения. Протоколы и биотест, добавленные из другого файла
    (поле file), при замене записи переносятся в новую."""
    if not isinstance(getattr(ctx, "extra", None), dict):
        ctx.extra = {}
    old = ctx.extra.get(SOIL_KEY)
    file = (rec.get("source") or {}).get("file") or ""
    if not isinstance(old, dict) or not old:
        ctx.extra[SOIL_KEY] = rec
        return {"status": "added", "note": ""}
    old_src = old.get("source") or {}
    old_file = old_src.get("file") or ""
    if is_manual(old):
        return {"status": "manual",
                "note": f"запись грунта в базе исправлена вручную — данные из {file} не записаны, "
                        f"сверьте с изысканиями сами"}
    rec_data = bool(rec.get("samples") or rec.get("layers"))
    if old_file and old_file != file and not rec_data and _same_survey(old, rec):
        n = _merge_protocols(old.setdefault("protocols", []), rec.get("protocols"), file)
        cipher = old_src.get("cipher") or old_file
        info = (f"протоколы грунта из {file} добавлены к записи изысканий {cipher} ({old_file}): {n}" if n else
                f"протоколы грунта из {file} уже есть в записи изысканий {cipher} ({old_file})")
        # биотест тома приложений — в запись основного тома (поле file), а не
        # только в строку отчёта; разные классы — сомнение (ревью ЗП-6, H-5)
        bio_info, note = _merge_biotest(old, rec.get("biotest"), file, cipher)
        info += bio_info
        return {"status": "merged", "note": note, "info": info}
    if old_file and old_file != file and (old.get("samples") or not rec.get("samples")):
        return {"status": "other",
                "note": f"в базе уже грунт по изысканиям {old_src.get('cipher') or old_file} ({old_file}); "
                        f"данные {file} не записаны — какой отчёт ИЭИ действует, решите сами"}
    if old.get("samples") and not rec.get("samples"):
        return {"status": "kept",
                "note": "таблицы проб при этом разборе не прочитаны (нет исходного PDF) — "
                        "запись прежнего разбора сохранена"}
    # протоколы тома приложений (другого файла) в прежней записи — в новую;
    # прежняя запись — том приложений того же отчёта (принят раньше основного
    # тома) — все её протоколы
    same = bool(old_file and old_file != file and _same_survey(old, rec))
    carry = [dict(p, file=p.get("file") or old_file) for p in old.get("protocols") or []
             if isinstance(p, dict) and (same or p.get("file") not in (None, "", file))]
    n = 0
    if carry:
        rec = dict(rec, protocols=list(rec.get("protocols") or []))
        for p in carry:
            n += _merge_protocols(rec["protocols"], [p], p["file"])
    # биотест тома приложений (поле file или прежняя запись — приложение того же
    # отчёта) — тоже в новую запись; разные классы — сомнение
    ob = old.get("biotest")
    bio_note = ""
    if isinstance(ob, dict) and ob:
        ob_file = ob.get("file") or (old_file if same else "")
        if ob_file and ob_file != file:
            rec = dict(rec)
            _, bio_note = _merge_biotest(rec, ob, ob_file, (rec.get("source") or {}).get("cipher") or file)
    ctx.extra[SOIL_KEY] = rec
    if same:
        return {"status": "added", "note": bio_note,
                "info": f"протоколы грунта из {old_file} перенесены в запись изысканий: {n}"}
    if old_file and old_file != file:
        note = f"заменена запись изысканий из {old_file} (проб в ней не было) — данными {file}"
        return {"status": "added", "note": note + (f"; {bio_note}" if bio_note else "")}
    return {"status": "updated", "note": bio_note}


def _merge_biotest(dst: dict, bio, file: str, cipher: str) -> tuple[str, str]:
    """Биотест тома приложений bio (из file) — в запись dst: у dst биотеста
    нет — записывается с полем file; есть с тем же классом — без изменений;
    класс другой — запись не меняется, сомнение. → (справка, сомнение)."""
    if not isinstance(bio, dict) or not bio:
        return "", ""
    cur = dst.get("biotest")
    no = bio.get("protocol")
    label = f"биотест № {no}" if no else "биотест (протокол не назван)"
    if not isinstance(cur, dict) or not cur:
        dst["biotest"] = dict(bio, file=file)
        return f"; {label} — {bio.get('hazard_class')} класс записан в изыскания {cipher}", ""
    if str(cur.get("hazard_class") or "") == str(bio.get("hazard_class") or ""):
        return "", ""
    cur_no = cur.get("protocol")
    cur_file = cur.get("file") or (dst.get("source") or {}).get("file") or ""
    return "", (f"{label} в {file} — {bio.get('hazard_class')} класс, а в записи изысканий {cipher} "
                f"({'№ ' + str(cur_no) + ', ' if cur_no else ''}{cur_file}) — {cur.get('hazard_class')} класс: "
                f"запись не изменена — какой биотест действует, решите сами")
    if old_file and old_file != file:
        return {"status": "added",
                "note": f"заменена запись изысканий из {old_file} (проб в ней не было) — данными {file}"}
    return {"status": "updated", "note": ""}


def summary(rec: dict) -> str:
    """«проб 4; слой 0–0,2 м: «чрезвычайно опасная»; 0,2–3,0 м: «допустимая»;
    биотест № 12-2/24 — V класс». Слоёв нет, а у проб категории из таблицы —
    «категории проб: «чистая» — 120, «допустимая» — 4»."""
    samples = rec.get("samples") or []
    parts = [f"проб {len(samples)}"]
    layers = rec.get("layers") or []
    for i, ly in enumerate(layers):
        parts.append(("слой " if i == 0 else "") + f"{layer_label(ly['depth_from'], ly['depth_to'])}: "
                     f"«{ly['category']}»")
    if not layers:
        cnt: dict[str, int] = {}
        for s in samples:
            if isinstance(s, dict) and s.get("category"):
                cnt[s["category"]] = cnt.get(s["category"], 0) + 1
        if cnt:
            order = sorted(cnt, key=lambda c: (CATEGORIES.index(c) if c in CATEGORIES else 99, c))
            parts.append("категории проб: " + ", ".join(f"«{c}» — {cnt[c]}" for c in order))
    bio = rec.get("biotest")
    if bio:
        no = bio.get("protocol")
        parts.append((f"биотест № {no}" if no else "биотест (протокол не назван)")
                     + f" — {bio.get('hazard_class')} класс")
    return "; ".join(parts)


def render_lines(rec: dict, res: dict | None = None) -> list[str]:
    src = rec.get("source") or {}
    cipher = f" {src['cipher']}" if src.get("cipher") else ""
    lines = [f"  ▸ {src.get('file')}: грунт по изысканиям{cipher} — {summary(rec)}"]
    prots = rec.get("protocols") or []
    if prots:
        lines.append("      протоколы грунта (в базу как данные изысканий, не как протоколы отхода): "
                     + ", ".join(f"№ {p['no']}" + (f" ({p['topic']})" if p.get("topic") else "") for p in prots))
    if res and res.get("info"):
        lines.append(f"      {res['info']}")
    if res and res.get("note"):
        lines.append(f"      ⚠ {res['note']}")
    for d in rec.get("doubts") or []:
        lines.append(f"      ⚠ {d}")
    return lines
