"""ЭКО.DOC."""
from __future__ import annotations

from .site_address import KEY as SITE_ADDRESS_KEY

from ecodoc.core.atomic import atomic_replace

import json
import re
import threading
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

FILE = "candidates.json"
_LOCK = threading.Lock()

NEW, ACCEPTED, REJECTED, MANUAL = "new", "accepted", "rejected", "manual"


@dataclass
class Candidate:
    key: str
    value: str = ""
    label: str = ""
    doc: str = ""
    file: str = ""
    page: int = 0
    exact: bool = False
    quote: str = ""
    method: str = "ai"
    model: str = ""
    unit: str = ""
    state: str = NEW
    seen: int = 1
    reason: str = ""

    @property
    def id(self) -> str:



        src = (self.doc or "")[:16] or (self.file or "nodoc")
        return f"{src}:{self.key}:{_norm_value(self.key, self.value)}"




_KEY_RE = re.compile(r"^(?P<coll>\w+)\[(?P<sel>[^\]]*)\]\.(?P<attr>\w+)$")


def plain_decimal(d: Decimal) -> str:
    """Число обычной записью, без хвостовых нулей и БЕЗ экспоненты.

    str(Decimal('350.00').normalize()) — это «3.5E+2», str(Decimal('100')
    .normalize()) — «1E+2». Такая строка шла значением кандидата в запись
    (crosscheck.to_tonnes → write → _number), и из неё бралось «3.5» / «1»:
    круглая масса записывалась в базу в 10–1000 раз меньше (с v0.47.0; найдено
    перепрогоном объекта А 13.11.2026 — 29 «актов» по 3,5 т вместо 350 т).

    ПЛ-226: обёртка общего формата core.num.plain_decimal (он же — у
    serialize, XML форм и документов)."""
    from ecodoc.core import num
    return num.plain_decimal(d)


def act_key(fkko: str, date: str, receiver: str, mass) -> str:
    """Ключ справки-акта — тот же принцип, что у дедупа в analyzer._act_key.

    Масса в ключе остаётся в прежней записи normalize() (у круглых чисел —
    с экспонентой, «m=3.5E+2»): это только идентификатор, он одинаков с обеих
    сторон сравнения, а ключи уже лежат в candidates.json заведённых площадок."""
    from ecodoc.core.waste_agg import norm_fkko
    d = re.sub(r"\D", "", str(date or ""))
    r = re.sub(r"\s+", " ", str(receiver or "")).strip().lower()
    try:
        m = str(Decimal(str(mass).replace(",", ".")).normalize())
    except (InvalidOperation, ValueError, TypeError):
        m = str(mass or "")
    return f"waste_acts[fkko={norm_fkko(fkko)};d={d};r={r};m={m}]"


_OPF_WORDS = ("общество с ограниченной ответственностью", "закрытое акционерное общество",
              "публичное акционерное общество", "открытое акционерное общество",
              "акционерное общество", "индивидуальный предприниматель",
              "ооо", "зао", "пао", "оао", "ао", "ип", "гуп", "муп", "сп")


def _receiver_core(name) -> str:
    """Ядро наименования получателя: без ОПФ, кавычек и знаков («ЗАО «Условный
    приёмщик»» и «зао условный приёмщик» — одно)."""
    s = str(name or "").lower().replace("ё", "е")
    s = re.sub(r"[«»\"“”„'`()\[\],.;:]", " ", s)
    for w in _OPF_WORDS:
        s = re.sub(rf"(?<![а-яa-z0-9]){re.escape(w)}(?![а-яa-z0-9])", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _period_of_digits(d: str) -> tuple[int, int]:
    """(год, квартал) по цифрам даты из ключа акта: «30062026» (дд.мм.гггг),
    «062026» (мм.гггг), «22026» («2 квартал 2026»), «2026». Не разобрано — (0, 0)."""
    d = re.sub(r"\D", "", str(d or ""))
    try:
        if len(d) == 8 and 1 <= int(d[2:4]) <= 12:
            return int(d[4:]), (int(d[2:4]) - 1) // 3 + 1
        if len(d) == 6 and 1 <= int(d[:2]) <= 12:
            return int(d[2:]), (int(d[:2]) - 1) // 3 + 1
        if len(d) == 5 and d[0] in "1234":
            return int(d[1:]), int(d[0])
        if len(d) == 4:
            return int(d), 0
    except ValueError:
        pass
    return 0, 0


def find_act(ctx, key: str):
    """Акт базы по ключу кандидата «waste_acts[fkko=…;d=…;r=…;m=…].attr».

    Сначала точное совпадение ключа. Иначе — ТОТ ЖЕ акт, записанный иначе: тот
    же код и та же масса, тот же период (год и квартал: «30.06.2026» у модели и
    «2 квартал 2026» у разбора текста — один акт) и тот же получатель (ядро
    наименования одного входит в другое). Без этого кандидат «масса акта» от
    модели считался новым полем: write заводил по ключу второй акт без названия
    и класса, и так на каждом следующем документе приёма (объект А, 13.11.2026:
    29 лишних актов). Несколько подходящих актов — None (не угадываем)."""
    from ecodoc.core.waste_agg import norm_fkko, parse_period
    want = key.rsplit(".", 1)[0] if re.search(r"\]\.\w+$", key or "") else (key or "")
    acts = list(getattr(ctx, "waste_acts", None) or [])
    for a in acts:
        if act_key(a.fkko_code, a.date, a.receiver, a.mass) == want:
            return a
    coll, sel, _attr = parse_key(want + ".mass")
    if coll != "waste_acts" or not sel.get("fkko"):
        return None
    try:
        mass = Decimal(str(sel.get("m", "")).replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    year, quarter = _period_of_digits(sel.get("d", ""))
    if not year:
        return None
    core = _receiver_core(sel.get("r", ""))
    hits = []
    for a in acts:
        if norm_fkko(a.fkko_code) != norm_fkko(sel["fkko"]):
            continue
        try:
            if Decimal(str(a.mass).replace(",", ".")) != mass:
                continue
        except (InvalidOperation, ValueError):
            continue
        ay, aq = int(getattr(a, "year", 0) or 0), int(getattr(a, "quarter", 0) or 0)
        if not (ay and aq):
            py, pq, _pm = parse_period(str(a.date or ""))
            ay, aq = ay or int(py or 0), aq or int(pq or 0)
        if ay != year or (quarter and aq and aq != quarter) or not (quarter and aq):
            continue
        acore = _receiver_core(a.receiver)
        if core and acore:
            if not (core == acore or core in acore or acore in core):
                continue
        elif core != acore:
            continue
        hits.append(a)
    return hits[0] if len(hits) == 1 else None


def parse_key(key: str) -> tuple[str, dict, str]:
    """«wastes[fkko=733…].generated» → ("wastes", {"fkko": "733…"}, "generated")."""
    m = _KEY_RE.match(key or "")
    if not m:
        head, _, attr = (key or "").rpartition(".")
        return head, {}, attr
    sel = {}
    for part in m.group("sel").split(";"):
        if not part:
            continue
        k, _, v = part.partition("=")
        sel[k.strip()] = v.strip() if v else ""
        if not v:
            sel["medium"] = k.strip()
    return m.group("coll"), sel, m.group("attr")


def _norm_value(key: str, value) -> str:
    """Нормализованное значение — для дедупа и сравнения между документами.

    Волна ЗП-5 (CAND-2, П4-5): слово отсутствия у массы («не образуется»,
    «нет», прочерк) — «0», класс опасности / квартал римскими цифрами («IV»)
    — «4» (_word_number): «IV» и «4» одного поля — одно значение, а не
    расхождение документов; сырое значение кандидата не переписывается."""
    s = str(value or "").strip()
    _coll, _sel, attr = parse_key(key)
    if attr in ("inn", "kpp", "ogrn", "okpo", "oktmo", "fkko_code", "code"):
        return re.sub(r"\D", "", s)
    if attr in ("date",):
        return re.sub(r"\D", "", s)
    try:
        return str(Decimal(s.replace(",", ".").replace(" ", "")).normalize())
    except (InvalidOperation, ValueError):
        word = _word_number(s, attr)
        if word is not None:
            return str(word.normalize())
        return re.sub(r"\s+", " ", s).strip().lower().replace("ё", "е")


def resolve(ctx, key: str) -> str | None:
    """Ключ → data-path для формы GUI («wastes[7].generated»), None — если нет."""
    from ecodoc.core.models import Medium
    from ecodoc.core.waste_agg import norm_fkko
    coll, sel, attr = parse_key(key)
    if not coll:
        return None
    if key == SITE_ADDRESS_KEY:
        return key
    if coll in ("organization", "period"):
        return f"{coll}.{attr}"
    if coll == "objects":
        for i, o in enumerate(ctx.objects):
            if o.code == sel.get("code"):
                return f"objects[{i}].{attr}"
        return None
    if coll == "wastes":
        code = norm_fkko(sel.get("fkko", ""))
        for i, w in enumerate(ctx.wastes):
            if norm_fkko(w.fkko_code) == code:
                return f"wastes[{i}].{attr}"
        return None
    if coll == "waste_acts":
        act = find_act(ctx, key)
        for i, a in enumerate(ctx.waste_acts):
            if a is act:
                return f"waste_acts[{i}].{attr}"
        return None
    if coll == "pollutants":
        medium = sel.get("medium", "air")

        table = "_pair" if medium == "air" else "_pwater"
        want_medium = Medium.AIR if medium == "air" else Medium.WATER
        idx = 0
        for p in ctx.pollutants:
            if p.medium != want_medium:
                continue
            if (sel.get("code") and p.code == sel["code"]) or \
               (not sel.get("code") and p.name == sel.get("name")):
                return f"{table}[{idx}].{attr}"
            idx += 1
        return None
    return None


def read(ctx, key: str):
    """Текущее значение поля в базе (или None, если позиции нет)."""
    from ecodoc.core.models import Medium
    from ecodoc.core.waste_agg import norm_fkko
    coll, sel, attr = parse_key(key)
    if key == SITE_ADDRESS_KEY:
        from ecodoc.core.site_profile import manual_address
        address = ctx.extra.get("site_address") or ""
        if address == ctx.extra.get("site_name") and not manual_address(ctx):
            return ""
        return address
    obj = None
    if coll == "organization":
        obj = ctx.organization
    elif coll == "period":
        obj = ctx.period
    elif coll == "objects":
        obj = next((o for o in ctx.objects if o.code == sel.get("code")), None)
    elif coll == "wastes":
        code = norm_fkko(sel.get("fkko", ""))
        obj = next((w for w in ctx.wastes if norm_fkko(w.fkko_code) == code), None)
    elif coll == "waste_acts":
        obj = find_act(ctx, key)
    elif coll == "pollutants":
        want_medium = Medium.AIR if sel.get("medium", "air") == "air" else Medium.WATER
        obj = next((p for p in ctx.pollutants
                    if p.medium == want_medium
                    and ((sel.get("code") and p.code == sel["code"])
                         or (not sel.get("code") and p.name == sel.get("name")))), None)
    return getattr(obj, attr, None) if obj is not None else None


_DEC_ATTRS = {"generated", "transferred", "used", "neutralized", "placed_norm",
              "placed_over", "accumulated_start", "accumulated_end", "mass",
              "volume_m3", "density", "mass_norm", "mass_limit", "mass_over",
              "k_st", "k_ot"}
_INT_ATTRS = {"year", "quarter", "hazard_class"}











_ABSENT_ATTRS = frozenset({"mass", "generated", "transferred", "used", "neutralized",
                           "placed_norm", "placed_over", "accumulated_start", "accumulated_end",
                           "mass_norm", "mass_limit", "mass_over", "volume_m3"})




_ABSENT_RE = re.compile(r"^\s*(?:(?:не\s+образ\w*|отсутств\w*)"
                        r"(?:\s+(?:в|за)\s+(?:отчетн\w*|данн\w*|эт\w*)\s+"
                        r"(?:период\w*|год\w*|квартал\w*))?"
                        r"|нет|[-‐-―−]+)\s*[.;]?\s*$", re.I)



_ROMAN_TOP = {"hazard_class": 5, "quarter": 4}






































_ABSENT_WORD_RE = re.compile(r"(?<![а-яa-z])(?:не\s+образ\w*|отсутств\w*|нет)(?![а-яa-z])")
_NO_DATA_RE = re.compile(r"(?<![а-яa-z])(?:данн(?:ые|ых|ым|ыми)|сведени\w*|информаци\w*)(?![а-яa-z])")


_Y = r"(?:19|20)\d{2}(?!\d|[.,]\d)"
_NOT_UNIT = r"(?!\s*(?:(?:т|тн|тонн\w*|кг|м\s*[3³]|куб\w*)(?![а-яa-z])|г\s*/))"
_YEAR_WORD = r"(?:гг?\.?|год\w*)(?![/а-яa-z])"
_YEARS = rf"{_Y}(?:\s*(?:[-‐-―−,]|и)\s*{_Y})*"
_MONTH = (r"(?<![а-яa-z])(?:(?:январ|феврал|апрел|июн|июл|сентябр|октябр|ноябр|декабр|март|август)"
          r"\w*|ма[йяе](?![а-яa-z]))")
_PERIOD_DATE_RE = re.compile(r"(?<![\d.,])\d{1,2}[./]\d{1,2}[./](?:19|20)\d{2}(?!\d)"
                             rf"(?:\s*{_YEAR_WORD})?")
_Q = r"(?:[1-4]|iv|i{1,3})"
_H = r"(?:[12]|i{1,2})"



_QN = rf"{_Q}(?:\s*-?\s*(?:й|го|ом|ый|ий|м))?"
_PERIOD_PART_RE = re.compile(
    rf"(?:(?<![\w.,]){_QN}(?:\s*(?:[-‐-―−]|,(?=\s)|и(?=\s))\s*{_QN})*\s*"
    r"(?:квартал\w*|кв(?:\.(?![а-яa-z])|(?![а-яa-z.])))"
    rf"|(?<![\w.,]){_H}(?:\s*-?\s*(?:е|ое|ом|го|м))?\s*полугоди\w*"
    r"|(?<![\w.,])(?:1[0-2]|[1-9])\s*(?:месяц\w*|мес(?:\.|(?![а-яa-z])))"
    rf"|{_MONTH}(?:\s*[-‐-―−]\s*{_MONTH})?)"

    rf"(?:[\s,]*{_Y}{_NOT_UNIT}(?:\s*{_YEAR_WORD})?)?")
_PERIOD_YEAR_RE = re.compile(rf"(?<![\d.,]){_YEARS}(?:\s*-?\s*(?:го|м|й))?\s*{_YEAR_WORD}")
_PERIOD_YEAR_PREP_RE = re.compile(r"(?<![а-яa-z])((?:в|во|за|с|со|на|по|до|к|от)\s+)"
                                  rf"(?:(?:0?[1-9]|1[0-2])[./])?{_YEARS}{_NOT_UNIT}")

_PERIOD_YEAR_HEAD_RE = re.compile(rf"^\s*{_YEARS}\s*(?=:|[–—―]|\s-\s)")
_PERIOD_YEAR_PAREN_RE = re.compile(rf"\(\s*{_YEARS}(?:\s*{_YEAR_WORD})?\s*\)")
_PERIOD_YEAR_BARE_RE = re.compile(rf"(?<![\d.,])(?:(?:0?[1-9]|1[0-2])[./])?{_YEARS}{_NOT_UNIT}")


_ZERO_WORD_RE = re.compile(
    r"не|нет|образ\w*|отсутств\w*|в|во|за|с|со|на|по|до|к|от|и|или|течение|весь|всего|"
    r"отчетн\w*|данн(?:ый|ом|ого|ая|ой|ую|ое|ому)|эт(?:от|ом|ого|ой|у|а|и|им|их)|текущ\w*|"
    r"указанн\w*|период\w*|год\w*|гг?|квартал\w*|кв|полугоди\w*|месяц\w*|мес|настоящ\w*|"
    r"врем\w*|отход\w*|выброс\w*|сброс\w*|загрязня\w*|веществ\w*|т|тонн\w*|кг|м|куб\w*")
_DIGIT_RE = re.compile(r"\d")





























_PERIOD_JOIN_RE = re.compile(r"\s*(?:по|до|и|,|[-‐-―−])?\s*")
_TOTAL_WORD_RE = re.compile(r"(?<![а-яa-z])(?:итог\w*|всего|в\s+т\.?\s*ч\.?|в\s+том\s+числе|из\s+них|"
                            r"за\s+(?:весь\s+|отчетн\w*\s+)?год)(?![а-яa-z])")
_TOTAL_TAIL_RE = re.compile(r"(?<![а-яa-z])(?:итог\w*|всего)(?![а-яa-z])[^\d]{0,20}?"
                            r"(\d+(?:[.,]\d+)?)(?:\s*(?:т|тн|тонн\w*)(?![а-яa-z]))?\s*[.;]?\s*$")
_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


_QUARTER_ENUM_RE = re.compile(rf"{_QN}((?:\s*(?:[-‐-―−]|,(?=\s)|и(?=\s))\s*{_QN})*)\s*(?:квартал|кв)")
_ENUM_SEP_RE = re.compile(r",|(?<![а-яa-z])и(?![а-яa-z])")


def _period_spans(s: str) -> list[tuple[int, int]]:
    """Места обозначений части периода (квартал, полугодие, месяцы) в значении;
    стоящие подряд через «по», «до», «и», запятую или тире — одно (М7-18)."""
    out: list[tuple[int, int]] = []
    for m in _PERIOD_PART_RE.finditer(s):
        if out and _PERIOD_JOIN_RE.fullmatch(s[out[-1][1]:m.start()]):
            out[-1] = (out[-1][0], m.end())
        else:
            out.append((m.start(), m.end()))
    return out


def _period_count(s: str) -> int:
    """Число обозначений части периода в значении — для правила «два периода и
    два числа — не одна масса»: каждое обозначение — одно, перечисление номеров
    перед «кв» («1 и 2 кв.», «1, 2 и 3 кв.») — по номеру (ревью ЗП-9); «с 1 кв.
    по 2 кв.» — два; диапазон «1–2 кв.» — одно."""
    n = 0
    for m in _PERIOD_PART_RE.finditer(s):
        q = _QUARTER_ENUM_RE.match(m.group(0))
        n += 1 + (len(_ENUM_SEP_RE.findall(q.group(1))) if q else 0)
    return n


def _decimals(s: str) -> list[Decimal]:
    out = []
    for n in _NUM_RE.findall(s):
        try:
            out.append(Decimal(n.replace(",", ".")))
        except InvalidOperation:
            out.append(Decimal(1))
    return out


def _unit_free(s: str) -> str:
    """«м3» — единица, не число."""
    return re.sub(r"(?<![а-яa-z])м\s*[3³](?!\d)", " м ", s)


def _total_of_split(s: str, spans: list[tuple[int, int]]):
    """Масса поля значения с разбивкой по периодам (правило М7-18 выше) или
    None — разбивка без итога."""
    m = _TOTAL_TAIL_RE.search(s)
    if m and m.start() > spans[-1][0]:
        return Decimal(m.group(1).replace(",", "."))
    raw_head = s[:spans[0][0]]
    head = _unit_free(_strip_period(raw_head, bare_years=False))
    nums = _decimals(head)
    if len(nums) != 1:
        return None



    bounds = [b for _a, b in spans]
    nexts = [a for a, _b in spans[1:]] + [len(s)]
    if not all(_decimals(_unit_free(_strip_period(s[b:e], bare_years=False)))
               for b, e in zip(bounds, nexts)):
        return None
    total = nums[0]
    if _TOTAL_WORD_RE.search(raw_head):
        return total
    if head.count("(") > head.count(")"):
        return total
    return None


def _strip_period(s: str, bare_years: bool) -> str:
    """Значение (нижний регистр) без обозначений периода (правило 2 выше)."""
    s = _PERIOD_DATE_RE.sub(" ", s)
    s = _PERIOD_PART_RE.sub(" ", s)
    s = _PERIOD_YEAR_RE.sub(" ", s)
    s = _PERIOD_YEAR_HEAD_RE.sub(" ", s)
    s = _PERIOD_YEAR_PAREN_RE.sub(" ", s)
    s = _PERIOD_YEAR_PREP_RE.sub(r"\1 ", s)
    if bare_years:
        s = _PERIOD_YEAR_BARE_RE.sub(" ", s)
    return s


def _mass_text(value) -> tuple[bool, Decimal | None, bool]:
    """Значение массы со словом отсутствия или обозначением периода (INT-2,
    правило выше) → (разобрано ли этим правилом, число или None — «не число»,
    было ли слово отсутствия). Не разобрано — (False, None, False): обычное
    значение (число без периода: «0,5 т», «2025 т»), его читает прежнее
    правило первого числа."""
    raw = str(value or "").replace(" ", " ").strip()
    if not raw:
        return False, None, False
    try:
        Decimal(raw.replace(",", ".").replace(" ", ""))
        return False, None, False
    except (InvalidOperation, ValueError):
        pass
    s = raw.lower().replace("ё", "е")
    if _ABSENT_RE.match(s):
        return True, Decimal(0), True
    absent = bool(_ABSENT_WORD_RE.search(s))







    spans = _period_spans(s)
    parts = _period_count(s)
    rest = _strip_period(s, bare_years=False)
    rest = _unit_free(rest)
    if absent:







        word, digit = _ABSENT_WORD_RE.search(rest), _DIGIT_RE.search(rest)
        own = word is not None and (digit is None or word.start() < digit.start()) and all(
            _ZERO_WORD_RE.fullmatch(w) for w in re.findall(r"[а-яa-z]+", rest[:word.start()]))
        if not own:
            if parts >= 2 and len(re.findall(r"\d+(?:[.,]\d+)?", rest)) >= 2:
                return True, _total_of_split(s, spans), False
            return True, (_first_number(rest) if digit is not None else None), False
        if _NO_DATA_RE.search(s):
            return True, None, True

        rest = _PERIOD_YEAR_BARE_RE.sub(" ", rest)
    nums = []
    for n in re.findall(r"\d+(?:[.,]\d+)?", rest):
        try:
            nums.append(Decimal(n.replace(",", ".")))
        except InvalidOperation:
            nums.append(Decimal(1))
    if absent:
        if any(n != 0 for n in nums):
            return True, None, True
        if all(_ZERO_WORD_RE.fullmatch(w) for w in re.findall(r"[а-яa-z]+", rest)):
            return True, Decimal(0), True
        return True, None, True
    if rest == s:
        return False, None, False
    if not nums:
        return True, None, False
    if parts >= 2 and len(nums) >= 2:

        return True, _total_of_split(s, spans), False
    return True, _first_number(rest), False


_DASH_RE = re.compile(r"^\s*[-‐-―−]+\s*[.;]?\s*$")


def is_absence_mark(value, dash: bool = True) -> bool:
    """Значение массы — отметка отсутствия о самом значении: слово
    («не образуется», «отсутствует», «нет», и с периодом: «не образуется в
    2025 году») или прочерк (_ABSENT_RE) — документ утверждает «ноль» не
    цифрой. Цифра «0», «нет данных» (неизвестно), слово о другом предмете
    («0,5 т (превышений нет)») — нет. Волна ЗП-7 (SEAM6-2): такое значение из
    справки или акта — сторона правила «0 против ненулевого — вопрос», а не
    масса акта, которую «учитывают через акты» (crosscheck.settle_act_mass_
    candidates). dash=False — только слово: голый прочерк не отметка (в
    ИИ-строке акта прочерк — пустая графа, как «0»; волна ЗП-9, М7-20)."""
    s = str(value or "").replace("\xa0", " ").lower().replace("ё", "е")
    if _DASH_RE.match(s):
        return dash
    if _ABSENT_RE.match(s):
        return True
    if not _ABSENT_WORD_RE.search(s):
        return False
    done, num, absent = _mass_text(s)
    return done and absent and num is not None and num == 0


def _first_number(value):
    """Первое число строки («1,5», «1 234,5», «12,3 т/год», «≈0,8», «3.5E+2»);
    None — чисел нет."""
    s = str(value or "").replace(",", ".").replace(" ", " ")



    m = re.search(r"-?\d+(?:\s\d{3})*(?:\.\d+)?(?:[eE][+-]?\d{1,3})?(?![\w.])", s) \
        or re.search(r"-?\d+(?:\s\d{3})*(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return Decimal(m.group(0).replace(" ", ""))
    except InvalidOperation:
        return None








_QUARTER_RE = re.compile(rf"(?<![\w.,])({_Q})(?:\s*[-‐-―−]\s*({_Q}))?"
                         r"(?:\s*-?\s*(?:й|го|ом|ый|ий|м))?\s*(?:квартал\w*|кв(?:\.|(?![а-яa-z])))")
_ROMAN_Q = {"i": 1, "ii": 2, "iii": 3, "iv": 4}


_QUARTER_LIST_RE = re.compile(rf"(?<![\w.,])({_Q})(?:\s*-?\s*(?:й|го|ом|ый|ий|м))?"
                              r"(?=(?:\s*(?:,\s|и\s)\s*" + _Q + r"(?:\s*-?\s*(?:й|го|ом|ый|ий|м))?)+"
                              r"\s*(?:квартал\w*|кв(?:\.|(?![а-яa-z]))))")


def _q_int(q: str) -> int:
    return int(q) if q.isdigit() else _ROMAN_Q[q]


def _quarter(value):
    """Номер квартала 1–4 из значения (Decimal) или None (правило выше).
    Волна ЗП-9 (М7-21): два и больше разных номера квартала в значении
    («3 кв. и 4 кв.», «III и IV кв.») — не один квартал: None, как диапазон
    «II–III кв.» (раньше — первый: 3, или последний: 4, молча). Квартал в
    скобке-пояснении при квартале вне скобок («2 кв. 2025 (по сравнению с 1
    кв.)») — не второй номер: квартал значения — вне скобок (ревью ЗП-9)."""
    s = str(value or "").replace("\xa0", " ").strip().lower().replace("ё", "е")
    outside = _PAREN_RE.sub(lambda m: " " * len(m.group(0)), s)
    if outside != s and _QUARTER_RE.search(outside):
        s = outside
    found = list(_QUARTER_RE.finditer(s))
    if found:
        if any(m.group(2) for m in found):
            return None
        nums = {_q_int(m.group(1)) for m in found}
        nums |= {_q_int(m.group(1)) for m in _QUARTER_LIST_RE.finditer(s)}
        if len(nums) > 1:
            return None
        return Decimal(nums.pop())
    num = _first_number(s)
    if num is None:
        from ecodoc.core.sanitize import hazard_int
        n = hazard_int(s)
        return Decimal(n) if 1 <= n <= _ROMAN_TOP["quarter"] else None
    if num == num.to_integral_value() and 1 <= num <= _ROMAN_TOP["quarter"]:
        return Decimal(int(num))
    return None


def _word_number(value, attr: str = ""):
    """Число, записанное в документе словом, по полю attr (None — не оно):
    слово отсутствия у массы (_ABSENT_ATTRS) — Decimal(0), и с уточнением
    периода цифрами («не образуется в 2025 году», INT-2); класс опасности /
    квартал римскими цифрами (_ROMAN_TOP) — Decimal(1…5 / 1…4)."""
    s = str(value or "")
    if attr == "quarter":
        return _quarter(s)
    if attr in _ABSENT_ATTRS:
        if _ABSENT_RE.match(s.replace("ё", "е")):
            return Decimal(0)
        done, num, absent = _mass_text(s)
        if done and absent and num is not None:
            return num
    top = _ROMAN_TOP.get(attr)
    if top:
        from ecodoc.core.sanitize import hazard_int
        n = hazard_int(s)
        if 1 <= n <= top:
            return Decimal(n)
    return None


def _number(value, attr: str = ""):
    """Число из значения документа: «1,5», «1 234,5», «12,3 т/год», «≈0,8».

    В документах число почти всегда идёт с единицей измерения или пояснением;
    раньше такие значения молча не записывались — кнопка «Взять» будто не
    срабатывала. Берём первое число, остальное отбрасываем.

    attr — поле значения (необязательно): без цифр в значении читаются слова
    отсутствия у массы (ноль) и римский класс / квартал (_word_number). У
    массы (_ABSENT_ATTRS) слово отсутствия и обозначение периода разбираются
    ДО поиска первого числа (_mass_text, INT-2 волны ЗП-6): «не образуется в
    2025 году» — 0, «нет данных за 2025 год» и «в 2025 году» — не число, «за
    2 квартал 2025 г. — 1,5 т» — 1,5. Квартал (attr quarter) — номер 1–4
    (_quarter, INTAKE6-10 волны ЗП-7): «IV кв. 2025» — 4, «2025» — None."""
    if attr == "quarter":
        return _quarter(value)
    if attr in _ABSENT_ATTRS:
        done, num, _absent = _mass_text(value)
        if done:
            return num
    num = _first_number(value)
    if num is None:
        return _word_number(value, attr) if attr else None
    return num


NOT_A_NUMBER = "значение не число"






OTHER_YEAR_VALUE = "значение за другой год"
_YEAR_DIGITS_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_SINCE_TAIL_RE = re.compile(r"(?<![а-яa-z])(?:с|со|начиная\s+с)\s+(?:\d{1,2}[./]){0,2}$")
_UNTIL_TAIL_RE = re.compile(r"(?<![а-яa-z])(?:до|по)\s+(?:\d{1,2}[./]){0,2}$")



















_PAREN_NUM_RE = re.compile(r"(?<![\d.,])(\d+)(?:([.,])(\d+))?(?!\d)")
_MASS_UNIT_AFTER_RE = re.compile(r"\s*(?:т|тн|тонн\w*|кг|килограмм\w*|м\s*[3³]|куб\w*)(?![а-яa-z])")
_NUM_LABEL_TAIL_RE = re.compile(r"(?:№|(?<![а-яa-z])n|(?<![а-яa-z])пп?\.|пункт\w*|(?<![а-яa-z])ст\.|"
                                r"стать\w*|раздел\w*|табл\.|таблиц\w*|лист\w*|(?<![а-яa-z])стр\.)\s*$")


def _paren_has_mass(inner: str) -> bool:
    """В скобке (без обозначений периода) есть другая масса: число с единицей
    массы / объёма или дробное число, кроме номера («№ 15», «п. 2.3») и даты
    без года («15.03») — правило М7-19 (ревью ЗП-9)."""
    for m in _PAREN_NUM_RE.finditer(inner):
        if _NUM_LABEL_TAIL_RE.search(inner[:m.start()]):
            continue
        if _MASS_UNIT_AFTER_RE.match(inner, m.end()):
            return True
        if m.group(2) == ",":
            return True
        if m.group(2) == "." and not (len(m.group(1)) <= 2 and len(m.group(3)) == 2
                                      and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(3)) <= 12):
            return True
    return False


_DOC_DATE_RE = re.compile(
    r"(?<![а-яa-z])(?:договор\w*|контракт\w*|соглашени\w*|письм\w*|протокол\w*|приказ\w*|"
    r"лицензи\w*|разрешени\w*|паспорт\w*)(?![а-яa-z])"
    r"(?:\s+[^\s()]+){0,3}?[\s,]+от\s+[^()]{0,25}?(?:19|20)\d{2}(?!\d)"
    r"(?:\s*(?:гг?\.?|год\w*)(?![а-яa-z]))?")
_PAREN_RE = re.compile(r"\([^()]*\)")
_PREV_END_DATE_RE = re.compile(r"^31[./]12[./]")
_NEXT_START_DATE_RE = re.compile(r"^0?1[./]0?1[./]")
_END_WORD_TAIL_RE = re.compile(r"(?<![а-яa-z])(?:конец|конц[аеу]|окончани\w*)\s+$")
_START_WORD_TAIL_RE = re.compile(r"(?<![а-яa-z])начал[аеоу]?\s+$")


def _blank(s: str, start: int, end: int) -> str:
    return s[:start] + " " * (end - start) + s[end:]


def _explanation_free(s: str) -> str:
    """Значение без дат документа-основания и пояснений в скобках с другой
    массой (правило М7-19 выше) — той же длины (места годов не сдвигаются)."""
    for m in list(_DOC_DATE_RE.finditer(s)):
        s = _blank(s, m.start(), m.end())
    for m in list(_PAREN_RE.finditer(s)):
        before = s[:m.start()]
        inner = _strip_period(m.group(0), bare_years=True)
        if _DIGIT_RE.search(before) and _paren_has_mass(inner):
            s = _blank(s, m.start(), m.end())
    return s


def _period_marks(value, attr: str = "") -> list[tuple[int, str, int]]:
    """Годы периода значения: [(год в тексте, как, год периода)] — правило
    _period_years; год периода у остатков на начало / конец по дате 31.12 /
    01.01 соседнего года — отчётный год, к которому остаток относится (М7-19)."""
    s = _explanation_free(str(value or "").replace("\xa0", " ").lower().replace("ё", "е"))
    rxs = [_PERIOD_DATE_RE, _PERIOD_PART_RE, _PERIOD_YEAR_RE, _PERIOD_YEAR_HEAD_RE,
           _PERIOD_YEAR_PAREN_RE, _PERIOD_YEAR_PREP_RE]
    if is_absence_mark(s):
        rxs.append(_PERIOD_YEAR_BARE_RE)
    found: dict[int, tuple[int, int]] = {}
    for rx in rxs:
        for m in rx.finditer(s):
            for y in _YEAR_DIGITS_RE.finditer(m.group(0)):
                year = int(y.group(0))
                eff = year
                if rx is _PERIOD_DATE_RE:
                    if attr in _START_ATTRS and _PREV_END_DATE_RE.match(m.group(0)):
                        eff = year + 1
                    elif attr in _END_ATTRS and _NEXT_START_DATE_RE.match(m.group(0)):
                        eff = year - 1
                found.setdefault(m.start() + y.start(), (year, eff))
    out = []
    for pos in sorted(found):
        head = s[:pos]
        year, eff = found[pos]
        if eff == year and attr in _START_ATTRS and _END_WORD_TAIL_RE.search(head):
            eff = year + 1
        elif eff == year and attr in _END_ATTRS and _START_WORD_TAIL_RE.search(head):
            eff = year - 1
        how = "since" if _SINCE_TAIL_RE.search(head) else ("until" if _UNTIL_TAIL_RE.search(head) else "at")
        out.append((year, how, eff))
    return out


_START_ATTRS = frozenset({"accumulated_start", "accumulated_start_nakopl"})
_END_ATTRS = frozenset({"accumulated_end", "accumulated_end_nakopl"})


def _period_years(value, attr: str = "") -> list[tuple[int, str]]:
    """Годы периода в значении массы: [(год, 'since' | 'until' | 'at')] — те
    же обозначения периода, что убирает _mass_text (дата, квартал / месяцы с
    годом, «2025 г.», «за 2025», «2025:», «(2025)»; голый год — только при
    слове отсутствия). «по 2025 т» — масса, а не год. Волна ЗП-9 (М7-19):
    дата документа-основания и пояснение в скобках с другим числом — не
    период; attr — поле (остатки на начало / конец, _period_marks)."""
    return [(year, how) for year, how, _eff in _period_marks(value, attr)]


def _other_year(value, base_year, attr: str = "") -> int:
    """Год периода значения, который не отчётный год базы (правило N-12); 0 —
    такого нет или год базы не задан. attr — поле: остаток на начало «на
    31.12.<прошлый год>» и на конец «на 01.01.<следующий год>» — отчётный год
    (М7-19, волна ЗП-9). Возвращается год, к которому значение относится:
    остаток на конец «на 01.01.2025» — конец 2024-го (2024), а не год даты
    (иначе причина «за другой год (2025; отчётный год базы — 2025)»)."""
    try:
        base = int(base_year or 0)
    except (TypeError, ValueError):
        return 0
    if not base:
        return 0
    for _year, how, eff in _period_marks(value, attr):
        if (how == "since" and eff > base) or (how == "until" and eff < base) \
                or (how == "at" and eff != base):
            return eff
    return 0


def value_problem(key: str, value, base_year=None) -> str:
    """Почему значение кандидата нельзя записать в поле его ключа ('' — можно).

    Х-240 (волна ЗП-4): числовое поле (_DEC_ATTRS / _INT_ATTRS) со значением,
    в котором нет числа (_number → None), — «значение не число: «…»». Так ИИ
    отдаёт в массу вещества строку текста раздела ООС (объект Б, ЭКОДОК-7:
    pollutants[water;name=пищевые отходы].mass_norm = «пищевые отходы сдаются в
    мусорные машины»). write такое не запишет — значит, и предлагать «Взять»
    нечего (crosscheck.settle_value_candidates).

    Волна ЗП-5: слово отсутствия у массы («не образуется», «нет», прочерк) —
    ноль, римский класс опасности / квартал («IV») — число (_word_number):
    не «не число». Единица без числа («т»), пусто, заглушка — «не число».

    Волна ЗП-7 (N-12): base_year — отчётный год базы (crosscheck._base_year):
    масса с годом периода другого года («не образуется в 2024 году», «0,5 т в
    2024 году» при базе 2025) — «значение за другой год (2024; …)». Без
    base_year — прежнее правило.

    Волна ЗП-9 (М7-19): по смыслу поля — остаток на начало «на 31.12.2024» и
    на конец «на 01.01.2026» при базе 2025 — отчётный год; дата документа-
    основания («по договору от 01.02.2024») и пояснение в скобках с другим
    числом («1,2 т (2024 г. — 0,9 т)») периодом значения не считаются."""
    _coll, _sel, attr = parse_key(key)
    if (attr in _DEC_ATTRS or attr in _INT_ATTRS) and _number(value, attr) is None:
        v = re.sub(r"\s+", " ", str(value or "")).strip()
        if len(v) > 80:
            v = v[:79] + "…"
        return f"{NOT_A_NUMBER}: «{v}»"
    if base_year and attr in _ABSENT_ATTRS:
        year = _other_year(value, base_year, attr)
        if year:
            return f"{OTHER_YEAR_VALUE} ({year}; отчётный год базы — {int(base_year)})"
    return ""


def _coerce(coll: str, attr: str, value):
    """Значение для записи в поле attr с типом модели (Decimal / int / str);
    None — значение не годится (не число в числовом поле, заглушка в
    реквизите организации)."""
    if coll == "organization":
        from ecodoc.core.sanitize_records import placeholder_problem
        if placeholder_problem(attr, value):
            return None
    if attr in _DEC_ATTRS:
        return _number(value, attr)
    if attr in _INT_ATTRS:
        num = _number(value, attr)
        return None if num is None else int(num)
    return str(value)






NEW_RECORD_REFUSED = "позиция в базу не заводится"
ZERO_VALUE = "нулевое значение"
ZERO_NEW_RECORD = f"{NEW_RECORD_REFUSED}: {ZERO_VALUE}"
_NEW_RECORD_COLLS = ("objects", "wastes", "pollutants")




WASTE_NO_NAME_NOR_MASS = "нет наименования и количества"
_WASTE_SEED_ATTRS = frozenset({"name", "generated", "transferred", "used", "neutralized",
                               "placed_norm", "placed_over", "accumulated_start",
                               "accumulated_end"})


def _new_value_problem(attr: str, value) -> str:
    """Почему приведённое значение не годится, чтобы ради него завести НОВУЮ
    запись ('' — годится): строка пустая или заглушка («не указано», прочерк),
    число равно нулю («0», «0,000000») — запись была бы пустой, «0 т» (Х-240;
    ревью: ИИ-значение «0» у pollutants[water;name=пищевые отходы].mass_norm
    возвращало сброс «пищевые отходы» 0 т, который карточка ЗП3-13 удаляет).
    В существующую запись ноль и строки пишутся, как прежде."""
    if isinstance(value, (Decimal, int)) and not isinstance(value, bool):
        return ZERO_VALUE if value == 0 else ""
    s = str(value or "").strip()
    if not s:
        return "пустое значение"
    from ecodoc.core.sanitize_records import placeholder_problem
    if placeholder_problem(attr, s):
        return f"значение-заглушка «{s[:40]}»"
    return ""


def _find_record(ctx, coll: str, sel: dict):
    """Существующая запись базы для ключа раздела objects / wastes / pollutants
    (то же сопоставление, что у write); None — записи нет."""
    from ecodoc.core.models import Medium
    from ecodoc.core.waste_agg import norm_fkko
    if coll == "objects":
        return next((o for o in ctx.objects if o.code == sel.get("code")), None)
    if coll == "wastes":
        code = norm_fkko(sel.get("fkko", ""))
        return next((w for w in ctx.wastes if norm_fkko(w.fkko_code) == code), None)
    if coll == "pollutants":
        from ecodoc.core import sanitize
        want_medium = Medium.AIR if sel.get("medium", "air") == "air" else Medium.WATER
        norm = sanitize.norm_code(sel.get("code", "")) or sel.get("code", "")
        return next((p for p in ctx.pollutants
                     if p.medium == want_medium
                     and ((sel.get("code")
                           and (sanitize.norm_code(p.code) or p.code) == norm)
                          or (not sel.get("code") and p.name == sel.get("name")))), None)
    return None


def _new_record(coll: str, sel: dict, attr: str, value) -> tuple:
    """Новая запись раздела по ключу — (запись, '') или (None, причина).
    Запись в контекст НЕ кладётся (это делает write вместе со значением).
    Новая позиция — только через санитар (код объекта НВОС, ФККО, вещество)
    и только ради значения, которое что-то даёт (_new_value_problem)."""
    from ecodoc.core.models import Medium, NVOSObject, Pollutant, WasteFlow
    from ecodoc.core.waste_agg import norm_fkko
    if coll == "objects":
        code = sel.get("code")
        if not code:
            return None, "не указан код объекта НВОС"
        from ecodoc.core import nvos
        if not nvos.is_valid(nvos.normalize(code)):
            return None, f"«{code}» — не код объекта НВОС"
        why = _new_value_problem(attr, value)
        if why:
            return None, why
        return NVOSObject(code=code, region_code=code.split("-")[0]), ""
    if coll == "wastes":
        code = norm_fkko(sel.get("fkko", ""))
        if not code:
            return None, "не указан код ФККО"

        from ecodoc.core import sanitize
        v = sanitize.check_waste(code)
        if not v.ok:
            return None, v.reason or f"код ФККО {code} не прошёл проверку"
        if attr not in _WASTE_SEED_ATTRS:
            return None, (f"{WASTE_NO_NAME_NOR_MASS} — отход по одному полю «{attr}» "
                          f"не заводится")
        why = _new_value_problem(attr, value)
        if why:
            return None, why
        return WasteFlow(fkko_code=code), ""
    if coll == "pollutants":
        if not (sel.get("code") or sel.get("name")):
            return None, "не указаны ни код, ни наименование вещества"
        want_medium = Medium.AIR if sel.get("medium", "air") == "air" else Medium.WATER
        from ecodoc.core import sanitize
        v = sanitize.check_substance(sel.get("code"), sel.get("name"),
                                     "water" if want_medium == Medium.WATER else "air")
        if not v.ok:
            return None, v.reason or "не вещество"
        why = _new_value_problem(attr, value)
        if why:
            return None, why
        obj = Pollutant(code=v.code or sel.get("code", ""), name=sel.get("name", ""))
        obj.medium = want_medium
        return obj, ""
    return None, ""


def new_record_problem(ctx, key: str, value) -> str:
    """Почему по значению кандидата в базу НЕ заводится новая запись (вещество,
    отход, объект НВОС) — «позиция в базу не заводится: …»; '' — запись по
    ключу уже есть, раздел не из этих, значение не число (это value_problem)
    или завести можно. Х-240, ревью ЗП-4: нулевое значение («0» — сброс
    «пищевые отходы» 0 т) и позиция, которую не пускает санитар («пищевые
    отходы» — отход, а не загрязняющее вещество)."""
    coll, sel, attr = parse_key(key)
    if ctx is None or coll not in _NEW_RECORD_COLLS:
        return ""
    if _find_record(ctx, coll, sel) is not None:
        return ""
    val = _coerce(coll, attr, value)
    if val is None:
        return ""
    obj, why = _new_record(coll, sel, attr, val)
    if obj is not None or not why:
        return ""
    return f"{NEW_RECORD_REFUSED}: {why}"


def has_record(ctx, key: str) -> bool:
    """Есть ли в базе запись, к которой относится ключ раздела objects / wastes
    / pollutants (то же сопоставление, что у write)."""
    coll, sel, _attr = parse_key(key)
    return ctx is not None and coll in _NEW_RECORD_COLLS \
        and _find_record(ctx, coll, sel) is not None


def write(ctx, key: str, value) -> bool:
    """Записать принятое значение в контекст с правильным типом.

    Значения приходят строками (из документа или от пользователя), а модель
    хранит Decimal/int — поэтому приведение здесь, а не в вызывающем коде.

    Х-240 (волна ЗП-4): значение приводится и проверяется ДО того, как
    заводится новая запись (вещество, отход, объект НВОС), и новая запись
    кладётся в контекст только вместе с записанным значением. Раньше запись
    заводилась первой: write(…pollutants[water;name=Взвешенные вещества]
    .mass_norm, «пищевые отходы сдаются в мусорные машины») возвращал False,
    а в базе оставалось вещество 0 т — его сохраняли и автоприём (crosscheck.
    auto_apply), и «Взять» в «Найденных данных» (crosscheck.decide). Не прошло
    — False, контекст не изменён.

    Ревью ЗП-4: новая запись не заводится и ради нулевого значения («0» —
    сброс «пищевые отходы» 0 т), и по позиции, которую не пускает санитар
    (_new_record → new_record_problem, одно правило с crosscheck); в
    существующую запись ноль пишется, как прежде."""
    coll, sel, attr = parse_key(key)
    if coll in ("wastes", "waste_acts") and sel.get("fkko"):
        from ecodoc.core.waste_exclude import is_excluded
        if is_excluded(ctx, sel["fkko"]):
            return False
    if key == SITE_ADDRESS_KEY:
        from ecodoc.core.waste_refdata import _looks_like_address
        if not isinstance(value, str) or not _looks_like_address(value):
            return False
        ctx.extra["site_address"] = value.strip()
        return True
    value = _coerce(coll, attr, value)
    if value is None:
        return False
    obj = None
    new_in = None
    if coll == "organization":
        obj = ctx.organization
    elif coll == "period":
        obj = ctx.period
    elif coll in _NEW_RECORD_COLLS:
        obj = _find_record(ctx, coll, sel)
        if obj is None:
            obj, _why = _new_record(coll, sel, attr, value)
            if obj is None:
                return False
            new_in = getattr(ctx, coll)
    elif coll == "waste_acts":
        obj = find_act(ctx, key)
        if obj is None:







            return False
    if obj is None or not hasattr(obj, attr):
        return False
    setattr(obj, attr, value)
    if new_in is not None:
        new_in.append(obj)
    return True




def path_for(site_dir: str | Path) -> Path:
    return Path(site_dir) / FILE


def site_of(c) -> Path | None:
    """Папка площадки, из хранилища которой кандидат (её ставит Store при
    чтении и дозаписи; не поле Candidate — в candidates.json не пишется).
    По ней сверка находит кэш текста документа кандидата (crosscheck: год
    формы 2-ТП из её текста, волна ЗП-6). None — кандидат не из хранилища."""
    return getattr(c, "_site_dir", None)


def _mark_site(c, site_dir) -> None:
    try:
        object.__setattr__(c, "_site_dir", Path(site_dir) if site_dir else None)
    except (AttributeError, TypeError):
        pass


class Store:
    """Кандидаты площадки: чтение, дозапись с дедупом, решения пользователя."""

    def __init__(self, site_dir: str | Path):
        self.site_dir = Path(site_dir)
        self.items: list[Candidate] = []
        self.load()

    def load(self) -> "Store":
        p = path_for(self.site_dir)
        self.items = []
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8-sig"))
                known = set(Candidate.__dataclass_fields__)
                self.items = [Candidate(**{k: v for k, v in it.items() if k in known})
                              for it in data.get("items", [])]
            except (OSError, json.JSONDecodeError, TypeError):
                self.items = []
        for c in self.items:
            _mark_site(c, self.site_dir)
        return self

    def save(self) -> Path:
        p = path_for(self.site_dir)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1,
                                   "items": [asdict(c) for c in self.items]},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
        atomic_replace(tmp, p)
        return p

    def add(self, cand: Candidate) -> Candidate:
        """Добавить находку. Повтор того же значения из того же файла не плодит
        дублей и НЕ воскрешает отклонённое пользователем."""
        with _LOCK:
            for c in self.items:
                if c.id == cand.id:
                    c.seen += 1
                    if not c.quote and cand.quote:
                        c.quote, c.page, c.exact = cand.quote, cand.page, cand.exact
                    return c
            _mark_site(cand, self.site_dir)
            self.items.append(cand)
            return cand

    def by_id(self, cid: str) -> Candidate | None:
        return next((c for c in self.items if c.id == cid), None)

    def fresh(self) -> list[Candidate]:
        return [c for c in self.items if c.state == NEW]


class Sink:
    """Приёмник находок для разбора: копит кандидатов и разом пишет в файл."""

    def __init__(self, site_dir: str | Path | None):
        self.store = Store(site_dir) if site_dir else None
        self.added: list[Candidate] = []

    def add(self, key: str, value, *, label: str = "", doc: str = "", file: str = "",
            page: int = 0, exact: bool = False, quote: str = "",
            method: str = "ai", model: str = "", unit: str = "",
            state: str = NEW, reason: str = "") -> None:
        if self.store is None or not key or value in (None, ""):
            return


        if isinstance(value, (Decimal, float)):
            from ecodoc.core import num
            value = num.plain(value)
        c = Candidate(key=key, value=str(value), label=label or key, doc=doc,
                      file=file, page=page, exact=exact, quote=quote,
                      method=method, model=model, unit=unit,
                      state=state, reason=reason)
        self.added.append(self.store.add(c))

    def flush(self) -> int:
        if self.store is None:
            return 0
        self.store.save()
        return len(self.added)
