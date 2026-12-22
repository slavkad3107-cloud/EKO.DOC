"""Загрузка справочников (ставки платы, коэффициенты) из data/*.json.

Справочники вынесены в JSON, чтобы эколог правил действующие ставки и
коэффициент индексации без правки кода.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

# В установленном wheel используем только собственный каталог пакета.
# В исходной папке и при editable-установке оставляем привычный data/.
_PACKAGE = Path(__file__).resolve().parents[1]
_BUNDLED = _PACKAGE / "_resources"
DATA_DIR = _BUNDLED if _BUNDLED.is_dir() else _PACKAGE.parent / "data"

# кэш по mtime: эколог правит ставки/коэффициенты в data/*.json на живом
# приложении — изменения подхватываются без перезапуска (lru_cache навсегда
# замораживал старые значения)
_CACHE: dict = {}


def _load(name: str) -> dict:
    path = DATA_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"Справочник не найден: {path}")
    mtime = path.stat().st_mtime
    hit = _CACHE.get(name)
    if hit and hit[0] == mtime:
        return hit[1]
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    _CACHE[name] = (mtime, data)
    return data


def rates_nvos() -> dict:
    """Ставки платы за НВОС (выбросы, сбросы, отходы) + коэффициент индексации."""
    return _load("rates_nvos.json")


def coefficients() -> dict:
    """Коэффициенты к ставкам (по нормативным корзинам, по классам отходов и т.п.)."""
    return _load("coefficients.json")


def substances() -> list[dict]:
    """Справочник веществ (код, наименование, среда, ПДК). Для автоподстановки."""
    try:
        return _load("substances.json").get("substances", [])
    except FileNotFoundError:
        return []


def common_wastes() -> list[dict]:
    """Частые отходы (ФККО, наименование, класс) — для автоподстановки."""
    try:
        return _load("substances.json").get("common_wastes", [])
    except FileNotFoundError:
        return []


_OKTMO_CACHE: dict = {"mtime": None, "entries": {}}


def oktmo_ref() -> dict:
    """Оффлайн-справочник ОКТМО по ключевым словам адреса (правится экологом).

    Перечитывается при изменении файла (по mtime) — без перезапуска приложения:
    эколог дописал строку в oktmo_ref.json → кнопка «Определить ОКТМО» сразу
    видит новую запись."""
    path = DATA_DIR / "oktmo_ref.json"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _OKTMO_CACHE["mtime"] != mtime:
        try:
            with path.open(encoding="utf-8") as f:
                _OKTMO_CACHE["entries"] = json.load(f).get("entries", {})
            _OKTMO_CACHE["mtime"] = mtime
        except (json.JSONDecodeError, OSError):
            return _OKTMO_CACHE["entries"]
    return _OKTMO_CACHE["entries"]


# ── официальный перечень веществ с кодами (из ставок платы) ───────────────
# Ставки платы утверждены распоряжением Правительства РФ и перечисляют
# 199 веществ атмосферного воздуха с кодами и полными наименованиями
# (включая синонимы в скобках). Это единственный в программе официальный
# источник пары «код ↔ вещество», по нему санитар ловит ошибки распознавания
# вроде «0325 Керосин» (0325 — мышьяк, керосин — 2732).
def official_air() -> dict[str, str]:
    """Код вещества атмосферного воздуха → официальное наименование."""
    try:
        by_year = rates_nvos().get("rates_by_year") or {}
    except FileNotFoundError:
        return {}
    if not by_year:
        return {}
    latest = by_year[max(by_year, key=lambda y: int(y))]
    # часть позиций в ставках идёт без кода (ключ «имя:…») — это не коды
    return {code: rec.get("name", "") for code, rec in (latest.get("air") or {}).items()
            if code.isdigit() and len(code) == 4}


def official_water_names() -> list[str]:
    """Официальные наименования веществ для сбросов (коды у них в ставках
    не ведутся — сверяем только по имени)."""
    try:
        by_year = rates_nvos().get("rates_by_year") or {}
    except FileNotFoundError:
        return []
    if not by_year:
        return []
    latest = by_year[max(by_year, key=lambda y: int(y))]
    return [rec.get("name", "") for rec in (latest.get("water") or {}).values()]


# ── санитарные правила: реквизиты и срок действия ─────────────────────────
# Одно место для реквизитов СанПиН, на которые ссылаются документы (НДВ,
# инвентаризация, ПЭК, ДВОС, заявка НВОС, ООС). Оба акта действуют только
# до 01.03.2027 (п. 3 постановлений ГГСВ РФ от 28.01.2021 № 2 и № 3). На
# 26.11.2026 замены нет: есть лишь проекты СанПиН 1.2.___-26 и 2.1.___-26 с
# вводом с 01.03.2027 (https://www.garant.ru/products/ipo/prime/doc/56961926/;
# дата ввода в проекте уже сдвигалась — в редакции 06.03.2026 было 01.09.2026),
# на publication.pravo.gov.ru акта нет. Когда новый СанПиН будет официально
# опубликован — номер и дата из publication.pravo.gov.ru, выбор акта по дате
# документа, сверка табл. 1.1 (ПДК) и 1.3–1.6 (суммация).
SANPIN_HYGIENE: dict = {
    "short": "СанПиН 1.2.3685-21",
    "full": "СанПиН 1.2.3685-21 «Гигиенические нормативы и требования к обеспечению "
            "безопасности и (или) безвредности для человека факторов среды обитания»",
    "approved": "постановление Главного государственного санитарного врача РФ "
                "от 28.01.2021 № 2",
    "valid_until": date(2027, 3, 1),
    "basis": "п. 3 постановления Главного государственного санитарного врача РФ "
             "от 28.01.2021 № 2",
    "source": "https://base.garant.ru/400274954/ (ред. от 24.12.2025; сверено 26.11.2026)",
    "replacement": "СанПиН 1.2.___-26, проект Роспотребнадзора от 31.07.2026",
}
SANPIN_TERRITORY: dict = {
    "short": "СанПиН 2.1.3684-21",
    "full": "СанПиН 2.1.3684-21 «Санитарно-эпидемиологические требования к содержанию "
            "территорий городских и сельских поселений, к водным объектам, питьевой воде "
            "и питьевому водоснабжению, атмосферному воздуху, почвам, жилым помещениям, "
            "эксплуатации производственных, общественных помещений, организации и "
            "проведению санитарно-противоэпидемических (профилактических) мероприятий»",
    "approved": "постановление Главного государственного санитарного врача РФ "
                "от 28.01.2021 № 3",
    "valid_until": date(2027, 3, 1),
    "basis": "п. 3 постановления Главного государственного санитарного врача РФ "
             "от 28.01.2021 № 3",
    "source": "https://base.garant.ru/400289764/ (изменения по 10.09.2026; сверено 26.11.2026)",
    "replacement": "СанПиН 2.1.___-26",
}
SANPIN_ACTS: tuple = (SANPIN_HYGIENE, SANPIN_TERRITORY)


def today() -> date:
    """Сегодняшняя дата — запасной вариант, когда дата документа неизвестна.
    Отдельной функцией, чтобы тесты закрепляли дату подменой (иначе с
    01.03.2027 проверки «пробелов нет» начнут падать сами по себе)."""
    return date.today()


def as_date(value) -> date | None:
    """Дата документа из любого вида: date/datetime, «дд.мм.гггг», «гггг-мм-дд»,
    отчётный год (2026 или «2026» — 31.12 этого года); не разобрано — None."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, int):
        return date(value, 12, 31) if 1900 < value < 2200 else None
    s = str(value).strip()
    m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?:\s*г\.?)?", s)
    try:
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?", s)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    m = re.fullmatch(r"(\d{4})(?:\s*г(?:\.|од)?)?", s)
    if m and 1900 < int(m.group(1)) < 2200:
        return date(int(m.group(1)), 12, 31)
    return None


# Поле окна (карточка площадки), в которое эколог записывает дату сверки
# действующих гигиенических нормативов; сохраняется в extra.hygiene_norms_checked
# (приём даты — hygiene_checked_value). Текст пробела называет это поле, а не
# служебный ключ.
HYGIENE_CHECKED_LABEL = "Гигиенические нормативы сверены (дата)"
_FULL_DATE_RX = re.compile(r"\d{1,2}[./-]\d{1,2}[./-]\d{4}(?:\s*г\.?)?|\d{4}-\d{2}-\d{2}(?:[T ].*)?")


def hygiene_checked_value(text) -> str | None:
    """Дата сверки гигиенических нормативов для сохранения из поля окна
    HYGIENE_CHECKED_LABEL (в extra.hygiene_norms_checked): «ДД.ММ.ГГГГ» или
    None, если это не календарная дата — пусто, «завтра», один год без дня и
    месяца, несуществующее число, дата позже сегодняшней (refdata.today():
    сверка — уже сделанное действие). Пустое значение (очистка поля) —
    тоже None: решение, стирать ли прежнюю дату, за вызывающим."""
    if isinstance(text, bool) or text in (None, ""):
        return None
    if isinstance(text, (date, datetime)):
        when = as_date(text)
    else:
        s = str(text).strip()
        when = as_date(s) if _FULL_DATE_RX.fullmatch(s) else None
    if when is None or when > today():
        return None
    return when.strftime("%d.%m.%Y")


def hygiene_norms_gap(on=None, checked=None) -> str:
    """Пробел для gaps()/черновика (в чистовик не печатать): срок действия
    СанПиН 1.2.3685-21 и СанПиН 2.1.3684-21 истёк к дате документа.

    on — дата документа (date, «дд.мм.гггг», отчётный год; None или не
    разобрано — сегодня, refdata.today()). До 01.03.2027 — '' , с 01.03.2027 —
    напоминание сверить ссылки и нормативы. checked — дата, когда эколог
    сверил действующие нормативы (поле окна HYGIENE_CHECKED_LABEL,
    extra.hygiene_norms_checked): сверка не раньше даты окончания срока
    снимает напоминание. Срок ещё не наступил на сегодня (refdata.today()),
    но наступает не позже даты документа или начала периода — «истекает …
    — раньше даты документа / начала периода (…)»; «истёк» — только когда
    сегодня не раньше даты окончания срока."""
    when = as_date(on) or today()
    expired = [a for a in SANPIN_ACTS if when >= a["valid_until"]]
    if not expired:
        return ""
    done = as_date(checked)
    if done and all(done >= a["valid_until"] for a in expired):
        return ""
    end = min(a["valid_until"] for a in expired)
    until = end.strftime("%d.%m.%Y")
    names = " и ".join(a["short"] for a in expired)
    bases = "; ".join(a["basis"] for a in expired)
    projects = "; ".join(a["replacement"] for a in expired)
    if today() >= end:
        lapse = f"истёк {until} ({bases})"
    else:
        lapse = (f"истекает {until} ({bases}) — раньше даты документа / начала периода "
                 f"({when.strftime('%d.%m.%Y')})")
    return (f"срок действия {names} {lapse}; замена на 26.11.2026 "
            f"была только в проектах ({projects}), дата ввода не окончательна до "
            f"официального опубликования — проверьте, какие нормативы действуют на "
            f"дату документа ({when.strftime('%d.%m.%Y')}), и сверьте ссылки, ПДК, "
            f"классы опасности и группы суммации; после сверки укажите её дату "
            f"в поле «{HYGIENE_CHECKED_LABEL}» (карточка площадки)")


def _period_start(value) -> date | None:
    """Начало периода нормирования: год (2027, «2027») — 01.01 этого года
    (не 31.12, как у отчётного года в as_date); полная дата — она сама."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return date(value, 1, 1) if 1900 < value < 2200 else None
    m = re.fullmatch(r"(\d{4})(?:\s*г(?:\.|од)?)?", str(value or "").strip())
    if m and 1900 < int(m.group(1)) < 2200:
        return date(int(m.group(1)), 1, 1)
    return as_date(value)


def hygiene_norms_gap_for(ctx, on=None, project=False, start=None) -> str:
    """То же для генератора: дата документа on (если генератор её знает),
    иначе:
      * project=False (отчёты за год) — отчётный год ctx.period.year
        (нормативы, действовавшие в отчётном году), без года — сегодня;
      * project=True (проектные документы на будущее: НДВ, инвентаризация,
        ДВОС, программа ПЭК без даты) — отчётный год НЕ берётся: дата выпуска
        = сегодня (refdata.today()), а если вызывающий передал начало периода
        нормирования start (год или дата) и оно позже — оно.
    Дата сверки — ctx.extra['hygiene_norms_checked'] (поле окна
    HYGIENE_CHECKED_LABEL)."""
    extra = getattr(ctx, "extra", None)
    extra = extra if isinstance(extra, dict) else {}
    when = on if as_date(on) else None
    if when is None and project:
        begin = _period_start(start) if start not in (None, "") else None
        when = max(today(), begin) if begin else today()
    if when is None:
        year = getattr(getattr(ctx, "period", None), "year", 0) or 0
        when = int(year) if str(year).isdigit() and int(year) else None
    return hygiene_norms_gap(when, extra.get("hygiene_norms_checked"))


# ── общий справочник ПДК / классов опасности веществ воздуха ──────────────
# Один источник для всех документов (инвентаризация № 871, НДВ, ПЭК, НМУ):
# план обучения программы (раздел 1.13) требует, чтобы классы и ПДК во
# всех документах объекта совпадали. Значения — СанПиН 1.2.3685-21, табл. 1.1
# (ПДК атмосферного воздуха; ред. от 24.12.2025, https://base.garant.ru/400274954/,
# сверено 26.11.2026) для ходовых веществ стройплощадок и котельных; коды —
# «Перечень и коды веществ, загрязняющих атмосферный воздух», 9-е изд.,
# НИИ Атмосфера, 2012. ПДК м.р./с.с. — из data/substances.json (его читают и
# напрямую: oos, sanitize, запасная ветка pek_program — поэтому пустая с.с.
# задаётся там нулём, а не здесь), в этом модуле — только то, чего там нет
# (с.г., ОБУВ, класс). Эколог обязан сверить с действующей редакцией СанПиН —
# поэтому неизвестный код даёт пустую строку, а не выдуманное значение.
AIR_HAZARD_CLASS: dict[str, str] = {
    "0123": "3", "0143": "2", "0184": "1", "0203": "1", "0301": "3", "0304": "3",
    "0328": "3", "0330": "3", "0333": "2", "0337": "4", "0342": "2", "0344": "2",
    "0602": "2", "0616": "3", "0621": "3", "0703": "1", "1042": "3", "1061": "4",
    "1210": "4", "1325": "2", "2704": "4", "2732": "—", "2754": "4", "2902": "3",
    "2907": "3", "2908": "3", "2909": "3",
}
# ПДК среднегодовая, мг/м³ (табл. 1.1, графа «среднегодовая»). 0123 (0,04),
# 0330 (0,05), 2908 (0,1) раньше лежали здесь ошибочно — это среднесуточные
# значения (СР-ИНВ № 24), они перенесены в AIR_PDK_SS; у пыли 2909 (SiO2
# менее 20 %) среднегодовой ПДК в табл. 1.1 нет — прежнее «0,1» удалено.
AIR_PDK_SG: dict[str, str] = {
    "0301": "0,04", "0304": "0,06", "0337": "3", "0328": "0,025",
    "0333": "0,002", "0342": "0,005", "0143": "0,00005",
    "2902": "0,075", "0703": "0,000001",
    "0184": "0,00015", "0203": "0,000008", "0602": "0,005", "0616": "0,1",
    "0621": "0,4", "1325": "0,003",
}
# ПДК среднесуточная, мг/м³ — дополняет substances.json
AIR_PDK_SS: dict[str, str] = {"0123": "0,04", "0330": "0,05", "2908": "0,1", "2907": "0,05"}
# ПДК максимальная разовая — дополняет substances.json
AIR_PDK_MR: dict[str, str] = {"2907": "0,15"}
# ОБУВ (у вещества с ОБУВ ПДК нет: керосин — ОБУВ 1,2; алканы C12–C19 (2754)
# по СанПиН 1.2.3685-21 имеют ПДК м.р. 1, класс 4 — эталон, табл. 1)
AIR_OBUV: dict[str, str] = {"2732": "1,2"}
# Твёрдые вещества (агрегатное состояние) — для итогов «в т. ч. твёрдых» в
# табл. 1 / 4.4.1 инвентаризации, табл. № 1 ПЭК и аннотации НДВ. Коды по
# перечню № 2909-р / справочнику «Эколога»: взвешенные, пыли, металлы и их
# соединения, сажа, бенз/а/пирен.
AIR_SOLID: frozenset = frozenset({
    "0101", "0104", "0108", "0110", "0118", "0123", "0128", "0140", "0142",
    "0143", "0146", "0158", "0164", "0168", "0183", "0184", "0203", "0207",
    "0214", "0228", "0260", "0322", "0328", "0344", "0703", "1301", "1555",
    "2902", "2904", "2907", "2908", "2909", "2930", "2936", "2950", "3123",
    "3714", "3721"})


# ── группы суммации вредного действия веществ воздуха ─────────────────────
# Общий справочник для НДВ, инвентаризации, ПЭК и ООС: код группы → (коды
# веществ, Ккд, наименование, основание). Источники:
#  * состав групп и Ккд — СанПиН 1.2.3685-21, разд. I: табл. 1.3 «Вещества,
#    обладающие эффектом суммации» (51 группа), табл. 1.4 «…неполной
#    суммации» (5 групп), п. 3 и 4 примечаний после табл. 1.2 (азота
#    диоксид + серы диоксид — сумма не более 1,6; серы диоксид + фтористый
#    водород — не более 1,8)
#    (ред. от 24.12.2025, https://base.garant.ru/400274954/, сверено 26.11.2026).
#    Кодов групп в СанПиН нет;
#  * коды групп и веществ — «Перечень и коды веществ, загрязняющих
#    атмосферный воздух», 9-е изд., НИИ Атмосфера, СПб, 2012 (Введение,
#    табл. № 3: 6001–6053 по порядку п. 1–51 табл. 1.3 без исключённых 6009 и
#    6039; 6201–6205 — табл. 1.4), https://files.stroyinf.ru/Data2/1/4293793/4293793587.pdf.
#    Это отраслевой справочник, не НПА.
# Состав 6003, 6004, 6005, 6035, 6043, 6204 подтверждён выгрузкой УПРЗА в
# эталоне пользователя (Формы: проект НДВ ООО «ПРОТЕЛЮКС», стр. 46), 6053,
# 6204, 6205 — выгрузкой УПРЗА в эталоне «Книга 2. НДВ паркинг»; остальные
# группы держатся только на Перечне. Здесь только группы, у которых каждое
# название из СанПиН однозначно сводится к коду вещества Перечня; остальные
# (6046 — «пыль цементного производства» входит и в 2908, и в 2909; 6034,
# 6040, 6008, 6011 … 6052, 6201–6203, 6301) — ручной ввод эколога.
# Правило подстановки (генераторы): группа — только если ВСЕ её вещества есть
# в перечне объекта; заданный экологом список групп главнее.
_SUM_CODE_BASIS = ("код — Перечень и коды веществ, загрязняющих атмосферный "
                   "воздух, 9-е изд., НИИ Атмосфера, 2012")
_SUM_UPRZA = "; подтверждено выгрузками УПРЗА в эталонах пользователя"


def _sum_basis(table: str, item: int, uprza: bool = False, kkd_note: int = 0) -> str:
    kkd = f" (Ккд — п. {kkd_note} примечаний после табл. 1.2)" if kkd_note else ""
    return (f"{SANPIN_HYGIENE['short']}, табл. {table} п. {item}{kkd}; {_SUM_CODE_BASIS}"
            + (_SUM_UPRZA if uprza else ""))


AIR_SUMMATION_GROUPS: dict[str, tuple[tuple[str, ...], str, str, str]] = {
    "6003": (("0303", "0333"), "1", "Аммиак, сероводород", _sum_basis("1.3", 3, True)),
    "6004": (("0303", "0333", "1325"), "1", "Аммиак, сероводород, формальдегид",
             _sum_basis("1.3", 4, True)),
    "6005": (("0303", "1325"), "1", "Аммиак, формальдегид", _sum_basis("1.3", 5, True)),
    "6006": (("0301", "0304", "2904", "0330"), "1",
             "Азота диоксид и оксид, мазутная зола, серы диоксид", _sum_basis("1.3", 6)),
    "6007": (("0301", "0403", "0337", "1325"), "1",
             "Азота диоксид, гексан, углерода оксид, формальдегид", _sum_basis("1.3", 7)),
    "6010": (("0301", "0330", "0337", "1071"), "1",
             "Азота диоксид, серы диоксид, углерода оксид, фенол", _sum_basis("1.3", 9)),
    "6013": (("1401", "1071"), "1", "Ацетон, фенол", _sum_basis("1.3", 12)),
    "6016": (("1317", "1213"), "1", "Ацетальдегид, винилацетат", _sum_basis("1.3", 15)),
    "6032": (("0326", "0301", "1325"), "1", "Озон, двуокись азота и формальдегид",
             _sum_basis("1.3", 31)),
    "6035": (("0333", "1325"), "1", "Сероводород, формальдегид", _sum_basis("1.3", 34, True)),
    "6038": (("0330", "1071"), "1", "Серы диоксид, фенол", _sum_basis("1.3", 37)),
    "6041": (("0330", "0322"), "1", "Серы диоксид, кислота серная", _sum_basis("1.3", 39)),
    "6043": (("0330", "0333"), "1", "Серы диоксид, сероводород", _sum_basis("1.3", 41, True)),
    # правило «все вещества группы» не ловит две кислоты из трёх — такой случай
    # видит только сверка с выгрузкой УПРЗА
    "6045": (("0322", "0316", "0302"), "1",
             "Сильные минеральные кислоты (серная, соляная и азотная)", _sum_basis("1.3", 43)),
    "6047": (("1555", "1507"), "1", "Уксусная кислота и уксусный ангидрид", _sum_basis("1.3", 45)),
    "6050": (("0408", "0602"), "1", "Циклогексан и бензол", _sum_basis("1.3", 48)),
    "6053": (("0342", "0344"), "1", "Фтористый водород, плохо растворимые соли фтора",
             _sum_basis("1.3", 51, True)),
    "6204": (("0301", "0330"), "1,6", "Азота диоксид, серы диоксид",
             _sum_basis("1.4", 4, True, kkd_note=3)),
    "6205": (("0330", "0342"), "1,8", "Серы диоксид, фтористый водород",
             _sum_basis("1.4", 5, True, kkd_note=4)),
}


# ── единые ключи эффективности ГОУ ────────────────────────────────────────
# Ревизия 28.10.2026, волна 2, В8: текст 1.2.3 инвентаризации читал только
# eff_actual/kpd, отчёт ПЭК (reports/pek/report.py) — eff_project/eff_fact,
# НДВ (ndv_project.gou_line) — eff_design/kpd_design, eff_actual/kpd_actual/kpd;
# ГОУ, заведённая под одним набором ключей, в другом документе теряла
# эффективность («эффективность очистки  %.»). Одна функция на всех: значение
# под любым из ключей читается везде; нет ни под одним — пусто, а не «0».
GOU_EFF_KEYS: dict[str, tuple[str, ...]] = {
    "design": ("eff_design", "kpd_design", "eff_project", "kpd_project",
               "efficiency_design", "efficiency_project"),
    "actual": ("eff_actual", "kpd_actual", "kpd", "eff_fact", "kpd_fact",
               "efficiency_actual", "efficiency_fact", "efficiency", "eff"),
}


def _eff_text(value) -> str:
    """«83 %» / «83%» / 83 / «83,5» → «83» / «83,5»; пусто и нечисловое — «»."""
    if value in (None, ""):
        return ""
    s = str(value).strip().rstrip("%").strip()
    if not s:
        return ""
    try:
        Decimal(s.replace(",", ".").replace(" ", ""))
    except (InvalidOperation, ValueError):
        return ""
    return s


def gou_efficiency(g) -> dict:
    """Эффективность ГОУ из записи любого генератора (словарь ГОУ у источника
    или в extra.air_inventory.gou): {'design': '85', 'actual': '83', 'known':
    True}. Значения — текст без знака «%», как записаны (для расчёта —
    Decimal(x.replace(',', '.'))); пусто = не задано. known — есть хотя бы
    одно значение."""
    g = g if isinstance(g, dict) else {}
    out = {}
    for what, keys in GOU_EFF_KEYS.items():
        val = ""
        for k in keys:
            val = _eff_text(g.get(k))
            if val:
                break
        out[what] = val
    out["known"] = bool(out["design"] or out["actual"])
    return out


def gou_efficiency_value(g, prefer: str = "actual") -> Decimal | None:
    """Эффективность числом (доля 0–1 не делается — проценты как записаны):
    фактическая, при её отсутствии проектная (prefer='design' — наоборот);
    None — не задана."""
    eff = gou_efficiency(g)
    order = ("actual", "design") if prefer == "actual" else ("design", "actual")
    for what in order:
        if eff[what]:
            try:
                return Decimal(eff[what].replace(",", ".").replace(" ", ""))
            except (InvalidOperation, ValueError):
                continue
    return None


def _ru_num(value) -> str:
    """Число справочника → текст с запятой («0.04» → «0,04»); пусто — «».
    Без экспоненты: 1e-06 (0703 бенз/а/пирен) → «0,000001», а не «1e-06»
    (ревью зоны A № 2) — через Decimal с фиксированной записью."""
    if value in (None, "", 0, 0.0, "0"):
        return ""
    try:
        d = Decimal(str(value).replace(",", ".").replace(" ", ""))
    except (InvalidOperation, ValueError):
        s = str(value).replace(".", ",")
        if "," in s:
            s = s.rstrip("0").rstrip(",")
        return s
    if d == 0:
        return ""
    s = format(d.normalize(), "f")        # 1E-6 → 0.000001, 3.0 → 3, 1E+2 → 100
    return s.replace(".", ",")


def _air_code(code) -> str:
    code = str(code or "").strip()
    if code.isdigit() and len(code) < 4:
        code = code.zfill(4)
    return code


def _air_ref(code: str) -> dict:
    """Запись data/substances.json по коду вещества воздуха; {} — нет."""
    for r in substances():
        if str(r.get("code")) == code and r.get("medium", "air") == "air":
            return r
    return {}


def air_known(code) -> bool:
    """Вещество есть в справочнике программы: data/substances.json (воздух)
    или ручные таблицы ПДК/классов/агрегатного состояния этого модуля.
    Официальный перечень ставок (official_air) даёт только наименование —
    веществом справочника не считается (ПДК/класса/состояния там нет)."""
    code = _air_code(code)
    if not code:
        return False
    return bool(_air_ref(code)) or code in AIR_HAZARD_CLASS or code in AIR_SOLID \
        or code in AIR_PDK_SG or code in AIR_PDK_SS or code in AIR_PDK_MR or code in AIR_OBUV


def air_state(code) -> str:
    """Агрегатное состояние вещества по справочнику: «solid» (AIR_SOLID),
    «gas» (жидкое/газообразное — вещество справочника вне AIR_SOLID), «» —
    вещества в справочнике нет, состояние неизвестно (ревизия 28.10.2026,
    волна 2, В9: раньше неизвестный код молча считался газом; теперь
    документ кладёт его в группу «жидкие и газообразные» только для
    раскладки таблицы, а gaps() просит дополнить справочник)."""
    code = _air_code(code)
    if code in AIR_SOLID:
        return "solid"
    return "gas" if air_known(code) else ""


def air_substance(code) -> dict:
    """Справка по веществу воздуха: {code, name, pdk_mr, pdk_ss, pdk_sg, obuv,
    hazard, solid}. Значения — строки с запятой («0,04»), пусто = в
    справочнике нет (документ ставит «—», gaps() просит сверить).
    Наименование: data/substances.json, иначе официальный перечень ставок
    (official_air — 199 веществ с кодами). Агрегатное состояние отдельно —
    air_state(code) («» = неизвестно; solid здесь False, как и у газов)."""
    code = _air_code(code)
    ref = _air_ref(code)
    obuv = AIR_OBUV.get(code, "")
    name = str(ref.get("name") or "")
    if not name and code:
        try:
            name = str(official_air().get(code) or "")
        except Exception:
            name = ""
    return {
        "code": code,
        "name": name,
        # у вещества с ОБУВ ПДК не бывает (substances.json хранит ОБУВ керосина
        # в графе pdk_mr — в документах это графа «ОБУВ»)
        "pdk_mr": "" if obuv else (AIR_PDK_MR.get(code) or _ru_num(ref.get("pdk_mr"))),
        # нет с.с. в СанПиН (0304, 0616, 0621 …) — в substances.json pdk_ss 0
        "pdk_ss": "" if obuv else (AIR_PDK_SS.get(code) or _ru_num(ref.get("pdk_ss"))),
        "pdk_sg": AIR_PDK_SG.get(code, ""),
        "obuv": obuv,
        "hazard": AIR_HAZARD_CLASS.get(code, ""),
        "solid": code in AIR_SOLID,
    }


# ── профиль разработчика документов ───────────────────────────────────────
# Разработчик (исполнитель по договору) — всегда одна и та же организация
# пользователя: её реквизиты — профиль программы, а не ввод на каждом объекте
# (СР-ИНВ № 11; В-006 п. 23: ООО «Альянс Консалтинг», редактируемый).
# Источник умолчания — ЕГРЮЛ (egrul.nalog.ru, поиск по ИНН 7811751716 без
# капчи; второй официальный источник адреса и ОКВЭД — bo.nalog.gov.ru):
# наименования, ОГРН 1207800130504 (рег. 09.10.2020), ИНН/КПП, юридический
# адрес (индекс по ЕГРЮЛ 193313), основной ОКВЭД 71.12, генеральный директор
# Маляева Яна Викторовна (запись от 13.02.2025). Снимок стареет — сверять по
# ИНН при каждом выпуске (DEVELOPER_SOURCE — дата сведений). В прежнем эталоне
# «Сведения о разработчике» были ошибки: 14-значный ОГРН, юридический адрес
# другой организации, ОКВЭД «41.2» (у организации его нет), «Малявина» — ошибка
# распознавания. ОКПО в ЕГРЮЛ нет: 45969359 — эталон и агрегаторы (list-org,
# checko; контрольный разряд сходится), с Росстатом не сверено. Почтовый адрес
# (индекс 193231) — с бланка и сайта организации; в ЕГРЮЛ почтового адреса нет,
# по индексу ЕГРЮЛ не исправляется. Дополнительные ОКВЭД по ЕГРЮЛ (справочно, в
# документы не печатаются): 46.46, 71.12.5, 71.12.6, 71.12.13, 71.12.53,
# 71.12.55, 82.99.
DEFAULT_DEVELOPER: dict = {
    "name": "Общество с ограниченной ответственностью «Альянс Консалтинг»",
    "short_name": "ООО «Альянс Консалтинг»",
    "inn": "7811751716", "kpp": "781101001", "ogrn": "1207800130504", "okpo": "45969359",
    "okved": "71.12",
    "address": "193313, г. Санкт-Петербург, пр-кт Большевиков, д. 7, корп. 3, лит. А, "
               "помещ. 48-Н, офис 4",
    "postal": "193231, г. Санкт-Петербург, пр-кт Большевиков, д. 7, корп. 3, лит. А, пом. 48-Н, оф. 4",
    "director_position": "Генеральный директор", "director": "Маляева Я.В.",
    "executors": [],
}
# Источник умолчания — для черновиков и отчётов проверки, в чистовик не печатать.
DEVELOPER_SOURCE = ("ЕГРЮЛ (egrul.nalog.ru), ОГРН 1207800130504, сведения по состоянию на "
                    "26.11.2026; ОКПО 45969359 — вторичные источники (list-org, checko), "
                    "с Росстатом не сверено; почтовый адрес — бланк и сайт организации")
# Ключи профиля, которые программа понимает: реквизиты умолчания + полное ФИО
# руководителя, дополнительные ОКВЭД, контакты и строка реквизитов (её читает
# инвентаризация). Ключ вне списка (опечатка «OGRN», «legal_address») молча
# не работал — теперь о нём говорит developer_profile_warnings().
DEVELOPER_KEYS: frozenset = frozenset(DEFAULT_DEVELOPER) | frozenset(
    {"director_full", "okved_extra", "phone", "email", "requisites"})
# частые ошибочные имена ключей → правильный ключ (только подсказка)
_DEVELOPER_KEY_HINTS: dict[str, str] = {
    "legal_address": "address", "jur_address": "address", "ur_address": "address",
    "registered_address": "address", "postal_address": "postal",
    "post_address": "postal", "mail_address": "postal", "full_name": "name",
    "position": "director_position", "head": "director", "director_name": "director",
    "okved2": "okved", "short": "short_name",
}

# организационно-правовая форма полностью → сокращённо (для сравнения имён).
# Замена — целыми словами и от длинной формы к короткой: «непубличное
# акционерное общество» не должно превращаться в «не» + «пао».
_OPF = (("непубличное акционерное общество", "ао"),
        ("публичное акционерное общество", "пао"),
        ("закрытое акционерное общество", "зао"),
        ("открытое акционерное общество", "оао"),
        ("акционерное общество", "ао"),
        ("общество с ограниченной ответственностью", "ооо"),
        ("индивидуальный предприниматель", "ип"),
        ("федеральное государственное унитарное предприятие", "фгуп"),
        ("государственное унитарное предприятие", "гуп"),
        ("муниципальное унитарное предприятие", "муп"))
_OPF_SHORT = frozenset(s for _, s in _OPF)
_OPF_FULL = dict(_OPF)
_OPF_RX = re.compile(r"(?<![\w-])("
                     + "|".join(re.escape(f) for f in sorted(_OPF_FULL, key=len, reverse=True))
                     + r")(?![\w-])")


# «НАО» — непубличное акционерное общество (то же, что АО), но в наименованиях
# госучреждений и предприятий это Ненецкий автономный округ («ГУП НАО «…»»,
# «ГБУЗ НАО «…»»), а внутри или в конце имени («ООО «Транс НАО»», «ООО Транс
# НАО») — часть имени. ОПФ — только ведущее «НАО» вне кавычек: первое слово
# наименования либо слово прямо перед ОТКРЫВАЮЩЕЙ кавычкой имени, если перед
# ним не форма учреждения/предприятия. Закрывающая кавычка и конец строки —
# не кавычка имени.
_NAO_RX = re.compile(r"(?<![\w-])нао(?![\w-])")
# кавычки, которыми может открываться имя, когда «нао» стоит вне кавычек
# (« „ “ и прямые; » и ” только закрывают)
_OPENING_QUOTES = frozenset("«„“\"'`")
_INSTITUTION_RX = re.compile(r"[а-я]*(?:уп|у|уз|ано|нко)|учрежд\w*|предприят\w*|организац\w*")


def _inside_quotes(prefix: str) -> bool:
    """Конец строки prefix — внутри незакрытых кавычек: «…», „…“ / „…”,
    “…”, прямые "…", '…', `…` (апостроф между буквами — не кавычка)."""
    guil = low9 = eng = 0
    straight = {'"': False, "'": False, "`": False}
    for i, ch in enumerate(prefix):
        if ch == "«":
            guil += 1
        elif ch == "»":
            guil = max(0, guil - 1)
        elif ch == "„":
            low9 += 1
        elif ch == "“":
            if low9:
                low9 -= 1                                 # „…“
            else:
                eng += 1                                  # “…”
        elif ch == "”":
            if eng:
                eng -= 1
            elif low9:
                low9 -= 1                                 # „…”
        elif ch in straight:
            if ch == "'" and 0 < i < len(prefix) - 1 and \
                    prefix[i - 1].isalnum() and prefix[i + 1].isalnum():
                continue                                  # апостроф: Д'Арт
            straight[ch] = not straight[ch]
    return bool(guil or low9 or eng or any(straight.values()))


def _lead_nao(s: str) -> str:
    """«нао» → «ао» там, где это ведущая ОПФ наименования (s — в нижнем
    регистре, с кавычками, полные ОПФ уже сокращены): вне кавычек, первым
    словом или прямо перед открывающей кавычкой имени (не после формы
    учреждения/предприятия). «нао» в конце строки, перед закрывающей
    кавычкой или внутри кавычек — часть имени, не ОПФ."""
    def repl(m: re.Match) -> str:
        before = s[:m.start()]
        if _inside_quotes(before):
            return m.group(0)                             # внутри имени
        words = re.findall(r"[\w-]+", before)
        if not words:
            return "ао"                                   # первое слово
        nxt = s[m.end():].lstrip()[:1]
        if nxt and nxt in _OPENING_QUOTES and \
                not _INSTITUTION_RX.fullmatch(words[-1]):
            return "ао"                                   # перед кавычкой имени
        return m.group(0)
    return _NAO_RX.sub(repl, s)


def _org_name_key(name) -> tuple[str, str]:
    """Наименование для сравнения: (с ОПФ, без ОПФ) — регистр, кавычки,
    полная/сокращённая форма не различаются; «НАО» — АО, только когда это
    ведущая ОПФ (_lead_nao)."""
    s = str(name or "").casefold().replace("ё", "е")
    s = re.sub(r"\s+", " ", s)
    s = _OPF_RX.sub(lambda m: _OPF_FULL[m.group(1)], s)
    s = _lead_nao(s)
    s = re.sub(r"[«»\"'“”„`]", " ", s)
    s = re.sub(r"[\s.,]+", " ", s).strip()
    core = " ".join(w for w in s.split() if w not in _OPF_SHORT)
    return s, core


def _org_forms(names) -> set[str]:
    """Сокращённые ОПФ (ооо, ао, пао, ип …), названные в наименованиях
    одной организации (полном и сокращённом)."""
    return {w for v in names for w in _org_name_key(v)[0].split() if w in _OPF_SHORT}


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def same_developer(base: dict, layer: dict) -> bool:
    """Слой реквизитов относится к той же организации, что и профиль base:
    по ИНН, если он есть у обоих; иначе по наименованию (полному или
    сокращённому, без учёта регистра и кавычек; полная и сокращённая
    запись ОПФ равны). ОПФ названа у обеих сторон и различается (ООО «Икс» и
    АО «Икс») — это разные организации (реорганизация — новое юрлицо с другими
    ОГРН и КПП); сравнение по наименованию без ОПФ — только когда ОПФ нет
    хотя бы у одной стороны. Слой без ИНН и наименования (только телефон,
    руководитель …) — дополнение того же профиля."""
    base = base if isinstance(base, dict) else {}
    layer = layer if isinstance(layer, dict) else {}
    a, b = _digits(base.get("inn")), _digits(layer.get("inn"))
    if a and b:
        return a == b
    theirs = [layer.get(k) for k in ("name", "short_name") if layer.get(k) not in (None, "")]
    ours = [base.get(k) for k in ("name", "short_name") if base.get(k) not in (None, "")]
    if not theirs or not ours:
        return True
    our_forms, their_forms = _org_forms(ours), _org_forms(theirs)
    if our_forms and their_forms and not (our_forms & their_forms):
        return False
    our_keys = {part for v in ours for part in _org_name_key(v) if part}
    return any(part in our_keys for v in theirs for part in _org_name_key(v) if part)


def merge_developer(base: dict, layer) -> dict:
    """Наложение слоя реквизитов разработчика (настройки машины, data/developer.json,
    extra объекта) на накопленный профиль — одно правило для всех мест.
    Пустые значения слоя профиль не затирают. Слой другой организации (другой
    ИНН или наименование) не смешивается с профилем: база — пустой профиль с
    теми же ключами, а не чужие КПП, ОГРН, адреса и руководитель. Строка —
    наименование организации."""
    base = base if isinstance(base, dict) else {}
    if isinstance(layer, str):
        layer = {"name": layer.strip()} if layer.strip() else {}
    if not isinstance(layer, dict):
        return _copy_profile(base)
    clean = {k: v for k, v in layer.items() if v not in (None, "")}
    if not clean:
        return _copy_profile(base)
    if same_developer(base, clean):
        out = _copy_profile(base)
    else:
        out = {k: ([] if isinstance(v, list) else "") for k, v in base.items()}
    out.update(clean)
    return out


def _copy_profile(p: dict) -> dict:
    return {k: (list(v) if isinstance(v, list) else v) for k, v in p.items()}


# Реквизиты разработчика, без которых лист «Сведения о разработчике» неполон:
# ключ профиля → как назвать в пробеле.
DEVELOPER_REQUIRED: tuple = (("name", "наименование"), ("inn", "ИНН"), ("ogrn", "ОГРН"),
                             ("director", "руководитель"), ("address", "юридический адрес"),
                             ("postal", "почтовый адрес"))
# коды, которые может заменить строка реквизитов requisites (её печатают
# как записана — «ИНН …, ОГРН …»)
_REQUISITES_CODES = {"inn": re.compile(r"(?<![а-яё])инн(?![а-яё])"),
                     "ogrn": re.compile(r"(?<![а-яё])огрн(?:ип)?(?![а-яё])")}
# свободная запись реквизитов (коды не названы): число из 10 или 12 цифр —
# ИНН организации / ИП, из 13 или 15 цифр — ОГРН / ОГРНИП
_REQUISITES_NUMBERS = {"inn": re.compile(r"(?<!\d)(?:\d{10}|\d{12})(?!\d)"),
                       "ogrn": re.compile(r"(?<!\d)(?:\d{13}|\d{15})(?!\d)")}
# другие коды и реквизиты, названные в строке (КПП, ОКПО, ОКВЭД, ОКТМО, БИК,
# счета, телефон, почта …): строка с ними без «ИНН» / «ОГРН» — не свободная
# запись ИНН и ОГРН, их пробелов не закрывает
_REQUISITES_OTHER = re.compile(
    r"(?<![а-яёa-z])(?:кпп|окпо|оквэд|октмо|окато|окогу|окфс|окопф|бик|swift|"
    r"[рк]\s*[/\\.]\s*сч?|расч[её]тн\w*|корр\.?|корреспондентск\w*|сч[её]т\w*|"
    r"тел|телефон\w*|факс\w*|e-?mail|эл\.?\s*почт\w*|электронн\w*\s+почт\w*|"
    r"банк\w*)(?![а-яёa-z])")


def developer_gaps(dev, where: str = "", keys=None) -> list[str]:
    """Пробелы реквизитов разработчика — одно правило для всех документов
    (для gaps и черновика, не для чистовика): «профиль разработчика: нет —
    ИНН (где)». keys — какие реквизиты нужны документу (пары ключ → подпись,
    по умолчанию DEVELOPER_REQUIRED); where — где их задать (дописывается в
    скобках). Нет почтового адреса, но есть юридический — пробела нет
    (почтовым служит юридический, как в проекте НДВ). Строка реквизитов
    requisites печатается как записана и закрывает ИНН и ОГРН: если в ней
    названы коды («ИНН …», «ОГРН …») — только названные; свободная запись
    без названий кодов («7700000001 / 1027700000001») — по длине чисел в ней
    (10 или 12 цифр — ИНН, 13 или 15 — ОГРН / ОГРНИП). Строка, где названы
    только другие коды и реквизиты (КПП, ОКПО, БИК, счёт, телефон …), или
    текст без таких чисел пробелов ИНН и ОГРН не закрывает: в документе
    ИНН и ОГРН не будет."""
    dev = dev if isinstance(dev, dict) else {}
    req = str(dev.get("requisites") or "").strip()
    low = req.casefold().replace("ё", "е")
    named = {k for k, rx in _REQUISITES_CODES.items() if rx.search(low)}
    if named:
        covered = named
    elif req and not _REQUISITES_OTHER.search(low):
        covered = {k for k, rx in _REQUISITES_NUMBERS.items() if rx.search(req)}
    else:
        covered = set()
    tail = f" ({where})" if where else ""
    out = []
    for key, what in (keys if keys is not None else DEVELOPER_REQUIRED):
        val = dev.get(key)
        if isinstance(val, str):
            val = val.strip()
        if val not in (None, "", [], {}):
            continue
        if key == "postal" and str(dev.get("address") or "").strip():
            continue
        if key in covered:
            continue
        out.append(f"профиль разработчика: нет — {what}{tail}")
    return out


def _developer_layers() -> list[tuple[str, object, str]]:
    """Слои профиля по порядку наложения: (где, данные, ошибка чтения)."""
    out: list[tuple[str, object, str]] = []
    path = DATA_DIR / "developer.json"
    try:
        if path.exists():
            out.append((str(path), json.loads(path.read_text(encoding="utf-8-sig")), ""))
    except ValueError:
        out.append((str(path), None, "JSON"))
    except OSError:
        out.append((str(path), None, "ошибка чтения"))
    try:
        from ecodoc.ai.config import config_dir
        ui = config_dir() / "ui.json"
    except Exception:
        return out
    try:
        if ui.exists():
            data = json.loads(ui.read_text(encoding="utf-8-sig"))
            out.append((str(ui), data.get("developer") if isinstance(data, dict) else None, ""))
    except ValueError:
        out.append((str(ui), None, "JSON"))
    except OSError:
        out.append((str(ui), None, "ошибка чтения"))
    return out


def developer_profile() -> dict:
    """Профиль разработчика: умолчание DEFAULT_DEVELOPER → data/developer.json →
    настройки машины (ui.json, ключ developer), по очереди через
    merge_developer: ключи-пустышки не затирают накопленное, другая
    организация (ИНН / наименование) не смешивается с умолчанием."""
    out = _copy_profile(DEFAULT_DEVELOPER)
    for _where, data, err in _developer_layers():
        if not err and isinstance(data, (dict, str)):      # строка — наименование
            out = merge_developer(out, data)
    return out


def developer_layer_warnings(layer, where: str) -> list[str]:
    """Неизвестные ключи одного слоя реквизитов разработчика (для gaps и
    черновика, не для чистовика): «OGRN», «legal_address» и т. п. молча не
    работали. Строка — наименование, предупреждений нет."""
    if layer in (None, "") or isinstance(layer, str):
        return []
    if not isinstance(layer, dict):
        return [f"профиль разработчика: {where} — не набор реквизитов (ожидается словарь), "
                f"не используется"]
    out = []
    lower = {k.casefold(): k for k in DEVELOPER_KEYS}
    for key in layer:
        k = str(key)
        if k in DEVELOPER_KEYS:
            continue
        hint = lower.get(k.casefold()) or _DEVELOPER_KEY_HINTS.get(k.casefold())
        out.append(f"профиль разработчика: неизвестный ключ «{k}» в {where} — "
                   + (f"возможно, «{hint}»" if hint else "значение не используется"))
    return out


def developer_profile_warnings() -> list[str]:
    """Предупреждения о слоях профиля разработчика (data/developer.json,
    ui.json): файл не читается (JSON) или в нём неизвестные ключи. Только
    для gaps/черновика."""
    out = []
    for where, data, err in _developer_layers():
        name = Path(where).name
        if err:
            out.append(f"профиль разработчика: файл {where} не читается ({err}) — "
                       f"реквизиты из него не взяты")
            continue
        if name == "ui.json" and data is None:
            continue                     # в настройках машины профиля нет
        out += developer_layer_warnings(data, name)
    return out
