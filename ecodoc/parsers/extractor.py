"""Эвристический разбор приложенных документов в ReportContext.

Это первый («парсинг») шаг гибридного сценария: вытащить из doc/pdf/jpg всё,
что распознаётся надёжно (реквизиты организации, код объекта НВОС, коды ФККО),
и записать в контекст вместе с провенансом (из какого файла взято), чтобы
эколог потом проверил и довёл значения вручную.

Намеренно консервативно: лучше оставить поле пустым, чем подставить мусор.
"""
from __future__ import annotations

import re
from pathlib import Path

from ecodoc.core.models import (NVOSObject, Organization, ReportContext,
                                WasteFlow)
from ecodoc.parsers.text_extract import ExtractedDoc, extract

# --- регулярные выражения по реквизитам РФ ---
RE_INN_UL = re.compile(r"\bИНН[\s:№]*?(\d{10})\b")
RE_INN_FL = re.compile(r"\bИНН[\s:№]*?(\d{12})\b")
RE_KPP = re.compile(r"\bКПП[\s:№]*?(\d{9})\b")
RE_OGRN = re.compile(r"\bОГРН(?:ИП)?[\s:№]*?(\d{13}|\d{15})\b")
RE_OKPO = re.compile(r"\bОКПО[\s:№]*?(\d{8,10})\b")
RE_OKTMO = re.compile(r"\bОКТМО[\s:№]*?(\d{8}|\d{11})\b")
RE_OKVED = re.compile(r"\bОКВЭД[\s\d.:№]*?(\d{2}\.\d{1,2}(?:\.\d{1,2})?)\b")
# код объекта НВОС: 2 цифры - 4 цифры - 6 цифр - буква (П/Т/О/К ...)
RE_NVOS = re.compile(r"\b(\d{2}-\d{4}-\d{6}-[А-ЯA-Z])\b")
# ФККО: 11 знаков (последний — класс опасности 0-5), часто с пробелами
RE_FKKO = re.compile(r"\b(\d[\d\s]{9,15}\d)\b")
RE_CATEGORY = re.compile(r"категори[ияю][\s,]*?(I{1,3}V?|IV|[1-4])\s*категори", re.IGNORECASE)
RE_EMAIL = re.compile(r"\b([\w.+-]+@[\w-]+\.[\w.-]+)\b")
# контекст, в котором 11-значное число — НЕ ФККО (телефон/реквизиты)
_NONFKKO_CTX = re.compile(
    r"(тел|phone|факс|моб|\+7|8\s*\(|инн|огрн|огрнип|кпп|бик|р/?сч|к/?сч|"
    r"сч[её]т|л/?с|снилс|whatsapp|viber)\D{0,6}$")


def _first(rx: re.Pattern, text: str):
    m = rx.search(text)
    if not m:
        return ""
    # группа 1, если она есть; иначе всё совпадение (страховка от regex без группы)
    return m.group(1) if m.re.groups >= 1 else m.group(0)


def parse_files(paths: list[str | Path], ocr: bool = True) -> ReportContext:
    """Разобрать список файлов в единый контекст с провенансом."""
    ctx = ReportContext()
    docs: list[ExtractedDoc] = []
    for path in paths:
        try:
            docs.append(extract(path, ocr=ocr))
        except Exception as exc:
            ctx.provenance.setdefault("_errors", []).append(f"{Path(path).name}: {exc}")
    for doc in docs:
        _fill_from_doc(ctx, doc)
    return ctx


def page_of_value(doc: ExtractedDoc, value: str) -> int:
    """Номер листа, на котором встретилось значение (1 — если не нашли).

    Нужен, чтобы показать пользователю скан именно того листа, откуда взято
    значение, — и для regex-разбора тоже, не только для ИИ."""
    pages = getattr(doc, "pages", None) or []
    needle = re.sub(r"\s+", "", str(value or ""))
    if not needle:
        return 1
    for i, page in enumerate(pages, 1):
        if needle in re.sub(r"\s+", "", page or ""):
            return i
    return 1


def _note_page(ctx: ReportContext, doc: ExtractedDoc, field: str, value: str):
    """Запомнить лист-источник значения (для снимка страницы при приёме)."""
    if not isinstance(ctx.provenance, dict):
        return
    by_doc = ctx.provenance.setdefault("_pages", {})
    by_doc.setdefault(doc.path.name, {})[field] = {
        "page": page_of_value(doc, value), "exact": True}


_ORG_LABEL = {"inn": "ИНН", "kpp": "КПП", "ogrn": "ОГРН", "okpo": "ОКПО",
              "oktmo": "ОКТМО", "okved": "ОКВЭД", "email": "e-mail", "phone": "телефон",
              "address": "адрес", "director_name": "руководитель (ФИО)",
              "director_position": "должность руководителя", "name": "наименование",
              "short_name": "краткое наименование"}


def _set(ctx: ReportContext, obj, attr: str, value: str, doc: ExtractedDoc,
         sink=None, confirm: bool = False):
    """Заполнить поле, только если оно ещё пустое; записать провенанс. Поле
    карточки организации, занятое значением, которое ввёл пользователь, с
    другим значением документа — не молча: кандидат с причиной и сомнение
    (_keep_user_value, Х-103).

    Х-226 (волна ЗП-5, зона RQ — одно правило с Х-277 _put_value и Х-249
    workspace.record_org_evidence): confirm — документ подтверждающего вида
    (карточка реквизитов / выписка ЕГРЮЛ своей организации). То же значение,
    которое ввёл или выбрал пользователь, — источником поля становится этот
    документ, запись остаётся пользовательской (_confirm_user_provenance). Было:
    ИНН, введённый пользователем, карточка с тем же ИНН не подтверждала (источник
    оставался «введено пользователем»), а КПП / ОГРН / адрес в той же ситуации
    подтверждала (_put_value) — два правила для одного случая."""
    if not value:
        return
    # находка — в кандидаты (на выбор); повтор того же значения того же файла
    # в этом приёме — та же запись (_sink_once)
    _sink_once(sink, f"organization.{attr}", value, label=_ORG_LABEL.get(attr, attr),
               file=doc.path.name, page=page_of_value(doc, value), exact=True, method="regex")
    cur = getattr(obj, attr, "")
    if not cur:
        setattr(obj, attr, value)
        ctx.provenance[attr] = doc.path.name
        _note_page(ctx, doc, attr, value)
    elif obj is getattr(ctx, "organization", None):
        if (confirm and _same_value(attr, cur, value)
                and _confirm_user_provenance(ctx, attr, doc, str(cur), doc_value=value)):
            _note_page(ctx, doc, attr, value)
            return
        _keep_user_value(ctx, attr, str(cur), value, doc, sink)


def _provenance_src(ctx: ReportContext, attr: str) -> str:
    """Имя файла-источника поля из провенанса: regex-путь пишет строку, ИИ-путь —
    {src, quote, by}; пусто — источник не записан."""
    p = (ctx.provenance or {}).get(attr, "")
    if isinstance(p, dict):
        return str(p.get("src") or "")
    return str(p or "")


_OWN_HINT = re.compile(r"карточк\w* (предприятия|организации|контрагента)|"
                       r"реквизиты (организации|предприятия|ип)\b|выписк\w* из егр|"
                       r"лист записи|свидетельств\w* о постановке|устав\b|"
                       r"декларац\w* о плате|отч[её]т\w* .{0,40}экологическ\w* контрол",
                       re.I | re.S)
# заголовочная зона текста для подсказки _OWN_HINT (ПЛ-13, P7-28): первые 5
# непустых строк, не больше 400 знаков. Раньше подсказка искалась в первых 3000
# знаках, и слова перечня услуг счёта / акта эколога («Ежеквартальное
# оформление отчетности с производственным экологическим контролем»,
# «декларации о плате за НВОС») делали документ исполнителя документом
# организации: в пустую карточку ложились ИНН и телефон исполнителя
# («Счет на оплату № N от ….pdf» эколога-ИП → его личный ИНН в карточке)
_HINT_LINES, _HINT_CHARS = 5, 400


def _hint_hay(doc: ExtractedDoc) -> str:
    """Имя файла и заголовочная зона текста — где ищется _OWN_HINT."""
    head = [ln.strip() for ln in str(doc.text or "").splitlines() if ln.strip()][:_HINT_LINES]
    return (doc.path.name + "\n" + "\n".join(head)[:_HINT_CHARS]).replace("ё", "е")


def _doc_kind(doc: ExtractedDoc) -> str:
    """Машинный класс документа (intake.classify); «» — не определился."""
    try:
        from ecodoc.intake import classify
        return str(getattr(classify.classify(doc), "kind", "") or "")
    except Exception:
        return ""


# документы самой организации: реквизиты из них берутся регэкспом
_OWN_KINDS = ("egrul", "requisites", "nvos_cert", "declaration", "pek_report", "pek_program")
# источники реквизитов, которые карточка реквизитов молча НЕ перебивает:
# два документа организации разошлись — вопрос пользователю, а не замена
_STRONG_REQ_KINDS = ("requisites", "egrul", "nvos_cert")
# документы, которые подтверждают значение, введённое или выбранное
# пользователем (_set confirm, Х-226 волны ЗП-5): карточка реквизитов и выписка
# ЕГРЮЛ своей организации — как карточка в _put_value (Х-277)
_CONFIRM_KINDS = ("requisites", "egrul")
# документы ДВУХ сторон: документом организации не бывают никогда, их
# реквизиты разбираются по сторонам (party_requisites → _fill_from_contract):
# договор; счёт на оплату / акт оказанных услуг / УПД без данных об отходах
# (accounting) и доверенность (attorney) — виды intake.classify (зона B9К,
# ПЛ-13 часть А); акт (act) — акт оказанных услуг оператора, акт приёма-передачи
# отходов: исполнитель и заказчик в одной шапке (ПЛ-13, P7-28, часть Б)
_PARTY_KINDS = ("contract", "accounting", "attorney", "act")
_PARTY_WORD = {"contract": "по договору", "accounting": "по счёту / акту услуг:",
               "attorney": "по доверенности:", "act": "по акту:"}


def _own_document(doc: ExtractedDoc, kind: str | None = None) -> bool:
    """Документ самой организации (устав, ЕГРЮЛ, карточка реквизитов,
    свидетельство НВОС, декларация, отчёт ПЭК)? Правило эколога (07.09):
    реквизиты — только по ИНН из ЕГРЮЛ или из раздела «реквизиты сторон»
    договора; из первого попавшегося ИНН в ООС/акте/протоколе реквизиты не
    берём (там проектировщик, полигон, лаборатория).

    Договор (kind contract) — документ ДВУХ сторон и документом организации
    не становится никогда, какие бы слова ни стояли в его имени или начале
    текста: его реквизиты разбираются только по сторонам
    (sanitize_records.party_requisites → _fill_from_contract). ЗБ-97 (сверка
    волны B, ЗА-14): договор ТКО с региональным оператором, в
    начале которого стоит «Реквизиты организации указаны в разделе 10
    договора.», или тот же договор в файле «Карточка организации и договор
    ТКО.pdf» по подсказке _OWN_HINT считался документом организации и шёл
    через pick_requisite; в OCR-тексте меток «ИНН» нет (чужих ИНН не видно) —
    бралось первое значение по тексту: в карточку ложился e-mail оператора,
    а свои e-mail и телефон (колонка «Потребитель») не
    принимались. Подсказка _OWN_HINT действует только для документов, которые
    договором не распознаны.

    Второй заход (ревью 13.11.2026): решает и СОДЕРЖАНИЕ, а не только вид —
    лист реквизитов того же договора, названный «Реквизиты.jpg» / «реквизиты
    сторон.jpg» или начинающийся словами «Реквизиты организации»,
    классифицируется как карточка реквизитов (requisites) и оставался
    документом организации с тем же итогом (e-mail оператора в карточке).
    Карточка реквизитов и документ «по подсказке», в которых видны две стороны
    договора (_two_party_sheet), документом организации не считаются — их
    реквизиты разбираются по сторонам, как у договора.

    ПЛ-13 (P7-28, часть Б): счёт на оплату, акт оказанных услуг, УПД
    (accounting), доверенность (attorney) и акт (act) — тоже документы двух
    сторон (_PARTY_KINDS), документом организации не бывают; подсказка
    _OWN_HINT ищется только в имени файла и заголовочной зоне текста
    (_hint_hay), а не в первых 3000 знаках: перечень услуг эколога в счёте
    («…отчетности с производственным экологическим контролем») документ
    организацией не делает."""
    if kind is None:
        kind = _doc_kind(doc)
    if kind in _PARTY_KINDS:
        return False
    if _two_party_sheet(doc, kind):
        return False
    if kind in _OWN_KINDS:
        return True
    if _OWN_HINT.search(_hint_hay(doc)):
        return True
    # старая распечатка с сайта ФНС, которую вид не узнал, — тоже документ
    # организации (её ИНН сверяется с карточкой, _take_extract)
    return _old_print_extract(doc, kind)


def _old_print_extract(doc: ExtractedDoc, kind: str | None) -> bool:
    """Документ — старая распечатка выписки с сайта ФНС («ЕДИНЫЙ
    ГОСУДАРСТВЕННЫЙ РЕЕСТР ЮРИДИЧЕСКИХ ЛИЦ / Сведения о юридическом лице»
    ПЕРВЫМИ строками текста, egrul._old_print_head) в файле без «ЕГРЮЛ» в
    имени, которую вид по имени и тексту не узнал (kind «» или other).
    Выписка где-то внутри документа другого вида — НЕТ: протокол КХА с
    выпиской лаборатории в приложении, том ООС с выпиской проектировщика
    документами организации не становятся (ревью ЗП-8: признание по всему
    тексту клало в карточку новой организации ИНН, КПП, руководителя
    лаборатории и ОКТМО места отбора из протокола)."""
    if kind not in ("", "other"):
        return False
    try:
        from ecodoc.parsers import egrul
        return egrul._old_print_head(doc.text) and egrul.looks_like_extract(doc.text)
    except Exception:                                   # noqa: BLE001 — разбор не рушит приём
        return False


def _two_party_sheet(doc: ExtractedDoc, kind: str | None = None) -> str:
    """Документ назван карточкой реквизитов (вид requisites) или похож на
    документ организации по подсказке _OWN_HINT, а по содержанию — реквизиты
    ДВУХ сторон договора: признак для отчёта приёма
    (sanitize_records.two_party_signs: колонки двух ИНН, строки «Роль:
    значение» двух ролей, две роли в преамбуле) или «». Выписка ЕГРЮЛ,
    свидетельство НВОС, декларация, отчёт и программа ПЭК сюда не относятся:
    в них чужие организации стоят под метками «ИНН», и своё отбирает правило
    «рядом со своим ИНН» (pick_requisite)."""
    if kind is None:
        kind = _doc_kind(doc)
    if kind in _PARTY_KINDS or (kind in _OWN_KINDS and kind != "requisites"):
        return ""                               # документ сторон по виду — разбор и так по сторонам
    if kind != "requisites" and not _OWN_HINT.search(_hint_hay(doc)):
        return ""
    from ecodoc.core.sanitize_records import two_party_signs
    return two_party_signs(doc.text)


def _note(ctx: ReportContext, line: str) -> None:
    """Строка для отчёта приёма (печатает summary); в context.json не
    попадает — атрибут экземпляра, не поле датакласса."""
    try:
        ctx.__dict__.setdefault("_org_notes", []).append(line)
    except Exception:
        pass


def _note_object(ctx: ReportContext, line: str) -> None:
    """Строка об объектах НВОС для отчёта приёма (summary, свой заголовок);
    в context.json не попадает — как _note."""
    try:
        ctx.__dict__.setdefault("_obj_notes", []).append(line)
    except Exception:
        pass


def _sink_once(sink, key: str, value, **kw):
    """sink.add без повтора в этом приёме: кандидат с тем же ключом, значением
    и файлом, уже добавленный в sink.added, ещё раз не добавляется (одна запись
    на поле, значение и документ; Store.add и так держит одну запись, но список
    приёма и счётчик seen росли с каждым вызовом — КПП выписки ловят и правило
    «рядом со своим ИНН», и разбор выписки, ревью ЗП-8). → кандидат этого приёма
    (тот же объект хранилища) или None — sink нет, значение пусто."""
    if sink is None or value in (None, ""):
        return None
    added = getattr(sink, "added", None)
    if added is None:
        sink.add(key, value, **kw)
        return None
    try:
        from ecodoc.intake.candidates import Candidate
        cid = Candidate(key=key, value=str(value), file=str(kw.get("file") or ""),
                        doc=str(kw.get("doc") or "")).id
        for c in added:
            if getattr(c, "id", None) == cid:
                return c
    except Exception:                                   # noqa: BLE001 — повтор не рушит приём
        pass
    before = len(added)
    sink.add(key, value, **kw)
    return sink.added[-1] if len(sink.added) > before else None


def _sink_add(sink, attr: str, value: str, doc: ExtractedDoc, *, state: str,
              reason: str = ""):
    """Кандидат реквизита с решением программы: отклонён с причиной (чужая
    сторона договора) или принят (замена по карточке). Кандидат того же
    значения из того же файла, оставшийся с прошлого приёма без решения
    (NEW), получает это решение; решения пользователя не трогаются.
    → кандидат (None — sink нет): повтор в приёме не добавляется в конец
    sink.added (_sink_once), так что «последний добавленный» — не он."""
    if sink is None or not value:
        return None
    from ecodoc.intake.candidates import NEW
    cand = _sink_once(sink, f"organization.{attr}", value, label=_ORG_LABEL.get(attr, attr),
                      file=doc.path.name, page=page_of_value(doc, value), exact=True,
                      method="regex", state=state, reason=reason)
    if cand is not None:
        if cand.state == NEW:
            cand.state = state
        if cand.state == state and reason and not cand.reason:
            cand.reason = reason
    return cand


# причина кандидата, которого приняла ПРОГРАММА (карточка реквизитов заменила
# значение более слабого источника, _put_value): такое «принято» — не решение
# пользователя (Х-212)
CARD_UPDATE_REASON = "обновлено по карточке реквизитов"
# то же для выписки ЕГРЮЛ/ЕГРИП своей организации (ИНН совпал): она главнее
# карточки и договора и заменяет значение более слабого источника с пометкой
# «обновлено по выписке ЕГРЮЛ (файл), было …» (_apply_extract → _put_value)
EXTRACT_UPDATE_REASON = "обновлено по выписке"
# все причины «принято программой» — начало строки причины кандидата
PROGRAM_UPDATE_REASONS = (CARD_UPDATE_REASON, EXTRACT_UPDATE_REASON)


def _program_accepted(c) -> bool:
    """Кандидат принят программой, а не пользователем: ACCEPTED с причиной
    «обновлено по карточке реквизитов …» / «обновлено по выписке ЕГРЮЛ …»
    (_put_value, _put_position → _sink_add)."""
    from ecodoc.intake.candidates import ACCEPTED
    return c.state == ACCEPTED and str(c.reason or "").startswith(PROGRAM_UPDATE_REASONS)


def _user_decision(sink, attr: str, value: str) -> str:
    """Решение пользователя по значению реквизита в хранилище кандидатов
    (candidates.json): ACCEPTED/MANUAL — принято (crosscheck.decide/manual,
    auto_apply), REJECTED без причины программы — отклонено (decide: отказ
    или принятие другого значения); «» — решения нет. Кандидаты с причиной
    программы (чужая сторона договора) — не решение пользователя. Отказ
    пользователя виден только здесь (ревью C2 № 4). Принятие с Х-211 (волна
    ЗП-3) пишет и провенанс поля — crosscheck.decide/manual кладут
    ctx.provenance[поле] = {src, …, by «user-accepted» | «user», value}; его
    читает _user_how (Х-246: страж повторного приёма смотрит и туда), а
    хранилище — страховка для баз до Х-211 (при приёме без хранилища,
    Sink(None), его нет вовсе — тогда решает провенанс).

    Х-212: ACCEPTED с программной причиной «обновлено по карточке
    реквизитов …» (замена по карточке, _put_value) — тоже не решение
    пользователя, как REJECTED с причиной: иначе значение, которое программа
    взяла из карточки сама, считалось «принятым пользователем» (стражу
    _clean_stale_requisites — «оставлен: принят пользователем», разбору
    договора — «решение пользователя — не спорим»)."""
    if sink is None or getattr(sink, "store", None) is None or not value:
        return ""
    from ecodoc.core.sanitize_records import _req_norm
    from ecodoc.intake.candidates import ACCEPTED, MANUAL, REJECTED
    norm = _req_norm(attr, value)
    states = {c.state for c in sink.store.items
              if c.key == f"organization.{attr}" and _req_norm(attr, c.value) == norm
              and ((c.state in (ACCEPTED, MANUAL) and not _program_accepted(c))
                   or (c.state == REJECTED and not c.reason))}
    if ACCEPTED in states or MANUAL in states:
        return ACCEPTED
    return REJECTED if REJECTED in states else ""


def _doubt(ctx: ReportContext, line: str) -> None:
    """Сомнение программы, которое решает пользователь: в отчёт приёма и в
    extra._org_doubts (не меняя карточку). extra хранится в базе между
    приёмами — та же строка повторного приёма того же документа в список не
    дублируется (в отчёт этого приёма идёт всегда). В отчёт этого приёма — один
    раз: одно поле одного документа проверяют и правило «рядом со своим ИНН»
    (pick_requisite), и разбор выписки ЕГРЮЛ — строка «⚠ КПП в …» печаталась
    дважды (ревью ЗП-8)."""
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    doubts = ctx.extra.get("_org_doubts")
    if not isinstance(doubts, list):
        doubts = ctx.extra["_org_doubts"] = []
    if line not in doubts:
        doubts.append(line)
    if f"⚠ {line}" not in (ctx.__dict__.get("_org_notes") or []):
        _note(ctx, f"⚠ {line}")


def _clean_stale_requisites(ctx: ReportContext, org: Organization, t: str,
                            doc: ExtractedDoc, own_doc: bool, sink=None,
                            party: dict | None = None) -> None:
    """Повторный приём документа-источника: КПП/ОГРН/e-mail/телефон, взятые
    из него до правила «рядом со своим ИНН» (объект А: КПП и e-mail
    контрагента из договора № N в карточке организации),
    убираются с причиной — как ОКПО (stale_okpo_reason, ревью C1 № 11) — и
    остаются кандидатом REJECTED с той же причиной (не тихая потеря).
    Провенанс без источника чистится только по документу организации.
    Значение, принятое пользователем (кандидат ACCEPTED/MANUAL в хранилище),
    не чистится — только сомнение в отчёте (ревью C2 № 4).

    Х-246 (передача ЗБ-1): выбор пользователя виден и без хранилища — по
    провенансу поля (by «user-accepted» / «user», Х-211; _user_how). Раньше
    при приёме вне рабочей папки (Sink(None)) или потерянном candidates.json
    КПП, выбранный пользователем из этого же договора, при повторном приёме
    очищался как «устаревший» и уходил в _org_cleaned. Для договора
    (party — разбор по сторонам, C23) чужое — по той же стороне, что и
    приём: своё по колонке/роли не чистится."""
    from ecodoc.core.sanitize_records import (REQUISITE_ATTRS, party_stale_reason,
                                              stale_requisite_reason)
    from ecodoc.intake.candidates import ACCEPTED, REJECTED
    for attr in REQUISITE_ATTRS:
        cur = str(getattr(org, attr, "") or "")
        if not cur:
            continue
        src = _provenance_src(ctx, attr)
        if src != doc.path.name and not (src == "" and own_doc):
            continue
        stale = (party_stale_reason(org, party, attr, doc.path.name) if party is not None
                 else stale_requisite_reason(org, t, attr, doc.path.name))
        if not stale:
            continue
        if _user_decision(sink, attr, cur) == ACCEPTED or _user_how(ctx, attr, sink):
            _doubt(ctx, f"{_ORG_LABEL.get(attr, attr)} {cur} оставлен: принят пользователем, "
                        f"хотя {stale.partition('убран из карточки: ')[2] or stale} — проверьте")
            continue
        setattr(org, attr, "")
        ctx.provenance.pop(attr, None)
        if not isinstance(ctx.extra, dict):
            ctx.extra = {}
        ctx.extra.setdefault("_org_cleaned", []).append(f"{attr}: «{cur}» — {stale}")
        _note(ctx, f"✖ {stale}")
        _sink_add(sink, attr, cur, doc, state=REJECTED, reason=stale)


def _migrate_old_candidates(sink, t: str, doc: ExtractedDoc, own: str,
                            party: dict | None = None) -> None:
    """Кандидаты КПП/ОГРН/e-mail/телефона из ЭТОГО файла, оставшиеся без
    решения с приёмов до правила «рядом со своим ИНН» (candidates.json
    объекта А: КПП, ОГРН и e-mail контрагента из договора № N), получают
    отказ программы с причиной — иначе они и дальше
    спорили бы с верными значениями во «что взять в базу». Только уже
    существующие кандидаты (новые для чужих сторон договора кладёт сам
    разбор договора, _fill_from_contract). Для договора (party) вердикт —
    по сторонам, как при приёме (C23)."""
    if sink is None or getattr(sink, "store", None) is None or not own:
        return
    from ecodoc.core.sanitize_records import (REQUISITE_ATTRS, foreign_inns, party_problem,
                                              requisite_problem)
    from ecodoc.intake.candidates import NEW, REJECTED
    if party is None and not foreign_inns(t, own):
        return
    for c in sink.store.items:
        if c.state != NEW or c.file != doc.path.name or not c.key.startswith("organization."):
            continue
        attr = c.key.rpartition(".")[2]
        if attr not in REQUISITE_ATTRS:
            continue
        why = (party_problem(party, attr, c.value) if party is not None
               else requisite_problem(t, c.value, own, attr))
        if why:
            c.state, c.reason = REJECTED, why


def _ai_src(ctx: ReportContext, attr: str) -> bool:
    """Поле записано ИИ-чтением (провенанс {src, quote, by: "ai"} — ai/analyzer)."""
    p = (ctx.provenance or {}).get(attr)
    return isinstance(p, dict) and str(p.get("by") or "").lower() == "ai"


# Х-103 (волна ЗП-2, зона EX): поле карточки, введённое пользователем. Запись
# провенанса core/workspace.record_org_evidence — {"src": «введено
# пользователем (вкладка ОРГАНИЗАЦИЯ), ДД.ММ.ГГГГ», "by": "user"}; старые базы
# и intake/crosscheck.manual — источник «введено вручную»; by "user-accepted" —
# значение, выбранное пользователем в найденных данных (формат ПЛ-36). С Х-211
# (волна ЗП-3) crosscheck.decide/manual пишут провенанс поля организации
# {src, …, by «user-accepted» | «user», value}; ручной кандидат хранилища
# (метод MANUAL, принят) — страховка для баз до Х-211 (Х-247). Документ
# подтвердил то же значение — провенанс остаётся пользовательским, источником
# становится документ (Х-277, _confirm_user_provenance)
_USER_BY = ("user", "user-accepted")
_USER_SRC_PREFIXES = ("введено пользователем", "введено вручную")


def _manual_candidate(sink, attr: str, value: str) -> bool:
    """В хранилище кандидатов есть ручной ввод этого значения поля
    (crosscheck.manual: метод MANUAL, кандидат принят)."""
    if sink is None or getattr(sink, "store", None) is None or not value:
        return False
    from ecodoc.intake.candidates import ACCEPTED, MANUAL
    return any(c.key == f"organization.{attr}" and c.method == MANUAL
               and c.state in (ACCEPTED, MANUAL) and _same_value(attr, c.value, value)
               for c in sink.store.items)


def _user_conflict_src(ctx: ReportContext, attr: str) -> str:
    """Ручная правка, РАСХОДЯЩАЯСЯ со сведениями документа (ревью Х-103 № 1):
    core/workspace.record_org_evidence такую правку provenance не помечает
    (там остаётся прежний документ — страж не должен считать поле сверенным),
    а кладёт её в сведения сверки extra['org_evidence'] — fields[attr].
    user_conflict или user_conflicts[attr] ({value, src «введено пользователем
    (…), ДД.ММ.ГГГГ», date, note «расходится с …»}). Значение поля совпадает с
    такой записью — это ввод пользователя: → её src; «» — записи нет или поле
    с тех пор изменилось. Без этого главный повод ручной правки (пользователь
    не согласен с документом) терялся при приёме карточки реквизитов: КПП
    «780101001», введённый поверх КПП договора ТКО, заменялся КПП карточки с
    пометкой «было … (Договор ТКО …)» — ложный источник ручного значения."""
    m = _user_conflict_mark(ctx, attr)
    return (str(m.get("src") or "").strip() or "введено пользователем") if m else ""


def _user_conflict_mark(ctx: ReportContext, attr: str) -> dict:
    """Запись ручной правки, расходящейся с документом (_user_conflict_src),
    для нынешнего значения поля: {value, src, date, note}; {} — записи нет."""
    from ecodoc.core import org_guard
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    ev = extra.get(org_guard.EVIDENCE_KEY)
    cur = str(getattr(ctx.organization, attr, "") or "").strip()
    if not isinstance(ev, dict) or not cur:
        return {}
    marks = []
    fields = ev.get("fields")
    rec = fields.get(attr) if isinstance(fields, dict) else None
    if isinstance(rec, dict):
        marks.append(rec.get("user_conflict"))
    conflicts = ev.get("user_conflicts")
    if isinstance(conflicts, dict):
        marks.append(conflicts.get(attr))
    for m in marks:
        if (isinstance(m, dict) and str(m.get("value") or "").strip()
                and _same_value(attr, m.get("value"), cur)):
            return m
    return {}


def _pin_user_provenance(ctx: ReportContext, attr: str) -> None:
    """Х-212 (ревью зоны B11, р1, № 3): источник поля, занятого ручной
    правкой, РАСХОДЯЩЕЙСЯ с документом, — ввод пользователя.

    workspace.record_org_evidence такую правку в provenance не пишет (там
    остаётся прежний документ, ввод — в сведениях сверки user_conflict).
    Пользователь поправил во вкладке ОРГАНИЗАЦИЯ КПП, который программа взяла
    из карточки реквизитов, — у КПП «780101001» источником оставалась
    «Реквизиты УСЛОВНОЕ ООО.pdf», где КПП 780001001: ложный источник
    ручного значения (его видит пользователь; по нему страж повторного приёма
    того же документа мог счесть значение «чужим» и убрать). Когда документ
    снова приносит другое значение (_keep_user_value), источник поля —
    запись правки: {"src": «введено пользователем (вкладка ОРГАНИЗАЦИЯ),
    ДД.ММ.ГГГГ», "by": "user", "date", "value": значение поля} — как у
    правки без расхождения (value — ЗП-6, Q-7: запись выбора со значением).
    Сведения сверки (user_conflict, «расходится с …») остаются: страж
    по-прежнему не считает поле сверенным."""
    if not isinstance(ctx.provenance, dict):
        ctx.provenance = {}
    p = ctx.provenance.get(attr)
    by = str(p.get("by") or "").strip().lower() if isinstance(p, dict) else ""
    src = _provenance_src(ctx, attr).strip().lower().replace("ё", "е")
    if by in _USER_BY or src.startswith(_USER_SRC_PREFIXES):
        return                                   # источник уже — ввод пользователя
    m = _user_conflict_mark(ctx, attr)
    if not m:
        return
    rec = {"src": str(m.get("src") or "").strip() or "введено пользователем", "by": "user"}
    if str(m.get("date") or "").strip():
        rec["date"] = str(m["date"]).strip()
    # запись выбора — со значением (волна ЗП-6, Q-7): запись пользователя без
    # "value" правило «документ подтвердил выбор» (org_guard.
    # confirm_user_provenance) считает выбором НЫНЕШНЕГО значения поля, какое
    # бы оно ни было; со значением запись о прежнем значении узнаётся как
    # устаревшая
    cur = str(getattr(ctx.organization, attr, "") or "").strip()
    if cur:
        rec["value"] = cur
    ctx.provenance[attr] = rec


def _user_how(ctx: ReportContext, attr: str, sink=None) -> str:
    """Как пользователь задал значение поля карточки организации — для
    сомнения и причины кандидата («введено пользователем (вкладка
    ОРГАНИЗАЦИЯ), 15.11.2026», «выбрано пользователем в найденных данных
    (файл)», «введено вручную в найденных данных»); «» — значение не
    пользовательское (из документа, ИИ или источник не записан). Правка,
    расходящаяся с документом (provenance прежний, ввод — в сведениях сверки
    user_conflict), — тоже ввод пользователя (_user_conflict_src).

    Х-277: значение пользователя, подтверждённое документом
    (_confirm_user_provenance: by сохранён, src — документ), — «введено
    пользователем, подтверждено документом <src>» / «выбрано пользователем в
    найденных данных, подтверждено документом <src>», а не имя файла как
    способ ввода."""
    prov = ctx.provenance if isinstance(ctx.provenance, dict) else {}
    p = prov.get(attr)
    by = str(p.get("by") or "").strip().lower() if isinstance(p, dict) else ""
    src = _provenance_src(ctx, attr).strip()
    user_src = src.lower().replace("ё", "е").startswith(_USER_SRC_PREFIXES)
    confirmed = bool(src) and isinstance(p, dict) and str(p.get("confirmed_by") or "").strip() == src
    if by == "user-accepted":
        if confirmed:
            return f"выбрано пользователем в найденных данных, подтверждено документом {src}"
        return "выбрано пользователем в найденных данных" + (f" ({src})" if src else "")
    if by == "user" and src and not user_src:
        # П4-8 (волна ЗП-5, зона RQ): «подтверждено документом» — только при
        # confirmed_by == src (запись _confirm_user_provenance); запись ввода
        # пользователя с файлом-источником без подтверждения (crosscheck.
        # _prov_record: файл кандидата, by user) — «введено пользователем (файл)»
        if confirmed:
            return f"введено пользователем, подтверждено документом {src}"
        return f"введено пользователем ({src})"
    if by in _USER_BY or user_src:
        return src or "введено пользователем"
    conflict_src = _user_conflict_src(ctx, attr)
    if conflict_src:
        return conflict_src
    cur = str(getattr(ctx.organization, attr, "") or "")
    if cur and _manual_candidate(sink, attr, cur):
        return "введено вручную в найденных данных"
    return ""


def user_entered(ctx: ReportContext, attr: str, sink=None) -> str:
    """Публичное правило «значение поля карточки организации ввёл или выбрал
    пользователь» (_user_how) — для других путей записи карточки (ИИ-путь
    ai/analyzer._merge_org_fields), чтобы детерминированный приём и ИИ не
    расходились: → как задано («введено пользователем (…), дата» …), «» — не
    пользовательское."""
    try:
        return _user_how(ctx, attr, sink)
    except Exception:
        return ""


def _keep_user_value(ctx: ReportContext, attr: str, cur: str, value: str,
                     doc: ExtractedDoc, sink=None) -> bool:
    """Х-103: поле карточки занято значением, которое ввёл или выбрал
    пользователь, а документ даёт другое — ручной ввод молча не меняется:
    карточка остаётся как есть, значение документа — кандидат на выбор с
    причиной, в отчёте приёма и extra._org_doubts — сомнение (как при
    расхождении выписки ЕГРЮЛ и карточки реквизитов: решает пользователь).
    Значение, которое пользователь уже отклонил, сомнения не даёт (решение
    принято). → True, если поле занято ручным вводом с другим значением.

    Х-212: кандидат этого файла с тем же значением, которого программа
    приняла раньше (ACCEPTED «обновлено по карточке реквизитов …» — карточка
    заменила договор до ручной правки), возвращается в NEW с причиной ручного
    ввода: иначе после правки во вкладке ОРГАНИЗАЦИЯ в хранилище оставалось
    «принято» значение карточки рядом со значением пользователя в базе.
    Источник поля с правкой, расходящейся с документом, — ввод пользователя
    (_pin_user_provenance, ревью р1 № 3), а не документ с другим значением."""
    from ecodoc.intake.candidates import NEW, REJECTED
    cur, value = str(cur or ""), str(value or "")
    if not cur or not value or _same_value(attr, cur, value):
        return False
    how = _user_how(ctx, attr, sink)
    if not how:
        return False
    _pin_user_provenance(ctx, attr)              # Х-212: источник ручного значения — ввод, не документ
    if _user_decision(sink, attr, value) == REJECTED:
        return True
    label = _ORG_LABEL.get(attr, attr)
    why = (f"в карточке «{cur}» ({how}) — ручной ввод документом не заменяется; "
           f"проверьте и примите новое значение из {doc.path.name}")
    _sink_add(sink, attr, value, doc, state=NEW, reason=why)
    if sink is not None and getattr(sink, "store", None) is not None:
        # кандидат прежнего приёма того же файла лежит под sha документа, а
        # запись этого приёма — под именем файла; intake._merge_same_ids
        # сливает их позже, и причина новой записи (оба «new») не переносится —
        # причина ставится и прежней записи без решения; прежнее «принято»
        # программой по этой карточке (Х-212) — снова на выбор, с той же причиной
        for c in sink.store.items:
            if (c.key != f"organization.{attr}" or c.file != doc.path.name
                    or not _same_value(attr, c.value, value)):
                continue
            if c.state == NEW and not c.reason:
                c.reason = why
            elif _program_accepted(c):
                c.state, c.reason = NEW, why
    _doubt(ctx, f"{label} в {doc.path.name} — «{value}», в карточке «{cur}» ({how}): карточка не "
                "изменена (ручной ввод), новое значение — кандидат на выбор")
    return True


# вид документа-источника реквизитов (М9-20, волна ЗП-10): служебный ключ
# ctx.provenance (как "_pages") — {имя файла: {"kind": вид intake.classify по
# СОДЕРЖАНИЮ, "date": «ДД.ММ.ГГГГ» — дата формирования выписки ЕГРЮЛ/ЕГРИП}}.
# Сила источника поля (_strong_src) — по виду документа, а не по имени файла:
# выписка в «scan_01.pdf» или в «ul-<ОГРН>-<дата>.pdf» с сайта ФНС — выписка.
# Записывается для выписок (ради даты) и для документов, чей вид по
# содержанию не совпал с видом по имени; остальное — по реестру источников
# (sources.json площадки: doc_type по файлу) и по имени (старые базы)
SRC_KINDS_KEY = "_src_kinds"
_SHEETS_TAIL_RX = re.compile(r"\s*\(лист[^)]*\)\s*$")
_DMY_RX = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")


def _src_name(src) -> str:
    """Имя файла-источника без хвоста «(лист N)» / «(листы a–b)»."""
    return _SHEETS_TAIL_RX.sub("", str(src or "")).strip()


def _remember_src_kind(ctx: ReportContext, doc: ExtractedDoc, kind: str, date: str = "") -> None:
    """Запомнить вид документа doc по содержанию (и дату выписки) в
    ctx.provenance[SRC_KINDS_KEY]: для выписки — всегда, для другого вида — если
    вид по имени файла другой; запись, которая больше не нужна (вид по имени
    теперь совпадает), убирается."""
    if not kind or not isinstance(ctx.provenance, dict):
        return
    name = doc.path.name
    try:
        from ecodoc.intake import classify
        by_name = classify.classify_name(name).kind
    except Exception:                                   # noqa: BLE001 — вид не рушит приём
        by_name = ""
    kinds = ctx.provenance.get(SRC_KINDS_KEY)
    if kind != "egrul" and kind == by_name:
        if isinstance(kinds, dict):
            kinds.pop(name, None)
        return
    if not isinstance(kinds, dict):
        kinds = ctx.provenance[SRC_KINDS_KEY] = {}
    rec = {"kind": kind}
    if date and _DMY_RX.fullmatch(str(date).strip()):
        rec["date"] = str(date).strip()
    kinds[name] = rec


def _src_rec(ctx: ReportContext, src) -> dict:
    """Запись вида документа-источника (_remember_src_kind) или {}."""
    kinds = (ctx.provenance or {}).get(SRC_KINDS_KEY) if isinstance(ctx.provenance, dict) else None
    rec = kinds.get(_src_name(src)) if isinstance(kinds, dict) else None
    return rec if isinstance(rec, dict) else {}


def _src_kind(ctx: ReportContext, src, sink=None) -> str:
    """Вид документа-источника поля: записанный при приёме (по содержанию),
    иначе — из реестра источников площадки (sources.json рядом с хранилищем
    кандидатов sink), иначе — по имени файла (classify_name, старые базы)."""
    name = _src_name(src)
    kind = str(_src_rec(ctx, name).get("kind") or "")
    if kind:
        return kind
    site = getattr(getattr(sink, "store", None), "site_dir", None)
    if site:
        cache = sink.__dict__.setdefault("_src_kind_cache", {})
        if name not in cache:
            try:
                from ecodoc.intake import sources
                cache[name] = sources.kind_of(site, name)
            except Exception:                           # noqa: BLE001 — реестр не рушит приём
                cache[name] = ""
        if cache[name]:
            return cache[name]
    from ecodoc.intake import classify
    return classify.classify_name(name).kind


def _dmy_key(d) -> tuple:
    m = _DMY_RX.search(str(d or ""))
    return (int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else ()


def _newer_extract(ctx: ReportContext, org: Organization, attr: str, value: str,
                   doc: ExtractedDoc, sink=None) -> str:
    """Замена значения выписки более новой выпиской: источник поля — выписка
    ЕГРЮЛ/ЕГРИП (вид egrul) с известной датой формирования, документ doc —
    выписка с более поздней датой, значение не пользовательское и другое →
    «<файл прежней выписки>, выписка от <дата>»; «» — замены нет (дата
    какого-то документа неизвестна, выписка не новее, прежний источник — не
    выписка: тогда сомнение, _org_conflict)."""
    cur = str(getattr(org, attr, "") or "")
    if not cur or _same_value(attr, cur, value) or _user_how(ctx, attr, sink):
        return ""
    src = _src_name(_provenance_src(ctx, attr))
    if not src or src == doc.path.name:
        return ""
    old, new = _src_rec(ctx, src), _src_rec(ctx, doc.path.name)
    if old.get("kind") != "egrul" or new.get("kind") != "egrul":
        return ""
    od, nd = _dmy_key(old.get("date")), _dmy_key(new.get("date"))
    if not od or not nd or nd <= od:
        return ""
    return f"{src}, выписка от {old['date']}"


def _same_address(a, b) -> bool:
    """Один и тот же адрес в разной записи («ГОРОД САНКТ-ПЕТЕРБУРГ, УЛ.
    УСЛОВНАЯ, Д. 1» выписки и «г. Санкт-Петербург, ул. Условная, д. 1»
    карточки): улица и дом совпали (intake.insight.same_address)."""
    try:
        from ecodoc.intake.insight import same_address
        return same_address(a, b) is True
    except Exception:                                   # noqa: BLE001 — сверка не рушит приём
        return False


def _org_conflict(ctx: ReportContext, org: Organization, attr: str, value: str,
                  doc: ExtractedDoc, sink=None) -> str:
    """INT9-3 / М9-21 (волна ЗП-10): поле карточки занято другим значением НЕ
    пользователя из сильного источника (выписка ЕГРЮЛ, карточка реквизитов,
    выписка НВОС — _strong_src) или без источника, а документ организации
    (выписка ЕГРЮЛ своей организации, карточка реквизитов) даёт другое:
    карточка молча не меняется — строка сомнения и та же причина у кандидата
    (не тихий кандидат без причины). → строка; «» — расхождения двух документов
    нет (поле пусто, то же значение, ручной ввод — _keep_user_value, источник
    слабый — замена, тот же файл, тот же адрес в другой записи)."""
    cur = re.sub(r"\s+", " ", str(getattr(org, attr, "") or "")).strip()
    if not cur or not value or _same_value(attr, cur, value):
        return ""
    if _user_how(ctx, attr, sink):
        return ""
    src = _provenance_src(ctx, attr)
    if src and _src_name(src) == doc.path.name:
        return ""
    if src and not _strong_src(ctx, attr, sink):
        return ""
    if attr == "address" and _same_address(cur, value):
        return ""
    label = _ORG_LABEL.get(attr, attr)
    if not src:
        return (f"{label} в {doc.path.name} — «{value}», в карточке «{cur}» (источник не записан): "
                "карточка не изменена, выберите значение в найденных данных")
    where = f"{src}, ИИ-чтение" if _ai_src(ctx, attr) else src
    return (f"{label} в {doc.path.name} — «{value}», в карточке «{cur}» ({where}): два документа "
            "организации разошлись — карточка не изменена, выберите значение в найденных данных")


def _conflict_doubt(ctx: ReportContext, attr: str, value: str, doc: ExtractedDoc, sink, why: str) -> None:
    """Расхождение двух документов организации (_org_conflict): кандидат
    значения документа — NEW с причиной why (и запись прежнего приёма того же
    файла без решения), сомнение в отчёте приёма и extra._org_doubts (повторный
    приём строку в extra не дублирует — _doubt)."""
    from ecodoc.intake.candidates import NEW
    _sink_add(sink, attr, value, doc, state=NEW, reason=why)
    if sink is not None and getattr(sink, "store", None) is not None:
        for c in sink.store.items:
            if (c.key == f"organization.{attr}" and c.file == doc.path.name and c.state == NEW
                    and not c.reason and _same_value(attr, c.value, value)):
                c.reason = why
    _doubt(ctx, why)


def _strong_src(ctx: ReportContext, attr: str, sink=None) -> bool:
    """Источник поля, который карточка реквизитов молча не перебивает (два
    документа организации разошлись — вопрос пользователю, кандидат на
    выбор): выписка ЕГРЮЛ при любом чтении (приоритет ЕГРЮЛ > карточка) и
    детерминированное чтение карточки реквизитов / выписки НВОС. ИИ-чтение
    (by == "ai") карточки или выписки НВОС — слабый источник: детерминированное
    > ИИ. Ревью C23 № 2: адрес из выписки НВОС, прочитанный ИИ (краткая форма
    реестра «г Город, Условная наб, д 1 литера А, помещ 1-Н» без
    индекса и офиса), считался сильным, и полный адрес карточки «190000, …
    помещение 1-Н ОФИС 1» (эталон: карточка — источник реквизитов для
    титулов) при повторном приёме оставался лишь кандидатом. Источник, чей
    класс не разобрать, — сильный (не трогаем).

    Х-103 (волна ЗП-2, зона EX): ручной ввод — сильный источник. Раньше
    источник «введено пользователем (вкладка ОРГАНИЗАЦИЯ), …» классифицировался
    по имени (classify_name) как «прочее» → слабый, и повторный приём карточки
    реквизитов заменял введённое пользователем (строка «обновлено по карточке
    реквизитов, было …» в журнале, но значение терялось). Теперь by user /
    user-accepted, источник «введено пользователем» / «введено вручную» и
    принятый ручной кандидат хранилища (sink, crosscheck.manual) — сильный:
    карточка не перебивает, её значение — кандидат на выбор с сомнением
    (_keep_user_value).

    М9-20 (волна ЗП-10): вид источника — по виду документа, а не по имени
    файла (_src_kind: вид, записанный при приёме по содержанию, реестр
    источников площадки, имя — для старых баз). Выписка ЕГРЮЛ в «scan_01.pdf»
    или в «ul-<ОГРН>-<дата>.pdf» с сайта ФНС — сильный источник: карточка
    реквизитов её руководителя молча не заменяет."""
    if _user_how(ctx, attr, sink):
        return True
    src = _provenance_src(ctx, attr)
    if not src:
        return False
    try:
        kind = _src_kind(ctx, src, sink)
    except Exception:
        return True
    if kind == "egrul":
        return True
    if kind not in _STRONG_REQ_KINDS:
        return False
    return not _ai_src(ctx, attr)


def _card_replaces(ctx: ReportContext, org: Organization, attr: str, value: str,
                   sink=None) -> str:
    """Карточка реквизитов организации главнее договора/протокола/ИИ-чтения:
    возвращает источник заменяемого значения (для ИИ-чтения — с пометкой
    «ИИ-чтение»), если поле занято другим значением из более слабого
    источника (_strong_src); «» — замены нет (поле пусто, то же значение,
    источник неизвестен или сильный — тогда кандидат на выбор; ручной ввод
    пользователя — сильный, Х-103; sink — для ручного кандидата хранилища)."""
    cur = str(getattr(org, attr, "") or "")
    if not cur or _same_value(attr, cur, value):
        return ""
    src = _provenance_src(ctx, attr)
    if not src or _strong_src(ctx, attr, sink):
        return ""
    return f"{src}, ИИ-чтение" if _ai_src(ctx, attr) else src


def _same_value(attr: str, a, b) -> bool:
    """То же значение поля карточки: ИНН / КПП / ОГРН / ОКПО — по цифрам,
    телефон — по 10 цифрам, e-mail / ОКТМО — без регистра, текст (адрес, ФИО,
    должность) — без регистра, ё/е, кавычек и лишних пробелов. Одна функция
    сравнения с правилом «документ подтвердил выбор пользователя» —
    core/org_guard.same_org_value (волна ЗП-5, зона RQ, SEAM-1: ОКПО раньше
    сравнивался строкой без регистра, «1234 5678» ≠ «12345678»)."""
    from ecodoc.core import org_guard
    return org_guard.same_org_value(attr, a, b)


def _put_value(ctx: ReportContext, org: Organization, attr: str, value: str,
               doc: ExtractedDoc, sink=None, card: bool = False,
               reason: str = CARD_UPDATE_REASON) -> None:
    """Значение поля из документа организации: пустое поле заполняется
    (_set — кандидат NEW и провенанс); карточка реквизитов (card) заменяет
    значение из более слабого источника (договор/протокол/ИИ) с пометкой
    «обновлено по карточке реквизитов, было …» (extra._org_updated, кандидат
    ACCEPTED, строка отчёта); сильный источник (выписка ЕГРЮЛ; карточка /
    выписка НВОС, прочитанные детерминированно — _strong_src) или значение
    без источника не перебивается — кандидат на выбор; ИИ-чтение — слабый
    источник (ревью C23 № 2). Отклонённое пользователем значение не пишется
    ни в пустое поле, ни взамен занятого (ревью C2 № 4). Волна A, К2
    (КПП/ОГРН/e-mail/телефон); C23 — те же правила для адреса, руководителя,
    наименований из карточки. Х-103: значение, введённое пользователем, —
    сильный источник: карточка его не заменяет, её значение — кандидат на
    выбор с причиной и сомнение (_set → _keep_user_value); то же значение в
    карточке — подтверждение документом, источником поля становится карточка
    (как в workspace.record_org_evidence: документ подтвердил — источник он).
    Х-277: запись пользователя при этом остаётся пользовательской — by и
    value сохраняются (_confirm_user_provenance), иначе следующий документ с
    другим значением заменял бы выбор пользователя «по карточке».

    reason — начало пометки замены (по умолчанию «обновлено по карточке
    реквизитов»): выписка ЕГРЮЛ своей организации (_apply_extract, card=True)
    заменяет значение договора / протокола / ИИ-чтения с пометкой «обновлено
    по выписке ЕГРЮЛ (файл), было …» — приоритет «выписка > карточка >
    договор» (ревью ЗП-8: прежний руководитель из договора оставался в
    карточке, выписка давала лишь кандидата без причины).

    Волна ЗП-10 (INT9-3 / М9-21): значение другого документа организации не
    пользователя — выписки ЕГРЮЛ против карточки реквизитов и наоборот, выписки
    НВОС — или значение без источника выписка / карточка вслепую не заменяет и
    не оставляет тихим кандидатом: сомнение «<поле> в <файл> — «…», в карточке
    «…» (<источник>): два документа организации разошлись — карточка не
    изменена, выберите значение в найденных данных» и та же причина у
    кандидата (_org_conflict). Выписку заменяет только выписка с более поздней
    датой формирования — обе даты известны (_newer_extract)."""
    from ecodoc.intake.candidates import ACCEPTED, REJECTED
    if not value:
        return
    label = _ORG_LABEL.get(attr, attr)
    if _user_decision(sink, attr, value) == REJECTED:
        # пользователь это значение отклонил (или принял другое) —
        # ни в пустое поле, ни взамен занятого (ревью C2 № 4)
        _doubt(ctx, f"{label} {value} из {doc.path.name} ранее отклонён пользователем — в карточку не записан")
        return
    old_src = _card_replaces(ctx, org, attr, value, sink) if card else ""
    newer = ""
    if card and not old_src and str(reason or "").startswith(EXTRACT_UPDATE_REASON):
        # значение прежней выписки — заменяет только выписка с более поздней
        # датой формирования (обе даты известны, волна ЗП-10)
        old_src = newer = _newer_extract(ctx, org, attr, value, doc, sink)
    if old_src:
        old = str(getattr(org, attr, "") or "")
        setattr(org, attr, value)
        ctx.provenance[attr] = doc.path.name
        _note_page(ctx, doc, attr, value)
        dated = f", выписка от {_src_rec(ctx, doc.path.name).get('date')}" if newer else ""
        why = (f"{reason or CARD_UPDATE_REASON} ({doc.path.name}{dated}), "
               f"было «{old}» ({old_src})")
        if not isinstance(ctx.extra, dict):
            ctx.extra = {}
        ctx.extra.setdefault("_org_updated", []).append(f"{attr}: «{value}» — {why}")
        _note(ctx, f"✓ {label}: {value} — {why}")
        _sink_add(sink, attr, value, doc, state=ACCEPTED, reason=why)
    else:
        cur = str(getattr(org, attr, "") or "")
        if card and cur and _same_value(attr, cur, value) and (
                _weak_src(ctx, attr, doc) or _user_how(ctx, attr, sink)):
            # карточка подтверждает значение, взятое из договора/протокола/ИИ
            # или введённое пользователем: источником становится она
            # (приоритет выписка > карточка > договор, C23: КПП организации
            # пришёл из договора ТКО раньше карточки) — без пометки
            # «обновлено», значение то же. Х-277: значение пользователя
            # остаётся пользовательским (by и value сохраняются)
            if not _confirm_user_provenance(ctx, attr, doc, cur, doc_value=value):
                ctx.provenance[attr] = doc.path.name
            _note_page(ctx, doc, attr, value)
        # INT9-3 / М9-21: выписка ЕГРЮЛ против значения карточки реквизитов
        # (и наоборот), против значения без источника — не тихий кандидат, а
        # сомнение и причина у кандидата; карточка не меняется
        conflict = _org_conflict(ctx, org, attr, value, doc, sink) if card else ""
        _set(ctx, org, attr, value, doc, sink=sink)
        if conflict:
            _conflict_doubt(ctx, attr, value, doc, sink, conflict)


def _confirm_user_provenance(ctx: ReportContext, attr: str, doc: ExtractedDoc, value: str,
                             doc_value: str | None = None) -> bool:
    """Х-277 (одно правило с Х-249 workspace.record_org_evidence и Х-226
    extractor._set): документ подтвердил то же значение, которое ввёл или
    выбрал пользователь, — источником поля становится документ, но запись
    остаётся пользовательской: {**прежняя запись, "src": документ} (by
    «user» / «user-accepted» и value сохраняются; "confirmed_by" — документ,
    _user_how: «…, подтверждено документом <src>»). Значение сверено документом
    И остаётся выбором пользователя: следующий документ с другим значением —
    кандидат и сомнение (_keep_user_value), а не замена «по карточке».

    Прежний провенанс-строка «введено пользователем …» / «введено вручную»
    (старые базы) → {"src": документ, "by": "user", "entered": прежняя строка,
    "value"}; так же прежний src записи «введено …» сохраняется в "entered".
    Номер листа и цитата прежнего источника к документу не относятся:
    "page" — лист подтверждающего документа, "quote" снимается. Запись с
    "value" другого значения (поле с тех пор изменили) — устарела, не
    пользовательская. → True, если запись пользовательская и переписана;
    False — провенанс не пользовательский (вызывающий пишет имя файла, как
    раньше).

    Волна ЗП-5, зона RQ (OBJ-4 / SEAM-1): обёртка над одним правилом
    core/org_guard.confirm_user_provenance — та же функция и то же сравнение
    значений, что у сведений сверки (core/workspace._confirm_user_provenance);
    лист — page_of_value подтверждающего документа. Пустое "value" заполняется
    (было: оставалось "", и crosscheck._user_org_choice не узнавал выбор);
    прежний файл выбора — "picked_from" (П4-10). OBJ-5: запись выбора из ЭТОГО
    же документа (повторный приём того же файла) не меняется — документ сам
    себя не подтверждает: цитата и лист остаются, confirmed_by нет."""
    from ecodoc.core import org_guard
    # лист — по написанию значения в документе (doc_value): у пользователя оно
    # может отличаться кавычками / ё / пробелами, и лист по нему не находился
    return org_guard.confirm_user_provenance(
        ctx, attr, doc.path.name, value,
        page=page_of_value(doc, doc_value if doc_value else value))


def _weak_src(ctx: ReportContext, attr: str, doc: ExtractedDoc) -> bool:
    """Источник поля — не этот документ, записан и слабый (договор, протокол,
    ИИ-чтение любого документа, кроме выписки ЕГРЮЛ — _strong_src): карточка
    реквизитов главнее."""
    src = _provenance_src(ctx, attr)
    if not src or src == doc.path.name:
        return False
    return not _strong_src(ctx, attr)


def _put_position(ctx: ReportContext, org: Organization, value: str,
                  doc: ExtractedDoc, sink=None, reason: str = "") -> None:
    """Должность руководителя по метке карточки реквизитов («Генеральный
    директор» / ФИО) или из выписки ЕГРЮЛ своей организации. Умолчание
    датакласса («Генеральный директор» без провенанса) — «не задано»:
    заменяется значением по документу с провенансом, тогда
    core/org_guard.position_is_explicit видит, что должность подтверждена
    документом (зона O, заход 2: до этого провенанс director_position приём не
    писал никогда). Иная явная должность (C23):
    - введённая или выбранная пользователем — не перебивается: значение
      документа — кандидат с причиной, в отчёте приёма и extra._org_doubts —
      сомнение (_keep_user_value, Х-103; ревью ЗП-8: после перевода выписки на
      это правило расхождение с ЕГРЮЛ проходило молча);
    - из более слабого источника (договор, протокол, ИИ-чтение — _card_replaces)
      при reason (пометка замены: «обновлено по карточке реквизитов» /
      «обновлено по выписке ЕГРЮЛ») — заменяется с пометкой «…, было …», как
      ФИО руководителя той же карточки или выписки (_put_value): иначе новое
      ФИО стояло бы с прежней должностью из договора;
    - выписка ЕГРЮЛ против должности прежней выписки — замена, только если
      обе даты формирования известны и эта выписка новее (_newer_extract);
    - иначе (сильный источник — выписка ЕГРЮЛ / карточка реквизитов, источник
      не записан) — кандидат на выбор с причиной и сомнение (_org_conflict,
      волна ЗП-10: расхождение выписки и карточки проходило молча)."""
    from ecodoc.core.models import DEFAULT_DIRECTOR_POSITION
    from ecodoc.intake.candidates import ACCEPTED, REJECTED
    if not value:
        return
    attr = "director_position"
    cur = re.sub(r"\s+", " ", str(org.director_position or "")).strip()
    unset = not cur or (cur.lower() == DEFAULT_DIRECTOR_POSITION.lower()
                        and not _provenance_src(ctx, attr))
    _sink_once(sink, f"organization.{attr}", value, label=_ORG_LABEL[attr],
               file=doc.path.name, page=page_of_value(doc, value), exact=True, method="regex")
    if (not unset and _same_value(attr, cur, value)
            and _confirm_user_provenance(ctx, attr, doc, cur, doc_value=value)):
        # должность ввёл или выбрал пользователь, документ подтвердил то же
        # значение: одно правило с ФИО, КПП, адресом (_put_value) — запись
        # остаётся пользовательской (by, value), источник — документ; значение
        # пользователя не переписывается написанием документа
        _note_page(ctx, doc, attr, value)
        return
    if unset or _same_value(attr, cur, value):
        org.director_position = value
        ctx.provenance[attr] = doc.path.name
        _note_page(ctx, doc, attr, value)
        return
    old_src = _card_replaces(ctx, org, attr, value, sink) if reason else ""
    newer = ""
    if not old_src and str(reason or "").startswith(EXTRACT_UPDATE_REASON):
        old_src = newer = _newer_extract(ctx, org, attr, value, doc, sink)
    rejected = _user_decision(sink, attr, value) == REJECTED
    if old_src and not rejected:
        dated = f", выписка от {_src_rec(ctx, doc.path.name).get('date')}" if newer else ""
        why = f"{reason} ({doc.path.name}{dated}), было «{cur}» ({old_src})"
        org.director_position = value
        ctx.provenance[attr] = doc.path.name
        _note_page(ctx, doc, attr, value)
        if not isinstance(ctx.extra, dict):
            ctx.extra = {}
        ctx.extra.setdefault("_org_updated", []).append(f"{attr}: «{value}» — {why}")
        _note(ctx, f"✓ {_ORG_LABEL[attr]}: {value} — {why}")
        _sink_add(sink, attr, value, doc, state=ACCEPTED, reason=why)
        return
    # занято явным значением: ручной ввод — кандидат с причиной и сомнение
    # (кандидат уже добавлен выше — _keep_user_value даёт ему причину);
    # значение другого документа организации (выписка ЕГРЮЛ ↔ карточка
    # реквизитов) или без источника — тоже сомнение и причина (INT9-3 / М9-21)
    conflict = _org_conflict(ctx, org, attr, value, doc, sink) if reason and not rejected else ""
    if conflict:
        _conflict_doubt(ctx, attr, value, doc, sink, conflict)
        return
    _keep_user_value(ctx, attr, cur, value, doc, sink)


def _apply_names(ctx: ReportContext, org: Organization, ex: dict, doc: ExtractedDoc,
                 sink=None, source: str = "в выписке ЕГРЮЛ") -> None:
    """Наименования из документа организации (выписка ЕГРЮЛ, карточка
    реквизитов): полное главнее сокращённого из договора — та же организация
    («ООО «УСЛОВНОЕ»» ↔ «ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ
    "УСЛОВНОЕ"») — замена, краткое получает ОПФ; чужое имя при том же ИНН —
    не замена, а кандидат с причиной (ревью C1 № 7). Наименование, введённое
    пользователем, полным из документа молча не заменяется (Х-103): кандидат
    на выбор и сомнение."""
    from ecodoc.core.sanitize_records import (is_full_org_name, normalize_org_name,
                                              same_org_name, short_name_with_opf)
    ex_name = normalize_org_name(ex.get("name") or "")
    cur = str(org.name or "").strip()
    if ex_name:
        if not cur:
            _set(ctx, org, "name", ex_name, doc, sink=sink)
        elif same_org_name(cur, ex_name):
            if is_full_org_name(ex_name) and not is_full_org_name(cur) and _user_how(ctx, "name", sink):
                _sink_once(sink, "organization.name", ex_name, label="наименование",
                           file=doc.path.name, page=page_of_value(doc, ex.get("name") or ex_name),
                           exact=True, method="regex")
                _keep_user_value(ctx, "name", cur, ex_name, doc, sink)
            elif is_full_org_name(ex_name) and not is_full_org_name(cur):
                org.name = ex_name
                ctx.provenance["name"] = doc.path.name
                _note_page(ctx, doc, "name", ex.get("name") or ex_name)
                _sink_once(sink, "organization.name", ex_name, label="наименование",
                           file=doc.path.name, page=page_of_value(doc, ex.get("name") or ex_name),
                           exact=True, method="regex")
            elif (_same_value("name", cur, ex_name)
                  and _confirm_user_provenance(ctx, "name", doc, cur,
                                               doc_value=ex.get("name") or ex_name)):
                # то же наименование, которое ввёл или выбрал пользователь, —
                # подтверждение документом (одно правило с КПП / адресом / ФИО
                # руководителя той же карточки): источник — документ, запись
                # остаётся пользовательской
                _note_page(ctx, doc, "name", ex.get("name") or ex_name)
        else:
            _sink_once(sink, "organization.name", ex_name, label="наименование", file=doc.path.name,
                       page=page_of_value(doc, ex.get("name") or ex_name), exact=True, method="regex",
                       reason=f"{source} другое наименование, чем в карточке («{cur}») — проверьте")
            _keep_user_value(ctx, "name", cur, ex_name, doc, sink)    # введено вручную — и сомнение
    short = short_name_with_opf(org.name, org.short_name or ex.get("short_name") or "", org.inn)
    if short and short != (org.short_name or ""):
        org.short_name = short
        if not ctx.provenance.get("short_name"):
            ctx.provenance["short_name"] = doc.path.name


def _apply_extract(ctx: ReportContext, org: Organization, ex: dict,
                   doc: ExtractedDoc, sink=None) -> None:
    """Реквизиты из выписки ЕГРЮЛ/ЕГРИП своей организации (ИНН совпал) в
    карточку (детерминированный путь, работает и без ИИ): наименования —
    _apply_names; КПП, ОГРН, адрес, ФИО руководителя — по правилу «выписка >
    карточка > договор» (_put_value, card): пустое поле заполняется; значение
    более слабого источника (договор, протокол, ИИ-чтение) заменяется с
    пометкой «обновлено по выписке ЕГРЮЛ (файл), было …»; значение,
    введённое или выбранное пользователем, не меняется — кандидат с причиной и
    сомнение (_keep_user_value); то же значение — подтверждение документом
    (Х-226). Должность — то же правило (_put_position). ОКВЭД — только в
    пустое поле (подтверждение — как раньше). Значение карточки реквизитов,
    прежней выписки (не новее — _newer_extract) или без источника не
    заменяется: сомнение и причина у кандидата (_org_conflict, волна ЗП-10)."""
    _apply_names(ctx, org, ex, doc, sink, source="в выписке ЕГРЮЛ")
    why = f"{EXTRACT_UPDATE_REASON} {ex.get('kind') or 'ЕГРЮЛ'}"   # «обновлено по выписке ЕГРЮЛ»
    for attr in ("okved", "kpp", "ogrn", "address", "director_name", "director_position"):
        value = ex.get(attr)
        if not value:
            continue
        if attr == "director_position" and not org.is_individual:
            # умолчание датакласса («Генеральный директор» без источника) — «не
            # задано»: должность выписки («Директор», «Заместитель директора по …»)
            # его заменяет; должность договора — замена с пометкой; введённая
            # пользователем — кандидат и сомнение (одно правило с карточкой
            # реквизитов, _put_position)
            _put_position(ctx, org, value, doc, sink, reason=why)
            continue
        if attr in ("kpp", "ogrn", "address", "director_name"):
            _put_value(ctx, org, attr, value, doc, sink, card=True, reason=why)
            continue
        # выписка своей организации (ИНН совпал) подтверждает значение
        # пользователя (Х-226, _set confirm)
        _set(ctx, org, attr, value, doc, sink=sink, confirm=True)
    for note in ex.get("notes") or []:
        _doubt(ctx, f"{doc.path.name}: {note}")


# поля выписки ЕГРЮЛ, которые при отказе (выписка другой организации, ИНН не
# прочитан) уходят в кандидаты с причиной — отказ виден, а не тихая потеря
_EXTRACT_FIELDS = ("name", "short_name", "kpp", "ogrn", "address", "director_name",
                   "director_position", "okved")


def _read_extract(ctx: ReportContext, doc: ExtractedDoc) -> dict | None:
    """Разбор выписки ЕГРЮЛ/ЕГРИП (egrul.looks_like_extract → parse_extract):
    None — текст не выписка; словарь разбора — выписка. Ошибка разбора приём
    не рушит и не глушится: строка отчёта «выписка ЕГРЮЛ не разобрана (…)»,
    результат {"_error": …} (ИНН из такой выписки не берётся)."""
    from ecodoc.parsers import egrul
    try:
        if not egrul.looks_like_extract(doc.text):
            return None
    except Exception as e:                              # noqa: BLE001 — разбор не рушит приём
        _note(ctx, f"✖ {doc.path.name}: выписка ЕГРЮЛ не разобрана ({e})")
        return None
    try:
        ex = egrul.parse_extract(doc.text)
    except Exception as e:                              # noqa: BLE001
        _note(ctx, f"✖ {doc.path.name}: выписка ЕГРЮЛ не разобрана ({e})")
        return {"_error": str(e)}
    # распознана, но ничего не прочитано — дальше строка «ИНН … не найден»
    return ex or {"kind": "ЕГРЮЛ"}


def _composite_extract(ctx: ReportContext, doc: ExtractedDoc, ex: dict, ex_inn: str, sink=None) -> bool:
    """Составной файл: в начале — документ одной организации (ИНН в тексте ДО
    шапки выписки: декларация, отчёт, письмо), дальше — выписка ЕГРЮЛ/ЕГРИП
    ДРУГОЙ организации (ИНН выписки не среди ИНН документа той же длины).
    Какая из них — организация карточки, не известно (ИНН организации ещё не
    задан): карточку не заполнять (ревью ЗП-8: пустая карточка получала ИНН и
    наименование чужой выписки), ИНН документа и ИНН выписки — кандидаты на
    выбор с причиной, остальные реквизиты выписки — отклонены с той же
    причиной, строка отчёта приёма. → True — так и сделано."""
    from ecodoc.core.sanitize_records import requisite_values
    from ecodoc.intake.candidates import NEW, REJECTED
    from ecodoc.parsers import egrul
    if not ex_inn:
        return False
    m = egrul._EXTRACT_HEAD.search(str(doc.text or ""))
    if not m or not m.start():
        return False                                     # выписка с начала файла
    head = [x for x in requisite_values(doc.text[:m.start()], "inn") if len(x) == len(ex_inn)]
    if not head or ex_inn in head:
        return False
    reg = ex.get("kind") or "ЕГРЮЛ"
    who = ex.get("short_name") or ex.get("name") or "наименование не прочитано"
    why = (f"составной файл: документ с ИНН {', '.join(head)} и выписка {reg} другой организации "
           f"(ИНН {ex_inn}, {who}) — организация не определена, в карточку не принято; задайте ИНН "
           "организации (кандидаты на выбор) и примите выписку отдельным файлом")
    _note(ctx, f"✖ {doc.path.name}: {why}")
    for value in [*head, ex_inn]:
        _sink_add(sink, "inn", value, doc, state=NEW, reason=why)
    for attr in _EXTRACT_FIELDS:
        if ex.get(attr):
            _sink_add(sink, attr, str(ex[attr]), doc, state=REJECTED, reason=why)
    return True


def _take_extract(ctx: ReportContext, org: Organization, ex: dict, doc: ExtractedDoc,
                  own_inn: str, sink=None) -> None:
    """Выписка ЕГРЮЛ/ЕГРИП документом организации: реквизиты в карточку
    (_apply_extract) и в extra.egrul — только если ИНН выписки прочитан и равен
    ИНН организации. Отказ не молчит (принято + отклонено + сомнения = пришло):
    - ИНН в выписке не прочитан — «✖ <файл>: выписка ЕГРЮЛ распознана, ИНН
      организации в ней не найден — реквизиты не приняты»;
    - ИНН организации задан и другой — «✖ <файл>: выписка ЕГРЮЛ другой
      организации (ИНН …)»;
    в обоих случаях реквизиты выписки — кандидаты REJECTED с той же причиной.
    own_inn — ИНН организации ДО приёма этого документа (цифры)."""
    from ecodoc.intake.candidates import REJECTED
    if ex.get("_error"):
        return                                          # строка «не разобрана» уже в отчёте
    file = doc.path.name
    reg = ex.get("kind") or "ЕГРЮЛ"
    ex_inn = re.sub(r"\D", "", str(ex.get("inn") or ""))
    cur_inn = re.sub(r"\D", "", org.inn or "")
    why = ""
    if not ex_inn:
        why = f"выписка {reg} распознана, ИНН организации в ней не найден — реквизиты не приняты"
    elif own_inn and ex_inn != own_inn:
        who = ex.get("short_name") or ex.get("name") or "наименование не прочитано"
        why = (f"выписка {reg} другой организации (ИНН {ex_inn}, {who}); у организации ИНН {own_inn} — "
               "реквизиты не приняты")
    elif ex_inn != cur_inn:
        why = (f"выписка {reg} (ИНН {ex_inn}): ИНН организации в карточке не записан из неё — "
               "реквизиты не приняты, проверьте ИНН организации")
    if why:
        _note(ctx, f"✖ {file}: {why}")
        if not ex_inn:
            # почему ИНН не найден — оговорки разбора (таблица прочитана не до
            # конца, элемент адреса не распознан) в отчёт этого приёма
            for note in ex.get("notes") or []:
                _note(ctx, f"⚠ {file}: {note}")
        for attr in _EXTRACT_FIELDS:
            if ex.get(attr):
                _sink_add(sink, attr, str(ex[attr]), doc, state=REJECTED, reason=why)
        return
    _apply_extract(ctx, org, ex, doc, sink)
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    ctx.extra["egrul"] = {**ex, "_src": file}


def _apply_card(ctx: ReportContext, org: Organization, t: str, doc: ExtractedDoc,
                sink=None) -> None:
    """Карточка реквизитов НАШЕЙ организации (kind requisites, ИНН совпал):
    адрес, руководитель (ФИО и должность по метке), наименования — по парам
    «метка / значение» (sanitize_records.card_fields), детерминированно, без
    ИИ. Объект А: «Реквизиты УСЛОВНОЕ ООО.pdf» — «Юридический
    адрес» / «190000, … наб Условная, дом 1, литера А, помещение 1-Н ОФИС 1»,
    «Генеральный директор» / «Петров Петр Петрович» — раньше адрес и
    директор брались только из выписки ЕГРЮЛ (_apply_extract), и карточка
    после приёма оставалась с пустыми адресом и руководителем (ВОЛНА_A_T0,
    второй заход п. 3). Приоритет: выписка ЕГРЮЛ > карточка > договор/ИИ
    (_put_value). КПП/ОГРН карточки берёт правило «рядом со своим ИНН»
    (pick_requisite) — здесь не дублируются. Адрес — через clean_org_address
    (хвосты «e-mail/тел.», латиница в литерах). У ИП «Генеральный директор»
    из карточки не выводится (card_fields), должность даёт models.head_title.
    Волна B, зона C23."""
    from ecodoc.core.sanitize_records import card_fields, clean_org_address
    cf = card_fields(t)
    if not cf:
        return
    if cf.get("name") or cf.get("short_name"):
        _apply_names(ctx, org, {"name": cf.get("name", ""), "short_name": cf.get("short_name", "")},
                     doc, sink, source="в карточке реквизитов")
    addr = clean_org_address(cf.get("address") or "")
    if addr:
        _put_value(ctx, org, "address", addr, doc, sink, card=True)
    if cf.get("director_name"):
        _put_value(ctx, org, "director_name", cf["director_name"], doc, sink, card=True)
    if cf.get("director_position") and not org.is_individual:
        _put_position(ctx, org, cf["director_position"], doc, sink, reason=CARD_UPDATE_REASON)


def _take_party_value(ctx: ReportContext, org: Organization, attr: str, value: str,
                      doc: ExtractedDoc, sink, why: str, first: bool, kind: str = "contract") -> None:
    """Реквизит своей стороны договора: кандидат NEW (отказ программы с
    прошлого приёма того же значения — когда ИНН ещё не был задан или сторона
    не определялась — снимается; решения пользователя не трогаются) и, для
    первого своего значения, пустое поле с провенансом договора (занятое
    поле не перебивается: выписка/карточка главнее договора; занятое ручным
    вводом пользователя с другим значением — ещё и сомнение, Х-103)."""
    from ecodoc.intake.candidates import NEW, REJECTED
    label = _ORG_LABEL.get(attr, attr)
    if sink is not None:
        before = len(sink.added)
        sink.add(f"organization.{attr}", value, label=label, file=doc.path.name,
                 page=page_of_value(doc, value), exact=True, method="regex")
        if len(sink.added) > before:
            cand = sink.added[-1]
            if cand.state == REJECTED and cand.reason:
                cand.state, cand.reason = NEW, ""
    if first and getattr(org, attr, ""):
        _keep_user_value(ctx, attr, str(getattr(org, attr, "")), value, doc, sink)
    if first and not getattr(org, attr, ""):
        setattr(org, attr, value)
        ctx.provenance[attr] = doc.path.name
        _note_page(ctx, doc, attr, value)
        _note(ctx, f"✓ {label}: {value} — {_PARTY_WORD.get(kind, 'по договору')} {doc.path.name} ({why})")


_EMAIL_ASCII = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
_EMAIL_IDN = re.compile(r"[A-Za-z0-9._%+\-]+@[а-яё0-9\-]+(?:\.[а-яё0-9\-]+)*\.(?:рф|рус|москва|онлайн|сайт|дети)",
                        re.I)


def _garbled_email(value: str) -> bool:
    """E-mail, искажённый распознаванием: буквы разных алфавитов
    (вида «огg@uslоvnу-аdrеs.ги» вместо латинского org@uslovny-adres.ru —
    так OCR акта отходов прочитал e-mail организации). Годны латинский адрес
    и кириллический домен (…@сайт.рф)."""
    v = str(value or "").strip()
    return not (_EMAIL_ASCII.fullmatch(v) or _EMAIL_IDN.fullmatch(v))


def _fill_from_contract(ctx: ReportContext, org: Organization, doc: ExtractedDoc,
                        party: dict, sink=None, kind: str = "contract") -> None:
    """Договор (kind contract, не документ организации): реквизиты сторон по
    разбору sanitize_records.party_requisites — блок/колонка/роль своей
    стороны (ИНН организации) даёт свои КПП/ОГРН/e-mail/телефон кандидатами
    NEW и в пустое поле; значения другой стороны — кандидаты REJECTED с
    причиной «реквизит другой стороны (…)» и строка в отчёте приёма; сторона
    не определена (ИНН организации в договоре нет, роль/колонка не узнана,
    договор без ИНН сторон) — ничего своего не принимается, значение остаётся
    REJECTED с причиной (не тихая потеря). Объект А: договор ТКО с
    региональным оператором (л. 5: «Потребитель: <e-mail организации>», колонки
    реквизитов сторон, OCR без меток «ИНН») — e-mail/телефон Потребителя
    приходят кандидатами, e-mail и телефон оператора — никогда; первая
    редакция договора № N на другую организацию — её КПП, ОГРН, e-mail →
    REJECTED «рядом с чужим ИНН … — реквизит другой стороны (контрагента)».
    Раньше договор в
    детерминированном приёме не рассматривался вовсе (ВОЛНА_A_T0, второй
    заход п. 2, 4). Волна B, зона C23."""
    from ecodoc.core.sanitize_records import PARTY_OWN, REQUISITE_ATTRS
    from ecodoc.intake.candidates import ACCEPTED, REJECTED
    cleaned: list[tuple[str, str]] = []           # (поле, значение) — «убран из карточки» уже напечатано
    for c in ((ctx.extra or {}).get("_org_cleaned", []) if isinstance(ctx.extra, dict) else []):
        m = re.match(r"(\w+): «(.*?)» — ", str(c))
        if m:
            cleaned.append((m.group(1), m.group(2)))
    for attr in REQUISITE_ATTRS:
        label = _ORG_LABEL.get(attr, attr)
        taken = False
        for value, verdict, why in party.get("values", {}).get(attr, []):
            decided = _user_decision(sink, attr, value)
            if verdict == PARTY_OWN and attr == "kpp" and org.is_individual:
                verdict, why = "", f"КПП {value}: у индивидуального предпринимателя КПП не бывает — не принят"
            if verdict == PARTY_OWN and attr == "email" and _garbled_email(value):
                verdict, why = "", (f"e-mail {value}: буквы разных алфавитов — похоже на искажение при "
                                    "распознавании, не принят; проверьте и впишите вручную")
            if verdict == PARTY_OWN:
                if decided == REJECTED:
                    _doubt(ctx, f"{label} {value} из {doc.path.name} ранее отклонён пользователем — "
                                "в карточку не записан")
                    continue
                _take_party_value(ctx, org, attr, value, doc, sink, why, first=not taken, kind=kind)
                taken = True
                continue
            if decided in (ACCEPTED, REJECTED):
                continue                        # решение пользователя — не спорим
            cand = _sink_add(sink, attr, value, doc, state=REJECTED, reason=why)
            if cand is not None:
                # отказ «ИНН ещё не задан» с прошлого приёма — предварительный:
                # теперь причина известна точнее (решения пользователя — без причины)
                if cand.state == REJECTED and "ещё не задан" in cand.reason and cand.reason != why:
                    cand.reason = why
            if not any(a == attr and _same_value(attr, v, value) for a, v in cleaned):
                tail = "" if "не принят" in why else " — не принят"
                _note(ctx, f"✖ {why}{tail} ({doc.path.name})")


def _is_record_sheet(t: str) -> bool:
    """Лист записи ЕГРЮЛ/ЕГРИП (форма № Р50007) — egrul.looks_like_record_sheet;
    ошибка разбора приём не рушит."""
    try:
        from ecodoc.parsers import egrul
        return egrul.looks_like_record_sheet(t)
    except Exception:                                   # noqa: BLE001
        return False


# поля карточки, которые лист записи ЕГРЮЛ сам заполняет, когда они пусты и ОГРН
# совпал. Руководителя и должности нет: раздел листа о лице, имеющем право без
# доверенности, на настоящем образце не сверен (замечание ревью ЗП-1) — только
# кандидат с сомнением; появится образец — добавить сюда после теста на нём.
_RS_AUTOFILL = ("address", "name", "short_name")


def _apply_record_sheet(ctx: ReportContext, org: Organization, doc: ExtractedDoc, sink=None) -> None:
    """Лист записи ЕГРЮЛ (ПЛ-14, сверка P1-8): датированный источник
    ИЗМЕНЁННОГО реквизита. ИНН организации в листе нет — принимается, только
    если ОГРН листа равен ОГРН организации в карточке:
    - ОГРН совпал: пустое поле карточки заполняется (провенанс — файл, в отчёте
      «по листу записи ЕГРЮЛ от ДД.ММ.ГГГГ»); поле занято другим значением — не
      перезаписывается, новое значение — кандидат с датой записи в причине и
      сомнение в отчёте (вопрос пользователю: ручной ввод молча не меняется);
    - ОГРН в карточке пуст — сведения только кандидатами с сомнением «ОГРН
      листа записи не с чем сверить»;
    - ОГРН другой — отказ «лист записи другой организации» (кандидаты REJECTED
      с причиной, строка отчёта).
    Запись листа — в extra.egrul_records ({ogrn, grn, record_date, changes,
    _src}; verified False — ОГРН не сверен). ИНН и ФИО заявителя (физического
    лица) парсер листа не отдаёт.

    Руководитель и его должность из листа записи (замечание ревью ЗП-1) в
    пустое поле сами не пишутся: раздел листа о лице, имеющем право без
    доверенности, на настоящем образце не сверен (в материалах только листы о
    смене адреса) — кандидат на выбор и сомнение; поля, которые лист заполняет
    сам, — _RS_AUTOFILL. Прекращение полномочий и неоднозначность раздела
    (notes, director_ended парсера) — сомнения в отчёте; совпало прекращённое
    ФИО с руководителем в карточке — отдельное сомнение."""
    from ecodoc.core.sanitize_records import _req_norm
    from ecodoc.intake.candidates import REJECTED
    from ecodoc.parsers import egrul
    try:
        rec = egrul.parse_record_sheet(doc.text)
    except Exception as e:                              # noqa: BLE001 — разбор не рушит приём
        _note(ctx, f"✖ {doc.path.name}: лист записи ЕГРЮЛ не разобран ({e})")
        return
    if not rec:
        return
    file = doc.path.name
    reg = rec.get("kind") or "ЕГРЮЛ"
    date = rec.get("record_date", "")
    where = f"лист записи {reg}" + (f" от {date}" if date else "")
    by_where = "по листу" + where[len("лист"):]           # «по листу записи ЕГРЮЛ от …»
    ogrn = rec.get("ogrn", "")
    own_ogrn = _req_norm("ogrn", org.ogrn)
    changes = dict(rec.get("changes") or {})
    shown = ", ".join(f"{_ORG_LABEL.get(a, a)} «{v}»" for a, v in changes.items()) or "изменённых реквизитов нет"

    def cand(attr, value, *, state=None, reason=""):
        if sink is None:
            return
        kw = {"state": state} if state else {}
        sink.add(f"organization.{attr}", value, label=_ORG_LABEL.get(attr, attr), file=file,
                 page=page_of_value(doc, value), exact=True, method="regex", reason=reason, **kw)

    if not ogrn or (own_ogrn and ogrn != own_ogrn):
        why = (f"лист записи другой организации ({where}): ОГРН {ogrn} "
               f"({rec.get('name') or 'наименование не прочитано'}), у организации ОГРН {own_ogrn} — не принят"
               if ogrn else
               f"{where}: ОГРН в листе не прочитан — сведения не приняты, проверьте вручную")
        _note(ctx, f"✖ {file}: {why} ({shown})")
        for attr, value in changes.items():
            _sink_add(sink, attr, value, doc, state=REJECTED, reason=why)
        return
    entry = {"kind": reg, "ogrn": ogrn, "grn": rec.get("grn", ""), "record_date": date,
             "record": rec.get("record", ""), "name": rec.get("name", ""), "changes": changes,
             "verified": bool(own_ogrn), "_src": file}
    ended = [e for e in rec.get("director_ended") or [] if isinstance(e, dict)]
    if ended:
        entry["director_ended"] = ended
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    recs = [r for r in ctx.extra.get("egrul_records") or []
            if isinstance(r, dict) and not (r.get("_src") == file and r.get("grn") == entry["grn"])]
    ctx.extra["egrul_records"] = recs + [entry]
    for note in rec.get("notes") or []:
        _doubt(ctx, f"{file} ({where}): {note}")
    for e in ended:
        if e.get("name") and _same_value("director_name", org.director_name, e["name"]):
            _doubt(ctx, f"руководитель в карточке «{org.director_name}» — {by_where} ({file}) его полномочия "
                        "прекращены: проверьте руководителя в карточке")
    if not own_ogrn:
        why = (f"{where}: ОГРН листа записи {ogrn} не с чем сверить — ОГРН организации в карточке не задан; "
               "проверьте, что лист этой организации")
        _doubt(ctx, f"{file}: {why} ({shown}) — в карточку не записано")
        for attr, value in changes.items():
            cand(attr, value, reason=why)
        return
    for attr, value in changes.items():
        label = _ORG_LABEL.get(attr, attr)
        cur = str(getattr(org, attr, "") or "")
        if attr == "director_position":
            from ecodoc.core.models import DEFAULT_DIRECTOR_POSITION
            if cur.strip().lower() == DEFAULT_DIRECTOR_POSITION.lower() and not _provenance_src(ctx, attr):
                cur = ""                                # умолчание датакласса — «не задано»
        if not cur:
            if _user_decision(sink, attr, value) == REJECTED:
                _doubt(ctx, f"{label} {value} из {file} ({where}) ранее отклонён пользователем — "
                            "в карточку не записан")
                continue
            if attr not in _RS_AUTOFILL:
                why = (f"{where}: {label} «{value}» — раздел листа записи о лице, имеющем право без "
                       "доверенности, на настоящем образце не сверен; в карточку не записан — проверьте и примите")
                cand(attr, value, reason=why)
                _doubt(ctx, f"{label} {by_where} ({file}) — «{value}»: в карточку не записан, новое значение — "
                            "кандидат на выбор (раздел о руководителе листа записи не сверен на настоящем образце)")
                continue
            setattr(org, attr, value)
            ctx.provenance[attr] = file
            _note_page(ctx, doc, attr, value)
            cand(attr, value)
            _note(ctx, f"✓ {label}: {value} — {by_where} ({file})")
        elif _same_value(attr, cur, value):
            cand(attr, value)
        else:
            src = _provenance_src(ctx, attr) or "источник не записан"
            why = (f"{where}: {label} изменён — «{value}»; в карточке «{cur}» ({src}) — "
                   "карточка не изменена, проверьте и примите новое значение")
            cand(attr, value, reason=why)
            _doubt(ctx, f"{label} {by_where} ({file}) — «{value}», в карточке «{cur}» ({src}): карточка не "
                        "изменена, новое значение — кандидат на выбор")


def _party_inn_notes(ctx: ReportContext, doc: ExtractedDoc, inns: list[str], own_inn: str,
                     kind: str) -> None:
    """ИНН документа двух сторон в карточку не берётся никогда (сторон две) —
    не молча (ПЛ-13): ИНН организации ещё не задан — строка отчёта приёма с
    ИНН документа («сторона не определена»); ИНН организации уже взят из ЭТОГО
    документа прежним приёмом (до правки счёт / акт услуг считался документом
    организации: ИНН исполнителя ложился в пустую карточку) — сомнение, поле не
    трогаем (ручной ввод и решения пользователя не перезаписываются молча)."""
    if kind not in _PARTY_KINDS:
        return
    what = {"contract": "договор", "accounting": "счёт / акт услуг", "attorney": "доверенность",
            "act": "акт"}.get(kind, "документ двух сторон")
    if not own_inn:
        if inns:
            _note(ctx, f"✖ ИНН {', '.join(inns)} ({doc.path.name}, {what}): ИНН организации ещё не задан — "
                       "сторона не определена, в карточку не принят; задайте ИНН организации и примите "
                       "документ заново")
        return
    if _provenance_src(ctx, "inn") == doc.path.name and not _ai_src(ctx, "inn"):
        _doubt(ctx, f"ИНН {own_inn} записан в карточку из {doc.path.name} ({what} — документ двух сторон, "
                    "ИНН из него не берётся): проверьте, что это ИНН организации, а не исполнителя "
                    "или контрагента")


def _fill_from_doc(ctx: ReportContext, doc: ExtractedDoc,
                   scope: str = "all", sink=None) -> None:
    """scope — категория раздельной загрузки (см. analyzer.analyze_docs):
    реквизиты/объекты берём только при 'all'/'org' — счета-фактуры из партии
    «справки» не загрязняют карточку организации."""
    t = doc.text
    org: Organization = ctx.organization

    own_doc = False
    party = None
    record_sheet = False
    extract = None                                      # разбор выписки ЕГРЮЛ/ЕГРИП (_read_extract)
    if scope in ("all", "org"):
        from ecodoc.core.sanitize_records import party_requisites, requisite_values
        from ecodoc.intake.candidates import REJECTED
        kind = _doc_kind(doc)
        # лист записи ЕГРЮЛ (ПЛ-14) разбирает только свой парсер (_apply_record_sheet):
        # ИНН организации в нём нет, первый ИНН по тексту — заявителя (физлица)
        record_sheet = _is_record_sheet(t)
        own_doc = False if record_sheet else _own_document(doc, kind)
        # ИНН документа: наш, если он в тексте есть (в договоре первым может
        # стоять контрагент); иначе первый по тексту (с пробелами внутри тоже)
        inns = requisite_values(t, "inn")
        own_inn = re.sub(r"\D", "", org.inn or "")
        inn = own_inn if own_inn and own_inn in inns else (inns[0] if inns else "")
        # выписка ЕГРЮЛ/ЕГРИП: ИНН — только из разбора выписки (строка «ИНН
        # юридического лица» / «ИНН» раздела учёта в налоговом органе). Первый
        # ИНН текста выписки — личный 12-значный ИНН руководителя (или ИНН
        # участника): при пустом ИНН организации он ложился в карточку, и
        # организация становилась ИП. ИНН в выписке не прочитан — ИНН не берётся.
        # Так — только когда документ САМ выписка (вид egrul или старая
        # распечатка); выписка в приложении к документу организации другого
        # вида (декларация, отчёт ПЭК) ИНН документа не заменяет — она
        # принимается, только если её ИНН совпал с карточкой (_take_extract)
        extract = _read_extract(ctx, doc) if own_doc else None
        if extract is not None and (kind == "egrul" or _old_print_extract(doc, kind)):
            inn = re.sub(r"\D", "", str(extract.get("inn") or ""))
            # составной файл «документ одной организации + выписка другой» при
            # незаданном ИНН организации: карточку не заполнять, оба ИНН — на
            # выбор (_composite_extract)
            if not own_inn and not extract.get("_error") and _composite_extract(ctx, doc, extract, inn, sink):
                own_doc, extract, inn = False, None, ""
        # вид документа по содержанию (и дата выписки) — для силы источника его
        # полей при следующих документах (_strong_src по виду, а не по имени; М9-20)
        if extract is not None and (kind == "egrul" or _old_print_extract(doc, kind)):
            _remember_src_kind(ctx, doc, "egrul", str(extract.get("extract_date") or ""))
        elif not record_sheet:
            _remember_src_kind(ctx, doc, kind)
        own = own_inn or inn
        # договор (не документ организации): стороны по ИНН организации, роли
        # и колонкам (C23). Без ИНН организации своя сторона не определяется —
        # первый попавшийся ИНН здесь за свой не берётся, в отличие от
        # документов самой организации
        # то же — «карточка реквизитов» / документ по подсказке, в котором по
        # содержанию видны две стороны договора (ЗБ-97, второй заход: лист
        # реквизитов договора ТКО под именем «Реквизиты.jpg»)
        # счёт, акт услуг, УПД, доверенность, акт (ПЛ-13) — так же, как договор:
        # стороны по ИНН организации; ИНН не задан — ничего своего не принимается
        sheet = "" if own_doc or record_sheet or kind in _PARTY_KINDS else _two_party_sheet(doc, kind)
        if not own_doc and not record_sheet and (kind in _PARTY_KINDS or sheet):
            party = party_requisites(t, own_inn, (org.name, org.short_name))
            if sheet:
                _note(ctx, f"⚠ {doc.path.name}: не карточка одной организации — {sheet}; реквизиты "
                           "разобраны по сторонам, как в договоре (свои — по ИНН организации)")
        # повторный приём: унаследованные из ЭТОГО документа чужие КПП/ОГРН/
        # e-mail/телефон убираются с причиной (и из договора, который больше
        # не считается документом организации); старые кандидаты из него без
        # решения — тоже с отказом программы
        _clean_stale_requisites(ctx, org, t, doc, own_doc, sink=sink, party=party)
        _migrate_old_candidates(sink, t, doc, own_inn if party is not None else own, party=party)

    if scope in ("all", "org") and own_doc:
        from ecodoc.core.sanitize_records import (REQUISITE_ATTRS, okpo_codes, okpo_near_inn,
                                                  okpo_problem, pick_requisite,
                                                  stale_okpo_reason)
        # ИНН: ключевой реквизит — при расхождении с карточкой (устав и лист
        # записи с разными ИНН) это вопрос пользователю, как и раньше; а вот
        # КПП/ОГРН/контакты из документа другой организации ниже отклоняются.
        # Х-226: карточка реквизитов / выписка ЕГРЮЛ с тем же ИНН, что ввёл или
        # выбрал пользователь, — подтверждение (_set confirm), как у КПП/ОГРН
        confirms = kind in _CONFIRM_KINDS and bool(inn) and inn == own
        _set(ctx, org, "inn", inn, doc, sink=sink, confirm=confirms)
        # карточка реквизитов НАШЕЙ организации (ИНН совпал) — главнее
        # договоров/протоколов: занятое из них поле заменяется с пометкой
        card = kind == "requisites" and bool(inn) and inn == own
        # КПП/ОГРН/e-mail/телефон — только рядом со своим ИНН, когда в документе
        # несколько организаций (волна A, К2: КПП и e-mail контрагента из договора
        # № N ложились в карточку организации первым вхождением)
        for attr in REQUISITE_ATTRS:
            if attr == "kpp" and org.is_individual:    # у ИП КПП не бывает
                continue
            value, rejected, others = pick_requisite(t, own, attr)
            for val, why in rejected:
                _sink_add(sink, attr, val, doc, state=REJECTED, reason=why)
            for val in others:                          # второй e-mail/телефон нашего блока
                if sink is not None:
                    sink.add(f"organization.{attr}", val, label=_ORG_LABEL.get(attr, attr),
                             file=doc.path.name, page=page_of_value(doc, val), exact=True,
                             method="regex")
            _put_value(ctx, org, attr, value, doc, sink, card=card)
        if card:
            # адрес, руководитель, наименования — по парам «метка / значение»
            # карточки (C23: раньше только из выписки ЕГРЮЛ)
            _apply_card(ctx, org, t, doc, sink)
        # ОКПО — только рядом (±300 знаков) с НАШИМ ИНН (этап 1, П6, СР-ЗАЯВ З8):
        # объект А — ОКПО контрагента пришёл из первой редакции договора, где
        # рядом его ИНН, в карточку организации
        okpo = okpo_near_inn(t, own)
        if org.okpo and org.okpo != okpo and _provenance_src(ctx, "okpo") in ("", doc.path.name):
            # миграция: чужой ОКПО, записанный из ЭТОГО документа до правила
            # «рядом со своим ИНН», при повторном приёме убирается с причиной
            # (ревью C1 № 11; объект А — ОКПО контрагента из договора № N)
            stale = stale_okpo_reason(org, t, doc.path.name)
            if stale:
                old = org.okpo
                org.okpo = ""
                ctx.provenance.pop("okpo", None)
                ctx.extra.setdefault("_org_cleaned", []).append(f"okpo: «{old}» — {stale}")
                _note(ctx, f"✖ {stale}")
        _set(ctx, org, "okpo", okpo, doc, sink=sink, confirm=confirms)
        if sink is not None:
            # ОКПО в документе есть, но не рядом со своим ИНН (чужая сторона
            # договора): не молчать — кандидат-сомнение с причиной (ревью C1 № 4)
            for code in okpo_codes(t):
                if code == okpo:
                    continue
                sink.add("organization.okpo", code, label=_ORG_LABEL["okpo"],
                         file=doc.path.name, page=page_of_value(doc, code), exact=True,
                         method="regex", reason=okpo_problem(t, code, own))
        _set(ctx, org, "oktmo", _first(RE_OKTMO, t), doc, sink=sink, confirm=confirms)
        _set(ctx, org, "okved", _first(RE_OKVED, t), doc, sink=sink, confirm=confirms)
        # выписка ЕГРЮЛ/ЕГРИП: ОКВЭД (основной), даты, руководитель — детерминированно;
        # только если ИНН выписки прочитан и совпал с ИНН организации (ревью C1 № 6);
        # иначе — строка отчёта приёма, а не молчаливый отказ
        if extract is not None:
            try:
                _take_extract(ctx, org, extract, doc, own_inn, sink)
            except Exception as e:                      # noqa: BLE001 — приём не рушится, но и не молчит
                _note(ctx, f"✖ {doc.path.name}: выписка ЕГРЮЛ не разобрана ({e})")
    elif party is not None:
        # договор: своя сторона — кандидаты и пустые поля, чужая — отказ с
        # причиной (C23); ИНН из договора не берётся (сторон две)
        _fill_from_contract(ctx, org, doc, party, sink, kind=kind)
        _party_inn_notes(ctx, doc, inns, own_inn, kind)
    elif record_sheet:
        # лист записи ЕГРЮЛ: изменённые реквизиты — по ОГРН организации (ПЛ-14)
        _apply_record_sheet(ctx, org, doc, sink)

    if scope in ("all", "org"):
        # объект(ы) НВОС — формат по core/nvos (единое правило для всей программы)
        from ecodoc.core import nvos
        from ecodoc.core.sanitize_records import code_text_site_problem
        for code in nvos.find_all(t):
            if not any(o.code == code for o in ctx.objects):
                # объект «без кода», заведённый по разрешению на строительство,
                # получает код — второй объект не плодим (объект А:
                # код из отчёта ПЭК ложился рядом с объектом по РНС, а потом
                # объект с РНС и кадастром терялся при очистке)
                obj = next((o for o in ctx.objects if not (o.code or "").strip()), None)
                if obj is not None:
                    # … но не код ДРУГОЙ площадки (ЗБ-96): рядом с кодом документ
                    # называет иной кадастровый номер или другой дом той же улицы
                    # (отчёт завода «…Условная набережная, д. 5» при стройке по
                    # РНС на соседнем участке) — код заводится отдельным объектом,
                    # объект РНС остаётся, строка в отчёте приёма. В приёме этот
                    # разбор идёт раньше ИИ: без проверки код завода ложился на
                    # объект РНС до сверки площадок в analyzer._merge_objects
                    why = code_text_site_problem(obj, code, t)
                    if why:
                        obj = None
                        _note_object(ctx, f"⚠ {why} ({doc.path.name})")
                if obj is not None:
                    obj.code, obj.region_code = code, code.split("-")[0]
                    if "подлежит" in str(getattr(obj, "status", "") or "").lower():
                        obj.status = ""
                else:
                    obj = NVOSObject(code=code, region_code=code.split("-")[0])
                    ctx.objects.append(obj)
                ctx.provenance.setdefault("objects", []).append(
                    {"code": code, "src": doc.path.name,
                     "page": page_of_value(doc, code)})
                _note_page(ctx, doc, f"objects[{code}].code", code)

    if scope not in ("all", "acts", "passports", "waste"):
        return

    # коды ФККО -> ПОДСКАЗКИ (extra.fkko_seen), а НЕ позиции движения.
    # Раньше каждый встреченный код превращался в пустую строку движения —
    # у пользователя копились десятки нулевых позиций-мусора. Движение
    # наполняется только справками-актами (или вручную); найденные коды
    # сохраняем как справочную информацию для подстановки.
    names = _fkko_names()
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    seen = ctx.extra.setdefault("fkko_seen", [])
    seen_codes = {s.get("fkko") for s in seen if isinstance(s, dict)}
    for m in RE_FKKO.finditer(t):
        digits = re.sub(r"\s", "", m.group(1))
        if not _fkko_valid(digits) or digits in seen_codes:
            continue
        # контекст перед числом — если это телефон/реквизит счёта, пропускаем
        before = t[max(0, m.start() - 40):m.start()].lower()
        if _NONFKKO_CTX.search(before):
            continue
        seen_codes.add(digits)
        seen.append({"fkko": digits, "name": names.get(digits, ""),
                     "src": doc.path.name})


def _fkko_valid(digits: str) -> bool:
    """Похоже ли 11-значное число на реальный код ФККО (а не ОКТМО/шум).

    ФККО: 11 цифр, первая — блок (1–9), последняя — класс опасности.
    В отчётах о движении отходов участвуют только классы 1–5 (0 — групповые
    заголовки каталога, не позиции). Отсекаем «круглые» коды с длинными
    хвостами нулей и коды с чрезмерным повтором одной цифры (шум OCR/таблиц).
    """
    if len(digits) != 11 or not digits.isdigit():
        return False
    if digits[0] == "0":                     # реальные ФККО начинаются с 1–9
        return False
    if digits[-1] not in "12345":            # класс опасности 1–5
        return False
    # блоки ФККО 7/8/9 имеют ограниченный набор подгрупп — отсекаем «телефонные»
    # префиксы (79…, 89…, 78… и т.п.), которые структурно не бывают ФККО
    _SUBGROUPS = {"7": "12345", "8": "1234", "9": "12345"}
    if digits[0] in _SUBGROUPS and digits[1] not in _SUBGROUPS[digits[0]]:
        return False
    if digits.count("0") >= 6:               # групповой заголовок / круглый шум
        return False
    if max(digits.count(d) for d in set(digits)) >= 7:  # почти одна цифра
        return False
    return True


def _fkko_names() -> dict:
    """Код ФККО → наименование (из справочника частых отходов)."""
    try:
        from ecodoc.core.refdata import common_wastes
        return {w["fkko"]: w.get("name", "") for w in common_wastes()}
    except Exception:
        return {}


_OBJ_LABEL_MAX = 80          # наименование объекта без кода в строке «Объекты НВОС»


def _objects_line(ctx: ReportContext) -> str:
    """Строка «Объекты НВОС» отчёта приёма (ЗП3-9).

    Было: объект с пустым кодом считался «некорректным» — «⚠ некорректный код,
    удалите кнопкой в «Данные → Объекты НВОС»». Объект без кода (стройка до
    постановки на учёт) — законное состояние базы: на объектах Б и В
    (ЭКОДОК-7) программа советовала удалить ЕДИНСТВЕННЫЙ настоящий
    объект. Стало: объект без кода — «<наименование или адрес> (без кода НВОС —
    подлежит постановке на учёт)»; объект-фантом из пересказа проектного
    документа (sanitize_records.project_phantom_objects, ЗП3-10) — та же
    запись с пометкой «похоже, заведён из пересказа проектного документа …:
    проверьте»; непустой код не по формату НВОС и не кадастровый номер —
    «⚠ код «…» не по формату НВОС … — проверьте». Совета «удалите» нет: решает
    пользователь (вкладка, «Проверка данных»)."""
    from ecodoc.render.xmlutil import _is_nvos_code
    try:
        from ecodoc.core.sanitize_records import project_phantom_objects
        phantoms = {p["index"]: p for p in project_phantom_objects(ctx)}
    except Exception:                                   # noqa: BLE001 — отчёт не рушится
        phantoms = {}
    objs = []
    for i, x in enumerate(ctx.objects or []):
        if x is None:
            continue
        code = str(getattr(x, "code", "") or "").strip()
        if not code:
            label = re.sub(r"\s+", " ", str(x.name or x.address or "").strip()) or "объект без наименования"
            if len(label) > _OBJ_LABEL_MAX:
                label = label[:_OBJ_LABEL_MAX - 1].rstrip(" ,.;") + "…"
            ph = phantoms.get(i)
            if ph:
                objs.append(f"{label} (без кода НВОС — похоже, заведён из пересказа проектного документа "
                            f"рядом с объектом {ph['near_code']}: проверьте в «Данные → Объекты НВОС»)")
            else:
                objs.append(f"{label} (без кода НВОС — подлежит постановке на учёт)")
        elif _is_nvos_code(code) or re.fullmatch(r"\d{2}:\d{2}:\d{6,7}:\d+", code):
            objs.append(code)
        else:
            objs.append(f"⚠ код «{code}» не по формату НВОС (NN-NNNN-NNNNNN-X) — "
                        "проверьте в «Данные → Объекты НВОС»")
    return f"Объекты НВОС: {', '.join(objs) or '—'}"


def summary(ctx: ReportContext) -> str:
    """Краткий отчёт о том, что распозналось, — для проверки человеком."""
    o = ctx.organization
    lines = [
        "── Распознано из приложенных документов ──",
        f"ИНН: {o.inn or '—'}   КПП: {o.kpp or '—'}   ОГРН: {o.ogrn or '—'}",
        f"ОКТМО: {o.oktmo or '—'}   ОКПО: {o.okpo or '—'}   ОКВЭД: {o.okved or '—'}",
        _objects_line(ctx),
        f"Движение отходов: {len(ctx.wastes)} позиций (из справок-актов); "
        f"встречено кодов ФККО в документах: "
        f"{len((ctx.extra or {}).get('fkko_seen', []))} (как подсказки)",
    ]
    # изменения карточки за этот приём: замена по карточке реквизитов,
    # убранные чужие реквизиты (волна A, К2) — не молча
    notes = list(getattr(ctx, "_org_notes", None) or [])
    if notes:
        lines.append("Реквизиты организации — изменения при приёме:")
        lines.extend(f"  {n}" for n in notes)
        try:
            ctx.__dict__["_org_notes"] = []
        except Exception:
            pass
    # объект с кодом заведён отдельно от объекта по РНС (другая площадка, ЗБ-96)
    obj_notes = list(getattr(ctx, "_obj_notes", None) or [])
    if obj_notes:
        lines.append("Объекты НВОС — замечания при приёме:")
        lines.extend(f"  {n}" for n in obj_notes)
        try:
            ctx.__dict__["_obj_notes"] = []
        except Exception:
            pass
    errs = ctx.provenance.get("_errors")
    if errs:
        lines.append("Ошибки чтения: " + "; ".join(errs))
    lines.append("⚠ Проверьте значения и заполните массы/объёмы вручную.")
    return "\n".join(lines)
