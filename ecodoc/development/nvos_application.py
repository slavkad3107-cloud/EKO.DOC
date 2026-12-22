"""Заявка о постановке объекта НВОС на государственный учёт.

Форма — приказ Минприроды России от 20.11.2025 № 633 (зарег. Минюстом
18.12.2025 № 84655), действует с 01.03.2026 по 01.03.2028; приказ № 532 от
12.08.2022 утратил силу. Текст формы: Формы\\Разработка\\НВОС постановка на
учет\\. Здесь собирается ЗАПОЛНЕННЫЙ ПРОЕКТ заявки (.docx, А4 — core/docx_base)
по разделам I–IV формы из данных базы; чего не хватает — в gaps() с
указанием, откуда поле берётся (выписка из реестра, РНС, раздел ООС, ЕГРЮЛ).

Правила (волна C, зона W4: З1 плана обучения, СР-ЗАЯВ З1–З14, ревизия В4,
ЗА-41 сверки волны A):
  * объект заявки — тот, кому заявка нужна: объект без кода НВОС
    (applicability.check(…, 'nvos-application')['objects']); выбор —
    extra['nvos_application']['object'] (код, наименование или номер по
    порядку с 1). Раньше брался первый объект С кодом (уже на учёте), и при
    базе «объект А на учёте + стройка Б без кода» заявка выходила по объекту
    А без единого сигнала (ЗА-41). При нескольких объектах в базе — пробел-предупреждение:
    по кому заявка нужна, по кому построена, а выбросы/отходы/вода/договоры
    в базе общие для площадки;
  * выписка из реестра, РНС и экспертиза — только своего объекта (по коду,
    номеру ЕРУЛ, номеру РНС и файлу РНС); данные площадки (выбросы, отходы,
    вода, МВНО, договоры) — как есть, с оговоркой при нескольких объектах;
  * редакция критериев категории — по ДАТЕ ПОДАЧИ (extra['nvos_application']
    ['date'], иначе сегодня): ПП РФ от 31.12.2020 № 2398 — до 01.09.2026
    (форма № 633, сноска 1), ПП РФ от 29.05.2026 № 636 — с 01.09.2026
    (план 1.14, эталон tests/etalon/nvos_application.json); пункт критериев —
    из выписки («III. 6. 3)» → «подпункт 3 пункта 6 раздела III критериев»),
    для стройки без выписки — «III. 6. 3)» и по ПП № 636 (пункт сверен по
    выписке из реестра), и по ПП № 2398 (раздел III, п. 6, подп. 3 — по
    официальному опубликованию; CONSTRUCTION_POINTER);
  * даты: начало — extra.construction.start → выписка (start_date, графа
    «дата ввода объекта в эксплуатацию» реестра; у стройки эколог пишет
    туда дату начала работ — СР-ЗАЯВ §8); окончание — только
    extra.construction.end (не вычисляется, срок РНС окончанием не
    считается); продолжительность — extra.construction.months / extra.
    construction_months → срок действия РНС объекта (с … до …);
  * п. 6 — графы формы по каждому источнику (порядковый номер и номер по
    инвентаризации, наименование, тип, координаты, геометрия, ГВС, вещества
    г/с и т/период (стройка) или т/год, ПНГ, парниковые газы) из
    air_inventory.sources (та же выборка стадии, что в инвентаризации);
  * п. 7 — extra.water (биотуалеты, мойка колёс с оборотной водой, ливневые
    стоки, сброс в водные объекты): по каждому выпуску в водный объект —
    графы формы № 633 (номер, координаты/бассейн/ВХУ, водный объект, его
    характеристики, массы т/год, объём куб. м/год = discharge[].volume в тыс. м³
    × 1000, автоматический контроль), пустая графа — свой пробел; приёмник-сеть
    (канализация, водоканал) — в блок сбросов в централизованную систему
    водоотведения (receiver_kind; волна ЗП-8); п. 8 — extra.oos_wastes стадии (масса,
    обращение и получатель по ООС) и свои договоры из extra.waste_contracts
    (договор другого лица — пробел, не печатается); МВНО —
    extra.accumulation_sites;
  * экспертиза — из РНС (extra.expertise, РНС объекта); ПЭК — дата из
    extra.pek_program_date / extra.pek.program_date / approved_date;
  * куда подаётся и уровень надзора — орган, выдавший выписку по объекту;
    иначе по коду (вторая группа «01» — федеральный, «02» — региональный) и
    I категории; иначе не утверждается: пробел с двумя вариантами (В-006
    п. 4 — по коду объекта, конфликт показывается, не решается);
  * подпись — должность по данным (core/org_guard.head_title_for: у ИП —
    «Индивидуальный предприниматель», «Генеральный директор» — только у
    хозяйственного общества или по документу), фамилия и инициалы в
    именительном падеже (waste_passport.short_fio: «Зверева Евгения
    Николаевича» из договора → «Зверев Е.Н.»); представитель —
    extra['nvos_application']['representative'];
  * реквизиты заявителя — через страж core/org_guard: чужое / расходится с
    выпиской или карточкой → прочерк + пробел, чистовик сохраняется как
    ЧЕРНОВИК_<имя> со штампом первой строкой (К1);
  * утверждения о фактах объекта — только при данных в базе («не
    осуществляется», «отсутствуют» — из перечня источников, воды, отходов);
    пометки «[требуется: …]» — только в черновике (draft=True), в
    чистовике на их месте прочерк, перечень — gaps(). Каждая пометка
    заводится через _Collect.need и сопоставлена своей строке gaps()
    (model['marks']; ревью W4, замечание 1: у п. 2, 4, 9, 10, 13–15 и
    абзаца ПНГ/парниковых газов прочерк чистовика шёл без пробела);
  * ввод эколога — extra['nvos_application']: date, object, representative,
    activity, commissioning_date, object_type, products, capacity,
    subsoil_license (п. 2), ndt (п. 4), auto_control (п. 6), ghg (п. 6 —
    доля ПНГ и парниковые газы), expertise (п. 9 без заключения в РНС),
    permits (п. 10 для I, II, IV категории), auto_measuring (п. 13),
    water_treatment (п. 14), waste_facilities (п. 8 и 15) — текст как есть;
  * продолжительность строительства по сроку действия РНС (ПОС не разобран)
    печатается с источником и всегда с пробелом «сверьте с ПОС» (ревью W4,
    замечание 3: у объекта А по РНС — 8 мес., по ПОС — 9 мес.).

Сквозная проверка ТХС (19.09.2026): у стройплощадок объект ещё не на учёте,
постановка — первая позиция договора, а документа в программе не было.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from ecodoc.core import site_profile as SP
from ecodoc.core.models import Medium, ReportContext

FORM_NPA = "приказ Минприроды России от 20.11.2025 № 633"
FORM_NPA_BY = "приказом Минприроды России от 20.11.2025 № 633"
CRITERIA_OLD = "ПП РФ от 31.12.2020 № 2398"
CRITERIA_NEW = "ПП РФ от 29.05.2026 № 636"
CRITERIA_SWITCH = date(2026, 9, 1)
# реквизиты — из текста формы № 633 (Формы\Разработка\НВОС постановка на учет)
POLOZHENIE_1096 = ("Положения о федеральном государственном экологическом контроле "
                   "(надзоре), утв. ПП РФ от 30.06.2021 № 1096")
GHG_NPA = "приказ Минприроды России от 27.05.2022 № 371"
# стройка дольше 6 месяцев — III категория, раздел III, п. 6, подп. 3):
#  * ПП № 2398 — по официальному опубликованию: «6. Осуществление на объекте,
#    оказывающем негативное воздействие на окружающую среду: … 3) хозяйственной
#    и (или) иной деятельности по строительству объектов капитального
#    строительства продолжительностью более 6 месяцев» (раздел «III. Критерии
#    отнесения … к объектам III категории», с. 12–13 скана;
#    http://publication.pravo.gov.ru/document/0001202101040010, опубликовано
#    04.01.2021; сверено 27.11.2026 по скану официальной публикации — текст
#    действующей редакции КонсультантПлюс / Гарант отдельно не открывался);
#  * ПП № 636 — по выписке из реестра объектов НВОС от 04.09.2026 (criterion
#    «III. 6. 3)», criterion_text) и эталону nvos_application.json.
CONSTRUCTION_POINTER = {CRITERIA_OLD: "III. 6. 3)", CRITERIA_NEW: "III. 6. 3)"}
CONSTRUCTION_TEXT = ("хозяйственная и (или) иная деятельность по строительству объектов "
                     "капитального строительства продолжительностью более 6 месяцев")
REQ = "[требуется: {}]"
# Место ввода сведений, у которых своего поля в окне нет, — данные площадки в
# «Расширенно: все поля в формате JSON» вкладки ОБЪЕКТ (те же слова, что у
# программы ПЭК и инвентаризации выбросов). В строках для пользователя
# (gaps(), пометки черновика) — эти слова, а не ключ базы «(extra.…)» (ревью
# ЗП-7 H-R6)
JSON_PLACE = "вкладка ОБЪЕКТ → «Расширенно: все поля в формате JSON»"
NVOS_DATA = f"данные заявки НВОС ({JSON_PLACE})"
SITE_DATA = f"данные площадки ({JSON_PLACE})"
WATER_DATA = f"сведения о воде в данных площадки ({JSON_PLACE})"
DISCHARGE_TABLE = "таблица «Водоотведение» вкладки ОБЪЕКТ → Сбросы"
FEDERAL = "федеральный"
REGIONAL = "региональный"
_LEVEL_TEXT = {FEDERAL: "федеральный государственный экологический контроль (надзор)",
               REGIONAL: "региональный государственный экологический контроль (надзор)"}
_REGIONAL_BODY = {
    "78": ("Комитет по природопользованию, охране окружающей среды и обеспечению "
           "экологической безопасности Санкт-Петербурга"),
    "47": "Комитет государственного экологического надзора Ленинградской области",
    "77": "Департамент природопользования и охраны окружающей среды города Москвы",
    "50": "Министерство экологии и природопользования Московской области",
}
_GEN_PATRONYMIC = re.compile(r"(?:ича|овны|евны|ёвны|ичны)$", re.I)
# установки генерации электро-/теплоэнергии среди ИЗАВ (п. 1 «мощность генерации»)
_GENERATION_RX = re.compile(r"котел|котёл|котл(?!ован)|котельн|\bдэс\b|\bдгу\b|генератор|\bтэц\b|"
                            r"газопоршнев|газотурбин|электростанц", re.I)


# ── общие мелочи ─────────────────────────────────────────────────────────

def _extra(ctx: ReportContext) -> dict:
    return ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}


def _cfg(ctx: ReportContext) -> dict:
    c = _extra(ctx).get("nvos_application")
    return c if isinstance(c, dict) else {}


def _s(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _parse_day(value) -> date | None:
    """«04.09.2026» / «2026-09-04» → date; иначе None."""
    s = _s(value)
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def _n(value) -> str:
    """Число графы заявки — с запятой (core/docx_base.num, Ф1); пусто — «»."""
    from ecodoc.core import docx_base
    return docx_base.num(value, empty="", zero="")


def _raw(value) -> str:
    """Сырой параметр источника (высота, диаметр, координата) — как записан,
    с запятой (docx_base.num raw=True); пусто — «»."""
    from ecodoc.core import docx_base
    if value in (None, "") or (isinstance(value, str) and not value.strip()):
        return ""
    return docx_base.num(value, raw=True, empty="")


def _zero(value) -> bool:
    from ecodoc.core import docx_base
    d = docx_base.to_decimal(value)
    return d is not None and d == 0


class _Collect:
    """Пометки «[требуется: …]» для документа (в чистовике снимаются
    docx_base.strip_marks) и те же пробелы для gaps().

    marks — пометка документа → её пробел: каждая пометка, которую печатает
    заявка, заводится только через need() и сопоставлена строке gaps()
    (ревью W4, замечание 1: сырой REQ.format у п. 2, 4, 9, 10, 13–15 и
    абзаца ПНГ давал «—» в чистовике без пробела — пункт формы № 633 не
    заполнен, а откуда его взять, не сказано). Пустой gap — «пробел уже
    заведён другой строкой»: нужен явный текст той строки, иначе пометка
    остаётся без пары (marks[…] == "")."""

    def __init__(self):
        self.gaps: list[str] = []
        self.marks: dict[str, str] = {}

    def gap(self, text: str) -> None:
        text = _s(text)
        if text and text not in self.gaps:
            self.gaps.append(text)

    def need(self, mark: str, gap: str | None = None) -> str:
        text = _s(gap if gap is not None else mark)
        self.gap(text)
        req = REQ.format(mark)
        if text or req not in self.marks:
            self.marks[req] = text
        return req


# ── дата подачи и редакция критериев ─────────────────────────────────────

def _today() -> date:
    """«Сегодня» программы — одно на все генераторы (refdata.today: дата
    выпуска документа, тесты закрепляют её подменой); прямой date.today()
    обходил закрепление (ревью ЗП-8 SEAM-1)."""
    from ecodoc.core import refdata
    return refdata.today()


def criteria_npa(day: date | None = None) -> str:
    d = day or _today()
    return CRITERIA_NEW if d >= CRITERIA_SWITCH else CRITERIA_OLD


def submit_date(ctx: ReportContext) -> date:
    """Дата подачи заявки — по ней выбирается редакция критериев (З4):
    extra['nvos_application']['date'] (ввод), иначе сегодня (дата выпуска
    проекта заявки, refdata.today). Раньше бралась дата РНС — у объекта с РНС
    2025 г. и заявкой в сентябре 2026 печатался ПП № 2398, утративший силу."""
    return _parse_day(_cfg(ctx).get("date")) or _today()


def pointer_words(pointer: str) -> str:
    """Пункт критериев из выписки словами: «III. 6. 3)» → «подпункт 3 пункта 6
    раздела III»; «III. 6.» → «пункт 6 раздела III»; не разобрано — «»."""
    s = _s(pointer).replace("І", "I").replace("Х", "X")
    m = re.match(r"^([IVX]+)\s*\.\s*(\d+)\s*\.?\s*(?:(\d+)\s*\)?)?\s*\.?$", s)
    if not m:
        return ""
    sec, item, sub = m.group(1), m.group(2), m.group(3)
    if sub:
        return f"подпункт {sub} пункта {item} раздела {sec}"
    return f"пункт {item} раздела {sec}"


# ── объект заявки (ЗА-41) ────────────────────────────────────────────────

def _code_ok(o) -> bool:
    from ecodoc.core import nvos
    return bool(o) and nvos.is_valid(nvos.normalize(getattr(o, "code", "")))


def _label(o) -> str:
    """Метка объекта: код НВОС → наименование → имя ОКС → адрес."""
    if o is None:
        return "—"
    for v in ([o.code] if _code_ok(o) else []) + [o.name, getattr(o, "oks_name", ""), o.address]:
        v = _s(v)
        if v:
            return v if len(v) <= 80 else v[:80].rstrip() + "…"
    return "объект без кода и имени"


def _obj(ctx: ReportContext):
    """Первый объект с кодом, иначе первый — объект, для которого считается
    категория площадки (category(ctx); на это правило опирается
    core/applicability._registered_categories). Объект ЗАЯВКИ — другой:
    application_object(ctx)."""
    objs = list(ctx.objects or [])
    coded = [o for o in objs if (o.code or "").strip()]
    return (coded or objs or [None])[0]


def _pick_object(objs: list, pick):
    s = _s(pick)
    if not s:
        return None
    if s.isdigit() and 1 <= int(s) <= len(objs):
        return objs[int(s) - 1]
    from ecodoc.core import nvos
    low = s.lower()
    for o in objs:
        if nvos.normalize(o.code) and nvos.normalize(o.code) == nvos.normalize(s):
            return o
    for o in objs:
        if low in (_s(o.name).lower(), _s(getattr(o, "oks_name", "")).lower()):
            return o
    return None


def application_object(ctx: ReportContext):
    """Объект, по которому строится заявка (ЗА-41): выбранный в
    extra['nvos_application']['object'] (код, наименование или номер с 1) →
    самостоятельный объект без кода при наличии зарегистрированных →
    объект профиля площадки. Запись с адресом офиса или реквизитами РНС
    того же объекта сама по себе не означает необходимость новой заявки.
    """
    objs = list(ctx.objects or [])
    if not objs:
        return None
    chosen = _pick_object(objs, _cfg(ctx).get("object"))
    if chosen is not None:
        return chosen
    primary = SP.document_site(ctx)[0]
    if SP.coded_objects(ctx):
        for obj in SP.document_objects(ctx):
            if not _code_ok(obj):
                return obj
    return primary if primary is not None else objs[0]


def _site_address(ctx: ReportContext, o, cadastral: bool = True) -> str:
    """Реквизиты участка всегда относятся к самому объекту заявки."""
    primary, address, _ = SP.document_site(ctx)
    if o is not primary and o is not None:
        # Из другой карточки нельзя заимствовать адрес, даже если у неё
        # есть код НВОС. Ручной адрес площадки допустим при отсутствии своего.
        address = _s(o.address) or SP.manual_address(ctx)
    cad = _s(getattr(o, "cadastral", ""))
    if address and cadastral and cad and cad not in address:
        return f"{address}, кадастровый номер {cad}"
    return address


def _is_construction(ctx: ReportContext, o) -> bool:
    """Стройплощадка — только по явным признакам: разрешение на строительство,
    статус «подлежит постановке на учёт» или явная стадия площадки. Слово
    «площадка» в имени («Производственная площадка № 2») и имя площадки
    программы стройкой не считаются (ревью Opus К2).

    Статус «подлежит постановке на учёт» ставит только `_merge_unregistered_object`
    (по РНС / проектной документации), поэтому его достаточно и без слова
    «строител» в имени: у стройки Б (пачка 5) объект заведён из ООС стройки
    как «общеобразовательная школа», РНС отвергнут как шифр, и заявка выходила
    без категории. Правило то же, что у sanitize_sources.construction_object:
    объект с кодом НВОС и РНС/статусом стройкой считается только когда ничто не
    говорит о действующем предприятии (реконструкция цеха завода — вопрос
    пользователю, не III категория автоматом). Второй объект без кода с РНС /
    статусом рядом с учтённой стройкой — тоже стройка (ЗА-41: санитар узнаёт
    одну стройплощадку — первую)."""
    extra = _extra(ctx)
    raw_stage = str(extra.get("site_stage") or "").strip().lower()
    if raw_stage == "строительство":
        return True
    if not o:
        return False
    pending = "подлежит постановке" in str(getattr(o, "status", "") or "").lower()
    permit = bool(getattr(o, "permit_number", "") or "")
    try:
        from ecodoc.core import sanitize_sources as ss
        if raw_stage and ss.norm_stage(raw_stage) == ss.STAGE_OPER:
            return False                    # решение пользователя: эксплуатация
        if any(x is o for x in (ctx.objects or [])):
            if ss.construction_object(ctx) is o:
                return True
            return (pending or permit) and not _code_ok(o)
    except Exception:                       # санитар необязателен для документа
        pass
    return pending or permit


# ── выписка, РНС, экспертиза — своего объекта ────────────────────────────

def _extract_for(ctx: ReportContext, o) -> dict:
    """Выписка из реестра по объекту: extra.nvos_extracts[код] → сводка
    extra.nvos_extract с этим кодом; объект без кода (код стёрт вручную) —
    по номеру ЕРУЛ из полей объекта. {} — выписки этого объекта нет."""
    if o is None:
        return {}
    from ecodoc.core import nvos
    extra = _extra(ctx)
    by_code = extra.get("nvos_extracts") if isinstance(extra.get("nvos_extracts"), dict) else {}
    lead = extra.get("nvos_extract") if isinstance(extra.get("nvos_extract"), dict) else {}
    code = nvos.normalize(o.code)
    if _code_ok(o):
        for k, rec in by_code.items():
            if isinstance(rec, dict) and nvos.normalize(k) == code:
                return rec
        if lead and code in [nvos.normalize(c) for c in (lead.get("codes") or [])]:
            return lead
        return {}
    erul = _s(getattr(o, "erul", ""))
    if erul:
        for rec in [r for r in by_code.values() if isinstance(r, dict)] + ([lead] if lead else []):
            if _s(rec.get("erul")) == erul:
                return rec
    return {}


def _other_extract_issuers(ctx: ReportContext, o) -> list[str]:
    """«код — орган» по выпискам ДРУГИХ объектов базы (подсказка к пробелу
    уровня надзора объекта без кода; не решение)."""
    out = []
    for x in ctx.objects or []:
        if x is o:
            continue
        rec = _extract_for(ctx, x)
        body = _s(getattr(x, "issued_by", "") or rec.get("authority"))
        if body:
            out.append(f"{_label(x)} — {body}")
    return out


def _permit_for(ctx: ReportContext, o) -> dict:
    """Запись РНС объекта (extra.permits / extra.permit_extract с тем же
    номером, что у объекта). {} — РНС у объекта нет или записи нет."""
    num = _s(getattr(o, "permit_number", "") if o else "").replace(" ", "")
    if not num:
        return {}
    extra = _extra(ctx)
    recs = [r for r in (extra.get("permits") or []) if isinstance(r, dict)]
    if isinstance(extra.get("permit_extract"), dict):
        recs.append(extra["permit_extract"])
    for r in recs:
        if _s(r.get("permit_number")).replace(" ", "") == num:
            return r
    return {}


def _single(ctx: ReportContext) -> bool:
    return len(ctx.objects or []) <= 1


def _expertise_for(ctx: ReportContext, o) -> dict:
    """Заключение экспертизы ПД (extra.expertise — разд. 6.1 РНС): у
    единственного объекта — как есть; при нескольких объектах — только если
    заключение из файла РНС этого объекта. {} — нет или не привязано."""
    exp = _extra(ctx).get("expertise")
    if not isinstance(exp, dict) or not _s(exp.get("number")):
        return {}
    if _single(ctx):
        return exp
    p = _permit_for(ctx, o)
    if p and _s(exp.get("src")) and _s(exp.get("src")) == _s(p.get("src")):
        return exp
    return {}


# ── категория ────────────────────────────────────────────────────────────

def _pointer_for(ctx: ReportContext, o) -> tuple[str, str]:
    """(пункт критериев «III. 6. 3)», дата выписки) — из полей объекта
    (приём выписки) или выписки по объекту."""
    if o is None:
        return "", ""
    ex = _extract_for(ctx, o)
    ptr = _s(getattr(o, "criteria", "") or ex.get("criterion"))
    day = _s(ex.get("date") or getattr(o, "registry_date", ""))
    return ptr, day


def _category_for(ctx: ReportContext, o, day: date | None = None) -> tuple[str, str, list[str]]:
    """(категория, обоснование, пробелы) объекта по критериям редакции на
    дату подачи."""
    from ecodoc.calendar.engine import norm_category
    day = day or submit_date(ctx)
    npa = criteria_npa(day)
    notes: list[str] = []
    cat = norm_category(getattr(o, "category", "") if o else "")
    ptr, ex_day = _pointer_for(ctx, o)
    words = pointer_words(ptr)
    if ptr and not words:
        notes.append(f"п. 3: пункт критериев «{ptr}» из выписки не разобран — впишите "
                     "абзац/подпункт/пункт вручную")
    if ptr and words:
        ex_npa = criteria_npa(_parse_day(ex_day)) if _parse_day(ex_day) else npa
        if ex_npa != npa:
            notes.append(f"п. 3: пункт критериев «{ptr}» взят из выписки от {ex_day} "
                         f"(критерии {ex_npa}), заявка подаётся по {npa} — сверьте "
                         "нумерацию пункта")
    construction = _is_construction(ctx, o)
    if cat:
        if words:
            why = f"{words} критериев ({npa})"
            if construction and CONSTRUCTION_POINTER.get(npa) == ptr:
                why += f": {CONSTRUCTION_TEXT}"
            return cat, why, notes
        return cat, f"категория по данным объекта ({npa})", notes + (
            [] if ptr else [f"п. 3: абзац, подпункт, пункт критериев ({npa}) — по выписке из "
                            "реестра / виду деятельности объекта (в базе нет)"])
    if construction:
        p = CONSTRUCTION_POINTER.get(npa, "")
        w = pointer_words(p)
        if w:
            return "III", f"{w} критериев ({npa}): {CONSTRUCTION_TEXT}", notes
        notes.append(f"п. 3: подпункт и пункт критериев {npa} для строительства дольше "
                     "6 месяцев в первоисточниках программы не сверен — впишите по тексту "
                     "критериев")
        return "III", f"{CONSTRUCTION_TEXT} ({npa})", notes
    return "", REQ.format("категория объекта по критериям " + npa), notes


def category(ctx: ReportContext) -> tuple[str, str]:
    """(категория, обоснование) объекта площадки (_obj: первый с кодом — его
    категорию берёт core/applicability, когда своей нет ни у одного объекта).
    Стройплощадка > 6 мес — III; редакция критериев — по дате подачи."""
    cat, why, _ = _category_for(ctx, _obj(ctx))
    return cat, why


def _start_date(o):
    """Дата РНС объекта (совместимость: раньше по ней выбиралась редакция
    критериев; теперь — по дате подачи, submit_date)."""
    return _parse_day(getattr(o, "permit_date", "") if o else "")


def _object_type(o) -> str:
    """Тип объекта по букве кода НВОС (П — площадной, Л — линейный, Т —
    точечный); без кода — «» (не угадывается)."""
    try:
        from ecodoc.core import nvos
        return nvos.object_type(getattr(o, "code", "") if o else "")
    except Exception:
        return ""


# ── уровень надзора и орган ──────────────────────────────────────────────

def _issuer(ctx: ReportContext, o) -> str:
    """Орган, выдавший выписку по объекту (поле объекта или выписка)."""
    if o is None:
        return ""
    return _s(getattr(o, "issued_by", "") or _extract_for(ctx, o).get("authority"))


def _level_of_body(body: str) -> str:
    low = _s(body).lower()
    if not low:
        return ""
    if "росприроднадзор" in low or "надзору в сфере природопользования" in low:
        return FEDERAL
    if any(w in low for w in ("комитет", "министерств", "департамент")):
        return REGIONAL
    return ""


def _code_level(o) -> str:
    from ecodoc.core import nvos
    if not _code_ok(o):
        return ""
    parts = nvos.normalize(o.code).split("-")
    if len(parts) >= 2 and parts[1].startswith("01"):
        return FEDERAL
    if len(parts) >= 2 and parts[1].startswith("02"):
        return REGIONAL
    return ""


def _supervision(ctx: ReportContext, o) -> tuple[str, str, list[str]]:
    """(«федеральный» / «региональный» / «», основание, пробелы-конфликты) —
    только по данным ЭТОГО объекта: I категория → федеральный (п. 8
    Положения № 1096); вторая группа кода «01» / «02»; без кода — орган
    выдачи выписки. Противоречие выписки и кода — уровень по коду (умолчание
    пользователя, как у программы ПЭК — pek_program.derived_supervision),
    конфликт в пробелы."""
    from ecodoc.calendar.engine import norm_category
    if o is None:
        return "", "", []
    if norm_category(getattr(o, "category", "")) == "I":
        by_body = _level_of_body(_issuer(ctx, o))
        notes = ([f"п. 5: объект I категории — федеральный надзор, а выписку выдал орган субъекта "
                  f"РФ ({_issuer(ctx, o)}); принят федеральный, проверьте категорию; орган, куда "
                  "подаётся, — по уровню надзора"] if by_body and by_body != FEDERAL else [])
        return FEDERAL, "объект I категории", notes
    by_body = _level_of_body(_issuer(ctx, o))
    by_code = _code_level(o)
    notes = []
    if by_body and by_code and by_body != by_code:
        notes.append(f"п. 5: уровень надзора по коду объекта {o.code} — {by_code}, а по выписке "
                     f"({_issuer(ctx, o)}) — {by_body}; принят по коду объекта, проверьте; "
                     "орган, куда подаётся, — по уровню надзора")
    if by_code:
        return by_code, f"по коду объекта {o.code}", notes
    if by_body:
        return by_body, "по органу, выдавшему выписку из реестра", notes
    return "", "", notes


def _issuer_matches(ctx: ReportContext, o) -> bool:
    """Орган, выдавший выписку, — того же уровня, что принятый уровень надзора
    (или его уровень не распознан): тогда «куда подаётся» — он сам. При
    расхождении с кодом объекта (_supervision) орган — по уровню надзора."""
    issued = _issuer(ctx, o)
    if not issued:
        return False
    level, _, _ = _supervision(ctx, o)
    by_body = _level_of_body(issued)
    return not (level and by_body and by_body != level)


def supervision_level(ctx: ReportContext, o) -> str:
    """Уровень надзора текстом (I категория, выписка, код объекта); без
    данных — условная формулировка (в документе вместо неё — пробел)."""
    level, _, _ = _supervision(ctx, o)
    if level:
        return _LEVEL_TEXT[level]
    return (_LEVEL_TEXT[REGIONAL] + " — если объект не входит в перечень п. 8 "
            f"{POLOZHENIE_1096}; иначе федеральный")


def _subject(ctx: ReportContext, o) -> str:
    from ecodoc.core import nvos
    if o is not None:
        for v in (getattr(o, "region_code", ""), getattr(o, "code", "") if _code_ok(o) else "",
                  getattr(o, "oktmo", "")):
            s = nvos.subject_code(v)
            if s in _REGIONAL_BODY:
                return s
    low = _site_address(ctx, o).lower()
    if "санкт-петербург" in low:
        return "78"
    if "ленинградск" in low:
        return "47"
    if "московская обл" in low:
        return "50"
    if "москв" in low and "област" not in low:
        return "77"
    return ""


def _regional_body(ctx: ReportContext, o) -> str:
    return _REGIONAL_BODY.get(_subject(ctx, o), "")


def _federal_body(ctx: ReportContext, o) -> str:
    try:
        from ecodoc.reports.declaration_nvos.editions import rosprirodnadzor_for
        return rosprirodnadzor_for(nvos_code=o.code if _code_ok(o) else "",
                                   oktmo=(o.oktmo if o else ""),
                                   address=_site_address(ctx, o)) or ""
    except Exception:
        return ""


def _both_variants(ctx: ReportContext, o) -> str:
    fed = _federal_body(ctx, o) or "территориальный орган Росприроднадзора"
    reg = _regional_body(ctx, o) or "уполномоченный орган субъекта РФ"
    return (f"{fed} (федеральный надзор — объект в перечне п. 8 {POLOZHENIE_1096}) "
            f"или {reg} (региональный надзор)")


def authority(ctx: ReportContext, o) -> str:
    """Куда подаётся: орган, выдавший выписку по объекту; иначе по уровню
    надзора (федеральный — ТО Росприроднадзора по региону, региональный —
    орган субъекта РФ); уровень не определён — пометка с двумя вариантами
    (СР-ЗАЯВ З3: при отсутствии кода «Комитет» не утверждается). Орган
    выдачи выписки другого уровня, чем уровень по коду объекта, — не адресат:
    орган по уровню надзора (_issuer_matches), конфликт — в пробелах."""
    issued = _issuer(ctx, o)
    if issued and _issuer_matches(ctx, o):
        return issued
    level, _, _ = _supervision(ctx, o)
    if level == FEDERAL:
        return _federal_body(ctx, o) or REQ.format("территориальный орган Росприроднадзора")
    if level == REGIONAL:
        return _regional_body(ctx, o) or REQ.format("уполномоченный орган субъекта РФ "
                                                    "(региональный надзор)")
    return REQ.format("уровень надзора не определён — " + _both_variants(ctx, o))


# ── заявитель: страж реквизитов, подписант ───────────────────────────────

_VIEW_FIELDS = ("name", "short_name", "inn", "kpp", "ogrn", "okpo", "okved", "address",
                "director_name", "phone", "email")


def _org_problems(ctx: ReportContext) -> list[dict]:
    """Записи стража реквизитов; сбой стража — не «проблем нет» (ЗБ-55), а
    одна блокирующая запись check='error' (org_guard.checked_problems):
    заявка только ЧЕРНОВИК_, причина — в blockers / gaps()."""
    from ecodoc.core import org_guard
    return org_guard.checked_problems(ctx)


# Запись стража — напоминание, а не пробел («не сверено», не блокирует
# чистовик): одно правило для всех генераторов — org_guard.is_reminder; здесь
# только синоним для прежних вызовов (своей копии правила нет: при смене
# режима стража заявка, план НМУ и письмо ТУ не разойдутся — ревью ЗП-7 PROT7-9)
from ecodoc.core.org_guard import is_reminder  # noqa: E402,F401


def _org_view(ctx: ReportContext, problems: list[dict] | None = None) -> dict:
    """Реквизиты для печати: поле с БЛОКИРУЮЩЕЙ записью стража и заглушка —
    пусто (прочерк, причина в gaps()); blockers — причины ЧЕРНОВИК_ (К1).

    Правило прочерка — как у программы ПЭК, её же функцией
    (pek_program.blocked_fields по тем же org_guard.checked_problems; ПЛ-216,
    Х-87 п. 2): «чужое», расхождение с выпиской НВОС / карточкой реквизитов и
    «не сверено» в режиме org_guard.unverified_mode = draft (запись
    check='unverified' тогда блокирующая). Раньше заявка в этом режиме
    печатала само не сверенное значение, а программа и отчёт ПЭК, НДВ, 2-ТП —
    прочерк. hidden_kind / hidden_label / hidden_value — почему и что скрыто
    (для строки _hidden_gap: «<поле> — не сверено с выпиской / документом
    организации (в карточке …)», те же слова, что у инвентаризации выбросов
    и ПНООЛР)."""
    from ecodoc.development.pek_program import blocked_fields
    org = ctx.organization
    problems = _org_problems(ctx) if problems is None else problems
    view = {f: _s(getattr(org, f, "")) for f in _VIEW_FIELDS}
    blocked = blocked_fields(problems)
    hidden: dict[str, str] = {}
    kinds: dict[str, str] = {}
    labels: dict[str, str] = {}
    values: dict[str, str] = {}
    for p in problems:
        f, sev, check = p.get("field"), p.get("severity"), p.get("check")
        placeholder = sev == "пусто" and check == "placeholder"
        hide = sev == "чужое" or (p.get("blocking") and f in blocked) or placeholder
        if hide and f in view and view[f]:
            hidden[f] = str(p.get("reason") or "")
            kinds[f] = ("заглушка" if placeholder else "не сверено" if check == "unverified"
                        else str(sev or ""))
            labels[f] = str(p.get("label") or f)
            values[f] = view[f]
            view[f] = ""
    view["hidden"] = hidden
    view["hidden_kind"], view["hidden_label"], view["hidden_value"] = kinds, labels, values
    view["blockers"] = [_s(f"{p.get('label', '')} {p.get('value', '')}: {p.get('reason', '')}")
                        for p in problems if p.get("blocking")]
    view["problems"] = problems
    return view


_HIDDEN_WORDS = {"чужое": "чужое значение (документ другого лица)",
                 "расходится": "расходится с выпиской НВОС / карточкой реквизитов",
                 "не сверено": "не сверено с выпиской / документом организации",
                 "заглушка": "заглушка вместо значения"}


def _hidden_gap(view: dict) -> str:
    """Строка пробелов о реквизитах, которые заявка печатает прочерком
    (_org_view; ПЛ-216 — те же слова, что у инвентаризации выбросов,
    air_inventory.hidden_requisites_gap, и ПНООЛР): «реквизиты организации в
    документе не напечатаны (прочерк): ИНН — не сверено с выпиской /
    документом организации (в карточке 7813675404) — …». Пусто — всё
    печатается как в карточке. Сами записи стража (причина, документ) —
    строки «заявитель: …» в gaps()."""
    parts = []
    for field, kind in (view.get("hidden_kind") or {}).items():
        label = (view.get("hidden_label") or {}).get(field) or field
        value = (view.get("hidden_value") or {}).get(field, "")
        parts.append(f"{label} — {_HIDDEN_WORDS.get(kind, kind)}"
                     + (f" (в карточке {value})" if value and kind != "заглушка" else ""))
    if not parts:
        return ""
    return ("реквизиты организации в документе не напечатаны (прочерк): " + "; ".join(parts)
            + " — подтвердите значения документом организации (выписка НВОС с реквизитами "
              "заявителя, карточка реквизитов, выписка ЕГРЮЛ) либо исправьте карточку организации")


def _egrul(ctx: ReportContext) -> dict:
    """Выписка ЕГРЮЛ/ЕГРИП в базе (parsers/egrul.parse_extract) с нашим ИНН."""
    rec = _extra(ctx).get("egrul")
    if not isinstance(rec, dict):
        return {}
    inn, ex = _digits(ctx.organization.inn), _digits(rec.get("inn"))
    if inn and ex and inn != ex:
        return {}
    return rec


def _is_genitive(fio: str) -> bool:
    words = re.findall(r"[А-Яа-яЁё][А-Яа-яЁё\-]+", str(fio or ""))
    return len(words) >= 3 and bool(_GEN_PATRONYMIC.search(words[2]))


def _head_title(ctx: ReportContext) -> str:
    try:
        from ecodoc.core import org_guard
        return _s(org_guard.head_title_for(ctx))
    except Exception:
        return _s(getattr(ctx.organization, "head_title", ""))


def _signer(ctx: ReportContext, view: dict) -> dict:
    """Подписант: должность по данным (org_guard.head_title_for), ФИО полностью
    (как в карточке; родительный падеж договора → «Фамилия И.О.» в именительном,
    waste_passport.short_fio) и коротко «Фамилия И.О.»."""
    import copy
    org = ctx.organization
    raw = view.get("director_name", "")
    if not raw and getattr(org, "is_individual", False) and not ({"name", "short_name"} & set(view["hidden"])):
        o2 = copy.copy(org)
        o2.director_name = ""
        raw = _s(getattr(o2, "head_fio", ""))
    short = ""
    if raw:
        try:
            from ecodoc.development.waste_passport import short_fio
            short = short_fio(raw) or raw
        except Exception:
            short = raw
    genitive = bool(raw) and _is_genitive(raw)
    return {"raw": raw, "full": short if genitive else raw, "short": short,
            "genitive": genitive, "title": _head_title(ctx)}


def _representative(ctx: ReportContext) -> dict:
    """Представитель заявителя (extra['nvos_application']['representative']:
    {name, position, basis} или строка «ФИО, доверенность № … от …»)."""
    r = _cfg(ctx).get("representative")
    if isinstance(r, dict):
        out = {k: _s(r.get(k)) for k in ("name", "position", "basis")}
        return out if out["name"] else {}
    if _s(r):
        return {"name": _s(r), "position": "", "basis": ""}
    return {}


# ── период строительства ─────────────────────────────────────────────────

def _months_between(start: date, end: date) -> int:
    months = (end.year - start.year) * 12 + end.month - start.month
    if end.day < start.day:
        months -= 1
    return max(1, months)


def _period(ctx: ReportContext, o, ex: dict) -> dict:
    """Даты и срок строительства объекта заявки (З6) — только из базы:
    start — extra.construction.start → выписка (start_date); end — только
    extra.construction.end; months — extra.construction.months /
    extra.construction_months → срок действия РНС объекта. Данные площадки
    (extra.construction*) — у единственного объекта или у объекта-стройки
    санитара."""
    from ecodoc.core import docx_base
    extra = _extra(ctx)
    own_site = _single(ctx)
    try:
        from ecodoc.core import sanitize_sources as ss
        own_site = own_site or ss.construction_object(ctx) is o
    except Exception:
        pass
    con = extra.get("construction") if isinstance(extra.get("construction"), dict) and own_site else {}
    start, start_src = "", ""
    if _s(con.get("start")):
        start, start_src = _s(con.get("start")), "construction"
    elif _s(ex.get("start_date")):
        start, start_src = _s(ex.get("start_date")), "extract"
    end = _s(con.get("end"))
    months, months_src = None, ""
    for raw, src in ((con.get("months"), "pos"),
                     (extra.get("construction_months") if own_site else None, "construction_months")):
        d = docx_base.to_decimal(raw)
        if d is not None and d > 0:
            months, months_src = d, src
            break
    p_from = _parse_day(getattr(o, "permit_date", "") if o else "")
    p_to = _parse_day(getattr(o, "permit_valid_until", "") if o else "")
    permit_months = _months_between(p_from, p_to) if p_from and p_to and p_to > p_from else None
    if months is None and permit_months:
        months, months_src = permit_months, "permit"
    return {"start": start, "start_src": start_src, "end": end, "months": months,
            "months_src": months_src, "permit_months": permit_months}


# ── выбросы (п. 6) ───────────────────────────────────────────────────────

def _sources(ctx: ReportContext) -> list[dict]:
    """ИЗАВ отчётной стадии с параметрами (air_inventory.sources — та же
    выборка, что в инвентаризации; ss.report_sources внутри)."""
    try:
        from ecodoc.development.air_inventory import sources
        return list(sources(ctx))
    except Exception:
        try:
            from ecodoc.core import sanitize_sources as ss
            return [dict(s, pollutants=[p for p in (s.get("pollutants") or []) if isinstance(p, dict)])
                    for s in ss.report_sources(ctx) if isinstance(s, dict)]
        except Exception:
            return []


def _src_org(s: dict) -> bool | None:
    """Тип ИЗАВ — ОДНО правило для документов одной базы (ПЛ-144, Х-80 п. 2):
    air_inventory.source_org — True организованный, False неорганизованный,
    None тип НЕ ОПРЕДЕЛЁН. Запись air_inventory.sources() несёт готовый ответ
    в ключе org; иначе (запасной путь _sources) — то же правило по записи.
    Раньше заявка читала слово в kind («неорг» в kind — неорганизованный,
    иначе организованный): ИЗАВ «В1» с пустым kind считался организованным,
    число организованных расходилось с инвентаризацией и 2-ТП."""
    if "org" in s:
        return s["org"]
    try:
        from ecodoc.development.air_inventory import source_org
        return source_org(s)
    except Exception:
        kind = _s(s.get("kind")).lower()
        if "неорг" in kind:
            return False
        return True if kind.startswith("орг") else None


def _izav_label(s: dict) -> str:
    try:
        from ecodoc.development.air_inventory import izav_label
        return izav_label(s)
    except Exception:
        return "ИЗАВ " + (_s(s.get("number")) or "без номера")


def _raw_types(ctx: ReportContext) -> dict[str, str]:
    """Тип источника (точечный / линейный / площадной), записанный в базе явно
    (у air_inventory.sources он с умолчанием по виду — не данные)."""
    out = {}
    for s in _extra(ctx).get("emission_sources") or []:
        if isinstance(s, dict):
            t = _s(s.get("type") or s.get("izav_type"))
            if re.search(r"точечн|линейн|площадн", t, re.I):
                out[_s(s.get("number"))] = t.lower()
    return out


def _pollutant_name(code: str, name: str) -> str:
    if _s(name):
        return _s(name)
    try:
        from ecodoc.core.refdata import air_substance
        return _s(air_substance(code).get("name"))
    except Exception:
        return ""


_ROMAN_HAZARD = {"i": "1", "ii": "2", "iii": "3", "iv": "4"}


def _hazard_class(value) -> str:
    """Класс опасности вещества (справочник программы или ручные сведения
    объекта — air_inventory.substance_ref) → «1»…«4»; «-» — класс для
    вещества не установлен (ОБУВ; так его просит записывать gaps()
    инвентаризации: «если класс для вещества не установлен — запишите «-»»);
    «» — не задан; «?» — записан, но не распознан (ручной ввод «высокий» и
    т. п.: ни «есть I–II», ни «нет» по нему не утверждается). Ручной ввод
    бывает и римскими цифрами, и со словом «класс» («II», «2 класс»)."""
    s = _s(value)
    if not s:
        return ""
    if re.fullmatch(r"[-–—−]+", s):
        return "-"
    t = re.sub(r"(?i)класс[а-яё]*|опасност[а-яё]*|кл\.|-?й\b", " ", s)
    t = _s(t).strip(" .").lower()
    if re.fullmatch(r"[1-4]", t):
        return t
    return _ROMAN_HAZARD.get(t, "?")


def _mass_unit(ctx: ReportContext, construction: bool, srcs: list[dict] | None = None) -> str:
    """«т/период» — проектные массы стройки (раздел ООС даёт массу за срок
    строительства, СР-ЗАЯВ П1, план 1.13): стройка и все источники п. 6 —
    из проектной документации; иначе «т/год» (учёт, действующий объект)."""
    if not construction:
        return "т/год"
    try:
        from ecodoc.core import sanitize_sources as ss
        if srcs:
            return "т/период" if all(ss.is_project_mass(s.get("source")) for s in srcs) else "т/год"
        return "т/период" if "период" in ss.project_mass_unit(ctx) else "т/год"
    except Exception:
        return "т/период"


AIR_HEADER = ["Порядковый номер / номер источника по инвентаризации",
              "Наименование источника", "Тип источника", "Координаты, м",
              "Геометрические параметры", "Термодинамические характеристики ГВС",
              "Загрязняющие вещества (код, наименование): г/с; {unit}",
              "Доля сжигаемого ПНГ, %/год", "Масса парниковых газов (СО₂-экв.), т/год"]


def _air_rows(ctx: ReportContext, c: _Collect | None = None,
              construction: bool | None = None,
              srcs: list[dict] | None = None) -> tuple[list[list[str]], dict]:
    """Строки таблицы п. 6 — по графам формы № 633 на каждый источник; (строки,
    сводка {count, unorganized, organized, untyped, generation, unit}).

    Тип ИЗАВ — общее правило _src_org / air_inventory.source_org (ПЛ-144):
    источник, тип которого не определён (номер «В1», kind пуст или иное
    слово), ни в организованные, ни в неорганизованные не идёт (untyped) —
    как в инвентаризации и 2-ТП; в графе «Тип источника» черновика —
    пометка, в пробелах — одна сгруппированная строка теми же словами, что
    у инвентаризации; ГВС у такого источника спрашивается (вдруг труба)."""
    c = c or _Collect()
    o = application_object(ctx)
    construction = _is_construction(ctx, o) if construction is None else construction
    srcs = _sources(ctx) if srcs is None else srcs
    unit = _mass_unit(ctx, construction, srcs)
    types = _raw_types(ctx)
    rows: list[list[str]] = []
    info = {"count": 0, "unorganized": 0, "organized": 0, "untyped": 0, "generation": [], "unit": unit}
    miss_coord, miss_geom, miss_gvs, miss_name, miss_subs, miss_mass = [], [], [], [], [], []
    untyped: list[tuple[int, dict]] = []          # (строка таблицы, источник) — тип не определён
    for i, s in enumerate(srcs, 1):
        num = _s(s.get("number"))
        name = _s(s.get("name"))
        kind = _s(s.get("kind"))
        org = _src_org(s)
        unorg = org is False
        info["count"] += 1
        info["organized" if org else "unorganized" if unorg else "untyped"] += 1
        if _GENERATION_RX.search(name):
            info["generation"].append(f"{num} {name}".strip())
        typ = types.get(num, "")
        kind_txt = "; ".join(x for x in (kind, typ) if x) or (
            "организованный" if org else "неорганизованный" if unorg else "")
        if org is None:
            untyped.append((len(rows), s))
        if not name:
            miss_name.append(num or str(i))
        coords = []
        for k1, k2 in (("x1", "y1"), ("x2", "y2")):
            x, y = _raw(s.get(k1)), _raw(s.get(k2))
            if x and y and not (k1 == "x2" and _zero(s.get(k1)) and _zero(s.get(k2))):
                coords.append(f"X{k1[-1]} = {x}; Y{k1[-1]} = {y}")
        if not coords:
            miss_coord.append(num or name)
        geom = []
        if _raw(s.get("height")):
            geom.append(f"высота {_raw(s.get('height'))} м")
        if _raw(s.get("diameter")) and not _zero(s.get("diameter")):
            geom.append(f"диаметр устья {_raw(s.get('diameter'))} м")
        if _raw(s.get("length")) and not _zero(s.get("length")):
            geom.append(f"длина {_raw(s.get('length'))} м")
        width = s.get("area_width") if unorg else s.get("width")
        if _raw(width) and not _zero(width):
            geom.append(f"ширина {_raw(width)} м")
        if not geom:
            miss_geom.append(num or name)
        # ГВС — у организованных источников (у неорганизованных в формах № 871
        # графы пустые/нулевые: «—»); нулевые скорость и расход — не данные
        gvs = []
        if not unorg:
            if _raw(s.get("temperature")):
                gvs.append(f"t = {_raw(s.get('temperature'))} °C")
            if _raw(s.get("speed")) and not _zero(s.get("speed")):
                gvs.append(f"w = {_raw(s.get('speed'))} м/с")
            if _raw(s.get("volume")) and not _zero(s.get("volume")):
                gvs.append(f"V = {_raw(s.get('volume'))} м³/с")
            if not gvs:
                miss_gvs.append((num or name) + ("" if org else " (тип не определён)"))
        subs = []
        for p in s.get("pollutants") or []:
            if not isinstance(p, dict):
                continue
            code = _s(p.get("code"))
            pname = _pollutant_name(code, p.get("name"))
            g, t = _n(p.get("g_s")), _n(p.get("t_year"))
            if not g or not t:
                miss_mass.append(f"{num or i}: {code}".strip())
            subs.append(f"{code} {pname}".strip() + f" — {g or '—'} г/с; {t or '—'} {unit}")
        if not subs:
            miss_subs.append(num or str(i))
        rows.append([f"{i} / {num}" if num else str(i), name or "—", kind_txt,
                     "; ".join(coords) or "—", "; ".join(geom) or "—",
                     "; ".join(gvs) or ("—" if unorg else ""),
                     "\n".join(subs) or "—", "—", "—"])
    if untyped:
        # тип не определён — одна сгруппированная строка теми же словами, что у
        # инвентаризации (air_inventory.gaps) и 2-ТП; пометка в графе «Тип
        # источника» каждого такого ИЗАВ (в чистовике — прочерк)
        more = f"; … и ещё {len(untyped) - 6} ИЗАВ" if len(untyped) > 6 else ""
        type_gap = ("п. 6: тип источника выбросов не определён — в базе не сказано, организованный он "
                    "или неорганизованный, а номер не из диапазонов 0001–5999 (организованные) / "
                    "6001–9999 (неорганизованные): " + "; ".join(_izav_label(s) for _, s in untyped[:6])
                    + more + " — в числе организованных и неорганизованных источников не учтён; укажите "
                    "в данных источника его тип — «организованный» или «неорганизованный» "
                    "(инвентаризация по приказу № 871 / раздел ООС)")
        for idx, _src in untyped:
            base = rows[idx][2]
            rows[idx][2] = (base + " — " if base else "") + c.need(
                "тип источника — организованный или неорганизованный", type_gap)
    # пустая графа источника — пробел с указанием, откуда её взять (З1 п. 4)
    if miss_name:
        c.gap("п. 6: наименование источников " + ", ".join(miss_name[:8])
              + " — инвентаризация (приказ № 871) / перечень ИЗА раздела ООС")
    if miss_coord:
        c.gap("п. 6: координаты источников " + ", ".join(miss_coord[:8])
              + " — инвентаризация (п. 15 Порядка № 871) / карта-схема ИЗА раздела ООС")
    if miss_geom:
        c.gap("п. 6: геометрические параметры источников " + ", ".join(miss_geom[:8])
              + " (высота, размеры, устье) — инвентаризация / раздел ООС")
    gvs_gap = ("п. 6: параметры ГВС организованных источников " + ", ".join(miss_gvs[:8])
               + " (температура, скорость, расход) — инвентаризация") if miss_gvs else ""
    c.gap(gvs_gap)
    if miss_subs:
        c.gap("п. 6: загрязняющие вещества источников " + ", ".join(miss_subs[:8])
              + " не заведены (код, г/с, т) — инвентаризация / раздел ООС (таблица выбросов)")
    if miss_mass:
        c.gap(f"п. 6: максимальный разовый (г/с) или валовый ({unit}) выброс не указан: "
              + ", ".join(miss_mass[:8]) + (" …" if len(miss_mass) > 8 else "")
              + " — инвентаризация / раздел ООС (таблица выбросов по источникам)")
    for r in rows:
        if r[5] == "":
            r[5] = c.need("параметры ГВС", gvs_gap)
    if not rows:
        polls = [p for p in ctx.pollutants if p.medium == Medium.AIR]
        if polls:
            src_gap = ("п. 6: источники выбросов не заведены — в базе только сводка веществ; "
                       "загрузите инвентаризацию (приказ № 871) / раздел ООС")
            subs = [f"{p.code} {_pollutant_name(p.code, p.name)}".strip()
                    + f" — {_n(p.mass_norm) or '—'} {unit}" for p in polls]
            src_mark = c.need("источники выбросов", src_gap)
            rows.append([src_mark, src_mark, "—", "—", "—", "—", "\n".join(subs), "—", "—"])
        else:
            c.gap("п. 6: источники и выбросы загрязняющих веществ — инвентаризация (приказ № 871) / "
                  "раздел ООС проектной документации (в базе нет)")
    return rows, info


# ── отходы (п. 8) ────────────────────────────────────────────────────────

def _our_contracts(ctx: ReportContext) -> tuple[list[dict], list[dict]]:
    """(договоры заявителя, договоры другого лица) из extra.waste_contracts."""
    from ecodoc.core.sanitize_records import same_org_name
    org = ctx.organization
    ours, foreign = [], []
    for k in _extra(ctx).get("waste_contracts") or []:
        if not isinstance(k, dict):
            continue
        inn = _digits(k.get("customer_inn"))
        other = bool(k.get("foreign_customer")) or (inn and _digits(org.inn) and inn != _digits(org.inn))
        if not other and _s(k.get("customer")) and not inn and _s(org.name or org.short_name):
            other = not any(same_org_name(k.get("customer"), n) for n in (org.name, org.short_name) if n)
        (foreign if other else ours).append(k)
    return ours, foreign


def _contract_text(k: dict) -> str:
    who = _s(k.get("counterparty") or k.get("receiver"))
    ref = _s(k.get("contract")) or ("№ " + _s(k.get("number")) + (f" от {_s(k.get('date'))}" if _s(k.get("date")) else "")
                                    if _s(k.get("number")) else "")
    role = _s(k.get("role"))
    lic = _s(k.get("license"))
    tail = "; ".join(x for x in (role, f"лицензия {lic}" if lic else "") if x)
    return f"{ref} — {who}".strip(" —") + (f" ({tail})" if tail else "")


def _match_contract(receiver: str, ours: list[dict]) -> dict:
    from ecodoc.core.sanitize_records import same_org_name
    if not _s(receiver):
        return {}
    for k in ours:
        for who in (k.get("counterparty"), k.get("receiver")):
            if _s(who) and same_org_name(who, receiver):
                return k
    return {}


def _waste_stage(ctx: ReportContext, construction: bool) -> str:
    return "строительство" if construction else "эксплуатация"


def _waste_rows(ctx: ReportContext, c: _Collect | None = None,
                construction: bool | None = None) -> tuple[list[list[str]], dict]:
    """Отходы п. 8: нормативы ООС стадии (масса, обращение и получатель по
    сноскам ООС, договор заявителя с этим получателем), иначе перечень
    отходов базы. (строки, сводка {receivers_all, unit, rows_src})."""
    from ecodoc.core import docx_base
    c = c or _Collect()
    o = application_object(ctx)
    construction = _is_construction(ctx, o) if construction is None else construction
    stage = _waste_stage(ctx, construction)
    unit = "т/период" if construction else "т/год"
    ours, foreign = _our_contracts(ctx)
    oos = [x for x in (_extra(ctx).get("oos_wastes") or [])
           if isinstance(x, dict) and x.get("stage") == stage]
    rows: list[list[str]] = []
    info = {"receivers_all": bool(oos), "unit": unit, "rows_src": "oos" if oos else "wastes",
            "no_contract": {}}
    if oos:
        for x in oos:
            code = re.sub(r"\D", "", str(x.get("fkko") or ""))
            receiver = _s(x.get("receiver"))
            lic = _s(x.get("license"))
            handling = _s(x.get("handling"))
            treat = handling + (f" — {receiver}" if receiver else "") + (f", лицензия {lic}" if lic else "")
            k = _match_contract(receiver, ours)
            if not receiver:
                info["receivers_all"] = False
            elif not k:
                info["no_contract"].setdefault(receiver, []).append(docx_base.fkko_fmt(code) if code else _s(x.get("name")))
            rows.append([docx_base.fkko_fmt(code) if code else "—", _s(x.get("name")) or "—",
                         str(x.get("hazard_class") or "") or "—", _n(x.get("mass_t")) or "—",
                         treat or "—", _contract_text(k).split(" — ")[0] if k else "—"])
    else:
        for w in ctx.wastes:
            rows.append([docx_base.fkko_fmt(w.fkko_code) if w.fkko_code else "—", w.name or "—",
                         str(w.hazard_class or "") or "—", _n(w.generated) or "—",
                         _s(getattr(w, "handling", "")) or "—", "—"])
        info["receivers_all"] = False
    # пустые графы «Класс» / «Масса» — пробел с источником (З1 п. 4)
    no_cls = [r[0] if r[0] != "—" else r[1] for r in rows if r[2] == "—"]
    no_mass = [r[0] if r[0] != "—" else r[1] for r in rows if r[3] == "—"]
    if no_cls:
        c.gap("п. 8: класс опасности отходов " + ", ".join(no_cls[:6]) + (" …" if len(no_cls) > 6 else "")
              + " — ФККО / паспорт отхода / раздел ООС")
    if no_mass:
        c.gap(f"п. 8: масса отходов ({unit}) не указана: " + ", ".join(no_mass[:6])
              + (" …" if len(no_mass) > 6 else "") + " — раздел ООС (таблица отходов) / инвентаризация отходов")
    for receiver, codes in info["no_contract"].items():
        other = [k for k in foreign if _match_contract(receiver, [k])]
        why = (f"в базе договор этого получателя заключён другим лицом "
               f"({_s(other[0].get('customer')) or 'не заявитель'}: {_contract_text(other[0]).split(' — ')[0]})"
               if other else "договора заявителя с ним в базе нет")
        c.gap(f"п. 8: договор на передачу отходов {receiver} ({', '.join(codes[:4])}"
              + (" …" if len(codes) > 4 else "") + f") — {why}")
    return rows, info


def _accumulation_text(ctx: ReportContext, stage: str) -> str:
    """МВНО площадки (extra.accumulation_sites стадии): «№ 1 — контейнер 6 м³
    (для строительных отходов); …»."""
    parts = []
    for a in _extra(ctx).get("accumulation_sites") or []:
        if not isinstance(a, dict):
            continue
        if _s(a.get("stage")) and _s(a.get("stage")) != stage:
            continue
        kind = _s(a.get("kind")) or "место накопления"
        vol = _n(a.get("volume_m3") or a.get("capacity_m3"))
        what = _s(a.get("wastes_text"))
        parts.append(f"№ {_s(a.get('number')) or '—'} — {kind}" + (f" {vol} м³" if vol else "")
                     + (f" (для {what})" if what else ""))
    return "; ".join(parts)


def _pek_date(ctx: ReportContext) -> str:
    extra = _extra(ctx)
    pek = extra.get("pek") if isinstance(extra.get("pek"), dict) else {}
    return _s(extra.get("pek_program_date") or pek.get("program_date") or pek.get("approved_date"))


# ── п. 7: сбросы (форма № 633) ───────────────────────────────────────────
# extra.water.discharge — записи водоотведения той же базы, что у 2-ТП (водхоз)
# и тома НДС: объём volume — в ТЫС. м³/год (окно «Водоотведение, тыс. м³/год»,
# reports/tp2_water), приёмник receiver, водохозяйственный участок vhu, документ
# doc_type/doc_no/doc_date (Р — решение о предоставлении водного объекта в
# пользование), массы pollutants[].mass — в единицах 2-ТП (т или кг по прил. 5),
# поэтому в т/год без пересчёта не переносятся. Форма № 633 требует объём в
# куб. м/год (× 1000) и массы в т/год; чего в 2-ТП нет — ввод эколога в той же
# записи: number, coords, basin, water_body_info, auto_control,
# pollutants[].t_year. Приёмник-сеть (канализация, водоканал, коллектор) —
# не «водный объект»: такие записи идут в блок «при отсутствии выпусков…»
# (сбросы в централизованные системы водоотведения), а не в графы выпуска.

P7_HEADER = [
    "Порядковый номер источника сброса",
    "Местоположение (координаты) выпуска с описанием расположения (бассейн, водохозяйственный "
    "участок) (в государственной системе координат, ч. 2 ст. 7 Федерального закона № 431-ФЗ)",
    "Наименование водного объекта, используемого для сброса сточных вод",
    "Характеристики водного объекта (использование в черте населённых пунктов, цели и вид "
    "водопользования, реквизиты решения о предоставлении водного объекта в пользование, категория "
    "рыбохозяйственного значения)",
    "Масса сбросов загрязняющих веществ (с указанием наименований), тонн/год",
    "Объём сбрасываемых сточных вод, куб. м/год",
    "Наличие системы автоматического контроля сбросов загрязняющих веществ",
]
P7_WIDTHS = (1.4, 3.0, 2.2, 3.4, 3.0, 2.0, 2.0)
_SEWER_RX = re.compile(r"канализац|\bцсв\b|водоканал|\bсет[ьиеяю]\b|коллектор|\bгуп\b|\bмуп\b|"
                       r"водоотведени|абонент|договор(?!\w*\s+водопользован)|выгреб|септик|ассениз|"
                       r"вывоз\w* стоков|очистные сооружения (?:город|посел|предприят|организац|ооо|ао)", re.I)
# признаки водного объекта — по целым словам и сокращениям: «р.» — не часть
# «пр.» (проспект), «озерная»/«прудовая» (улицы) — не озеро и не пруд;
# «рельеф» — не водный объект (решает признак эколога)
_BODY_RX = re.compile(
    r"(?<![а-яёa-z])(?:р|оз|руч|вдхр)\.|"
    r"\b(?:рек(?:а|и|е|у|ой)|речк\w*|ручей|руч(?:ья|ью|ьем|ье)|озер(?:о|а|у|е|ом)|"
    r"пруд(?:а|у|е|ом|ы|ов)?|водохранилищ\w*|залив(?:а|е|у|ом)?|бухт(?:а|ы|е|у|ой)|лиман\w*|"
    r"мор(?:е|я|ю|ем)|канал(?:а|е|у|ом|ы)?|проток(?:а|и|е|у|ой)|стариц\w*|болот(?:о|а|у|е|ом)|"
    r"водоток\w*|водо[её]м\w*|водоносн\w*)\b|"
    r"\bводн\w*\s+объект|\bподземн\w*\s+(?:вод|горизонт)", re.I)
_DOC_KIND = {"Р": "решение о предоставлении водного объекта в пользование",
             "Д": "договор водопользования", "Л": "лицензия"}
# источник масс сбросов по категории объекта — текст формы № 633, п. 7
_P7_MASS_SOURCE = {"I": "комплексное экологическое разрешение",
                   "II": "декларация о воздействии на окружающую среду",
                   "III": "сведения инвентаризации сбросов загрязняющих веществ согласно программе "
                          "производственного экологического контроля",
                   "IV": "проектная документация"}


def _receiver_signs(receiver) -> tuple[bool, bool]:
    """(признаки сети водоотведения, признаки водного объекта) в наименовании
    приёмника записи водоотведения."""
    s = _s(receiver).lower().replace("ё", "е")
    if not s:
        return False, False
    return bool(_SEWER_RX.search(s)), "рельеф" not in s and bool(_BODY_RX.search(s))


def receiver_kind(receiver, to_water_bodies=None) -> str:
    """Вид приёмника записи водоотведения: 'body' — водный объект (графы
    выпуска п. 7), 'sewer' — централизованная система водоотведения / иные
    сооружения отведения и очистки, '' — не распознан. Признак
    extra.water.discharge_to_water_bodies решает приёмники без признаков и
    приёмники с признаками и сети, и водного объекта («ливневый коллектор с
    выпуском в р. …», «р. … (через коллектор)»): False — сеть, True — водный
    объект; без признака такие приёмники не распознаны (ревью ЗП-8 WW № 1)."""
    s = _s(receiver)
    sewer, body = _receiver_signs(s)
    if sewer != body:
        return "sewer" if sewer else "body"
    if to_water_bodies is False:
        return "sewer"
    if to_water_bodies is True and s:
        return "body"
    return ""


def _yes_no_text(value) -> str:
    """Ввод «есть / нет» (bool или строка) → «есть» / «нет»; иная непустая
    строка — как введена; не введено (None, «») — «»."""
    if isinstance(value, bool):
        return "есть" if value else "нет"
    s = _s(value)
    low = s.lower()
    if re.fullmatch(r"(?:да|есть|имеется|yes|true|1)\.?", low):
        return "есть"
    if re.fullmatch(r"(?:нет|не\s*имеется|отсутству\w*|no|false|0)\.?", low):
        return "нет"
    return s


def _thousand_m3(value) -> str:
    """Объём записи водоотведения (тыс. м³/год) → куб. м/год для формы № 633,
    с запятой; не число / пусто — «»."""
    from ecodoc.core import docx_base
    d = docx_base.to_decimal(value)
    if d is None:
        return ""
    return docx_base.num(d * 1000, empty="")


def _p7_mass_source(cat: str, constr: bool) -> str:
    if constr:
        return "проектная документация (строящийся объект)"
    return _P7_MASS_SOURCE.get(cat) or ("по категории объекта: I — комплексное экологическое разрешение, "
                                        "II — декларация о воздействии на окружающую среду, III — "
                                        "инвентаризация сбросов по программе ПЭК, IV — проектная "
                                        "документация (категория не определена — п. 3)")


def _p7_body_row(ctx: ReportContext, c: _Collect, x: dict, i: int, ordinal: int,
                 cat: str, constr: bool) -> list[str]:
    """Строка граф п. 7 формы № 633 по выпуску в водный объект; пустая графа —
    пометка черновика со своим пробелом (в чистовике — прочерк)."""
    number = _s(x.get("number")) or str(ordinal)
    rec = _s(x.get("receiver"))
    who = f"выпуск {number}" + (f" ({rec})" if rec else "")

    def where(*cols: str) -> str:
        # место ввода — графы таблицы «Водоотведение» окна, без ключа базы
        return (f"{DISCHARGE_TABLE}, строка выпуска, граф"
                + ("ы " if len(cols) > 1 else "а ") + ", ".join(f"«{g}»" for g in cols))
    # местоположение: координаты, бассейн, водохозяйственный участок
    have, miss = [], []
    for k, label, long, col in (("coords", "координаты", "координаты выпуска", "Координаты выпуска"),
                                ("basin", "бассейн", "бассейн", "Бассейн"),
                                ("vhu", "водохозяйственный участок", "водохозяйственный участок",
                                 "Водохозяйственный участок")):
        v = _s(x.get(k))
        if v:
            have.append(f"{label}: {v}")
        else:
            miss.append((col, label, long))
    place = "; ".join(have)
    if miss:
        mark = c.need(", ".join(lb for _, lb, _ in miss) + f" — {who}",
                      f"п. 7: {who}: " + ", ".join(lg for _, _, lg in miss)
                      + " — решение о предоставлении водного объекта в пользование / проект НДС ("
                      + where(*[col for col, _, _ in miss]) + ")")
        place = "; ".join(p for p in (place, mark) if p)
    # характеристики водного объекта
    info = _s(x.get("water_body_info"))
    if not info:
        parts = []
        doc_no = _s(x.get("doc_no"))
        if doc_no:
            kind = _DOC_KIND.get(_s(x.get("doc_type")).upper(), _s(x.get("doc_type")) or "документ")
            parts.append(f"{kind} № {doc_no}" + (f" от {_s(x.get('doc_date'))}" if _s(x.get("doc_date")) else ""))
        missing = ("использование в черте населённых пунктов, цели и вид водопользования, "
                   + ("" if doc_no else "реквизиты решения о предоставлении водного объекта в пользование, ")
                   + "категория рыбохозяйственного значения")
        parts.append(c.need(f"характеристики водного объекта — {who}",
                            f"п. 7: {who}: характеристики водного объекта — {missing} (решение о "
                            "предоставлении водного объекта в пользование / сведения о рыбохозяйственной "
                            f"категории; {where('Характеристики водного объекта')})"))
        info = "; ".join(parts)
    # массы сбросов, т/год — только записанные в т/год (t_year)
    pols = [p for p in (x.get("pollutants") or []) if isinstance(p, dict)]
    masses = [f"{_s(p.get('name')) or _s(p.get('code'))} — {_n(p.get('t_year'))}"
              for p in pols if _n(p.get("t_year")) and (_s(p.get("name")) or _s(p.get("code")))]
    if masses:
        mass = "; ".join(masses)
    else:
        hint = ""
        if any(_s(p.get("mass")) for p in pols):
            hint = ("; в записи есть массы 2-ТП (водхоз) в единицах прил. 5 (т или кг) — в т/год не "
                    "перенесены без пересчёта")
        fact = [p for p in (ctx.pollutants or []) if getattr(p, "medium", None) == Medium.WATER]
        if fact:
            names = ", ".join(n for n in dict.fromkeys(_s(getattr(p, "name", "")) or _s(getattr(p, "code", ""))
                                                       for p in fact) if n)
            hint += (f"; в базе есть фактические сбросы за отчётный год ({names[:120]}) — это не данные "
                     "формы, перенесите после сверки")
        mass = c.need(f"массы сбросов загрязняющих веществ, т/год — {who}",
                      f"п. 7: {who}: массы сбросов загрязняющих веществ, т/год, по веществам — "
                      f"{_p7_mass_source(cat, constr)} ({where('Массы ЗВ, т/год')}){hint}")
    vol = _thousand_m3(x.get("volume"))
    if not vol:
        raw = _s(x.get("volume"))
        vol = c.need(f"объём сточных вод, куб. м/год — {who}",
                     f"п. 7: {who}: объём сбрасываемых сточных вод, куб. м/год — "
                     + (f"значение «{raw}» не число; " if raw else "")
                     + f"2-ТП (водхоз) / водный баланс ({where('Объём, тыс. м³')})")
    auto = _s(x.get("auto_control")) or c.need(
        f"наличие системы автоматического контроля сбросов — {who}",
        f"п. 7: {who}: наличие системы автоматического контроля сбросов загрязняющих веществ — в базе нет; "
        f"при отсутствии — «отсутствует» ({where('Автоматический контроль сбросов')})")
    return [number, place, rec or "—", info, mass, vol, auto]


# ── модель документа (одна на generate и gaps) ───────────────────────────

def _model(ctx: ReportContext) -> dict:
    c = _Collect()
    extra = _extra(ctx)
    org = ctx.organization
    objs = list(ctx.objects or [])
    o = application_object(ctx)
    m: dict = {"obj": o, "gaps": c.gaps}
    view = _org_view(ctx)
    m["view"] = view
    ip = bool(getattr(org, "is_individual", False))

    # ЗА-41: несколько объектов — по кому заявка, по кому построена
    chosen = _cfg(ctx).get("object")
    if _s(chosen) and _pick_object(objs, chosen) is None:
        c.gap(f"объект заявки «{_s(chosen)}», выбранный в {NVOS_DATA}, в базе не найден — "
              f"документ построен по «{_label(o)}»")
    if len(objs) > 1 and o is not None:
        candidates = SP.document_objects(ctx)
        pending = [x for x in objs if not _code_ok(x)
                   and (x is o or any(x is cnd for cnd in candidates))]
        done = [x for x in objs if _code_ok(x)]
        msg = (f"в базе {len(objs)} объекта(ов): заявка нужна по: "
               + (", ".join(f"«{_label(x)}»" for x in pending) or "— (все на учёте)")
               + f"; документ построен по: «{_label(o)}»")
        if done:
            msg += ("; уже на учёте: " + ", ".join(_label(x) for x in done)
                    + " — по ним актуализация сведений, не заявка")
        if len([x for x in pending if x is not o]):
            msg += ("; по остальным объектам без кода — отдельные заявки (объект заявки выбирается "
                    f"в {NVOS_DATA})")
        msg += ("; выбросы, отходы, вода, МВНО и договоры в базе общие для площадки — проверьте, "
                f"что они относятся к «{_label(o)}»")
        c.gap(msg)
        if len(pending) + len(done) < len(objs):
            c.gap("В базе есть записи без кода, не выделенные в отдельные объекты. "
                  "Проверьте их и при необходимости выберите объект заявки вручную.")
    primary, _, issues = SP.document_site(ctx)
    if o is primary:
        for issue in issues:
            c.gap(issue)
    elif o is not None and not _s(o.address) and SP.manual_address(ctx):
        c.gap("У объекта заявки нет адреса. Проверьте подставленный ручной адрес площадки.")

    # ── заявитель ──
    # пробел поля заявителя — строка стража реквизитов (org_guard) по этому
    # полю; поля, о которых страж молчит (скрыто по другой причине), — своя
    # строка: пометка без пары не остаётся
    # «не сверено» в режиме по умолчанию (запись не блокирует чистовик —
    # is_reminder) — напоминание в notes(), не пробел: иначе окно выпускало
    # ЧЕРНОВИК_ из-за одного напоминания (умолчание пользователя: чистовик с
    # напоминанием «не сверено»); в режиме unverified = draft запись
    # блокирующая — строка в пробелах, как раньше
    field_gaps: dict[str, str] = {}
    reminder_gaps: dict[str, str] = {}
    notes: list[str] = []
    for p in view["problems"]:
        head = (f"{p.get('label', '')} {p.get('value', '')}".strip() if p.get("severity") != "пусто"
                else p.get("label", ""))
        line = f"заявитель: {head} — {p.get('severity')}: {p.get('reason')}"
        field = str(p.get("field") or "")
        if is_reminder(p):
            if line not in notes:
                notes.append(line)
            reminder_gaps.setdefault(field, line)
            continue
        c.gap(line)
        field_gaps.setdefault(field, line)
    m["notes"] = notes
    for field, line in reminder_gaps.items():
        # поле напечатано (не скрыто) — напоминание; если его всё же придётся
        # пометить пробелом (скрыто по другой причине), строка та же
        field_gaps.setdefault(field, line)
    # поля, напечатанные прочерком (в т. ч. «не сверено» в режиме draft), —
    # одной строкой теми же словами, что у инвентаризации выбросов и ПНООЛР
    c.gap(_hidden_gap(view))

    def fgap(field: str, label: str) -> str:
        return field_gaps.get(field) or (f"заявитель: {label} — не заполнено (карточка организации / "
                                         "выписка ЕГРЮЛ)")

    eg = _egrul(ctx)
    if view["name"] and view["short_name"] and view["short_name"] != view["name"]:
        names = f"{view['name']} / {view['short_name']}"
    elif view["name"] or view["short_name"]:
        names = view["name"] or view["short_name"]
    else:
        names = c.need("наименование заявителя", fgap("name", "наименование"))
    phone = view["phone"] or c.need("номер телефона", "заявитель: номер телефона — карточка организации")
    tax_date = _s(eg.get("tax_registration_date"))
    reg_date = _s(eg.get("registration_date"))
    # по пробелу на каждую дату (у каждой пометки — своя строка)
    tax_gap = "заявитель: дата постановки на учёт в налоговом органе — выписка ЕГРЮЛ/ЕГРИП (в базе нет)"
    reg_gap = ("заявитель: дата внесения записи ОГРН" + ("ИП" if ip else "")
               + " — выписка ЕГРЮЛ/ЕГРИП (в базе нет)")
    # ОКПО в первичных документах нет — пусто до выписки ЕГРЮЛ (решение пользователя, В-006 п. 7)
    okpo = view["okpo"] or c.need("код по ОКПО", "заявитель: код по ОКПО — выписка ЕГРЮЛ / уведомление "
                                                  "Росстата (в первичных документах его нет)")
    signer = _signer(ctx, view)
    if signer["genitive"]:
        c.gap(f"ФИО руководителя в карточке — в родительном падеже («{signer['raw']}»): в заявке "
              f"приведено к «{signer['short']}»; исправьте в карточке организации")
    title = signer["title"]
    title_gap = ("заявитель: должность руководителя — по ОПФ не определяется, в базе не записана "
                 "(выписка ЕГРЮЛ / карточка реквизитов)")
    if not title and not ip:
        c.gap(title_gap)
    fio_gap = fgap("director_name", "ФИО индивидуального предпринимателя" if ip else "руководитель (ФИО)")
    # одна и та же пометка в «В лице» и в подписи — один вопрос, один пробел
    fio_mark = "ФИО индивидуального предпринимателя" if ip else "ФИО руководителя"
    rep = _representative(ctx)
    rep_gap = ("представитель заявителя: реквизиты доверенности — впишите их к представителю "
               f"в {NVOS_DATA}")
    if ip:
        face = signer["full"] or c.need(fio_mark, fio_gap)
    else:
        face = ", ".join(x for x in (signer["full"] or c.need(fio_mark, fio_gap),
                                     (title[:1].lower() + title[1:]) if title
                                     else c.need("должность руководителя", title_gap)) if x)
    if rep:
        face = (f"{rep['name']}" + (f", {rep['position']}" if rep["position"] else "")
                + " — представитель на основании " + (rep["basis"] or c.need(
                    "доверенность (№, дата)", rep_gap)))
    ogrn_label = "ОГРНИП" if ip else "ОГРН"
    applicant = [
        ("Фамилия, имя, отчество индивидуального предпринимателя" if ip
         else "Наименование (полное и сокращённое)", names),
        ("Адрес регистрации по месту жительства" if ip
         else "Адрес в пределах места нахождения юридического лица",
         view["address"] or c.need("адрес", fgap("address", "юридический адрес"))),
        ("Номер телефона", phone),
        ("ИНН", view["inn"] or c.need("ИНН", fgap("inn", "ИНН"))),
        ("Дата постановки на учёт в налоговом органе",
         tax_date or c.need("дата постановки на налоговый учёт (выписка ЕГРЮЛ)", tax_gap)),
    ]
    if not ip:
        applicant.append(("КПП", view["kpp"] or c.need("КПП", fgap("kpp", "КПП"))))
    applicant += [
        (ogrn_label, view["ogrn"] or c.need(ogrn_label, fgap("ogrn", ogrn_label))),
        ("Дата внесения записи в " + ("ЕГРИП" if ip else "ЕГРЮЛ"),
         reg_date or c.need("дата внесения записи (выписка " + ("ЕГРИП" if ip else "ЕГРЮЛ") + ")", reg_gap)),
        ("Код по ОКПО", okpo),
        ("В лице (фамилия, имя, отчество, должность руководителя или представителя)", face),
    ]
    m["applicant"] = applicant
    m["signer"] = signer
    m["rep"] = rep
    m["ip"] = ip
    # подпись (в документе — после п. 15): все пометки — тоже через need()
    if rep:
        m["sign_who"] = ("Представитель " + ("индивидуального предпринимателя" if ip else "юридического лица")
                         + " на основании " + (rep["basis"] or c.need("доверенность (№, дата)", rep_gap)))
        m["sign_name"] = rep["name"]
    else:
        m["sign_who"] = (title or ("Индивидуальный предприниматель" if ip else
                                   "Руководитель юридического лица " + c.need("должность руководителя",
                                                                              title_gap)))
        m["sign_name"] = signer["short"] or c.need(fio_mark, fio_gap)

    obj_gap = ("объект не заведён: нужны наименование, адрес площадки, кадастровый номер "
               "(разрешение на строительство / выписка из реестра)")
    if o is None:
        c.gap(obj_gap)
        m["p1_missing"] = c.need("объект не заведён — наименование, адрес, кадастровый номер", obj_gap)
        if SP.manual_address(ctx):
            m["p1_missing"] += f" Адрес площадки по карточке: {SP.manual_address(ctx)}."
    ex = _extract_for(ctx, o)
    m["extract"] = ex
    constr = _is_construction(ctx, o)
    m["construction"] = constr
    srcs = _sources(ctx)

    # ── куда подаётся, уровень надзора ──
    level, _basis, level_notes = _supervision(ctx, o)
    for n in level_notes:
        c.gap(n)
    issued = _issuer(ctx, o)
    if issued and _issuer_matches(ctx, o):
        m["authority"] = issued
    elif level == FEDERAL:
        m["authority"] = _federal_body(ctx, o) or c.need(
            "территориальный орган Росприроднадзора",
            "куда подаётся: территориальный орган Росприроднадзора по региону объекта не определён "
            "(адрес / ОКТМО объекта)")
    elif level == REGIONAL:
        m["authority"] = _regional_body(ctx, o) or c.need(
            "уполномоченный орган субъекта РФ (региональный надзор)",
            "куда подаётся: орган субъекта РФ для региона объекта в программе не записан — укажите")
    level_gap = ""
    if not level:
        hint = _other_extract_issuers(ctx, o)
        if o is None:
            level_gap = ("п. 5 и «куда подаётся»: уровень надзора не определён — объект не заведён (код "
                         "НВОС, выписка из реестра, категория)")
        elif issued:
            level_gap = (f"п. 5: уровень надзора по органу, выдавшему выписку («{issued}»), не распознан, "
                         "кода НВОС и I категории нет — укажите федеральный или региональный")
        else:
            level_gap = ("п. 5 и «куда подаётся»: уровень надзора не определён — у объекта нет кода НВОС, "
                         "выписки из реестра и I категории; варианты: " + _both_variants(ctx, o)
                         + "; по умолчанию уровень берётся по коду объекта — программа его не "
                           "угадывает" + (f"; по другим объектам базы выписку выдал: {'; '.join(hint)}"
                                          if hint else ""))
        c.gap(level_gap)
    if not issued and not level:
        # «Куда подаётся» и п. 5 — один вопрос: одна пометка, один пробел
        m["authority"] = c.need("уровень надзора не определён — " + _both_variants(ctx, o), level_gap)
        m["level"] = m["authority"]
    else:
        m["level"] = _LEVEL_TEXT[level] if level else c.need(
            "уровень надзора — федеральный (объект в перечне п. 8 " + POLOZHENIE_1096 + ") или "
            "региональный", level_gap)

    # ── п. 1 ──
    p1 = []
    if o is not None:
        p1.append(("наименование объекта", o.name or c.need(
            "наименование объекта", "п. 1: наименование объекта — выписка из реестра / РНС "
                                    "(«Строительство объекта „<ОКС>“»)")))
        # кадастровый номер участка — отдельной частью п. 1 ниже; адрес площадки
        # (объект без своего адреса) — без номера: номер объекта площадки в нём
        # либо повтор, либо чужой (объект заявки — не объект площадки; Х-213 и
        # ревью волны ЗП-3, зона SP)
        addr = _site_address(ctx, o, cadastral=False)
        cad = _s(getattr(o, "cadastral", ""))
        okt = _s(o.oktmo)
        place = "; ".join([addr or c.need("адрес места нахождения объекта",
                                          "п. 1: адрес места нахождения объекта — РНС п. 3.3 / выписка")]
                          + [f"кадастровый номер земельного участка: {cad}" if cad else
                             "кадастровый номер земельного участка: " + c.need(
                                 "кадастровый номер", "п. 1: кадастровый номер участка — РНС п. 4.1 / выписка ЕГРН")]
                          + [f"код ОКТМО: {okt}" if okt else "код ОКТМО: " + c.need(
                              "ОКТМО", "п. 1: ОКТМО объекта — кнопка «Определить по адресу» во вкладке ОБЪЕКТ")])
        p1.append(("место нахождения объекта (адрес и (или) кадастровый номер земельного участка), "
                   "код ОКТМО", place))
        okved = _s(ex.get("okved")) or view["okved"]
        okved_name = ""
        if okved:
            if _s(ex.get("okved")) == okved:
                okved_name = _s(ex.get("okved_name"))
            if not okved_name and _s(eg.get("okved")) == okved:
                okved_name = _s(eg.get("okved_name"))
        okved_txt = (f"ОКВЭД {okved}" + (f" — {okved_name}" if okved_name else "")) if okved else \
            "ОКВЭД: " + c.need("код ОКВЭД", "п. 1: ОКВЭД — выписка ЕГРЮЛ / выписка из реестра НВОС"
                               + (" (для стройки с РНС «строительство» — обычно 41.20, подтвердите)"
                                  if constr else ""))
        oks = _s(getattr(o, "oks_name", "")) or _s(_permit_for(ctx, o).get("oks_name"))
        if constr:
            activity = ("строительство объекта капитального строительства"
                        + (f" «{oks}»" if oks else ""))
        else:
            activity = _s(_cfg(ctx).get("activity")) or c.need(
                "вид деятельности по критериям", "п. 1: вид хозяйственной деятельности на объекте по "
                                                 f"критериям — впишите в {NVOS_DATA}")
        p1.append(("вид хозяйственной и (или) иной деятельности на объекте (по критериям; ОКВЭД)",
                   f"{activity}; {okved_txt}"))
        per = _period(ctx, o, ex)
        m["period"] = per
        start_gap = ("п. 1: дата ввода объекта в эксплуатацию — у стройки дата начала работ: выписка из "
                     "реестра (дата начала эксплуатации) / договор подряда, календарный график ПОС "
                     f"(сведения о стройке — {SITE_DATA})")
        start_mark = "дата начала строительства (работ) на объекте"
        if constr:
            commiss = per["start"] or c.need(start_mark, start_gap)
        else:
            commiss = _s(ex.get("start_date")) or _s(_cfg(ctx).get("commissioning_date")) or c.need(
                "дата ввода объекта в эксплуатацию",
                "п. 1: дата ввода объекта в эксплуатацию — выписка из реестра / акт ввода "
                f"(или впишите в {NVOS_DATA})")
        p1.append(("дата ввода объекта в эксплуатацию", commiss))
        if constr:
            permit = ""
            if _s(o.permit_number):
                permit = (f"разрешение на строительство № {o.permit_number}"
                          + (f" от {o.permit_date}" if _s(o.permit_date) else "")
                          + (f", срок действия — до {o.permit_valid_until}" if _s(o.permit_valid_until) else ""))
            else:
                c.gap("п. 1: разрешение на строительство (№, дата, срок действия) — в базе нет")
            dates = ("начало — " + (per["start"] or c.need(start_mark, start_gap))
                     + "; планируемое завершение — " + (per["end"] or c.need(
                         "планируемая дата завершения строительства",
                         "п. 1: планируемая дата завершения строительства — календарный график ПОС / "
                         f"договор подряда (сведения о стройке — {SITE_DATA}); срок действия РНС "
                         "датой завершения не считается")))
            p1.append(("даты начала и планируемого завершения строительства",
                       (f"{permit[:1].upper() + permit[1:]}; " if permit else "") + dates))
            if per["months"] is not None and per["months"] <= 6:
                c.gap(f"п. 3: продолжительность строительства {_n(per['months'])} мес. — не более "
                      "6 месяцев: III категория по строительству (более 6 месяцев) под вопросом, "
                      "проверьте категорию по критериям")
        else:
            p1.append(("даты начала и планируемого завершения строительства", "—"))
        otype = _object_type(o) or _s(_cfg(ctx).get("object_type")) or c.need(
            "тип объекта (линейный / площадной)",
            "п. 1: тип объекта (линейный / площадной) — по коду объекта после постановки; "
            f"до неё впишите в {NVOS_DATA}")
        p1.append(("тип объекта (линейный, площадной)", otype))
        products = _s(_cfg(ctx).get("products"))
        if not products:
            if constr:
                products = ("выполнение работ по строительству объекта капитального строительства"
                            + (f" «{oks}»" if oks else "") + "; объём работ — " + c.need(
                                "объём работ по проекту (ТЭП) с кодами ОКЕИ, ОКПД2",
                                "п. 1: объём выполняемых работ (ТЭП проекта) с кодами ОКЕИ/ОКПД2 — "
                                f"впишите в {NVOS_DATA}"))
            else:
                products = c.need("наименование и объём продукции (работ, услуг) с кодами ОКЕИ, ОКПД2",
                                  "п. 1: наименование и объём продукции (работ, услуг) — "
                                  f"впишите в {NVOS_DATA}")
        p1.append(("наименование и объём производимой продукции (товара), выполняемых работ, "
                   "оказываемых услуг", products))
        if constr:
            if per["months"]:
                months = _n(per["months"])
                # источник срока — в скобках без служебных ключей (чистовик
                # идёт в орган; раньше печаталось «по данным базы
                # (extra.construction_months)»); срок, введённый на площадке
                # вручную, — без скобок
                src = {"pos": "по проекту организации строительства",
                       "permit": (f"по сроку действия разрешения на строительство: с {o.permit_date} "
                                  f"до {o.permit_valid_until}")}.get(per["months_src"], "")
                cap = f"продолжительность строительства — {months} мес." + (f" ({src})" if src else "")
                if per["months_src"] in ("pos", "construction_months") and per["permit_months"] and \
                        int(per["permit_months"]) != int(per["months"]):
                    c.gap(f"п. 1: продолжительность строительства {months} мес."
                          + (f" ({src})" if src else " (по данным площадки)") + " расходится со "
                          f"сроком действия РНС ({per['permit_months']} мес.) — проверьте")
                if per["months_src"] == "permit":
                    # S3 (ревью W4, замечание 3): срок действия РНС — вычисленная
                    # замена срока по ПОС (объект А: РНС 8 мес., ПОС — 9 мес.);
                    # печатается с источником, но без пробела не идёт
                    c.gap(f"п. 1: продолжительность строительства {months} мес. взята из срока действия "
                          f"разрешения на строительство (с {o.permit_date} до {o.permit_valid_until}), а не "
                          "из ПОС — сверьте с календарным графиком ПОС (срок по ПОС — в сведениях о "
                          f"стройке, {SITE_DATA})")
            else:
                cap = "продолжительность строительства — " + c.need(
                    "продолжительность строительства, мес.",
                    "п. 1: продолжительность строительства — ПОС (сведения о стройке, "
                    f"{SITE_DATA}) или срок действия РНС")
        else:
            cap = _s(_cfg(ctx).get("capacity")) or c.need(
                "проектная мощность в размерности критериев",
                f"п. 1: проектная мощность (производительность) — впишите в {NVOS_DATA}")
        p1.append(("проектная мощность (производительность, продолжительность строительства)", cap))
        wat = extra.get("water") if isinstance(extra.get("water"), dict) else None
        if wat is not None and "recycled" in wat:
            if wat.get("recycled"):
                note = _s(wat.get("wheel_wash_note")) if wat.get("wheel_wash") else ""
                recycled = "применяется" + (f" (мойка колёс — {note})" if note else
                                            " (мойка колёс)" if wat.get("wheel_wash") else "")
            else:
                recycled = "не применяется"
        else:
            recycled = c.need("оборотное водоснабжение: применяется / не применяется",
                              "п. 1: применение оборотного водоснабжения — водный раздел ООС / "
                              + WATER_DATA)
        p1.append(("применение оборотного водоснабжения", recycled))
        air_rows, air_info = _air_rows(ctx, c, constr, srcs)
        m["air_rows"], m["air_info"] = air_rows, air_info
        if air_info["generation"]:
            gen = c.need("мощность генерации, МВт / Гкал/ч — источники: " + ", ".join(air_info["generation"][:4]),
                         "п. 1: мощность генерации электро-/теплоэнергии — источники "
                         + ", ".join(air_info["generation"][:4]))
        elif air_info["count"]:
            gen = "не осуществляется (генерирующих установок в перечне источников выбросов нет)"
        else:
            gen = c.need("мощность генерации (котельная, ДЭС) или «не осуществляется»",
                         "п. 1: мощность генерации электро-/теплоэнергии — перечень источников выбросов "
                         "не заведён")
        p1.append(("мощность генерации электроэнергии и (или) тепловой энергии, МВт, Гкал/ч", gen))
    else:
        m["period"] = {}
        m["air_rows"], m["air_info"] = _air_rows(ctx, c, False, srcs)
    m["p1"] = p1

    # ── п. 2–5 ── (ревью W4, замечание 1: каждая пометка — с пробелом, где
    # сказано, откуда взять; ключи extra['nvos_application'] — ввод эколога)
    cfg = _cfg(ctx)
    lic = _s(cfg.get("subsoil_license"))
    m["p2"] = lic or c.need(
        "реквизиты лицензии на пользование недрами — если на объекте ведётся пользование недрами, "
        "иначе «не осуществляется»",
        "п. 2: лицензия на пользование недрами (№, дата, кем выдана) — только если на объекте ведётся "
        "пользование недрами (добыча полезных ископаемых, в т. ч. подземных вод); иначе впишите «не "
        f"осуществляется» — в базе нет (впишите в {NVOS_DATA})")
    npa_now = criteria_npa(submit_date(ctx))
    cat, why, cat_notes = _category_for(ctx, o)
    for n in cat_notes:
        c.gap(n)
    if not cat:
        why = c.need("категория объекта по критериям " + npa_now,
                     f"п. 3: категория объекта по критериям {npa_now} — выписка из реестра / сведения о "
                     "деятельности (РНС, ПОС)")
    m["cat"], m["why"] = cat, why
    ndt = _s(cfg.get("ndt"))
    if cat in ("III", "IV"):
        m["p4"] = "не применимо (объект не I категории)"
    elif ndt:
        m["p4"] = ndt
    elif cat == "II":
        m["p4"] = ("не применимо (объект не I категории; для II категории — только при наличии "
                   "комплексного экологического разрешения: " + c.need(
                       "КЭР — есть / нет",
                       "п. 4: объект II категории — есть ли комплексное экологическое разрешение (при КЭР "
                       "— применяемые технологии и их соответствие НДТ по ИТС) — в базе нет "
                       f"(впишите в {NVOS_DATA})") + ")")
    elif cat == "I":
        m["p4"] = c.need("сведения о технологиях и соответствии НДТ (для I категории)",
                         "п. 4: технологии объекта I категории (наименование, срок применения, "
                         "соответствие НДТ по информационно-техническим справочникам) — заявка на КЭР / "
                         f"технологический регламент (впишите в {NVOS_DATA})")
    else:
        m["p4"] = c.need("сведения о технологиях и соответствии НДТ (для I категории) или «не применимо»",
                         "п. 4: сведения о технологиях и НДТ зависят от категории объекта (I — "
                         "заполняются, II — при КЭР, III–IV — «не применимо»): категория не определена "
                         "(п. 3)")

    # ── п. 6: после таблицы ──
    # открытые вопросы о стадии площадки — те же слова, что у инвентаризации и
    # прочих документов воздуха (Х-92 п. 1; зона B14 ЗП-1)
    from ecodoc.core import sanitize_sources as _ss
    for g in _ss.stage_gaps(ctx):
        c.gap(g)
    info = m["air_info"]
    auto_gap = ("п. 6: наличие системы автоматического контроля выбросов — в базе нет "
                f"(впишите в {NVOS_DATA})" if info["count"] else
                "п. 6: наличие системы автоматического контроля выбросов — перечень источников выбросов "
                "не заведён (инвентаризация); при отсутствии АСК — «отсутствует» "
                f"(впишите в {NVOS_DATA})")
    # «все неорганизованные» — только когда тип определён у каждого ИЗАВ
    # (ПЛ-144: источник без типа к неорганизованным не относится)
    all_unorg = bool(info["count"]) and info["unorganized"] == info["count"]
    if all_unorg:
        m["auto_control"] = "отсутствует (все источники выбросов неорганизованные)"
    elif _s(cfg.get("auto_control")):
        m["auto_control"] = _s(cfg.get("auto_control"))
    else:
        m["auto_control"] = c.need("наличие системы автоматического контроля выбросов", auto_gap)
    # доля ПНГ и парниковые газы (графы 8–9 таблицы и абзац после неё): данных
    # о сжигании ПНГ и о парниковых газах в базе нет — не утверждается ни
    # «есть», ни «нет»; один пробел на графы и абзац
    m["ghg"] = _s(cfg.get("ghg")) or c.need(
        "при наличии таких выбросов — расчёт по приказу № 371",
        f"п. 6: доля сжигаемого попутного нефтяного газа и масса выбросов парниковых газов, являющихся "
        f"одновременно загрязняющими (озоноразрушающими) веществами (СО₂-экв., {GHG_NPA}), — при наличии "
        "таких выбросов; иначе впишите «не осуществляется» / «отсутствуют» "
        f"(в {NVOS_DATA}; графы 8–9 таблицы п. 6 — по тем же данным)")

    # ── п. 7 ── (форма № 633: графы по каждому выпуску в водный объект; записи
    # водоотведения в сеть — в блок «при отсутствии выпусков…»; объём записи —
    # тыс. м³/год → куб. м/год)
    wat = extra.get("water") if isinstance(extra.get("water"), dict) else None
    p7: list = []
    p7_rows: list[list[str]] = []
    bodies: list[tuple[int, dict]] = []
    sewers: list[tuple[int, dict]] = []
    unknown: list[tuple[int, dict]] = []
    flag = wat.get("discharge_to_water_bodies") if wat is not None else None
    for i, x in enumerate((wat or {}).get("discharge") or []):
        if not isinstance(x, dict):
            continue
        kind = receiver_kind(x.get("receiver"), flag if isinstance(flag, bool) else None)
        (bodies if kind == "body" else sewers if kind == "sewer" else unknown).append((i, x))
    for n, (i, x) in enumerate(bodies, 1):
        p7_rows.append(_p7_body_row(ctx, c, x, i, n, cat, constr))
    if bodies and flag is False:
        c.gap("п. 7: в данных водоотведения есть выпуск в водный объект ("
              + ", ".join(f"«{_s(x.get('receiver'))}»" for _, x in bodies[:3])
              + f"), а признак «сброс в водные объекты» — нет ({WATER_DATA}) — сверьте")
    for i, x in unknown:
        rec = _s(x.get("receiver"))
        vol = _thousand_m3(x.get("volume"))
        line = (f"Сброс сточных вод: {rec or 'приёмник не указан'}"
                + (f" — {vol} куб. м/год" if vol else "") + ".")
        both = all(_receiver_signs(rec))
        mark = c.need(f"вид приёмника «{rec or i + 1}»: водный объект или система водоотведения",
                      f"п. 7: приёмник сточных вод «{rec or '—'}» ({DISCHARGE_TABLE}, графа «Приёмник») "
                      + ("— в наименовании признаки и водного объекта, и системы водоотведения (выпуск через "
                         "коллектор / сеть) — уточните" if both else
                         "не распознан как водный объект или система водоотведения — уточните")
                      + ": для водного объекта — графы выпуска (координаты, бассейн, ВХУ, характеристики, "
                        "массы, автоматический контроль; признак = да), для сети — блок сбросов в "
                        "централизованную систему водоотведения (признак = нет; признак «сброс в "
                        f"водные объекты» — {WATER_DATA})")
        p7.append((line, line[:-1] + f" (вид приёмника — {mark})."))
    # сведения о сети, общие для ветвей ниже: введённый объём главнее записей
    # (расхождение — пробел), ливневая канализация и договор — если введены
    from ecodoc.core import docx_base as _db
    sewer_volume = _n(wat.get("sewer_volume")) if wat is not None else ""
    # объём записей-сетей: тыс. м³/год → куб. м/год (только если у всех есть)
    rec_vals = [_db.to_decimal(x.get("volume")) for _, x in sewers]
    rec_total = (_n(sum(rec_vals) * 1000) if rec_vals and all(v is not None for v in rec_vals) else "")
    rec_names = ", ".join(_s(x.get("receiver")) for _, x in sewers if _s(x.get("receiver")))
    if sewer_volume and rec_total and _db.to_decimal(sewer_volume) != _db.to_decimal(rec_total):
        c.gap(f"п. 7: объём в централизованную систему водоотведения: введено {sewer_volume} куб. м/год "
              f"({WATER_DATA}), по записям водоотведения — {rec_total} куб. м/год "
              f"({DISCHARGE_TABLE}, тыс. м³/год × 1000) — сверьте; напечатано введённое")
    storm_txt = _yes_no_text(wat.get("storm_sewer")) if wat is not None else ""
    contract = _s(wat.get("contract")) if wat is not None else ""
    csv_head = ("Сведения о сбросах в централизованные системы водоотведения, другие сооружения и "
                "системы отведения и очистки сточных вод")
    # признак «сброс в водные объекты = да», а все записи — сети: противоречие
    # вводу эколога — ни «выпусков нет», ни строки ЦСВ в чистовике (ревью № 1)
    contradiction = flag is True and bool(sewers) and not bodies
    csv_full = wat is not None and not bodies and not contradiction and (bool(sewers) or flag is False)
    if bodies and sewers:
        # выпуски в водные объекты и сброс в сеть: по форме блок ЦСВ — «при
        # отсутствии выпусков»; данные о сети не теряются — одной строкой, с
        # введёнными объёмом, ливневой канализацией и договором (ревью № 3)
        parts = []
        if sewer_volume:
            parts += [rec_names] if rec_names else []
            parts.append(f"объём сбрасываемых сточных вод через централизованную систему водоотведения — "
                         f"{sewer_volume} м³/год")
        else:
            parts.append("; ".join(f"{_s(x.get('receiver'))}" + (f" — {_thousand_m3(x.get('volume'))} куб. м/год"
                                                                  if _thousand_m3(x.get("volume")) else "")
                                   for _, x in sewers))
        if storm_txt:
            parts.append(f"наличие ливневой системы канализации на объекте — {storm_txt}")
        if contract:
            parts.append(f"реквизиты договора водоотведения — {contract}")
        p7.append(csv_head + ": " + "; ".join(p for p in parts if p) + ".")
    elif contradiction:
        listing = "; ".join(f"{_s(x.get('receiver')) or '—'}" + (f" — {_thousand_m3(x.get('volume'))} куб. м/год"
                                                                   if _thousand_m3(x.get("volume")) else "")
                            for _, x in sewers)
        mark = c.need("сверьте вид приёмника: признак «сброс в водные объекты» — да",
                      f"п. 7: признак «сброс в водные объекты» = да ({WATER_DATA}), а "
                      f"приёмники в данных водоотведения распознаны как системы водоотведения ({rec_names or '—'}) "
                      "— сверьте: выпуск в водный объект — укажите водный объект в приёмнике (графы выпуска п. 7: "
                      "координаты, бассейн, ВХУ, характеристики, массы, автоматический контроль); сброс только в "
                      "сеть — признак = нет")
        p7.append((mark, f"{csv_head}: {listing} — {mark}."))
    elif csv_full:
        if flag is False:
            p7.append("Выпусков и сбросов сточных вод в поверхностные и подземные водные объекты нет.")
        else:
            # в данных только сети: утверждение «выпусков нет» — после подтверждения
            line = "Выпусков и сбросов сточных вод в поверхностные и подземные водные объекты нет"
            p7.append(("", line + " — " + c.need(
                "подтвердите: выпусков в водные объекты нет",
                "п. 7: в данных водоотведения только системы водоотведения — подтвердите, что выпусков в "
                "поверхностные и подземные водные объекты нет (признак «сброс в водные объекты» = нет, "
                f"{WATER_DATA})")
                + "."))
        p7.append(csv_head + ":")
        sanitary = _s(wat.get("sanitary"))
        if sewer_volume:
            p7.append(f"объём сбрасываемых сточных вод через централизованную систему водоотведения — "
                      f"{sewer_volume} м³/год;")
        elif rec_total:
            p7.append(f"объём сбрасываемых сточных вод через централизованную систему водоотведения — "
                      f"{rec_total} м³/год" + (f" ({rec_names})" if rec_names else "") + ";")
        elif sanitary:
            # (чистовик, черновик): объём в сеть при биотуалетах — пометкой
            # черновика и пробелом (условным: если стоки передаются в сеть)
            line = f"хозяйственно-бытовые сточные воды — {sanitary} (по разделу ООС)"
            p7.append((line + ";", line + "; объём через централизованную систему водоотведения — "
                       + c.need("м³/год, если стоки передаются в сеть",
                                f"п. 7: объём хозяйственно-бытовых стоков ({sanitary}), м³/год — если они "
                                "передаются в централизованную систему водоотведения или на очистные "
                                f"сооружения по договору (договор вывоза стоков; {WATER_DATA})")
                       + ";"))
        else:
            p7.append("объём сбрасываемых сточных вод через централизованную систему водоотведения — "
                      + c.need("м³/год", "п. 7: объём сточных вод в централизованную систему "
                                         "водоотведения — водный раздел ООС / договор") + ";")
        storm = _s(wat.get("storm"))
        if storm_txt:
            p7.append(f"наличие ливневой системы канализации на объекте — {storm_txt};")
        else:
            mark = c.need("есть / нет", "п. 7: наличие ливневой канализации на объекте — "
                                        f"водный раздел ООС ({WATER_DATA})")
            if storm:
                p7.append((f"наличие ливневой системы канализации на объекте — по разделу ООС: «{storm}»;",
                           f"наличие ливневой системы канализации на объекте — {mark} "
                           f"(раздел ООС: «{storm}»);"))
            else:
                p7.append(f"наличие ливневой системы канализации на объекте — {mark};")
        p7.append("реквизиты договора водоотведения — " + (contract or c.need(
            "реквизиты договора водоотведения (вывоза стоков)",
            "п. 7: реквизиты договора водоотведения / вывоза стоков (биотуалеты) — в базе нет "
            f"({WATER_DATA})")) + ".")
    elif not bodies and not unknown:
        p7.append(c.need("сведения о сбросах (выпуски в водные объекты или водоотведение по договору)",
                         "п. 7: сведения о водоотведении — водный раздел ООС / договор водоотведения "
                         "(вкладка ОБЪЕКТ → Сбросы)"))
    m["p7"] = p7
    m["p7_rows"] = p7_rows

    # ── п. 8 ──
    stage = _waste_stage(ctx, constr)
    w_rows, w_info = _waste_rows(ctx, c, constr)
    m["waste_rows"], m["waste_info"] = w_rows, w_info
    ours, _foreign = _our_contracts(ctx)
    own_fac = _s(cfg.get("waste_facilities"))       # ввод эколога: свои объекты (п. 8, 15)
    if not w_rows:
        c.gap("п. 8: отходы — перечень по ФККО (раздел ООС / инвентаризация отходов)")
    recv_gap = ("п. 8: собственные объекты обращения с отходами — у части отходов нет получателя по "
                "разделу ООС (сноски к таблице отходов); укажите получателей или свои объекты "
                f"(в {NVOS_DATA})") if w_rows and not w_info["receivers_all"] else ""
    if own_fac:
        m["p8_head"] = own_fac
        c.gap(recv_gap)                              # графа «Обращение» с прочерком — всё равно пробел
    elif w_info["receivers_all"] and w_rows:
        m["p8_head"] = ("Объекты обработки, утилизации, обезвреживания, хранения, захоронения отходов "
                        "заявителем на объекте не эксплуатируются: отходы передаются сторонним "
                        "организациям (обращение и получатели — по разделу ООС проектной документации)")
    else:
        m["p8_head"] = c.need(
            "собственные объекты обработки, утилизации, обезвреживания, хранения, захоронения отходов "
            "(наименование, лицензия, масса, координаты, № в ГРОРО) или «не эксплуатируются»",
            recv_gap or
            "п. 8: собственные объекты обработки, утилизации, обезвреживания, хранения, захоронения "
            "отходов (наименование, лицензия, масса, координаты, № в ГРОРО) — при наличии; иначе «не "
            f"эксплуатируются» — впишите в {NVOS_DATA}")
    m["contracts"] = "; ".join(_contract_text(k) for k in ours)
    m["contracts_text"] = m["contracts"] or c.need(
        "договоры с организациями, имеющими лицензию",
        "п. 8: реквизиты договоров на передачу отходов сторонним организациям — в базе нет "
        "(загрузите договоры во вкладке ЗАГРУЗКА)")
    m["waste_unit"] = w_info["unit"]

    # ── п. 9–10 ──
    exp = _expertise_for(ctx, o)
    if exp:
        try:
            from ecodoc.core.sanitize_records import normalize_org_name
            body = normalize_org_name(exp.get("body"))
        except Exception:
            body = _s(exp.get("body"))
        exp_date = _s(exp.get("date")) or c.need(
            "дата заключения", f"п. 9: дата заключения экспертизы № {_s(exp.get('number'))} — разрешение "
                               "на строительство, разд. 6.1 / заключение (загрузите во вкладке ЗАГРУЗКА)")
        m["p9"] = (f"заключение экспертизы проектной документации от {exp_date} "
                   f"№ {_s(exp.get('number'))}" + (f", {body}" if body else ""))
    elif _s(cfg.get("expertise")):
        m["p9"] = _s(cfg.get("expertise"))
    elif constr:
        m["p9"] = c.need("дата, номер и орган заключения экспертизы проектной документации",
                         "п. 9: заключение экспертизы проектной документации (дата, №, орган) — "
                         "разрешение на строительство, разд. 6.1"
                         + ("" if _single(ctx) else "; заключение в базе не привязано к РНС объекта"))
    else:
        m["p9"] = c.need("заключение государственной экологической экспертизы / экспертизы ПД — "
                         "при её проведении, иначе «не проводилась»",
                         "п. 9: заключение государственной экологической экспертизы и (или) экспертизы "
                         "проектной документации объекта (дата, №, орган) — при их проведении; иначе "
                         "впишите «не проводилась» — в базе нет (загрузите заключение или "
                         f"впишите в {NVOS_DATA})")
    if cat == "III":
        # классы опасности — общий вход документов одной базы
        # air_inventory.substance_ref (ПЛ-143, Х-80 п. 1): справочник программы
        # (core/refdata, СанПиН 1.2.3685-21) + ручные сведения о веществах
        # объекта (extra.air_inventory.substances[<код>].hazard и прежний
        # extra.air_inventory.hazard_classes) — тот же класс, что печатают
        # инвентаризация, НДВ и программа ПЭК (раньше здесь читался только
        # справочник, и ручной класс вещества вне справочника заявка не видела).
        # «нет веществ I–II классов» — только когда класс известен у каждого
        # вещества; «-» / «—» (класс не установлен — керосин 2732, ОБУВ) —
        # известен и не опасен; нераспознанная запись — не известна
        hazardous, unknown, unclear, seen = [], [], [], set()
        try:
            from ecodoc.core import sanitize
            from ecodoc.development.air_inventory import substance_ref
            for s in srcs:
                for p in s.get("pollutants") or []:
                    raw = _s(p.get("code")) if isinstance(p, dict) else ""
                    code = sanitize.norm_code(raw) or raw
                    if not code or code in seen:
                        continue
                    seen.add(code)
                    given = _s(substance_ref(ctx, code).get("hazard"))
                    hz = _hazard_class(given)
                    label = f"{code} {_pollutant_name(code, p.get('name'))}".strip()
                    if hz in ("1", "2"):
                        hazardous.append(label)
                    elif not hz:
                        unknown.append(code)
                    elif hz == "?":
                        unclear.append(f"{code} («{given}»)")
        except Exception:
            unknown, unclear = ["?"], []
        p10 = ("комплексное экологическое разрешение, декларация о воздействии на окружающую среду, "
               "нормативы образования отходов и лимиты на их размещение — не оформляются (объект III "
               "категории); нормативы допустимых выбросов, сбросов для объекта III категории "
               "рассчитываются только для веществ I–II классов опасности")
        if hazardous:
            p10 += ("; в выбросах объекта вещества I–II классов опасности: " + ", ".join(hazardous[:6])
                    + " — сведения о нормативах допустимых выбросов: " + c.need(
                        "реквизиты НДВ (при наличии)",
                        "п. 10: сведения о нормативах допустимых выбросов для веществ I–II классов ("
                        + ", ".join(hazardous[:6]) + ") — реквизиты проекта / расчёта НДВ при наличии"))
        elif seen and not (unknown or unclear):
            p10 += "; веществ I–II классов опасности в выбросах объекта нет"
        elif seen:
            # чем класс не задан — служебное пояснение: только в пометке
            # черновика и в пробеле (в чистовике — «классы опасности веществ
            # 1234 —», без слов о справочнике программы и ключах базы); ключ
            # базы — в пробеле (в пометке без него: квадратные скобки
            # «[<код>]» внутри пометки «[требуется: …]» не нужны); место ввода —
            # словами, без ключа базы (ревью ЗП-7 H-R6)
            where = f"; задайте класс в данных площадки ({JSON_PLACE})"
            parts = []
            if unknown:
                parts.append(", ".join(unknown[:6]) + " не заданы ни в справочнике программы, ни в "
                             "сведениях о веществах объекта")
            if unclear:
                parts.append(", ".join(unclear[:6]) + " записаны не по форме — укажите класс 1–4 или «-», "
                             "если класс для вещества не установлен")
            codes = ", ".join((unknown + [u.split(" ", 1)[0] for u in unclear])[:6])
            p10 += ("; классы опасности веществ " + codes + " — " + c.need(
                "; ".join(parts) + "; сведения о НДВ для веществ I–II классов (при наличии)",
                "п. 10: классы опасности веществ " + "; ".join(x + where for x in parts)
                + " — проверьте по СанПиН 1.2.3685-21, нужны ли НДВ"))
        m["p10"] = p10
    elif _s(cfg.get("permits")):
        m["p10"] = _s(cfg.get("permits"))
    else:
        if cat in ("I", "II"):
            p10_gap = (f"п. 10: разрешительные документы объекта {cat} категории (КЭР / ДВОС / НООЛР / "
                       f"разрешения на выбросы и сбросы) — в базе нет (впишите в {NVOS_DATA})")
        elif cat == "IV":
            p10_gap = ("п. 10: сведения о разрешениях на воздействие объекта IV категории (при наличии "
                       "действующих нормативов, разрешений) — в базе нет; при их отсутствии впишите "
                       f"«отсутствуют» (в {NVOS_DATA})")
        else:
            p10_gap = ("п. 10: сведения о разрешениях на воздействие (КЭР / ДВОС / разрешения на выбросы и "
                       "сбросы / НООЛР / НДВ) зависят от категории объекта (п. 3) — в базе нет "
                       f"(впишите в {NVOS_DATA})")
        m["p10"] = c.need("реквизиты КЭР / ДВОС / разрешений на выбросы и сбросы / НООЛР либо "
                          "«отсутствуют»", p10_gap)

    # ── п. 11–15 ──
    pek = _pek_date(ctx)
    m["p11"] = (f"разработана, утверждена {pek}" if pek else c.need(
        "дата утверждения программы ПЭК", "п. 11: дата утверждения программы ПЭК (после её выпуска) — "
                                          "поле «Программа ПЭК: дата утверждения» (вкладка Отчётность → "
                                          "Общая, раздел «Программа ПЭК и затраты на ООС»)"))
    if constr:
        measures = []
        cipher = _s(extra.get("oos_cipher"))
        if wat and wat.get("wheel_wash"):
            measures.append("мойка колёс автотранспорта на выезде"
                            + (" с оборотной системой водоснабжения" if wat.get("recycled") else ""))
        if wat and _s(wat.get("sanitary")):
            measures.append(f"сбор хозяйственно-бытовых стоков — {_s(wat.get('sanitary'))}")
        acc = _accumulation_text(ctx, stage)
        if acc:
            measures.append("раздельное накопление отходов в оборудованных местах с передачей "
                            "сторонним организациям")
        if measures:
            m["p12"] = ("по разделу ООС проектной документации" + (f" (шифр {cipher})" if cipher else "")
                        + ": " + "; ".join(measures))
        else:
            m["p12"] = c.need("мероприятия по снижению негативного воздействия (по разделу ООС)",
                              "п. 12: мероприятия по снижению воздействия — раздел ООС проектной документации")
    else:
        m["p12"] = c.need("наименование программы (плана) мероприятий, сроки, затраты, направление",
                          "п. 12: мероприятия по снижению негативного воздействия — программа / план "
                          "мероприятий объекта")
    gou = [s for s in srcs if _s(s.get("gou"))]
    if gou:
        m["p13"] = ("установки очистки газа: " + "; ".join(f"источник {_s(s.get('number'))} — {_s(s.get('gou'))}"
                                                          for s in gou[:8])
                    + "; " + c.need("мощность, тип, фактическая эффективность ГОУ",
                                    "п. 13: мощность, тип и фактическая эффективность установок очистки "
                                    "газа — паспорта ГОУ / инвентаризация"))
    elif all_unorg:
        m["p13"] = "отсутствуют (источники выбросов неорганизованные)"
    else:
        m["p13"] = c.need("установки очистки газа (наименование, мощность, тип, эффективность) или "
                          "«отсутствуют»",
                          "п. 13: установки очистки газа — инвентаризация (ГОУ) / паспорта ГОУ"
                          if info["count"] else
                          "п. 13: установки очистки газа — перечень источников выбросов не заведён "
                          "(инвентаризация / паспорта ГОУ); при их отсутствии — «отсутствуют»")
    # автоматические средства измерения и учёта выбросов (п. 13, «при
    # наличии»): «отсутствуют» — только когда отсутствие АСК установлено (все
    # источники неорганизованные или ввод эколога); иначе пробел — тот же,
    # что у АСК п. 6, если и он не заполнен
    auto = _s(m["auto_control"])
    if re.match(r"(отсутств|нет\b|не\s+(?:имеется|применя|установлен))", auto.lower()):
        m["p13_auto"] = "отсутствуют"
    elif _s(cfg.get("auto_measuring")):
        m["p13_auto"] = _s(cfg.get("auto_measuring"))
    elif auto in c.marks:
        m["p13_auto"] = auto                # тот же вопрос, что АСК п. 6: одна пометка
    else:
        m["p13_auto"] = c.need(
            "наименование, тип, год установки автоматических средств измерения выбросов",
            "п. 13: автоматические средства измерения и учёта показателей выбросов (наименование, тип, "
            f"год установки) — паспорт системы АСК (впишите в {NVOS_DATA})")
    if _s(cfg.get("water_treatment")):
        m["p14"] = _s(cfg.get("water_treatment"))
    elif wat is not None and wat.get("discharge_to_water_bodies") is False and not bodies and not unknown:
        # записи водоотведения в сеть (п. 7, блок ЦСВ) выпусками в водные объекты
        # не являются: «сброс в водные объекты не осуществляется» верно и при них
        parts = []
        if wat.get("wheel_wash") and wat.get("recycled"):
            note = _s(wat.get("wheel_wash_note"))
            parts.append("оборотная система очистки воды мойки колёс" + (f" ({note})" if note else "")
                         + " — без сброса")
        parts.append("сброс сточных вод в водные объекты не осуществляется")
        m["p14"] = "; ".join(parts)
    else:
        m["p14"] = c.need("очистные сооружения (наименование, мощность, тип, эффективность) или "
                          "«отсутствуют»",
                          "п. 14: очистные сооружения сточных вод (наименование, мощность, тип, фактическая "
                          "эффективность) и автоматические средства учёта сбросов — при наличии; иначе "
                          "«отсутствуют» — водный раздел ООС (вкладка ОБЪЕКТ → Сбросы) / "
                          f"впишите в {NVOS_DATA}")
    if own_fac:
        m["p15"] = own_fac
    elif constr and w_info["receivers_all"] and w_rows:
        acc = _accumulation_text(ctx, stage)
        m["p15"] = ("собственных объектов обработки, утилизации, обезвреживания, хранения, захоронения "
                    "отходов нет; отходы накапливаются (не более 11 месяцев) в местах накопления на "
                    "площадке" + (f": {acc}" if acc else "") + " и передаются сторонним организациям")
        if not acc:
            c.gap("п. 15: места накопления отходов (МВНО) — раздел ООС (загрузите во вкладке ЗАГРУЗКА)")
    else:
        m["p15"] = c.need("собственные объекты обработки / утилизации / обезвреживания / хранения "
                          "отходов (наименование, перечень отходов по ФККО, мощность) или "
                          "«отсутствуют»; порядок накопления",
                          "п. 15: собственные объекты обработки, утилизации, обезвреживания, хранения "
                          "отходов (наименование, перечень отходов по ФККО, мощность) и порядок накопления "
                          "— при наличии; иначе «отсутствуют» — сведения объекта / раздел ООС "
                          f"(впишите в {NVOS_DATA})")

    # ── приложения (только то, что есть в базе) ──
    att = []
    if o is not None and _s(o.permit_number):
        att.append(f"копия разрешения на строительство № {o.permit_number}"
                   + (f" от {o.permit_date}" if _s(o.permit_date) else ""))
    if exp:
        att.append(f"копия заключения экспертизы проектной документации № {_s(exp.get('number'))}")
    if constr and _s(extra.get("oos_cipher")):
        att.append(f"раздел ООС проектной документации (шифр {_s(extra.get('oos_cipher'))}) — таблицы "
                   "выбросов и отходов")
    if rep:
        att.append("доверенность представителя" + (f" ({rep['basis']})" if rep["basis"] else ""))
    m["attachments"] = att
    # срок действия гигиенических нормативов (классы опасности п. 10, ПДК) — по
    # дате подачи заявки (extra.nvos_application.date), иначе сегодня; только в
    # пробелах, в документ не печатается; сверка — extra.hygiene_norms_checked
    from ecodoc.core import refdata
    c.gap(refdata.hygiene_norms_gap(cfg.get("date") or None, extra.get("hygiene_norms_checked")))
    m["marks"] = c.marks             # пометка → её пробел (тест: у каждой пометки — пара)
    return m


def gaps(ctx: ReportContext) -> list[str]:
    """Чего не хватает для заявки — с указанием, откуда поле берётся."""
    return list(_model(ctx)["gaps"])


def notes(ctx: ReportContext) -> list[str]:
    """Напоминания к заявке, которые чистовик не блокируют: реквизиты
    заявителя «не сверено» с документами площадки в режиме по умолчанию
    (org_guard.unverified_mode = gap, запись check='unverified' без
    blocking) — «заявитель: КПП … — сомнение: не сверен с документами
    площадки …». В режиме unverified = draft эти записи блокирующие и идут в
    gaps() (ЧЕРНОВИК_). Пусто — напоминать не о чем."""
    return list(_model(ctx)["notes"])


# ── документ ─────────────────────────────────────────────────────────────

class _W:
    """Тонкая обёртка: А4 (core/docx_base.new_document), абзацы, таблицы."""

    def __init__(self):
        from ecodoc.core import docx_base
        self.doc = docx_base.new_document(margins=(2.5, 1.5, 2.0, 2.0))

    def p(self, text: str = "", *, bold: bool = False, italic: bool = False,
          center: bool = False, right: bool = False, size: float | None = None):
        from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
        from docx.shared import Pt
        para = self.doc.add_paragraph()
        if center:
            para.alignment = AL.CENTER
        elif right:
            para.alignment = AL.RIGHT
        r = para.add_run(text)
        r.bold, r.italic = bold, italic
        if size:
            r.font.size = Pt(size)
        return para

    def h(self, text: str, level: int = 2, center: bool = False):
        from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
        from ecodoc.core import docx_base
        para = docx_base.heading(self.doc, text, level)
        if center:
            para.alignment = AL.CENTER
        return para

    def kv(self, pairs: list[tuple[str, str]], widths=(6.5, 10.5)):
        from docx.shared import Cm
        t = self.doc.add_table(rows=0, cols=2)
        t.style = "Table Grid"
        for k, v in pairs:
            cells = t.add_row().cells
            cells[0].text, cells[1].text = str(k), str(v)
            for cell, w in zip(cells, widths):
                cell.width = Cm(w)
        self.doc.add_paragraph()
        return t

    def table(self, header: list[str], rows: list[list[str]], widths=None, font_pt: float = 9,
              empty: str = "—"):
        from docx.shared import Cm, Pt
        t = self.doc.add_table(rows=1, cols=len(header))
        t.style = "Table Grid"
        for i, text in enumerate(header):
            t.rows[0].cells[i].text = text
        cells = t.add_row().cells
        for i in range(len(header)):
            cells[i].text = str(i + 1)
        for r in (rows or [[empty] + [""] * (len(header) - 1)]):
            cells = t.add_row().cells
            for i, v in enumerate(r[:len(header)]):
                cells[i].text = str(v)
        for row in t.rows:
            for i, cell in enumerate(row.cells):
                if widths and i < len(widths):
                    cell.width = Cm(widths[i])
                for par in cell.paragraphs:
                    for run in par.runs:
                        run.font.size = Pt(font_pt)
        self.doc.add_paragraph()
        return t


def generate(ctx: ReportContext, out_path: str | Path,
             draft: bool | None = None) -> Path:
    """Проект заявки (.docx, А4). draft=None → extra['nvos_application']
    ['draft'] (по умолчанию False): пометки «[требуется: …]» — только в
    черновике, в чистовике на их месте прочерк (ОБЩ-5 первой волны: 22
    пометки печатались всегда), перечень пропусков — gaps(ctx) (Ф1).
    Чистовик при реквизитах, которые страж org_guard не пропускает (чужое /
    расходится с выпиской или карточкой), сохраняется как ЧЕРНОВИК_<имя>
    со штампом первой строкой (К1); возвращается фактический путь."""
    from ecodoc.core import docx_base
    draft = docx_base.draft_flag(ctx, "nvos_application", draft)
    m = _model(ctx)
    w = _W()
    w.p(f"Утверждена {FORM_NPA_BY}", italic=True, right=True, size=10)
    w.p("Форма", right=True, size=10)
    w.p("Регистрационный № ___________ (присваивается уполномоченным органом при получении заявки)")
    w.p("от «___» ____________ 20___ г.")
    w.h("ЗАЯВКА", 1, center=True)
    w.p("о постановке объекта, оказывающего негативное воздействие на окружающую среду, "
        "на государственный учет, содержащая сведения для внесения в государственный реестр "
        "объектов, оказывающих негативное воздействие на окружающую среду, в том числе в форме "
        "электронных документов", center=True)
    # строка не из формы № 633 — подсказка, куда подавать; неизвестный орган в
    # чистовике не печатается (не «Комитет» по умолчанию — СР-ЗАЯВ З3)
    if draft or not docx_base.has_marks(m["authority"]):
        w.p(f"Куда подаётся: {m['authority']}", bold=True)
    w.p("Заявитель", bold=True)
    w.kv(m["applicant"])
    w.p("просит поставить на государственный учет объект, оказывающий негативное воздействие "
        "на окружающую среду (далее — объект).")

    w.h("I. Сведения об объекте", 2)
    w.p("1. Общие сведения об объекте:", bold=True)
    if m["p1"]:
        w.kv(m["p1"])
    else:
        w.p(m["p1_missing"])
    w.p(f"2. Реквизиты лицензии на право пользования недрами: {m['p2']}.")
    # без категории — одна пометка (её пробел — п. 3), не «[категория] — [категория …]»
    w.p(f"3. Заявляемая категория объекта: {m['cat']} — {m['why']}." if m["cat"] else
        f"3. Заявляемая категория объекта: {m['why']}.")
    w.p(f"4. Сведения о технологиях и соответствии наилучшим доступным технологиям: {m['p4']}.")
    w.p(f"5. Уровень государственного экологического контроля (надзора): {m['level']}.")

    w.h("II. Сведения о воздействии объекта на окружающую среду", 2)
    w.p("6. Сведения о стационарных источниках, об уровне и (или) объеме либо о массе выбросов "
        "загрязняющих веществ в атмосферный воздух в отношении каждого стационарного источника"
        + (" (для строящегося объекта — на основе проектной документации)" if m["construction"] else "")
        + ":", bold=True)
    # 9 граф формы — на альбомном листе А4 (как широкие таблицы инвентаризации)
    docx_base.add_section(w.doc, landscape=True, margins=(2.0, 1.5, 2.0, 2.0))
    header = [h.format(unit=m["air_info"]["unit"]) for h in AIR_HEADER]
    w.table(header, m["air_rows"], widths=(1.8, 3.2, 2.4, 3.2, 3.0, 2.6, 6.3, 1.6, 1.6), font_pt=8)
    w.p(f"Наличие системы автоматического контроля выбросов загрязняющих веществ: {m['auto_control']}.")
    w.p("Доля сжигаемого попутного нефтяного газа и масса выбросов парниковых газов, являющихся "
        f"одновременно загрязняющими веществами (СО₂-эквивалент, методики — {GHG_NPA}): "
        + m["ghg"] + ".")
    docx_base.add_section(w.doc, landscape=False, margins=(2.5, 1.5, 2.0, 2.0))
    w.p("7. Сведения об источниках сброса загрязняющих веществ в поверхностные и (или) подземные "
        "водные объекты:", bold=True)
    if m["p7_rows"]:
        # графы формы № 633 по каждому выпуску в водный объект (книжный лист)
        w.table(P7_HEADER, m["p7_rows"], widths=P7_WIDTHS, font_pt=8)
    for line in m["p7"]:
        # (чистовик, черновик) — фрагмент, который в чистовике не печатается;
        # пустой фрагмент чистовика — абзац не печатается
        text = (line[1] if draft else line[0]) if isinstance(line, tuple) else line
        if text:
            w.p(text)
    w.p("8. Сведения об обработке, утилизации, обезвреживании, размещении отходов производства и "
        "потребления:", bold=True)
    if not docx_base.has_marks(m["p8_head"]):
        w.p(m["p8_head"] + ":")
    elif draft:
        w.p(m["p8_head"])
    unit = m["waste_unit"]
    w.table(["Код по ФККО", "Наименование отхода", "Класс опасности", f"Масса, {unit}",
             "Обращение (по разделу ООС)", "Договор заявителя"],
            m["waste_rows"], widths=(2.6, 5.2, 1.3, 1.7, 3.8, 2.4), font_pt=9)
    w.p("Реквизиты договоров на передачу отходов сторонним организациям: " + m["contracts_text"] + ".")

    w.h("III. Сведения о разрешительных документах (прохождении необходимых процедур) в области "
        "охраны окружающей среды", 2)
    w.p(f"9. Сведения о наличии заключения экспертизы: {m['p9']}.")
    w.p(f"10. Сведения о разрешениях на воздействие на окружающую среду: {m['p10']}.")

    w.h("IV. Сведения о принимаемых на объекте мерах по обеспечению охраны окружающей среды", 2)
    w.p(f"11. Программа производственного экологического контроля: {m['p11']}.")
    w.p(f"12. Мероприятия по снижению негативного воздействия на окружающую среду: {m['p12']}.")
    w.p(f"13. Технические средства по очистке и (или) обезвреживанию выбросов: {m['p13']}; "
        f"автоматические средства измерения и учёта показателей выбросов — {m['p13_auto']}.")
    w.p(f"14. Технические средства по очистке и (или) обезвреживанию сбросов: {m['p14']}.")
    w.p(f"15. Технические средства и технологии по обработке, утилизации, обезвреживанию, "
        f"хранению, захоронению отходов: {m['p15']}.")
    w.p("")
    w.p("Достоверность сведений, указанных в настоящей заявке, подтверждаю.")
    w.p(f"{m['sign_who']} ____________________ {m['sign_name']}")
    w.p("(подпись)          фамилия, имя, отчество (при наличии)", italic=True, size=9)
    w.p("место печати (при наличии)", italic=True, size=9)
    if m["attachments"]:
        w.p("")
        w.p("Приложения: " + "; ".join(m["attachments"]) + ".", italic=True)

    docx_base.strip_marks(w.doc, draft)        # чистовик — без «[требуется…]»
    out = Path(out_path)
    blockers = list(m["view"].get("blockers") or [])
    if blockers and not draft and not out.name.startswith(docx_base.DRAFT_PREFIX):
        out = out.with_name(docx_base.DRAFT_PREFIX + out.name)
    out.parent.mkdir(parents=True, exist_ok=True)
    w.doc.save(str(out))
    if blockers and not draft:
        docx_base.stamp_draft(out, "реквизиты организации не подтверждены: " + "; ".join(blockers))
    return out
