"""Кросс-сверка: сводим находки из разных документов и решаем, что брать в базу.

Требование ТЗ: «должна быть кросс-сверка данных, которые выбираются в базу…
в случае если данные разняться надо показать откуда какие и предложить выбрать
какие взять в базу, если отсутствуют предложить ввести, только конкретно, что
вводить надо запрашивать».

Правила простые и предсказуемые:
  * одно значение из одного документа  → берём молча (если поле пустое);
  * одно значение из нескольких        → берём, помечаем «подтверждено N док.»;
  * разные значения                    → НЕ берём, спрашиваем пользователя;
  * критичные реквизиты (ИНН, КПП, ОГРН, ОКТМО, код объекта) — всегда
    показываем на подтверждение, даже если кандидат один: ошибка в них стоит
    дороже, чем лишний вопрос.
"""
from __future__ import annotations

from .site_address import KEY as SITE_ADDRESS_KEY

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from ecodoc.intake.candidates import (ACCEPTED, MANUAL, NEW, NEW_RECORD_REFUSED,
                                      NOT_A_NUMBER, OTHER_YEAR_VALUE, REJECTED,
                                      ZERO_NEW_RECORD, Candidate,
                                      _mass_text, _norm_value, _number, find_act, has_record,
                                      is_absence_mark, new_record_problem, parse_key,
                                      plain_decimal, read,
                                      value_problem, write)

SINGLE, AGREE, CONFLICT, UNIT_DOUBT = "single", "agree", "conflict", "unit_doubt"


CONFIRM = "confirm"


CRITICAL = {"organization.inn", "organization.kpp", "organization.ogrn",
            "organization.okpo", "organization.oktmo", "period.year"}

_MASS_ATTRS = {"mass", "generated", "transferred", "placed_norm", "placed_over",
               "mass_norm", "mass_limit", "mass_over", "volume_m3"}


@dataclass
class Group:
    key: str
    label: str
    status: str = SINGLE
    hint: str = ""
    current: str = ""
    values: list = field(default_factory=list)

    @property
    def is_question(self) -> bool:
        return self.status in (CONFLICT, UNIT_DOUBT, CONFIRM)


@dataclass
class Ask:
    path: str
    label: str
    question: str
    forms: list = field(default_factory=list)
    docs: list = field(default_factory=list)


def _is_critical(key: str) -> bool:
    coll, _sel, attr = parse_key(key)
    return key in CRITICAL or (coll == "objects" and attr == "code")


def _as_decimal(value: str):
    try:
        return Decimal(str(value).replace(",", ".").replace(" ", ""))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _is_blank(value) -> bool:
    """Пусто ли поле в базе. Ноль в массах — это «не заполнено», а не значение
    (так же считает requirements._filled), иначе найденную массу было бы некуда
    записать: у новой позиции все числа нулевые."""
    if value in (None, ""):
        return True
    d = _as_decimal(value)
    return d is not None and d == 0


_KG_UNITS = ("кг", "kg", "килограмм", "килограммов")

_VALUE_UNIT_RE = re.compile(r"(?<![\d.,])(\d+(?:[ \xa0\u202f]\d{3})*(?:[.,]\d+)?)\s*"
                            r"(кг|kg|килограмм\w*|тонн\w*|тн|т|t)(?![а-яa-z])", re.I)


def _value_unit(value: str, num) -> str:
    """Единица массы, стоящая в значении сразу за числом num: 'кг' / 'т'; '' —
    её нет (решает единица кандидата)."""
    for m in _VALUE_UNIT_RE.finditer(str(value or "")):
        d = _as_decimal(re.sub(r"[\xa0\u202f]", "", m.group(1)))
        if d is not None and d == num:
            return "кг" if m.group(2).lower().startswith(("к", "k")) else "т"
    return ""


def to_tonnes(value: str, unit: str) -> str:
    """Привести массу к тоннам, если в документе были килограммы.

    Волна ЗП-7 (INTAKE6-2): значение не голым числом («за 2025 год 1500»,
    «1500 кг», «2 кв. 2025 — 1500») сначала читается правилом массы
    (candidates._number: период, слова отсутствия), и уже это число делится
    на 1000 — по единице кандидата unit или по «кг»/«килограмм» сразу за
    числом в самом значении (её «т» — тонны, единица кандидата не нужна).
    Раньше такое значение возвращалось как есть, а запись брала из него число
    без перевода: 1500 кг шли в базу 1500 т. Группировка (_norm_value) и
    запись видят одно число в тоннах. Слово отсутствия («не образуется») и
    значение без числа — как есть (ноль и «не число» решают их правила)."""
    d = _as_decimal(value)
    kg = (unit or "").strip().lower() in _KG_UNITS
    if d is None:
        num = _number(value, "mass")
        if num is None or _mass_text(value)[2]:
            return str(value)
        own = _value_unit(value, num)
        if own:
            kg = own == "кг"
        d = num




    if kg:
        return plain_decimal(d / 1000)
    return plain_decimal(d)












ACT_NOT_IN_BASE = "акта нет в базе: акты принимаются из первичных документов (акт, справка, УПД)"
ACT_NOT_MERGED = "не принят слиянием актов — см. причину выше"


def act_candidate_problem(ctx, key: str, file: str = "") -> str:
    """Почему кандидата поля акта («waste_acts[…].mass») взять нельзя: акта, к
    которому он относится, в базе нет. '' — акт есть (или ключ не акта)."""
    coll, sel, _attr = parse_key(key)
    if coll != "waste_acts" or ctx is None or find_act(ctx, key) is not None:
        return ""
    primary = True
    if file:
        try:
            from ecodoc.ai.analyzer import act_source_problem
            primary = not act_source_problem(file)
        except Exception:
            primary = True
    if not primary:
        return f"{ACT_NOT_IN_BASE} — «{file}» к ним не относится"
    return (f"акт {sel.get('fkko') or '—'}" + (f" из «{file}»" if file else "") + f" {ACT_NOT_MERGED} "
            "(отчёт приёма, ИИ-анализ); по найденному значению акт не заводится — если передача была, "
            "внесите акт вручную (вкладка ОТХОДЫ → акты)")


def _act_absent_reason(reason: str) -> bool:
    return str(reason or "").startswith(ACT_NOT_IN_BASE) or ACT_NOT_MERGED in str(reason or "")


def settle_act_candidates(cands: list[Candidate], ctx) -> int:
    """Х-53б: кандидаты полей акта, акта которых в базе нет, — «отклонён» с
    причиной (act_candidate_problem), а не «новый» без возможности взять.
    Обратно: акт появился в базе (его принял следующий приём) — отказ программы
    «акта нет» снимается, кандидат снова «новый» (дальше он — «уже в базе» или
    расхождение массы). Решения пользователя не трогаются. → число отклонённых."""
    if ctx is None:
        return 0
    n = 0
    for c in cands:
        if not str(c.key or "").startswith("waste_acts["):
            continue
        if c.state == NEW:
            why = act_candidate_problem(ctx, c.key, c.file)
            if why:
                c.state, c.reason = REJECTED, why
                n += 1
        elif c.state == REJECTED and _act_absent_reason(c.reason) and find_act(ctx, c.key) is not None:
            c.state, c.reason = NEW, ""
    return n















_WASTE_MOVEMENT_ATTRS = frozenset({
    "generated", "received", "processed", "used", "neutralized", "transferred",
    "transferred_processing", "transferred_util", "transferred_neutral",
    "transferred_storage", "transferred_burial", "placed_norm", "placed_over",
    "placed_storage", "placed_burial", "accumulated_start", "accumulated_start_nakopl",
    "accumulated_end", "accumulated_end_nakopl"})
_MOVEMENT_KINDS = frozenset({"act", "journal", "pek_report", "declaration", "other"})
_LAB_KINDS = frozenset({"protocol_kha", "biotest", "expertise", "lab", "act_sampling"})
_SAMPLING_ACT_RE = re.compile(r"акт\w*[\s_-]*(отб\w*|при[её]м\w*)[\s_-]*проб|"
                              r"акт\w*[\s_-]*отб(?![а-я])", re.I)
_LAB_NAME_RE = re.compile(r"(?<![а-яa-z])морф|(?<![а-яa-z])кха(?![а-яa-z])|"
                          r"хим\w*[\s_.-]*анализ|испытани|измерени|исследовани", re.I)
MOVEMENT_PROJECT_REASON = ("проектный норматив — в движение отходов не записан "
                           "(факт берётся из справок-актов и журналов)")
MOVEMENT_LAB_REASON = ("масса из протокола лаборатории/биотеста/экспертизы — это масса "
                       "пробы или сведения заказчика, а не движение отхода за период; "
                       "факт берётся из справок-актов, журналов и отчётов")
MOVEMENT_AUTO_SUFFIX = " — автоприёмом не записано, подтвердите по учётному документу"
MOVEMENT_ACCOUNTING_REASON = ("движение отходов (образовано/передано/утилизировано/обезврежено) "
                              "принимается только из учётных документов — актов, журналов, отчётов")









_KIND_WORDS = {"act_sampling": "акт отбора проб", "lab": "лабораторный документ",
               "project": "проектная документация"}
KIND_UNKNOWN = "документ неизвестного вида"


def kind_label(kind: str) -> str:
    """Русское название вида документа по машинному коду (H-R3): «stat_report» →
    «форма статистической отчётности…», «passport» → «паспорт отхода I–IV
    класса»; act_sampling / lab / project — «акт отбора проб» / «лабораторный
    документ» / «проектная документация»; код, которого нет в классификаторе
    (и «other»), — «документ неизвестного вида»."""
    kind = str(kind or "").strip()
    if kind in _KIND_WORDS:
        return _KIND_WORDS[kind]
    from ecodoc.intake import classify
    if kind and kind != "other" and kind in classify._BY_KIND:
        return classify.by_kind(kind).doc_type
    return KIND_UNKNOWN




























_NAME_LEAD_RE = re.compile(r"^[^а-яa-z]*")





_NAME_SERVICE_RE = re.compile(
    r"(?:(?:копи[яи]|скан(?:[\s_-]*копи[яи])?|сканкопи[яи]|фото(?:[\s_-]*копи[яи])?|оригинал|дубликат)"
    r"(?![а-яa-z])[^а-яa-z]*)+")



_INVOICE_WORD = r"сч[её]т(?:а|у|ом|е|ов|ам|ами|ах)?[\s_-]*фактур"
_ACCOUNTING_HEAD_RE = re.compile(_INVOICE_WORD + r"|сч[её]т\w*[\s_]+на[\s_]+оплат|"
                                 r"сч[её]т(?:а|ов)?[\s_]*(?:№|n(?![a-z])|\d)")









_INVOICE_ABBR_RE = re.compile(r"с[/-]?ф(?![а-яa-z]|[-‐–—][а-яa-z]|[»\"“”'])")
_QUOTES_OPEN = ("«", "\"", "“", "„", "'")


def _name_head(low: str) -> str:
    """Начало имени (нижний регистр, «ё» → «е») с первого слова вида: без
    номера и знаков перед ним (_NAME_LEAD_RE) и без служебных слов «копия»,
    «скан», «фото», «оригинал», «дубликат» (_NAME_SERVICE_RE)."""
    head = low[_NAME_LEAD_RE.match(low).end():]
    m = _NAME_SERVICE_RE.match(head)
    return head[m.end():] if m and m.end() < len(head) else head


def _invoice_abbr_head(low: str, head: str) -> bool:
    """Начало имени head (хвост low, _name_head) — сокращение счёта-фактуры
    «СФ», «С/Ф», «С-Ф» отдельным словом, не в кавычках и не часть названия
    организации через дефис (_INVOICE_ABBR_RE)."""
    if not _INVOICE_ABBR_RE.match(head):
        return False
    lead = low[:len(low) - len(head)].rstrip(" _")
    return not lead.endswith(_QUOTES_OPEN)


def invoice_abbr_name(name: str) -> bool:
    """Вид 'accounting' имени файла name дало сокращение счёта-фактуры в его
    начале («СФ 15.pdf», «Копия С/Ф 15.pdf»; primary_name_kind): ворота
    актов и перечня ai/analyzer.not_primary_kind считают такое имя счётом-
    фактурой, как «Счет-фактура 15.pdf», а не находят сокращение где угодно
    в имени (ревью ЗП-10: «Договор 15 с ООО «СФ-Сервис».pdf» — договор).
    Метка «имя (лист N)» отбрасывается."""
    base = str(name or "").split(" (лист")[0].strip()
    low = base.lower().replace("ё", "е")
    head = _name_head(low)
    if re.match(_INVOICE_WORD, head) or not _invoice_abbr_head(low, head):
        return False
    return primary_name_kind(base)[0] == "accounting"


_SETTLEMENT_HEAD_RE = re.compile(r"акт(?:а|ы)?(?![а-яa-z])[\s_.,№\d-]*сверк")
_PRIMARY_HEAD_RE = re.compile(r"акт(?:а|е|ы|у|ом|ов|ах)?(?![а-яa-z])|справк|"
                              r"упд(?![а-яa-z])|(?:универсальн\w*[\s_-]+)?передаточн")
_CONTRACT_HEAD_RE = re.compile(r"договор")



_TRANSFER_PHRASE_RE = re.compile(
    r"(?<![а-яa-z])акт(?:а|е|ы|у|ом|ов|ах)?(?![а-яa-z])[\s_.,№\d-]*(?:\w+[\s_.,-]+){0,2}?"
    r"(?:при[её]м\w*[\s_-]*передач|передач|сдач|оказан|выполнен|утилизац|обезвреж|размещ|"
    r"захорон|вывоз|отход)|"
    r"справк\w*[\s_.,-]+(?:\w+[\s_.,-]+){0,2}?(?:утилизац|обезвреж|размещ|передач|захорон|отход)")


_NAME_HEAD_KINDS = frozenset({"contract", "act", "other"})
















_NOTE_HEAD_RE = re.compile(r"справк")


_NOTE_TRANSFER_RE = re.compile(r"утилизац|обезвреж|размещ|передач|захорон|вывоз|отход")
_ACT_WORD_RE = re.compile(r"(?<![а-яa-z])акт(?:а|е|ы|у|ом|ов|ах)?(?![а-яa-z])")


def _primary_kind(base: str, dc) -> str:
    """Вид по имени base с классом classify_name dc (см. primary_name_kind)."""
    kind = getattr(dc, "kind", "other") or "other"
    if kind not in _NAME_HEAD_KINDS:
        return kind
    low = base.lower().replace("ё", "е")
    head = _name_head(low)
    transfer = _TRANSFER_PHRASE_RE.search(low) is not None
    if _SETTLEMENT_HEAD_RE.match(head) and "отход" not in low:
        return "accounting"
    invoice = _ACCOUNTING_HEAD_RE.match(head) or (kind == "other" and _invoice_abbr_head(low, head))
    if invoice and not transfer:
        return "accounting"
    if _NOTE_HEAD_RE.match(head) and not transfer and not _NOTE_TRANSFER_RE.search(low):




        if kind == "act" and _ACT_WORD_RE.search(low):
            return "act"
        return "other"
    if _PRIMARY_HEAD_RE.match(head):
        return "act"
    if kind == "contract" and not _CONTRACT_HEAD_RE.match(head) and transfer:
        return "act"
    return kind


def primary_name_kind(name: str) -> tuple[str, str]:
    """(вид, название вида по-русски) документа по имени файла — общий помощник
    вида по имени: его берут crosscheck._name_kind (правило движения отходов,
    масса ИИ-строки акта) и ai/analyzer.source_kind (ворота акта приёма ИИ;
    insight.is_act_doc получает вид через source_kind). Вид — intake.classify.
    classify_name, уточнённый по имени (у договора, акта и нераспознанного
    имени): имя, которое начинается с вида первичного документа о передаче
    («Акт приема-передачи отходов к договору 15.pdf», «Справка о передаче
    отходов по договору 15.pdf», «УПД 15.pdf»), или имя договора с фразой акта
    / справки о передаче отходов не в начале («Копия акта приема-передачи
    отходов по договору 15.pdf», «Приложение 2 к договору - Акт приема-
    передачи отходов.pdf»), — 'act'; «Справка …» без фразы о передаче,
    утилизации и без «отход» (и «Справка к договору …») — не акт:
    нераспознанное 'other', решает содержание (ЗП-9);
    «Акт сверки …» (без «отход»), «Счёт-фактура …», «Счёт на оплату …», «Счёт
    № …» (с договором и без) — 'accounting'; «Договор …» (в том числе «с
    актом») — 'contract'; акт отбора / приёмки проб («Акт отбора проб.pdf»)
    — 'act_sampling', как у _name_kind и ai/analyzer.source_kind (волна ЗП-9,
    М7-22). Служебные слова в начале имени («Копия», «Скан», «Фото»,
    «Оригинал», «Дубликат») вид не меняют: «Копия счета-фактуры 15.pdf», «СФ
    15.pdf», «С/Ф 15.pdf» — 'accounting', «Копия УПД 15.pdf» — 'act' (волна
    ЗП-10, INT9-8); сокращение «СФ» — только в начале нейтрального имени и
    не название организации («СФ-Строй договор 15.pdf», «"СФ" договор» —
    договор; _invoice_abbr_head). Метка «имя (лист N)» — хвост отбрасывается. Название вида
    — по классификатору (kind_label)."""
    from ecodoc.intake import classify
    base = str(name or "").split(" (лист")[0].strip()
    dc = classify.classify_name(base)
    kind = _primary_kind(base, dc)
    if _SAMPLING_ACT_RE.search(base.lower().replace("ё", "е")):
        kind = "act_sampling"
    return kind, (dc.doc_type if getattr(dc, "kind", "") == kind else kind_label(kind))














_TITLE_INVOICE_RE = re.compile(_INVOICE_WORD)
_TITLE_BILL_RE = re.compile(r"сч[её]т\w*[\s_]+на[\s_]+оплат|сч[её]т(?:а|ов)?(?![а-яa-z])")
_TITLE_UPD_RE = re.compile(r"упд(?![а-яa-z])|универсальн\w*[\s_-]+передаточн")
ACCOUNTING_MASS_ADVICE = "масса движения — только через акт; заведите акт (вкладка ОТХОДЫ → акты)"


def accounting_title(name: str) -> str:
    """Фактический заголовок учётного документа по имени файла: «счёт-фактура»
    («Счет-фактура 15.pdf», «№15 Счет-фактура.pdf», «Счета-фактуры
    2025.pdf», «Счетов-фактур реестр.xlsx», «СФ 15.pdf»), «счёт на оплату»
    («Счёт на оплату 15.pdf», «Счет № 15.pdf», «Счета 2025.pdf»), «акт
    сверки» («Акт сверки взаиморасчетов 2025.pdf»), «УПД» («УПД 15.pdf»,
    «Универсальный передаточный документ 15.pdf»); '' — имя не начинается с
    заголовка учётного документа (служебные слова «Копия», «Скан», «Фото»,
    «Оригинал», «Дубликат» перед заголовком не мешают: «Копия счета-фактуры
    15.pdf» — «счёт-фактура»). Метка «имя (лист N)» отбрасывается. Вид
    документа не решает (его даёт primary_name_kind) — только называет."""
    return _accounting_title(name, anywhere=False)


def _accounting_title(name: str, anywhere: bool) -> str:
    """accounting_title; anywhere — заголовок и не в начале имени, после
    других слов («Реестр счетов-фактур 2025.pdf», «Оплата по счету на оплату
    15.pdf»): так называется документ, которому вид 'accounting' дало не
    начало имени, а другое правило (ai/analyzer.not_primary_kind — по виду
    classify_name или типу от ИИ). Служебные слова в начале имени («Копия
    счета на оплату 15.pdf») заголовок не прячут и без anywhere: их
    пропускает _name_head, и вид 'accounting' такому имени даёт сам
    primary_name_kind (волна ЗП-10, INT9-8; раньше докстринг ошибочно
    говорил, что этот вид даёт classify_name)."""
    base = str(name or "").split(" (лист")[0].strip()
    low = base.lower().replace("ё", "е")
    head = _name_head(low)
    if _invoice_abbr_head(low, head) and invoice_abbr_name(base):
        return "счёт-фактура"
    for rx, title in ((_TITLE_INVOICE_RE, "счёт-фактура"), (_SETTLEMENT_HEAD_RE, "акт сверки"),
                      (_TITLE_UPD_RE, "УПД"), (_TITLE_BILL_RE, "счёт на оплату")):
        if rx.match(head):
            return title
    if anywhere:
        for rx, title in ((_TITLE_INVOICE_RE, "счёт-фактура"), (_SETTLEMENT_HEAD_RE, "акт сверки"),
                          (_TITLE_BILL_RE, "счёт на оплату")):
            if rx.search(low):
                return title
    return ""


def accounting_mass_reason(name: str) -> str:
    """Честная причина, по которой масса движения отходов из бухгалтерского
    документа name не берётся: «счёт-фактура: масса движения — только через
    акт; заведите акт …» (заголовок — accounting_title, а у имени, которое
    classify_name уже назвало бухгалтерским документом, — и не в начале
    имени); '' — заголовка учётного документа в имени нет."""
    title = _accounting_title(name, anywhere=True)
    return f"{title}: {ACCOUNTING_MASS_ADVICE}" if title else ""


def _name_kind(file: str):
    """(kind, project, класс по имени) документа по имени файла — для правила
    движения (movement_source_problem) и масс ИИ-строки акта (settle_act_mass_
    candidates). Вид — primary_name_kind (волна ЗП-6 F:INT-6, волна ЗП-7
    INTAKE6-1/7: «Акт … к договору» — акт, «Акт сверки / Счёт-фактура … к
    договору» — бухгалтерский документ). Акт отбора / приёмки проб —
    лабораторный (act_sampling), нераспознанное имя с признаками лаборатории
    («Морф…», «КХА», «испытания») — lab."""
    from ecodoc.intake import classify
    base = str(file or "").split(" (лист")[0].strip()
    dc = classify.classify_name(base)
    kind, project = _primary_kind(base, dc), bool(getattr(dc, "project", False))
    low = base.lower().replace("ё", "е")
    if _SAMPLING_ACT_RE.search(low):
        kind, project = "act_sampling", False
    elif kind == "other" and _LAB_NAME_RE.search(low):
        kind = "lab"
    return kind, project, dc












STAT_OTHER_YEAR = "форма 2-ТП за другой год"
STAT_NO_YEAR = "год формы 2-ТП не определён"
_STAT_WASTE_FORMS = frozenset({"2tp-waste"})
_FORM_YEAR_TEXT_RES = (
    re.compile(r"(?<![а-яa-z])за\s+((?:19|20)\d{2})(?!\d)\s*(?:г\.?|год\w*)(?![а-яa-z])"),
    re.compile(r"отч[её]тн\w*\s+(?:год|период)\w*\s*[:\-–—]?\s*(?:за\s+)?((?:19|20)\d{2})(?!\d)"),
)
_FORM_YEAR_NAME_RE = re.compile(r"(?<![\d.])((?:19|20)\d{2})(?![\d])")


def _stat_waste_form(dc) -> bool:
    """Класс по имени — форма 2-ТП (отходы) или форма 2-ТП без разновидности
    (не 2-ТП (воздух) / (водхоз) / 4-ОС)."""
    forms = set(getattr(dc, "forms", None) or [])
    return not forms or bool(forms & _STAT_WASTE_FORMS)















_FORM_HEAD_UPPER_RE = re.compile(r"(?<![А-ЯЁа-яёA-Za-z])СВЕДЕНИЯ(?![А-ЯЁа-яёA-Za-z])")
_FORM_HEAD_SPAN = 300
_FORM_NO_SPAN = 60
























_FORM_HEAD_LINES = 150
_FORM_LEAD_RE = re.compile(r"[^\S\n]*(?:[|*•·«\"'№\d.)\-‐-―−][^\S\n]*)*")
_FORM_CELL_RE = re.compile(r"[|\t]")
_FORM_LABEL_RE = re.compile(
    r"(?:документ|наименовани\w*(?:\s+(?:документа|формы|отч[её]та))?|вид\s+(?:документа|отч[её]та|"
    r"отч[её]тности)|форма\s+отч[её]тности|отч[её]тн\w*\s+форма)[^\S\n]*:[^\S\n]*")
_OTHER_DOC_HEAD_RE = re.compile(
    r"журнал|отч[её]т\w*(?:\s+\S+){0,8}?\s+(?:пэк|производственн\w*\s+(?:экологическ|контрол))|"
    r"акт(?:а|ы)?(?![а-яa-z])|справк|договор|контракт|"
    r"протокол(?!\w*\s+(?:входн|форматн|логическ|контрол|проверк|при[её]м|обработк))|"
    r"паспорт|декларац|"
    r"программ\w*\s+(?:пэк|производственн)|сч[её]т(?![а-яa-z])|сч[её]т[\s-]*фактур|"
    r"упд(?![а-яa-z])|универсальн\w*\s+передаточн|"




    r"уч[её]т\w*\s+(?:движени|образовани|отход)|(?:сводн\w*\s+)?ведомост|"
    r"пояснительн\w*\s+записк|расч[её]т\w*\s+плат")








_FORM_MID_RE = re.compile(r"(?<![а-яa-z])форма(?![а-яa-z])")
_FORM_BLANK_GRAPH_RE = re.compile(
    r"сроки\s+пред(?:о)?ставления|пред(?:о)?ставляют|"
    r"код\s+формы(?:\s+по\s+окуд)?|по\s+окуд|окуд|код|"
    r"федеральное\s+статистическое\s+наблюдение|"
    r"конфиденциальность\s+гарантируется(?:\s+получателем\s+информации)?|"


    r"приказ\s+росстата(?:\s*:?\s*об\s+утверждении\s+формы)?"
    r"(?:[\s\d.,№_:-]*(?:о\s+внесении\s+изменений(?:\s*\(при\s+наличии\))?|от(?![а-яa-z])))*")
_FORM_BLANK_REST_RE = re.compile(r"[\s\d|:;,.№()*•·\-‐-―−/]*")



_FORM_UPPER_JUNK = 3





_FORM_MENTION_PREDICATE_RE = re.compile(
    r"(?<![а-яa-z])(?:представ(?:лен[аоы]?|ил[аи]?)|сдан[аоы]?|сдал[аи]?|направ(?:лен[аоы]?|ил[аи]?)|"
    r"принят[аоы]?|принял[аи]?|отправ(?:лен[аоы]?|ил[аи]?))(?![а-яa-z])")


def _blank_graphs_only(left: str) -> bool:
    """Слева от заголовка в строке — только графы бланка Росстата («Сроки
    предоставления», «Код формы по ОКУД 0609013», «ФЕДЕРАЛЬНОЕ СТАТИСТИЧЕСКОЕ
    НАБЛЮДЕНИЕ», «Конфиденциальность гарантируется», «Приказ Росстата») и
    знаки оформления, цифры кода; хотя бы одна графа."""
    rest, n = _FORM_BLANK_GRAPH_RE.subn(" ", left)
    return n > 0 and _FORM_BLANK_REST_RE.fullmatch(rest) is not None


def _form_head_starts(lines: list[str], orig: list[str] | None = None):
    """(позиция в склейке lines через «\\n», начало ли строки) — места, с
    которых может начинаться заголовок: начало строки и ячейки за «|» /
    табуляцией, после знаков оформления (_FORM_LEAD_RE) и подписи поля
    (_FORM_LABEL_RE); «форма» в середине строки за одними графами бланка
    (_blank_graphs_only) и «СВЕДЕНИЯ» прописными в исходной строке orig за
    мусором не длиннее _FORM_UPPER_JUNK знаков (волна ЗП-10)."""
    head = "\n".join(lines)
    pos = 0
    for i, ln in enumerate(lines):
        cuts = [(pos, True)] + [(pos + m.end(), False) for m in _FORM_CELL_RE.finditer(ln)]
        for at, line_start in cuts:
            p = _FORM_LEAD_RE.match(head, at).end()
            yield p, line_start
            lab = _FORM_LABEL_RE.match(head, p)
            if lab:
                yield lab.end(), False
        mids = [m.start() for m in _FORM_MID_RE.finditer(ln) if _blank_graphs_only(ln[:m.start()])]
        src = orig[i] if orig is not None and i < len(orig) else ""
        if len(src) == len(ln):
            mids += [m.start() for m in _FORM_HEAD_UPPER_RE.finditer(src)
                     if len(src[:m.start()].strip()) <= _FORM_UPPER_JUNK]
        for k in sorted(set(mids)):
            yield pos + k, False
        pos += len(ln) + 1


def _form_mention(head: str, end: int) -> bool:
    """Строка заголовка формы (от конца совпадения end до конца строки)
    продолжается сказуемым — упоминание формы, а не заголовок."""
    stop = head.find("\n", end)
    return _FORM_MENTION_PREDICATE_RE.search(head, end, len(head) if stop < 0 else stop) is not None


def stat_form_in_text(text: str) -> str:
    """Разновидность формы статистической отчётности по ЗАГОЛОВКУ в голове
    первого листа (правила заголовков intake.classify._STAT_TITLES: «Форма №
    2-ТП (отходы)», «Сведения об образовании, обработке … отходов», 2-ТП
    (воздух) / (водхоз), 4-ОС — с начала строки или ячейки, в первых
    _FORM_HEAD_LINES непустых строках, заголовок может быть перенесён на
    следующие строки; первое по тексту): 'waste' / 'air' / 'water' / '4os';
    '' — формы нет, она лишь упомянута в строке текста или раньше с начала
    строки стоит заголовок документа другого вида (журнал, отчёт ПЭК, акт,
    учёт отходов, ведомость, пояснительная записка, расчёт платы… — М7-17,
    INT9-7).

    Волна ЗП-10: заголовок «Форма № 2-ТП (…)», склеенный в строке с графами
    бланка Росстата слева («ФЕДЕРАЛЬНОЕ СТАТИСТИЧЕСКОЕ НАБЛЮДЕНИЕ Форма № 2-ТП
    (отходы)»), и «СВЕДЕНИЯ ОБ ОБРАЗОВАНИИ…» прописными за коротким мусором
    распознавания — заголовок (T9-5); строка заголовка, которая продолжается
    сказуемым («Форма № 2-ТП (отходы) за 2025 год представлена…»), —
    упоминание (INT9-7)."""
    from ecodoc.intake import classify
    orig = [ln for ln in str(text or "").splitlines() if ln.strip()][:_FORM_HEAD_LINES]
    lines = [ln.lower().replace("ё", "е") for ln in orig]
    head = "\n".join(lines)
    for p, line_start in _form_head_starts(lines, orig):
        for rx, variant in classify._STAT_TITLES:
            m = rx.match(head, p)
            if m and not _form_mention(head, m.end()):
                return variant
        if line_start and _OTHER_DOC_HEAD_RE.match(head, p):
            return ""
    return ""


def _form_year_info(file: str, text: str = "") -> tuple[int, str]:
    """(отчётный год формы, почему не определён) — правило form_year."""
    from ecodoc.intake import classify
    orig = str(text or "")
    low = orig.lower().replace("ё", "е")
    year_rx = _FORM_YEAR_TEXT_RES[0]



    anchors = [(m.start(), _FORM_HEAD_SPAN) for m in _FORM_HEAD_UPPER_RE.finditer(orig)]
    titles = [(m.start(), _FORM_NO_SPAN if low.startswith("форма", m.start()) else _FORM_HEAD_SPAN)
              for rx, _v in classify._STAT_TITLES for m in rx.finditer(low)]
    anchors += sorted(t for t in titles if t[1] == _FORM_NO_SPAN)
    anchors += sorted(t for t in titles if t[1] != _FORM_NO_SPAN)
    for pos, span in anchors:
        m = year_rx.search(low, pos, pos + span)
        if m:
            return int(m.group(1)), ""
    m = _FORM_YEAR_TEXT_RES[1].search(low)
    if m:
        return int(m.group(1)), ""

    years: list[int] = []
    for m in year_rx.finditer(low):
        if int(m.group(1)) not in years:
            years.append(int(m.group(1)))
    base = str(file or "").split(" (лист")[0]
    names = {int(y) for y in _FORM_YEAR_NAME_RE.findall(base)}
    ny = names.pop() if len(names) == 1 else 0
    if len(years) == 1:
        return years[0], ""
    if len(years) > 1:
        if ny in years:
            return ny, ""
        seen = ", ".join(str(y) for y in years)
        return 0, (f"в тексте формы разные годы ({seen}), заголовка формы с годом нет, "
                   + (f"год в имени файла ({ny}) с ними не сходится" if ny else "в имени файла года нет"))
    return ny, ""


def form_year(file: str, text: str = "") -> int:
    """Отчётный год формы статистической отчётности: из заголовка формы в тексте
    («СВЕДЕНИЯ … за 2026 г.», «Форма № 2-ТП (отходы) за 2026 г.», «отчётный год
    2026»); заголовка нет — единственный год «за ГГГГ год» текста (главнее
    имени); в тексте разные годы — год имени файла, если он среди них; иначе
    год в имени файла (один год 19xx/20xx, не часть даты); 0 — не определён."""
    return _form_year_info(file, text)[0]


def _stat_year_problem(file: str, base_year, text: str = "") -> str:
    """'' — форма 2-ТП (отходы) того же отчётного года, что база; иначе причина
    (STAT_OTHER_YEAR / STAT_NO_YEAR)."""
    fy, why = _form_year_info(file, text)
    try:
        by = int(base_year or 0)
    except (TypeError, ValueError):
        by = 0
    if fy and by:
        if fy == by:
            return ""
        return (f"{STAT_OTHER_YEAR} ({fy}; отчётный год базы — {by}): движение отходов "
                f"берётся из формы того же года, актов и журналов")
    if not by:
        return (f"{STAT_NO_YEAR}: не задан отчётный год базы — сверить год формы "
                f"не с чем")
    if why:
        return f"{STAT_NO_YEAR}: {why}"
    return f"{STAT_NO_YEAR}: года нет ни в тексте формы, ни в имени файла"


def _stat_text_variant(kind: str, dc, text: str) -> str:
    """Разновидность формы по тексту (stat_form_in_text), когда вид по имени её
    не дал: имя не распознано ('other') или форма без разновидности. '' —
    решает имя, как прежде."""
    if not text:
        return ""
    if kind == "other" or (kind == "stat_report" and not (getattr(dc, "forms", None) or [])):
        return stat_form_in_text(text)
    return ""


def movement_source_problem(file: str, base_year=None, text: str = "") -> str:
    """Почему из документа file НЕЛЬЗЯ брать массы движения отходов (образовано,
    передано, утилизировано, обезврежено, размещено, остаток) — '' если можно.
    То же правило, что ai/analyzer.movement_source_problem без типа от ИИ:
    факт за период — только из учётных документов (акт, справка, журнал, отчёт
    ПЭК, декларация; вид не распознан — учётный).

    Волна ЗП-6: акт с «договор» в имени — акт (F:INT-6, _name_kind); форма
    2-ТП (отходы) — учётная, если её отчётный год равен base_year — отчётному
    году базы (Q-2; text — текст формы, его год главнее года в имени); вид
    документа в причине — по-русски (kind_label, H-R3).

    Волна ЗП-7 (В-073): имя не распознано или форма без разновидности — форма
    узнаётся по тексту первых листов (stat_form_in_text): 2-ТП (отходы) —
    сверка года, другие формы — не учётные; вид по имени — primary_name_kind."""
    kind, project, dc = _name_kind(file)
    if project:
        return MOVEMENT_PROJECT_REASON
    if kind in _LAB_KINDS:
        return MOVEMENT_LAB_REASON
    variant = _stat_text_variant(kind, dc, text)
    if variant == "waste":
        return _stat_year_problem(file, base_year, text)
    if variant:
        from ecodoc.intake import classify
        return (f"{MOVEMENT_ACCOUNTING_REASON} (документ вида "
                f"«{classify._STAT_VARIANTS[variant].doc_type}»)")
    if kind == "stat_report" and _stat_waste_form(dc):
        return _stat_year_problem(file, base_year, text)
    if kind not in _MOVEMENT_KINDS:
        return accounting_movement_reason(file) if kind == "accounting" else \
            f"{MOVEMENT_ACCOUNTING_REASON} (документ вида «{_kind_name(kind, dc)}»)"
    return ""


def _kind_name(kind: str, dc) -> str:
    """Название вида для причины: класса classify_name, если вид его, иначе
    kind_label."""
    return dc.doc_type if getattr(dc, "kind", "") == kind else kind_label(kind)


def accounting_movement_reason(file: str) -> str:
    """Причина правила движения отходов для бухгалтерского документа по имени
    (вид 'accounting', волна ЗП-9 REV7-INT-1): вид — фактическим заголовком
    документа («бухгалтерский документ: счёт-фактура»), а не названием вида
    классификатора «… без данных об отходах» (в счёте-фактуре код ФККО и масса
    бывают), и что делать — «счёт-фактура: масса движения — только через акт;
    заведите акт» (accounting_mass_reason). Заголовка в имени нет — название
    вида классификатора, как прежде."""
    title = _accounting_title(file, anywhere=True)
    if not title:
        from ecodoc.intake import classify
        base = str(file or "").split(" (лист")[0].strip()
        return (f"{MOVEMENT_ACCOUNTING_REASON} (документ вида "
                f"«{_kind_name('accounting', classify.classify_name(base))}»)")
    return (f"{MOVEMENT_ACCOUNTING_REASON} (документ вида «бухгалтерский документ: {title}») — "
            f"{accounting_mass_reason(file)}")


def _base_year(ctx) -> int:
    """Отчётный год базы (ctx.period.year); 0 — не задан."""
    try:
        return int(getattr(getattr(ctx, "period", None), "year", 0) or 0)
    except (TypeError, ValueError):
        return 0





_DOC_TEXT_CACHE: dict = {}
_DOC_TEXT_CACHE_MAX = 256


def _doc_text(c, pages: int = 2) -> str:
    """Текст первых листов документа кандидата из кэша текста площадки
    (intake.textcache по sha1 документа; папку площадки кандидату ставит
    candidates.Store) — '' если папки, sha1 или кэша нет."""
    from ecodoc.intake.candidates import site_of
    site, sha = site_of(c), str(getattr(c, "doc", "") or "")
    if not site or not sha:
        return ""
    try:
        from ecodoc.intake import textcache
        path = textcache.path_for(site, sha)
        if not path.exists():
            return ""
        key = (str(path), path.stat().st_mtime_ns, pages)
        if key in _DOC_TEXT_CACHE:
            return _DOC_TEXT_CACHE[key]
        doc = textcache.load(site, sha)
        text = "\n".join(str(p or "") for p in list(getattr(doc, "pages", None) or [])[:pages]) \
            if doc is not None else ""
        if len(_DOC_TEXT_CACHE) >= _DOC_TEXT_CACHE_MAX:
            _DOC_TEXT_CACHE.clear()
        _DOC_TEXT_CACHE[key] = text
        return text
    except Exception:
        return ""


def _cand_movement_problem(c, base_year=0) -> str:
    """movement_source_problem для кандидата: год базы и текст первых листов
    из кэша текста — у формы 2-ТП (её год главнее года в имени файла) и у
    документа, вид которого по имени не распознан: форму 2-ТП узнают по тексту
    (В-073, волна ЗП-7)."""
    text = ""
    if _name_kind(c.file)[0] in ("stat_report", "other"):
        text = _doc_text(c)
    return movement_source_problem(c.file, base_year=base_year, text=text)


def _movement_problem(store_or_cands, key: str, ids, base_year=0) -> str:
    """Причина, по которой масса движения отхода (wastes[…].<_WASTE_MOVEMENT_ATTRS>)
    выбранного значения не автоприменяется: ни один кандидат этого значения
    не из учётного документа (movement_source_problem; base_year — отчётный
    год базы для формы 2-ТП); '' — ключ не такой или хоть один кандидат — из
    учётного документа (акт, журнал…)."""
    coll, _sel, attr = parse_key(key)
    if coll != "wastes" or attr not in _WASTE_MOVEMENT_ATTRS:
        return ""
    if isinstance(store_or_cands, dict):
        cands = [store_or_cands.get(cid) for cid in ids or []]
    else:
        cands = [store_or_cands.by_id(cid) for cid in ids or []]
    cands = [c for c in cands if c is not None]
    if not cands:
        return ""
    whys = [_cand_movement_problem(c, base_year) for c in cands]
    if any(not w for w in whys):
        return ""
    return whys[0]























def _act_mass_name(ctx, c, fkko: str, attr: str) -> str:
    """Наименование отхода ИИ-строки кандидата: из подписи «отход <имя>: <поле>»
    (её ставит ai/analyzer._collect), иначе — позиции базы с тем же кодом."""
    m = re.match(rf"^\s*отход\s+(.+?):\s*{re.escape(attr)}\s*$", str(c.label or ""))
    name = m.group(1).strip() if m else ""
    if name and re.sub(r"\D", "", name) != fkko:
        return name
    from ecodoc.core.waste_agg import norm_fkko
    flow = next((w for w in (getattr(ctx, "wastes", None) or [])
                 if norm_fkko(getattr(w, "fkko_code", "")) == fkko), None)
    return str(getattr(flow, "name", "") or "")


def act_mass_reason(ctx, c) -> str:
    """Почему масса движения отхода кандидата ИИ из документа-акта в движение не
    пишется — причина нового приёма (ai/analyzer._act_waste_reason) по записям
    акта этого файла в базе ctx."""
    from ecodoc.ai import analyzer
    _coll, sel, attr = parse_key(c.key)
    fkko = re.sub(r"\D", "", str(sel.get("fkko") or ""))
    codes = analyzer._file_act_codes(ctx, {}, c.file)
    return analyzer._act_waste_reason(codes, fkko, _act_mass_name(ctx, c, fkko, attr))


def _act_mass_rejected(reason: str) -> bool:
    """Отказ «масса акта» (причина analyzer._act_waste_reason)."""
    from ecodoc.ai import analyzer
    r = str(reason or "")
    return r in (analyzer.ACT_WASTE_VIA_ACTS, analyzer.ACT_WASTE_NOT_PARSED) \
        or r.startswith(analyzer.ACT_WASTE_NOT_IN_ACT_HEAD)





_ACT_CONTAINER_KINDS = frozenset({"contract", "accounting"})


def settle_act_mass_candidates(cands: list[Candidate], ctx=None) -> int:
    """H-7: «новый» кандидат ИИ поля движения отхода (wastes[…].<_WASTE_
    MOVEMENT_ATTRS>) из документа-акта → «отклонён» с причиной нового приёма
    по записям акта файла в базе (act_mass_reason); у уже отклонённого так
    кандидата причина сверяется с базой заново. Без базы (ctx None) сверять
    не с чем — кандидаты не трогаются. Отметка отсутствия словом («не
    образуется», «отсутствует», «нет»; candidates.is_absence_mark) — не масса:
    не отклоняется, прежний такой отказ снимается (SEAM6-2, волна ЗП-7);
    прочерк — пустая графа, как цифра «0»: отказ причиной акта (М7-20, волна
    ЗП-9). Договор / бухгалтерский
    документ по имени — так же, если из файла разобран акт (записи акта
    файла в базе); нет — прежний отказ «масса акта» снимается (ревью ЗП-7).
    → число отклонённых."""
    if ctx is None or not hasattr(ctx, "waste_acts"):
        return 0
    n = 0
    for c in cands:
        if (c.method or "ai") != "ai" or not c.file:
            continue
        coll, _sel, attr = parse_key(c.key)
        if coll != "wastes" or attr not in _WASTE_MOVEMENT_ATTRS:
            continue
        if is_absence_mark(c.value, dash=False):








            if c.state == REJECTED and _act_mass_rejected(c.reason):
                c.state, c.reason = NEW, ""
            continue
        kind = _name_kind(c.file)[0]
        if kind in _ACT_CONTAINER_KINDS:








            from ecodoc.ai import analyzer
            if analyzer._file_act_codes(ctx, {}, c.file):
                if c.state == NEW:
                    c.state, c.reason = REJECTED, act_mass_reason(ctx, c)
                    n += 1
                elif c.state == REJECTED and _act_mass_rejected(c.reason):
                    c.reason = act_mass_reason(ctx, c)
            elif c.state == REJECTED and _act_mass_rejected(c.reason):
                c.state, c.reason = NEW, ""
            continue
        if c.state == NEW and kind == "act":
            c.state, c.reason = REJECTED, act_mass_reason(ctx, c)
            n += 1
        elif c.state == REJECTED and _act_mass_rejected(c.reason):
            c.reason = act_mass_reason(ctx, c)
    return n


def _new_record_reason(reason: str) -> bool:
    return str(reason or "").startswith(NEW_RECORD_REFUSED)









USER_ZERO_REJECT = "решение пользователя: выбран 0, позиция не заведена"
ZERO_CHOSEN = "позиция не заведена: выбран 0; прочие значения отклонены"
USER_ZERO_HINT = ("ранее выбран 0 — позиция не заведена; документ даёт другое значение — "
                  "подтвердите")


def _nonzero_sibling(cands: list[Candidate], c: Candidate) -> bool:
    """Есть ли у поля кандидата другой (не отклонённый) кандидат с ненулевым
    числом: тогда «0» — сторона расхождения документов, а не пустое значение;
    вопрос остаётся пользователю (молча брать ненулевое нельзя)."""
    for o in cands:
        if o is c or o.key != c.key or o.state == REJECTED:
            continue
        num = _number(o.value, parse_key(o.key)[2])
        if num is not None and num != 0:
            return True
    return False


def settle_value_candidates(cands: list[Candidate], ctx=None) -> int:
    """Х-240 (волна ЗП-4): «новый» кандидат числового поля (масса, класс,
    год…), в значении которого нет числа, — «отклонён» с причиной «значение не
    число: «…»» (candidates.value_problem): записать его нельзя, и в «Найденных
    данных» он не группа с кнопкой «Взять», а отклонённое с причиной (отчёт
    приёма: «отклонено: значение не число…»). Объект Б, ЭКОДОК-7: масса
    сброса «пищевые отходы» = «пищевые отходы сдаются в мусорные машины».

    Ревью ЗП-4 (с ctx): записи по ключу в базе нет, а новую по этому значению
    write не заведёт (candidates.new_record_problem: нулевое значение; позиция,
    которую не пускает санитар, — «пищевые отходы» как сброс) — тоже «отклонён»
    с причиной «позиция в базу не заводится: …». «0» при ненулевом кандидате
    того же поля из другого документа — не отклоняется (расхождение спрашивается).
    Обратно: запись появилась в базе — такой отказ снимается, кандидат снова
    «новый» (как у settle_act_candidates).
    Решения пользователя (принято / ввод) не трогаются. → число отклонённых.

    Волна ЗП-5 (CAND-2): слово отсутствия у массы («не образуется», «нет»,
    прочерк) — не «не число», а ноль (candidates._word_number): дальше оно
    идёт правилами нуля выше; «не число» — единица без числа («т»), пусто,
    заглушка.

    Ревью ЗП-5 (CAND-1/CAND-2, второй заход): правило «ноль против ненулевого
    — вопрос» не зависит от порядка приёмов. «0» («не образуется») пришёл
    прошлым приёмом и «отклонён: позиция в базу не заводится: нулевое
    значение» (соседа тогда не было), а этот приём принёс «0,052» другого
    документа — отказ снимается, «0» снова «новый», группа — расхождение, а
    не одиночное 0,052 для автоприёма. «0» решается после прочих кандидатов
    (их судьба от нулей не зависит) — порядок кандидатов в хранилище не
    влияет. Решение пользователя не задето: после выбора «0» прочие значения
    «отклонены» (USER_ZERO_REJECT) и соседом не считаются."""
    n = 0
    zeros: list[Candidate] = []


    by = _base_year(ctx) or None
    for c in cands:
        if c.state == REJECTED and ctx is not None and _new_record_reason(c.reason):
            if has_record(ctx, c.key):
                c.state, c.reason = NEW, ""
            elif c.reason == ZERO_NEW_RECORD:
                zeros.append(c)
            continue
        if c.state == REJECTED and str(c.reason or "").startswith((NOT_A_NUMBER, OTHER_YEAR_VALUE)) \
                and not value_problem(c.key, c.value, base_year=by):




            c.state, c.reason = NEW, ""
        if c.state != NEW:
            continue
        why = value_problem(c.key, c.value, base_year=by)
        if not why and ctx is not None:
            why = new_record_problem(ctx, c.key, c.value)
            if why == ZERO_NEW_RECORD:
                zeros.append(c)
                continue
        if why:
            c.state, c.reason = REJECTED, why
            n += 1



    for c in zeros:
        if _nonzero_sibling(cands, c):
            if c.state == REJECTED:
                c.state, c.reason = NEW, ""
        elif c.state == NEW:
            c.state, c.reason = REJECTED, ZERO_NEW_RECORD
            n += 1
    return n


def why_not_taken(ctx, store, key: str, value=None) -> str:
    """Причина для кнопки «Взять», когда decide вернул False: акта кандидата в
    базе нет (Х-53б); значение не число или по нему позиция в базу не
    заводится (Х-240) — причина «отклонён» у кандидата поля (decide её
    записывает), а с value — по самому значению. '' — причина не в этом.
    CAND-1 (волна ЗП-5): пользователь выбрал «0» по позиции без записи, и
    прочие значения поля отклонены его решением — ZERO_CHOSEN («позиция не
    заведена: выбран 0; прочие значения отклонены»)."""
    cands = [c for c in store.items if c.key == key]
    for c in cands:
        if c.state == REJECTED and _act_absent_reason(c.reason):
            return c.reason
    if any(c.state == REJECTED and c.reason == USER_ZERO_REJECT for c in cands):

        num = None if value is None else _number(value, parse_key(key)[2])
        if value is None or (num is not None and num == 0):
            return ZERO_CHOSEN
    if value is not None:
        why = value_problem(key, value) or new_record_problem(ctx, key, value)
        if why:
            return why
    for test in (_new_record_reason, lambda r: str(r or "").startswith(NOT_A_NUMBER)):
        for c in cands:
            if c.state == REJECTED and test(c.reason):
                return c.reason
    return act_candidate_problem(ctx, key, next((c.file for c in cands if c.file), ""))


def _plain(value) -> str:
    """Значение базы для показа: Decimal — обычной записью, без экспоненты
    («3.5E+2» → «350»; хвостовые нули как в базе — «350.00»). Х-53г."""
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)









_QUANTITY_ATTRS = frozenset(_MASS_ATTRS | {
    "used", "neutralized", "accumulated_start", "accumulated_end",
    "accumulated_start_nakopl", "accumulated_end_nakopl", "density",
    "g_s", "g_s_fact", "g_s_norm", "t_year", "volume", "consumption"})
_REQUISITE_ATTRS = frozenset({"inn", "kpp", "ogrn", "ogrnip", "okpo", "oktmo", "okved", "okato", "bik",
                              "account", "corr_account", "phone", "email", "number", "code", "fkko_code",
                              "year", "quarter", "hazard_class", "region_code", "cadastral", "date"})
_QUANTITY_UNIT_RE = re.compile(r"^\s*(?:т|тн|тонн\w*|кг|kg|килограмм\w*|г|мг|t|м\s*[3³]|куб\w*|л|литр\w*|"
                               r"т/год|т/г|г/с|кг/ч|м\s*[3³]\s*/\s*(?:год|сут\w*|ч|час))\.?\s*$", re.I)


def _quantity_field(attr: str, items: list[Candidate]) -> bool:
    """Поле количества (масса, объём, расход, выброс): ключ из _QUANTITY_ATTRS
    или единица количества у кандидата поля (_QUANTITY_UNIT_RE); реквизит
    (_REQUISITE_ATTRS) — никогда."""
    if attr in _REQUISITE_ATTRS:
        return False
    if attr in _QUANTITY_ATTRS:
        return True
    return any(_QUANTITY_UNIT_RE.match(str(getattr(c, "unit", "") or "")) for c in items)


def waste_manual_zero(ctx, code, name, attr: str, pos: int = 0) -> bool:
    """Решение по строке движения не должно блокировать другую строку того же кода."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.intake.insight import _waste_value_user_confirmed
    return _waste_value_user_confirmed(ctx, norm_fkko(code), attr, Decimal(0), pos, name)


def _manual_empty(ctx, key: str) -> str:
    """Кандидат не заменяет вручную очищенный реквизит или явный ноль."""
    if ctx is None:
        return ""
    coll, sel, attr = parse_key(key)
    if key == SITE_ADDRESS_KEY:
        if ctx.objects or ctx.provenance.get(key):
            return "Проверьте адрес площадки по карточке и подтвердите выбор."
    if coll == "waste_acts":
        from ecodoc.core.act_decisions import protected
        if protected(ctx, key.rsplit(".", 1)[0]):
            return "акт исправлен пользователем — подтвердите замену по документу"
    if coll == "organization":
        from ecodoc.core.workspace import org_field_cleared
        if org_field_cleared(ctx, attr):
            return "поле очищено пользователем — подтвердите заполнение по документу"
    if coll not in ("wastes", "pollutants"):
        return ""
    from ecodoc.intake.candidates import _find_record
    row = _find_record(ctx, coll, sel)
    if row is None or getattr(row, attr, None):
        return ""
    if coll == "wastes":
        held = waste_manual_zero(ctx, row.fkko_code, row.name, attr)
    else:
        from ecodoc.core.sanitize_sources import air_zero_hold
        held = sel.get("medium", "air") == "air" and air_zero_hold(ctx, row.code, row.name, attr)
    return "пользователь указал 0 — подтвердите замену по документу" if held else ""


def was_user_value(ctx, key: str) -> bool:
    """При удалении файла не откатывать явно принятые или введённые значения."""
    from ecodoc.intake.candidates import _find_record
    coll, sel, attr = parse_key(key)
    if _manual_empty(ctx, key):
        return True
    if coll == "organization":
        from ecodoc.parsers.extractor import user_entered
        return _user_org_choice(ctx, attr) or bool(user_entered(ctx, attr))
    if coll == "wastes":
        from ecodoc.core.waste_agg import norm_fkko
        from ecodoc.intake.insight import _waste_field_by_user

        row = _find_record(ctx, coll, sel)
        return row is not None and _waste_field_by_user(
            ctx, (), norm_fkko(row.fkko_code), attr, 0, row.name)
    if coll == "pollutants" and sel.get("medium", "air") == "air":
        from ecodoc.core.sanitize_sources import mass_provenance
        row = _find_record(ctx, coll, sel)
        if row is not None and _is_user_prov(mass_provenance(ctx, row.code, attr, row.name)[1]):
            return True
    return _is_user_prov((getattr(ctx, "provenance", None) or {}).get(key))


def _note_mass_choice(ctx, key: str, value, rec: dict) -> None:
    """Положительное решение снимает прежний запрет автозаполнения нуля."""
    coll, sel, attr = parse_key(key)
    if coll == "wastes" and _number(value, attr) == 0:
        rec["value"] = "0"
    if coll == "pollutants" and sel.get("medium", "air") == "air":
        from ecodoc.core.sanitize_sources import note_air_zero
        from ecodoc.intake.candidates import _find_record
        row = _find_record(ctx, coll, sel)
        if row is not None:
            note_air_zero(ctx, row, attr, not getattr(row, attr, None))


def group(cands: list[Candidate], ctx=None) -> list[Group]:
    """Свести кандидатов по полю и определить, что спрашивать у пользователя.
    Кандидаты полей акта, которого в базе нет, перед сведением получают отказ
    программы с причиной (settle_act_candidates) и в группы не идут; так же —
    числового поля с нечисловым значением и значение, по которому позиция в
    базу не заводится (settle_value_candidates, Х-240).

    Волна ЗП-5: масса движения отхода только из проектного / лабораторного /
    неучётного документа — вопрос (CONFIRM) с причиной ИИ-пути в hint (П4-4,
    movement_source_problem); поле, по которому пользователь выбрал «0»
    (позиция не заведена), с новым ненулевым значением — вопрос (CAND-1).

    Волна ЗП-6: «новый» кандидат ИИ массы движения из документа-акта —
    «отклонён» с причиной нового приёма по записям акта файла в базе (H-7,
    settle_act_mass_candidates); форма 2-ТП (отходы) отчётного года базы —
    учётный документ (Q-2, movement_source_problem с годом базы и текстом
    формы)."""
    settle_act_candidates(cands, ctx)
    settle_act_mass_candidates(cands, ctx)
    settle_value_candidates(cands, ctx)
    settle_act_mass_candidates(cands, ctx)

    user_zero = {c.key for c in cands if c.state == REJECTED and c.reason == USER_ZERO_REJECT}
    by_key: dict[str, list[Candidate]] = {}
    for c in cands:
        if c.state in (REJECTED,):
            continue
        by_key.setdefault(c.key, []).append(c)

    from ecodoc.core.waste_exclude import excluded_codes
    excluded = excluded_codes(ctx)
    out: list[Group] = []
    for key, items in by_key.items():
        coll, sel, attr = parse_key(key)
        if excluded and coll in ("wastes", "waste_acts"):
            from ecodoc.core.waste_agg import norm_fkko
            if norm_fkko(sel.get("fkko")) in excluded:
                continue
        vals: dict[str, dict] = {}
        for c in items:
            value = to_tonnes(c.value, c.unit) if attr in _MASS_ATTRS else c.value
            norm = _norm_value(key, value)
            v = vals.setdefault(norm, {"value": value, "norm": norm, "ids": [],
                                       "docs": [], "pages": []})
            v["ids"].append(c.id)
            if c.file and c.file not in v["docs"]:
                v["docs"].append(c.file)
            if c.page:
                v["pages"].append({"doc": c.doc, "page": c.page, "file": c.file,
                                   "quote": c.quote})
        g = Group(key=key, label=items[0].label or key,
                  values=sorted(vals.values(), key=lambda v: -len(v["docs"])))
        if ctx is not None:
            cur = read(ctx, key)
            g.current = "" if _is_blank(cur) else _plain(cur)
        if len(g.values) == 1:
            g.status = AGREE if len(g.values[0]["docs"]) > 1 else SINGLE
        else:
            g.status = CONFLICT
            nums = [_as_decimal(v["value"]) for v in g.values]
            if _quantity_field(attr, items) and all(n is not None and n != 0 for n in nums):
                ratio = max(nums) / min(nums)
                if ratio in (Decimal(1000), Decimal(1)) or \
                   abs(ratio - Decimal(1000)) < Decimal("0.01"):
                    g.status = UNIT_DOUBT
                    g.hint = "значения отличаются в 1000 раз — похоже, кг против тонн"
                elif abs(ratio - 1) <= Decimal("0.005"):
                    g.hint = "расхождение меньше 0,5 % — возможно, округление"

        if g.current and g.status in (SINGLE, AGREE) and \
                _norm_value(key, g.current) != g.values[0]["norm"]:
            g.status = CONFLICT
            g.hint = g.hint or "в базе уже есть другое значение"
        if _is_critical(key) and g.status in (SINGLE, AGREE):
            g.hint = g.hint or "ключевой реквизит — подтвердите вручную"
        if attr in _MASS_ATTRS and g.status in (SINGLE, AGREE) and not g.current:


            by_id = {c.id: c for c in items}
            if not any(_evidence(by_id.get(cid)) for cid in g.values[0]["ids"]):
                g.status = CONFIRM
                g.hint = g.hint or MASS_NO_QUOTE_HINT
        if g.status in (SINGLE, AGREE) and not g.current:


            why = _movement_problem({c.id: c for c in items}, key, g.values[0]["ids"],
                                    base_year=_base_year(ctx))
            if why:
                g.status = CONFIRM
                g.hint = g.hint or why + MOVEMENT_AUTO_SUFFIX
        if key in user_zero and not g.current and any(
                (_number(v["value"], attr) or 0) != 0 for v in g.values):



            if g.status in (SINGLE, AGREE):
                g.status = CONFLICT
            g.hint = g.hint or USER_ZERO_HINT
        held = _manual_empty(ctx, key) if not g.current else ""
        if held and any(v["norm"] not in ("", "0") for v in g.values):
            if g.status in (SINGLE, AGREE):
                g.status = CONFIRM
            g.hint = held + ("; " + g.hint if g.hint else "")
        out.append(g)
    out.sort(key=lambda g: (not g.is_question, g.label))
    return out


def _note_org_source(ctx, store, attr: str, picked: dict, before=None) -> None:
    """ЭКО.DOC."""
    prov = getattr(ctx, "provenance", None)
    if not isinstance(prov, dict):
        return
    if _user_org_choice(ctx, attr, before):
        return
    cands = [c for c in (store.by_id(cid) for cid in picked.get("ids") or []) if c is not None]
    c = next((x for x in cands if x.file), None)
    file = c.file if c is not None else next(iter(picked.get("docs") or []), "")
    if not file:
        return
    if c is not None and c.method == "regex":
        prov[attr] = file
    else:
        prov[attr] = {"src": file, "quote": (c.quote if c is not None else ""), "by": "ai",
                      "page": int(c.page or 0) if c is not None else 0, "via": "candidate"}











_USER_SRC_PREFIXES = ("введено пользователем", "введено вручную")
MANUAL_SRC = "введено вручную"


def _org_attr(key: str) -> str:
    """Имя поля карточки организации по ключу кандидата («organization.kpp» →
    «kpp»); «» — ключ не организации."""
    coll, _sel, attr = parse_key(str(key or ""))
    return attr if coll == "organization" and attr else ""


def _card_update_reason() -> tuple[str, ...]:
    """Начала причины кандидата, принятого программой (Х-212): по карточке
    реквизитов и по выписке ЕГРЮЛ своей организации
    (parsers/extractor.PROGRAM_UPDATE_REASONS) — для str.startswith."""
    try:
        from ecodoc.parsers.extractor import PROGRAM_UPDATE_REASONS
        return tuple(PROGRAM_UPDATE_REASONS)
    except Exception:
        return ("обновлено по карточке реквизитов", "обновлено по выписке")


def _prov_src(rec) -> str:
    """Имя файла-источника записи provenance: строка или {'src': …}."""
    if isinstance(rec, dict):
        return str(rec.get("src") or "")
    return str(rec or "")


def _is_user_prov(rec) -> bool:
    """Запись источника — выбор или ввод пользователя: by user / user-accepted
    либо источник «введено пользователем …» / «введено вручную» (запись
    core/workspace.record_org_evidence, старые базы) — как extractor._user_how."""
    if isinstance(rec, dict) and str(rec.get("by") or "").strip().lower() in (
            PROV_BY_USER, PROV_BY_USER_ACCEPTED):
        return True
    return _prov_src(rec).strip().lower().replace("ё", "е").startswith(_USER_SRC_PREFIXES)


def _user_org_choice(ctx, attr: str, before=None) -> bool:
    """В ctx.provenance[attr] — запись пользователя о НЫНЕШНЕМ значении поля
    карточки организации. Запись со значением ("value", decide / manual) —
    пока поле равно ему; без значения (вкладка ОРГАНИЗАЦИЯ) — пока поле не
    перезаписано из пустого: before — значение до записи (None — неизвестно).
    Автоприём пишет только в пустое поле, и пользовательская запись при пустом
    поле — о значении, которого уже нет: источником становится документ."""
    prov = getattr(ctx, "provenance", None)
    rec = prov.get(attr) if isinstance(prov, dict) else None
    if not _is_user_prov(rec):
        return False
    key = f"organization.{attr}"
    cur = _norm_value(key, getattr(getattr(ctx, "organization", None), attr, "") or "")
    if isinstance(rec, dict) and "value" in rec:
        return _norm_value(key, rec.get("value")) == cur
    if before is None:
        return True
    return not _is_blank(before) and _norm_value(key, before) == cur


def _note_org_user(ctx, attr: str, rec: dict) -> None:
    """ctx.provenance[attr] = запись пользователя (Х-211) со значением поля."""
    if not isinstance(getattr(ctx, "provenance", None), dict):
        ctx.provenance = {}
    rec = dict(rec, value=str(getattr(ctx.organization, attr, "") or ""))
    ctx.provenance[attr] = rec


def _prior_state(c, prior=None) -> tuple[str, str]:
    """(состояние, причина) кандидата ДО решения пользователя: prior — снимок
    {id: (состояние, причина)}, снятый decide до смены состояний; без снимка
    (или кандидата в нём) — нынешние."""
    got = (prior or {}).get(c.id)
    return got if got is not None else (c.state, str(c.reason or ""))


def _program_rejected(c, prior=None) -> bool:
    """Кандидат был отклонён ПРОГРАММОЙ до решения пользователя: REJECTED с
    причиной (реквизит чужой стороны — «стоит рядом с чужим ИНН …», цитата не
    найдена, проектная масса, акта нет …). В окне «Найденных данных» его не
    было (group сводит только неотклонённых), и источником выбора он не
    становится: decide к этому моменту уже перевёл всех кандидатов выбранного
    значения в ACCEPTED, и без снимка источником поля оказывался документ, где
    значение стоит у чужого ИНН (ревью Х-211 № 1: страж — блокирующее
    «чужое», в сомнениях — документ, которого пользователь не выбирал)."""
    state, reason = _prior_state(c, prior)
    return state == REJECTED and bool(str(reason or "").strip())


def _org_choice_record(ctx, store, key: str, ids, before, prior=None) -> dict:
    """Источник реквизита, выбранного пользователем в «Найденных данных»
    (decide): файл, лист и цитата кандидата выбранного значения. Кандидаты,
    отклонённые программой до решения (_program_rejected; prior — снимок
    состояний до decide), не берутся вовсе — даже из документа прежнего
    источника. Из остальных главнее показанные окном (до решения не
    отклонённые), затем отклонённые раньше самим пользователем; внутри —
    кандидат из документа, уже записанного источником поля (страж реквизитов
    сверял значение с ним), затем с цитатой / разбором текста, затем любой с
    файлом; ручной ввод — последним. Кандидата нет, а значение поля выбором не
    изменилось («оставить адрес карточки») — прежний документ-источник;
    прежняя запись — тоже пользователя: она и остаётся. Кандидата нет, а
    значение изменилось — источник пуст (не выдумывается)."""
    attr = parse_key(key)[2]
    norm = _norm_value(key, getattr(ctx.organization, attr, "") or "")
    old = ctx.provenance.get(attr) if isinstance(getattr(ctx, "provenance", None), dict) else None
    old_src = _prov_src(old)
    cands = [c for c in (store.by_id(cid) for cid in ids or []) if c is not None and c.file
             and _cand_norm(key, c) == norm and not _program_rejected(c, prior)]
    docs = [c for c in cands if c.method != MANUAL]
    shown = [c for c in docs if _prior_state(c, prior)[0] != REJECTED]
    c = None
    for tier in (shown, docs):
        c = (next((x for x in tier if old_src and x.file == old_src), None)
             or next((x for x in tier if _evidence(x)), None)
             or next(iter(tier), None))
        if c is not None:
            break
    c = c or next(iter(cands), None)
    if c is not None and c.method == MANUAL:

        return {"src": c.file or MANUAL_SRC, "page": 0, "quote": "", "by": PROV_BY_USER,
                "via": PROV_VIA_MANUAL}
    if c is not None:
        return {"src": c.file, "page": int(c.page or 0), "quote": str(c.quote or "")[:QUOTE_LIMIT],
                "by": PROV_BY_USER_ACCEPTED, "via": PROV_VIA_CANDIDATE}
    unchanged = not _is_blank(before) and _norm_value(key, before) == norm
    if unchanged and _is_user_prov(old):
        return dict(old) if isinstance(old, dict) else {
            "src": old_src, "page": 0, "quote": "", "by": PROV_BY_USER, "via": PROV_VIA_MANUAL}
    page, quote = 0, ""
    if unchanged and isinstance(old, dict):
        try:
            page = int(old.get("page") or 0)
        except (TypeError, ValueError):
            page = 0
        quote = str(old.get("quote") or "")[:QUOTE_LIMIT]
    return {"src": old_src if unchanged else "", "page": page, "quote": quote,
            "by": PROV_BY_USER_ACCEPTED, "via": PROV_VIA_CANDIDATE}













PROV_BY_AI, PROV_BY_REGEX, PROV_BY_USER_ACCEPTED, PROV_BY_USER = "ai", "regex", "user-accepted", "user"
PROV_VIA_CANDIDATE, PROV_VIA_MANUAL = "candidate", "manual"
QUOTE_LIMIT = 200
_QUOTE_MISSING_MARK = "ЦИТАТА НЕ НАЙДЕНА"
MASS_NO_QUOTE_HINT = ("масса без цитаты в документе — автоприёмом не записана, "
                      "подтвердите по документу")


def _evidence(c) -> bool:
    """Значение кандидата подтверждено документом: разбор текста (regex) или
    цитата модели, найденная в тексте листа."""
    if c is None:
        return False
    if c.method == "regex":
        return True
    q = str(c.quote or "").strip()
    return bool(q) and _QUOTE_MISSING_MARK not in q


def _mass_without_quote(store, key: str, ids) -> bool:
    """Поле массы (_MASS_ATTRS), у выбранного значения которого нет ни одного
    кандидата с найденной цитатой или разбором текста (ПЛ-36): автоприёмом не
    пишется — остаётся «новым», вопросом пользователю."""
    _coll, _sel, attr = parse_key(key)
    if attr not in _MASS_ATTRS:
        return False
    return not any(_evidence(store.by_id(cid)) for cid in ids or [])


def _prov_record(store, ids, by: str = "") -> dict | None:
    """Запись источника по кандидатам выбранного значения: кандидат с цитатой
    или разбором текста главнее, иначе любой с файлом; None — файла нет."""
    cands = [c for c in (store.by_id(cid) for cid in ids or []) if c is not None]
    c = next((x for x in cands if _evidence(x) and x.file), None) \
        or next((x for x in cands if x.file), None)
    if c is None:
        return None
    return {"src": c.file, "page": int(c.page or 0), "quote": str(c.quote or "")[:QUOTE_LIMIT],
            "by": by or (PROV_BY_REGEX if c.method == "regex" else PROV_BY_AI),
            "via": PROV_VIA_CANDIDATE}


def _pollutant_origin(ctx, key: str, src: str) -> None:
    """Вещество без метки происхождения (Pollutant.source пуст) получает метку
    по виду документа-источника — у проектного «ООС»/«НДВ»/«проект», как ждут
    декларация о плате и 2-ТП (sanitize_sources.is_project_mass); учёт — пусто."""
    coll, sel, _attr = parse_key(key)
    if coll != "pollutants" or not src:
        return
    from ecodoc.core.models import Medium
    from ecodoc.core import sanitize
    want = Medium.AIR if sel.get("medium", "air") == "air" else Medium.WATER
    norm = sanitize.norm_code(sel.get("code", "")) or sel.get("code", "")
    p = next((x for x in ctx.pollutants if x.medium == want
              and ((sel.get("code") and (sanitize.norm_code(x.code) or x.code) == norm)
                   or (not sel.get("code") and x.name == sel.get("name")))), None)
    if p is None or str(getattr(p, "source", "") or "").strip():
        return
    try:
        from ecodoc.ai.analyzer import source_kind
        from ecodoc.core.sanitize_sources import source_label
        kind, project, _lab = source_kind(src)
        label = source_label(kind, project, src)
    except Exception:
        label = ""
    if label:
        p.source = label


def note_source(ctx, key: str, rec: dict | None, *, keep_user: bool = True) -> None:
    """ctx.provenance[key] = rec (кроме полей организации — у них свой формат);
    запись пользователя (by user / user-accepted) автоприёмом не затирается."""
    if rec is None or str(key or "").startswith("organization."):
        return
    if not isinstance(getattr(ctx, "provenance", None), dict):
        ctx.provenance = {}
    old = ctx.provenance.get(key)
    if keep_user and isinstance(old, dict) and old.get("by") in (PROV_BY_USER, PROV_BY_USER_ACCEPTED) \
            and rec.get("by") not in (PROV_BY_USER, PROV_BY_USER_ACCEPTED):
        return
    ctx.provenance[key] = rec
    _pollutant_origin(ctx, key, str(rec.get("src") or "") if rec.get("via") == PROV_VIA_CANDIDATE else "")


def backfill_provenance(ctx, store) -> int:
    """Источник для старых баз (ПЛ-36, P8-55 шаг 2): по принятым кандидатам
    хранилища — если в ctx.provenance записи по ключу нет, а текущее значение
    поля равно значению кандидата (candidates._norm_value; массы — в тоннах).
    Кандидат ручного ввода — {"by": "user", "via": "manual"}. Поля организации
    не трогаются (свой формат). Зовётся из приёма после auto_apply и перед
    ОЧИСТКОЙ. → число проставленных записей."""
    if ctx is None or store is None:
        return 0
    if not isinstance(getattr(ctx, "provenance", None), dict):
        ctx.provenance = {}
    prov = ctx.provenance
    n = 0
    by_key: dict[str, list] = {}
    for c in getattr(store, "items", None) or []:
        if c.state == ACCEPTED and c.key and not c.key.startswith("organization."):
            by_key.setdefault(c.key, []).append(c)
    for key, cands in by_key.items():
        if isinstance(prov.get(key), dict):
            continue
        cur = read(ctx, key)
        if _is_blank(cur):
            continue
        cur_norm = _norm_value(key, _plain(cur))
        same = [c for c in cands if _cand_norm(key, c) == cur_norm]
        if not same:
            continue
        manual_c = next((c for c in same if c.method == MANUAL), None)
        if manual_c is not None:
            rec = {"src": manual_c.file or "введено вручную", "page": 0, "quote": "",
                   "by": PROV_BY_USER, "via": PROV_VIA_MANUAL}
        else:
            rec = _prov_record(store, [c.id for c in same])
        if rec is None:
            continue
        note_source(ctx, key, rec)
        n += 1






    try:
        from ecodoc.core.sanitize_sources import note_mass_mismatches
        note_mass_mismatches(ctx, store)
    except Exception:
        pass
    return n


def auto_apply(ctx, store, groups: list[Group], enabled: bool = True) -> list[str]:
    """Записать в базу бесспорное: одно значение, поле пустое, не критичное.
    У полей карточки организации записывается источник (ctx.provenance) — по
    нему страж реквизитов и повторный приём проверяют, не чужое ли значение.

    ПЛ-36 (P8-55 шаг 2, P8-61): источник записывается у ЛЮБОГО записанного
    поля (note_source: файл, лист, цитата, by ai/regex, via candidate); поле
    массы без подтверждения документом (ни цитаты, ни разбора текста) не
    пишется — остаётся вопросом пользователю (_mass_without_quote).

    Волна ЗП-5: масса движения отхода только из проектного / неучётного
    документа не пишется (П4-4, _movement_problem — причина в g.hint). После
    записи — второй проход (CAND-3): позиция, которую завёл этот же приём
    (отход по остатку на начало), снимает с кандидатов своих полей отказ
    «позиция в базу не заводится» (settle), их поля сводятся заново (group)
    и бесспорное записывается тем же правилом. Новые группы второго прохода
    кладутся в groups (на место группы того же поля или в конец) — по нему
    отчёт приёма раскладывает кандидатов; иначе «0» образования у отхода,
    заведённого по остатку, оставался «отклонён: позиция в базу не
    заводится» про позицию, которая в базе есть."""
    applied: list[str] = []
    if not enabled:
        return applied
    items = getattr(store, "items", None) or []


    settle_act_candidates(items, ctx)


    settle_act_mass_candidates(items, ctx)


    settle_value_candidates(items, ctx)
    settle_act_mass_candidates(items, ctx)


    refused = getattr(ctx, "_org_refused", None)
    refused = refused if isinstance(refused, dict) else {}
    for g in groups:
        _apply_group(ctx, store, g, refused, applied)

    if ctx is not None and applied and items:
        before = {id(c): c.state for c in items}
        settle_act_candidates(items, ctx)
        settle_value_candidates(items, ctx)







        keys = {c.key for c in items if before.get(id(c)) == REJECTED and c.state == NEW} \
            - set(applied)
        if keys:
            for g in group([c for c in items if c.key in keys], ctx):
                if isinstance(groups, list):
                    at = next((i for i, x in enumerate(groups) if x.key == g.key), None)
                    if at is None:
                        groups.append(g)
                    else:
                        groups[at] = g
                if g.key not in applied:
                    _apply_group(ctx, store, g, refused, applied)
    return applied


def _apply_group(ctx, store, g: Group, refused: dict, applied: list) -> bool:
    """Тело цикла auto_apply для одной группы: записать бесспорное значение
    (одно, поле пусто, не критичное, масса с цитатой, масса движения отхода —
    из учётного документа), записать источник, принять кандидатов. Ключ
    записанного поля — в applied. → записано ли."""
    picked = g.values[0]
    value = picked["value"]
    coll, _sel, attr = parse_key(g.key)
    if coll == "organization" and refused:






        first_ok: list = []
        for v in g.values:
            for cid in v["ids"]:
                c = store.by_id(cid)
                why = refused.get((attr, _norm_value(g.key, c.value), c.file)) if c else None
                if why is None:
                    if v is picked:
                        first_ok.append(cid)
                elif c.state == NEW:
                    c.state, c.reason = REJECTED, why or c.reason
        if not first_ok:
            return False
        picked = dict(picked, ids=first_ok)
    if g.is_question or _is_critical(g.key) or g.current or _manual_empty(ctx, g.key):
        return False
    if _mass_without_quote(store, g.key, picked["ids"]):
        g.hint = g.hint or MASS_NO_QUOTE_HINT
        return False
    why = _movement_problem(store, g.key, picked["ids"], base_year=_base_year(ctx))
    if why:

        g.hint = g.hint or why + MOVEMENT_AUTO_SUFFIX
        return False
    if not write(ctx, g.key, value):
        return False
    applied.append(g.key)
    if coll == "organization":
        _note_org_source(ctx, store, attr, picked, before=g.current)
    else:
        note_source(ctx, g.key, _prov_record(store, picked["ids"]))
    for cid in picked["ids"]:
        c = store.by_id(cid)
        if c and c.state == NEW:
            c.state = ACCEPTED
    return True


def _cand_norm(key: str, c) -> str:
    """Нормализованное значение кандидата так же, как его показывает group():
    массы (_MASS_ATTRS) — в тоннах (to_tonnes по единице кандидата). Ревью
    ЗП-1 (ПЛ-36): decide сравнивал сырое «20000 кг» с выбранным «20» т —
    значение записывалось, а кандидат становился «отклонён» и источник
    (ctx.provenance) оставался без файла и листа."""
    _coll, _sel, attr = parse_key(key)
    return _norm_value(key, to_tonnes(c.value, c.unit) if attr in _MASS_ATTRS else c.value)


def _write_user_choice(ctx, key: str, value: str) -> bool:
    if not key.startswith("waste_acts["):
        return write(ctx, key, value)
    from copy import copy
    from ecodoc.core import act_decisions


    before = copy(ctx)
    before.waste_acts = [copy(a) for a in ctx.waste_acts]
    if not write(ctx, key, value):
        return False
    act_decisions.record_edits(before, ctx)
    return True


def decide(ctx, store, key: str, value: str, accept: bool = True) -> bool:
    """Решение пользователя по группе: принять конкретное значение или отклонить.

    Источник принятого значения — решение пользователя (ПЛ-36): у полей
    карточки организации — ctx.provenance[<поле>] с by «user-accepted» (Х-211,
    _org_choice_record), у остальных — ctx.provenance[<ключ>] (note_source)."""
    ids = [c.id for c in store.items if c.key == key]
    if not accept:
        for cid in ids:
            c = store.by_id(cid)
            if c and c.state == NEW:
                c.state = REJECTED
        store.save()
        return True
    org_attr = _org_attr(key)
    before = read(ctx, key) if org_attr else None



    prior = {c.id: (c.state, str(c.reason or "")) for c in store.items if c.key == key}
    ok = _write_user_choice(ctx, key, value)
    if ok:
        norm = _norm_value(key, value)
        for cid in ids:
            c = store.by_id(cid)
            if not c:
                continue
            c.state = ACCEPTED if _cand_norm(key, c) == norm else REJECTED
            if _new_record_reason(c.reason) or c.reason == USER_ZERO_REJECT:




                c.reason = ""
            if org_attr and str(c.reason or "").startswith(_card_update_reason()):



                c.reason = ""
        if org_attr:


            _note_org_user(ctx, org_attr, _org_choice_record(ctx, store, key, ids, before, prior))
        if key == "organization.address":



            from ecodoc.intake.insight import note_org_decision
            note_org_decision(ctx, key, value)
        if not str(key).startswith("organization."):

            picked = [cid for cid in ids if store.by_id(cid) is not None
                      and _cand_norm(key, store.by_id(cid)) == norm]



            fair = [cid for cid in picked if not _program_rejected(store.by_id(cid), prior)]
            decision = _prov_record(store, fair or picked, by=PROV_BY_USER_ACCEPTED) or {
                "src": "", "page": 0, "quote": "", "by": PROV_BY_USER_ACCEPTED, "via": PROV_VIA_CANDIDATE}
            _note_mass_choice(ctx, key, value, decision)
            note_source(ctx, key, decision, keep_user=False)
        store.save()
    else:
        mine = [c for c in store.items if c.key == key]






        n = settle_act_candidates(mine, ctx) + settle_value_candidates(mine, ctx)
        why = new_record_problem(ctx, key, value)
        if why:
            norm = _norm_value(key, value)
            for c in mine:
                if c.state == NEW and _cand_norm(key, c) == norm:
                    c.state, c.reason = REJECTED, why
                    n += 1
        if why == ZERO_NEW_RECORD:





            for c in mine:
                if c.state == NEW:
                    c.state, c.reason = REJECTED, USER_ZERO_REJECT
                    n += 1
        if n:
            store.save()
    return ok


def manual(ctx, store, key: str, value: str, label: str = "") -> bool:
    """Пользователь ввёл значение сам (когда в документах его не нашлось)."""
    if not _write_user_choice(ctx, key, value):
        return False
    store.add(Candidate(key=key, value=str(value), label=label or key,
                        method=MANUAL, state=ACCEPTED, file=MANUAL_SRC))


    rec = {"src": MANUAL_SRC, "page": 0, "quote": "", "by": PROV_BY_USER, "via": PROV_VIA_MANUAL}
    org_attr = _org_attr(key)
    if org_attr:
        _note_org_user(ctx, org_attr, rec)
    else:
        _note_mass_choice(ctx, key, value, rec)
        note_source(ctx, key, rec, keep_user=False)
    store.save()
    return True


def asks(ctx, forms: list[str] | None = None,
         pending_keys: set[str] | None = None) -> list[Ask]:
    """Чего не хватает — конкретным вопросом «введите X».

    Поля, по которым уже есть кандидат на выбор, не спрашиваем: сначала пусть
    пользователь решит по найденному."""
    from ecodoc.intake import requirements
    pending = pending_keys or set()
    seen, out = set(), []
    target = forms or list(requirements.REQUIREMENTS)
    for form in target:
        req = requirements.REQUIREMENTS.get(form)
        if not req:
            continue
        missing, docs = requirements.check(ctx, form)
        for path, label, *rest in req["fields"]:
            human = label
            if human not in missing or path in seen or path in pending:
                continue
            seen.add(path)
            question = rest[0] if rest else f"Введите: {label}"
            out.append(Ask(path=path, label=label, question=question,
                           forms=[form], docs=docs[:3]))
        for a in out:
            if form not in a.forms and a.label in missing:
                a.forms.append(form)
    return out







_TEST_GROUPS = (
    (re.compile(r"cerio?daphni|daphni|цериодафни|дафни", re.I), "ракообразные"),
    (re.compile(r"chlorell|scenedesm|хлорелл|сценедесм", re.I), "водоросли"),
    (re.compile(r"parameci|парамеци|инфузори", re.I), "инфузории"),
    (re.compile(r"бактери|bacteri|эколюм|ecolum", re.I), "бактерии"),
)






_V_TESTS_NEED = ("для подтверждения V класса нужно не менее двух тест-объектов из разных "
                 "систематических групп")
_V_TESTS_REF = "п. 14 Критериев, приказ Минприроды № 158"


def _test_group(organism: str) -> str:
    """Систематическая группа тест-объекта по латинскому роду; '' — не определена."""
    for rx, group in _TEST_GROUPS:
        if rx.search(str(organism or "")):
            return group
    return ""


def _organisms(value) -> list[str]:
    """Тест-объекты записи протокола: список либо строка через «,»/«;»."""
    if isinstance(value, str):
        value = re.split(r"[;,\n]", value)
    out: list[str] = []
    for o in value or []:
        o = re.sub(r"\s+", " ", str(o or "")).strip()
        if o and o.lower() not in {x.lower() for x in out}:
            out.append(o)
    return out


def _missed_test_hint(orgs: list[str], methods: list[str]) -> str:
    """В записи протокола названа МИ тест-объекта, которого нет среди
    распознанных (waste_passport.BIOTEST_MI: Chlorella — ПНД Ф Т
    14.1:2:3:4.10-04 при одном Daphnia; объект Б, протокол № N) — второй
    тест-объект, возможно, потерян распознаванием: пометка «проверьте»."""
    from ecodoc.development.waste_passport import BIOTEST_MI
    have = " ".join(orgs).lower()
    digits = [re.sub(r"\D", "", str(m or "")) for m in methods]
    for genus, mi in BIOTEST_MI:
        key = re.sub(r"\D", "", mi)
        if genus not in have and any(key and key in d for d in digits):
            return (f"; в протоколе указана МИ {mi} (тест-объект {genus.capitalize()}) — второй "
                    f"тест-объект, возможно, не распознан: проверьте протокол")
    return ""


def _v_class_tests_gap(nums: str, orgs: list[str], methods: list[str] | None = None) -> str:
    """Замечание о тест-объектах своего биотестирования отхода V класса ('' —
    не менее двух тест-объектов из разных систематических групп). methods —
    МИ записей протокола (method_doc) для пометки о нераспознанном тест-объекте."""
    need = f"{_V_TESTS_NEED} ({_V_TESTS_REF})"
    if not orgs:
        return f"тест-объекты в протоколе № {nums} не распознаны — проверьте протокол"
    if len(orgs) == 1:
        g = _test_group(orgs[0])
        what = orgs[0] + ("" if g else ", систематическая группа не определена")
        return (f"биотестирование № {nums} выполнено на одном тест-объекте ({what}) — {need}"
                + _missed_test_hint(orgs, methods or []))
    groups = {o: _test_group(o) for o in orgs}
    unknown = [o for o, g in groups.items() if not g]
    if unknown:
        return (f"биотестирование № {nums}: систематическая группа тест-объект"
                f"{'а' if len(unknown) == 1 else 'ов'} {', '.join(f'«{o}»' for o in unknown)} "
                f"не определена — проверьте по протоколу ({need})")
    known = set(groups.values())
    if len(known) < 2:
        return (f"биотестирование № {nums} выполнено на тест-объектах из одной систематической "
                f"группы ({', '.join(orgs)} — {next(iter(known))}) — {need}"
                + _missed_test_hint(orgs, methods or []))
    return ""









def _lab_no(lab: dict) -> str:
    """Номер записи протокола для строки замечания (без «№»): у записи с
    сомнением в номере — как прочитан, с пометкой UNSURE_NO_MARK."""
    from ecodoc.development import waste_passport as WP
    raw = WP.unsure_protocol_no(lab)
    if raw:
        return f"{raw} [{WP.UNSURE_NO_MARK}]"
    return str(lab.get("protocol_no") or "?") if isinstance(lab, dict) else "?"


def _bio_no(bio: dict) -> str:
    """Номер протокола биотестирования (запись waste_passport.biotest_record_for)
    для строки замечания (без «№»): с сомнением в номере — по protocol_ref
    записи (bio['ref']: номер как прочитан, дата, пометка), иначе bio['number']."""
    ref = str(bio.get("ref") or "").strip() if bio.get("no_unsure") else ""
    if ref:
        return ref[1:].strip() if ref.startswith("№") else ref
    return str(bio.get("number") or "?")











def _foreign_bio_ref(bio: dict) -> str:
    """«биотестирование № N» / «биотестирование от <дата> (номер прочитан
    нечётко)» / «биотестирование без прочитанного номера» — биотест другого
    лица в строке замечания lab_gaps."""
    if not bio.get("no_unsure"):
        return f"биотестирование № {_bio_no(bio)}"
    date = str(bio.get("date") or "").strip()
    return (f"биотестирование от {date} (номер прочитан нечётко)" if date
            else "биотестирование без прочитанного номера")


def lab_gaps(ctx) -> list[str]:
    """Проверка протоколов отходов IV–V класса (требование ТЗ): IV класс —
    протокол КХА / санитарно-химический (состав); V — плюс биотестирование не
    менее чем на двух тест-объектах из разных систематических групп.
    Возвращает список замечаний для пользователя (st['lab_gaps'], пробелы
    инвентаризации отходов).

    ПЛ-38 (P7-6): протокол привязывается к отходу ТЕМИ ЖЕ функциями, что
    печатают паспорт и справку о V классе — состав: waste_passport.lab_result_for
    (kinds=_COMP_KINDS), биотест: waste_passport.biotest_record_for (ручной ввод
    extra.waste_details[код].biotest, код ФККО записи, наименование по основам
    слов, заказчик). Прежняя подстрочная сверка с запасным «любой протокол
    площадки» давала ложные замечания (ЭКОДОК-12: «нужен КХА» у отходов с
    протоколом) и молчала, когда у отхода своего протокола нет (фикстура ctx7:
    грунт без КХА и биотеста — пусто). Биотест другого лица или с
    неподтверждённым заказчиком V класс не подтверждает; тест-объекты
    нескольких биотестов одного отхода объединяются только для СВОИХ
    протоколов (protocol_owner == 0)."""
    from ecodoc.core import fkko as _fkko
    from ecodoc.core.waste_refdata import protocol_matches_waste
    from ecodoc.development import waste_passport as WP

    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    labs = [x for x in extra.get("lab_results") or [] if isinstance(x, dict)]
    owners = WP._file_customers(extra)
    out: list[str] = []
    for w in ctx.wastes:
        try:
            hz = int(w.hazard_class)
        except (TypeError, ValueError):
            continue
        if hz not in (4, 5):
            continue
        name = w.name or "отход"
        label = f"{name} ({_fkko.fmt(w.fkko_code)})" if w.fkko_code else name
        comp = WP.lab_result_for(ctx, w, kinds=WP._COMP_KINDS)
        if comp is None:
            out.append(f"{label}: {'IV' if hz == 4 else 'V'} класс — нужен протокол КХА или "
                       f"санитарно-химический (в загруженных документах не найден)")
        if hz == 4:
            continue
        bio = WP.biotest_record_for(ctx, w)
        if not bio:
            out.append(f"{label}: V класс — НЕТ токсикологии/биотестирования "
                       f"(нужно на 2 форм-факторах для подтверждения V класса)")
            continue
        no = _bio_no(bio)
        if bio.get("foreign"):

            out.append(f"{label}: V класс — {_foreign_bio_ref(bio)} выписано на {bio['foreign']} — "
                       f"V класс этим протоколом не подтверждается")
            continue
        if bio.get("doubt"):
            out.append(f"{label}: V класс — биотестирование № {no}: заказчик не подтверждён "
                       f"({bio['doubt']}) — V класс этим протоколом не подтверждается")
            continue
        methods: list[str] = []
        if bio.get("manual"):

            orgs = _organisms(bio.get("test_organisms"))
            if not orgs:
                continue
            nums = no
            methods = [str(bio.get("method_doc") or "")]
        else:
            own = [x for x in labs
                   if protocol_matches_waste(x, w.fkko_code, w.name, kinds=("биотест",))
                   and WP.protocol_owner(ctx, x, owners) == 0]
            own = own or [x for x in labs if str(x.get("protocol_no") or "") == str(bio.get("number") or "")
                          and x.get("_src") == bio.get("src")]
            numbers: list[str] = []
            orgs = []
            for x in own:
                n = _lab_no(x)
                if n not in numbers:
                    numbers.append(n)
                methods += [str(x.get(k) or "") for k in ("method_doc", "method") if x.get(k)]
                for o in _organisms(x.get("test_organisms")):
                    if o.lower() not in {y.lower() for y in orgs}:
                        orgs.append(o)
            nums = ", ".join(numbers) or no
        gap = _v_class_tests_gap(nums, orgs, methods)
        if gap:
            out.append(f"{label}: V класс — {gap}")
    return out
