"""ПНООЛР / НООЛР — нормативы образования отходов и лимиты на их размещение.

Две структуры документа — по редакции Методических указаний (mu_edition():
настройка площадки extra.pnoolr.mu_edition «1021» / «228» главнее даты
утверждения (разработки) extra.pnoolr.approval_date, без неё — сегодняшняя
дата; граница — core/forms_norms.NORMS['pnoolr']['switch_date'], 01.09.2026;
реквизиты обоих приказов — там же, литералами в этом модуле не набираются):

* № 1021 — до 01.09.2026: Методические указания по разработке проектов
  нормативов образования отходов и лимитов на их размещение, утв. приказом
  Минприроды России от 07.12.2020 № 1021 (текст — Формы/Разработка/ПНООЛР),
  пп. 14–26 и рекомендуемые образцы прил. 1–13 (схема ниже — «Структура по
  № 1021»). Этот вариант не меняется: при редакции 1021 выходит прежний
  чистовик.
* № 228 — с 01.09.2026: Методические указания по разработке нормативов
  образования отходов и лимитов на их размещение, утв. приказом Минприроды
  России от 16.04.2026 № 228 (КонсультантПлюс cons_doc_LAW_535819), п. 12 —
  состав, пп. 13–21 — содержание, рекомендуемые образцы прил. 1–11:
  титул (образца в № 228 нет — гриф «УТВЕРЖДАЮ» по умолчанию программы) →
  содержание → «Введение» без номера (общие сведения и процессы образования
  отходов — справочными таблицами) → 1. Сведения об образуемых отходах
  (п. 13, прил. 1) → 2. Обоснование нормативов образования отходов (п. 14,
  разд. II — пп. 7–11, подраздел на каждый отход, прил. 2) → 3. Расчёт
  максимального образования отходов за год (п. 15: подраздел на каждый
  отход по годам периода действия extra.pnoolr.period, прил. 3) → 4.
  Обоснование лимитов … для объектов I категории (п. 16) / Информация о
  массе или объёме … для объектов II категории (п. 18; категория не
  определена — вариант II и ЧЕРНОВИК_; III–IV — без хвоста «для объектов …
  категории»): 4.1 места накопления (прил. 4), 4.2 своя обработка (прил. 5),
  4.3 передача (одна таблица прил. 6), 4.4 приём (прил. 7), 4.5 собственные
  ОРО (прил. 8 и 9) → 5. Сводные данные: I категория — прил. 10 (три части,
  лимиты по годам периода; неполный первый/последний год — пропорционально
  дням), II — прил. 11 → Список использованных источников (п. 20) →
  Приложения (п. 21). Таблицы — по образцам: шапка с группами граф, строка
  номеров граф, сноска «*» к графам ФККО/ГРОРО (_form_table).

Соответствие приложений № 1021 → № 228: 1 (титул) → нет; 2 → 1; 3 → 2;
4 → 3; 5 → 4; 6 → 5; 7 и 11 (передача на обработку… и на размещение) → 6;
8 → 7; 9 → 8; 10 → 9; 12 → 10; 13 → 11.

Структура по № 1021. Номера образцов сверены по страницам приказа 06.11.2026
(раньше в тексте стояли номера, сдвинутые на один: «сведения об образуемых
отходах — прил. 3», «сводные — прил. 13» и т. д.):

  титульный лист (прил. 1) → содержание → введение →
  1. Общие сведения о ЮЛ/ИП (п. 16) →
  2. Сведения о хозяйственной и иной деятельности (п. 17: процессы,
     образующиеся отходы, обращение — в объёме блок-схем) →
  3. Сведения об образуемых отходах (п. 18, прил. 2) + чем подтверждён класс
     опасности (паспорта и протоколы биотестирования — по факту базы) →
  4. Расчёт и обоснование нормативов образования (п. 19, разд. II: подразделы
     по отходам, в конце — общий перечень по прил. 3) →
  5. Расчёт максимального образования (п. 20, прил. 4; итоги по классам — т и м³) →
  6. Места (площадки) накопления (п. 21.1/23.1, прил. 5) →
  7. Планируемое обращение: 7.1 своя обработка (прил. 6), 7.2 передача на
     обработку/утилизацию/обезвреживание (прил. 7), 7.3 приём (прил. 8),
     7.4 собственные ОРО (прил. 9), 7.5 передача на размещение (прил. 11) →
  8. Сводные данные (п. 22 и прил. 12 — I категория; п. 24 и прил. 13 —
     II категория и прочие) → список использованных источников (п. 25) →
     приложения (п. 26).

Правила данных (объекты проверки: СР-ЗАЯВ §6 П1–П7, план обучения 1.11, 1.13,
1.14, 2.5 З4; ревизия 28.10 В4) — ничего не выдумывается:
  * перечень — отходы стадии площадки (pek_program.rows_waste — общий с
    программой ПЭК и инвентаризацией отходов); у стройплощадки единица
    норматива — т за период строительства («т/период», период —
    extra.construction или срок действия РНС), у действующего объекта —
    т/год; итоги по классам — пара т / м³;
  * метод: по типовым формулам (oos_waste_calc, «unit») → по показателям
    проектной документации (раздел ООС/ПНООЛР, «project», п. 8) → по
    фактическим объёмам (справки-акты, «fact», п. 12); факт при проектном
    нормативе — только «справочно» (объект А: грунт 100 т по ООС, 200 т
    по акту 2 кв. — справочно, в итог идёт норматив ООС); строка ООС другой
    стадии при определённой стадии площадки в норматив не идёт — справочно со
    своей единицей и gap (ревью W3 № 5); факт стройки — масса по актам за
    период строительства (сумма лет окна периода), не среднее за год;
  * принятое значение = напечатанное (3 знака, ROUND_HALF_UP): итоги по
    классам, разделу 8, введению и расчётной части — сумма показанных строк;
  * категория объекта — calendar.engine.category_of («III категория», «1»),
    не сырая строка; документ — на объект I–II категории (их несколько —
    gap «на каждый объект»); «расчётно-справочный» — по core/applicability;
  * цель передачи — по графе «Цели накопления» и сноскам ООС, иначе по
    однозначной операции справок-актов, иначе по единственной ненулевой
    графе «передано …» учёта движения отходов (2-ТП, журнал); получатель
    акта — только с операцией, совпавшей с целью (или неоднозначной и
    содержащей её), иначе пометка «в подраздел 7.2 не включён»; договор —
    только наш, у своего получателя и подходящий по предмету (договор, где
    организация не сторона, не печатается — gap; договор перевозчика без
    получателей и «размещение» в описаниях МВНО/договорах при пустом 7.5 —
    gap); цель не определена — отход не попадает ни в одну таблицу раздела 7
    (перечень под таблицей 7.2 + gap); «размещение/утилизация» в акте —
    неоднозначно;
  * места накопления — только МВНО из базы (extra.accumulation_sites),
    номер — по проектной документации; без данных — прочерк и gap (никаких
    «МНО-1…N» с придуманными площадками);
  * паспорта и биотесты — по факту базы: загружен / сформирован программой и
    подлежит утверждению / сведений нет (раньше: «подтверждён паспортами…
    Копии — в приложении» при пустом waste_passports);
  * реквизиты — core/org_guard: «чужое» и расхождение с выпиской НВОС /
    карточкой реквизитов → черновик ЧЕРНОВИК_ (docx и xlsx), значение не
    печатается; правило прочерка — как у программы ПЭК (pek_program.
    blocked_fields по тем же org_guard.checked_problems): прочерк у любого
    поля с блокирующей записью, в т. ч. «не сверено» в режиме org_guard.
    unverified_mode = draft (ПЛ-218, Х-87 п. 2: раньше ПНООЛР печатал само
    значение), + пробел «<поле> — не сверено с выпиской / документом
    организации»; пустое — прочерк + gap; должность — org_guard.head_title_for
    (у ИП «Индивидуальный предприниматель»), ФИО — «Фамилия И.О.» в
    именительном падеже (из договора приходит родительный);
  * «[требуется: …]» и раздел «Пометки программы…» — только в черновике
    (core/docx_base: А4, запятая, ФККО с пробелами);
  * применимость (core/applicability): для III–IV категории документ
    расчётно-справочный — во введении фраза по п. 4 Методических указаний
    (№ 228 — пп. 1, 3), в
    расчётной части (xlsx) первой строкой «ВНИМАНИЕ: …»; штамп в docx и
    префикс НЕ_ТРЕБУЕТСЯ_ на оба файла ставит gui/server.mark_not_required_all
    (path, docx, xlsx, files — фактические пути, ревизия 28.10 В9).

Расчётная часть (.xlsx) — приложение: нормативы (числа числами, итоги по
классам и ИТОГО — формулами), расчёт по формулам (если был), факт по годам
(если были акты). «Чего не хватает» (gaps()) — только в черновике.
"""
from __future__ import annotations

import datetime as _dt
import re
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from ecodoc.core import approver as _approver
from ecodoc.core import places
from ecodoc.core.places import JSON_PLACE
from ecodoc.core import refdata as _refdata
from ecodoc.core.models import IP_TITLE, ReportContext
from ecodoc.core import site_profile as SP
from ecodoc.render import xlsx

TITLE = "Проект нормативов образования отходов и лимитов на их размещение"


TITLE_228 = "Нормативы образования отходов и лимиты на их размещение"
NA = "—"
DRAFT_PREFIX = "ЧЕРНОВИК_"
MU = "Методических указаний"



METHODS = {
    "fact": "метод расчёта по фактическим объёмам образования отходов "
            "(статистический метод, п. 12 Методических указаний)",
    "project": "по показателям образования отходов, содержащимся в проектной "
               "документации (п. 8 Методических указаний)",
    "unit": "метод расчёта по удельным отраслевым нормативам образования отходов "
            "(п. 8 Методических указаний)",
    "balance": "расчёт по материально-сырьевому балансу (п. 10 Методических указаний)",
    "exp": "экспериментальный метод (п. 11 Методических указаний)",
}





METHODS_228 = {
    "fact": "метод расчёта по фактическим объёмам образования отходов "
            "(статистический метод, п. 11 Методических указаний)",
    "project": "по показателям образования отходов, содержащимся в проектной "
               "документации (п. 7 Методических указаний)",
    "unit": "метод расчёта по удельным отраслевым нормативам образования отходов "
            "(п. 7 Методических указаний)",
    "balance": "расчёт по материально-сырьевому балансу (п. 9 Методических указаний)",
    "exp": "экспериментальный метод (п. 10 Методических указаний)",
}
METHODS_BY_EDITION = {"1021": METHODS, "228": METHODS_228}
_AVG_FACT_TEXT = ("Справочный ориентир по актам — среднегодовое фактическое количество "
                  "отхода за годы наблюдений в т/год. Его нельзя использовать вместо "
                  "норматива на единицу продукции.")
METHOD_SHORT = {"fact": "справочный ориентир по фактическим данным",
                "project": "по проектной документации",
                "unit": "по удельным отраслевым нормативам (расчёт)",
                "balance": "по материально-сырьевому балансу",
                "exp": "экспериментальный", "": "не определён"}




_OPS = (("processing", ("обработ", "сортиров")), ("util", ("утилиз", "рецикл")),
        ("neutral", ("обезвреж",)), ("storage", ("хранени",)), ("burial", ("захорон",)),
        ("placement", ("размещ",)))
OP_NAMES = {"processing": "обработка", "util": "утилизация", "neutral": "обезвреживание",
            "storage": "хранение", "burial": "захоронение", "placement": "размещение"}
_TRANSFER = ("processing", "util", "neutral")
_PLACE = ("storage", "burial", "placement")

_OPF_NAMES = {"ООО": "общество с ограниченной ответственностью", "АО": "акционерное общество",
              "ПАО": "публичное акционерное общество", "НАО": "непубличное акционерное общество",
              "ЗАО": "закрытое акционерное общество", "ОАО": "открытое акционерное общество",
              "ИП": "индивидуальный предприниматель",
              "ФГУП": "федеральное государственное унитарное предприятие",
              "ГУП": "государственное унитарное предприятие",
              "МУП": "муниципальное унитарное предприятие"}

_TOC = [
    "Введение",
    "1. Общие сведения о юридическом лице (индивидуальном предпринимателе)",
    "2. Сведения о хозяйственной и иной деятельности",
    "3. Сведения об образуемых отходах",
    "4. Расчёт и обоснование нормативов образования отходов",
    "5. Расчёт максимального образования отходов за год",
    "6. Сведения о местах (площадках) накопления отходов",
    "7. Сведения о планируемом обращении с отходами",
    "8. Сводные данные по образованию отходов и их размещению",
    "Список использованных источников",
    "Приложения",
]
_TOC_8_I = ("8. Сводные данные по образованию отходов производства и потребления и "
            "запрашиваемым лимитам на их размещение")
_GAPS_TITLE = "Пометки программы: что дописать или уточнить"






_T228 = {
    "intro": "Введение",
    "1": "1. Сведения об образуемых отходах",
    "2": "2. Обоснование нормативов образования отходов",
    "3": "3. Расчёт максимального образования отходов за год",
    "4": {"I": "4. Обоснование лимитов на размещение отходов для объектов I категории",
          "II": "4. Информация о массе или объёме планируемых к размещению отходов для "
                "объектов II категории",
          "": "4. Информация о массе или объёме планируемых к размещению отходов"},
    "4.1": "4.1. Сведения о местах (площадках) накопления отходов",
    "4.2": "4.2. Сведения о планируемой ежегодной обработке и (или) утилизации, и (или) "
           "обезвреживании отходов",
    "4.3": "4.3. Сведения о планируемой ежегодной передаче отходов другим хозяйствующим "
           "субъектам с целью их дальнейшей обработки и (или) утилизации, и (или) "
           "обезвреживания, и (или) размещения",
    "4.4": "4.4. Сведения о планируемом ежегодном приёме отходов от других хозяйствующих "
           "субъектов с целью их дальнейшей обработки и (или) утилизации, и (или) "
           "обезвреживания",
    "4.5": "4.5. Сведения о планируемом ежегодном размещении отходов на самостоятельно "
           "эксплуатируемых (собственных) объектах размещения отходов",
    "5": {"I": "5. Сводные данные по образованию отходов и лимитам на их размещение для "
               "объектов I категории",
          "II": "5. Сводные данные по образованию отходов и их размещению для объектов II "
                "категории",
          "": "5. Сводные данные по образованию отходов и их размещению"},
    "sources": "Список использованных источников",
    "appendices": "Приложения",
}


_H_CODE = "Код вида отходов по федеральному классификационному каталогу отходов*"
_H_NAME_FKKO = "Наименование вида отходов по федеральному классификационному каталогу отходов*"
_H_GRORO_NO = ("номер объекта размещения отходов в государственном реестре объектов "
               "размещения отходов*")

REASON_228_UNKNOWN = ("категория объекта НВОС не определена — нормативы образования отходов "
                      "могут требоваться (объект I–II категории); разделы 4–5 составлены по "
                      "варианту для объектов II категории")















_OPERATOR_EXEMPT_FALLBACK = _dt.date(2024, 12, 13)


def _operator_exempt_from() -> _dt.date:
    """С какой даты действует исключение для операторов по № 1021 в ред.
    № 634: forms_norms.NORMS['pnoolr-634']['effective_from'] (ГГГГ-ММ-ДД);
    даты нет или не разобрана — _OPERATOR_EXEMPT_FALLBACK."""
    try:
        from ecodoc.core.forms_norms import NORMS
        rec = NORMS.get("pnoolr-634") or {}
    except Exception:
        rec = {}
    return _parse_day(rec.get("effective_from")) or _OPERATOR_EXEMPT_FALLBACK



_APPROVAL_PLACE = places.json_place(
    "укажите дату утверждения (ДД.ММ.ГГГГ)", '"pnoolr": {"approval_date": "ДД.ММ.ГГГГ"}')
_EDITION_PLACE = places.json_place(
    "редакция Методических указаний", '"pnoolr": {"mu_edition": "228"}')
_EXECUTOR_PLACE = places.json_place(
    "ответственный исполнитель", '"pnoolr": {"executor": {"position": "должность", "name": "ФИО"}}')
_PERIOD_PLACE = places.json_place(
    "период действия нормативов", '"pnoolr": {"period": {"start": "ДД.ММ.ГГГГ", "end": "ДД.ММ.ГГГГ"}}')
SITE_DATA = f"данные площадки ({JSON_PLACE})"
_OPERATOR_ADDRESS_KEY = places.site_card_field(places.WASTE_OPERATOR_ADDRESS_FIELD)
_MONTHS_GEN = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
               "сентября", "октября", "ноября", "декабря")





def _extra(ctx: ReportContext) -> dict:
    return ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}


def _num(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        d = Decimal(str(value).replace(",", "."))
    except Exception:
        return None
    return float(d) if d else None


def _dec(value) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace(",", "."))
    except Exception:
        return None


def _dsum(values) -> Decimal | None:
    """Сумма без хвостов float (184,548, а не 184,54799…); нет значений — None."""
    ds = [d for d in (_dec(v) for v in values) if d is not None]
    return sum(ds, Decimal(0)) if ds else None


def _q(value) -> float | None:
    """Принятое значение = напечатанное: 3 знака после запятой, ROUND_HALF_UP,
    как docx_base.num(…, 3) (число, которое округлилось бы в 0, — целиком,
    значащие цифры не теряются). Итоги документа и расчётной части считаются
    от этих значений — сумма показанных строк равна итогу (ревью W3 № 4:
    норматив 1,2333… при строках 1,233 давал «Итого 5,8» вместо 5,799)."""
    d = _dec(value)
    if d is None or not d.is_finite() or not -300 <= d.adjusted() <= 24:
        return None
    from decimal import ROUND_HALF_UP
    q = d.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    return float(d if q == 0 and d != 0 else q)


def _f(v, digits: int = 3) -> str:
    """Число для документа: запятая, без экспоненты, None/0 → «—» (docx_base.num)."""
    from ecodoc.core import docx_base
    return docx_base.num(v, digits, zero=NA)


def _xnum(v):
    """Число для xlsx — числом (не строкой «—»); пусто/0 — пустая ячейка."""
    d = _dec(v)
    if d is None or d == 0:
        return None
    return int(d) if d == d.to_integral_value() else float(d)


def _space(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


_QDOT = re.compile(r"(?<![\d.])(\d+)\.(\d+)(?![\d.\-/])")


def _quote(text) -> str:
    """Цитата из проектной документации в документ: «6.0 м3» → «6,0 м³»."""
    s = _QDOT.sub(r"\1,\2", _space(text))
    return re.sub(r"(?<=\d)\s*м3\b", " м³", s)


def _ru_date(value) -> str:
    """«2026-10-29» → «29.10.2026»; прочее — как есть."""
    s = _space(value)
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?", s)
    return f"{m.group(3)}.{m.group(2)}.{m.group(1)}" if m else s


def _plural(n: int, forms: tuple[str, str, str]) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


_VID = ("вид", "вида", "видов")


def _code(code) -> str:
    from ecodoc.core import fkko
    return fkko.fmt(code) if code else NA


def _roman(cls) -> str:
    from ecodoc.core import fkko
    return fkko.roman(cls) or NA


def _label(r: dict) -> str:
    return r.get("name") or (_code(r["fkko"]) if r.get("fkko") else "") or "отход без наименования"


def _same_org(a, b) -> bool:
    a, b = _space(a), _space(b)
    if not a or not b:
        return False
    if a.lower() == b.lower():
        return True
    try:
        from ecodoc.core.sanitize_records import same_org_name
        return bool(same_org_name(a, b))
    except Exception:
        return False


def _mark(text: str, draft: bool, blank: str = "") -> str:
    from ecodoc.core import docx_base
    return docx_base.mark(text, draft, blank=blank)





def _cat(o) -> str:
    """Категория объекта к виду «I»…«IV» (calendar.engine.category_of: «III
    категория» — так пишет сама программа, nvos.py, — «3», «объект III
    категории»); пусто — не задана или не распознана. Сырую строку не
    сравниваем (ревью W3 № 1: «III категория категория» в титуле, «I
    категория» — сводные по прил. 13 вместо 12)."""
    if o is None:
        return ""
    try:
        from ecodoc.calendar.engine import category_of
        return category_of(o)
    except Exception:
        return _space(getattr(o, "category", ""))


def _required_objects(ctx: ReportContext) -> list:
    """Объекты I–II категории — для них ПНООЛР разрабатывается (№ 1021 — п. 4
    Методических указаний «для каждого объекта НВОС»; № 228 — пп. 1, 3, п. 15
    «по объекту … в целом»), на каждый объект свой."""
    return [o for o in ctx.objects if _cat(o) in ("I", "II")]


def _main_object(ctx: ReportContext):
    """Правило площадки внутри объектов I–II категории. Без них — общий профиль."""
    from types import SimpleNamespace

    req = _required_objects(ctx)
    obj = SP.document_site(ctx)[0]
    if not req or any(o is obj for o in req):
        return obj
    return SP.site_object(SimpleNamespace(objects=req)) or req[0]


def _site_notes(ctx: ReportContext) -> list[str]:
    obj, _, notes = SP.document_site(ctx)
    project = _main_object(ctx)
    if project is not obj:

        return ["Проект составлен по объекту I–II категории «" + _obj_label(project)
                + "». Проверьте принадлежность ему отходов площадки."]
    return notes


def _not_required(ctx: ReportContext) -> bool:
    """ПНООЛР не требуется (core/applicability: категории объектов базы без
    I–II; категория стройки, выведенная по признакам площадки, — тоже там).
    Решение одно на документ — своё сравнение категорий не дублируется."""
    try:
        from ecodoc.core import applicability
        return applicability.check(ctx, "pnoolr").get("applicable") is False
    except Exception:
        return False


def _obj_label(o) -> str:
    """Метка объекта для пометок: наименование и код НВОС — что есть."""
    if o is None:
        return "объект без наименования"
    name, code = _space(getattr(o, "name", "")), _space(getattr(o, "code", ""))
    if name and code:
        return f"{name}, код {code}"
    return name or code or _space(getattr(o, "address", "")) or "объект без наименования"


def _cats_label(ctx: ReportContext, derived: bool = True) -> str:
    """«III», «III и IV» — категории объектов базы (свои; нет и derived —
    выведенная по признакам площадки, nvos_application.category: в пометки,
    не в текст документа); пусто — не известны."""
    cats = sorted({c for c in (_cat(o) for o in ctx.objects) if c},
                  key=lambda c: ("I", "II", "III", "IV").index(c))
    if not cats and derived:
        try:
            from ecodoc.development.nvos_application import category
            cat, _why = category(ctx)
            cats = [cat] if cat else []
        except Exception:
            cats = []
    return " и ".join(cats)


def _object_address(ctx: ReportContext, cadastral: bool = True) -> str:
    """Адрес проекта. У другого объекта I–II категории допустимы только его данные."""
    from ecodoc.development import waste_inventory

    o = _main_object(ctx)
    if o is waste_inventory.main_object(ctx):
        return waste_inventory.object_address(ctx, cadastral=cadastral)
    addr = _space(getattr(o, "address", "")) if o else ""
    cad = _space(getattr(o, "cadastral", "")) if o else ""
    if cadastral and cad and cad not in addr:
        addr = (addr + ", " if addr else "") + f"кадастровый номер: {cad}"
    return addr


def _code_category(o) -> str:
    """ЭКО.DOC."""
    if o is None:
        return ""
    code, cat = _space(o.code), _cat(o)
    if code:
        return f"код объекта НВОС {code}" + (f", {cat} категория" if cat else "")
    return f"{cat} категория объекта НВОС" if cat else ""


def basis(ctx: ReportContext) -> dict:
    """Единица норматива и период нормирования. Стройплощадка (стадия
    «строительство» по sanitize_sources.site_stage — то же правило, что у
    программы ПЭК и инвентаризации отходов): норматив — масса за период
    строительства («т/период», ООС даёт отходы стройки за весь срок работ,
    план 1.13, СР-ЗАЯВ П1); иначе — т/год. Период — air_inventory.
    construction_period: extra.construction (months/start/end) или срок
    действия РНС (months_src «permit»); ничего не выдумывается."""
    construction = False
    try:
        from ecodoc.core import sanitize_sources as ss
        construction = ss.site_stage(ctx) == ss.STAGE_BUILD
    except Exception:
        construction = False
    out = {"construction": construction, "unit": "т/период" if construction else "т/год",
           "unit_m3": "м³/период" if construction else "м³/год",
           "months": None, "months_src": "", "start": "", "start_src": "", "end": "",
           "permit": {}}
    if construction:
        try:
            from ecodoc.development.air_inventory import construction_period
            per = construction_period(ctx) or {}
        except Exception:
            per = {}
        for k in ("months", "months_src", "start", "start_src", "end", "permit"):
            if per.get(k):
                out[k] = per[k]
    return out


def _site_stage(ctx: ReportContext) -> str:
    """Стадия площадки, когда она определена (решение пользователя
    extra.site_stage или явные признаки стройки — sanitize_sources.
    site_stage): «строительство» / «эксплуатация»; не определена или «все»
    — «» (у такой площадки строки ООС любой стадии принимаются, расхождение
    единиц — gap)."""
    try:
        from ecodoc.core import sanitize_sources as ss
        st = ss.site_stage(ctx)
        return st if st in (ss.STAGE_BUILD, ss.STAGE_OPER) else ""
    except Exception:
        return ""


def _period_years(b: dict) -> tuple[int | None, int | None]:
    """Годы периода строительства (первый, последний) — окно, в котором
    справки-акты стройки складываются в норматив «т/период». Начало — только
    дата начала работ (extra.construction, период инвентаризации, дата начала
    деятельности по выписке НВОС, дата РНС); дата внесения в реестр — не
    начало (объект ставят на учёт после начала работ), по ней окно не
    ограничивается. Конец — extra.construction.end, иначе начало + срок из
    extra.construction; срок действия РНС концом не считается (РНС продлевают).
    Неизвестное — None (окно с этой стороны не ограничено)."""
    def ym(value) -> tuple[int, int] | None:
        m = re.search(r"(?:(\d{1,2})\.)?(\d{1,2})\.(\d{4})", str(value or ""))
        return (int(m.group(3)), int(m.group(2))) if m else None
    start = ym(b.get("start")) if b.get("start_src") in (
        "construction", "air_inventory", "nvos_extract", "permit") else None
    y0 = start[0] if start else None
    end = ym(b.get("end"))
    if end:
        return y0, end[0]
    if start and b.get("months") and b.get("months_src") == "construction":
        return y0, start[0] + (start[1] - 1 + int(b["months"])) // 12
    return y0, None


def _stage_unit(stage: str) -> str:
    """Единица массы строки ООС стадии: стройка — за период строительства."""
    return "т за период строительства" if stage == "строительство" else "т/год"


def period_text(b: dict) -> str:
    """Период нормирования стройплощадки словами — только из согласованных
    данных: срок строительства (extra.construction) с датами того же
    источника; срок по РНС — отдельной фразой о сроке действия разрешения.
    Пусто — срок неизвестен (gap)."""
    if not b.get("construction") or not b.get("months"):
        return ""
    months, src, p = b["months"], b.get("months_src"), b.get("permit") or {}
    m_txt = f"{months} {_plural(months, ('месяц', 'месяца', 'месяцев'))}"
    if src == "construction":
        span = ""
        if b.get("start") and b.get("start_src") in ("construction", "air_inventory"):
            span = f" (с {b['start']}" + (f" по {b['end']}" if b.get("end") else "") + ")"
        return f"период строительства — {m_txt}{span}"
    if src == "permit":
        return ("период строительства принят по сроку действия разрешения на строительство"
                + (f" № {p['number']}" if p.get("number") else "")
                + (f" от {p['date']}" if p.get("date") else "")
                + (f" (до {p['valid_until']})" if p.get("valid_until") else "")
                + f" — {m_txt}")
    return ""





def _norm_stage(value) -> str:
    try:
        from ecodoc.core import sanitize_sources as ss
        return ss.norm_stage(value)
    except Exception:
        return _space(value).lower()


def _oos_by_code(ctx: ReportContext, construction: bool) -> dict[str, list[dict]]:
    """Строки таблиц отходов ООС/ПНООЛР по коду ФККО в порядке выбора: стадии
    площадки (стройка — «строительство», иначе «эксплуатация»: завод с ООС
    реконструкции не берёт норматив и получателя стройки в графу «т/год»),
    затем без стадии, затем другой стадии (запасная — gap о стадии)."""
    from ecodoc.core.waste_agg import norm_fkko
    pref = "строительство" if construction else "эксплуатация"

    def rank(x: dict) -> int:
        st = _norm_stage(x.get("stage"))
        return 0 if st == pref else (1 if not st else 2)

    out: dict[str, list[dict]] = {}
    from ecodoc.core.waste_agg import active_oos_rows
    items = active_oos_rows(ctx)
    for ow in sorted(items, key=rank):
        code = norm_fkko(ow.get("fkko", ""))
        if code:
            out.setdefault(code, []).append(ow)
    return out


def _project_mass(value) -> float | None:
    """Масса из проекта. Ноль в заполненной графе не равнозначен пропуску."""
    d = _dec(value)
    if d is None or not d.is_finite() or d < 0:
        return None
    return _q(d)


def _project_conflict(cands: list[dict], chosen: dict) -> bool:
    """У разных строк одной стадии нет безопасного приоритета по номеру листа."""
    same = [x for x in cands if _norm_stage(x.get("stage")) == _norm_stage(chosen.get("stage"))
            and x.get("mass_t") is not None and str(x["mass_t"]).strip()]
    if len(same) < 2:
        return False
    if any(_project_mass(x["mass_t"]) is None for x in same):
        return True
    return len({_dec(x["mass_t"]) for x in same}) > 1


def _oos_row(cands: list[dict]) -> dict:
    """Строка ООС/ПНООЛР отхода — первая с массой в порядке стадий площадки
    (_oos_by_code), иначе первая: из неё проектный норматив, объём, плотность,
    стадия, страница, цель накопления, получатель и лицензия. Выбор свой, а
    не по waste_inventory.collect: ПНООЛР не зависит от того, в каком порядке
    перечень сводит стадии."""
    if not cands:
        return {}
    return next((x for x in cands if _project_mass(x.get("mass_t")) is not None), cands[0])


def _src_parts(ctx: ReportContext, ow: dict) -> tuple[str, str, str]:
    """(документ, шифр, страница) строки таблицы отходов: «раздел ООС» /
    «ПНООЛР», шифр по имени файла (extra.oos_ciphers; один на площадку —
    extra.oos_cipher), страница."""
    src = _space(ow.get("src"))
    file = re.sub(r"\s*\([^()]*\)\s*$", "", src).strip()
    extra = _extra(ctx)
    ciphers = extra.get("oos_ciphers") if isinstance(extra.get("oos_ciphers"), dict) else {}
    cipher = _space(ciphers.get(file)) if file else ""
    if not cipher and len(ciphers) <= 1:
        cipher = _space(extra.get("oos_cipher"))
    kind = "ранее разработанный ПНООЛР" if "пноолр" in file.lower() else "раздел ООС"
    return kind, cipher, _space(ow.get("page"))


def _src_label(ctx: ReportContext, ow: dict, page: bool = True) -> str:
    """«раздел ООС (шифр N-ООС, стр. 12)»."""
    kind, cipher, pg = _src_parts(ctx, ow)
    inner = ", ".join(x for x in ((f"шифр {cipher}" if cipher else ""),
                                  (f"стр. {pg}" if pg and page else "")) if x)
    return kind + (f" ({inner})" if inner else "")


def op_kinds(text) -> set[str]:
    """Цели передачи в тексте операции: {"util"}, {"processing"}, … — пусто,
    если не распознано («передача на рекультивацию»), два и больше —
    неоднозначно («размещение/утилизация» в акте 2 кв. объекта А)."""
    low = str(text or "").lower().replace("ё", "е")
    kinds = {k for k, words in _OPS if any(w in low for w in words)}
    if kinds & {"storage", "burial"}:
        kinds.discard("placement")
    return kinds


def _contracts(ctx: ReportContext) -> list[dict]:
    return [c for c in (_extra(ctx).get("waste_contracts") or []) if isinstance(c, dict)]


def our_contracts(ctx: ReportContext) -> list[dict]:
    """Договоры, где заказчик — наша организация: без пометки foreign_customer
    (договор перевозчика с приёмщиком — не наш), при ИНН заказчика — свой ИНН."""
    inn = _digits(ctx.organization.inn)
    out = []
    for c in _contracts(ctx):
        if c.get("foreign_customer"):
            continue
        cinn = _digits(c.get("customer_inn"))
        if cinn and inn and cinn != inn:
            continue
        out.append(c)
    return out


def foreign_contracts(ctx: ReportContext) -> list[dict]:
    return [c for c in _contracts(ctx) if c.get("foreign_customer")]


def contract_label(c: dict) -> str:
    """«№ N-ТКО от ДД.ММ.ГГГГ» — как записано в базе."""
    s = _space(c.get("contract"))
    if s:
        return s
    no, date = _space(c.get("number")), _space(c.get("date"))
    return (f"№ {no}" + (f" от {date}" if date else "")) if no else ""


_DAY_RX = r"\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2}"
_TERM_END_RX = re.compile(rf"(?<![а-яё])(?:до|по)\s+({_DAY_RX})\b", re.I)


def _contract_expired(term, day: _dt.date | None) -> _dt.date | None:
    """Дата окончания договора, если она раньше даты документа day; иначе
    None. Окончание — из срока «до|по ДД.ММ.ГГГГ» (или ГГГГ-ММ-ДД; дат
    окончания несколько — например, продлён допсоглашением, — последняя),
    либо срок — одна дата; как записано в базе. None — срок не распознан,
    даты документа нет или договор продлевается (parsers/waste_contracts
    дописывает «, с пролонгацией»; «продлевается», «продлён», «с
    возможностью продления» — окончание тогда не последнее): истёкший
    договор делает документ черновиком (_expired_reasons), сомнение — не
    повод."""
    s = _space(term)
    if not s or day is None:
        return None
    raws = _TERM_END_RX.findall(s) or ([s] if re.fullmatch(_DAY_RX, s) else [])
    ends = [_parse_day(raw if "-" in raw else ".".join(p.zfill(2) for p in raw.split(".")))
            for raw in raws]
    if not ends or None in ends:
        return None


    renewal = re.search(r"пролонг|продл", s, re.I)
    negated = re.search(
        r"\b(?:без\s+(?:права\s+|возможности\s+|автоматической\s+)?|не\s+)"
        r"(?:продл|пролонг)|\b(?:продл\w*|пролонг\w*)\s+(?:нет|исключ[её]н|"
        r"невозмож|запрещ[её]н|отмен[её]н|отсутств|"
        r"не\s+(?:предусмотр|произвед|допуск|осуществ|состоял|разреш))", s, re.I)
    if negated:


        original = [d for m, d in zip(_TERM_END_RX.finditer(s), ends)
                    if m.end() <= negated.start()]
        if original:
            ends = original
    if renewal and not negated and len(ends) == 1:


        if not _TERM_END_RX.search(s, renewal.end()):
            return None
    end = max(ends)
    return end if end < day else None


def _license(text) -> str:
    """Лицензия как в источнике; номер без знака («1303 от 15 февраля 2021» из
    сноски ООС) — с «№»."""
    s = _space(text)
    if s and s[0].isdigit() and "№" not in s:
        return "№ " + s
    return s


def _kind_fits(kind: str, kinds: set[str]) -> bool:
    """Цель kind входит в цели записи (акта, сноски ООС, предмета договора);
    «размещение» без уточнения согласуется с хранением и захоронением (в обе
    стороны: ООС «размещение» — акт «захоронение»)."""
    if kind in kinds:
        return True
    if kind in _PLACE and "placement" in kinds:
        return True
    return kind == "placement" and bool(kinds & {"storage", "burial"})


def _contract_fits(c: dict, kind: str) -> bool:
    """Договор подходит к цели передачи: предмет договора не называет только
    другие цели (договор захоронения на ГРОРО — не договор на утилизацию);
    предмет без распознанных целей противоречия не даёт."""
    if not kind:
        return True
    ks = op_kinds(c.get("subject"))
    return not ks or _kind_fits(kind, ks)


def _receivers(ow: dict, acts: list, recv_extra: list[dict], ours: list[dict],
               foreign: list[dict], kind: str = "") -> tuple[list[dict], list[dict]]:
    """(получатели, отклонённые) для принятой цели передачи kind.

    Получатель — по сноске ООС (если цели ООС не расходятся с принятой) и по
    справкам-актам, операция которых совпадает с целью или неоднозначна и
    содержит её; акт без операции (или с нераспознанной: «передача на
    рекультивацию») противоречия не даёт — получатель остаётся с пометкой
    op_unknown (gap «сверьте»). Получатель акта с другой операцией
    («захоронение» у полигона при цели «утилизация» по ООС) в таблицу не идёт
    — отклонённые с их операциями уходят в пометку (ревью W3 № 3: полигон
    печатался получателем на утилизацию с договором захоронения на ГРОРО).
    Цель не определена — все получатели (в таблицы 7.2/7.5 отход не идёт).
    Одна организация в разном написании — одна запись; лицензия и ИНН —
    откуда есть; договор — наш с ЭТИМ получателем и подходящий по предмету
    (графы 9–10 прил. 7/11 — у каждого получателя свой), чужой — для gap."""
    out: list[dict] = []

    def find(name):
        return next((x for x in out if _same_org(x["name"], name)), None)

    def add(name, lic="", inn="", src="", op_unknown=False):
        name = _space(name)
        if not name:
            return
        lic, inn = _license(lic), _digits(inn)
        x = find(name)
        if x:
            x["license"] = x["license"] or lic
            x["inn"] = x["inn"] or inn
            if src and src not in x["src"]:
                x["src"].append(src)
            x["op_unknown"] = x["op_unknown"] and op_unknown
            return
        out.append({"name": name, "license": lic, "inn": inn, "src": [src] if src else [],
                    "op_unknown": op_unknown})

    def fits(op) -> str:
        if not kind:
            return "yes"
        ks = op_kinds(op)
        if not ks:
            return "unknown"
        return "yes" if _kind_fits(kind, ks) else "no"

    oos_k = op_kinds(ow.get("handling"))
    if not kind or not oos_k or _kind_fits(kind, oos_k):
        add(ow.get("receiver"), ow.get("license"), "", "ООС")
    recs = [(getattr(a, "receiver", ""), getattr(a, "license", ""),
             getattr(a, "receiver_inn", ""), getattr(a, "operation", "")) for a in acts]
    recs += [(x.get("receiver"), x.get("license"), x.get("inn"), x.get("operation"))
             for x in recv_extra]
    rejected = []
    for name, lic, inn, op in recs:
        f = fits(op)
        if f == "no":
            rejected.append((_space(name), _space(op)))
        else:
            add(name, lic, inn, "акт", op_unknown=(f == "unknown"))
    dropped: list[dict] = []
    for name, op in rejected:
        if not name or find(name):
            continue
        d = next((d for d in dropped if _same_org(d["name"], name)), None)
        if d is None:
            dropped.append({"name": name, "ops": [op] if op else []})
        elif op and op not in d["ops"]:
            d["ops"].append(op)
    for x in out:
        cands = [c for c in ours if _same_org(c.get("counterparty") or c.get("receiver"),
                                              x["name"])]
        c = next((c for c in cands if _contract_fits(c, kind)), None)
        x["contract"] = contract_label(c) if c else ""
        x["term"] = _space(c.get("term")) if c else ""
        x["groro"] = _space(c.get("groro")) if c else ""




        x["role"] = _space(c.get("role")) if c else ""
        x["address"] = _space(c.get("address") or c.get("counterparty_address")) if c else ""
        x["unfit"] = [contract_label(cc) for cc in cands
                      if not _contract_fits(cc, kind) and contract_label(cc)]
        if c:
            x["inn"] = x["inn"] or _digits(c.get("inn"))
            x["license"] = x["license"] or _license(c.get("license"))
        fc = next((c for c in foreign if _same_org(c.get("counterparty") or c.get("receiver"),
                                                   x["name"])), None)
        x["foreign"] = (f"договор {contract_label(fc) or 'без номера'}: "
                        f"{_space(fc.get('foreign_customer'))}") if fc else ""
    return out, dropped


_PLACE_RX = re.compile(r"размещени|захоронени|ГРОРО", re.I)


def _excerpt(text, limit: int = 320) -> str:
    """Цитата для пометки: целиком, длинная — до границы слова с «…»."""
    s = _quote(text)
    if len(s) <= limit:
        return s
    return s[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _sentence_with(text, rx) -> str:
    """Предложение цитаты, в котором есть rx (описание МВНО), без точки."""
    for part in re.split(r"(?<=[.!?…])\s+", _quote(text)):
        if rx.search(part):
            return part.strip().rstrip(".")
    return ""


def _sources_phrase(rs: list[dict]) -> str:
    """«графе «Цели накопления» проектной документации» / «справкам-актам» /
    «данным учёта движения отходов» / «исходным данным» — откуда цели."""
    srcs = {r["plan"]["source"] for r in rs}
    if srcs == {"oos"}:
        return "графе «Цели накопления» проектной документации"
    return _sources_words(rs)


def _contract_gaps(ctx: ReportContext, data: list[dict], ed228: bool = False) -> list[str]:
    """Наши договоры, не привязанные ни к одному получателю проекта (у
    перевозчика — свой текст: получатели и цели в договоре не названы), и
    конфликт «размещение»: описания МВНО или предмет договоров говорят о
    размещении, а по целям передачи все отходы — в 7.2 (ревью W3 № 7: договор
    перевозчика № N/26 с передачей на объекты ГРОРО и «Вывоз и
    размещение…» МВНО № 1, 3 выпадали молча). Печатать ли договор перевозчика
    — решение эколога (эталон: не печатается)."""
    out: list[str] = []
    used = {x["contract"] for r in data for x in r["plan"]["receivers"] if x.get("contract")}
    ours = our_contracts(ctx)
    for c in ours:
        lbl = contract_label(c)
        if not lbl or lbl in used:
            continue
        who = _space(c.get("counterparty") or c.get("receiver")) or "контрагент не указан"
        role = _space(c.get("role"))
        subj = _excerpt(c.get("subject"))
        if re.search(r"перевоз|транспорт", role, re.I):
            out.append(f"договор с перевозчиком {lbl} ({who}): получатели отходов и цели "
                       f"передачи в нём не названы" + (f"; предмет — «{subj}»" if subj else "")
                       + " — сверьте с целями накопления проектной документации; в ПНООЛР "
                         "договор не указан ("
                       + ("графы 11–13 прил. 6" if ed228 else "графы 8–10 прил. 7 и 11")
                       + " — договор с получателем)")
        else:
            out.append(f"договор {lbl} ({who}" + (f", {role}" if role else "") + "): ни к одному "
                       "отходу проекта не привязан (получатель не назван для принятой цели "
                       "передачи) — в ПНООЛР не указан, сверьте")
    known = [r for r in data if r["plan"]["kind"]]
    if known and not any(r["plan"]["kind"] in _PLACE for r in known):
        hints = []
        for n, s in enumerate(accumulation_sites(ctx), start=1):
            sent = _sentence_with(s.get("description") or s.get("name"), _PLACE_RX)
            if sent:
                hints.append(f"МВНО № {_site_no(s, n)}: «{sent}»")
        for c in ours:
            if _PLACE_RX.search(str(c.get("subject") or "")):
                hints.append(f"договор {contract_label(c) or 'без номера'} ("
                             f"{_space(c.get('counterparty') or c.get('receiver'))}): передача "
                             f"на объекты размещения отходов")
        if hints:
            out.append("в исходных данных упоминается размещение отходов (" + "; ".join(hints)
                       + f"), а по {_sources_phrase(known)} все отходы передаются для "
                         "обработки, утилизации, обезвреживания — "
                       + ("в подразделе 4.3 нет передачи для размещения" if ed228 else
                          "подраздел 7.5 пуст")
                       + "; сверьте цели передачи по проектной документации и договорам")
    return out


def receiver_text(x: dict, address: bool = True) -> str:
    """Графа 8 прил. 7/11 № 1021 («Наименование (ФИО ИП), место нахождения
    получателя, ИНН») и графа 11 прил. 6 № 228: наименование, место
    нахождения — адрес из договора (extra.waste_contracts[].address /
    counterparty_address, ввод эколога; разбор договоров его не выделяет),
    ИНН; лицензия — сведения сносок ООС и справок-актов. address=False —
    без адреса (графа 11 прил. 6 № 228 адреса не требует, кроме оператора
    по исключению п. 16 3), 18 3))."""
    return x["name"] + (f", {x['address']}" if address and x.get("address") else "") + \
        (f", ИНН {x['inn']}" if x.get("inn") else "") + \
        (f", лицензия {x['license']}" if x.get("license") else "")



_MOVE_FIELDS = (("processing", "transferred_processing"), ("util", "transferred_util"),
                ("neutral", "transferred_neutral"), ("storage", "transferred_storage"),
                ("burial", "transferred_burial"))
_TO = {"processing": "на обработку", "util": "на утилизацию", "neutral": "на обезвреживание",
       "storage": "на хранение", "burial": "на захоронение", "placement": "на размещение"}


def movement(flows) -> dict[str, Decimal]:
    """Передано другим лицам по данным учёта движения отходов: {цель: т} по
    ненулевым графам transferred_* (2-ТП, журнал учёта; «передано всего»
    без разбивки цели не даёт). rows() передаёт сюда движение только отхода
    без справок-актов: при актах эти графы — свёртка самих актов
    (waste_agg.apply_acts), а не отдельный источник."""
    out: dict[str, Decimal] = {}
    for w in flows:
        for kind, field in _MOVE_FIELDS:
            d = _dec(getattr(w, field, None))
            if d:
                out[kind] = out.get(kind, Decimal(0)) + d
    return out


def _plan(ow: dict, acts: list, recv_extra: list[dict], ours: list[dict],
          foreign: list[dict], mov: dict | None = None, other: dict | None = None,
          subs: tuple[str, str] = ("7.2", "7.5")) -> dict:
    """Планируемое обращение с отходом. Цель передачи (kind): графа «Цели
    накопления» ООС (source «oos»), иначе однозначная операция справок-актов
    («acts»), иначе единственная ненулевая графа «передано …» учёта движения
    отходов («movement», ревью W3 № 6: котельная с «передано на захоронение
    12,5 т» без ООС и актов получала «цель не определена»); несколько целей
    в источнике — неоднозначно (why + gap). note — расхождения источников,
    неоднозначность («размещение/утилизация»), получатели актов, не
    совпавшие с целью; why — почему цель не определена; receivers —
    получатели для принятой цели (_receivers), dropped — отклонённые.
    other — строка ООС другой стадии (в норматив и цель не принята)."""
    from ecodoc.core.waste_agg import period_label
    oos_text = _space(ow.get("handling"))
    oos_k = op_kinds(oos_text)
    act_ops: list[tuple[str, str]] = []
    for a in acts:
        op = _space(getattr(a, "operation", ""))
        if op:
            try:
                per = period_label(a)
            except Exception:
                per = ""
            act_ops.append((op, per))
    act_k: set[str] = set()
    ambiguous = []
    for op, per in act_ops:
        k = op_kinds(op)
        if len(k) > 1:
            ambiguous.append((op, per))
        act_k |= k
    ops_txt = "; ".join(dict.fromkeys(f"«{op}»" + (f" ({per})" if per else "")
                                      for op, per in act_ops))
    mov = {k: v for k, v in (mov or {}).items() if v}
    mov_k = set(mov)
    mov_txt = "; ".join(f"передано {_TO[k]} — {_f(v)} т" for k, v in mov.items())
    mk = next(iter(mov_k)) if len(mov_k) == 1 else ""


    mov_ok = bool(mk) and all(not op_kinds(op) or _kind_fits(mk, op_kinds(op))
                              for op, _ in act_ops)
    kind, source, why = "", "", ""
    notes: list[str] = []
    if len(oos_k) == 1:
        kind, source = next(iter(oos_k)), "oos"
        if ambiguous:
            op, per = ambiguous[0]
            notes.append(f"в справке-акте{f' ({per})' if per else ''} операция «{op}» "
                         f"неоднозначна, по проектной документации — {oos_text}: в документе "
                         f"принято по проектной документации, уточните операцию в акте")
        elif act_k and not _kind_fits(kind, act_k):
            notes.append(f"по справкам-актам — {ops_txt}, по проектной документации — "
                         f"{oos_text}: в документе принято по проектной документации, сверьте")
        if mov_k and not _kind_fits(kind, mov_k):
            notes.append(f"по данным учёта движения отходов — {mov_txt}, по проектной "
                         f"документации — {oos_text}: в документе принято по проектной "
                         f"документации, сверьте")
    elif len(oos_k) > 1:
        if len(act_k) == 1 and act_k <= oos_k and not ambiguous:
            kind, source = next(iter(act_k)), "acts"
            notes.append(f"в проектной документации несколько целей («{oos_text}») — принята "
                         f"операция справок-актов")
        elif mov_ok and _kind_fits(mk, oos_k):
            kind, source = mk, "movement"
            notes.append(f"в проектной документации несколько целей («{oos_text}») — принята "
                         f"цель по данным учёта движения отходов ({mov_txt})")
        else:
            why = f"в проектной документации указано несколько целей («{oos_text}»)"
    elif len(act_k) == 1 and not ambiguous:
        kind, source = next(iter(act_k)), "acts"
        if mov_k and not _kind_fits(kind, mov_k):
            notes.append(f"по данным учёта движения отходов — {mov_txt}, по справкам-актам — "
                         f"{ops_txt}: в документе принято по справкам-актам, сверьте")
    elif mov_ok:
        kind, source = mk, "movement"
        if ambiguous:
            op, per = ambiguous[0]
            notes.append(f"в справке-акте{f' ({per})' if per else ''} операция «{op}» "
                         f"неоднозначна — принята цель по данным учёта движения отходов "
                         f"({mov_txt}), уточните операцию в акте")
        elif act_ops:
            notes.append(f"операция справки-акта не распознана ({ops_txt}) — принята цель по "
                         f"данным учёта движения отходов ({mov_txt})")
    elif ambiguous:
        op, per = ambiguous[0]
        why = f"в справке-акте{f' ({per})' if per else ''} операция «{op}» неоднозначна"
    elif len(act_k) > 1:
        why = f"по справкам-актам несколько операций ({ops_txt})"
    elif act_ops and mk:
        why = (f"по справкам-актам — {ops_txt}, по данным учёта движения отходов — {mov_txt}: "
               f"источники расходятся")
    elif act_ops:
        why = f"операция справки-акта не распознана ({ops_txt})"
    elif len(mov_k) > 1:
        why = f"по данным учёта движения отходы переданы на несколько целей ({mov_txt})"
    elif oos_text:
        why = f"цель накопления в проектной документации не распознана («{oos_text}»)"
    else:
        why = ("нет ни цели накопления в проектной документации, ни операции в справках-актах, "
               "ни передачи по целям в данных учёта движения отходов")
    if why and other and _space(other.get("handling")):
        why += (f" (цель накопления «{_space(other['handling'])}» в проектной документации есть "
                f"только для стадии «{_norm_stage(other.get('stage'))}»)")
    receivers, dropped = _receivers(ow, acts, recv_extra, ours, foreign, kind)
    if kind and dropped:

        sub = subs[0] if kind in _TRANSFER else subs[1]
        notes.append("получатель по справкам-актам " + "; ".join(
            d["name"] + (f" (операция {', '.join('«' + o + '»' for o in d['ops'])})"
                         if d["ops"] else "") for d in dropped)
            + f" — цель не совпадает с принятой ({OP_NAMES[kind]}): в подраздел {sub} не включён")
    unknown_op = [x["name"] for x in receivers if x.get("op_unknown")]
    if kind and unknown_op:
        notes.append(f"в справках-актах операция не указана или не распознана — получатель "
                     f"{'; '.join(unknown_op)} принят по цели «{OP_NAMES[kind]}», сверьте")
    for x in receivers:
        if kind and x.get("unfit"):
            notes.append(f"договор {', '.join(x['unfit'])} с {x['name']} по предмету не "
                         f"подходит к цели «{OP_NAMES[kind]}» — в графу договора не включён")
    return {"kind": kind, "source": source, "note": "; ".join(notes), "why": why,
            "oos_text": oos_text, "act_ops": [op for op, _ in act_ops], "movement": mov,
            "receivers": receivers, "dropped": dropped}


def plan_text(r: dict) -> str:
    """«передача на обработку: региональный оператор» — для
    таблицы раздела 2 и расчётной части; цель не определена — «—»."""
    p = r["plan"]
    recs = "; ".join(x["name"] for x in p["receivers"])
    if not p["kind"]:
        return f"передача: {recs}" if recs else NA
    acc = {"processing": "обработку", "util": "утилизацию", "neutral": "обезвреживание",
           "storage": "хранение", "burial": "захоронение", "placement": "размещение"}
    return f"передача на {acc[p['kind']]}" + (f": {recs}" if recs else "")





def accumulation_sites(ctx: ReportContext) -> list[dict]:
    """МВНО из базы (extra.accumulation_sites): стадия площадки выбрана — её
    места и места без стадии; «все» — все; не выбрана (действующий объект
    без признаков стройки) — без мест стадии «строительство» (контейнер «на
    период реконструкции» заводу не место накопления; как у инвентаризации
    отходов)."""
    sites = [s for s in (_extra(ctx).get("accumulation_sites") or []) if isinstance(s, dict)]
    try:
        from ecodoc.core import sanitize_sources as ss
        stage = ss.site_stage(ctx)
        if stage == ss.STAGE_ALL:
            return sites
        if stage:
            return [s for s in sites
                    if not _norm_stage(s.get("stage")) or _norm_stage(s.get("stage")) == stage]
        return [s for s in sites if _norm_stage(s.get("stage")) != ss.STAGE_BUILD]
    except Exception:
        return sites


def _site_has(s: dict, r: dict) -> bool:
    """МВНО s привязано к отходу r: по коду ФККО, у записи без кода — по
    наименованию."""
    from ecodoc.core.waste_agg import norm_fkko
    for w in s.get("wastes") or []:
        if not isinstance(w, dict):
            continue
        code = norm_fkko(w.get("fkko"))
        if code and r.get("fkko") and code == r["fkko"]:
            return True
        name = _space(w.get("name")).lower()
        if not code and name and name == _space(r.get("name")).lower():
            return True
    return False


def _site_no(s: dict, n: int) -> str:
    return _space(s.get("number")) or str(n)


def _site_kind(s: dict) -> str:
    k = _quote(s.get("kind"))
    return (k[:1].upper() + k[1:]) if k else ""


_SENTENCE_END = re.compile(r"[.!?…](?=\s+[А-ЯЁA-Z«\"])")


def _site_description(s: dict) -> str:
    """Назначение и устройство МВНО — цитата проектной документации (6.0 →
    6,0), без точки в конце. Описание, обрезанное при разборе ООС (в базе —
    до 300 знаков: «…по договору со специализированной/лицензир», раздел ООС
    объекта А), — до последнего целого предложения, оборванное слово в
    документ не идёт."""
    text = _quote(s.get("description") or s.get("name"))
    if not text:
        return ""
    if len(text) >= 280 and not re.search(r"[.!?…;»\")]$", text):
        ends = [m.end() for m in _SENTENCE_END.finditer(text)]
        text = text[:ends[-1]] if ends else text + "…"
    text = text.rstrip(".").strip()
    return text[:1].upper() + text[1:]





_REQ_FIELDS = ("name", "short_name", "inn", "kpp", "ogrn", "okpo", "okved", "address",
               "director_name", "phone", "email")


def _requisites(ctx: ReportContext) -> dict:
    """Карточка организации глазами стража (одна выборка requisites_problems
    на документ): view — значения для печати (поле с блокирующей записью —
    «чужое», расхождение с выпиской НВОС / карточкой реквизитов, «не сверено»
    в режиме draft — и заглушка: пусто, в документе прочерк, как у программы
    ПЭК; наименование печатается всегда — без него титул нечитаем, а
    документ и так ЧЕРНОВИК_); hidden / hidden_kind / hidden_label /
    hidden_value — что скрыто, почему («чужое» / «расходится» / «не сверено» /
    «заглушка») и что было в карточке (для _hidden_gap); blocked — причины,
    по которым чистовик не выпускается; gaps — строки как у
    org_guard.requisite_gaps, кроме напоминаний «не сверено»; notes — эти
    напоминания (org_guard.is_reminder: запись check='unverified', чистовик
    не блокирует; канал notes, как у заявки НВОС, плана НМУ, письма ТУ, —
    В-043). В режиме org_guard.unverified_mode = 'draft' такая запись
    блокирующая — она строка gaps, не напоминание. Сбой стража —
    не «проблем нет» (ЗБ-55), а блокирующая запись check='error'
    (org_guard.checked_problems): документ только ЧЕРНОВИК_, причина в gaps."""
    org = ctx.organization
    from ecodoc.core import org_guard
    from ecodoc.development.pek_program import blocked_fields
    probs = org_guard.checked_problems(ctx)




    blocked_set = blocked_fields(probs)
    view = {f: _space(getattr(org, f, "")) for f in _REQ_FIELDS}
    hidden: dict[str, str] = {}
    kinds: dict[str, str] = {}
    labels: dict[str, str] = {}
    values: dict[str, str] = {}
    for p in probs:
        f, sev, check = p.get("field"), p.get("severity"), p.get("check")
        placeholder = sev == "пусто" and check == "placeholder"
        if ((p.get("blocking") and f in blocked_set) or placeholder) and f in view \
                and f != "name" and view[f]:
            hidden[f] = str(p.get("reason") or "")
            kinds[f] = ("заглушка" if placeholder else "не сверено" if check == "unverified"
                        else str(sev or ""))
            labels[f] = str(p.get("label") or f)
            values[f] = view[f]
            view[f] = ""
    blocked = [f"{p['label']} {p['value']}: {p['reason']}".replace("  ", " ")
               for p in probs if p.get("blocking")]


    lines = org_guard.gap_lines([p for p in probs if not org_guard.is_reminder(p)])
    notes = list(dict.fromkeys(org_guard.reminder_lines(probs)))
    return {"view": view, "hidden": hidden, "blocked": blocked, "gaps": lines, "notes": notes,
            "hidden_kind": kinds, "hidden_label": labels, "hidden_value": values}


_HIDDEN_WORDS = {"чужое": "чужое значение (документ другого лица)",
                 "расходится": "расходится с выпиской НВОС / карточкой реквизитов",
                 "не сверено": "не сверено с выпиской / документом организации",
                 "заглушка": "заглушка вместо значения"}


def _hidden_gap(req: dict) -> str:
    """ЭКО.DOC."""
    parts = []
    for field, kind in (req.get("hidden_kind") or {}).items():
        label = (req.get("hidden_label") or {}).get(field) or field
        value = (req.get("hidden_value") or {}).get(field, "")
        parts.append(f"{label} — {_HIDDEN_WORDS.get(kind, kind)}"
                     + (f" (в карточке {value})" if value and kind != "заглушка" else ""))
    if not parts:
        return ""
    return ("реквизиты организации в документе не напечатаны (прочерк): " + "; ".join(parts)
            + " — подтвердите значения документом организации (выписка НВОС с реквизитами "
              "заявителя, карточка реквизитов, выписка ЕГРЮЛ) либо исправьте карточку организации")


def _head_title(ctx: ReportContext) -> str:
    """Должность подписанта по данным (org_guard.head_title_for): ИП —
    «Индивидуальный предприниматель»; «Генеральный директор» — только у
    хозяйственного общества или по документу; пусто — не известна."""
    try:
        from ecodoc.core import org_guard
        return str(org_guard.head_title_for(ctx) or "")
    except Exception:
        return str(getattr(ctx.organization, "head_title", "") or "")


def _signer(ctx: ReportContext, req: dict) -> tuple[str, str]:
    """(«Фамилия И.О.», ФИО как в карточке): родительный падеж договора
    приводится к именительному (waste_passport.short_fio); у ИП без
    руководителя — ФИО из наименования. Скрытое стражем — пусто."""
    import copy
    org = ctx.organization
    fio = req["view"].get("director_name", "")
    if not fio and getattr(org, "is_individual", False):
        o = copy.copy(org)
        o.director_name = ""
        fio = _space(getattr(o, "head_fio", ""))
    if not fio:
        return "", ""
    try:
        from ecodoc.development.waste_passport import short_fio
        return (short_fio(fio) or fio), fio
    except Exception:
        return fio, fio


def _approval_fio(ctx: ReportContext, req: dict) -> tuple[str, str]:
    """Гриф с учётом подписанта филиала. Раздел о руководителе остаётся самостоятельным."""
    short, raw = _signer(ctx, req)
    branch = _approver.is_set(ctx)
    where = "в грифе ПНООЛР" if branch else "в грифе и разделе 1 ПНООЛР"
    printed, gap = _approver.head_fio(ctx, where, raw)


    return (printed if branch or gap else short), gap


def _org_short(ctx: ReportContext, req: dict | None = None) -> str:
    """Сокращённое наименование с ОПФ («ООО «Условная»», СР-ЗАЯВ З8).

    req — карточка _requisites: краткое наименование берётся из её view, и
    скрытое стражем («чужое», расходится, «не сверено» в режиме draft,
    заглушка) не печатается — имя строится по полному наименованию
    (org_display без краткого), как у организации без краткого (ревью ЗП-1
    W3 № 1: пробел говорил «прочерк», а введение, гриф и раздел 1 печатали
    чужое краткое)."""
    org = ctx.organization
    name = _space(org.name)
    short = _space(req["view"].get("short_name", "")) if req is not None \
        else _space(org.short_name)
    try:
        from types import SimpleNamespace
        from ecodoc.core.sanitize_records import org_display, short_name_with_opf
        if short:
            s = short_name_with_opf(name, short, org.inn)
            if s:
                return s
        return org_display(SimpleNamespace(name=name, short_name="")) or name
    except Exception:
        return short or name


def _approval_lines(ctx: ReportContext, req: dict, draft: bool, year: int) -> list[str]:
    """Гриф по прил. 1 приказа № 1021 (по № 228 образца титула нет — тот же
    гриф по умолчанию программы): «УТВЕРЖДАЮ», руководитель ЮЛ (должность
    по данным; неизвестна — «Руководитель» и gap) с организацией или
    индивидуальный предприниматель (без дубля наименования), подпись
    «Фамилия И.О.», дата. Подписант филиала / подразделения extra.approver
    (core/approver, В-015 п. 1 «б») — его должность построчно и ФИО, как
    введены; руководитель юрлица тогда в грифе не печатается."""
    org = ctx.organization
    ip = bool(getattr(org, "is_individual", False))
    ap = _approver.approver(ctx)
    short, _ = _approval_fio(ctx, req)
    if ap is not None:
        lines = ["УТВЕРЖДАЮ"]
        lines += ap["lines"] or [_mark(f"должность подписанта филиала ({_approver.POSITION_PLACE})", draft)
                                 or "____________"]
        if ap["basis_line"]:
            lines.append(ap["basis_line"])
        lines.append(f"____________ {short or _mark(f'ФИО подписанта филиала ({_approver.FIO_PLACE})', draft)}"
                     .rstrip())
        lines.append(f"«___» __________ {year} г.")
        return lines
    title = _head_title(ctx)
    lines = ["УТВЕРЖДАЮ"]
    if ip:
        lines.append(title or IP_TITLE)
    else:
        lines.append(title or _mark("должность руководителя", draft) or "Руководитель")
        name = _org_short(ctx, req) if "name" not in req["hidden"] else ""
        if name:
            lines.append(name)
    sign = "____________"
    if short:
        lines.append(f"{sign} {short}")
    else:
        lines.append(f"{sign} {_mark('ФИО руководителя', True)}" if draft else sign)
    lines.append(f"«___» __________ {year} г.")
    return lines


def _person(value) -> str:
    """Ответственный из базы строкой: «должность ФИО» или как записано."""
    if isinstance(value, dict):
        return _space(" ".join(str(value.get(k) or "") for k in ("position", "name")))
    return _space(value)


def _responsible(ctx: ReportContext) -> str:
    """Лицо, ответственное за обращение с отходами (п. 16): extra.waste_responsible."""
    return _person(_extra(ctx).get("waste_responsible"))


def _pek_responsible(ctx: ReportContext) -> str:
    pek = _extra(ctx).get("pek")
    return _person(pek.get("responsible")) if isinstance(pek, dict) else ""


def _executor(ctx: ReportContext) -> str:
    """Ответственный исполнитель проекта (титул, прил. 1): extra.pnoolr.executor;
    не задан — пустая строка подписи (не подставляется ни руководитель, ни
    ответственный за ПЭК)."""
    cfg = _extra(ctx).get("pnoolr")
    return _person(cfg.get("executor")) if isinstance(cfg, dict) else ""


def _city(ctx: ReportContext) -> str:
    """Населённый пункт для титула: из адреса объекта, иначе организации."""
    try:
        from ecodoc.reports.pek.report import _city_of
    except Exception:
        return ""
    return _city_of(_object_address(ctx, cadastral=False)) or ""


def _extract_for(ctx: ReportContext, o) -> dict:
    """Выписка из реестра объектов НВОС по коду объекта, пусто — нет."""
    extra = _extra(ctx)
    code = _space(getattr(o, "code", "")) if o else ""
    by_code = extra.get("nvos_extracts") if isinstance(extra.get("nvos_extracts"), dict) else {}
    rec = by_code.get(code) if code else None
    if isinstance(rec, dict):
        return rec
    lead = extra.get("nvos_extract")
    if isinstance(lead, dict) and code and code in (lead.get("codes") or []):
        return lead
    return {}


def _okved_text(ctx: ReportContext, okved: str) -> str:
    """«41.20 Строительство жилых и нежилых зданий» — расшифровка из выписки
    НВОС, если код тот же; иначе код как есть."""
    okved = _space(okved)
    if not okved:
        return ""
    ext = _extract_for(ctx, _main_object(ctx))
    if ext and _space(ext.get("okved")) == okved and ext.get("okved_name"):
        return f"{okved} {_space(ext['okved_name'])}"
    return okved






def calc_rows(ctx: ReportContext) -> dict[str, dict]:
    """fkko → {t, m3, stage, name, lines:[строки расчёта с формулой]}.

    Берём только те отходы, для которых есть исходные данные и формула
    (oos_waste_calc); всё, что ООС добавляет в сводку «как есть» из базы,
    здесь не считается расчётом."""
    from ecodoc.core.waste_agg import norm_fkko
    try:
        from ecodoc.development import oos
        cw = oos.construction_wastes(ctx)
        ow = oos.operation_wastes(ctx)
    except Exception:
        return {}
    out: dict[str, dict] = {}



    selected = _site_stage(ctx) or "эксплуатация"

    def add(fkko, name, stage, t, m3, line):
        code = norm_fkko(fkko)
        if not code or not t or stage != selected:
            return
        r = out.setdefault(code, {"t": 0.0, "m3": 0.0, "stage": stage, "name": name,
                                  "lines": []})
        r["t"] += float(t)
        r["m3"] += float(m3 or 0)
        r["lines"].append(line)

    for r in cw.get("tko") or []:
        add("73310001724", "Мусор от офисных и бытовых помещений организаций "
            "несортированный (исключая крупногабаритный)", "строительство", r["t"], r["m3"],
            f"{r['label']}: М = {r['people']} чел. × {_f(r['norm'])} м³/год × "
            f"{r['months']}/12 мес = {_f(r['m3'])} м³; × ρ = {_f(r['density'])} т/м³ "
            f"= {_f(r['t'])} т")
    c = cw.get("cesspool")
    if c:
        add("73210001304", "Отходы (осадки) из выгребных ям", "строительство", c["t"], c["m3"],
            f"М = {c['people']} чел. × {c['shifts']} смен × {_f(c['norm'])} л/(чел.·смену) "
            f"/ 1000 = {_f(c['m3'])} м³; × ρ = {_f(c['density'])} т/м³ = {_f(c['t'])} т")
    for r in cw.get("wheel") or []:
        add("72310101394", "Осадок (шлам) механической очистки нефтесодержащих сточных "
            "вод, содержащий нефтепродукты в количестве менее 15 %, обводненный",
            "строительство", r["t"], r["m3"],
            f"{r['label']}: Q = (C₁ − C₂) · q · 10⁻⁶ · P / (1 − B/100) = "
            f"({_f(r['c1'])} − {_f(r['c2'])}) × {_f(r['q'])} м³/сут × 10⁻⁶ × {r['days']} сут "
            f"/ (1 − {_f(r['humidity'])}/100) = {_f(r['t'])} т")
    for r in cw.get("materials") or []:
        if r.get("note") or not r.get("fkko"):
            continue
        if r["unit"] == "т":
            line = (f"{r['material']}: М = {_f(r['qty'])} т × {_f(r['pct'])} % / 100 = "
                    f"{_f(r['t'])} т ({_f(r['m3'])} м³ при ρ = {_f(r['density'])} т/м³)")
        else:
            line = (f"{r['material']}: V = {_f(r['qty'])} {r['unit']} × {_f(r['pct'])} % / 100 "
                    f"= {_f(r['m3'])} м³; М = V × ρ = {_f(r['m3'])} × {_f(r['density'])} "
                    f"= {_f(r['t'])} т")
        add(r["fkko"], r["waste_name"], "строительство", r["t"], r["m3"], line)
    e = cw.get("electrodes")
    if e:
        add("91910001205", "Остатки и огарки стальных сварочных электродов", "строительство",
            e["t"], e["m3"], f"М = {_f(e['total'])} т электродов × {_f(e['pct'])} % / 100 = "
                             f"{_f(e['t'])} т ({_f(e['m3'])} м³ при ρ = {_f(e['density'])} т/м³)")
    s = cw.get("soil")
    if s:
        add("81110001495", "Грунт, образовавшийся при проведении землеройных работ, не "
            "загрязненный опасными веществами", "строительство", s["t"], s["m3"],
            f"М = V × ρ = {_f(s['m3'])} м³ × {_f(s['density'])} т/м³ = {_f(s['t'])} т")
    for r in ow.get("norm") or []:
        if r.get("note") or not r.get("fkko"):
            continue
        add(r["fkko"], r["name"], "эксплуатация", r["t"], r["m3"],
            f"М = {_f(r['count'])} {r['count_unit'] or 'ед.'} × {_f(r['norm'])} "
            f"{r['norm_unit']}/год"
            + (f" × ρ = {_f(r['density'])} т/м³" if r["norm_unit"] == "м3" else "")
            + f" = {_f(r['t'])} т ({_f(r['m3'])} м³)")
    for r in ow.get("lamps") or []:
        if not r.get("t"):
            continue
        add("48241100525", "Лампы накаливания, утратившие потребительские свойства",
            "эксплуатация", r["t"], r["m3"],
            f"{r['name']}: N = {_f(r['count'])} шт. × {_f(r['hours'])} ч/год / "
            f"{_f(r['life_h'])} ч = {_f(r['replaced'])} шт.; × {_f(r['mass_kg'])} кг / 1000 "
            f"= {_f(r['t'])} т")
    return out





def _perimeter(ctx: ReportContext) -> list[dict]:
    """Перечень — отходы стадии площадки, как раздел IV программы ПЭК и
    инвентаризация отходов (СР-ЗАЯВ П1/И1): отходы ООС другой стадии без
    факта не входят (pek_program.rows_waste поверх waste_inventory.collect)."""
    try:
        from ecodoc.development.pek_program import rows_waste
        return list(rows_waste(ctx))
    except Exception:
        from ecodoc.development.waste_inventory import collect
        return collect(ctx)


_STAT_PLACE = "ОТХОДЫ → Статистический метод ПНООЛР"


def _stat_number(value) -> Decimal | None:
    """Числовые ячейки истории. Явный ноль отличается от пустой графы."""
    if isinstance(value, bool):
        return None
    raw = str(value).strip().replace(",", ".")
    if len(raw) > 80 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", raw):
        return None
    d = _dec(raw)

    if d is None or not d.is_finite() or not -100 <= d.adjusted() <= 20:
        return None
    if len(d.normalize().as_tuple().digits) > 15:
        return None
    return d


def _stat_unit(value) -> str:
    """Единица количества, без неявного пересчёта кг в т, м² в м³ или лет в месяцы."""
    if not isinstance(value, str):
        return ""
    s = _space(value).rstrip(".")
    s = {"м3": "м³", "м^3": "м³", "куб. м": "м³", "м2": "м²", "м^2": "м²",
         "кв. м": "м²", "тонна": "т", "тонны": "т", "тонн": "т", "штук": "шт"}.get(s, s)
    if not re.fullmatch(r"[а-яёa-z][а-яёa-z0-9 .·²³-]{0,28}", s, re.I):
        return ""
    if re.search(r"\b(?:год|годов|год[ау]|месяц|сутки|нет|единица|неизвестно|nan|inf)\b", s, re.I):
        return ""
    return s


def _stat_text(value) -> str:
    if not isinstance(value, str):
        return ""
    text = _space(value)
    if len(text) > 32767 or any(ord(char) < 32 for char in text):
        return ""
    return text if re.search(r"[a-zа-яё0-9]", text, re.I) and text.lower() not in (
        "нет", "нет данных", "не указано", "неизвестно", "0") else ""


def _stat_entries(ctx: ReportContext, key: str = "statistics") -> tuple[dict, list[str]]:
    """Один набор фактов на нормализованный ФККО. Не теряем строки без ключа."""
    from ecodoc.core.waste_agg import norm_fkko
    raw = _mu_cfg(ctx).get(key)
    title = "планов по годам" if key == "plans" else "истории"
    groups, problems = {}, []
    if raw is None:
        return groups, problems
    if not isinstance(raw, list):
        return groups, [f"{_STAT_PLACE} — проверьте формат таблицы {title}"]
    for i, item in enumerate(raw, 1):
        if isinstance(item, dict) and all(v is None or str(v).strip() == "" for v in item.values()):
            continue
        code = _space(item.get("fkko")) if isinstance(item, dict) else ""
        if not re.fullmatch(r"[0-9 ]+", code) or len(norm_fkko(code)) != 11:
            problems.append(f"{_STAT_PLACE} — строка {i} таблицы {title}, укажите 11 цифр кода ФККО")
            continue
        groups.setdefault(norm_fkko(code), []).append((i, item))
    return groups, problems


def _annual_product(specific: Fraction | None, volume: Decimal | None,
                    problems: list[str]) -> float | None:
    if specific is None or volume is None:
        return None
    product = specific * Fraction(volume)
    if product and not Fraction(1, 10**100) <= product < 10**15:
        problems.append("результат вне диапазона точной выгрузки, проверьте порядок единиц")
        return None


    whole, remainder = divmod(product.numerator * 1000, product.denominator)
    thousandths = whole + (2 * remainder >= product.denominator)
    return thousandths / 1000 if thousandths else float(product)


def _annual_plans(entries: list, years: list[int], specific: Fraction | None, unit: str,
                  basis_name: str, conflict: bool) -> tuple[list[dict], list[str]]:
    """Одна строка на календарный год. Отсутствие плана не означает нулевой выпуск."""
    problems, indexed = [], {}
    if conflict:
        problems.append("одновременно заданы единый план и планы по годам, оставьте один вариант")
    for pos, item in entries:
        y = str(item.get("year", "")).strip()
        year = int(y) if re.fullmatch(r"[1-9][0-9]{3}", y) else None
        if not year:
            problems.append(f"план, строка {pos} — укажите год четырьмя цифрами")
        elif year not in years:
            problems.append(f"план на {year} год вне срока действия нормативов, проверьте даты")
        else:
            indexed.setdefault(year, []).append(item)
    rows = []
    for year in years:
        group = indexed.get(year, [])
        issues = []
        volume = annual = None
        source = ""
        if not group:
            issues.append("нет годового плана")
        elif len(group) > 1:
            issues.append("год повторяется, нужна одна плановая запись")
        else:
            item = group[0]
            volume = _stat_number(item.get("volume"))
            source = _stat_text(item.get("source"))
            if volume is None or volume < 0:
                issues.append("укажите плановый объём, нулевой выпуск введите явно")
                volume = None
            if not source:
                issues.append("укажите документ для планового объёма")
            if (_space(item.get("unit")) and _stat_unit(item.get("unit")) != unit
                    or _space(item.get("basis")) and _stat_text(item.get("basis")).casefold()
                    != basis_name.casefold()):
                issues.append("вид продукции или единица плана расходится с историей")
            if not issues and not conflict:
                annual = _annual_product(specific, volume, issues)
        problems.extend(f"план на {year} год — {issue}" for issue in issues)
        rows.append(dict(year=year, volume=volume, source=source, annual=annual, gaps=issues))
    if rows and all(row["volume"] == 0 for row in rows):
        problems.append("план нулевой на весь срок, проверьте применимость расчёта")
    return rows, problems


def _statistics(ctx: ReportContext, code: str, mu: dict, entries: list,
                reference: float | None, year_entries: list | None = None) -> dict:
    """Но = среднее по годам отношений массы образования к объёму. Го = Но × П.

    Общий годовой план допустим для одинаковой программы на весь срок. В массу
    образования не подставляются переданные по актам количества. Храним ориентир
    отдельно, даже если получен расчёт. Полнота источников влияет на статус.
    """
    day = _parse_day(_mu_cfg(ctx).get("approval_date"))
    ed228 = _ed228(mu)
    year_max = (day or _refdata.today()).year - int(ed228)
    period = norm_period(ctx)
    history, errors, checks = [], [], []
    units, bases, years, plan, sources = set(), {}, set(), set(), set()
    for i, item in entries:
        label = f"строка {i}"
        y = str(item.get("year", "")).strip()
        year = int(y) if re.fullmatch(r"[1-9][0-9]{3}", y) else None
        mass, volume = _stat_number(item.get("mass")), _stat_number(item.get("volume"))
        basis_name = _stat_text(item.get("basis"))
        unit = _stat_unit(item.get("unit"))
        src = _stat_text(item.get("source"))
        if year is None:
            errors.append(f"{label} — укажите год четырьмя цифрами")
        elif year > year_max:
            errors.append(f"{label} — {year} год за пределами расчёта, последний допустимый {year_max}")
        elif year in years:
            errors.append(f"{label} — {year} год повторяется, нужна одна итоговая запись за год")
        else:
            years.add(year)
        if mass is None or mass < 0:
            errors.append(f"{label} — укажите образование отхода в тоннах, ноль введите явно")
        if volume is None or volume <= 0:
            errors.append(f"{label} — объём сырья или продукции должен быть больше нуля")
        if unit:
            units.add(unit)
        else:
            errors.append(f"{label} — укажите единицу объёма сырья или продукции без периода")
        if basis_name:
            bases[basis_name.casefold()] = basis_name
        else:
            errors.append(f"{label} — укажите наименование сырья или продукции")
        if not src:
            checks.append(f"{label} — укажите документы об образовании отхода и объёме сырья или продукции")
        if item.get("plan_volume") is not None and str(item["plan_volume"]).strip():
            value = _stat_number(item["plan_volume"])
            if value is None or value <= 0:
                checks.append(f"{label} — годовой план должен быть больше нуля")
            else:
                plan.add(value)
        if src_plan := _stat_text(item.get("plan_source")):
            sources.add(src_plan)

        ratio = mass / volume if mass is not None and mass >= 0 and volume and volume > 0 else None
        history.append(dict(year=year, mass=mass, volume=volume, source=src, unit=unit,
                            basis=basis_name, specific=ratio))
    history.sort(key=lambda h: h["year"] or 0)
    if len(years) < 3:
        errors.append("нужны факты минимум за 3 года" +
                      (", предшествующих году разработки" if ed228 else " базового периода"))
    if years and max(years) - min(years) + 1 != len(years):
        errors.append("период с пропусками, нужны сведения за каждый год")
    if len(units) > 1 or len(bases) > 1:
        errors.append("по годам различаются единицы или вид сырья и продукции, приведите к общей базе")
    if not day:
        checks.append("укажите корректную дату утверждения ПНООЛР для проверки лет")
    elif (day >= _switch_day()) != ed228:
        checks.append("выбранная редакция Методических указаний расходится с датой утверждения")
    if not period["ok"]:
        checks.append("укажите начало и конец срока действия нормативов для расчёта по годам")
    elif day and period["end"] < day:
        checks.append("срок действия нормативов закончился до даты утверждения, сверьте годы")
    if not year_entries and len(plan) != 1:
        checks.append("укажите единый годовой план на весь срок" if not plan else
                      "планы различаются, нужен отдельный расчёт по годам")
    if not year_entries and len(sources) != 1:
        checks.append("укажите источник годового плана" if not sources else
                      "разные источники плана, укажите общее основание")

    deps = [d for d in (_extra(ctx).get("departments") or []) if isinstance(d, dict)
            and code in {_digits(c) for c in (d.get("wastes") or [])}]
    if len(deps) > 1:
        checks.append("нужен расчёт по каждому подразделению, представлен только итог объекта")
    specific = exact = annual = None
    planned = next(iter(plan)) if len(plan) == 1 else None
    plan_source = next(iter(sources)) if len(sources) == 1 else ""
    unit = next(iter(units)) if len(units) == 1 else ""
    basis_name = next(iter(bases.values())) if len(bases) == 1 else ""
    if not errors:


        exact = sum(Fraction(h["mass"]) / Fraction(h["volume"]) for h in history) / len(years)
        specific = Decimal(exact.numerator) / Decimal(exact.denominator)
        if specific == 0:
            checks.append("за все годы образование равно нулю, проверьте применимость расчёта")
    if year_entries:
        conflict = any(item.get(k) is not None and str(item[k]).strip()
                       for _, item in entries for k in ("plan_volume", "plan_source"))
        plans, issues = _annual_plans(year_entries, period["years"], exact or None, unit,
                                     basis_name, conflict)
        planned, plan_source = None, ""
        checks.extend(issues)
        if plans and not issues and all(y["annual"] is not None for y in plans):
            annual = max(y["annual"] for y in plans)
    else:
        annual = _annual_product(exact or None, planned, checks)
        plans = [dict(year=y, volume=planned, source=plan_source, annual=annual, gaps=[])
                 for y in period["years"]]
    problems = errors + checks
    return dict(history=history, unit=unit, basis=basis_name, plan_volume=planned,
                plan_source=plan_source, by_year=bool(year_entries), plans=plans,
                specific=specific, annual=annual, reference=reference, gaps=problems, ready=not problems)


def rows(ctx: ReportContext) -> list[dict]:
    """Расчётная таблица: норматив образования, метод, лимит и обращение по
    отходам (ключи waste_inventory.collect + свои).

    Норматив (norm): по типовой формуле (calc_rows, метод «unit»), иначе
    по показателям проектной документации ООС/ПНООЛР (pnorm — масса строки
    _oos_row: стадии площадки главнее, «project»), иначе по фактическому
    образованию («fact»): у действующего объекта — удельный норматив по
    истории × годовой план (statistics). Среднее по годам актов сохраняется
    как ориентир, у стройплощадки — масса по актам за период
    строительства (т/период — сумма, а не среднее за год); нет актов —
    образовано по движению (generated). Строка ООС ДРУГОЙ стадии при
    определённой стадии площадки в норматив не идёт. Стройка также не идёт
    в годовой норматив при неизвестной стадии (ревью W3 № 5: на стройке
    «2,1 т/период» из годовой строки эксплуатации) — other_stage, справочно
    в 4.N и gap. Принятые значения (norm, m3, limit) — округлённые так же,
    как печатаются (_q: итог = сумма показанных строк). Лимит (limit):
    размещено на собственных объектах (placed_*), иначе None. Свои ключи:
    unit (т/период у стройки, т/год), m3 / m3_calc (объём норматива; пересчёт
    по плотности ООС), nstage (стадия строки, давшей норматив), nsrc (строка
    ООС), other_stage ({value, stage, unit, src} — строка ООС другой стадии),
    act_codes (коды справок-актов, сведённые к этому отходу), plan (цель
    передачи и получатели — _plan; третий источник цели — графы «передано …»
    учёта движения), sites (МВНО, где накапливается отход), _oos (строка
    таблицы отходов ООС/ПНООЛР отхода — _oos_row; по ней и порядок строк).
    № 228 (п. 11): late_years — справки-акты года разработки и позже,
    late_flow — {отчётный год: т} данных учёта движения того же порога
    (норматив по ним не принимается, справочно и пробел); dev_year — год
    разработки."""
    from ecodoc.core.waste_agg import act_code_map, merge_same_code, norm_fkko

    movements = merge_same_code(ctx.wastes or [])[0]
    calc = calc_rows(ctx)
    b = basis(ctx)
    win = _period_years(b)
    site_st = _site_stage(ctx)
    by_code = _oos_by_code(ctx, b["construction"])




    mu = mu_edition(ctx)
    ed228 = mu["edition"] == "228"
    stats = {} if b["construction"] else _stat_entries(ctx)[0]
    year_plans = {} if b["construction"] else _stat_entries(ctx, "plans")[0]
    dev_year = (mu["date"] or _refdata.today()).year if ed228 else None




    flow_year = int(getattr(ctx.period, "year", 0) or 0)
    flow_late = bool(dev_year is not None and flow_year and flow_year >= dev_year)
    subs = ("4.3", "4.3") if ed228 else ("7.2", "7.5")
    try:
        remap = act_code_map(ctx)
    except Exception:
        remap = {}
    extra = _extra(ctx)
    ours, foreign = our_contracts(ctx), foreign_contracts(ctx)
    recv_extra = [x for x in (extra.get("waste_receivers") or []) if isinstance(x, dict)]
    sites = accumulation_sites(ctx)
    out = []
    for r in _perimeter(ctx):
        code = r["fkko"]
        act_codes = {code} | {a for a, p in remap.items() if p == code}
        placed = _dsum([w.placed_norm for w in movements if norm_fkko(w.fkko_code) == code]
                       + [w.placed_over for w in movements if norm_fkko(w.fkko_code) == code])
        years = {y: m for y, m in r["fact_years"].items() if m}
        c = calc.get(code)
        candidates = by_code.get(code) or []
        ow = _oos_row(candidates)
        pnorm = _project_mass(ow.get("mass_t"))
        other: dict = {}
        ost = _norm_stage(ow.get("stage")) if ow else ""
        if ost and ost != (site_st or "эксплуатация"):
            other = {"value": pnorm, "stage": ost, "unit": _stage_unit(ost), "src": ow,
                     "handling": _space(ow.get("handling"))}
        unclear_stage = not site_st and any(
            _norm_stage(x.get("stage")) == "строительство" for x in candidates)
        conflict = not other and _project_conflict(candidates, ow)
        if conflict:
            pnorm = None
        norm_years = years
        late: dict = {}
        if b["construction"]:
            y0, y1 = win
            norm_years = {y: m for y, m in years.items()
                          if (y0 is None or y >= y0) and (y1 is None or y <= y1)}
        elif dev_year is not None:
            norm_years = {y: m for y, m in years.items() if y < dev_year}
            late = {y: m for y, m in years.items() if y >= dev_year}
        invalid_project = (not c and not other and not conflict and pnorm is None
                           and ow.get("mass_t") is not None and bool(str(ow["mass_t"]).strip()))
        if c:
            norm, method = c["t"], "unit"
        elif pnorm is not None and not other:
            norm, method = pnorm, "project"
        elif conflict or invalid_project or (unclear_stage and other):
            norm, method = None, ""
        elif norm_years:
            total = sum(norm_years.values())
            norm = total if b["construction"] else total / len(norm_years)
            method = "fact"
        elif r["generated"] and not (b["construction"] and years) and not late \
                and not (flow_late and not b["construction"]):


            norm, method = r["generated"], "fact"
        else:
            norm, method = None, ""
        late_flow: dict = {}
        if not method and flow_late and not b["construction"] and r["generated"]:
            late_flow = {flow_year: _q(r["generated"])}
        norm = _q(norm)
        statistics = None
        if not b["construction"] and method in ("fact", "") and (
                method or late or late_flow or code in stats or code in year_plans):
            statistics = _statistics(ctx, code, mu, stats.get(code, []), norm, year_plans.get(code))
            if statistics["by_year"]:

                norm = None
            if statistics["annual"] is not None:
                norm, method = statistics["annual"], "fact"
        m3, m3_calc, nstage = None, False, ""
        if method == "project":
            nstage = _space(ow.get("stage"))
            m3 = _q(_num(ow.get("volume_m3")))
            dens = _num(ow.get("density"))
            if m3 is None and norm and dens:
                m3, m3_calc = _q(norm / dens), True
        elif method == "unit":
            nstage = c["stage"]
            m3 = _q(c["m3"]) or None
        acts = [a for a in ctx.waste_acts if norm_fkko(a.fkko_code) in act_codes]
        rx = [x for x in recv_extra
              if norm_fkko(x.get("fkko")) in act_codes or norm_fkko(x.get("act_fkko")) in act_codes]




        flows = [] if acts else [w for w in movements if norm_fkko(w.fkko_code) in act_codes]
        out.append({**r, "norm": norm, "method": method, "limit": _q(placed) or None,
                    "invalid_project": invalid_project, "unclear_stage": unclear_stage,
                    "project_conflict": conflict,
                    "statistics": statistics,
                    "pnorm": pnorm if not other else None, "_oos": ow,
                    "years": years, "norm_years": norm_years if method == "fact" else {},
                    "late_years": late, "late_flow": late_flow, "dev_year": dev_year,
                    "calc": c, "other_stage": other,
                    "unit": b["unit"], "m3": m3, "m3_calc": m3_calc, "nstage": nstage,
                    "nsrc": ow if method == "project" else {},
                    "act_codes": sorted(act_codes - {code}),
                    "plan": _plan({} if other or conflict else ow, acts, rx, ours, foreign,
                                  movement(flows), other, subs),
                    "sites": [s for s in sites if _site_has(s, r)]})



    pos = {id(ow): i for i, ow in enumerate(extra.get("oos_wastes") or [])}
    order = {id(r): (0, pos[id(r["_oos"])]) if id(r["_oos"]) in pos else (1, i)
             for i, r in enumerate(out)}
    return sorted(out, key=lambda r: order[id(r)])


def _stage_mismatch(r: dict, b: dict) -> str:
    """Норматив взят из строки другой стадии, чем единица документа."""
    st = r.get("nstage") or ""
    if not st:
        return ""
    if b["construction"] and st != "строительство":
        return st
    if not b["construction"] and st == "строительство":
        return st
    return ""


def _variable(row: dict) -> bool:
    return bool((row.get("statistics") or {}).get("by_year"))


def _year_totals(rows_: list[dict], years: list[int]) -> dict[int, Decimal | None]:
    """Суммируем виды внутри года. Разновременные пики не складываются."""
    if not years:
        return {}
    values = []
    for r in rows_:
        stat = r.get("statistics")
        if stat:
            values.append({p["year"]: p["annual"] for p in stat["plans"]})
        else:
            values.append(dict.fromkeys(years, r["norm"]))
    totals = {}
    for year in years:
        parts = [v.get(year) for v in values]
        totals[year] = _dsum(parts) if parts and None not in parts else None
    return totals


def _year_lines(values: dict) -> str:
    return "\n".join(f"{year} — {_stat_fmt(mass)}" for year, mass in values.items()) or NA


def _annual_cell(r: dict) -> str:
    if _variable(r):
        return _year_lines({p["year"]: p["annual"] for p in r["statistics"]["plans"]})
    return _f(r["norm"])


def _stat_split_required(r: dict) -> bool:
    """По фактическим операциям нельзя распределять будущее образование."""
    plan = r.get("plan") or {}
    return bool(r.get("statistics") and r.get("limit") and
                (r.get("transferred") or plan.get("kind") or plan.get("receivers") or
                 plan.get("movement") or plan.get("act_ops")))


def _transfer_cell(r: dict) -> str:
    return NA if _stat_split_required(r) else _annual_cell(r)


def _placed_cell(data: list[dict]) -> str:
    placed = [r for r in data if r["plan"]["kind"] in _PLACE]
    if any(_stat_split_required(r) for r in placed):
        return NA
    variable = next((r["statistics"] for r in placed if _variable(r)), None)
    if variable:
        return _year_lines(_year_totals(placed, [p["year"] for p in variable["plans"]]))
    return _f(_dsum(r["norm"] for r in placed if r["norm"]))


def class_totals(data: list[dict]) -> list[dict]:
    """Итоги по классам и ИТОГО — пара т / м³ (как ООС табл. 7.5: IV — 4,981 т /
    11,695 м³, V — 179,567 / 112,675, всего 184,548 / 124,37): {label, cls, n,
    t, m3, m3_missing}; суммы — Decimal."""
    variable = next((r["statistics"] for r in data if _variable(r)), None)
    years = [p["year"] for p in variable["plans"]] if variable else []

    def agg(rs: list[dict], label: str, cls) -> dict:
        with_t = [r for r in rs if r.get("norm")]
        by_year = _year_totals(rs, years)
        total = _dsum(r["norm"] for r in with_t)
        if variable:
            complete = by_year and None not in by_year.values() and all(max_annual(r) is not None for r in rs)
            total = max(by_year.values()) if complete else None
        return {"label": label, "cls": cls, "n": len(rs),
                "t": total, "by_year": by_year,
                "m3": _dsum(r["m3"] for r in with_t if r.get("m3") is not None),
                "m3_missing": [r for r in with_t if r.get("m3") is None]}
    out = []
    for cls in (1, 2, 3, 4, 5):
        rs = [r for r in data if r["hazard"] == cls]
        if rs:
            out.append(agg(rs, f"{_roman(cls)} класс", cls))
    unknown = [r for r in data if r["hazard"] not in (1, 2, 3, 4, 5)]
    if unknown:
        out.append(agg(unknown, "класс не определён", 0))
    out.append(agg(data, "ИТОГО", None))
    return out





MU_EDITIONS = ("1021", "228")


def _parse_day(value) -> _dt.date | None:
    """Дата из поля базы: date, datetime или строка ДД.ММ.ГГГГ / ГГГГ-ММ-ДД."""
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    s = _space(value)
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return _dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _mu_norm() -> dict:
    """Карточка ПНООЛР в core/forms_norms (реквизиты НПА, дата смены) — свои
    константы для № 228 не заводятся."""
    from ecodoc.core.forms_norms import NORMS
    return NORMS["pnoolr"]


def _switch_day() -> _dt.date:
    """Дата, с которой действует приказ № 228: forms_norms.NORMS['pnoolr']
    ['switch_date'] (2026-09-01)."""
    return _dt.datetime.strptime(str(_mu_norm()["switch_date"]), "%Y-%m-%d").date()


def _mu_cfg(ctx: ReportContext) -> dict:
    cfg = _extra(ctx).get("pnoolr")
    return cfg if isinstance(cfg, dict) else {}


def mu_edition(ctx: ReportContext) -> dict:
    """Редакция Методических указаний, по которой должен быть проект:
    {edition: «1021» | «228», date: дата, по которой решено (или None),
    source: «setting» | «approval_date» | «today»} — по образцу
    waste_passport.form_for / form_source.

    Настройка площадки extra['pnoolr']['mu_edition'] («1021» / «228»; в
    строке берутся цифры) главнее даты; иначе дата утверждения проекта
    extra['pnoolr']['approval_date'] (ДД.ММ.ГГГГ или ГГГГ-ММ-ДД); без неё
    (или нераспознанная) — сегодняшняя. Граница — forms_norms.NORMS['pnoolr']
    ['switch_date']: с этой даты действует приказ № 228, № 1021 утратил силу."""
    cfg = _mu_cfg(ctx)
    day = _parse_day(cfg.get("approval_date"))
    setting = "".join(ch for ch in str(cfg.get("mu_edition") or "") if ch.isdigit())
    if setting in MU_EDITIONS:
        return {"edition": setting, "date": day, "source": "setting"}
    source = "approval_date"
    if day is None:
        day, source = _refdata.today(), "today"
    return {"edition": "228" if day >= _switch_day() else "1021", "date": day, "source": source}


def _npa_parts() -> dict:
    """Реквизиты из строки forms_norms.NORMS['pnoolr']['npa'] (не набираются
    заново): new — «приказ Минприроды России от 16.04.2026 № 228», old —
    «приказ от 07.12.2020 № 1021», what — «методические указания по …»,
    new_no / old_no — номера. Строка другого вида — ok=False (тогда в пробел
    идёт вся строка npa как есть)."""
    npa = _space(_mu_norm().get("npa"))
    new = npa.split(" (", 1)[0].strip()
    m_old = re.search(r"до неё\s*—\s*(приказ[^;()]*?)\s*\)", npa)
    old = m_old.group(1).strip() if m_old else ""
    m_what = re.search(r"\)\s*—\s*(.+)$", npa)
    what = m_what.group(1).strip() if m_what else ""

    def no(s: str) -> str:
        m = re.search(r"№\s*(\d+)", s)
        return m.group(1) if m else ""
    parts = {"npa": npa, "new": new, "old": old, "what": what,
             "new_no": no(new), "old_no": no(old)}
    parts["ok"] = bool(parts["new_no"] and parts["old_no"])
    return parts


def _category_unknown(ctx: ReportContext) -> bool:
    """Применимость ПНООЛР не определена: объектов I–II категории в базе нет и
    core/applicability не решил («не требуется» / «требуется») — категория не
    задана ни у объектов, ни по признакам площадки (или объектов нет)."""
    if _required_objects(ctx):
        return False
    try:
        from ecodoc.core import applicability
        return applicability.check(ctx, "pnoolr").get("applicable") is None
    except Exception:
        return True


def _mu_requires_draft(ctx: ReportContext, mu: dict) -> bool:
    """Редакция 228 — документ по структуре № 228 (п. 12); причина черновика
    одна: категория объекта не определена (В-058, умолчание «черновик по
    № 228»: новый клиент без категории в карточке может оказаться I–II
    категории — сомнение не «чистовик», ревью ЗП-1 W3 № 2), разделы 4–5 — по
    варианту для объектов II категории. Объект I–II категории — чистовик;
    расчётно-справочный (III–IV категория, решение core/applicability) —
    статус прежний."""
    return mu.get("edition") == "228" and _category_unknown(ctx)


def _mu_reason(unknown: bool = True) -> str:
    """Причина черновика при редакции 228 и неопределённой категории."""
    return REASON_228_UNKNOWN


def _mu_gaps(ctx: ReportContext, mu: dict) -> list[str]:
    """Пробелы о редакции (первыми в gaps): документ по № 228 — по структуре
    № 228, о смене приказа пробела нет; остаются пробелы о дате и настройке:
    «дата утверждения не задана — редакция по сегодняшней дате» (при 228 — с
    подсказкой, что делать, если проект утверждён до смены), нераспознанные
    настройка или дата, настройка редакции, не совпадающая с датой
    утверждения (1021 после смены, 228 до неё)."""
    cfg = _mu_cfg(ctx)
    p, sw = _npa_parts(), _switch_day().strftime("%d.%m.%Y")
    out: list[str] = []
    raw_set = _space(cfg.get("mu_edition"))
    raw_day = _space(cfg.get("approval_date")) if not isinstance(
        cfg.get("approval_date"), (_dt.date, _dt.datetime)) else ""
    if mu.get("edition") == "228":
        if mu.get("source") == "today":
            out.append("дата утверждения проекта не задана — редакция определена по сегодняшней "
                       "дате" + (f" (дата «{raw_day}» не распознана, нужно ДД.ММ.ГГГГ)"
                                 if raw_day else "")
                       + ": документ составлен по "
                       + (re.sub(r"^приказ\b", "приказу", p["new"]) if p["ok"] else p["npa"])
                       + f"; если "
                         f"проект утверждён до {sw}, {_APPROVAL_PLACE}")
        elif mu.get("source") == "setting" and mu.get("date") and mu["date"] < _switch_day():
            out.append(f"по настройке редакции Методических указаний ({_EDITION_PLACE}) документ — по приказу "
                       f"№ {mu['edition']}, а дата утверждения {mu['date']:%d.%m.%Y} — раньше "
                       f"{sw}, когда действовал " + (p["old"] if p["ok"] else "прежний приказ")
                       + "; проверьте редакцию")
    elif mu.get("source") == "today" and raw_day:
        out.append(f"дата утверждения проекта «{raw_day}» не распознана (нужно ДД.ММ.ГГГГ) — "
                   "редакция определена по сегодняшней дате")
    if raw_set and mu.get("source") != "setting":
        out.append(f"настройка редакции Методических указаний «{raw_set}» не распознана (нужно "
                   f"«{MU_EDITIONS[0]}» или «{MU_EDITIONS[1]}»; {_EDITION_PLACE}) — "
                   "редакция определена по дате")
    if mu.get("source") == "setting" and mu.get("edition") == "1021" and mu.get("date") \
            and mu["date"] >= _switch_day():
        out.append(f"по настройке редакции Методических указаний ({_EDITION_PLACE}) проект — по приказу "
                   f"№ {mu['edition']}, а дата утверждения {mu['date']:%d.%m.%Y} — не раньше "
                   f"{sw}, когда действует " + (p["new"] if p["ok"] else p["npa"])
                   + "; проверьте редакцию")
    if mu.get("edition") != "228":
        g = _mu_1021_gap()
        if g:
            out.append(g)
    return out


def _ed228(st_or_mu: dict) -> bool:
    """Документ по № 228: st (состояние _state) или mu (mu_edition)."""
    mu = st_or_mu.get("mu", st_or_mu) if isinstance(st_or_mu, dict) else {}
    return (mu or {}).get("edition") == "228"


def _variant(ctx: ReportContext) -> str:
    """Вариант разделов 4–5 по № 228: «I» — объект I категории, «II» — II
    категории и при неопределённой категории (В-058: черновик по варианту
    II), «» — III–IV категория (расчётно-справочный документ, core/
    applicability): без хвоста «для объектов … категории»."""
    if _not_required(ctx):
        return ""
    return "I" if _cat(_main_object(ctx)) == "I" else "II"


def _doc_day(mu: dict) -> _dt.date:
    """Дата документа для выбора действующих актов (список источников,
    исключение для операторов, год грифа и титула, срок договоров): дата
    утверждения проекта, без неё — сегодня программы (refdata.today: одно
    «сегодня» для всех генераторов, его закрепляют тесты)."""
    return mu.get("date") or _refdata.today()


def _instr(act: str) -> str:
    """«приказ Минприроды России …» → «приказом Минприроды России …»."""
    return re.sub(r"^приказ\b", "приказом", _space(act))


def _mu_title_instr(title: str) -> str:
    """«Методические указания по …» → «Методическими указаниями по …»."""
    return re.sub(r"^Методические указания\b", "Методическими указаниями", _space(title))


def _mu_228_parts() -> dict:
    """Реквизиты № 228 для текста — только из forms_norms.NORMS['pnoolr']
    (строка npa и ключи title / reg): {act: «приказ Минприроды России от
    16.04.2026 № 228», title, reg}."""
    n = _mu_norm()
    return {"act": _npa_parts()["new"], "title": _space(n.get("title")),
            "reg": _space(n.get("reg"))}


def _mu_1021_parts() -> dict:
    """Реквизиты № 1021 (ветка проекта до 01.09.2026) — только из
    forms_norms.NORMS['pnoolr'], как и № 228: title — old_title; act и reg —
    из записи repealed с номером прежнего приказа (_npa_parts()['old_no']:
    «приказ Минприроды России от ДД.ММ.ГГГГ № N (зарег. ДД.ММ.ГГГГ № R)» →
    act «приказ … № N», reg «зарегистрирован Минюстом России ДД.ММ.ГГГГ
    № R»); записи нет — act из _npa_parts()['old']. Не
    разобралось — пустые строки и ok=False (в тексте пробел, а не литерал;
    причина — _mu_1021_gap)."""
    n = _mu_norm()
    old = _npa_parts()
    no = old["old_no"]
    rep = next((_space(x) for x in n.get("repealed") or []
                if no and re.search(rf"№\s*{no}\b", str(x))), "")
    act = _space(rep.split(" (", 1)[0]) if rep else old["old"]
    m = re.search(r"зарег\w*\.?\s+(?:Минюстом России\s+)?(\d{2}\.\d{2}\.\d{4})\s*№\s*(\d+)", rep)
    reg = f"зарегистрирован Минюстом России {m.group(1)} № {m.group(2)}" if m else ""
    title = _space(n.get("old_title"))
    return {"act": act, "title": title, "reg": reg, "ok": bool(act and title and reg)}


def _mu_1021_gap() -> str:
    """Пробел, если реквизиты № 1021 в forms_norms не разобрались."""
    p = _mu_1021_parts()
    if p["ok"]:
        return ""
    miss = [w for w, k in (("название", "title"), ("приказ", "act"),
                           ("регистрация в Минюсте", "reg")) if not p[k]]
    return ("реквизиты прежних Методических указаний (№ 1021) в справочнике норм программы не "
            "разобраны (" + ", ".join(miss) + ") — во введении и списке источников они не "
            "указаны; впишите их вручную по тексту приказа")


def _ker_parts() -> dict:
    """Реквизиты порядка установления НООЛР в составе КЭР (объекты I
    категории) — forms_norms.NORMS['pnoolr-ker'] (приказ № 194): {act, title,
    reg}; записи нет — пусто."""
    try:
        from ecodoc.core.forms_norms import NORMS
        n = NORMS.get("pnoolr-ker") or {}
    except Exception:
        n = {}
    npa = _space(n.get("npa"))
    return {"act": npa.split(" (", 1)[0].strip() if npa else "",
            "title": _space(n.get("title")), "reg": _space(n.get("reg"))}


def _ker_case(title: str, word: str) -> str:
    """«Порядок разработки …» → «Порядка разработки …» / «Порядком …» (word —
    форма первого слова); другое начало — как есть."""
    t = _space(title)
    return word + t[len("Порядок"):] if t.startswith("Порядок") else t


def _fz89_footnote() -> str:
    """Сноска образцов № 228 к графам ФККО и ГРОРО: «* Пункты 1, 2 статьи 20
    Федерального закона от 24 июня 1998 г. № 89-ФЗ «Об отходах производства и
    потребления».» — собирается из реквизитов oos_structure.NPA['fz89']
    (дата, номер, название), а не подстановкой строки в именительном падеже."""
    try:
        from ecodoc.development.oos_structure import NPA
        fz = _space(NPA.get("fz89"))
    except Exception:
        fz = ""
    m = re.search(r"от\s+(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(№\s*[\w\-]+)\s+(«.+»)", fz)
    if m and 1 <= int(m.group(2)) <= 12:
        when = f"{int(m.group(1))} {_MONTHS_GEN[int(m.group(2)) - 1]} {m.group(3)} г."
        return (f"* Пункты 1, 2 статьи 20 Федерального закона от {when} {m.group(4)} "
                f"{m.group(5)}.")
    return f"* Пункты 1, 2 статьи 20: {fz}." if fz else ""


def _units(b: dict) -> dict:
    """Единица шапок образцов № 228: у действующего объекта — «т/год» и
    «тонн в год», как в образцах; у стройплощадки — принятая единица
    документа (т/период): шапка не должна противоречить значениям."""
    if b.get("construction"):
        return {
            "t": "т/период",
            "p3max": "Максимальное количество образования отходов за период строительства, тонн",
            "p4plan": "Планируемое образование отходов за период строительства",
            "p5": "Планируемая обработка и (или) утилизация отходов, и (или) их обезвреживание "
                  "за период строительства, тонн",
            "p6": "Планируемая передача отходов за период строительства, тонн",
            "p6t": "Всего планируемая передача отходов за период строительства, тонн",
            "p7": "Планируемый приём отходов за период строительства, тонн",
            "p8": "Планируемое размещение отходов на самостоятельно эксплуатируемых "
                  "(собственных) объектах размещения отходов за период строительства, тонн",
            "p11max": "Максимальное образование, т/период",
            "p11own": "Размещение на собственных объектах размещения отходов, т/период",
            "p11oth": "Передача на размещение другим индивидуальным предпринимателям или "
                      "юридическим лицам, т/период"}
    return {
        "t": "т/год",
        "p3max": "Максимальное годовое количество образования отходов, тонн",
        "p4plan": "Планируемое ежегодное образование отходов",
        "p5": "Планируемая ежегодная обработка и (или) утилизация отходов, и (или) их "
              "обезвреживание, тонн в год",
        "p6": "Планируемая ежегодная передача отходов, тонн в год",
        "p6t": "Всего планируемая ежегодная передача отходов, тонн в год",
        "p7": "Планируемый ежегодный приём отходов, тонн в год",
        "p8": "Планируемое ежегодное размещение отходов на самостоятельно эксплуатируемых "
              "(собственных) объектах размещения отходов, тонн в год",
        "p11max": "Максимальное образование, т/год",
        "p11own": "Размещение на собственных объектах размещения отходов, т/год",
        "p11oth": "Передача на размещение другим индивидуальным предпринимателям или "
                  "юридическим лицам, т/год"}


def norm_period(ctx: ReportContext) -> dict:
    """Период действия нормативов (п. 15 № 228, п. 20 № 1021):
    extra.pnoolr.period = {start, end} (ДД.ММ.ГГГГ или ГГГГ-ММ-ДД) — ввод
    эколога; для I категории это срок действия КЭР (п. 6 порядка № 194),
    программа его не выдумывает. {start, end: date | None, years: [годы],
    raw: …, ok: bool}; не задан или не разобран — ok=False."""
    raw = _mu_cfg(ctx).get("period")
    raw = raw if isinstance(raw, dict) else {}
    start, end = _parse_day(raw.get("start")), _parse_day(raw.get("end"))
    ok = bool(start and end and start <= end)
    return {"start": start, "end": end, "raw": raw, "ok": ok,
            "years": list(range(start.year, end.year + 1)) if ok else []}


def year_share(per: dict, year: int) -> Decimal:
    """Доля календарного года, попадающая в период действия (неполные первый
    и последний годы — пропорционально числу дней: № 228 правила не
    содержит, умолчание программы, примечание под таблицей прил. 10)."""
    if not per.get("ok"):
        return Decimal(0)
    y0, y1 = _dt.date(year, 1, 1), _dt.date(year, 12, 31)
    a, b = max(y0, per["start"]), min(y1, per["end"])
    if a > b:
        return Decimal(0)
    return Decimal((b - a).days + 1) / Decimal((y1 - y0).days + 1)


def _operator_status(r: dict, x: dict, day: _dt.date | None = None) -> str:
    """Получатель — оператор по договору (п. 16 3), 18 3), 17, 19 № 228;
    № 1021 в ред. № 634 — с 13.12.2024): ТКО — региональному оператору,
    отходы I–II класса — федеральному оператору, с договором; признак — роль
    контрагента по договору (parsers/waste_contracts._role), не название
    организации: нет признака — нет статуса. «regop» / «fedop» / «»."""
    if day is not None and day < _operator_exempt_from():
        return ""
    if not x.get("contract"):
        return ""
    role = _space(x.get("role")).lower()
    from ecodoc.core.waste_agg import is_tko
    if is_tko(r.get("fkko")) and re.search(r"региональн\w*\s+оператор", role):
        return "regop"
    if r.get("hazard") in (1, 2) and re.search(r"федеральн\w*\s+оператор", role):
        return "fedop"
    return ""


def _operator_exempt(r: dict, x: dict, day: _dt.date | None = None,
                     ed228: bool = False) -> str:
    """Исключение для получателя-оператора (_operator_status): объект ГРОРО
    и срок договора (по № 228 — и цель передачи) можно не указывать. По
    № 228 (п. 16 3), 18 3)) — только когда указаны полное наименование и
    адрес оператора и реквизиты договора: адреса нет (extra.waste_contracts
    [].address) — исключение не применяется, прежние пробелы о ГРОРО и цели
    остаются (плюс пробел об адресе). № 1021 в ред. № 634 условия об адресе
    не содержит. «regop» / «fedop» / «»."""
    k = _operator_status(r, x, day)
    if k and ed228 and not _space(x.get("address")):
        return ""
    return k


def _exempt_of(r: dict, day: _dt.date | None, ed228: bool = False) -> list[dict]:
    """Получатели отхода, на которых распространяется исключение."""
    return [x for x in r["plan"]["receivers"] if _operator_exempt(r, x, day, ed228)]





def _unsure_printed(r: dict, x: dict) -> bool:
    """Протокол с сомнением (waste_inventory.protocols_unsure) печатается
    ПНООЛР: биотест отхода V класса (раздел 3 и приложения — _bio_labels) и
    протокол с кодом, отличным от кода перечня (пробелы перечня
    waste_inventory.gaps — лист «Чего не хватает» расчётной части). Протокол
    другого лица документ не печатает, а в строке пробела его номер с
    сомнением заменён подписью без номера — черновиком ПНООЛР он не делает."""
    return ((x.get("bio") and r.get("hazard") == 5)
            or x.get("label") in (r.get("protocol_code_conflicts") or {}))


def _unsure_reasons(data: list[dict] | None) -> list[str]:
    """Причины черновика ПНООЛР по протоколам, номер которых прочитан нечётко
    (ocr_no_unsure) или выводы листов которых расходятся (result_doubt), —
    только тех, что документ печатает (_unsure_printed; PROT-1: метки
    протоколов — из waste_inventory.collect, номер с сомнением — только в
    ЧЕРНОВИК_ с пометкой)."""
    from ecodoc.development.waste_inventory import unsure_reasons
    return unsure_reasons(data or [], only=_unsure_printed)


def _expired_reasons(data: list[dict] | None, mu: dict) -> list[str]:
    """Причины черновика по договорам получателей, срок которых истёк раньше
    даты документа (_contract_expired, _doc_day): графы 12–13 прил. 6 № 228
    и 9–10 прил. 7 и 11 № 1021 — «действующий договор», истёкший договор
    чистовик за действующий не выдаёт. Один договор с одним получателем —
    одна строка, сколько бы отходов по нему ни передавалось. Значение срока
    не заменяется: в черновике у него пометка (_per_receiver), пробел по
    каждому отходу — в _gaps."""
    day = _doc_day(mu)
    out: list[str] = []
    for r in data or []:
        for x in r["plan"]["receivers"]:
            end = _contract_expired(x.get("term"), day) if x.get("contract") else None
            line = (f"договор {x['contract']} с {x['name']} действовал до "
                    f"{end.strftime('%d.%m.%Y')} — раньше даты документа "
                    f"({day.strftime('%d.%m.%Y')}); укажите действующий договор") if end else ""
            if line and line not in out:
                out.append(line)
    return out


def _stat_unmatched(ctx: ReportContext, data: list[dict]) -> list[str]:
    if basis(ctx)["construction"]:
        return []
    stats, problems = _stat_entries(ctx)
    plans, malformed = _stat_entries(ctx, "plans")
    problems.extend(malformed)
    for code in sorted(set(plans) - {r.get("fkko") for r in data}):
        problems.append(f"{_STAT_PLACE} — план для {_code(code)} не связан с отходом этой стадии")
    for code in sorted(set(stats) - {r.get("fkko") for r in data}):
        problems.append(f"{_STAT_PLACE} — отход {_code(code)} отсутствует в перечне этой стадии")
    return problems


_OWN_STAT_NOTE = ("Статистический метод. Размещение на собственных ОРО взято из учёта за отчётный год "
                  "(в пределах норматива и сверх него). Для каждого года принято то же "
                  "количество независимо от плана выпуска продукции.")


def _own_stat_rows(data: list[dict]) -> list[dict]:
    return [r for r in data if r.get("statistics") and r.get("limit")]


def _own_stat_checks(data: list[dict], *, blocking: bool) -> list[str]:
    """Сравниваем годовые величины до распределения лимита по дням.

    Движение у оператора по приёму сторонних отходов учитывается отдельно.
    Его нельзя автоматически зачесть как разницу для собственных отходов.
    """
    out = []
    for r in _own_stat_rows(data):
        limit = r["limit"]
        plans = r["statistics"]["plans"]
        if _stat_split_required(r):
            out.append(f"{_label(r)} — одновременно указаны собственное размещение "
                       f"({_f(limit)} т/год) и передача другим лицам. Подтвердите распределение "
                       "по направлениям и годам. Во избежание двойного учёта количество "
                       "передаваемых отходов в плане не заполнено.")
        excess = [f"{p['year']} — {_stat_fmt(p['annual'])} т" for p in plans
                  if p["annual"] is not None and limit > p["annual"]]
        if excess:
            out.append(f"{_label(r)} — размещение на собственных ОРО по учёту "
                       f"({_f(limit)} т/год) больше планового образования "
                       f"({', '.join(excess)}). Проверьте баланс, источник разницы и "
                       "обоснование размещения по годам.")
        if not blocking and not _stat_split_required(r) and any(
                p["annual"] is not None and limit < p["annual"] for p in plans):
            out.append(f"{_label(r)} — собственное размещение ({_f(limit)} т/год) ниже "
                       "образования хотя бы в одном году. Сверьте остальные направления обращения.")
    return out


def _norm_problems(data: list[dict]) -> list[str]:
    """Обязательная проверка всего перечня, в том числе строк без метода."""
    if not data:
        return ["Перечень отходов для этой стадии пуст. На вкладке ОТХОДЫ проверьте "
                "состав перечня и добавьте исходные данные для расчёта нормативов."]
    problems = []
    for i, r in enumerate(data, 1):
        issues = []
        if not _space(r.get("name")):
            issues.append("укажите наименование отхода")
        if not re.fullmatch(r"[0-9]{11}", r.get("fkko") or ""):
            issues.append("уточните 11 цифр кода ФККО")
        if r.get("unclear_stage"):
            issues.append("выберите стадию площадки. В ООС есть масса за период строительства, "
                          "её нельзя принимать за годовой норматив")
        source = r.get("_oos") or {}
        raw_class = str(source.get("hazard_class") or "").strip().upper()
        hazard = {"I": "1", "II": "2", "III": "3", "IV": "4", "V": "5"}.get(raw_class, raw_class)
        if hazard and not r.get("other_stage") and hazard != str(r.get("hazard")):
            page = f", лист {source['page']}" if source.get("page") else ""
            issues.append(f"класс опасности в строке ООС{page} ({raw_class}) отличается от перечня "
                          f"({r.get('hazard') or 'не задан'}). Сверьте с первоисточником на вкладке ОТХОДЫ")
        method, mass = r.get("method"), _dec(r.get("norm"))
        stat = r.get("statistics")
        if r.get("project_conflict"):
            issues.append("в строках ООС одной стадии разные или недопустимые массы. "
                          "Сверьте листы и отметьте лишнюю строку «Не добавлять»")
        elif r.get("invalid_project"):
            issues.append("проверьте массу в проектной документации, нужна числовая величина в тоннах без минуса")
        elif method == "project" and mass == 0:
            issues.append(f"в проекте указано 0 {r['unit']}. Проверьте применимость "
                          "нулевого норматива для этой стадии и уточните исходные данные")
        elif stat and not stat["ready"]:
            pass
        elif method not in ("project", "unit", "fact"):
            issues.append("не определён метод расчёта норматива. Проверьте на вкладке ОТХОДЫ "
                          "проектные массы и стадию или заполните данные для расчёта")
        elif mass is None or not mass.is_finite() or mass <= 0:
            issues.append("нет допустимого результата расчёта. Проверьте исходные количества и единицы")
        if issues:
            problems.append(f"Позиция {i} ({_label(r)}) — " + ". ".join(issues) + ".")
    return problems


def _draft_reasons(ctx: ReportContext, draft: bool | None, req: dict,
                   mu: dict | None = None, data: list[dict] | None = None) -> list[str]:
    """Причины черновика по порядку: страж реквизитов (К1: «чужие» или
    расходящиеся с выпиской НВОС / карточкой реквизиты, «не сверено» в
    режиме draft) → редакция 228 при неопределённой категории объекта
    (REASON_228_UNKNOWN, В-058) → протокол с сомнением в номере
    или с расхождением выводов листов, который документ печатает (data —
    расчётная таблица rows; PROT-1) → договор получателя, срок которого
    истёк раньше даты документа (_expired_reasons) — все даже при
    draft=False; без них — флаг draft / extra.pnoolr.draft («выпущен
    черновиком по запросу»)."""
    from ecodoc.core import docx_base
    out: list[str] = []
    mu = mu if mu is not None else mu_edition(ctx)
    if req["blocked"]:
        out.append("реквизиты организации не подтверждены — " + "; ".join(req["blocked"]))
    if _mu_requires_draft(ctx, mu):
        out.append(_mu_reason())
    if data is None:
        data = rows(ctx)
    missing = _norm_problems(data)
    if missing:
        out.append(missing[0] + (f" Проверьте ещё {len(missing) - 1} поз." if len(missing) > 1 else ""))
    out += _stat_unmatched(ctx, data)
    out += _own_stat_checks(data, blocking=True)
    incomplete = [r for r in data if r.get("statistics") and not r["statistics"]["ready"]]
    if incomplete:
        first = incomplete[0]
        more = f" и ещё {len(incomplete) - 1}" if len(incomplete) > 1 else ""
        out.append(f"статистический расчёт не подтверждён ({_label(first)}{more}) — "
                   + first["statistics"]["gaps"][0] + f". Проверьте раздел {_STAT_PLACE}")
    out += [x for x in _unsure_reasons(data) if x not in out]
    out += [x for x in _expired_reasons(data, mu) if x not in out]
    out += _site_notes(ctx)
    if not out and docx_base.draft_flag(ctx, "pnoolr", draft):
        out.append("выпущен черновиком по запросу")
    return out


def _draft_state(ctx: ReportContext, draft: bool | None, req: dict,
                 mu: dict | None = None) -> tuple[bool, str]:
    """(черновик?, причина). Чистовик не выпускается при «чужих» или
    расходящихся с выпиской НВОС / карточкой реквизитах (org_guard.
    is_ready_for_clean False, К1) и при редакции 228 и неопределённой
    категории объекта (разделы 4–5 — по варианту II категории) — даже при
    draft=False;
    иначе флаг draft / extra.pnoolr.draft (по умолчанию чистовик). Причин
    несколько — через «; », страж реквизитов первым."""
    reasons = _draft_reasons(ctx, draft, req, mu)
    return bool(reasons), "; ".join(reasons)


def _state(ctx: ReportContext, draft: bool | None = None,
           data: list[dict] | None = None) -> dict:
    req = _requisites(ctx)
    mu = mu_edition(ctx)
    data = data if data is not None else rows(ctx)
    reasons = _draft_reasons(ctx, draft, req, mu, data)
    st = {"req": req, "basis": basis(ctx), "data": data,
          "draft": bool(reasons), "reason": "; ".join(reasons), "reasons": reasons,
          "mu": mu, "tables": 0}
    st["problems"] = _gaps(ctx, st)
    return st


def _final_path(path: Path, draft: bool) -> Path:
    """Имя файла по статусу (как docx_base.devdoc и инвентаризация отходов):
    черновик — ЧЕРНОВИК_<имя>; двойник с другим статусом от прошлого запуска
    убирается, чтобы рядом не лежал устаревший чистовик/черновик."""
    path = Path(path)
    base = path.name[len(DRAFT_PREFIX):] if path.name.startswith(DRAFT_PREFIX) else path.name
    final = path.with_name((DRAFT_PREFIX + base) if draft else base)
    twin = path.with_name(base if draft else DRAFT_PREFIX + base)
    if twin.is_file():
        try:
            twin.unlink()
        except OSError:
            pass
    final.parent.mkdir(parents=True, exist_ok=True)
    return final


def _applicability_warning(ctx: ReportContext) -> str:
    """Предупреждение «не требуется» (core/applicability) или пусто."""
    try:
        from ecodoc.core import applicability
        if applicability.check(ctx, "pnoolr")["applicable"] is False:
            return applicability.warning_for(ctx, "pnoolr")
    except Exception:
        pass
    return ""


def gaps(ctx: ReportContext, data: list[dict] | None = None) -> list[str]:
    """Чего не хватает (ответ API, лист «Чего не хватает» расчётной части,
    раздел «Пометки программы» черновика): применимость, реквизиты (страж),
    объект и период, пробелы перечня отходов (waste_inventory.gaps), нормативы,
    цели передачи и получатели, договоры, места накопления."""
    return _state(ctx, None, data)["problems"]


def notes(ctx: ReportContext) -> list[str]:
    """Напоминания к проекту, которые его черновиком не делают (В-043,
    умолчание «чистовик с напоминанием «не сверено»»): реквизит организации
    не удалось сверить с документом-источником (запись стража check =
    'unverified', blocking False — org_guard.is_reminder). В gaps(), на лист
    «Чего не хватает» и в «Пометки программы» такие строки не входят; окно
    показывает их отдельно (ответ 'notes' generate_all). В режиме
    unverified = 'draft' запись блокирующая — она в gaps(), здесь пусто."""
    return list(_requisites(ctx).get("notes") or [])





_LATE_ONLY_TAIL = (" — норматив не определён: нужны данные за 3 года, предшествующих году "
                   "разработки, либо норматив по проектной документации или расчёт по удельным "
                   "показателям")


def _unit_norm_gap(label: str, ed228: bool, unit: str) -> str:
    """Пробел о нерассчитанном нормативе на единицу продукции (_AVG_FACT_TEXT):
    норматив статистического метода — на единицу продукции (пп. 6, 11 № 228,
    п. 12 № 1021), а количества сырья или продукции по годам нет."""
    return (f"{label}: норматив на единицу продукции ("
            + ("пп. 6, 11" if ed228 else "п. 12")
            + " Методических указаний) не рассчитан — нужны масса образования и объём сырья "
              f"или продукции по годам ({_STAT_PLACE}). Значения по учёту в {unit} справочные")


def _gaps(ctx: ReportContext, st: dict) -> list[str]:
    from ecodoc.development.waste_inventory import gaps as inv_gaps, same_code_gaps
    data, b, req = st["data"], st["basis"], st["req"]
    org = ctx.organization
    o = _main_object(ctx)
    extra = _extra(ctx)

    mu = st.get("mu") or mu_edition(ctx)
    ed228 = _ed228(mu)
    day = _doc_day(mu)
    out: list[str] = _mu_gaps(ctx, mu)
    out += _norm_problems(data)
    out += _stat_unmatched(ctx, data)
    out += _own_stat_checks(data, blocking=False)
    out += _site_notes(ctx)
    out += same_code_gaps(ctx)
    cat = _cat(o)
    if _not_required(ctx):
        cl = _cats_label(ctx)
        many = len(ctx.objects) > 1
        who = ((f"объекты {cl} категори{'й' if ' и ' in cl else 'и'}" if many else
                f"объект {cl} категории") if cl else "объект не I–II категории")

        out.append(f"{who} — ПНООЛР по ст. 18 ФЗ-89 не требуется (нормативы и лимиты "
                   "устанавливаются для I–II категорий, "
                   + ("пп. 1, 3" if ed228 else "п. 4") + " Методических указаний); "
                   "документ формируется как расчётно-справочный")
    req_objs = _required_objects(ctx)
    if len(req_objs) > 1:

        out.append(("НООЛР разрабатываются на каждый объект I–II категории" if ed228 else
                    "ПНООЛР разрабатывается на каждый объект I–II категории (п. 4 Методических "
                    "указаний)")
                   + f": в базе их {len(req_objs)} — "
                   + ", ".join(f"«{_obj_label(x)}»" for x in req_objs)
                   + f"; документ выпущен по объекту «{_obj_label(o)}», по остальным нужны "
                     "отдельные проекты")
    if len(ctx.objects) > 1:
        out.append("перечень отходов в базе к объектам НВОС не привязан — в проект вошли отходы "
                   f"всей организации; проверьте, что все они образуются на объекте "
                   f"«{_obj_label(o)}»")
    out += req["gaps"]
    hidden_line = _hidden_gap(req)
    if hidden_line:
        out.append(hidden_line)
    if req["blocked"]:
        out.append("чистовик не выпускается (файлы с префиксом ЧЕРНОВИК_): реквизиты "
                   "организации не подтверждены — " + "; ".join(req["blocked"]))


    for why in _unsure_reasons(data):
        out.append(f"{why} — документ выпущен как {DRAFT_PREFIX}")
    ip = bool(getattr(org, "is_individual", False))
    if not ip and not _head_title(ctx):
        out.append("не определена должность руководителя (ОПФ в наименовании не распознана, "
                   "должность в карточке не задана) — в грифе «Руководитель»; укажите "
                   "должность в карточке организации")
    case_gap = _approval_fio(ctx, req)[1]
    if case_gap:
        out.append(case_gap)
    if _approver.is_set(ctx) and not ip:


        from ecodoc.development.waste_passport import fio_case_gap
        head_gap = fio_case_gap(req["view"].get("director_name", ""), "в разделе 1 ПНООЛР")
        if head_gap:
            out.append(head_gap)
    if o is None:
        out.append("в базе нет объекта НВОС — наименование, код и категория объекта в "
                   "документе не указаны")
    else:
        if not _space(o.code):
            out.append(f"у объекта «{o.name or 'без наименования'}» нет кода НВОС — в титуле и "
                       "разделе 1 код не указан (выписка из реестра объектов НВОС)")
        if not cat and _space(o.category):
            out.append(f"категория объекта НВОС «{_space(o.category)}» не распознана (нужно I, "
                       "II, III или IV) — в документе не указана")
        elif not cat:
            out.append("не указана категория объекта НВОС — " + (
                "в документе не указана (применимость определена по признакам площадки); "
                "укажите её по выписке из реестра объектов НВОС" if _not_required(ctx) else
                "применимость ПНООЛР (I–II категории) не определена"))
        if not _object_address(ctx, cadastral=False):
            out.append("не указан адрес объекта (площадки) — юридический адрес организации "
                       "вместо него не подставляется")


        if not _space(getattr(o, "oktmo", "")):
            out.append("не указан ОКТМО объекта" + (" — во введении прочерк" if ed228 else
                                                    " (п. 16 Методических указаний)"))
    if not _space(org.okved):
        out.append("не указан ОКВЭД — основной вид деятельности"
                   + ("" if ed228 else " (п. 16 Методических указаний)"))
    if not ed228:
        out.append(("данные документа, удостоверяющего личность индивидуального предпринимателя, "
                    "и документа о внесении записи в ЕГРИП" if ip else
                    "данные документа, подтверждающего внесение записи о юридическом лице в "
                    "ЕГРЮЛ") + " (п. 16 Методических указаний) — в базе нет")
    if not _responsible(ctx):
        out.append("не указаны лица, ответственные за обращение с отходами ("
                   + ("" if ed228 else "п. 16 Методических указаний; ")
                   + f"должность, ФИО — {SITE_DATA})")
    if not _executor(ctx):
        out.append(f"не указан ответственный исполнитель (титульный лист; {_EXECUTOR_PLACE}) "
                   "— на титуле пустая строка подписи" if ed228 else
                   "не указан ответственный исполнитель проекта (титульный лист, прил. 1; "
                   f"{_EXECUTOR_PLACE}) — на титуле пустая строка подписи")
    out += _approver.approver_gaps(ctx)
    if b["construction"]:
        if not b["months"]:
            out.append("срок строительства не указан (продолжительность в месяцах или даты "
                       f"разрешения на строительство — {SITE_DATA}) — период норматива "
                       "(т/период) в документе не назван")
        elif b["months_src"] == "permit":
            out.append(f"период строительства принят по сроку действия разрешения на "
                       f"строительство ({b['months']} мес.) — уточните продолжительность "
                       f"строительства по ПОС (срок в месяцах, даты начала и окончания — "
                       f"{SITE_DATA})")
    elif not ctx.period.year:
        out.append("не указан отчётный год — норматив считается за конкретный период")


    per = norm_period(ctx)
    if ed228 and data and not b["construction"] and not _not_required(ctx) and not per["ok"]:
        raw = per["raw"]
        bad = (f" (задано «{_space(raw.get('start'))}» — «{_space(raw.get('end'))}», нужно "
               "ДД.ММ.ГГГГ, начало не позже окончания)" if raw else "")
        ker = ""
        cat_i = _variant(ctx) == "I"
        if cat_i:
            k = _ker_parts()
            ker = ("; для объекта I категории — срок действия комплексного экологического "
                   "разрешения (п. 6 Порядка, утверждённого " + _instr(k["act"]) + ")"
                   if k["act"] else "")
        out.append("не задан период действия нормативов (дата начала и окончания, "
                   f"{_STAT_PLACE}, либо {_PERIOD_PLACE}){bad}{ker} — расчёт по годам (п. 15) "
                   + ("и лимиты по годам (прил. 10, графы 9–16, 20–27) не заполнены" if cat_i
                      else "не выполнен"))







    replaced = {f"{_label(r)}: нет ни норматива образования (ООС/ПНООЛР), ни фактической массы "
                "по актам" for r in data
                if ((r.get("statistics") or {}).get("history") or r.get("invalid_project")
                    or (r["method"] == "project" and r["norm"] == 0)
                    or (ed228 and not b["construction"] and not r["norm"]
                        and (r.get("late_years") or r.get("late_flow"))))}
    try:
        out += [g for g in inv_gaps(ctx, data) if g not in out and g not in replaced]
    except Exception:
        pass

    no_inn: list[str] = []
    no_contract: list[str] = []
    foreign_seen: list[str] = []
    for r in data:
        label = _label(r)
        oth = r.get("other_stage") or {}
        stat = r.get("statistics") or {}
        late_any = ed228 and not b["construction"] and (r.get("late_years") or r.get("late_flow"))
        if stat.get("history") or stat.get("by_year"):
            out += [f"{label}: {_STAT_PLACE} — {problem}" for problem in stat["gaps"]]
        elif r.get("invalid_project") or r["method"] == "project" and r["norm"] == 0:
            pass
        elif not r["norm"] and late_any:



            pass
        elif not r["norm"]:
            out.append(f"{label}: нет ни проектного норматива" + (" этой стадии" if oth else "")
                       + ", ни фактического образования" + (" за период строительства"
                                                            if b["construction"] and r["years"]
                                                            else "")
                       + " — норматив не на чем обосновать (загрузите ООС/ПНООЛР или справки-акты)")
        elif r["method"] == "fact" and b["construction"]:
            out.append(f"{label}: норматив стройплощадки принят по фактическому образованию "
                       f"(справки-акты, данные учёта) — это масса за прошедшую часть периода "
                       f"строительства; уточните норматив на весь период по проектной "
                       f"документации (ООС/ПОС)")
        elif r["method"] == "fact" and ed228 and len(r.get("norm_years") or {}) < 3:
            n = len(r.get("norm_years") or {})
            fy = int(getattr(ctx.period, "year", 0) or 0)
            out.append(f"{label}: период наблюдений менее 3 лет, предшествующих году разработки "
                       f"(п. 11 Методических указаний): " + (
                           f"факт только за {n} год(а)" if n else
                           "ориентир по данным учёта движения отходов"
                           + (f" за {fy} г." if fy else " (отчётный год не указан)"))
                       + " — нужны данные за 3 года или расчёт по удельным показателям")
        elif r["method"] == "fact" and not ed228 and len(r.get("norm_years") or r["years"]) < 3:
            out.append(f"{label}: факт только за {len(r.get('norm_years') or r['years']) or 1} "
                       f"год(а) — для статистического метода нужны данные за 3 года или расчёт "
                       f"по удельным показателям")
        if r["method"] == "fact" and not b["construction"] and stat.get("specific") is None:
            out.append(_unit_norm_gap(label, ed228, b["unit"]))
        if ed228 and r.get("late_years") and not b["construction"]:
            late = ", ".join(str(y) for y in sorted(r["late_years"]))
            out.append(f"{label}: справки-акты за {late} г. — год разработки НООЛР "
                       f"({r.get('dev_year')}) и позже, в статистический расчёт не включены "
                       f"(п. 11 Методических указаний)"
                       + ("" if r["norm"] else _LATE_ONLY_TAIL))
        if ed228 and r.get("late_flow") and not b["construction"]:
            fy, fm = next(iter(sorted(r["late_flow"].items())))
            out.append(f"{label}: данные учёта движения отходов за {fy} г. (образовано {_f(fm)} т) "
                       f"— год разработки НООЛР ({r.get('dev_year')}) и позже, нормативом не "
                       f"приняты: статистический метод — по годам, предшествующим году "
                       f"разработки (п. 11 Методических указаний)"
                       + ("" if r["norm"] or r.get("late_years") else _LATE_ONLY_TAIL))
        if oth:
            own = "строительство" if b["construction"] else "эксплуатация"
            out.append(f"{label}: в проектной документации норматив дан только для стадии "
                       f"«{oth['stage']}»" + (f" ({_f(oth['value'])} {oth['unit']})"
                                              if oth.get("value") is not None else "")
                       + f" — в документ ({b['unit']}) не принят, "
                       + ({"unit": "норматив принят по удельным нормативам (расчёт)",
                           "fact": "норматив принят по фактическому образованию"}.get(
                               r["method"], "норматив не определён") if r["norm"] else
                          "норматив не определён")
                       + f"; уточните норматив стадии «{own}»")
        st_other = _stage_mismatch(r, b)
        if st_other:
            what = ("масса за период строительства" if st_other == "строительство"
                    else f"масса стадии «{st_other}»")
            out.append(f"{label}: норматив взят из таблицы проектной документации стадии "
                       f"«{st_other}» ({what}), а документ составлен в {b['unit']} — уточните "
                       f"норматив")
        p = r["plan"]






        exempt = _exempt_of(r, day, ed228)
        no_addr = [x for x in p["receivers"] if ed228 and _operator_status(r, x, day)
                   and not _space(x.get("address"))]
        if not p["kind"] and not (ed228 and exempt):
            out.append(f"{label}: цель передачи (обработка, утилизация, обезвреживание, "
                       f"размещение) не определена — {p['why']}; отход не включён в "
                       + ("подраздел 4.3" if ed228 else "подразделы 7.2 и 7.5"))
        if p["note"]:
            out.append(f"{label}: {p['note']}")
        if p["kind"] and not p["receivers"] and \
                not any(g.startswith(f"{label}: не указан получатель отхода") for g in out):
            out.append(f"{label}: получатель отхода не указан ("
                       + ("графа 11 прил. 6" if ed228 else "графа 8 прил. 7/11")
                       + " Методических указаний)")
        for x in p["receivers"]:
            if not x["inn"] and x["name"] not in no_inn:
                no_inn.append(x["name"])
            if (p["kind"] or (ed228 and exempt)) and not x["contract"] \
                    and x["name"] not in no_contract:
                no_contract.append(x["name"])



            end = _contract_expired(x.get("term"), day) if x.get("contract") else None
            if end:
                out.append(f"{label} ({_code(r['fkko'])}): договор {x['contract']} с {x['name']} "
                           f"действовал до {end.strftime('%d.%m.%Y')} — раньше даты "
                           + ("НООЛР" if ed228 else "проекта НООЛР")
                           + f" ({day.strftime('%d.%m.%Y')}); укажите действующий договор ("
                           + ("графы 12–13 прил. 6" if ed228 else "графы 9–10 прил. 7 и 11")
                           + f") — документ выпущен как {DRAFT_PREFIX}")
            if x["foreign"] and x["foreign"] not in foreign_seen:
                foreign_seen.append(x["foreign"])
                out.append(f"{x['name']}: {x['foreign']} — договор в ПНООЛР не указан "
                           f"(нужен договор организации с получателем или перевозчиком)")


        need = ((p["kind"] in _PLACE and not any(x.get("groro") for x in p["receivers"]))
                or not p["kind"] or any(not x.get("term") for x in no_addr))
        for x in (no_addr if need else []):
            who = ("регионального оператора по обращению с ТКО"
                   if _operator_status(r, x, day) == "regop" else
                   "федерального оператора по обращению с отходами I–II классов")
            out.append(f"{label}: получатель {x['name']} — по договору {x['contract']} статус "
                       f"{who}: объект ГРОРО, срок договора и цель передачи можно не указывать "
                       f"только при указании полного наименования и адреса оператора и "
                       f"реквизитов договора (п. {'16' if _variant(ctx) == 'I' else '18'} 3) "
                       f"Методических указаний) — адрес оператора не указан, исключение не "
                       f"применено; впишите место нахождения оператора по договору "
                       f"({_OPERATOR_ADDRESS_KEY})")
        if p["kind"] in _PLACE and not exempt and not any(x.get("groro") for x in p["receivers"]):
            out.append(f"{label}: не указан объект размещения в ГРОРО ("
                       + ("графа 14 прил. 6" if ed228 else "графа 11 прил. 11") + ")")
    if no_inn:
        out.append("не указан ИНН получателей отходов ("
                   + ("графа 11 прил. 6" if ed228 else "графа 8 прил. 7 и 11") + "): "
                   + "; ".join(no_inn))
    if no_contract:
        out.append("нет договора организации с получателем ("
                   + ("графы 12–13 прил. 6" if ed228 else "графы 9–10 прил. 7 и 11")
                   + " — дата, номер и срок договора): " + "; ".join(no_contract)
                   + " — загрузите договоры")
    out += _contract_gaps(ctx, data, ed228)

    sites = accumulation_sites(ctx)
    if not sites:


        out.append("не описаны места накопления отходов (МВНО: номер, наименование, "
                   "вместимость, отходы — загрузите раздел ООС/ПНООЛР или впишите вручную: "
                   f"{SITE_DATA}) — " + ("подраздел 4.1" if ed228 else "раздел 6")
                   + " без таблицы")
    else:
        for n, s in enumerate(sites, start=1):
            num = _site_no(s, n)
            if not (_num(s.get("capacity_m3")) or _num(s.get("volume_m3"))
                    or _num(s.get("capacity_t"))):
                out.append(f"МВНО № {num}: вместимость в проектной документации не указана")
            if not [w for w in s.get("wastes") or [] if isinstance(w, dict)]:
                txt = _quote(s.get("wastes_text"))
                out.append(f"МВНО № {num}: отходы по ФККО к месту накопления не привязаны"
                           + (f" (в описании — «{txt}»)" if txt else ""))
        loose = [r for r in data if not r["sites"]]
        if loose:
            out.append("место накопления по проектной документации не указано для: "
                       + "; ".join(_label(r) for r in loose) + " — уточните МВНО")
        out.append("предельное количество накопления отходов (графы 9–10 прил. "
                   + ("4" if ed228 else "5") + ") в исходных данных не указано")


        out.append("карта-схема расположения мест накопления отходов ("
                   + ("п. 21 и графа 1 приложения № 4" if ed228 else "п. 21.1, 26")
                   + " Методических указаний) в базе отсутствует — прикладывается к проекту")
    own_oro = _space(extra.get("own_oro"))
    if not own_oro:
        out.append("не указано, есть ли собственные объекты размещения отходов (наименование, "
                   f"№ в ГРОРО — {SITE_DATA}) — "
                   + ("подраздел 4.5 и раздел 5" if ed228 else "подраздел 7.4 и раздел 8")
                   + " без собственных ОРО")
    elif ed228 and not _oro_inventory(ctx):
        out.append("не указаны результаты инвентаризации собственных ОРО (п. "
                   + ("16" if _variant(ctx) == "I" else "18")
                   + " 5) Методических указаний; дата и номер документа — " + SITE_DATA + ") — "
                     "обоснование планируемого размещения в подразделе 4.5 без реквизитов "
                     "инвентаризации")
    if not any(r["method"] == "unit" for r in data) and \
            any(r["method"] in ("fact", "") and not (r.get("statistics") or {}).get("history")
                for r in data):
        out.append("нет исходных данных для расчёта по типовым формулам (вкладка РАЗРАБОТКА → "
                   "ООС: численность, материалы, лампы, нормативы накопления)")
    deps = [d for d in (extra.get("departments") or []) if isinstance(d, dict)]
    if not deps and not ed228:

        out.append("раздел «Сведения о хозяйственной и иной деятельности» (п. 17: краткая "
                   "характеристика и показатели деятельности, блок-схемы технологических "
                   "процессов по подразделениям) пишется экологом по исходным данным "
                   "предприятия (в документе — процессы образования отходов из базы)")
    if ed228:
        out += _gaps_228(ctx, data, deps)
    return list(dict.fromkeys(out))


def _oro_inventory(ctx: ReportContext) -> str:
    """Реквизиты результатов инвентаризации собственных ОРО (п. 16 5), 18 5)
    № 228) из базы: extra.own_oro_inventory — строка или {date, number,
    title}; нет — пусто (пробел)."""
    raw = _extra(ctx).get("own_oro_inventory")
    if isinstance(raw, dict):
        parts = [_space(raw.get("title")),
                 (f"№ {_space(raw.get('number'))}" if _space(raw.get("number")) else ""),
                 (f"от {_space(raw.get('date'))}" if _space(raw.get("date")) else "")]
        return " ".join(x for x in parts if x)
    return _space(raw)


_GEE_WASTE = re.compile(r"горн\w*\s+выработ", re.I)


def _gaps_228(ctx: ReportContext, data: list[dict], deps: list[dict]) -> list[str]:
    """Пробелы, которых требует только № 228: код ФККО не из 11 цифр (п. 13 —
    письмо в Росприроднадзор для отхода не из ФККО), ГЭЭ при ликвидации
    горных выработок отходами (п. 16 2), 18 2)), отход нескольких
    подразделений (п. 15 — расчёт по подразделениям)."""
    out: list[str] = []
    for r in data:
        code = _digits(r.get("fkko"))
        if code and len(code) != 11:
            out.append(f"{_label(r)}: код ФККО «{r.get('fkko')}» не из 11 цифр — проверьте; если "
                       "вид отходов не включён в ФККО, укажите класс опасности и реквизиты "
                       "письма в территориальный орган Росприроднадзора о подтверждении "
                       "отнесения к классу опасности (п. 13 Методических указаний)")
    own = [x for x in (_extra(ctx).get("own_treatment") or []) if isinstance(x, dict)]
    for x in own:
        if _GEE_WASTE.search(str(x.get("process") or "")) and not _space(x.get("gee")):
            out.append(f"{_space(x.get('name')) or 'отход'}: использование отходов для "
                       "ликвидации горных выработок — укажите реквизиты положительного "
                       "заключения государственной экологической экспертизы (п. "
                       + ("16" if _variant(ctx) == "I" else "18")
                       + " 2) Методических указаний; в записи собственного обращения с "
                         "отходами — " + SITE_DATA + ")")
    if _variant(ctx) == "I":
        placed = [r for r in data if r["plan"]["kind"] in _PLACE and r["norm"]]


        with_no = [r for r in placed if any(x.get("groro") for x in r["plan"]["receivers"])]
        without = [r for r in placed if r not in with_no]
        if with_no:
            out.append("наименование объекта размещения отходов получателя (графа 6 прил. 10) в "
                       "исходных данных не указано — в таблице прочерк, указан только номер "
                       "объекта в ГРОРО (по договору): " + "; ".join(_label(r) for r in with_no))
        if without:
            out.append("наименование и номер объекта размещения отходов получателя в ГРОРО "
                       "(графы 6–7 прил. 10) в исходных данных не указаны — в таблице прочерки: "
                       + "; ".join(_label(r) for r in without))
        per = norm_period(ctx)
        if per["ok"] and len(per["years"]) > 8:
            ny = len(per["years"])
            out.append(f"период действия нормативов — {ny} календарных лет "
                       f"({per['start']:%d.%m.%Y}–{per['end']:%d.%m.%Y}), в образце прил. 10 — "
                       "8 граф по годам (графы 9–16, 20–27): в таблице лимитов граф больше — "
                       f"по годам графы 9–{8 + ny} и {12 + ny}–{11 + 2 * ny}; проверьте период")
    for r in data:
        names = [_space(d.get("name")) for d in deps
                 if r["fkko"] in {_digits(c) for c in (d.get("wastes") or [])}]
        if len(names) > 1:
            out.append(f"{_label(r)}: образуется в нескольких подразделениях ("
                       + "; ".join(n or "без наименования" for n in names)
                       + ") — расчёт по каждому подразделению (п. 15 Методических указаний) не "
                         "выполнен: нормативы и плановые показатели по подразделениям в "
                         "исходных данных не указаны; приведён расчёт по объекту в целом")
    return out





def _para(doc, text: str, **kw):
    from ecodoc.development.waste_inventory import docx_para
    return docx_para(doc, text, **kw)


def _table(doc, header: list[str], rows_: list[list], **kw):
    from ecodoc.development.waste_inventory import docx_table
    return docx_table(doc, header, rows_, **kw)


def _caption(doc, st: dict, title: str):
    from ecodoc.core import docx_base
    st["tables"] += 1
    return docx_base.table_caption(doc, st["tables"], title)


def _heading(doc, text: str, level: int = 1):
    from ecodoc.core import docx_base
    return docx_base.heading(doc, text, level)


def _toc_8(ctx: ReportContext) -> str:
    """Раздел 8: I категория — п. 22 и прил. 12, иначе п. 24 и прил. 13."""
    return _TOC_8_I if _cat(_main_object(ctx)) == "I" else _TOC[8]


def _sec_title(doc, ctx: ReportContext, st: dict) -> None:
    """Титульный лист по прил. 1: гриф «УТВЕРЖДАЮ», название, объект НВОС
    (наименование, код и категория — только при наличии), адрес с кадастровым
    номером, наименование ЮЛ/ИП, ответственный исполнитель, населённый пункт,
    год."""
    draft, req, b = st["draft"], st["req"], st["basis"]
    o = _main_object(ctx)



    year = _doc_day(st.get("mu") or mu_edition(ctx)).year
    for i, line in enumerate(_approval_lines(ctx, req, draft, year)):
        _para(doc, line, bold=(i == 0), align="right")
    for _ in range(4):
        doc.add_paragraph()
    if _ed228(st):


        _para(doc, "НОРМАТИВЫ ОБРАЗОВАНИЯ ОТХОДОВ", bold=True, align="center", size=16)
        _para(doc, "И ЛИМИТЫ НА ИХ РАЗМЕЩЕНИЕ", bold=True, align="center", size=16)
        _para(doc, "(НООЛР)", bold=True, align="center", size=14)
    else:
        _para(doc, "ПРОЕКТ", bold=True, align="center", size=16)
        _para(doc, "НОРМАТИВОВ ОБРАЗОВАНИЯ ОТХОДОВ", bold=True, align="center", size=16)
        _para(doc, "И ЛИМИТОВ НА ИХ РАЗМЕЩЕНИЕ", bold=True, align="center", size=16)
        _para(doc, "(ПНООЛР)", bold=True, align="center", size=14)
    doc.add_paragraph()
    name = _space(o.name) if o else ""
    if name:
        if b["construction"]:
            _para(doc, "для строительной площадки", align="center")
        _para(doc, name.upper(), bold=True, align="center")
    elif draft:
        _para(doc, _mark("наименование объекта НВОС (как в выписке из реестра)", True),
              align="center")
    line = _code_category(o)
    if line:
        _para(doc, line[:1].upper() + line[1:], align="center")
    addr = _object_address(ctx)
    if addr:
        _para(doc, f"по адресу: {addr}", align="center")
    doc.add_paragraph()
    _para(doc, req["view"]["name"] or req["view"]["short_name"] or
          _mark("наименование организации", draft), bold=True, align="center", size=13)
    for _ in range(4):
        doc.add_paragraph()
    who = _executor(ctx) or _mark("ответственный исполнитель (должность, ФИО)", draft)
    _para(doc, ("Ответственный исполнитель ____________ " + who).strip())
    for _ in range(2):
        doc.add_paragraph()
    city = _city(ctx)
    if city:
        _para(doc, city, align="center")
    _para(doc, f"{year} г.", align="center")
    doc.add_page_break()


def _methods_count(data: list[dict]) -> list[str]:
    labels = (("project", "по показателям проектной документации"),
              ("unit", "по удельным отраслевым нормативам (расчёт по исходным данным)"),
              ("fact", "по фактическим объёмам образования отходов (данные учёта)"),
              ("", "не определены (нет данных)"))
    out = []
    for key, label in labels:
        n = sum(1 for r in data if r["method"] == key)
        if n:
            out.append(f"{label} — {n} {_plural(n, _VID)}")
    return out


def _sec_intro(doc, ctx: ReportContext, st: dict) -> None:
    data, b = st["data"], st["basis"]
    o = _main_object(ctx)
    _heading(doc, _TOC[0], 1)
    who = _org_short(ctx, st["req"]) if st["req"]["view"]["name"] else ""
    obj = ""
    if o is not None and _space(o.name):
        cc = _code_category(o).replace("код объекта НВОС ", "код ")
        obj = f" по объекту НВОС «{_space(o.name)}»" + (f" ({cc})" if cc else "")
    p = _mu_1021_parts()
    _para(doc, (
        f"Проект нормативов образования отходов и лимитов на их размещение (далее — ПНООЛР) "
        f"разработан{(' для ' + who) if who else ''}{obj} в соответствии со ст. 18 "
        f"Федерального закона от 24.06.1998 № 89-ФЗ «Об отходах производства и потребления» "
        f"и {_mu_title_instr(p['title']) or 'Методическими указаниями'}"
        + (f", утверждёнными {_instr(p['act'])}" if p["act"] else "")
        + " (" + (f"{p['reg']}; " if p["reg"] else "") + "далее — Методические указания)."),
        align="justify")
    if _not_required(ctx):
        cl = _cats_label(ctx, derived=False)
        lead = ((f"Объекты организации относятся к {cl} категори{'ям' if ' и ' in cl else 'и'}. "
                 if len(ctx.objects) > 1 else f"Объект относится к {cl} категории. ") if cl
                else "")
        _para(doc, (
            f"{lead}Нормативы образования отходов и лимиты на их размещение разрабатываются для "
            f"объектов НВОС I и II категорий (п. 4 Методических указаний), поэтому для данного "
            f"объекта документ выпущен как расчётно-справочный."), align="justify")
    if b["construction"]:
        pt = period_text(b)
        _para(doc, (
            "Объект НВОС — строительная площадка: нормативы образования отходов приняты на "
            "период строительства и приводятся в тоннах за период строительства (т/период)"
            + (f"; {pt}" if pt else "") + "."), align="justify")
    parts = _methods_count(data)
    if parts:
        _para(doc, "Нормативы образования отходов определены: " + "; ".join(parts) + ".",
              align="justify")
    totals = class_totals(data)
    by_cls = [t for t in totals if t["cls"] not in (None,)]
    total = totals[-1]
    if data:
        cls_txt = ", ".join(f"{t['label'].replace(' класс', '')} класса — {t['n']}"
                            if t["cls"] else f"{t['label']} — {t['n']}" for t in by_cls)
        tail = ""
        if total["t"] is not None:
            desc = "максимум за календарный год" if total["by_year"] else "суммарный норматив образования"
            tail = f"; {desc} — {_f(total['t'])} {b['unit']}"
            if total["m3"] is not None and not total["m3_missing"]:
                tail += f" ({_f(total['m3'])} м³)"
        _para(doc, f"Всего в проекте {len(data)} {_plural(len(data), _VID)} отходов"
                   + (f" ({cls_txt})" if cls_txt else "") + tail + ".", align="justify")


def _sec_1(doc, ctx: ReportContext, st: dict, head: bool = True) -> None:
    """Раздел 1 (п. 16): наименования, ОПФ, место нахождения, ОГРН, ИНН, коды,
    вид деятельности, связь, руководитель и ответственные, объект НВОС,
    подразделения, собственные ОРО. Скрытое стражем и пустое — прочерк.
    head=False — та же таблица справочно во «Введении» (№ 228: раздела
    «Общие сведения» нет)."""
    draft, req, b = st["draft"], st["req"], st["basis"]
    v = req["view"]
    org = ctx.organization
    o = _main_object(ctx)
    extra = _extra(ctx)
    ip = bool(getattr(org, "is_individual", False))
    if head:
        _heading(doc, _TOC[1], 1)

    hidden = req.get("hidden") or {}

    def val(x, need="", field=""):


        if field and field in hidden:
            return NA
        return x or (_mark(need, draft) if need else "") or NA

    opf = getattr(org, "legal_form", "") or ""
    title = _head_title(ctx)
    short, _raw = _signer(ctx, req)
    rows_ = []
    if ip:
        rows_ += [["Фамилия, имя, отчество индивидуального предпринимателя",
                   val(_raw or v["name"], "ФИО ИП")],
                  ["Место жительства (адрес регистрации)", val(v["address"], "адрес", "address")],
                  ["ОГРНИП", val(v["ogrn"], "ОГРНИП", "ogrn")],
                  ["ИНН", val(v["inn"], "ИНН", "inn")]]
    else:
        rows_ += [["Полное наименование", val(v["name"], "полное наименование")],
                  ["Сокращённое наименование",
                   val(_org_short(ctx, req) if v["short_name"] or v["name"] else "",
                       field="short_name")],
                  ["Организационно-правовая форма", val(_OPF_NAMES.get(opf, ""))],
                  ["Место нахождения (юридический адрес)",
                   val(v["address"], "юридический адрес", "address")],
                  ["ОГРН", val(v["ogrn"], "ОГРН", "ogrn")],
                  ["ИНН / КПП", f"{v['inn'] or NA} / {v['kpp'] or NA}"]]
    if v["okpo"] or "okpo" in hidden:
        rows_.append(["ОКПО", v["okpo"] or NA])
    rows_ += [["ОКВЭД (основной вид деятельности)",
               val(_okved_text(ctx, v["okved"]), "ОКВЭД", "okved")],
              ["ОКТМО (объекта НВОС)", val(_space(getattr(o, "oktmo", "")) if o else "")],
              ["Телефон", val(v["phone"], "", "phone")],
              ["Адрес электронной почты", val(v["email"], "", "email")]]
    if not ip:
        head = " ".join(x for x in (title, short) if x) if short else ""
        rows_.append(["Руководитель (должность, фамилия и инициалы)",
                      val(head, "ФИО руководителя")])
    rows_.append(["Лица, ответственные за обращение с отходами (должность, ФИО)",
                  val(_responsible(ctx), "ответственный за обращение с отходами")])
    pek = _pek_responsible(ctx)
    if pek:
        rows_.append(["Ответственный за производственный экологический контроль", pek])
    if o is not None:
        rows_ += [["Объект НВОС", val(_space(o.name), "наименование объекта")],
                  ["Код объекта НВОС", val(_space(o.code))],
                  ["Категория объекта НВОС", val(_cat(o))],
                  ["Адрес объекта", val(_object_address(ctx), "адрес объекта")]]
        ext = _extract_for(ctx, o)
        if ext.get("number"):
            rows_.append(["Выписка из государственного реестра объектов НВОС",
                          f"№ {ext['number']}" + (f" от {ext['date']}" if ext.get("date") else "")
                          + (f", {ext['authority']}" if ext.get("authority") else "")])
    deps = [d for d in (extra.get("departments") or []) if isinstance(d, dict) and d.get("name")]
    if deps:
        subdiv = "; ".join(_space(d["name"]) for d in deps)
    elif b["construction"] and o is not None and _space(o.name):
        subdiv = f"строительная площадка объекта «{_space(o.name)}»"
    else:
        subdiv = ""
    rows_.append(["Структурные подразделения, в результате деятельности которых образуются "
                  "отходы", val(subdiv, "подразделения (цеха, участки)")])
    rows_.append(["Самостоятельно эксплуатируемые (собственные) объекты размещения отходов",
                  val(_space(extra.get("own_oro")))])
    _caption(doc, st, "Общие сведения")
    _table(doc, ["Показатель", "Сведения"], rows_, widths_cm=[7, 10], font_size=11)


def _sec_2(doc, ctx: ReportContext, st: dict, head: bool = True) -> None:
    """Раздел 2 (п. 17): вид деятельности, для стройплощадки — объект
    строительства и РНС (данные базы), процессы образования отходов и
    обращение — таблицей (сырьё и продукция — только по extra.departments).
    head=False — справочно во «Введении» по № 228: без заголовка и без
    пометки о блок-схемах п. 17 (в № 228 этого требования нет)."""
    data, draft, b = st["data"], st["draft"], st["basis"]
    o = _main_object(ctx)
    extra = _extra(ctx)
    if head:
        _heading(doc, _TOC[2], 1)
    okved = _okved_text(ctx, st["req"]["view"]["okved"])
    if okved:
        _para(doc, f"Основной вид деятельности (ОКВЭД) — {okved}.", align="justify")
    if b["construction"] and o is not None:
        oks = _space(getattr(o, "oks_name", "")) or _space(o.name)
        permit = _space(getattr(o, "permit_number", ""))
        text = f"На объекте НВОС ведётся строительство объекта капитального строительства «{oks}»"
        if permit:
            text += (f" по разрешению на строительство № {permit}"
                     + (f" от {_space(o.permit_date)}" if _space(o.permit_date) else "")
                     + (f" (срок действия — до {_space(o.permit_valid_until)})"
                        if _space(o.permit_valid_until) else ""))
        _para(doc, text + ".", align="justify")
        exp = extra.get("expertise") if isinstance(extra.get("expertise"), dict) else {}
        if exp.get("number"):
            _para(doc, ("Проектная документация получила положительное заключение экспертизы "
                        f"№ {_space(exp['number'])}" + (f" от {_space(exp['date'])}"
                                                         if exp.get("date") else "")
                        + (f" ({_space(exp['body'])})" if exp.get("body") else "") + "."),
                  align="justify")
    elif draft and head:
        _para(doc, _mark("краткая характеристика и показатели хозяйственной деятельности, "
                         "блок-схемы технологических процессов по подразделениям (п. 17)", True))
    deps = [d for d in (extra.get("departments") or []) if isinstance(d, dict)]
    _para(doc, "Процессы, в результате которых образуются отходы, и операции по обращению с "
               "отходами:", align="justify")
    if deps:
        table = []
        for d in deps:
            codes = {_digits(c) for c in (d.get("wastes") or [])}
            names = [_label(r) for r in data if r["fkko"] in codes] or [NA]
            table.append([_space(d.get("materials")) or NA,
                          _space(d.get("process") or d.get("name")) or NA,
                          _space(d.get("product")) or NA, "; ".join(names),
                          _space(d.get("handling")) or NA])
        _caption(doc, st, "Сведения о хозяйственной деятельности по подразделениям")
        _table(doc, ["Используемое сырьё, материалы, полуфабрикаты",
                     "Производственные операции (без детализации)",
                     "Производимая продукция (услуги, работы)", "Образующиеся отходы",
                     "Операции по обращению с отходами"],
               table, widths_cm=[3.5, 4, 3, 4, 3], font_size=9)
        return
    table = [[str(i), _origin(r, draft), f"{_label(r)} ({_code(r['fkko'])})", plan_text(r)]
             for i, r in enumerate(data, start=1)]
    _caption(doc, st, "Процессы образования отходов и обращение с ними")
    _table(doc, ["№ п/п", "Процесс (операция), в результате которого образуется отход",
                 "Образующийся отход (код по ФККО)", "Операции по обращению с отходом"],
           table, widths_cm=[1, 5.5, 5.5, 5], font_size=9,
           empty_text="Сведения об отходах отсутствуют")


def _origin(r: dict, draft: bool) -> str:
    """Происхождение: формулировка ООС/справочника ФККО как есть; типовая по
    группе — только в черновике с «уточните», в чистовике прочерк (gap)."""
    if not r.get("origin"):
        return NA
    if r.get("origin_typical"):
        return r["origin"] + " (типовой процесс — уточните)" if draft else NA
    return r["origin"]


_COMP_MARK = re.compile(r"\s*\[состав[^\[\]]*\]\s*$")
_PCT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")


def _composition(r: dict, draft: bool) -> str:
    """Состав: в черновике — с пометкой неполноты; в чистовике без служебной
    пометки, а распознанный не полностью (флаг или сумма не 99–101 %) — прочерк
    (gap «состав распознан не полностью» остаётся)."""
    from ecodoc.core.docx_base import pct_comma
    if draft:
        return pct_comma(r.get("composition") or "") or NA
    if r.get("composition_incomplete"):
        return NA
    text = str(r.get("composition_plain") or _COMP_MARK.sub("", str(r.get("composition") or "")))
    text = pct_comma(text).strip()
    if not text:
        return NA
    vals = [float(x.replace(",", ".")) for x in _PCT.findall(text)]
    if vals and not 99 <= sum(vals) <= 101:
        return NA
    return text


def _bio_labels(r: dict) -> list[str]:
    """Протоколы биотестирования отхода (свои — collect не включает чужую серию)."""
    out = []
    for lab in r.get("protocols") or []:
        s = _space(lab)
        if "био" in s.lower() or "тотх" in s.lower():
            out.append(re.sub(r"^биотест\s*", "", s, flags=re.I).split(":")[0].strip())
    return [x for x in dict.fromkeys(out) if x]


def _sec_3(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 3 (п. 18, прил. 2) и подтверждение класса — по факту базы:
    паспорта (загружен / сформирован программой и подлежит утверждению /
    сведений нет) и протоколы биотестирования V класса (свои)."""
    from ecodoc.development.waste_inventory import docx_bullets
    data, draft = st["data"], st["draft"]
    _heading(doc, _TOC[3], 1)
    _para(doc, "Перечень образующихся видов отходов:", align="justify")
    table = [[str(i), r["name"] or NA, _code(r["fkko"]), _roman(r["hazard"]), _origin(r, draft),
              r.get("agg") or NA, _composition(r, draft)] for i, r in enumerate(data, start=1)]
    _caption(doc, st, "Сведения об образуемых отходах (по образцу приложения № 2 к "
                      "Методическим указаниям)")
    _table(doc, ["№ п/п", "Наименование вида отходов", "Код по ФККО", "Класс опасности",
                 "Происхождение или условия образования",
                 "Агрегатное состояние и физическая форма", "Состав, %"],
           table, widths_cm=[0.9, 4.2, 2.4, 1.3, 3.2, 2.4, 3.1], font_size=8,
           empty_text="Сведения об отходах отсутствуют")
    _class_evidence(doc, data, "18")


def _class_evidence(doc, data: list[dict], point: str) -> None:
    """После таблицы сведений об образуемых отходах: ссылка на ФККО (№ 1021 —
    п. 18, № 228 — п. 13) и подтверждение класса по факту базы — паспорта
    (загружен / сформирован программой и подлежит утверждению / сведений нет)
    и протоколы биотестирования V класса (свои)."""
    from ecodoc.development.waste_inventory import docx_bullets
    if not data:
        return
    if all(len(r.get("fkko") or "") == 11 for r in data):
        _para(doc, "Наименования видов отходов, коды и классы опасности приняты по федеральному "
                   f"классификационному каталогу отходов (п. {point} Методических указаний).",
              align="justify")
    iv = [r for r in data if r["hazard"] in (1, 2, 3, 4)]
    if iv:
        have = [r for r in iv if r.get("passport")]
        gen = [r for r in iv if not r.get("passport") and r.get("passport_generated")]
        none = [r for r in iv if not r.get("passport") and not r.get("passport_generated")]
        _para(doc, "Паспорта отходов I–IV классов опасности:", align="justify")
        items = []
        if have:
            items.append("паспорта имеются: " + "; ".join(_label(r) for r in have))
        by_date: dict[str, list[str]] = {}
        for r in gen:
            by_date.setdefault(_ru_date(r["passport_generated"]), []).append(_label(r))
        for d, names in by_date.items():
            items.append(f"паспорта сформированы программой {d} и подлежат утверждению: "
                         + "; ".join(names))
        if none:
            items.append("сведения о паспортах в исходных данных отсутствуют: "
                         + "; ".join(_label(r) for r in none))
        docx_bullets(doc, [x + "." for x in items])
    v = [r for r in data if r["hazard"] == 5]
    if v:
        items = []
        bio = [(r, _bio_labels(r)) for r in v]
        for r, labels in bio:
            if labels:
                items.append(f"{_label(r)} — {', '.join(labels)}")
        missing = [_label(r) for r, labels in bio if not labels]
        if missing:
            items.append("протоколы биотестирования в исходных данных отсутствуют: "
                         + "; ".join(missing))
        _para(doc, "Отнесение отходов к V классу опасности (протоколы биотестирования):",
              align="justify")
        docx_bullets(doc, [x + "." for x in items])


def _stat_fmt(value) -> str:
    """Числа истории с явным нулём и до 15 значащих цифр, как при вводе Excel."""
    d = _dec(value)
    if d is None:
        return NA
    if not d:
        return "0"
    return format(Decimal(f"{d:.15g}").normalize(), "f").replace(".", ",")


def _norm_cells(r: dict) -> list[str]:
    """Две графы рекомендуемых образцов. Годовой итог приводится отдельно."""
    stat = r.get("statistics")
    if stat:
        if stat["specific"] is None:
            return [NA, NA]
        return ["т/" + stat["unit"], _stat_fmt(stat["specific"])]
    return [r["unit"] if r["norm"] is not None else NA, _stat_fmt(r["norm"])]


def _norm_result(doc, r: dict) -> None:
    stat = r.get("statistics")
    if stat:
        if not stat["ready"]:
            _para(doc, "Статистический расчёт не подтверждён. " + stat["gaps"][0].capitalize() + ".",
                  bold=True)
        if stat["annual"] is not None:
            lead = "Максимальное годовое" if stat["by_year"] else "Годовое"
            _para(doc, f"{lead} образование отхода по плану — {_f(stat['annual'])} т/год.", bold=True)
        return
    if r["method"] == "project" and r["norm"] == 0:
        _para(doc, "Проверьте применимость нулевого норматива для этой стадии.", bold=True)
        return
    _para(doc, "Предлагаемый норматив образования отхода — "
               + (f"{_f(r['norm'])} {r['unit']}" if r["norm"] else "не определён") + ".", bold=True)


def _stat_word(doc, stat: dict, edition: str) -> None:
    """Подраздел обоснования. Отношения по годам имеют равный вес."""
    history = stat["history"]
    _para(doc, f"Расчёт по фактическим объёмам образования отходов (п. "
               f"{'11' if edition == '228' else '12'} Методических указаний). "
               "За каждый год Ноᵢ = Мᵢ / Qᵢ, где Мᵢ — образование отхода в тоннах, "
               "Qᵢ — количество использованного сырья или произведённой продукции. "
               "Основания расчёта указаны в таблице и перечне приложений.", align="justify")
    _table(doc, ["Год", "Мᵢ, т", "Сырьё или продукция", "Qᵢ", "Ед.", "Ноᵢ, т/ед.",
                 "Источник данных"],
           [[str(h["year"] or NA), _stat_fmt(h["mass"]), h["basis"] or NA,
             _stat_fmt(h["volume"]), h["unit"] or NA, _stat_fmt(h["specific"]), h["source"] or NA]
            for h in history], widths_cm=[1.4, 1.8, 3.2, 1.9, 1.4, 2.4, 4.2], font_size=9)
    if stat["specific"] is not None:
        terms = " + ".join(f"{_stat_fmt(h['mass'])}/{_stat_fmt(h['volume'])}" for h in history)
        _para(doc, f"Но = ({terms}) / {len(history)} = {_stat_fmt(stat['specific'])} т/{stat['unit']}. "
                   "Среднее вычислено без промежуточного округления удельных показателей.")
    if stat["plan_volume"] is not None:
        _para(doc, f"Годовой план на каждый год срока действия — {_stat_fmt(stat['plan_volume'])} "
                   f"{stat['unit'] or NA}. Основание — {stat['plan_source'] or NA}.")
    if stat["by_year"]:
        _para(doc, "Для каждого года Го = Но × П, где П — плановое количество за календарный год. "
                   "Значения и документы приведены в расчёте максимального образования за год.")
    elif stat["annual"] is not None:
        _para(doc, f"Го = Но × П = {_stat_fmt(stat['specific'])} × {_stat_fmt(stat['plan_volume'])}"
                   f" = {_f(stat['annual'])} т/год.")
    if stat["reference"] is not None:
        _para(doc, f"Справочный ориентир по учёту — {_f(stat['reference'])} т/год. "
                   "В расчёт удельного показателя не входит.")


def _stat_period_table(doc, stat: dict, per: dict) -> None:
    if stat["by_year"] and per["ok"]:
        _table(doc, ["Год", f"План, {stat['unit'] or NA}", f"Но, т/{stat['unit'] or NA}",
                     "Образование, т", "Основание плана"],
               [[str(p["year"]), _stat_fmt(p["volume"]), _stat_fmt(stat["specific"]),
                 _stat_fmt(p["annual"]), p["source"] or NA] for p in stat["plans"]],
               widths_cm=[1.6, 2.5, 3.1, 2.7, 6], font_size=9)
        if stat["annual"] is None:
            _para(doc, "Максимум за срок не определён. Сверьте план и источники по всем годам.")
        else:
            peak = ", ".join(str(p["year"]) for p in stat["plans"] if p["annual"] == stat["annual"])
            _para(doc, f"Максимальное годовое образование по плану — {_f(stat['annual'])} т "
                       f"({peak}).")
        return
    if stat["annual"] is None:
        _para(doc, "Годовое образование по плану не рассчитано. Суммы по учёту справочные.")
        return
    if per["ok"]:
        _table(doc, ["Год", f"План, {stat['unit']}", f"Но, т/{stat['unit']}", "Образование, т"],
               [[str(y), _stat_fmt(stat["plan_volume"]), _stat_fmt(stat["specific"]),
                 _f(stat["annual"])] for y in per["years"]], widths_cm=[2, 4, 4, 4], font_size=10)
        _para(doc, f"Максимальное годовое образование по плану — {_f(stat['annual'])} т.")
    else:
        _para(doc, "Укажите срок действия нормативов для расчёта по календарным годам.")


def _stat_sources(data: list[dict]) -> list[str]:
    documents = []
    for r in data:
        stat = r.get("statistics")
        if stat:
            documents.extend(h["source"] for h in stat["history"] if h["source"])
            documents.extend(p["source"] for p in stat["plans"] if p["source"])
            if stat["plan_source"]:
                documents.append(stat["plan_source"])
    return list(dict.fromkeys(documents))


def _sec_4(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 4 (п. 19): методы по разд. II, подраздел на каждый отход, в
    конце — общий перечень нормативов (прил. 3)."""
    data, b = st["data"], st["basis"]
    unit = b["unit"]
    _heading(doc, _TOC[4], 1)
    _para(doc, (
        "Нормативы образования отходов обоснованы в соответствии с разделом II Методических "
        "указаний: по показателям, характеризующим образование отходов, содержащимся в "
        "проектной документации, технологических регламентах, инструкциях и иных документах, "
        "по удельным отраслевым нормативам образования отходов, по сведениям о сроке службы "
        "материалов и изделий (п. 8); при отсутствии таких показателей — расчётом по "
        "материально-сырьевому балансу, экспериментальным методом или по фактическим объёмам "
        "образования отходов (статистический метод, п. 9)."), align="justify")
    parts = _methods_count(data)
    if parts:
        _para(doc, "Для отходов объекта применены: " + "; ".join(parts) + ".", align="justify")
    if b["construction"]:
        pt = period_text(b)
        _para(doc, "Нормативы образования отходов строительной площадки приводятся в тоннах за "
                   "период строительства (т/период)" + (f"; {pt}" if pt else "") + ".",
              align="justify")
    if any(r["method"] == "unit" for r in data):
        _para(doc, (
            "Расчёт по удельным показателям: М = N · Hу · ρ, где N — количество единиц "
            "(персонал, площадь, материалы, изделия), Hу — удельный норматив образования "
            "(норма накопления, норматив потерь материала), ρ — плотность отхода, т/м³."),
            align="justify")
    if not b["construction"] and any(r["method"] == "fact" and r.get("norm_years") for r in data):
        _para(doc, _AVG_FACT_TEXT, align="justify")
    for i, r in enumerate(data, start=1):
        _heading(doc, f"4.{i}. {r['name'] or 'Отход'} ({_code(r['fkko'])}, "
                      f"{_roman(r['hazard']) if r['hazard'] else 'класс не определён'})", 2)
        _sec_4_one(doc, ctx, r, b)
        _norm_result(doc, r)
    table = [[str(i), r["name"] or NA, _code(r["fkko"]), _roman(r["hazard"]),
              _origin(r, st["draft"]), *_norm_cells(r)]
             for i, r in enumerate(data, start=1)]
    _para(doc, "Общий перечень образующихся отходов с нормативами образования:", align="justify")
    _caption(doc, st, "Нормативы образования отходов (по образцу приложения № 3 к Методическим "
                      "указаниям)")
    _table(doc, ["№ п/п", "Наименование вида отходов", "Код отхода по ФККО",
                 "Класс опасности для ОС", "Происхождение вида отходов", "Единица измерения",
                 "Значение норматива образования отходов"],
           table, widths_cm=[0.9, 4.6, 2.4, 1.3, 3.8, 1.6, 2.2], font_size=8,
           empty_text="Сведения об отходах отсутствуют")


def _years_text(r: dict) -> str:
    """«2026 г. — 350 т» — справки-акты по годам (справочно). Масса актов без
    года — отдельно «без даты — 3,5 т»: она учтена в факте отчётного года
    (waste_inventory.collect, fact_undated — ЗБ-3), и без неё справка
    расходилась бы с фактом перечня и пробелом о превышении норматива (350 т
    против 353,5 т). В расчёт норматива «по факту» (years / norm_years) акты
    без года не входят, как и раньше."""
    out = "; ".join(f"{y} г. — {_f(m)} т" for y, m in sorted(r["years"].items()))
    if r.get("fact_undated"):
        out += f"; без даты — {_f(r['fact_undated'])} т"
    return out


def _sec_4_one(doc, ctx: ReportContext, r: dict, b: dict, edition: str = "1021") -> None:
    """Обоснование норматива одного отхода (подраздел 4.N по № 1021, 2.N по
    № 228): методы и пункты — METHODS_BY_EDITION[edition]."""
    METHODS = METHODS_BY_EDITION.get(edition, METHODS_BY_EDITION["1021"])
    unit = b["unit"]
    method = r["method"]
    acts_note = ""
    if r.get("act_codes"):
        acts_note = " (в справках-актах — код " + ", ".join(_code(c) for c in r["act_codes"]) + ")"
    if method == "unit" and r.get("calc"):
        c = r["calc"]
        _para(doc, f"Применён {METHODS['unit']} (стадия: {c['stage']}). Исходные данные и "
                   f"расчёт:", align="justify")
        for line in c["lines"]:
            _para(doc, "• " + line, size=11)
        if len(c["lines"]) > 1:
            _para(doc, f"Итого: {_f(c['t'])} т" + (f" ({_f(c['m3'])} м³)" if c["m3"] else "") + ".")
        if r.get("pnorm") is not None:
            _para(doc, f"Справочно — норматив по проектной документации (ООС/ПНООЛР): "
                   f"{_stat_fmt(r['pnorm'])} {unit}.")
        if r["years"]:
            _para(doc, "Справочно — фактическое образование по данным учёта: "
                  + _years_text(r) + acts_note + ".")
    elif method == "project":
        src = _src_label(ctx, r.get("nsrc") or {})
        m3 = ""
        if r.get("m3") is not None:
            m3 = f" ({_f(r['m3'])} м³" + (", объём — по плотности, указанной в проектной "
                                           "документации" if r.get("m3_calc") else "") + ")"
        if r["norm"] == 0:
            _para(doc, f"В проекте указано 0 {unit}. Источник — {src}.", align="justify")
        else:
            _para(doc, f"Норматив образования принят {METHODS['project']}: {src} — "
                       f"{_f(r['norm'])} {unit}{m3}.", align="justify")
        if r["years"]:
            _para(doc, "Справочно — фактическое образование по справкам-актам: "
                  + _years_text(r) + acts_note + ".", align="justify")
    elif (r.get("statistics") or {}).get("history"):
        _stat_word(doc, r["statistics"], edition)
    elif _variable(r):
        _para(doc, "План введён без данных об образовании отходов и выпуске продукции за базовый период.")
    elif method == "fact" and r.get("norm_years") and b["construction"]:
        ny = sorted(r["norm_years"].items())
        _para(doc, "Норматив принят по фактическому образованию отхода за период строительства "
                   f"— по справкам-актам{acts_note}:", align="justify")
        _table(doc, ["Год", "Фактическое образование, т"], [[str(y), _f(m)] for y, m in ny],
               widths_cm=[3, 5], font_size=10)
        _para(doc, "М = " + (" + ".join(_f(m) for _, m in ny) + " = " if len(ny) > 1 else "")
              + f"{_f(r['norm'])} {unit}.", align="justify")
    elif method == "fact" and r.get("norm_years"):

        ny = sorted(r["norm_years"].items())
        span = (f"{ny[0][0]}–{ny[-1][0]} гг." if len(ny) > 1 else f"{ny[0][0]} г.")
        _para(doc, f"Справочно — среднегодовое фактическое количество отхода за "
                   f"{span} — по справкам-актам за годы наблюдений:",
              align="justify")
        _table(doc, ["Год", "Масса по актам, т"], [[str(y), _f(m)] for y, m in ny],
               widths_cm=[3, 5], font_size=10)
        short = ("Период наблюдений менее трёх лет, предшествующих году разработки НООЛР"
                 if edition == "228" else "Период наблюдений менее трёх лет")
        _para(doc, f"М = ({' + '.join(_f(m) for _, m in ny)}) / {len(ny)} = {_f(r['norm'])} "
                   f"{unit}." + (f" {short}. Для норматива нужны данные образования "
                                 "отходов и выпуска продукции или расхода сырья."
                                 if len(ny) < 3 else ""), align="justify")
    elif method == "fact":
        _para(doc, (("Норматив принят" if b["construction"] else "Справочный ориентир")
                    + " по фактическому образованию за отчётный период (данные "
                    f"учёта движения отходов): {_f(r['norm'])} {unit}."), align="justify")
    elif r.get("invalid_project"):
        _para(doc, "Масса из проекта требует проверки. Норматив не принят.")
    else:
        before = (edition == "228" and not b["construction"]
                  and (r.get("late_years") or r.get("late_flow")))
        _para(doc, "Норматив образования по данному отходу не определён: отсутствуют проектное "
                   "значение и данные учёта" + (" за период строительства" if b["construction"]
                                                and r["years"] else "")
              + (" за годы, предшествующие году разработки НООЛР" if before else "") + ".",
              align="justify")
    if b["construction"] and method in ("fact", "") and r["years"]:
        skipped = sorted(set(r["years"]) - set(r.get("norm_years") or {}))
        if skipped:
            masses = "; ".join(f"{y} г. — {_f(r['years'][y])} т" for y in skipped)
            _para(doc, "Справки-акты за " + ", ".join(str(y) for y in skipped)
                  + (" гг." if len(skipped) > 1 else " г.")
                  + f" — вне периода строительства, в норматив не включены ({masses}).",
                  align="justify")
    late = r.get("late_years") or {}
    if edition == "228" and late and not b["construction"] and method in ("fact", ""):
        masses = "; ".join(f"{y} г. — {_f(m)} т" for y, m in sorted(late.items()))
        _para(doc, "Справки-акты за " + ", ".join(str(y) for y in sorted(late))
              + (" гг." if len(late) > 1 else " г.")
              + f" — год разработки НООЛР и позже, в статистический расчёт не включены "
                f"(п. 11 Методических указаний; {masses}).", align="justify")
    lf = r.get("late_flow") or {}
    if edition == "228" and lf and not b["construction"] and not method:
        fy, fm = next(iter(sorted(lf.items())))
        _para(doc, f"Справочно — образование по данным учёта движения отходов за {fy} г.: "
                   f"{_f(fm)} т; год разработки НООЛР и позже — в расчёт норматива не включено "
                   f"(п. 11 Методических указаний).", align="justify")
    oth = r.get("other_stage") or {}
    if oth.get("value") is not None:
        src = _src_label(ctx, oth.get("src") or {})
        _para(doc, f"Справочно — норматив стадии «{oth['stage']}» по проектной документации, "
                   f"{src}: {_f(oth['value'])} {oth['unit']}; в норматив документа ({unit}) не "
                   f"принимается — другая стадия.", align="justify")


def _sec_5(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 5 (п. 20, прил. 4) и итоги по классам — пара т / м³."""
    data, b = st["data"], st["basis"]
    unit = b["unit"]
    _heading(doc, _TOC[5], 1)
    if b["construction"]:
        pt = period_text(b)
        _para(doc, ("Нормативы образования отходов строительной площадки установлены в тоннах "
                    "за период строительства" + (f" ({pt})" if pt else "") + ", поэтому "
                    "максимальное количество образования отходов за период строительства "
                    "принимается равным нормативу образования (п. 20 Методических указаний)."),
              align="justify")
        max_head = "Максимальное количество образования отходов за период строительства, т"
        cap = ("Сводные данные о нормативах образования отходов и максимальном количестве "
               "образования отходов за период строительства (по образцу приложения № 4 к "
               "Методическим указаниям)")
    else:
        _para(doc, ("Годовое образование отходов (Го) определяется по нормативу образования "
                    "(Но) и плановым показателям производства продукции, выполнения работ, "
                    "оказания услуг (П): Го = Но · П (п. 20 Методических указаний). Для величин "
                    "в т/год годовое образование уже задано. Ориентиры по актам и учёту "
                    "приведены только для сверки."), align="justify")
        for i, r in enumerate(data, 1):
            if (r.get("statistics") or {}).get("history") or _variable(r):
                _heading(doc, f"5.{i}. {_label(r)} ({_code(r['fkko'])})", 2)
                _stat_period_table(doc, r["statistics"], norm_period(ctx))
        max_head = "Максимальное годовое количество образования отходов, т"
        cap = ("Сводные данные о нормативах образования отходов и максимальном годовом "
               "количестве образования отходов (по образцу приложения № 4 к Методическим "
               "указаниям)")
    table = [[str(i), r["name"] or NA, _code(r["fkko"]), *_norm_cells(r),
              _f(max_annual(r))] for i, r in enumerate(data, start=1)]
    _caption(doc, st, cap)
    _table(doc, ["№ п/п", "Наименование вида отходов по ФККО", "Код по ФККО",
                 "Норматив образования: единица измерения", "Норматив образования: величина",
                 max_head],
           table, widths_cm=[0.9, 6, 2.6, 2.2, 2.2, 2.6], font_size=8,
           empty_text="Сведения об отходах отсутствуют")
    _class_table(doc, st, data, b)


def _class_table(doc, st: dict, data: list[dict], b: dict) -> None:
    """Итоги по классам опасности — пара т / м³ (после сводных данных о
    нормативах: № 1021 — раздел 5, № 228 — раздел 3)."""
    unit = b["unit"]
    totals = class_totals(data)
    if not data:
        return
    trows, missing = [], []
    for t in totals:
        m3 = _f(t["m3"]) if t["m3"] is not None else NA
        if t["m3_missing"] and t["m3"] is not None:
            m3 += "*"
        if t["cls"] is not None:
            missing += t["m3_missing"]
        trows.append([t["label"], str(t["n"]), _f(t["t"]), m3])
    _caption(doc, st, "Итоги по классам опасности")
    heading = "Максимальное годовое образование" if totals[-1]["by_year"] else "Норматив образования"
    _table(doc, ["Класс опасности", "Видов отходов", f"{heading}, {unit}",
                 f"Объём, {b['unit_m3']}"], trows, widths_cm=[4.5, 3, 4.5, 4.5], font_size=10)
    if totals[-1]["by_year"]:
        _para(doc, "Итоги по классам и объекту рассчитаны отдельно за каждый календарный год. "
                   "В сводке приведён максимум годовых сумм. Прочерк означает неполные данные.")
        _table(doc, ["Год"] + [f"{t['label']}, т" for t in totals],
               [[str(y)] + [_stat_fmt(t["by_year"][y]) for t in totals]
                for y in totals[-1]["by_year"]], font_size=9)
    if missing:
        _para(doc, "* Без отходов, для которых объём в проектной документации не указан: "
                   + "; ".join(_label(r) for r in missing) + ".", italic=True, size=10,
              align="justify")


def _sec_6(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 6 (п. 21.1/23.1, прил. 5): МВНО проектной документации; отходы,
    не привязанные к месту, в таблицу не идут (gap). По № 228 — подраздел 4.1
    (п. 16 1), 18 1), прил. 4: шапка с группами граф и строка номеров)."""
    data, b, draft = st["data"], st["basis"], st["draft"]
    ed228 = _ed228(st)
    _heading(doc, _T228["4.1"] if ed228 else _TOC[6], 2 if ed228 else 1)
    _para(doc, "Срок накопления отходов — не более 11 месяцев (ст. 1 Федерального закона "
               "№ 89-ФЗ «Об отходах производства и потребления»).", align="justify")
    sites = accumulation_sites(ctx)
    if not sites:
        _para(doc, _mark("места (площадки) накопления отходов: номер на карте-схеме, "
                         "наименование, вместимость, отходы — из раздела ООС/ПНООЛР или "
                         "вручную", draft) or
              "Сведения о местах (площадках) накопления отходов в исходных данных отсутствуют.",
              align="justify")
        return
    with_src = [s for s in sites if s.get("src")]
    if with_src:
        pages = sorted({_space(s.get("page")) for s in with_src if s.get("page")},
                       key=lambda x: (len(x), x))
        kind, cipher, _pg = _src_parts(ctx, with_src[0])
        inner = ", ".join(x for x in ((f"шифр {cipher}" if cipher else ""),
                                      (f"стр. {', '.join(pages)}" if pages else "")) if x)
        lead = (f"Места (площадки) накопления отходов приняты по проектной документации — "
                f"{kind}" + (f" ({inner})" if inner else "") + f"; всего {len(sites)}:")
    else:
        lead = f"Места (площадки) накопления отходов — {len(sites)}:"
    _para(doc, lead, align="justify")

    def low1(text: str) -> str:
        return text[:1].lower() + text[1:] if text[:2] != text[:2].upper() else text

    from ecodoc.development.waste_inventory import docx_bullets
    docx_bullets(doc, [f"МВНО № {_site_no(s, n)} — "
                       f"{low1(_site_description(s) or _site_kind(s) or NA)}."
                       for n, s in enumerate(sites, start=1)])
    table = []
    for n, s in enumerate(sites, start=1):
        num, kind = _site_no(s, n), _site_kind(s) or NA
        cap_t = _f(_num(s.get("capacity_t")))
        cap_m3 = _f(_num(s.get("capacity_m3")) or _num(s.get("volume_m3")))
        linked = [r for r in data if s in r["sites"]]
        if not linked:
            table.append([num, kind, cap_t, cap_m3, NA, NA, NA, NA, NA, NA])
        for r in linked:
            table.append([num, kind, cap_t, cap_m3, r["name"] or NA, _code(r["fkko"]),
                          _roman(r["hazard"]), _annual_cell(r), NA, NA])
    if ed228:
        u = _units(b)
        _caption(doc, st, "Сведения о местах (площадках) накопления отходов (по образцу "
                          "приложения № 4 к Методическим указаниям)")
        _form_table(doc, [
            ["Характеристика мест накопления отходов", None, None, None,
             "Характеристика отходов", None, None, None, None, None],
            ["Номер объекта на карте-схеме расположения мест накопления отходов",
             "Наименование", "Вместимость", None, "Наименование вида отходов", _H_CODE,
             "Класс опасности", u["p4plan"], "Предельное количество накопления отходов", None],
            ["^", "^", "т", "м³", "^", "^", "^", "т", "т", "м³"]],
            table, numbers=[str(i) for i in range(1, 11)],
            widths_cm=[1.8, 3.2, 1.6, 1.6, 6, 2.6, 1.4, 2.4, 2.2, 2.2], font_size=8)
        return
    _caption(doc, st, "Сведения о местах (площадках) накопления отходов (по образцу "
                      "приложения № 5 к Методическим указаниям)")
    _table(doc, ["Номер на карте-схеме", "Наименование места накопления", "Вместимость, т",
                 "Вместимость, м³", "Наименование вида отхода", "Код по ФККО",
                 "Класс опасности", f"Планируемое образование отходов, {b['unit']}",
                 "Предельное количество накопления, т", "Предельное количество накопления, м³"],
           table, widths_cm=[1.8, 3.2, 1.6, 1.6, 6, 2.6, 1.4, 2.4, 2.2, 2.2], font_size=8)


def _amount(r: dict, kind: str) -> str:
    return _transfer_cell(r) if r["plan"]["kind"] == kind else NA


def _per_receiver(recs: list[dict], key: str, draft: bool = False,
                  day: _dt.date | None = None) -> str:
    """Графа договора / срока / ГРОРО: у одного получателя — значение, у
    нескольких — с именем получателя («№ 7-П … (ООО «Полигон»)»): договор
    привязан к своему получателю, а не склеен общим списком (ревью W3 № 3).
    Срок (key == 'term') договора, истёкшего раньше даты документа day
    (_contract_expired), — как в договоре, в черновике с пометкой (значение
    не заменяется; пробел — в gaps)."""
    have = [x for x in recs if x.get(key)]
    if not have:
        return NA

    def val(x) -> str:
        v = x[key]
        if key == "term" and draft and day and _contract_expired(v, day):
            v += " " + _mark("действующий договор — срок истёк раньше даты документа", True)
        return v

    if len(recs) == 1:
        return val(have[0])
    return "; ".join(f"{val(x)} ({x['name']})" for x in have)


def _sources_words(rs: list[dict]) -> str:
    srcs = {r["plan"]["source"] for r in rs}
    if srcs == {"oos"}:
        return "проектной документации"
    if srcs == {"acts"}:
        return "справкам-актам"
    if srcs == {"movement"}:
        return "данным учёта движения отходов"
    return "исходным данным"


def _sec_7(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 7: 7.1 своя обработка (прил. 6), 7.2 передача на обработку/
    утилизацию/обезвреживание (прил. 7), 7.3 приём (прил. 8), 7.4 собственные
    ОРО (прил. 9), 7.5 передача на размещение (прил. 11). Цель — по ООС или
    однозначной операции актов; не определена — перечень под 7.2 + gap."""
    data, b, draft = st["data"], st["basis"], st["draft"]
    unit = b["unit"]
    extra = _extra(ctx)
    day = _doc_day(st.get("mu") or mu_edition(ctx))
    _heading(doc, _TOC[7], 1)
    known = [r for r in data if r["plan"]["kind"]]
    unknown = [r for r in data if not r["plan"]["kind"]]
    all_known = bool(data) and not unknown

    _heading(doc, "7.1. Планируемая ежегодная обработка, утилизация, обезвреживание отходов "
                  "самим хозяйствующим субъектом", 2)
    own = [x for x in (extra.get("own_treatment") or []) if isinstance(x, dict)]
    empty = ("Обработка, утилизация, обезвреживание отходов самим хозяйствующим субъектом не "
             "предусмотрены: все отходы передаются другим хозяйствующим субъектам "
             "(п. 7.2 и 7.5)" if all_known else
             "Сведения о собственной обработке, утилизации, обезвреживании отходов отсутствуют")
    _caption(doc, st, "Планируемая ежегодная обработка и (или) утилизация отходов, и (или) "
                      "обезвреживание отходов (по образцу приложения № 6 к Методическим "
                      "указаниям)")
    _table(doc, ["№ п/п", "Наименование вида отходов", "Код по ФККО", "Класс опасности",
                 "Наименование технологического процесса", f"Обработка, {unit}",
                 f"Утилизация, {unit}", f"Обезвреживание, {unit}", f"Всего, {unit}"],
           [[str(i), _space(x.get("name")) or NA, _code(_digits(x.get("fkko"))),
             _roman(x.get("hazard")), _space(x.get("process")) or NA, _f(x.get("processing")),
             _f(x.get("util")), _f(x.get("neutral")), _f(x.get("total"))]
            for i, x in enumerate(own, start=1)],
           font_size=8, widths_cm=[1, 5.5, 2.6, 1.4, 4.5, 2.2, 2.2, 2.4, 2.2], empty_text=empty)

    _heading(doc, "7.2. Планируемая ежегодная передача отходов другим хозяйствующим субъектам "
                  "для обработки, утилизации, обезвреживания", 2)
    t72 = [r for r in known if r["plan"]["kind"] in _TRANSFER]
    table = []
    for i, r in enumerate(t72, start=1):
        recs = r["plan"]["receivers"]
        table.append([str(i), r["name"] or NA, _code(r["fkko"]), _roman(r["hazard"]),
                      _amount(r, "processing"), _amount(r, "util"), _amount(r, "neutral"),
                      "; ".join(receiver_text(x) for x in recs) or
                      _mark("получатель, ИНН", draft, NA),
                      _per_receiver(recs, "contract"), _per_receiver(recs, "term", draft, day)])
    if t72:
        _para(doc, (f"Цели передачи — по {_sources_words(t72)}." if
                    {r["plan"]["source"] for r in t72} == {"movement"} else
                    f"Цели передачи и получатели — по {_sources_words(t72)}."), align="justify")
    _caption(doc, st, "Планируемая ежегодная передача отходов другим хозяйствующим субъектам с "
                      "целью их дальнейшей обработки и (или) утилизации, и (или) "
                      "обезвреживания (по образцу приложения № 7 к Методическим указаниям)")
    _table(doc, ["№ п/п", "Наименование вида отходов", "Код по ФККО", "Класс опасности",
                 f"Для обработки, {unit}", f"Для утилизации, {unit}",
                 f"Для обезвреживания, {unit}",
                 "Наименование (ФИО ИП), место нахождения получателя, ИНН",
                 "Дата и номер договора на передачу отходов", "Срок действия договора"],
           table, widths_cm=[1, 4.6, 2.4, 1.2, 1.7, 1.7, 1.9, 5.4, 2.6, 2.0], font_size=8,
           empty_text="Передача отходов для обработки, утилизации, обезвреживания по исходным "
                      "данным не предусмотрена" if all_known else
                      "Сведения о передаче отходов для обработки, утилизации, обезвреживания "
                      "отсутствуют")
    if unknown:
        _para(doc, "Цель передачи (обработка, утилизация, обезвреживание или размещение) по "
                   "исходным данным не определена для: "
                   + "; ".join(f"{_label(r)} ({_code(r['fkko'])})" for r in unknown) + "."
                   + (" " + _mark("цель передачи по графе «Цели накопления» ООС или "
                                  "операции справки-акта", True) if draft else ""),
              align="justify")

    _heading(doc, "7.3. Планируемый ежегодный приём отходов от других хозяйствующих "
                  "субъектов", 2)
    intake = [x for x in (extra.get("waste_intake") or []) if isinstance(x, dict)]
    _caption(doc, st, "Планируемый ежегодный приём отходов от других хозяйствующих субъектов с "
                      "целью их дальнейшей обработки и (или) утилизации, и (или) "
                      "обезвреживания (по образцу приложения № 8 к Методическим указаниям)")
    _table(doc, ["№ п/п", "Наименование вида отходов", "Код по ФККО", "Класс опасности",
                 f"Для обработки, {unit}", f"Для утилизации, {unit}",
                 f"Для обезвреживания, {unit}",
                 "Наименование (ФИО ИП), место нахождения передающего лица, ИНН",
                 "Дата и номер договора", "Срок действия договора"],
           [[str(i), _space(x.get("name")) or NA, _code(_digits(x.get("fkko"))),
             _roman(x.get("hazard")), _f(x.get("processing")), _f(x.get("util")),
             _f(x.get("neutral")), _space(x.get("from")) or NA,
             _space(x.get("contract")) or NA, _space(x.get("term")) or NA]
            for i, x in enumerate(intake, start=1)],
           font_size=8, widths_cm=[1, 4.6, 2.4, 1.2, 1.7, 1.7, 1.9, 5.4, 2.6, 2.0],
           empty_text="Сведения о приёме отходов от других хозяйствующих субъектов "
                      "отсутствуют")

    _heading(doc, "7.4. Планируемое ежегодное размещение отходов на самостоятельно "
                  "эксплуатируемых (собственных) объектах размещения", 2)
    if _own_stat_rows(data):
        _para(doc, _OWN_STAT_NOTE)
    own_oro = _space(extra.get("own_oro"))
    own_place = [[str(i), r["name"] or NA, _code(r["fkko"]), _roman(r["hazard"]),
                  own_oro or NA, NA, NA, _f(r["limit"])]
                 for i, r in enumerate([r for r in data if r["limit"]], start=1)]
    _caption(doc, st, "Планируемое ежегодное размещение отходов, образующихся у "
                      "хозяйствующего субъекта, на самостоятельно эксплуатируемых "
                      "(собственных) объектах размещения отходов (по образцу приложения № 9 к "
                      "Методическим указаниям)")
    _table(doc, ["№ п/п", "Наименование вида отходов", "Код по ФККО", "Класс опасности",
                 "Наименование и номер объекта размещения отходов в ГРОРО, номер по "
                 "карте-схеме", f"Хранение, {unit}", f"Захоронение, {unit}", f"Всего, {unit}"],
           own_place, font_size=8, widths_cm=[1, 6, 2.6, 1.4, 6, 2.4, 2.4, 2.4],
           empty_text=("Сведения о размещении отходов на собственных объектах размещения "
                       "отходов отсутствуют" if own_oro else
                       "Сведения о самостоятельно эксплуатируемых (собственных) объектах "
                       "размещения отходов отсутствуют"))

    _heading(doc, "7.5. Планируемая ежегодная передача отходов другим хозяйствующим субъектам "
                  "с целью их дальнейшего размещения", 2)
    t75 = [r for r in known if r["plan"]["kind"] in _PLACE]
    table = []
    for i, r in enumerate(t75, start=1):
        recs = r["plan"]["receivers"]
        table.append([str(i), r["name"] or NA, _code(r["fkko"]), _roman(r["hazard"]),
                      _amount(r, "storage"), _amount(r, "burial"), _transfer_cell(r),
                      "; ".join(receiver_text(x) for x in recs) or
                      _mark("получатель, ИНН", draft, NA),
                      _per_receiver(recs, "contract"), _per_receiver(recs, "term", draft, day),
                      _per_receiver(recs, "groro")])
    if t75:
        _para(doc, (f"Цели передачи — по {_sources_words(t75)}." if
                    {r["plan"]["source"] for r in t75} == {"movement"} else
                    f"Цели передачи и получатели — по {_sources_words(t75)}."), align="justify")
    if all_known and not t75:



        empty = (f"По {_sources_phrase(data)} все отходы передаются для обработки, "
                 f"утилизации, обезвреживания (п. 7.2); передача отходов с целью размещения "
                 + ("проектной документацией не предусмотрена"
                    if {r["plan"]["source"] for r in data} == {"oos"} else "не предусмотрена"))
    else:
        empty = "Сведения о передаче отходов с целью размещения отсутствуют"
    _caption(doc, st, "Планируемая ежегодная передача отходов другим хозяйствующим субъектам с "
                      "целью их дальнейшего размещения (по образцу приложения № 11 к "
                      "Методическим указаниям)")
    _table(doc, ["№ п/п", "Наименование вида отходов", "Код по ФККО", "Класс опасности",
                 f"Хранение, {unit}", f"Захоронение, {unit}", f"Всего, {unit}",
                 "Наименование (ФИО ИП), место нахождения получателя, ИНН",
                 "Дата и номер договора на передачу отходов", "Срок действия договора",
                 "Наименование и номер объекта размещения отходов в ГРОРО"],
           table, widths_cm=[1, 4.2, 2.4, 1.2, 1.6, 1.8, 1.6, 4.6, 2.4, 1.8, 2.8], font_size=8,
           empty_text=empty)


def _sec_8(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 8: сводные данные (прил. 13 — II категория и прочие; прил. 12 —
    I категория: нормативы и максимальное годовое + лимиты собственных ОРО)."""
    data, b = st["data"], st["basis"]
    unit = b["unit"]
    title = _toc_8(ctx)
    _heading(doc, title, 1)
    extra = _extra(ctx)
    own_oro = _space(extra.get("own_oro"))
    totals = class_totals(data)
    if title == _TOC_8_I:
        table = [[str(i), r["name"] or NA, _code(r["fkko"]), *_norm_cells(r),
                  _f(max_annual(r))] for i, r in enumerate(data, start=1)]
        _caption(doc, st, "Сводные данные по образованию отходов и запрашиваемым лимитам на их "
                          "размещение (по образцу приложения № 12 к Методическим указаниям)")
        _table(doc, ["№ п/п", "Наименование вида отходов по ФККО", "Код по ФККО",
                     "Норматив образования: единица измерения", "Норматив образования: величина",
                     "Максимальное годовое количество образования отходов, т"],
               table, widths_cm=[1, 9, 3, 3, 3, 4], font_size=8,
               empty_text="Сведения об отходах отсутствуют")
        lim = [[str(i), r["name"] or NA, _code(r["fkko"]), own_oro or NA, _f(r["limit"])]
               for i, r in enumerate([r for r in data if r["limit"]], start=1)]
        _caption(doc, st, "Отходы, размещаемые на самостоятельно эксплуатируемых (собственных) "
                          "объектах размещения отходов: лимиты на размещение")
        _table(doc, ["№ п/п", "Наименование вида отходов", "Код по ФККО",
                     "Наименование и номер объекта размещения отходов в ГРОРО",
                     f"Лимит на размещение, {unit}"],
               lim, widths_cm=[1, 9, 3, 8, 4], font_size=8,
               empty_text="Сведения о размещении отходов на собственных объектах размещения "
                          "отходов отсутствуют")
    else:
        table = []
        n = 0
        for t in totals:
            if t["cls"] is None:
                continue
            rs = [r for r in data if (r["hazard"] == t["cls"] if t["cls"] else
                                      r["hazard"] not in (1, 2, 3, 4, 5))]
            for r in rs:
                placing = r["plan"]["kind"] in _PLACE
                recs = r["plan"]["receivers"]
                n += 1
                table.append([str(n), _code(r["fkko"]), r["name"] or NA,
                              _roman(r["hazard"]), _f(r["norm"]), _f(r["limit"]),
                              own_oro if r["limit"] and own_oro else NA,
                              _transfer_cell(r) if placing else NA,
                              _per_receiver(recs, "groro") if placing else NA])

            table.append([" ", " ", f"Итого отходов {t['label'].replace(' класс', '')} класса "
                                    f"опасности" if t["cls"] else f"Итого: {t['label']}", " ",
                          _f(t["t"]), _f(_dsum(r["limit"] for r in rs if r["limit"])), " ",
                          _placed_cell(rs), " "])
        total = totals[-1]
        table.append([" ", " ", "ВСЕГО", " ", _f(total["t"]),
                      _f(_dsum(r["limit"] for r in data if r["limit"])), " ",
                      _placed_cell(data), " "])
        _caption(doc, st, "Сводные данные по образованию отходов и их размещению (по образцу "
                          "приложения № 13 к Методическим указаниям)")
        _table(doc, ["№ п/п", "Код отхода по ФККО", "Наименование отхода по ФККО",
                     "Класс опасности отхода по ФККО", f"Максимальное образование, {unit}",
                     f"Размещение на собственных ОРО: количество, {unit}",
                     "Размещение на собственных ОРО: номер объекта в ГРОРО",
                     f"Передача на размещение другим лицам: количество, {unit}",
                     "Передача на размещение: номер объекта в ГРОРО"],
               table if data else [], widths_cm=[1, 2.6, 7, 1.6, 2.4, 2.4, 2.8, 2.6, 3],
               font_size=8, empty_text="Сведения об отходах отсутствуют")
    total = totals[-1]
    if data and total["t"] is not None:
        kind = "годовой максимум" if total["by_year"] else "норматив"
        _para(doc, f"Всего: {len(data)} {_plural(len(data), _VID)} отходов, {kind} "
                   f"образования — {_f(total['t'])} {unit}"
                   + (f" ({_f(total['m3'])} м³)" if total["m3"] is not None
                      and not total["m3_missing"] else "") + ".", align="justify")


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _fkko_on(day: _dt.date) -> str:
    """ФККО в списке источников — редакция на дату документа: строка реестра
    oos_structure.NPA['fkko'] («…, ред. 2026 г.») печатается как есть, только
    если документ того же года; иначе — «с изменениями» (редакцию другого
    года программа не знает и не выдумывает)."""
    from ecodoc.development.oos_structure import NPA
    s = _space(NPA.get("fkko"))
    m = re.search(r",\s*ред\.\s*(\d{4})\s*г\.", s)
    if m and int(m.group(1)) != day.year:
        s = s[:m.start()] + ", с изменениями" + s[m.end():]
    return s


def _act_on(kind: str, day: _dt.date, fallback: str) -> str:
    """Акт, сменившийся 01.09.2026 (паспортизация № 1026 → № 286, учёт
    № 1028 → № 227), действовавший на дату документа — oos_structure.act_on
    (реестр одним местом, без служебных скобок «(с …, взамен …)»)."""
    try:
        from ecodoc.development.oos_structure import act_on
        return act_on(kind, day)
    except Exception:
        from ecodoc.development.oos_structure import NPA
        return NPA.get(fallback, "")


def source_items(ctx: ReportContext, st: dict) -> list[str]:
    """Строки списка использованных источников: только то, на что опирается
    документ (реестр НПА — development/oos_structure.NPA), акты — действовавшие
    на дату документа (дата утверждения, без неё — сегодня): документ 2024 г.
    не ссылается на приказы 2026 г., служебных хвостов «(с 01.09.2026, взамен
    …)» в чистовике нет. Методические указания — по редакции: № 1021 или
    № 228 (реквизиты — forms_norms.NORMS['pnoolr']); у объекта I категории по
    № 228 — и порядок установления НООЛР в составе КЭР (№ 194)."""
    from ecodoc.development.oos_structure import NPA
    data = st["data"]
    mu = st.get("mu") or mu_edition(ctx)
    day = _doc_day(mu)
    if _ed228(mu):
        p = _mu_228_parts()
        mu_line = (f"{p['title']}, утверждённые {_instr(p['act'])}"
                   + (f" ({p['reg']})" if p["reg"] else "") + ".")
    else:
        p = _mu_1021_parts()
        mu_line = ((p["title"] or "Методические указания")
                   + (f", утверждённые {_instr(p['act'])}" if p["act"] else "")
                   + (f" ({p['reg']})" if p["reg"] else "") + ".")
    items = [NPA["fz89"] + ".", mu_line]
    if _ed228(mu) and _variant(ctx) == "I":
        k = _ker_parts()
        if k["act"]:
            items.append(f"{k['title']}, утверждённый {_instr(k['act'])}"
                         + (f" ({k['reg']})" if k["reg"] else "") + ".")
    items.append(_fkko_on(day) + ".")
    if any(r["hazard"] in (1, 2, 3, 4) for r in data):
        items.append(_cap(_act_on("passport", day, "pr1026")) + ".")
    projects = [r for r in data if r["method"] == "project"]
    for kind, cipher in dict.fromkeys(_src_parts(ctx, r.get("nsrc") or {})[:2] for r in projects):
        tail = f" (шифр {cipher})" if cipher else ""
        items.append("Ранее разработанный проект нормативов образования отходов и лимитов на их "
                     f"размещение{tail}." if "ПНООЛР" in kind else
                     f"Проектная документация объекта, раздел ООС{tail}.")
    if any(r["years"] or (r["method"] == "fact") for r in data):
        items.append(_cap(_act_on("accounting", day, "pr1028")) + ".")
    items.extend(_stat_sources(data))
    if any(r["method"] == "unit" for r in data):
        items += [NPA["sbornik_uo"] + ".", NPA["nicpuro"] + "."]
    return items


def _sec_sources(doc, ctx: ReportContext, st: dict) -> None:
    """Список использованных источников (№ 1021 — п. 25, № 228 — п. 20) —
    source_items."""
    from ecodoc.development.waste_inventory import docx_bullets
    _heading(doc, _T228["sources"] if _ed228(st) else _TOC[9], 1)
    docx_bullets(doc, source_items(ctx, st))


def _sec_appendices(doc, ctx: ReportContext, st: dict) -> None:
    """Приложения (№ 1021 — п. 26, № 228 — п. 21) — состав по приказу;
    договоры — только наши, из базы."""
    from ecodoc.development.waste_inventory import docx_bullets
    data = st["data"]
    extra = _extra(ctx)
    ed228 = _ed228(st)
    _heading(doc, _T228["appendices"] if ed228 else _TOC[10], 1)
    _para(doc, ("В приложения к НООЛР включаются (п. 21 Методических указаний):" if ed228 else
                "В приложения к проекту включаются (п. 26 Методических указаний):"),
          align="justify")
    ours = our_contracts(ctx)
    used = {x["contract"] for r in data for x in r["plan"]["receivers"] if x.get("contract")}



    day = _doc_day(st.get("mu") or mu_edition(ctx))
    shown = [c for c in ours if contract_label(c) in used]
    expired = [c for c in shown if _contract_expired(c.get("term"), day)]
    shown = [c for c in shown if c not in expired]
    items = []
    documents = _stat_sources(data)
    if documents:
        items.append("основания статистического расчёта и годового плана — " + ", ".join(documents))
    if shown:
        items.append("копии договоров на передачу отходов: " + "; ".join(
            f"{contract_label(c)} ({_space(c.get('counterparty') or c.get('receiver'))})"
            for c in shown)
            + (" " + _mark("действующие договоры вместо истёкших: " + "; ".join(
                contract_label(c) for c in expired), True) if expired and st["draft"] else ""))
    elif expired:
        items.append("копии действующих договоров на передачу отходов"
                     + (" " + _mark("действующие договоры вместо истёкших: " + "; ".join(
                         contract_label(c) for c in expired), True) if st["draft"] else ""))
    else:
        items.append("копии договоров на передачу отходов иным хозяйствующим субъектам "
                     "(при наличии)")
    items.append("карта-схема расположения мест накопления отходов")
    if _space(extra.get("own_oro")):
        items.append("карта-схема расположения самостоятельно эксплуатируемых (собственных) "
                     "объектов размещения отходов")
    have = [r for r in data if r.get("passport")]
    if have:
        items.append("копии паспортов отходов: " + "; ".join(_label(r) for r in have))
    bio = [r for r in data if r["hazard"] == 5 and _bio_labels(r)]
    if bio:
        items.append("копии протоколов биотестирования отходов V класса опасности: "
                     + "; ".join(", ".join(_bio_labels(r)) for r in bio))
    items.append(("расчётная часть НООЛР" if ed228 else "расчётная часть проекта")
                 + " (нормативы образования по видам отходов, итоги по классам опасности) — "
                   "файл Excel, выпускается вместе с текстовой частью")
    docx_bullets(doc, [x + "." for x in items])






def _form_table(doc, head: list[list], rows_: list[list], *, numbers: list | None = None,
                widths_cm: list | None = None, font_size: int = 8,
                empty_text: str = "Сведения отсутствуют", footnote: bool = True):
    """Таблица по рекомендуемому образцу № 228: шапка из нескольких строк с
    объединёнными ячейками (None — продолжение ячейки слева, «^» — ячейки
    сверху), строка номеров граф (None — объединена с ячейкой слева: «8» над
    «хранение» и «захоронение» прил. 6) и строки данных; без строк — одна
    строка-пометка; под таблицей — сноска образца о ФККО/ГРОРО. Свой помощник:
    общий waste_inventory.docx_table (одна строка шапки) не меняется."""
    from docx.shared import Cm, Pt
    grid = [list(r) for r in head] + ([list(numbers)] if numbers else [])
    ncols = len(grid[0])
    table = doc.add_table(rows=len(grid), cols=ncols)
    table.style = "Table Grid"

    def fill(cell, text, bold=False):
        cell.text = ""
        run = cell.paragraphs[0].add_run(str(text))
        run.bold = bold
        run.font.size = Pt(font_size)

    for i, row in enumerate(grid):
        for j, text in enumerate(row):
            if text is not None and text != "^":
                fill(table.cell(i, j), text, bold=i < len(head))
    for i, row in enumerate(grid):
        j = 0
        while j < ncols:
            k = j + 1
            while k < ncols and row[k] is None:
                k += 1
            if k - j > 1:
                table.cell(i, j).merge(table.cell(i, k - 1))
            j = k
    for j in range(ncols):
        i = 0
        while i < len(grid):
            k = i + 1
            while k < len(grid) and grid[k][j] == "^":
                k += 1
            if k - i > 1:
                table.cell(i, j).merge(table.cell(k - 1, j))
            i = k
    for r in rows_:
        cells = table.add_row().cells
        for i, text in enumerate(r):
            fill(cells[i], NA if text in (None, "") else text)
    if not rows_:
        cells = table.add_row().cells
        merged = cells[0].merge(cells[-1]) if len(cells) > 1 else cells[0]
        fill(merged, empty_text)
    if widths_cm:
        table.autofit = False
        for row in table.rows:
            for cell, w in zip(row.cells, widths_cm):
                cell.width = Cm(w)
    note = _fz89_footnote() if footnote else ""
    if note:
        _para(doc, note, size=9)
    doc.add_paragraph()
    return table


def _app_caption(doc, st: dict, title: str, n: int):
    """«Таблица N. <название> (по образцу приложения № n к Методическим указаниям)»."""
    return _caption(doc, st, f"{title} (по образцу приложения № {n} к Методическим указаниям)")


def _nums(n: int) -> list[str]:
    return [str(i) for i in range(1, n + 1)]


def _toc_228(ctx: ReportContext) -> list[str]:
    v = _variant(ctx)
    return [_T228["intro"], _T228["1"], _T228["2"], _T228["3"], _T228["4"][v], _T228["5"][v],
            _T228["sources"], _T228["appendices"]]


def _s228_intro(doc, ctx: ReportContext, st: dict) -> None:
    """«Введение» без номера: основание (ст. 18 ФЗ-89, Методические указания
    № 228 — реквизиты из forms_norms), для I категории — порядок установления
    в составе КЭР (№ 194), применимость, единица, методы, итоги; общие
    сведения и процессы образования отходов — справочными таблицами (в № 228
    этих разделов нет, ссылок на пп. 16–17 № 1021 нет)."""
    data, b = st["data"], st["basis"]
    o = _main_object(ctx)
    _heading(doc, _T228["intro"], 1)
    who = _org_short(ctx, st["req"]) if st["req"]["view"]["name"] else ""
    obj = ""
    if o is not None and _space(o.name):
        cc = _code_category(o).replace("код объекта НВОС ", "код ")
        obj = f" по объекту НВОС «{_space(o.name)}»" + (f" ({cc})" if cc else "")
    p = _mu_228_parts()
    _para(doc, (
        f"Нормативы образования отходов и лимиты на их размещение (далее — НООЛР) "
        f"разработаны{(' для ' + who) if who else ''}{obj} в соответствии со ст. 18 "
        f"Федерального закона от 24.06.1998 № 89-ФЗ «Об отходах производства и потребления» "
        f"и {_mu_title_instr(p['title'])}, утверждёнными {_instr(p['act'])} ("
        + (f"{p['reg']}; " if p["reg"] else "") + "далее — Методические указания)."),
        align="justify")
    if _variant(ctx) == "I":
        k = _ker_parts()
        if k["act"]:
            _para(doc, (
                "Для объекта I категории нормативы образования отходов и лимиты на их размещение "
                "устанавливаются в составе комплексного экологического разрешения в соответствии "
                f"с {_ker_case(k['title'], 'Порядком')}, утверждённым {_instr(k['act'])}"
                + (f" ({k['reg']})" if k["reg"] else "") + "."), align="justify")
    if _not_required(ctx):
        cl = _cats_label(ctx, derived=False)
        lead = ((f"Объекты организации относятся к {cl} категори{'ям' if ' и ' in cl else 'и'}. "
                 if len(ctx.objects) > 1 else f"Объект относится к {cl} категории. ") if cl
                else "")
        _para(doc, (
            f"{lead}Нормативы образования отходов и лимиты на их размещение разрабатываются для "
            f"объектов НВОС I и II категорий (пп. 1, 3 Методических указаний), поэтому для "
            f"данного объекта документ выпущен как расчётно-справочный."), align="justify")
    if b["construction"]:
        pt = period_text(b)
        _para(doc, (
            "Объект НВОС — строительная площадка: нормативы образования отходов приняты на "
            "период строительства и приводятся в тоннах за период строительства (т/период)"
            + (f"; {pt}" if pt else "") + "."), align="justify")
    parts = _methods_count(data)
    if parts:
        _para(doc, "Нормативы образования отходов определены: " + "; ".join(parts) + ".",
              align="justify")
    totals = class_totals(data)
    total = totals[-1]
    if data:
        by_cls = [t for t in totals if t["cls"] is not None]
        cls_txt = ", ".join(f"{t['label'].replace(' класс', '')} класса — {t['n']}"
                            if t["cls"] else f"{t['label']} — {t['n']}" for t in by_cls)
        tail = ""
        if total["t"] is not None:
            desc = "максимум за календарный год" if total["by_year"] else "суммарный норматив образования"
            tail = f"; {desc} — {_f(total['t'])} {b['unit']}"
            if total["m3"] is not None and not total["m3_missing"]:
                tail += f" ({_f(total['m3'])} м³)"
        _para(doc, f"Всего в НООЛР {len(data)} {_plural(len(data), _VID)} отходов"
                   + (f" ({cls_txt})" if cls_txt else "") + tail + ".", align="justify")
    _para(doc, "Общие сведения о хозяйствующем субъекте и объекте и процессы образования отходов "
               "приводятся справочно.", align="justify")
    _sec_1(doc, ctx, st, head=False)
    _sec_2(doc, ctx, st, head=False)


def _s228_1(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 1 (п. 13, прил. 1)."""
    data, draft = st["data"], st["draft"]
    _heading(doc, _T228["1"], 1)
    _para(doc, "Перечень образующихся видов отходов:", align="justify")
    table = [[str(i), r["name"] or NA, _code(r["fkko"]), _roman(r["hazard"]), _origin(r, draft),
              r.get("agg") or NA, _composition(r, draft)] for i, r in enumerate(data, start=1)]
    _app_caption(doc, st, "Сведения об образуемых отходах", 1)
    _form_table(doc, [["N", "Наименование вида отходов", _H_CODE, "Класс опасности",
                       "Происхождение или условия образования",
                       "Агрегатное состояние и физическая форма", "Состав, %"]],
                table, numbers=_nums(7), widths_cm=[0.9, 4.2, 2.4, 1.3, 3.2, 2.4, 3.1],
                empty_text="Сведения об отходах отсутствуют")
    _class_evidence(doc, data, "13")


def _s228_2(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 2 (п. 14, разд. II — пп. 7–11): подраздел на каждый отход, в
    конце — сведения по прил. 2."""
    data, b = st["data"], st["basis"]
    unit = b["unit"]
    _heading(doc, _T228["2"], 1)
    _para(doc, (
        "Нормативы образования отходов обоснованы в соответствии с разделом II Методических "
        "указаний: по показателям, характеризующим образование отходов, содержащимся в "
        "проектной документации, технологических регламентах, инструкциях, технических "
        "условиях, документах в области стандартизации и иных документах, по удельным "
        "отраслевым нормативам образования отходов, по сведениям о сроке службы материалов и "
        "изделий (п. 7); при отсутствии таких сведений — расчётным путём: методом "
        "материально-сырьевого баланса, экспериментальным методом или по фактическим объёмам "
        "образования отходов (статистический метод, п. 8)."), align="justify")
    parts = _methods_count(data)
    if parts:
        _para(doc, "Для отходов объекта применены: " + "; ".join(parts) + ".", align="justify")
    if b["construction"]:
        pt = period_text(b)
        _para(doc, "Нормативы образования отходов строительной площадки приводятся в тоннах за "
                   "период строительства (т/период)" + (f"; {pt}" if pt else "") + ".",
              align="justify")
    if any(r["method"] == "unit" for r in data):
        _para(doc, (
            "Расчёт по удельным показателям: М = N · Hу · ρ, где N — количество единиц "
            "(персонал, площадь, материалы, изделия), Hу — удельный норматив образования "
            "(норма накопления, норматив потерь материала), ρ — плотность отхода, т/м³."),
            align="justify")
    if not b["construction"] and any(r["method"] == "fact" and r.get("norm_years") for r in data):
        _para(doc, _AVG_FACT_TEXT, align="justify")
    for i, r in enumerate(data, start=1):
        _heading(doc, f"2.{i}. {r['name'] or 'Отход'} ({_code(r['fkko'])}, "
                      f"{_roman(r['hazard']) if r['hazard'] else 'класс не определён'})", 2)
        _sec_4_one(doc, ctx, r, b, "228")
        _norm_result(doc, r)
    table = [[str(i), r["name"] or NA, _code(r["fkko"]), _roman(r["hazard"]),
              _origin(r, st["draft"]), *_norm_cells(r)]
             for i, r in enumerate(data, start=1)]
    _app_caption(doc, st, "Сведения об образующихся отходах с указанием нормативов образования "
                          "отходов", 2)
    _form_table(doc, [["N", "Наименование вида отходов", _H_CODE, "Класс опасности",
                       "Происхождение или условия образования", "Единица измерения",
                       "Величина норматива образования отходов"]],
                table, numbers=_nums(7), widths_cm=[0.9, 4.6, 2.4, 1.3, 3.8, 1.6, 2.2],
                empty_text="Сведения об отходах отсутствуют")


def max_annual(r: dict) -> float | None:
    """Максимальная величина годового образования отхода по годам периода
    действия (п. 15 № 228, п. 20 № 1021). Ориентир не является максимумом."""
    if r.get("statistics"):
        return r["statistics"]["annual"]
    return r.get("norm")


def _s228_3(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 3 (п. 15, прил. 3): подраздел на каждый отход — годовое
    образование за каждый год периода действия (extra.pnoolr.period; не
    задан — по годам не считается, пробел), максимальная величина, сводные
    данные по прил. 3 и итоги по классам."""
    data, b, draft = st["data"], st["basis"], st["draft"]
    u = _units(b)
    _heading(doc, _T228["3"], 1)
    per = norm_period(ctx)
    if b["construction"]:
        pt = period_text(b)
        _para(doc, ("Нормативы образования отходов строительной площадки установлены в тоннах "
                    "за период строительства" + (f" ({pt})" if pt else "") + ", поэтому "
                    "максимальное количество образования отходов за период строительства "
                    "принимается равным нормативу образования (п. 15 Методических указаний)."),
              align="justify")
    else:
        _para(doc, ("Годовое образование отходов за каждый год периода действия НООЛР "
                    "определяется по нормативу образования отходов и плановым показателям "
                    "производства продукции, выполнения работ, оказания услуг (п. 15 "
                    "Методических указаний). По удельным данным план умножается на норматив. "
                    "Для величин в т/год годовое образование уже задано."), align="justify")
        if per["ok"]:
            _para(doc, f"Период действия НООЛР — с {per['start']:%d.%m.%Y} по "
                       f"{per['end']:%d.%m.%Y}.", align="justify")




            spans = _partial_spans(per)
            if spans and any(r["norm"] for r in data):
                _para(doc, "Для неполных лет периода действия (" + spans + ") годовое "
                           "образование отходов приведено за календарный год"
                           + ("; лимиты на размещение отходов этих лет (таблица по образцу "
                              "приложения № 10 к Методическим указаниям) рассчитаны "
                              "пропорционально числу дней действия нормативов в году"
                              if _variant(ctx) == "I" else "") + ".", align="justify")
        else:
            _para(doc, _mark("период действия НООЛР: дата начала и окончания "
                             f"({_PERIOD_PLACE})", draft)
                  or "Период действия НООЛР в исходных данных не указан — расчёт годового "
                     "образования по годам не приведён.", align="justify")
        for i, r in enumerate(data, start=1):
            _heading(doc, f"3.{i}. {r['name'] or 'Отход'} ({_code(r['fkko'])}, "
                          f"{_roman(r['hazard']) if r['hazard'] else 'класс не определён'})", 2)
            if r.get("statistics"):
                _stat_period_table(doc, r["statistics"], per)
                continue
            if r["method"] == "project" and r["norm"] == 0:
                _para(doc, "В проекте указано 0 т/год. До сверки годовой максимум не подтверждён.")
                continue
            if not r["norm"]:
                _para(doc, "Норматив образования не определён — годовое образование не "
                           "рассчитано.", align="justify")
                continue
            if per["ok"]:
                _table(doc, ["Год", "Годовое образование отходов, т"],
                       [[str(y), _f(r["norm"])] for y in per["years"]],
                       widths_cm=[3, 6], font_size=10)
            _para(doc, f"Норматив установлен в т/год — годовое образование принято равным "
                       f"нормативу; максимальное годовое образование по объекту в целом — "
                       f"{_f(max_annual(r))} т.", align="justify")
    table = [[str(i), r["name"] or NA, _code(r["fkko"]), *_norm_cells(r),
              _f(max_annual(r))] for i, r in enumerate(data, start=1)]
    _app_caption(doc, st, ("Сводные данные о нормативах образования отходов и максимальном "
                           "количестве образования отходов за период строительства"
                           if b["construction"] else
                           "Сводные данные о нормативах образования отходов и максимальном "
                           "годовом количестве образования отходов"), 3)
    _form_table(doc, [["N", _H_NAME_FKKO, _H_CODE, "Норматив образования отходов", None,
                       u["p3max"]],
                      ["^", "^", "^", "Единица измерения", "Величина", "^"]],
                table, numbers=_nums(6), widths_cm=[0.9, 6, 2.6, 2.2, 2.2, 2.6],
                empty_text="Сведения об отходах отсутствуют")
    _class_table(doc, st, data, b)


def _s228_4(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 4 (п. 16 — I категория, п. 18 — II): основание — п. 5;
    подразделы 4.1–4.5 по прил. 4–9."""
    v = _variant(ctx)
    _heading(doc, _T228["4"][v], 1)
    what = {"I": "лимитов на размещение отходов", "II": "массы или объёма размещаемых отходов"}
    if v:
        _para(doc, (f"Обоснование {what[v]} выполнено с учётом сведений, указанных в п. 5 "
                    "Методических указаний: о местах (площадках) накопления отходов, о "
                    "возможностях обработки, утилизации, обезвреживания отходов "
                    "самостоятельно или посредством передачи другим юридическим лицам, "
                    "индивидуальным предпринимателям, об объектах размещения отходов и о "
                    "количестве планируемых к размещению отходов."), align="justify")
    else:
        _para(doc, "Сведения о местах накопления и о планируемом обращении с отходами "
                   "приводятся справочно.", align="justify")
    if v == "I":
        k = _ker_parts()
        if k["act"]:
            _para(doc, ("В лимиты на размещение отходов не включается масса отходов, "
                        "накапливаемых для их реализации, обработки, утилизации, "
                        f"обезвреживания (п. 4 {_ker_case(k['title'], 'Порядка')}, утверждённого "
                        f"{_instr(k['act'])})."), align="justify")
    _sec_6(doc, ctx, st)
    _s228_4_2(doc, ctx, st)
    _s228_4_3(doc, ctx, st)
    _s228_4_4(doc, ctx, st)
    _s228_4_5(doc, ctx, st)


def _s228_4_2(doc, ctx: ReportContext, st: dict) -> None:
    """4.2 — своя обработка, утилизация, обезвреживание (прил. 5); ГЭЭ при
    ликвидации горных выработок отходами — реквизиты из ввода (gee)."""
    data, b = st["data"], st["basis"]
    u = _units(b)
    extra = _extra(ctx)
    _heading(doc, _T228["4.2"], 2)
    own = [x for x in (extra.get("own_treatment") or []) if isinstance(x, dict)]
    known = [r for r in data if r["plan"]["kind"]]
    all_known = bool(data) and len(known) == len(data)
    for x in own:
        if _space(x.get("gee")):
            _para(doc, f"{_space(x.get('name')) or 'Отход'}: реквизиты положительного заключения "
                       f"государственной экологической экспертизы на проект ликвидации горных "
                       f"выработок — {_space(x.get('gee'))}.", align="justify")
    _app_caption(doc, st, "Сведения о планируемой ежегодной обработке и (или) утилизации, и "
                          "(или) обезвреживании отходов", 5)
    _form_table(doc, [["N", "Наименование вида отходов", _H_CODE, "Класс опасности",
                       "Наименование технологического процесса", u["p5"], None, None, None],
                      ["^", "^", "^", "^", "^", "обработка", "утилизация", "обезвреживание",
                       "Всего"]],
                [[str(i), _space(x.get("name")) or NA, _code(_digits(x.get("fkko"))),
                  _roman(x.get("hazard")), _space(x.get("process")) or NA,
                  _f(x.get("processing")), _f(x.get("util")), _f(x.get("neutral")),
                  _f(x.get("total"))] for i, x in enumerate(own, start=1)],
                numbers=_nums(9), widths_cm=[1, 5.5, 2.6, 1.4, 4.5, 2.2, 2.2, 2.4, 2.2],
                empty_text=("Обработка, утилизация, обезвреживание отходов самим хозяйствующим "
                            "субъектом не предусмотрены: все отходы передаются другим "
                            "хозяйствующим субъектам (п. 4.3)" if all_known else
                            "Сведения о собственной обработке, утилизации, обезвреживании "
                            "отходов отсутствуют"))


def _s228_4_3(doc, ctx: ReportContext, st: dict) -> None:
    """4.3 — одна таблица передачи по прил. 6 (вместо 7.2 и 7.5 № 1021):
    графы 5–7 — обработка, утилизация, обезвреживание; 8 — хранение и
    захоронение (общий номер), 9 — всего для размещения («размещение» без
    уточнения — только здесь); 10 — всего передача (5–7 + 9); 11 — получатель
    с ИНН; 12–13 — договор и срок; 14 — объект ГРОРО. Исключение для
    операторов (п. 16 3), 18 3)): ТКО — региональному, I–II класс —
    федеральному оператору с договором и указанным адресом (графа 11 —
    наименование, адрес, ИНН) — цель, ГРОРО и срок можно не указывать
    (известное печатается); без адреса исключения нет."""
    data, b, draft = st["data"], st["basis"], st["draft"]
    u = _units(b)
    mu = st.get("mu") or mu_edition(ctx)
    day = _doc_day(mu)
    _heading(doc, _T228["4.3"], 2)
    rows_t, shown = [], []
    for r in data:
        p = r["plan"]
        exempt = _exempt_of(r, day, True)
        if not p["kind"] and not exempt:
            continue
        shown.append(r)
        recs = p["receivers"]
        k = p["kind"]
        place = k in _PLACE


        ex_ids = {id(x) for x in exempt}
        rows_t.append([
            str(len(shown)), r["name"] or NA, _code(r["fkko"]), _roman(r["hazard"]),
            _amount(r, "processing"), _amount(r, "util"), _amount(r, "neutral"),
            _amount(r, "storage"), _amount(r, "burial"), _transfer_cell(r) if place else NA,
            _transfer_cell(r),
            "; ".join(receiver_text(x, address=id(x) in ex_ids) for x in recs)
            or _mark("получатель, ИНН", draft, NA),
            _per_receiver(recs, "contract"), _per_receiver(recs, "term", draft, day),
            _per_receiver(recs, "groro") if (place or exempt) else NA])
    with_goal = [r for r in shown if r["plan"]["kind"]]
    if with_goal:
        _para(doc, (f"Цели передачи — по {_sources_words(with_goal)}." if
                    {r["plan"]["source"] for r in with_goal} == {"movement"} else
                    f"Цели передачи и получатели — по {_sources_words(with_goal)}."),
              align="justify")
    no_goal = [r for r in shown if not r["plan"]["kind"]]
    if no_goal:
        _para(doc, "Цель передачи не отражается (отход передаётся оператору по обращению с "
                   "отходами по договору, п. " + ("16" if _variant(ctx) == "I" else "18")
                   + " 3) Методических указаний): " + "; ".join(
                       f"{_label(r)} ({_code(r['fkko'])})" for r in no_goal) + ".",
              align="justify")
    unknown = [r for r in data if r not in shown]
    _app_caption(doc, st, "Сведения о планируемой ежегодной передаче отходов другим "
                          "хозяйствующим субъектам с целью их дальнейшей обработки и (или) "
                          "утилизации, и (или) обезвреживания, и (или) размещения", 6)
    _form_table(doc, [
        ["N", "Наименование вида отходов", _H_CODE, "Класс опасности", u["p6"], None, None,
         None, None, None, u["p6t"],
         "Фамилия, имя и отчество (при наличии) индивидуального предпринимателя, полное "
         "наименование юридического лица, которому передаются отходы, идентификационный номер "
         "налогоплательщика",
         "Дата и номер действующего договора на передачу отходов",
         "Срок действия действующего договора",
         "Наименование и номер объекта размещения отходов в государственном реестре объектов "
         "размещения отходов*"],
        ["^", "^", "^", "^", "для обработки", "для утилизации", "для обезвреживания",
         "Для размещения", None, None, "^", "^", "^", "^", "^"],
        ["^", "^", "^", "^", "^", "^", "^", "хранение", "захоронение", "всего", "^", "^", "^",
         "^", "^"]],
        rows_t, numbers=["1", "2", "3", "4", "5", "6", "7", "8", None, "9", "10", "11", "12",
                         "13", "14"],
        widths_cm=[0.8, 3.6, 2.2, 1.0, 1.3, 1.3, 1.4, 1.2, 1.3, 1.2, 1.5, 4.0, 2.2, 1.6, 2.4],
        empty_text="Сведения о передаче отходов другим хозяйствующим субъектам отсутствуют")
    if unknown:
        _para(doc, "Цель передачи (обработка, утилизация, обезвреживание или размещение) по "
                   "исходным данным не определена для: "
                   + "; ".join(f"{_label(r)} ({_code(r['fkko'])})" for r in unknown) + "."
                   + (" " + _mark("цель передачи по графе «Цели накопления» ООС или "
                                  "операции справки-акта", True) if draft else ""),
              align="justify")


def _intake_place(x: dict) -> bool:
    """Строка приёма отходов (extra.waste_intake) с размещением на собственном
    ОРО — ключи storage / burial (прил. 9)."""
    return any(_num(x.get(k)) for k in ("storage", "burial"))


def _s228_4_4(doc, ctx: ReportContext, st: dict) -> None:
    """4.4 — приём отходов для обработки, утилизации, обезвреживания (прил. 7;
    графа 8 — без «места нахождения», как в образце)."""
    u = _units(st["basis"])
    _heading(doc, _T228["4.4"], 2)
    intake = [x for x in (_extra(ctx).get("waste_intake") or []) if isinstance(x, dict)
              and (any(_num(x.get(k)) for k in ("processing", "util", "neutral"))
                   or not _intake_place(x))]
    _app_caption(doc, st, "Сведения о планируемом ежегодном приёме отходов от других "
                          "хозяйствующих субъектов с целью их дальнейшей обработки и (или) "
                          "утилизации, и (или) обезвреживания", 7)
    _form_table(doc, [
        ["N", "Наименование вида отходов", _H_CODE, "Класс опасности", u["p7"], None, None,
         "Фамилия, имя и отчество (при наличии) индивидуального предпринимателя, полное "
         "наименование юридического лица, которые передают отходы, идентификационный номер "
         "налогоплательщика",
         "Дата и номер договора на передачу отходов", "Срок действия договора"],
        ["^", "^", "^", "^", "для обработки", "для утилизации", "для обезвреживания", "^", "^",
         "^"]],
        [[str(i), _space(x.get("name")) or NA, _code(_digits(x.get("fkko"))),
          _roman(x.get("hazard")), _f(x.get("processing")), _f(x.get("util")),
          _f(x.get("neutral")), _space(x.get("from")) or NA, _space(x.get("contract")) or NA,
          _space(x.get("term")) or NA] for i, x in enumerate(intake, start=1)],
        numbers=_nums(10), widths_cm=[1, 4.6, 2.4, 1.2, 1.7, 1.7, 1.9, 5.4, 2.6, 2.0],
        empty_text="Сведения о приёме отходов от других хозяйствующих субъектов отсутствуют")


def _s228_4_5(doc, ctx: ReportContext, st: dict) -> None:
    """4.5 — собственные ОРО: обоснование по результатам инвентаризации ОРО
    (п. 16 5), 18 5)); прил. 8 — свои отходы, прил. 9 — принятые от других
    (extra.waste_intake, ключи storage / burial)."""
    data, b = st["data"], st["basis"]
    u = _units(b)
    extra = _extra(ctx)
    _heading(doc, _T228["4.5"], 2)
    if _own_stat_rows(data):
        _para(doc, _OWN_STAT_NOTE)
    own_oro = _space(extra.get("own_oro"))
    if own_oro:
        inv = _oro_inventory(ctx)
        _para(doc, f"Самостоятельно эксплуатируемый (собственный) объект размещения отходов — "
                   f"{own_oro}. Планируемое ежегодное размещение отходов обосновано по "
                   f"результатам инвентаризации собственных объектов размещения отходов"
                   + (f" ({inv})" if inv else "") + ".", align="justify")
    head = [["N", "Наименование вида отходов", _H_CODE, "Класс опасности",
             "Наименование и номер объекта размещения отходов в государственном реестре "
             "объектов размещения отходов*, номер объекта на карте-схеме расположения мест "
             "накопления отходов", u["p8"], None, None],
            ["^", "^", "^", "^", "^", "Хранение", "Захоронение", "Всего"]]
    widths = [1, 6, 2.6, 1.4, 6, 2.4, 2.4, 2.4]
    own_rows = [[str(i), r["name"] or NA, _code(r["fkko"]), _roman(r["hazard"]),
                 own_oro or NA, NA, NA, _f(r["limit"])]
                for i, r in enumerate([r for r in data if r["limit"]], start=1)]
    _app_caption(doc, st, "Сведения о планируемом ежегодном размещении отходов, образующихся у "
                          "хозяйствующего субъекта, на самостоятельно эксплуатируемых "
                          "(собственных) объектах размещения отходов", 8)
    _form_table(doc, head, own_rows, numbers=_nums(8), widths_cm=widths,
                empty_text=("Сведения о размещении отходов на собственных объектах размещения "
                            "отходов отсутствуют" if own_oro else
                            "Сведения о самостоятельно эксплуатируемых (собственных) объектах "
                            "размещения отходов отсутствуют"))
    intake = [x for x in (extra.get("waste_intake") or []) if isinstance(x, dict)
              and _intake_place(x)]
    in_rows = [[str(i), _space(x.get("name")) or NA, _code(_digits(x.get("fkko"))),
                _roman(x.get("hazard")), _space(x.get("oro")) or own_oro or NA,
                _f(x.get("storage")), _f(x.get("burial")),
                _f(_dsum([x.get("storage"), x.get("burial")]))]
               for i, x in enumerate(intake, start=1)]
    _app_caption(doc, st, "Сведения о планируемом ежегодном размещении отходов, принятых от "
                          "других хозяйствующих субъектов, на самостоятельно эксплуатируемых "
                          "(собственных) объектах размещения отходов", 9)
    _form_table(doc, head, in_rows, numbers=_nums(8), widths_cm=widths,
                empty_text="Сведения о размещении на собственных объектах отходов, принятых от "
                           "других хозяйствующих субъектов, отсутствуют")


_GRORO_RX = re.compile(r"\d{2}-\d{5}-[А-ЯЁA-Z]-\d{5}-\d{6}")


def _split_oro(text: str) -> tuple[str, str]:
    """ЭКО.DOC."""
    s = _space(text)
    m = _GRORO_RX.search(s)
    if not m:
        return s, ""
    name = (s[:m.start()] + s[m.end():]).strip(" ,;№—-")
    return re.sub(r"\s*№\s*$", "", name).strip(" ,;"), m.group(0)


def _s228_5(doc, ctx: ReportContext, st: dict) -> None:
    """Раздел 5: I категория — прил. 10 (_s228_5_i), II категория и прочие —
    прил. 11 (графа «Наименование» перед «Кодом», как в образце)."""
    data, b = st["data"], st["basis"]
    v = _variant(ctx)
    _heading(doc, _T228["5"][v], 1)
    if v == "I":
        _s228_5_i(doc, ctx, st)
    else:
        u = _units(b)
        own_oro = _space(_extra(ctx).get("own_oro"))
        totals = class_totals(data)
        table = []
        n = 0
        for t in totals:
            if t["cls"] is None:
                continue
            rs = [r for r in data if (r["hazard"] == t["cls"] if t["cls"] else
                                      r["hazard"] not in (1, 2, 3, 4, 5))]
            for r in rs:
                placing = r["plan"]["kind"] in _PLACE
                recs = r["plan"]["receivers"]
                n += 1
                table.append([str(n), r["name"] or NA, _code(r["fkko"]), _roman(r["hazard"]),
                              _f(max_annual(r)), _f(r["limit"]),
                              own_oro if r["limit"] and own_oro else NA,
                              _transfer_cell(r) if placing else NA,
                              _per_receiver(recs, "groro") if placing else NA])
            table.append([" ", f"Итого отходов {t['label'].replace(' класс', '')} класса "
                               f"опасности" if t["cls"] else f"Итого: {t['label']}", " ", " ",
                          _f(t["t"]), _f(_dsum(r["limit"] for r in rs if r["limit"])), " ",
                          _placed_cell(rs), " "])
        total = totals[-1]
        table.append([" ", "ВСЕГО", " ", " ", _f(total["t"]),
                      _f(_dsum(r["limit"] for r in data if r["limit"])), " ",
                      _placed_cell(data), " "])
        _app_caption(doc, st, ("Сводные данные по образованию отходов и их размещению для "
                               "объектов II категории" if v else
                               "Сводные данные по образованию отходов и их размещению"), 11)
        _form_table(doc, [["N", "Наименование вида отходов", _H_CODE, "Класс опасности",
                           u["p11max"], u["p11own"], None, u["p11oth"], None],
                          ["^", "^", "^", "^", "^", "количество", _H_GRORO_NO, "количество",
                           _H_GRORO_NO]],
                    table if data else [], numbers=_nums(9),
                    widths_cm=[1, 7, 2.6, 1.6, 2.4, 2.4, 2.8, 2.6, 3],
                    empty_text="Сведения об отходах отсутствуют")
    totals = class_totals(data)
    total = totals[-1]
    if data and total["t"] is not None:
        kind = "годовой максимум" if total["by_year"] else "норматив"
        _para(doc, f"Всего: {len(data)} {_plural(len(data), _VID)} отходов, {kind} "
                   f"образования — {_f(total['t'])} {b['unit']}"
                   + (f" ({_f(total['m3'])} м³)" if total["m3"] is not None
                      and not total["m3_missing"] else "") + ".", align="justify")


def _year_heads(per: dict) -> list[str]:
    """Графы «по годам» прил. 10: первая и последняя — даты начала и окончания
    периода, между ними — годы; без периода — пустые графы образца."""
    if not per["ok"]:
        return ["__.__.20__"] + ["20__"] * 6 + ["__.__.20__"]
    ys = per["years"]
    if len(ys) == 1:
        return [f"{per['start']:%d.%m.%Y}–{per['end']:%d.%m.%Y}"]
    return [f"{per['start']:%d.%m.%Y}"] + [str(y) for y in ys[1:-1]] + [f"{per['end']:%d.%m.%Y}"]


def limits_by_year(value, per: dict) -> list[float | None]:
    """Лимит по годам периода: годовая масса × доля года в периоде (неполные
    первый и последний годы — пропорционально дням, year_share), округление
    как при печати (3 знака); без периода — пусто."""
    d = _dec(value)
    if d is None or not per["ok"]:
        return []
    return [_q(d * year_share(per, y)) for y in per["years"]]


def _s228_5_i(doc, ctx: ReportContext, st: dict) -> None:
    """Прил. 10 — три части с общей графой «А»: 1) сведения об образовании
    (графы 1–5); 2) передача для размещения другим лицам (графы 6–16: объект,
    номер ГРОРО, лимит всего и по годам); 3) собственные ОРО (графы 17–27).
    Лимит года = годовая масса размещения × доля года в периоде; «Всего» —
    сумма показанных лет. Наименования ОРО получателя в базе нет — прочерк
    (пробел); ТКО и отходы I–II классов вправе не отражать (п. 17) —
    известное печатается."""
    data, b = st["data"], st["basis"]
    u = _units(b)
    per = norm_period(ctx)
    heads = _year_heads(per)
    ny = len(heads)
    _para(doc, "Величина лимита на размещение отходов на календарный год может использоваться "
               "для размещения отходов в любой период времени в течение соответствующего "
               "календарного года (п. 17 Методических указаний).", align="justify")
    num = {id(r): i for i, r in enumerate(data, start=1)}
    t1 = [[str(i), r["name"] or NA, _code(r["fkko"]), *_norm_cells(r),
           _f(max_annual(r))] for i, r in enumerate(data, start=1)]
    _app_caption(doc, st, "Сводные данные по образованию отходов и лимитам на их размещение для "
                          "объектов I категории. Сведения об образовании отходов", 10)
    _form_table(doc, [["N", "Сведения об образовании отходов", None, None, None, None],
                      ["^", "Наименование вида отходов", _H_CODE, "Норматив образования отходов",
                       None, u["p3max"]],
                      ["^", "^", "^", "Единица измерения", "Величина", "^"]],
                t1, numbers=["А", "1", "2", "3", "4", "5"],
                widths_cm=[1, 9, 3, 3, 3, 4], empty_text="Сведения об отходах отсутствуют")

    def part(title: str, rows_src: list[tuple], first: int, *, external: bool = False):
        out = []
        for r, oro, groro, value in rows_src:
            variable = value is None and _variable(r)
            if external and _stat_split_required(r):
                ys = [None] * ny
            elif variable:
                ys = [_q(_dec(p["annual"]) * year_share(per, p["year"]))
                      if p["annual"] is not None else None for p in r["statistics"]["plans"]]
            else:
                ys = limits_by_year(value, per)
            fmt = _stat_fmt if variable else _f
            out.append([str(num[id(r)]), oro or NA, groro or NA,
                        fmt(_dsum(ys)) if ys and None not in ys and (not variable or r["norm"] is not None)
                        else NA] + ([fmt(x) for x in ys] if ys else [NA] * ny))
        head = [["N", title] + [None] * (2 + ny),
                ["^", "Наименование объекта размещения отходов",
                 "Номер объекта размещения отходов в государственном реестре объектов "
                 "размещения отходов*", "Лимиты на размещение отходов, тонн"] + [None] * ny,
                ["^", "^", "^", "Всего", "В том числе по годам, с указанием даты начала и даты "
                                         "окончания"] + [None] * (ny - 1),
                ["^", "^", "^", "^"] + heads]
        return head, out, ["А"] + [str(first + i) for i in range(3 + ny)]

    transfer = []
    for r in data:
        if r["plan"]["kind"] in _PLACE and (r["norm"] or _variable(r)):
            groro = "; ".join(dict.fromkeys(x["groro"] for x in r["plan"]["receivers"]
                                            if x.get("groro")))
            transfer.append((r, "", groro, None if _variable(r) else r["norm"]))
    head, rows2, nums = part("Отходы, передаваемые для размещения другим индивидуальным "
                             "предпринимателям, юридическим лицам", transfer, 6, external=True)
    _app_caption(doc, st, "Сводные данные по образованию отходов и лимитам на их размещение для "
                          "объектов I категории (продолжение). Отходы, передаваемые для "
                          "размещения другим индивидуальным предпринимателям, юридическим "
                          "лицам", 10)
    _form_table(doc, head, rows2, numbers=nums, font_size=7,
                empty_text="Передача отходов для размещения другим лицам не предусмотрена")
    oro_name, oro_no = _split_oro(_extra(ctx).get("own_oro"))
    own = [(r, oro_name, oro_no, r["limit"]) for r in data if r["limit"]]


    from ecodoc.core.waste_agg import is_tko
    tko_in = [x for x in (_extra(ctx).get("waste_intake") or []) if isinstance(x, dict)
              and _intake_place(x) and is_tko(x.get("fkko"))]
    extra_n = []
    for k, x in enumerate(tko_in, start=len(data) + 1):
        pseudo = {"_n": k}
        num[id(pseudo)] = k
        extra_n.append((k, x))
        own.append((pseudo, _space(x.get("oro")) or oro_name, oro_no,
                    _dsum([x.get("storage"), x.get("burial")])))


    head, rows3, nums = part("Отходы, размещаемые на самостоятельно эксплуатируемых "
                             "(собственных) объектах размещения отходов", own, 6 + 3 + ny)
    _app_caption(doc, st, "Сводные данные по образованию отходов и лимитам на их размещение для "
                          "объектов I категории (продолжение). Отходы, размещаемые на "
                          "самостоятельно эксплуатируемых (собственных) объектах размещения "
                          "отходов", 10)
    _form_table(doc, head, rows3, numbers=nums, font_size=7,
                empty_text="Сведения о размещении отходов на собственных объектах размещения "
                           "отходов отсутствуют")
    if extra_n:
        _para(doc, "В части 3 " + "; ".join(
            f"под № {k} — {_space(x.get('name')) or 'твёрдые коммунальные отходы'} "
            f"({_code(_digits(x.get('fkko')))})" for k, x in extra_n)
            + ": твёрдые коммунальные отходы, принятые от других лиц и планируемые к размещению "
              "на собственном объекте размещения отходов (п. 17 Методических указаний).",
            align="justify")
    if per["ok"] and (transfer or own):
        spans = _partial_spans(per)
        if spans:
            _para(doc, "Лимиты неполных лет периода действия ("
                       + spans + ") рассчитаны пропорционально числу дней действия "
                       "нормативов в году; «Всего» — сумма лимитов по годам.", italic=True,
                  size=10, align="justify")


def _partial_spans(per: dict) -> str:
    """Неполные годы периода действия нормативов (year_share < 1): «2027 г. —
    с 01.03.2027 по 31.12.2027, 306 дней; …»; без периода или без неполных
    лет — «». Одна формулировка для раздела 3 и примечания под прил. 10."""
    if not per.get("ok"):
        return ""
    spans = []
    for y in per["years"]:
        if year_share(per, y) >= 1:
            continue
        a = max(_dt.date(y, 1, 1), per["start"])
        z = min(_dt.date(y, 12, 31), per["end"])
        spans.append(f"{y} г. — с {a:%d.%m.%Y} по {z:%d.%m.%Y}, {(z - a).days + 1} "
                     f"{_plural((z - a).days + 1, ('день', 'дня', 'дней'))}")
    return "; ".join(spans)


def _build_docx_228(ctx: ReportContext, out_path, st: dict) -> Path:
    """Текстовая часть по № 228 (п. 12): титул и содержание, «Введение»,
    разделы 1–3 (книжная), 4–5 (альбомная — таблицы прил. 4–11 в 8–15 граф),
    список источников и приложения (книжная)."""
    from ecodoc.core import docx_base
    draft = st["draft"]
    path = _final_path(Path(out_path), draft)
    st["tables"] = 0
    doc = docx_base.new_document(margins=(2.5, 1.5, 2, 2))
    _sec_title(doc, ctx, st)
    _heading(doc, "Содержание", 1)
    for line in _toc_228(ctx) + ([_GAPS_TITLE] if draft else []):
        _para(doc, line)
    doc.add_page_break()
    _s228_intro(doc, ctx, st)
    _s228_1(doc, ctx, st)
    _s228_2(doc, ctx, st)
    _s228_3(doc, ctx, st)
    docx_base.add_section(doc, landscape=True)
    _s228_4(doc, ctx, st)
    _s228_5(doc, ctx, st)
    docx_base.add_section(doc, landscape=False)
    _sec_sources(doc, ctx, st)
    _sec_appendices(doc, ctx, st)
    if draft:
        _sec_gaps(doc, st)
    else:
        docx_base.strip_marks(doc, False)
    doc.save(path)
    if draft:
        docx_base.stamp_draft(path, st["reason"])
    return path


def _sec_gaps(doc, st: dict) -> None:
    _heading(doc, _GAPS_TITLE, 1)
    problems = st["problems"]
    if not problems:
        _para(doc, "Замечаний нет.")
    for g in problems:
        _para(doc, "• " + g, size=10)


def _build_docx(ctx: ReportContext, out_path, st: dict) -> Path:
    """Текстовая часть по редакции mu_edition: № 228 — _build_docx_228
    (п. 12 № 228), № 1021 — прежняя структура (титул по прил. 1, разделы
    1–8; таблицы прил. 5, 7, 11, 13 — 9–11 граф — на альбомных листах)."""
    from ecodoc.core import docx_base
    if _ed228(st):
        return _build_docx_228(ctx, out_path, st)
    draft = st["draft"]
    path = _final_path(Path(out_path), draft)
    st["tables"] = 0
    doc = docx_base.new_document(margins=(2.5, 1.5, 2, 2))
    _sec_title(doc, ctx, st)
    _heading(doc, "Содержание", 1)
    for line in _TOC[:8] + [_toc_8(ctx)] + _TOC[9:] + ([_GAPS_TITLE] if draft else []):
        _para(doc, line)
    doc.add_page_break()
    _sec_intro(doc, ctx, st)
    _sec_1(doc, ctx, st)
    _sec_2(doc, ctx, st)
    _sec_3(doc, ctx, st)
    _sec_4(doc, ctx, st)
    _sec_5(doc, ctx, st)
    docx_base.add_section(doc, landscape=True)
    _sec_6(doc, ctx, st)
    _sec_7(doc, ctx, st)
    _sec_8(doc, ctx, st)
    docx_base.add_section(doc, landscape=False)
    _sec_sources(doc, ctx, st)
    _sec_appendices(doc, ctx, st)
    if draft:
        _sec_gaps(doc, st)
    else:
        docx_base.strip_marks(doc, False)
    doc.save(path)
    if draft:
        docx_base.stamp_draft(path, st["reason"])
    return path


def generate_docx(ctx: ReportContext, out_path: str | Path,
                  draft: bool | None = None) -> Path:
    """Текстовая часть ПНООЛР (.docx) по редакции Методических указаний
    (mu_edition): до 01.09.2026 — по структуре приказа № 1021, с 01.09.2026 —
    по п. 12 приказа № 228.
    draft=None → extra['pnoolr']['draft'] (по умолчанию чистовик): пометки
    «[требуется: …]» и раздел «Пометки программы: что дописать или уточнить»
    — только в черновике (файл ЧЕРНОВИК_<имя>, первой строкой «ЧЕРНОВИК — не
    для утверждения: …»); реквизиты организации «чужие» или расходятся с
    выпиской/карточкой — всегда черновик (core/org_guard, К1). Перечень
    пропусков — gaps(). Возвращает фактический путь."""
    st = _state(ctx, draft)
    return _build_docx(ctx, out_path, st)





def _bold_row(ws, row: int, ncols: int) -> None:
    from openpyxl.styles import Font
    for col in range(1, ncols + 1):
        ws.cell(row=row, column=col).font = Font(bold=True)


def _stat_xlsx(wb, ctx: ReportContext, data: list[dict]) -> None:
    """История, расчёт с формулами и контрольные числа для просмотра без Excel."""
    used = [r for r in data if (r.get("statistics") or {}).get("history") or _variable(r)]
    if not used:
        return
    facts = wb.create_sheet("Статистический расчёт")
    annual = wb.create_sheet("План по годам")
    xlsx.header_row(facts, 1, ["Код ФККО", "Год", "Сырьё или продукция", "Ед.", "Образовано, т",
                               "Объём", "Расчёт, т/ед.", "Удельное значение, т/ед.",
                               "Документы по массе и объёму"], [20, 12, 31, 12, 18, 19, 20, 23, 53])
    xlsx.header_row(annual, 1, ["Код ФККО", "Год", "Сырьё или продукция", "Ед.", "Годовой план",
                                "Основание плана", "Среднее, т/ед.", "До округления в Excel, т/год",
                                "Образование, т/год", "Ориентир по учёту, т/год", "Статус"],
                    [20, 14, 30, 12, 18, 38, 21, 21, 20, 18, 40])
    for ws in (facts, annual):
        ws.freeze_panes = "C2"
        ws.row_dimensions[1].height = 42
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.print_title_rows = "1:1"

    def row(ws, values, text_cols):
        line = ws.max_row + 1
        xlsx.data_row(ws, line, values)

        for col in text_cols:
            ws.cell(line, col).data_type = "s"
        return line

    for r in used:
        stat = r["statistics"]
        code = _code(r["fkko"])
        first = facts.max_row + 1
        for h in stat["history"]:
            i = facts.max_row + 1
            ratio = h["specific"]
            row(facts, [code, h["year"], h["basis"], h["unit"], h["mass"], h["volume"],
                        f"=E{i}/F{i}" if ratio is not None else None, ratio, h["source"]], [1, 3, 4, 9])
        last = facts.max_row
        mean = f"=AVERAGE(G{first}:G{last})" if stat["specific"] is not None else None
        index = row(facts, [code, "Среднее", stat["basis"], stat["unit"], None, None, mean,
                            stat["specific"], "По годам с равным весом" if mean else "Не рассчитано"],
                    [1, 2, 3, 4, 9])
        _bold_row(facts, index, 9)
        fallback = dict(year=None, volume=stat["plan_volume"], source=stat["plan_source"],
                        annual=stat["annual"], gaps=[])
        for item in stat["plans"] or [fallback]:
            j = annual.max_row + 1
            calc = None
            if item["annual"] is not None:


                calc = f"=G{j}*E{j}"
            status = "Рассчитано" if stat["ready"] else "Черновик — " + (item["gaps"] or stat["gaps"])[0]
            row(annual, [code, item["year"], stat["basis"], stat["unit"], item["volume"],
                         item["source"], f"='Статистический расчёт'!G{index}" if mean else None,
                         calc, item["annual"], stat["reference"], status],
                [1, 3, 4, 6, 11])


def _year_totals_xlsx(wb, totals: list[dict]) -> None:
    """Годовые суммы и контроль максимума. Пропуски не сводятся к нулю."""
    sheet = wb.create_sheet("Итоги по годам")
    sheet.freeze_panes = "B2"
    xlsx.header_row(sheet, 1, ["Год"] + [f"{t['label']}, т" for t in totals],
                    [28] + [22] * len(totals))
    for year in totals[-1]["by_year"]:
        xlsx.data_row(sheet, sheet.max_row + 1, [year] + [t["by_year"][year] for t in totals])
    xlsx.data_row(sheet, sheet.max_row + 1, ["Максимум за год, т"] + [t["t"] for t in totals])
    _bold_row(sheet, sheet.max_row, len(totals) + 1)
    if totals[-1]["t"] is None:
        xlsx.data_row(sheet, sheet.max_row + 1, ["Неполные данные. Максимум по объекту не определён."])


def _build_xlsx(ctx: ReportContext, out_path, st: dict) -> Path:
    """Расчётная часть: Титул (штамп черновика и «не требуется» первой
    строкой), Нормативы и лимиты (ФККО с пробелами, класс римской, числа
    числами, итоги по классам и ИТОГО — формулами SUMIF/SUM), Расчёт по
    формулам (если был), Факт по годам (если были акты; среднее — формулой),
    Чего не хватает (только черновик)."""
    from ecodoc.core import docx_base, fkko
    draft, data, b, req = st["draft"], st["data"], st["basis"], st["req"]
    path = _final_path(Path(out_path), draft)
    org = ctx.organization
    o = _main_object(ctx)
    v = req["view"]
    unit = b["unit"]
    wb = xlsx.new_workbook()

    ws = wb.create_sheet("Титул")
    r0 = 1
    stamps = []
    if draft:
        stamps.append(docx_base.draft_mark_text(st["reason"]))
    warn = _applicability_warning(ctx)
    if warn:
        stamps.append("ВНИМАНИЕ: " + warn[0].upper() + warn[1:])
    for s in stamps:
        xlsx.merge(ws, f"A{r0}:F{r0}", s, bold=True, align="left")
        r0 += 1
    xlsx.merge(ws, f"A{r0}:F{r0}", (TITLE_228 if _ed228(st) else TITLE).upper(), bold=True,
               align="center")
    xlsx.merge(ws, f"A{r0 + 1}:F{r0 + 1}", "расчётная часть (приложение к текстовой части)"
               + (f" · {ctx.period.year} год" if ctx.period.year and not b["construction"] else ""),
               align="center")
    pt = period_text(b)
    info = [("Организация", v["name"] or v["short_name"]),
            ("ИНН", v["inn"]), ("ОГРНИП" if getattr(org, "is_individual", False) else "ОГРН",
                                v["ogrn"]),
            ("Объект НВОС", _space(o.name) if o else ""),
            ("Код объекта НВОС", _space(o.code) if o else ""),
            ("Категория объекта", _cat(o)),
            ("Адрес объекта", _object_address(ctx)),
            ("Единица норматива", unit + (f" ({pt})" if pt else "")),
            ("Видов отходов", len(data))]
    for i, (label, value) in enumerate(info, start=r0 + 3):
        xlsx.cell(ws, f"A{i}", label, bold=True)
        xlsx.merge(ws, f"B{i}:F{i}", value if value not in (None, "") else "—", align="left")
    xlsx.widths(ws, {"A": 26, "B": 30, "C": 18, "D": 18, "E": 18, "F": 18})

    ws2 = wb.create_sheet("Нормативы и лимиты")
    variable = any(_variable(r) for r in data)
    totals = class_totals(data) if variable else []
    if variable:
        _year_totals_xlsx(wb, totals)
    head = ["№", "Наименование отхода", "Код ФККО", "Класс опасности",
            "Максимальное годовое образование, т" if variable else f"Норматив образования, {unit}",
            f"Объём, {b['unit_m3']}",
            "Метод определения норматива",
            "Обращение (план)", "Получатель", f"Размещение на собственных ОРО (лимит), {unit}"]
    xlsx.header_row(ws2, 1, head)
    xlsx.widths(ws2, {"A": 5, "B": 44, "C": 18, "D": 10, "E": 16, "F": 14, "G": 30, "H": 30,
                      "I": 36, "J": 18})
    for i, r in enumerate(data, start=1):
        value = max_annual(r) if variable else r["norm"]
        xlsx.data_row(ws2, i + 1, [
            i, r["name"] or "—", fkko.fmt(r["fkko"]) if r["fkko"] else "—",
            fkko.roman(r["hazard"]) or "—", 0 if value == 0 else _xnum(value), _xnum(r.get("m3")),
            ("статистический расчёт, см. лист «План по годам»" if _variable(r) else
             "статистический расчёт по годам и плану"
             if (r.get("statistics") or {}).get("annual") is not None else
             "по фактическому образованию за период строительства"
             if r["method"] == "fact" and b["construction"] else
             METHOD_SHORT.get(r["method"], "не определён")), plan_text(r),
            "; ".join(receiver_text(x) for x in r["plan"]["receivers"]) or "—",
            _xnum(r["limit"])])
    last = len(data) + 1
    row = last
    if data:
        classes = [c for c in (1, 2, 3, 4, 5) if any(r["hazard"] == c for r in data)]
        for cls in classes:
            row += 1
            rn = fkko.roman(cls)
            xlsx.data_row(ws2, row, [
                None, f"Итого {rn} класса", None, rn,
                next(t["t"] for t in totals if t["cls"] == cls) if variable else
                f'=SUMIF($D$2:$D${last},"{rn}",E$2:E${last})',
                f'=SUMIF($D$2:$D${last},"{rn}",F$2:F${last})', None, None, None,
                f'=SUMIF($D$2:$D${last},"{rn}",J$2:J${last})'])
            _bold_row(ws2, row, 10)
        row += 1
        xlsx.data_row(ws2, row, [None, "ИТОГО", None, None, totals[-1]["t"] if variable else f"=SUM(E2:E{last})",
                                 f"=SUM(F2:F{last})", None, None, None, f"=SUM(J2:J{last})"])
    else:
        row += 1
        xlsx.data_row(ws2, row, [None, "ИТОГО", None, None, None, None, None, None, None, None])
    _bold_row(ws2, row, 10)
    if variable:
        xlsx.merge(ws2, f"A{row+1}:J{row+1}", "Итоги — максимумы годовых сумм. "
                   "Расчёт по объекту и классам см. на листе «Итоги по годам».", align="left")
    if _own_stat_rows(data):
        pos = row + (2 if variable else 1)
        xlsx.merge(ws2, f"A{pos}:J{pos}", _OWN_STAT_NOTE, align="left")
        ws2.row_dimensions[pos].height = 38

    calc = [r for r in data if r.get("calc")]
    if calc:
        ws5 = wb.create_sheet("Расчёт по формулам")
        xlsx.header_row(ws5, 1, ["Наименование отхода", "Код ФККО", "Стадия",
                                 "Расчёт (исходные данные × норматив)", "т", "м³"])
        xlsx.widths(ws5, {"A": 44, "B": 18, "C": 14, "D": 90, "E": 12, "F": 12})
        row_i = 2
        for r in calc:
            c = r["calc"]
            for line in c["lines"]:
                xlsx.data_row(ws5, row_i, [r["name"] or "—", fkko.fmt(r["fkko"]), c["stage"],
                                           line, None, None])
                row_i += 1
            xlsx.data_row(ws5, row_i, [r["name"] or "—", fkko.fmt(r["fkko"]), c["stage"], "итого",
                                       _xnum(c["t"]), _xnum(c["m3"])])
            _bold_row(ws5, row_i, 6)
            row_i += 1

    _stat_xlsx(wb, ctx, data)
    years = sorted({y for r in data for y in r["years"]})
    if years:
        from openpyxl.utils import get_column_letter
        ws4 = wb.create_sheet("Факт по годам")


        heads = [str(y) for y in years]
        if b["construction"]:
            y0, y1 = _period_years(b)
            inwin = [j for j, y in enumerate(years)
                     if (y0 is None or y >= y0) and (y1 is None or y <= y1)]
            last_head, func = "За период строительства, т", "SUM"
        else:
            dev_year = next((r.get("dev_year") for r in data if r.get("dev_year")), None)
            if dev_year:
                inwin = [j for j, y in enumerate(years) if y < dev_year]
                heads = [h if y < dev_year else f"{h} (справочно, в норматив не входит)"
                         for h, y in zip(heads, years)]
                last_head = "Среднее за годы до года разработки, т/год"
            else:
                inwin, last_head = list(range(len(years))), "Среднее, т/год"
            func = "AVERAGE"
        xlsx.header_row(ws4, 1, ["Наименование отхода", "Код ФККО"] + heads + [last_head])
        xlsx.widths(ws4, {"A": 44, "B": 18})
        first = get_column_letter(3 + inwin[0]) if inwin else ""
        end = get_column_letter(3 + inwin[-1]) if inwin else ""
        for i, r in enumerate(data, start=2):
            vals = [_xnum(r["years"].get(y)) for y in years]
            agg = (f"=ROUND({func}({first}{i}:{end}{i}),3)"
                   if any(vals[j] is not None for j in inwin) else None)
            xlsx.data_row(ws4, i, [r["name"] or "—", fkko.fmt(r["fkko"]) if r["fkko"] else "—"]
                          + vals + [agg])

    if draft:
        from ecodoc.development.waste_inventory import GAPS_SHEET
        ws3 = wb.create_sheet(GAPS_SHEET)
        xlsx.header_row(ws3, 1, ["Что дописать или уточнить"])
        xlsx.widths(ws3, {"A": 110})
        for i, text in enumerate(st["problems"], start=2):
            xlsx.data_row(ws3, i, [text])

    return xlsx.save(wb, path)


def generate_xlsx(ctx: ReportContext, out_path: str | Path) -> Path:
    """Расчётная часть ПНООЛР (.xlsx); при неподтверждённых реквизитах или
    флаге черновика (extra.pnoolr.draft) — ЧЕРНОВИК_<имя>. Возвращает
    фактический путь."""
    st = _state(ctx, None)
    return _build_xlsx(ctx, out_path, st)


def generate(ctx: ReportContext, out_path: str | Path,
             draft: bool | None = None) -> Path:
    """ПНООЛР: .docx — текстовая часть по редакции Методических указаний (№ 1021
    или № 228, mu_edition), .xlsx — расчётная."""
    out = Path(out_path)
    if out.suffix.lower() == ".xlsx":
        return _build_xlsx(ctx, out, _state(ctx, draft))
    return generate_docx(ctx, out, draft=draft)


def generate_all(ctx: ReportContext, out_dir: str | Path,
                 draft: bool | None = None) -> dict:
    """Текстовая часть .docx + расчётная часть .xlsx одним статусом; ответ API
    {path, docx, xlsx, files, gaps, notes, draft, status, draft_reasons}:
    path — текстовая часть, files — оба файла фактическими путями (при
    черновике — с ЧЕРНОВИК_), docx/xlsx — те же пути отдельными ключами
    (штамп «не требуется» переименовывает все: server.mark_not_required_all,
    ревью Opus В8 / ревизия 28.10 В9); notes — напоминания «не сверено»,
    которые черновиком не делают (notes())."""
    out_dir = Path(out_dir)
    suffix = f"_{ctx.period.year}" if ctx.period.year else ""
    st = _state(ctx, draft)
    docx_path = _build_docx(ctx, out_dir / f"ПНООЛР{suffix}.docx", st)
    xlsx_path = _build_xlsx(ctx, out_dir / f"ПНООЛР_расчётная_часть{suffix}.xlsx", st)
    return {"path": str(docx_path), "docx": str(docx_path), "xlsx": str(xlsx_path),
            "files": [str(docx_path), str(xlsx_path)], "gaps": st["problems"],
            "notes": list(st["req"].get("notes") or []),
            "draft": st["draft"],
            "status": f"черновик: {st['reason']}" if st["draft"] else "чистовик",
            "draft_reasons": list(st["reasons"]) if st["draft"] else []}
