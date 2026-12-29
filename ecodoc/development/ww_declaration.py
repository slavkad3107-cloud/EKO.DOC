"""Декларация о составе и свойствах сточных вод (Правила № 644).

Форма — приложение № 1(1) к Правилам холодного водоснабжения и водоотведения,
утв. ПП РФ от 29.07.2013 № 644 (введено ПП РФ от 22.05.2020 № 728; ред. Правил
от 28.11.2023); порядок — разд. VIII, пп. 124–130; перечень веществ —
приложение № 5. Реквизиты и справочник — core/ww_norms (FORM_NPA — из
core/forms_norms.NORMS['ww-declaration']). Документ — .docx А4 через
core/docx_base, структура строго по форме: блок организации ВКХ, вид документа,
пп. 1–6, таблица из 4 граф по канализационным выпускам, примечания 1–6,
приложения, срок действия (заполняет ВКХ), подпись.

Ввод — extra['ww_declaration'] (окно — зона UI):
  year, kind (первичный | корректирующий), date (дата подготовки), vk_org,
  contract {number, date} | строка (иначе extra.water.contract), object_address,
  proxy {name, position, basis} | строка, activity, scheme_sheets,
  outlets [{number, zone, well, system: бытовая | общесплавная | ливневая}],
  results [{outlet, date, protocol_no, lab, substances [{name, value, unit}]}]
    — анализы проб сточных вод по поручению абонента (аккредитованная
      лаборатория, п. 129),
  vkh_results [то же] — результаты контроля состава и свойств сточных вод,
      проводимого ВКХ (п. 129: учитываются за 2 предшествующих года; п. 130:
      значение ниже их минимума — основание отказа),
  values {номер выпуска: {вещество: значение}} — ручной выбор эколога,
  confirm_values — эколог подтвердил значения по умолчанию,
  window_years — окно собственных анализов (умолчание программы — 2 года),
  local_norms [вещества] — вещества с нормативами состава сточных вод органа
      местного самоуправления (п. 129; программа их не знает),
  los {present, year, composition}, avg_m3_day_last_year (п. 6 примечаний),
  avg_m3_day (за 1 июля–30 июня, п. 124 — обязанность), control_well, housing
  (признаки — «да» / «нет», core/num.flag), lab_outlet — выпуск для строк
  протоколов из приёма, где выпуск не назван.

Источники концентраций: этот ввод и протоколы КХА сточной воды, принятые при
приёме документов (extra.ww_lab_results — ai/analyzer.store_ww_lab_results;
в extra.lab_results КХА воды не идёт). Ручной результат абонента того же
выпуска и вещества главнее протокола из приёма (провенанс — в notes); строка
из приёма без номера выпуска или с сомнением «чей протокол» не печатается
(сомнение, пробел). «Сточн» в объекте исследований бывает и у осадка очистки
сточных вод (отход, %, мг/кг) — такие записи (с кодом ФККО, в %, мг/кг) не
принимаются.

Значение по веществу (п. 129: «в интервале от минимального до максимального
значения результатов анализов»): ручное (ww_declaration.values) — с проверкой
интервала (не ниже минимума контроля ВКХ — п. 130), иначе УМОЛЧАНИЕ ПРОГРАММЫ:
максимум результатов абонента и ВКХ (по нему ВКХ ежемесячно считает плату —
пп. 119, 123: пробел «подтвердите»); pH — значение, наиболее удалённое от нормы
6–9 (при разбросе по обе стороны нормы — пробел); поз. 8 «Соотношение
ХПК:БПК5» — расчёт по заявленным ХПК и БПК5 (сноска 4 к приложению № 5);
нулевые значения не указываются (п. 129); «менее X» — не ноль: пробел
«укажите число — решение эколога» и ручное значение без проверки интервала;
не точнее 6 знаков после запятой; единицы — как в протоколе; результаты
одного вещества в разных единицах (мг/дм3 и мкг/дм3) без пересчёта не
сравниваются — значение не выбирается, пробел. Недостающие
позиции приложения № 5 и местных нормативов — пробел (п. 130), строки не
выдумываются. Служебные пометки (источник значения, «[требуется: …]») — только
в черновике; реквизиты абонента — через core/org_guard, как в заявке НВОС
(чужие → ЧЕРНОВИК_).
"""
from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from ecodoc.core import ww_norms as W
from ecodoc.core.models import ReportContext

CODE = "ww-declaration"
REQ = "[требуется: {}]"
KIND_PRIMARY, KIND_CORRECTIVE = "ПЕРВИЧНЫЙ", "КОРРЕКТИРУЮЩИЙ"
TABLE_HEADER = ["N п/п", "Наименование вещества или показателя", "Единица измерения",
                "Фактическая концентрация i-го загрязняющего вещества или фактический показатель "
                "свойств сточных вод абонента"]

NOTE_1 = ("1. Значение фактической концентрации i-го загрязняющего вещества или фактического "
          "показателя сточных вод абонента определяется по валовому содержанию в натуральной пробе "
          "сточных вод.")
NOTE_2 = ("2. Фактические концентрации загрязняющих веществ и фактические показатели свойств сточных "
          "вод характеризуют состав и свойства сточных вод, которые абонент сбрасывает в "
          "централизованную систему водоотведения и значения которых обязуется соблюдать в течение "
          "срока действия декларации. Фактические концентрации могут содержать превышения нормативов "
          "состава сточных вод и максимально допустимых значений показателей и концентраций по перечню, "
          "приведенному в приложении N 5 к Правилам холодного водоснабжения и водоотведения, "
          "утвержденным постановлением Правительства Российской Федерации от 29 июля 2013 г. N 644 "
          "\"Об утверждении Правил холодного водоснабжения и водоотведения и о внесении изменений в "
          "некоторые акты Правительства Российской Федерации\". Указанный перечень загрязняющих веществ "
          "не может предусматривать вещества, материалы, отходы и (или) сточные воды, запрещенные к "
          "сбросу в централизованную систему водоотведения.")
APP_1 = ("схема внутриплощадочных канализационных сетей объекта абонента с указанием колодцев "
         "присоединения к централизованной системе водоотведения и канализационных колодцев, "
         "предназначенных для контроля состава и свойств сточных вод, заверенная печатью абонента (при "
         "наличии) и подписью его представителя (приложение N 1)")
APP_2 = "копия доверенности лица, уполномоченного на подписание декларации по доверенности (приложение N 2)"

_FOREIGN_UNITS = re.compile(r"%|мг/кг|г/кг|мг/м3|мг/м³|мг/куб\.?\s*м\b", re.I)
_FKKO_RX = re.compile(r"(?<!\d)\d\s?\d{2}\s?\d{3}\s?\d{2}\s?\d{2}\s?\d(?!\d)")




def _extra(ctx) -> dict:
    return ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}


def _cfg(ctx) -> dict:
    c = _extra(ctx).get("ww_declaration")
    return c if isinstance(c, dict) else {}


def _s(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _today() -> date:
    from ecodoc.core import refdata
    return refdata.today()


_YEAR_ONLY_RX = re.compile(r"\s*(\d{4})\s*(?:г(?:ода?|\.)?)?\s*", re.I)


def _year_only(value) -> int | None:
    """Год без дня и месяца («2026», «2026 г.», «2026 год», 2026) → 2026;
    иное — None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 1900 < value < 2200 else None
    m = _YEAR_ONLY_RX.fullmatch(str(value or ""))
    return int(m.group(1)) if m and 1900 < int(m.group(1)) < 2200 else None


def _as_date(value) -> date | None:
    """Дата отбора / подготовки. Один год (числом или строкой «2026»,
    «2026 г.» — поле «Дата отбора» окна свободное) датой не считается: None,
    а не 31.12 года (refdata.as_date подставляет 31.12 — умолчание других
    документов): дата без дня и месяца не проверяется окном учёта, как
    отсутствующая, и в подписи протокола остаётся исходный текст."""
    from ecodoc.core import refdata
    if isinstance(value, int) or _year_only(value) is not None:
        return None
    return refdata.as_date(value)


def prep_date(ctx) -> date:
    """Дата подготовки декларации: ww_declaration.date, иначе сегодня."""
    return _as_date(_cfg(ctx).get("date")) or _today()


def _year_ok(raw) -> int | None:
    """Год числом или единственное число 20ГГ в подписи, без диапазона и дат."""
    digits = re.findall(r"\d+", _s(raw))
    if len(digits) != 1 or len(digits[0]) != 4:
        return None
    year = int(digits[0])
    if 2000 <= year < 2100 or (_s(raw) == digits[0] and 1990 < year < 2200):
        return year
    return None


def decl_year(ctx, strict: bool = False) -> int:
    """Пусто — очередной год. Нераспознанный ввод в календаре (strict) даёт 0."""
    raw = _cfg(ctx).get("year")
    y = _year_ok(raw)
    if y is not None:
        return y
    if strict and _s(raw):
        return 0
    return prep_date(ctx).year + 1


def _years_back(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year - years)
    except ValueError:
        return d.replace(year=d.year - years, day=28)


def _fmt(d: Decimal) -> str:
    """Значение декларации: не точнее 6 знаков после запятой (п. 129), без
    хвостовых нулей, с запятой; меньше 0,000001 — «» (нельзя записать)."""
    q = d.quantize(Decimal(1).scaleb(-W.MAX_DECIMALS), rounding=ROUND_HALF_UP)
    if q == 0:
        return ""
    s = format(q.normalize(), "f")
    return s.replace(".", ",")


def _dec(value) -> Decimal | None:
    from ecodoc.core import docx_base
    result = docx_base.to_decimal(value)
    return result if result is not None and result.is_finite() else None


_BELOW_RX = re.compile(r"^(?:<=?|≤|менее|ниже|меньше|не\s+более|less\s+than)\s*"
                       r"(?:предела\s+(?:обнаружения|определения)\s*)?"
                       r"(?P<x>[-+]?\d+(?:[.,]\d+)?)?", re.I)
_ND_RX = re.compile(r"^(?:н/?о|не\s*обн|не\s+обнаруж|отсутств|н\.\s*о\.)", re.I)


def parse_value(raw) -> tuple[str, Decimal | None]:
    """Результат анализа → (вид, число): 'num' — число > 0; 'zero' — 0;
    'below' — «менее X» / «<X» (число — X или None); 'nd' — «не обнаружено»;
    'bad' — не разобрано. «6,8 ± 0,2» → 6,8 (погрешность отбрасывается)."""
    if isinstance(raw, bool) or raw is None:
        return "bad", None
    if isinstance(raw, (int, float, Decimal)):
        d = _dec(raw)
        return ("zero" if d == 0 else "num", d) if d is not None and d >= 0 else ("bad", None)
    s = _s(raw).replace("−", "-")
    if not s:
        return "bad", None
    m = _BELOW_RX.match(s)
    if m and not re.match(r"^[-+]?\d", s):
        x = _dec(m.group("x")) if m.group("x") else None
        return "below", x
    if _ND_RX.match(s):
        return "nd", None
    s = re.split(r"\s*(?:±|\+/-|\+-)\s*", s)[0]
    d = _dec(s)
    if d is None or d < 0:
        return "bad", None
    return ("zero" if d == 0 else "num"), d


def _norm_outlet(value) -> str:
    s = _s(value).lower()
    s = re.sub(r"^(?:канализационный\s+)?(?:выпуск|вып\.?)\s*", "", s)
    s = re.sub(r"^(?:n|№)\s*", "", s)
    return s.strip()




_FLAG_KEYS = ("control_well", "housing")
_FLAG_LABELS = {"control_well": "контрольный канализационный колодец",
                "housing": "ТСЖ, ЖСК, управляющая организация МКД или собственник жилых помещений"}


def _flags(cfg: dict) -> dict:
    """Признаки п. 124 из ввода одним правилом с окном и расчётом
    (core/num.flag): «нет» / «да» строкой, 0 / 1 — как False / True; пусто и
    не распознано — None."""
    from ecodoc.core import num
    return {k: num.flag(cfg.get(k)) for k in _FLAG_KEYS if k in cfg}


def excluded(ctx) -> str:
    """Почему декларация не подаётся независимо от объёма (п. 124: нет
    контрольного колодца; ТСЖ, ЖСК, УК МКД, собственники жилых помещений), «» —
    не исключена. Правило одно с календарём и применимостью
    (calendar.engine.ww_declaration_excluded — core/applicability.check(ctx,
    'ww-declaration')); признаки control_well / housing ему передаются
    разобранными num.flag (окно и ручной JSON пишут «нет» / «да» строкой —
    проверка «is False» такой ввод не видела: на экране «не подаётся», а
    декларация печаталась)."""
    cfg = _cfg(ctx)
    flags = _flags(cfg)
    try:
        from ecodoc.calendar.engine import ww_declaration_excluded
    except ImportError:
        return ("п. 124: без контрольного канализационного колодца декларация не допускается"
                if flags.get("control_well") is False else "")
    if any(cfg.get(k) is not v for k, v in flags.items()):
        import copy
        view = copy.copy(ctx)
        view.extra = dict(_extra(ctx))
        view.extra["ww_declaration"] = dict(cfg, **flags)
        return ww_declaration_excluded(view)
    return ww_declaration_excluded(ctx)




def _outlets(ctx, c) -> list[dict]:
    cfg = _cfg(ctx)
    out = []
    for i, x in enumerate(cfg.get("outlets") or []):
        if not isinstance(x, dict):
            continue
        number = _s(x.get("number")) or str(i + 1)
        system = _s(x.get("system")).lower()
        out.append({"i": i, "number": number, "zone": _s(x.get("zone")), "well": _s(x.get("well")),
                    "system": system})
    if not out:
        c.gap(OUTLETS_GAP)
        out.append({"i": None, "number": "", "zone": "", "well": "", "system": ""})
    return out


OUTLETS_GAP = ("п. 6: канализационные выпуски не заданы — номер выпуска, технологическая зона водоотведения, "
               "контрольный колодец и система водоотведения (бытовая / общесплавная / ливневая) — договор "
               "водоотведения / акт разграничения («Канализационные выпуски»)")


def _match_outlet(rec_outlet, outlets: list[dict]) -> dict | None:
    if len(outlets) == 1 and not _s(rec_outlet):
        return outlets[0]
    key = _norm_outlet(rec_outlet)
    if not key:
        return None
    for o in outlets:
        if key and (key == _norm_outlet(o["number"]) or (o["well"] and key == o["well"].lower())):
            return o
    return None





LAB_KEY = "ww_lab_results"


LAB_OUTLET_KEY = "lab_outlet"
LAB_OUTLET_LABEL = "Выпуск для протоколов из приёма без номера выпуска"


def _sub_key(name) -> str:
    """Ключ вещества: позиция приложения № 5 или «x:<наименование>»."""
    name = _s(name)
    return W.key_of(name) or ("x:" + W.norm_name(name) if name else "")


def _lab_records(ctx) -> list[dict]:
    """Строки extra.ww_lab_results → записи как у «Результаты анализов проб сточных вод абонента»
    ({outlet, date, protocol_no, lab, file, page, doubt, substances}) — по
    одной на протокол (файл, номер, дата, выпуск, лаборатория, сомнение);
    значения и единицы — как в протоколе."""
    rows = _extra(ctx).get(LAB_KEY)
    if not isinstance(rows, list):
        return []
    out: dict[tuple, dict] = {}
    for x in rows:
        if not isinstance(x, dict):
            continue
        k = tuple(_s(x.get(f)) for f in ("file", "protocol_no", "date", "outlet", "lab", "doubt"))
        rec = out.setdefault(k, {"outlet": _s(x.get("outlet")), "date": _s(x.get("date")),
                                 "protocol_no": _s(x.get("protocol_no")), "lab": _s(x.get("lab")),
                                 "file": _s(x.get("file")) or _s(x.get("_src")), "page": x.get("page"),
                                 "doubt": _s(x.get("doubt")), "substances": []})
        rec["substances"].append({"name": x.get("name"), "value": x.get("value"), "unit": x.get("unit")})
    return list(out.values())


def _records(ctx) -> list[tuple[str, int, dict]]:
    """Результаты анализов: ручной ввод (results — анализы абонента,
    vkh_results — контроль ВКХ) и протоколы КХА сточной воды из приёма
    (extra.ww_lab_results, src 'lab' — анализы абонента, окно как у results)."""
    cfg = _cfg(ctx)
    out = []
    for src, k in (("own", "results"), ("vkh", "vkh_results")):
        for i, r in enumerate(cfg.get(k) or []):
            if isinstance(r, dict):
                out.append((src, i, r))
    for i, r in enumerate(_lab_records(ctx)):
        out.append(("lab", i, r))
    return out


def _proto(r: dict, src: str) -> str:
    no = _s(r.get("protocol_no"))
    d = _as_date(r.get("date"))
    d = d.strftime("%d.%m.%Y") if d else _s(r.get("date"))
    head = "контроль ВКХ" if src == "vkh" else "протокол"
    text = f"{head}" + (f" № {no}" if no else "") + (f" от {d}" if d else "")
    if src == "lab":
        page = _s(r.get("page"))
        where = ", ".join(x for x in (_s(r.get("file")), page and f"л. {page}") if x)
        text += " (приём документов" + (f": {where}" if where else "") + ")"
    return text


def _protocol_pair(subs: list[dict]) -> tuple[Decimal | None, Decimal | None]:
    """Только однозначная пара из одной записи, независимо от подписей протоколов."""
    parts = {k: set() for k in W.RATIO_PARTS}
    for item in subs:
        key = _sub_key(item.get("name"))
        if key in parts and W.unit_ok("mg", item.get("unit"), key=key):
            kind, value = parse_value(item.get("value"))
            if kind == "num":
                parts[key].add(value)
    cod, bod = (next(iter(v)) if len(v) == 1 else None for v in parts.values())
    return cod, bod


def _result_slot(name, pos):
    return {"name": name, "pos": pos, "nums": [], "vkh": [], "zero": [], "below": [],
            "units_rejected": {}}


def _collect(ctx, c, outlets: list[dict]) -> dict:
    """Результаты по выпускам: {номер выпуска: {ключ вещества: запись}} и
    учёт «пришло = принято + отклонено + сомнения» по каждому выпуску.

    Протоколы из приёма (extra.ww_lab_results) идут вместе с ручными
    results / vkh_results; ручной результат абонента (results) того же
    выпуска и вещества, прошедший проверки (окно, дата, единица, значение),
    главнее: строки протоколов из приёма по нему не учитываются (отклонено
    «заменено ручным вводом», провенанс — в notes); отклонённый ручной
    результат строку из приёма не вытесняет.
    Строка из приёма без номера выпуска (выпуск в протоколе не назван) или с
    сомнением стража «чей протокол» — сомнение: не печатается, пробел.
    Поз. 8 «Соотношение ХПК:БПК5» из протокола — отклонено с причиной
    (расчётная по заявленным ХПК и БПК5, сноска 4); значение протокола
    сверяется с расчётом (_outlet_rows)."""
    cfg = _cfg(ctx)
    today = prep_date(ctx)
    try:
        own_years = int(cfg.get("window_years", W.OWN_WINDOW_YEARS_DEFAULT) or 0)
    except (TypeError, ValueError):
        own_years = W.OWN_WINDOW_YEARS_DEFAULT
    own_from = _years_back(today, own_years) if own_years > 0 else None
    vkh_from = _years_back(today, W.VKH_LOOKBACK_YEARS)
    by: dict[str, dict] = {o["number"]: {} for o in outlets}
    acc = {o["number"]: {"in": 0, "ok": 0, "rejected": [], "doubt": 0, "protocols": set(), "vkh": set(),
                         "replaced": [], "lab_doubt": [], "lab_doubt_n": 0, "lab_doubt_keys": set()}
           for o in outlets}
    ratio = {o["number"]: [] for o in outlets}
    orphan: list[str] = []
    orphan_n = 0
    missing_lab_outlet = False
    undated: list[str] = []


    records = sorted(_records(ctx), key=lambda t: t[0] == "lab")

    lab_outlet = (_match_outlet(cfg.get(LAB_OUTLET_KEY), outlets)
                  if _s(cfg.get(LAB_OUTLET_KEY)) else None)
    if _s(cfg.get(LAB_OUTLET_KEY)) and lab_outlet is None:
        c.gap(f"п. 6: выпуск для протоколов из приёма без номера выпуска «{_s(cfg.get(LAB_OUTLET_KEY))}» не "
              f"найден среди выпусков декларации. Проверьте поле «{LAB_OUTLET_LABEL}» "
              "и таблицу «Канализационные выпуски».")





    manual_keys: set[tuple[str, str]] = set()
    for src, i, r in records:
        subs = [s for s in (r.get("substances") or []) if isinstance(s, dict)]
        lab_no_outlet = src == "lab" and not _s(r.get("outlet"))
        if lab_no_outlet:



            o = lab_outlet or (outlets[0] if len(outlets) == 1 else None)
        else:
            o = _match_outlet(r.get("outlet"), outlets)
        label = _proto(r, src)
        if o is None:
            orphan.append(f"{label} (выпуск «{_s(r.get('outlet')) or '—'}»): {len(subs)} знач.")
            orphan_n += len(subs)
            missing_lab_outlet |= lab_no_outlet
            continue
        a = acc[o["number"]]
        a["in"] += len(subs)
        fkko = _s(r.get("fkko") or r.get("fkko_code")) or (
            _FKKO_RX.search(_s(r.get("object"))) and "код в объекте")
        if fkko:
            a["rejected"].append((f"{label}: запись с кодом ФККО — протокол отхода, не сточной воды "
                                  f"({len(subs)} знач.)", len(subs)))
            continue
        d = _as_date(r.get("date"))
        start = vkh_from if src == "vkh" else own_from
        y = _year_only(r.get("date")) if d is None else None
        if d is None and y is not None and y > today.year:
            a["rejected"].append((f"{label}: год позже года подготовки декларации ({len(subs)} знач.)",
                                  len(subs)))
            continue
        if d is None and y is not None and start is not None and y < start.year:
            why = ("старше 2 предшествующих лет контроля ВКХ (п. 129)" if src == "vkh" else
                   f"старше окна {own_years} г. до даты подготовки (умолчание программы, "
                   "поле «Учитывать собственные анализы за последние, лет»)")
            a["rejected"].append((f"{label}: {why} ({len(subs)} знач.)", len(subs)))
            continue
        if d is None:
            undated.append(label)
        elif d > today:
            a["rejected"].append((f"{label}: дата позже даты подготовки декларации ({len(subs)} знач.)",
                                  len(subs)))
            continue
        elif start is not None and d < start:
            why = ("старше 2 предшествующих лет контроля ВКХ (п. 129)" if src == "vkh" else
                   f"старше окна {own_years} г. до даты подготовки (умолчание программы, "
                   "поле «Учитывать собственные анализы за последние, лет»)")
            a["rejected"].append((f"{label}: {why} ({len(subs)} знач.)", len(subs)))
            continue
        lab_doubt = ""
        if src == "lab":
            lab_doubt = "; ".join(x for x in (
                f"выпуск в протоколе не назван — укажите выпуск в поле «{LAB_OUTLET_LABEL}» "
                "или в строках протокола" if lab_no_outlet and lab_outlet is None else "",
                _s(r.get("doubt"))) if x)
        for s in subs:
            name = _s(s.get("name"))
            key = _sub_key(name)
            if not key:
                a["rejected"].append((f"{label}: значение без наименования вещества", 1))
                continue
            if src == "lab" and (o["number"], key) in manual_keys:
                a["replaced"].append((name, label))
                continue
            if lab_doubt:
                a["doubt"] += 1
                a["lab_doubt_n"] += 1
                a["lab_doubt_keys"].add(key)
                a["lab_doubt"].append((label, lab_doubt, f"{name} = {_s(s.get('value')) or '—'}"))
                continue
            if key == W.RATIO_KEY:

                v = _s(s.get("value")) or "—"
                why = ("поз. 8 расчётная по заявленным ХПК и БПК5 (сноска 4 к приложению № 5), значение "
                       "протокола не печатается" if o["system"] not in W.SYSTEM_STORM else
                       "в разделе II приложения № 5 (ливневая система) такого показателя нет, значение "
                       "протокола не печатается")
                a["rejected"].append((f"{label}: соотношение ХПК:БПК5 {v} — {why}", 1))
                ratio[o["number"]].append((v, label, *_protocol_pair(subs)))
                continue
            unit = _s(s.get("unit"))
            pos = W.position(key, o["system"]) or W.position(key, "ливневая") or W.position(key, "")
            kind = pos.kind if pos else "mg"
            normalized = W.unit_norm(unit)
            oxygen_unit = normalized in ("мго/дм3", "мгo/дм3")
            if (((pos or oxygen_unit) and not W.unit_ok(kind, unit, key=key))
                    or (not pos and _FOREIGN_UNITS.search(unit))):


                if (pos and kind == "mg" and not oxygen_unit and normalized != "мг/дм3"
                        and normalized.endswith(("/дм3", "/м3"))):
                    slot = by[o["number"]].setdefault(key, _result_slot(name, pos))
                    slot["units_rejected"].setdefault(normalized, unit)
                a["rejected"].append((f"{label}: {name} — единица «{unit or 'не указана'}» не принята "
                                      "(концентрация в сточной воде — мг/дм³, мг/л; pH — единицы; "
                                      "температура — °C)", 1))
                continue
            vk, v = parse_value(s.get("value"))
            if src == "own" and vk in ("num", "zero", "below", "nd"):
                manual_keys.add((o["number"], key))
            slot = by[o["number"]].setdefault(key, _result_slot(name, pos))
            if vk == "num":
                slot["nums"].append((v, unit, label, src))
                if src == "vkh":
                    slot["vkh"].append(v)
                a["ok"] += 1
                (a["vkh"] if src == "vkh" else a["protocols"]).add(label)
            elif vk == "zero":
                slot["zero"].append(label)
                a["rejected"].append((f"{label}: {name} — нулевое значение (п. 129: не указываются)", 1))
            elif vk in ("below", "nd"):
                slot["below"].append((v, unit, label, src, _s(s.get("value"))))
                a["doubt"] += 1
            else:
                a["rejected"].append((f"{label}: {name} — значение «{_s(s.get('value'))}» не разобрано", 1))
    if orphan:
        hint = f" Для строк из приёма заполните поле «{LAB_OUTLET_LABEL}»." if missing_lab_outlet else ""
        c.gap("п. 6: результаты анализов не отнесены к выпуску. Проверьте номер выпуска или колодец "
              "в таблице «Канализационные выпуски»." + hint + " " + "; ".join(orphan[:6]))
    if undated:
        c.gap("п. 6: у результатов нет даты — окно учёта (контроль ВКХ — 2 предшествующих года, п. 129) не "
              "проверено: " + "; ".join(dict.fromkeys(undated)))
    return {"by": by, "acc": acc, "ratio": ratio, "orphan_n": orphan_n}


def _manual_map(ctx, c, outlets: list[dict]) -> dict[str, dict]:
    """Ручные значения эколога («Значения для декларации (свой выбор эколога)») по выпускам: {номер
    выпуска: {ключ вещества: (наименование, значение)}}. Ключ values — номер
    выпуска или контрольный колодец, как у результатов анализов (_match_outlet);
    ключ, не нашедший выпуска, и одно вещество с разными значениями под двумя
    ключами одного выпуска — пробел: ручной ввод не пропадает молча (ревью ЗП-8
    WW № 2)."""
    out: dict[str, dict] = {o["number"]: {} for o in outlets}
    vals = _cfg(ctx).get("values")
    if not isinstance(vals, dict):
        return out

    placeholder = len(outlets) == 1 and outlets[0]["i"] is None and len(vals) == 1
    lost: list[str] = []
    seen: dict[tuple[str, str], tuple[str, object]] = {}
    for k, v in vals.items():
        if not isinstance(v, dict):
            lost.append(f"«{_s(k) or '—'}» — не перечень «вещество: значение» выпуска")
            continue
        o = outlets[0] if placeholder else _match_outlet(k, outlets)
        if o is None:
            lost.append(f"«{_s(k) or '—'}» — нет такого выпуска (номер или контрольный колодец)")
            continue
        for name, value in v.items():
            key = W.key_of(name) or "x:" + W.norm_name(name)
            prev = seen.get((o["number"], key))
            if prev is not None:
                if _s(prev[1]) != _s(value):
                    c.gap(f"п. 6: выпуск {o['number'] or '—'}: {_s(name)} — ручные значения заданы дважды "
                          f"(ключ «{prev[0]}»: {_s(prev[1])}; ключ «{_s(k)}»: {_s(value)}) — применено первое, "
                          "сверьте «Значения для декларации (свой выбор эколога)»")
                continue
            seen[(o["number"], key)] = (_s(k), value)
            out[o["number"]][key] = (name, value)
    if lost:
        c.gap("п. 6: ручные значения не применены: " + "; ".join(lost)
              + " — укажите номер выпуска или контрольный колодец в таблице "
                "«Значения для декларации (свой выбор эколога)»")
    return out


def _ph_pick(nums: list[Decimal]) -> tuple[Decimal | None, str]:
    lo, hi = W.PH_RANGE
    below = [x for x in nums if x < lo]
    above = [x for x in nums if x > hi]
    if below and above:
        return None, f"результаты по обе стороны нормы {lo}–{hi} ({_fmt(min(nums))}…{_fmt(max(nums))})"
    if above:
        return max(above), "наиболее удалённое от нормы 6–9 (выше)"
    if below:
        return min(below), "наиболее удалённое от нормы 6–9 (ниже)"
    mid = (Decimal(lo) + Decimal(hi)) / 2
    best = max(nums, key=lambda x: (abs(x - mid), x))
    return best, "наиболее удалённое от середины нормы 6–9"


def _units(slot: dict, pos, key: str = "") -> list[str]:
    """Единицы результатов вещества (slot['nums']) — как в протоколе, по одной
    на единицу: равнозначные записи (мг/дм3, мг/л, мг О2/дм³ — W.unit_norm, та
    же нормализация, что у W.unit_ok) — одна; pH и температура — одна, если
    единицу принимает W.unit_ok. Больше одной — числа без пересчёта не
    сравнить."""
    kind = pos.kind if pos is not None else ""
    seen: dict[str, str] = {}
    for n in slot["nums"]:
        unit = _s(n[1])
        if (kind == "mg" or W.oxygen_indicator(key)) and W.unit_ok("mg", unit, key=key):
            cls = "мг/дм3"
        else:
            cls = kind if kind in ("ph", "temp") and W.unit_ok(kind, unit) else W.unit_norm(unit)
        seen.setdefault(cls, unit or "единица не указана")
    if seen:
        seen.update(slot.get("units_rejected", {}))
    return list(seen.values())


def _mixed_gap(who: str, name: str, units: list[str]) -> str:
    return (f"п. 6: {who}: {name} — результаты в разных единицах ({', '.join(units)}): без пересчёта не "
            "сравнить — укажите значение (ввод декларации в окне, «Значения для декларации (свой выбор эколога)»)")


def _outlet_rows(ctx, c, o: dict, data: dict, who: str, manual: dict | None = None,
                 ratio_lab: list | None = None) -> tuple[list[dict], bool]:
    """Строки таблицы п. 6 выпуска: [{name, unit, value, source}] и признак
    «есть значения по умолчанию»; manual — ручные значения выпуска
    (_manual_map); ratio_lab — значения поз. 8 «Соотношение ХПК:БПК5» из
    протоколов [(значение, протокол, ХПК, БПК5)] (сверяются только внутри записи). Результаты вещества в разных единицах (мг/дм3 и мкг/дм3) —
    значение не выбирается (максимум чисел без единиц занизил бы его в 1000
    раз): пробел «результаты в разных единицах»; ручное значение при этом
    печатается, но интервал результатов не проверяется, единица — пометка."""
    system = o["system"] if o["system"] in W.SYSTEM_GENERAL + W.SYSTEM_STORM else ""
    poss = W.positions(system)
    manual = manual if manual is not None else {}
    rows: dict[str, dict] = {}
    defaulted = False
    for key, slot in data.items():
        pos = W.position(key, system) if not key.startswith("x:") else None
        name = pos.name if pos else slot["name"]
        nums = [n[0] for n in slot["nums"]]
        units = _units(slot, pos, key)
        if key in manual:
            raw_name, raw = manual[key]
            mk, mv = parse_value(raw)
            if mk != "num":
                c.gap(f"п. 6: {who}: {name} — ручное значение «{_s(raw)}» не число > 0 (п. 129: нули и интервалы "
                      "не указываются) — «Значения для декларации (свой выбор эколога)»")
                continue
            if len(units) > 1:

                unit = c.need(f"единица измерения {name} — {who}",
                              f"п. 6: {who}: {name} — результаты в разных единицах ({', '.join(units)}): без "
                              f"пересчёта не сравнить — ручное значение {_s(raw)} с интервалом результатов не "
                              "сверено (п. 129), единица не определена: приведите результаты к одной единице "
                              "(ввод декларации в окне, «Результаты анализов проб сточных вод абонента»)")
                rows[key] = {"name": name, "unit": unit, "value": _fmt(mv) or c.need(
                    f"значение {name} — {who}", f"п. 6: {who}: {name} — значение {_s(raw)} меньше 0,000001 — "
                                                 "не записать с точностью 6 знаков (п. 129)"),
                    "source": "значение эколога («Значения для декларации (свой выбор эколога)»; результаты в разных единицах)"}
                continue
            if nums:


                vkh_floor = bool(slot["vkh"]) and not (pos is not None and pos.kind == "ph")
                lower = min(slot["vkh"]) if vkh_floor else min(nums)
                upper = max(nums)
                if not (lower <= mv <= upper):
                    why = (f"ниже минимума контроля ВКХ {_fmt(lower)} (п. 130)" if vkh_floor and mv < lower
                           else f"вне интервала результатов {_fmt(min(nums))}–{_fmt(upper)} (п. 129)")
                    mark = c.need(f"значение {name} — {who}",
                                  f"п. 6: {who}: {name} — ручное значение {_s(raw)} {why} — исправьте "
                                  "«Значения для декларации (свой выбор эколога)»")
                    rows[key] = {"name": name, "unit": _unit(slot, pos), "value": mark, "source": ""}
                    continue
            v = _fmt(mv)
            rows[key] = {"name": name, "unit": _unit(slot, pos), "value": v or c.need(
                f"значение {name} — {who}", f"п. 6: {who}: {name} — значение {_s(raw)} меньше 0,000001 — "
                                             "не записать с точностью 6 знаков (п. 129)"),
                "source": "значение эколога («Значения для декларации (свой выбор эколога)»)"}
            continue
        if not nums:
            if slot["below"]:
                lods = [b[0] for b in slot["below"] if b[0] is not None]
                hint = (f" (обычно предел определения {_fmt(max(lods))})" if lods else "")
                c.gap(f"п. 6: {who}: {name} — результаты ниже предела определения ("
                      + "; ".join(list(dict.fromkeys(f"«{b[4]}», {b[2]}" for b in slot["below"]))[:3])
                      + f"): укажите число{hint} — решение эколога («Значения для декларации (свой выбор эколога)»); без значения ВКХ "
                        "вправе не принять декларацию (п. 130)")
            elif slot["zero"]:
                c.gap(f"п. 6: {who}: {name} — только нулевые значения ({'; '.join(slot['zero'][:3])}): нулевые "
                      "значения не указываются (п. 129) — укажите значение по результатам анализов "
                      "(«Значения для декларации (свой выбор эколога)»)")
            continue
        if key == W.RATIO_KEY:
            continue
        if len(units) > 1:
            mark = c.need(f"значение {name} — {who}", _mixed_gap(who, name, units))
            rows[key] = {"name": name, "unit": "", "value": mark, "source": ""}
            continue
        if pos is not None and pos.kind == "ph":
            pick, rule = _ph_pick(nums)
            if pick is None:
                mark = c.need(f"значение pH — {who}",
                              f"п. 6: {who}: pH — {rule}: выберите значение («Значения для декларации (свой выбор эколога)»)")
                rows[key] = {"name": name, "unit": _unit(slot, pos), "value": mark, "source": ""}
                continue
        else:
            pick, rule = max(nums), "максимум"
        src = next(n for n in slot["nums"] if n[0] == pick)
        v = _fmt(pick)
        defaulted = True
        rows[key] = {"name": name, "unit": src[1] or (pos.unit if pos else ""),
                     "value": v or c.need(f"значение {name} — {who}",
                                          f"п. 6: {who}: {name} — значение меньше 0,000001, не записать с "
                                          "точностью 6 знаков (п. 129) — укажите в «Значения для декларации (свой выбор эколога)»"),
                     "source": f"{src[2]}; " + (f"{rule} из {len(nums)} результатов" if len(nums) > 1
                                                 else "единственный результат")}


    for key, (raw_name, raw) in manual.items():
        if key in rows or key in data:
            continue
        pos = W.position(key, system) if not key.startswith("x:") else None
        name = pos.name if pos else _s(raw_name)
        mk, mv = parse_value(raw)
        v = _fmt(mv) if mk == "num" else ""
        if not v:
            c.gap(f"п. 6: {who}: {name} — ручное значение «{_s(raw)}» не число > 0 с точностью до 6 знаков "
                  "(п. 129) — «Значения для декларации (свой выбор эколога)»")
            continue
        unit = pos.unit if pos else c.need(
            f"единица измерения {name} — {who}",
            f"п. 6: {who}: «{name}» — ручное значение по веществу, которого нет ни в перечне приложения № 5 "
            "для системы водоотведения выпуска, ни в результатах анализов: сверьте наименование (при опечатке "
            "значение не сопоставлено с результатами, и в таблице оба), единица измерения — по протоколу "
            "(«Значения для декларации (свой выбор эколога)» / «Результаты анализов проб сточных вод абонента»)")
        rows[key] = {"name": name, "unit": unit, "value": v,
                     "source": "значение эколога («Значения для декларации (свой выбор эколога)»; результатов анализов в базе нет)"}

    ratio_pos = W.position(W.RATIO_KEY, system)
    cod, bod = (rows.get(k) for k in W.RATIO_PARTS)
    cv, bv = (_dec(r["value"].replace(",", ".")) if r and not r["value"].startswith("[") else None
              for r in (cod, bod))
    ratio_calc = cv / bv if ratio_pos is not None and cv is not None and bv else None
    if ratio_calc is not None and W.RATIO_KEY not in rows:
        rows[W.RATIO_KEY] = {"name": ratio_pos.name, "unit": ratio_pos.unit, "value": _fmt(ratio_calc),
                             "source": f"расчёт: ХПК {cod['value']} / БПК5 {bod['value']} (сноска 4 к "
                                       "приложению № 5)"}
    elif ratio_calc is not None:
        calc = _fmt(ratio_calc)
        if calc != rows[W.RATIO_KEY]["value"]:
            c.gap(f"п. 6: {who}: соотношение ХПК:БПК5 {rows[W.RATIO_KEY]['value']} (ввод) ≠ расчёт по "
                  f"заявленным ХПК и БПК5 {calc} — сверьте")
    if ratio_pos is not None:


        for raw, label, proto_cod, proto_bod in ratio_lab or ():
            vk, pv = parse_value(raw)
            if vk != "num" or proto_cod is None or not proto_bod:
                continue
            quotient = proto_cod / proto_bod
            if quotient.quantize(pv, rounding=ROUND_HALF_UP) != pv:
                c.gap(f"п. 6: {who}: соотношение ХПК:БПК5 по протоколу {raw} ({label}) "
                      f"≠ ХПК / БПК5 того же протокола {_fmt(quotient)} — сверьте значения протокола")

    order = [p.key for p in poss]
    keys = [k for k in order if k in rows] + [k for k in rows if k not in order]
    return [dict(rows[k], key=k) for k in keys], defaulted


def _unit(slot: dict, pos) -> str:
    for n in slot["nums"] + slot["below"]:
        if n[1]:
            return n[1]
    return pos.unit if pos else ""


def _completeness(ctx, c, o: dict, data: dict, rows: list[dict], who: str,
                  pending: set | None = None) -> None:
    """Пробел полноты п. 6 (п. 130); pending — вещества, по которым результат
    пришёл, но ждёт решения эколога (строки протоколов из приёма с
    сомнением): у них свой пробел, «нет результатов» не пишется."""
    system = o["system"] if o["system"] in W.SYSTEM_GENERAL + W.SYSTEM_STORM else ""
    have = {r["key"] for r in rows}
    tried = {k for k, s in data.items() if s["zero"] or s["below"]} | set(pending or ())
    miss = []
    for p in W.positions(system):
        if p.key in have or p.key in tried:
            continue
        if p.kind == "ratio":
            miss.append(f"{p.name} (расчётная — по ХПК и БПК5)")
        else:
            miss.append(p.name)
    section = "раздел II" if system in W.SYSTEM_STORM else "раздел I"
    if miss:
        c.gap(f"п. 6: {who}: нет результатов по: {', '.join(miss)} (приложение № 5 к {W.RULES_NO_DAT}, {section}; "
              "без них ВКХ вправе не принять декларацию — п. 130); строки в таблицу не добавлены")
    local = _cfg(ctx).get("local_norms")
    if not isinstance(local, list):
        c.gap("п. 6: вещества, для которых органом местного самоуправления установлены нормативы состава "
              "сточных вод (п. 129), программе неизвестны. Введите перечень через точку с запятой или "
              "отметьте «местные нормативы не установлены». Без этих сведений ВКХ вправе не принять "
              "декларацию (п. 130)")
    else:
        lmiss = [_s(n) for n in local if _s(n) and (W.key_of(n) or "x:" + W.norm_name(n)) not in have | set(
            pending or ())]
        if lmiss:
            c.gap(f"п. 6: {who}: нет результатов по веществам с нормативами состава сточных вод: "
                  f"{', '.join(lmiss)} (п. 129, п. 130)")







_FORM_FIELDS = ("name", "short_name", "director_name", "head_title", "phone", "email", "okved")


def _form_view(view: dict) -> dict:
    """view стража для строки «не напечатаны (прочерк)» — только поля формы."""
    out = dict(view)
    for k in ("hidden_kind", "hidden_label", "hidden_value"):
        out[k] = {f: v for f, v in (view.get(k) or {}).items() if f in _FORM_FIELDS}
    return out

def _model(ctx: ReportContext) -> dict:
    from ecodoc.development import nvos_application as NA
    c = NA._Collect()
    cfg = _cfg(ctx)
    extra = _extra(ctx)
    m: dict = {"gaps": c.gaps}
    view = NA._org_view(ctx)
    m["view"] = view
    notes: list[str] = []
    for p in view["problems"]:



        if not p.get("blocking") and p.get("field") not in _FORM_FIELDS:
            continue
        head = (f"{p.get('label', '')} {p.get('value', '')}".strip() if p.get("severity") != "пусто"
                else p.get("label", ""))
        line = f"абонент: {head} — {p.get('severity')}: {p.get('reason')}"
        if NA.is_reminder(p):
            notes.append(line)
        else:
            c.gap(line)
    c.gap(NA._hidden_gap(_form_view(view)))

    why_not = excluded(ctx)
    if why_not:
        c.gap(f"применимость: {why_not}")
    for k, v in _flags(cfg).items():
        if v is None and _s(cfg.get(k)):
            c.gap(f"применимость: признак «{_FLAG_LABELS[k]}» — «{_s(cfg.get(k))}» не распознан (да / нет) — "
                  "проверьте выбор в разделе «Отчётность → Вода»")
    year = decl_year(ctx)
    day = prep_date(ctx)
    raw_date = _s(cfg.get("date"))
    if raw_date and _as_date(cfg.get("date")) is None:
        c.gap(f"дата подготовки декларации «{raw_date}» не распознана (нужны день, месяц и год — "
              f"поле «Дата подготовки»): сроки проверены на {day.strftime('%d.%m.%Y')}")
    raw_year = _s(cfg.get("year"))
    if raw_year and _year_ok(cfg.get("year")) is None:
        m["year"] = c.need("год декларации",
                           f"год декларации «{raw_year}» не распознан — укажите год четырьмя цифрами в поле "
                           f"«Год, на который подаётся декларация». Срок подачи (п. 127) проверен для {year} г. "
                           "— следующего за годом подготовки")
    else:
        m["year"] = year
    kind = _s(cfg.get("kind")).upper()
    m["kind"] = KIND_CORRECTIVE if kind.startswith("КОРР") else KIND_PRIMARY
    last = date(year - 1, *W.DEADLINE)
    if day > last and m["kind"] == KIND_PRIMARY:
        c.gap(f"п. 127: декларация на {year} год подаётся до 1 ноября {year - 1} г.; дата подготовки "
              f"{day.strftime('%d.%m.%Y')} — подача позже — основание отказа (п. 130), кроме создания "
              "юридического лица / ИП или заключения договора водоотведения позже этой даты")
    sheets = _s(cfg.get("scheme_sheets"))
    m["sheets"] = sheets or "____"
    m["vk_org"] = _s(cfg.get("vk_org"))


    if view["name"] and view["short_name"] and view["short_name"] != view["name"]:
        m["p1"] = f"{view['name']} / {view['short_name']}"
    else:
        m["p1"] = view["name"] or view["short_name"] or c.need(
            "полное и сокращённое наименование абонента",
            "п. 1: наименование абонента — карточка организации / выписка ЕГРЮЛ")

    addr = _s(cfg.get("object_address"))
    if not addr:
        objs = [o for o in (ctx.objects or []) if _s(getattr(o, "address", ""))]
        if len(objs) == 1 and len(ctx.objects or []) == 1:
            addr = _s(objs[0].address)
    m["p2"] = addr or c.need("фактический адрес объекта",
                             "п. 2: фактический адрес объекта (поле «Фактический адрес объекта»; в базе нет или "
                             "объектов несколько)")


    contract = cfg.get("contract")
    text = "" if isinstance(contract, dict) else _s(contract)
    if not isinstance(contract, dict) and not text and isinstance(extra.get("water"), dict):
        text = _s(extra["water"].get("contract"))
    if text:
        m["p3"] = (text if re.match(r"договор", text, re.I) else
                   "договор " + text if re.match(r"(?:№|N\b)", text) else "договор N " + text)
    else:
        cd = contract if isinstance(contract, dict) else {}
        m["p3"] = ("договор N " + (_s(cd.get("number")) or c.need(
            "номер договора водоотведения", "п. 3: заполните поле «Договор водоотведения: номер»"))
            + " от " + (_s(cd.get("date")) or c.need(
                "дата договора водоотведения", "п. 3: заполните поле «Договор водоотведения: дата»")))

    signer = NA._signer(ctx, view)
    if signer["raw"] and not signer["genitive"]:
        fio = signer["raw"]
    elif signer["genitive"]:
        fio = c.need("ФИО руководителя полностью",
                     f"п. 4: ФИО руководителя в карточке — в родительном падеже («{signer['raw']}»): форма "
                     "требует ФИО полностью в именительном падеже — исправьте карточку организации")
    else:
        fio = c.need("ФИО руководителя полностью",
                     "п. 4: ФИО руководителя (полностью) — карточка организации / выписка ЕГРЮЛ")
    title = signer["title"] or c.need("должность руководителя",
                                      "п. 4: должность руководителя — выписка ЕГРЮЛ / карточка организации")
    m["p4_head"] = f"{fio}, {title}"
    proxy = cfg.get("proxy")
    if isinstance(proxy, dict):
        pr = ", ".join(x for x in (_s(proxy.get("name")), _s(proxy.get("position")),
                                   _s(proxy.get("basis"))) if x)
    else:
        pr = _s(proxy)
    m["proxy"] = pr
    contacts = [x for x in (view["phone"] and f"тел. {view['phone']}", _s(cfg.get("fax")) and
                            f"факс {_s(cfg.get('fax'))}", view["email"] and f"e-mail: {view['email']}") if x]
    m["p4_contacts"] = ", ".join(contacts) or c.need(
        "телефон, факс, e-mail абонента", "п. 4: контактный телефон, факс и адрес электронной почты абонента — "
                                          "карточка организации")

    m["p5_code"] = view["okved"] or c.need("код ОКВЭД", "п. 5: код ОКВЭД — карточка организации / выписка ЕГРЮЛ")
    activity = _s(cfg.get("activity"))
    if not activity:
        eg = NA._egrul(ctx)
        if _s(eg.get("okved_name")) and (not view["okved"] or _s(eg.get("okved")) == view["okved"]):
            activity = f"{_s(eg.get('okved'))} — {_s(eg.get('okved_name'))}"
    m["p5_kinds"] = activity or c.need("виды деятельности по ОКВЭД",
                                       "п. 5: виды деятельности по ОКВЭД — выписка ЕГРЮЛ "
                                       "(поле «Вид деятельности»)")


    outlets = _outlets(ctx, c)
    col = _collect(ctx, c, outlets)
    manual_by = _manual_map(ctx, c, outlets)
    blocks = []
    any_default = False
    m["accounting"] = {}
    for o in outlets:
        who = f"выпуск {o['number'] or '—'}"
        if o["number"]:
            head_no = o["number"]
            zone = o["zone"] or c.need(f"технологическая зона водоотведения — {who}",
                                       f"п. 6: {who}: технологическая зона водоотведения — договор "
                                       "водоотведения / ВКХ («Канализационные выпуски» → «Технологическая зона»)")
        else:
            head_no, zone = c.need("номер выпуска и технологическая зона водоотведения", OUTLETS_GAP), ""
        if not zone:
            zone = "технологическая зона водоотведения"
        head = f"Канализационный выпуск N {head_no} ({zone})" + (
            f", контрольный канализационный колодец {o['well']}" if o["well"] else "")
        if o["i"] is not None and o["system"] not in W.SYSTEM_GENERAL + W.SYSTEM_STORM:
            c.gap(f"п. 6: {who}: система водоотведения не указана или не распознана («{o['system'] or '—'}»): "
                  "перечень — по разделу I приложения № 5 (бытовая / общесплавная); для ливневой — раздел II "
                  "(«Канализационные выпуски» → «Система водоотведения»)")
        data = col["by"].get(o["number"], {})
        rows, defaulted = _outlet_rows(ctx, c, o, data, who, manual_by.get(o["number"], {}),
                                       col["ratio"].get(o["number"]))
        any_default = any_default or defaulted
        a = col["acc"][o["number"]]
        _completeness(ctx, c, o, data, rows, who, a["lab_doubt_keys"])
        rej = sum(n for _, n in a["rejected"]) + len(a["replaced"])
        m["accounting"][o["number"]] = {"in": a["in"], "ok": a["ok"], "rejected": rej, "doubt": a["doubt"]}
        doubt_kind = ("(ниже предела определения, нужно решение эколога)" if not a["lab_doubt_n"] else
                      f"(нужно решение эколога: ниже предела определения {a['doubt'] - a['lab_doubt_n']}, "
                      f"строки протоколов из приёма {a['lab_doubt_n']})")
        notes.append(f"п. 6: {who}: значений пришло {a['in']} — принято {a['ok']}, отклонено {rej}, сомнения "
                     f"{doubt_kind} {a['doubt']}")
        if a["replaced"]:
            by_name: dict[str, list[str]] = {}
            for name, label in a["replaced"]:
                by_name.setdefault(name, []).append(label)
            notes.append(f"п. 6: {who}: ручной ввод результатов анализов («Результаты анализов проб сточных вод абонента») главнее "
                         "протоколов из приёма документов — их строки по тем же веществам не учтены: "
                         + "; ".join(f"{n} — {', '.join(dict.fromkeys(ls))}" for n, ls in by_name.items()))
        if a["lab_doubt"]:
            groups: dict[tuple[str, str], list[str]] = {}
            for label, why, what in a["lab_doubt"]:
                groups.setdefault((label, why), []).append(what)
            parts = [f"{label}: {', '.join(ws[:5])}{' …' if len(ws) > 5 else ''} — {why}"
                     for (label, why), ws in groups.items()]
            c.gap(f"п. 6: {who}: строки протоколов КХА сточной воды из приёма документов с сомнением — в "
                  f"декларацию не взяты ({a['lab_doubt_n']} знач.): " + "; ".join(parts[:6])
                  + (" …" if len(parts) > 6 else ""))
        if a["rejected"]:
            c.gap(f"п. 6: {who}: не принято значений — {rej - len(a['replaced'])}: "
                  + "; ".join(t for t, _ in a["rejected"][:8]) + (" …" if len(a["rejected"]) > 8 else ""))
        if defaulted and not cfg.get("confirm_values"):
            c.gap(f"п. 6: {who}: значения выбраны по умолчанию программы — максимум результатов анализов (pH — "
                  f"наиболее удалённое от нормы 6–9 значение): протоколов абонента {len(a['protocols'])}, "
                  f"результатов контроля ВКХ {len(a['vkh'])}; по заявленным значениям ВКХ ежемесячно начисляет "
                  f"плату за негативное воздействие на работу централизованной системы водоотведения (пп. 119, "
                  f"123 {W.RULES_NO}) — подтвердите проверку значений по умолчанию или заполните "
                  "таблицу «Значения для декларации (свой выбор эколога)»")
        blocks.append({"head": head, "rows": rows})
    m["blocks"] = blocks
    if col["orphan_n"]:
        notes.append(f"п. 6: значений не отнесено к выпуску {col['orphan_n']} — выпуск не указан или не найден "
                     "среди выпусков декларации («Канализационные выпуски»)")


    los = cfg.get("los") if isinstance(cfg.get("los"), dict) else {}
    present = los.get("present")
    if isinstance(present, str):
        low = present.strip().lower()
        present = (True if low in ("да", "есть", "имеются", "имеется", "true", "1") else
                   False if low in ("нет", "отсутствуют", "отсутствует", "false", "0") else None)
    if present is True:
        m["los_present"] = "имеются"
        m["los_year"] = _s(los.get("year")) or c.need("год постройки ЛОС",
                                                      "примечание 4: год постройки локальных очистных "
                                                      "сооружений (поле «ЛОС: год постройки»)")
        m["los_comp"] = _s(los.get("composition")) or c.need("состав ЛОС",
                                                             "примечание 5: состав локальных очистных "
                                                             "сооружений (поле «ЛОС: состав»)")
    elif present is False:
        m["los_present"], m["los_year"], m["los_comp"] = "отсутствуют", "—", "—"
    else:
        m["los_present"] = c.need("наличие ЛОС (имеются / отсутствуют)",
                                  "примечание 3: укажите наличие ЛОС в поле «Локальные очистные сооружения»")
        m["los_year"] = m["los_comp"] = "—"
    vol = _dec(cfg.get("avg_m3_day_last_year"))
    m["avg_last_year"] = (f"{_fmt(vol)} м3/сут" if vol is not None and vol > 0 else c.need(
        "среднесуточный объём за истекший год, м3/сут",
        f"примечание 6: среднесуточный фактический объём сбрасываемых сточных вод за истекший календарный "
        f"год ({day.year - 1}), м³/сут — учёт водоотведения (поле «Среднесуточный объём сброса за истекший календарный год»)"))
    m["attachments"] = [APP_1] + ([APP_2] if pr else [])

    if isinstance(proxy, dict) and _s(proxy.get("name")):
        m["sign_fio"] = _s(proxy.get("name"))
    else:
        m["sign_fio"] = signer["short"] if signer["raw"] else ""
    m["sign_phone"] = view["phone"]
    checked = _as_date(W.CHECKED)
    notes.append("справочник декларации (сроки п. 127, порог п. 124, перечень приложения № 5 к "
                 f"{W.RULES_NO_DAT}) сверен с первоисточником "
                 f"{checked.strftime('%d.%m.%Y') if checked else W.CHECKED}")
    m["notes"] = notes
    m["any_default"] = any_default
    m["marks"] = c.marks
    return m


def gaps(ctx: ReportContext) -> list[str]:
    """Чего не хватает для декларации — с указанием, откуда поле берётся."""
    return list(_model(ctx)["gaps"])


def notes(ctx: ReportContext) -> list[str]:
    """Учёт результатов «пришло = принято + отклонено + сомнения» по выпускам и
    напоминания стража реквизитов, которые чистовик не блокируют."""
    return list(_model(ctx)["notes"])




def _para(doc, text: str = "", *, bold=False, italic=False, center=False, size=None, under=False):
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Pt
    p = doc.add_paragraph()
    if center:
        p.alignment = AL.CENTER
    r = p.add_run(text)
    r.bold, r.italic, r.underline = bold, italic, under
    if size:
        r.font.size = Pt(size)
    return p


def generate(ctx: ReportContext, out_path: str | Path, draft: bool | None = None) -> Path:
    """Декларация (.docx, А4). draft=None → extra['ww_declaration']['draft']
    (по умолчанию False): в черновике — пометки «[требуется: …]» и источник
    каждого значения (протокол, правило выбора); в чистовике их нет, перечень
    пропусков — gaps(ctx). Реквизиты, которые не пропускает страж org_guard, —
    файл ЧЕРНОВИК_<имя> со штампом первой строкой."""
    from docx.shared import Cm, Pt
    from docx.oxml import OxmlElement
    from ecodoc.core import docx_base
    draft = docx_base.draft_flag(ctx, "ww_declaration", draft)
    m = _model(ctx)
    doc = docx_base.new_document(margins=(2.5, 1.5, 2.0, 2.0))
    _para(doc, "Декларация принята для контроля «____» ______________ 20___ г.")
    _para(doc, m["vk_org"] or "_" * 75, under=bool(m["vk_org"]))
    _para(doc, "(наименование организации, осуществляющей водоотведение)", italic=True, center=True, size=9)
    _para(doc, "Зарегистрирована за N " + "_" * 50)
    _para(doc, "(ф.и.о., должность работника организации, осуществляющей водоотведение, подпись)",
          italic=True, center=True, size=9)
    _para(doc, "Вид документа (нужное отметить):")
    t = doc.add_table(rows=2, cols=2)
    t.style = "Table Grid"
    for i, k in enumerate((KIND_PRIMARY, KIND_CORRECTIVE)):
        t.cell(i, 0).text = k
        t.cell(i, 1).text = "V" if m["kind"] == k else ""
        t.cell(i, 0).width, t.cell(i, 1).width = Cm(6), Cm(1.2)
    _para(doc)
    _para(doc, "ДЕКЛАРАЦИЯ", bold=True, center=True, size=14)
    _para(doc, f"о составе и свойствах сточных вод на {m['year']} год", bold=True, center=True)
    _para(doc, f"(с приложениями на {m['sheets']} листах)", center=True)
    _para(doc, f"1. Полное и сокращенное наименование абонента: {m['p1']}")
    _para(doc, f"2. Фактический адрес объекта: {m['p2']}")
    _para(doc, "3. Реквизиты договора, на основании которого осуществляется водоотведение: " + m["p3"])
    _para(doc, f"4. Ф.И.О. (полностью) и должность руководителя абонента: {m['p4_head']}")
    _para(doc, "Ф.И.О. (полностью), должность, реквизиты доверенности лица, уполномоченного на подписание по "
               f"доверенности: {m['proxy'] or '—'}")
    _para(doc, f"Контактный телефон, факс и адрес электронной почты абонента: {m['p4_contacts']}")
    _para(doc, f"5. Код организации по Общероссийскому классификатору видов экономической деятельности: "
               f"{m['p5_code']}")
    _para(doc, f"Виды деятельности по Общероссийскому классификатору видов экономической деятельности: "
               f"{m['p5_kinds']}")
    heading = _para(doc, "6. Фактические концентрации загрязняющих веществ в сточных водах абонента "
                         "и фактические показатели свойств сточных вод абонента:")
    heading.paragraph_format.keep_with_next = True
    heading.paragraph_format.keep_together = True
    tab = doc.add_table(rows=1, cols=4)
    tab.style = "Table Grid"
    header = tab.rows[0]
    props = header._tr.get_or_add_trPr()
    props.append(OxmlElement("w:cantSplit"))
    props.append(OxmlElement("w:tblHeader"))
    for i, h in enumerate(TABLE_HEADER):
        cell = header.cells[i]
        cell.text = h
        cell.paragraphs[0].paragraph_format.keep_with_next = True
    for b in m["blocks"]:
        cells = tab.add_row().cells
        merged = cells[0].merge(cells[3])
        merged.text = b["head"]
        if b["rows"]:
            merged.paragraphs[0].paragraph_format.keep_with_next = True
        for n, r in enumerate(b["rows"], 1):
            cells = tab.add_row().cells
            value = r["value"] + (f" [источник: {r['source']}]" if draft and r.get("source") else "")
            for cell, v in zip(cells, (f"{n}.", r["name"], r["unit"], value)):
                cell.text = v
    for row in tab.rows:
        for i, cell in enumerate(row.cells):
            cell.width = Cm((1.2, 7.3, 2.5, 6.0)[i])
            for par in cell.paragraphs:
                for run in par.runs:
                    run.font.size = Pt(10)
    _para(doc)
    _para(doc, "Примечания:")
    _para(doc, NOTE_1)
    _para(doc, NOTE_2)
    _para(doc, f"3. Наличие локальных очистных сооружений: {m['los_present']}")
    _para(doc, f"4. Год постройки локальных очистных сооружений: {m['los_year']}")
    _para(doc, f"5. Состав локальных очистных сооружений: {m['los_comp']}")
    _para(doc, "6. Среднесуточный фактический объем сбрасываемых сточных вод за истекший календарный год: "
               f"{m['avg_last_year']}")
    _para(doc, "К декларации прилагаются:")
    for a in m["attachments"]:
        _para(doc, a + (";" if a != m["attachments"][-1] else "."))
    _para(doc, "Срок действия декларации (заполняется организацией, осуществляющей водоотведение, определяется "
               "по заявке абонента, не может быть менее одного года):")
    _para(doc, "Начало «____» ______________ 20___ г.     Окончание «____» ______________ 20___ г.")
    _para(doc)
    _para(doc, "Достоверность и полноту сведений, указанных в настоящей декларации, подтверждаю:")
    _para(doc, "Представитель абонента ______________________ Ф.И.О. " + (m["sign_fio"] or "_" * 25))
    _para(doc, "Контактный телефон представителя абонента " + (m["sign_phone"] or "_" * 25) + ".")
    _para(doc, "Подпись ______________________")
    _para(doc, "Дата ______________________ М.П.")
    docx_base.strip_marks(doc, draft)
    out = Path(out_path)
    blockers = list(m["view"].get("blockers") or [])
    if blockers and not draft and not out.name.startswith(docx_base.DRAFT_PREFIX):
        out = out.with_name(docx_base.DRAFT_PREFIX + out.name)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    if blockers and not draft:
        docx_base.stamp_draft(out, "реквизиты организации не подтверждены: " + "; ".join(blockers))
    return out
