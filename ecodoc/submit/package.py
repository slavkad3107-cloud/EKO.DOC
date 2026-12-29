"""Сборка пакета к подаче отчёта в ЛК Природопользователя РПН.

Пакет = XML + печатная форма + при подаче представителем — файлы МЧД +
ЧЕКЛИСТ с пошаговой памяткой «что подписать и куда загрузить».
Автоотправку не делаем (см. ecodoc/submit/__init__.py).

Что за XML и что чек-лист о нём обещает (В-034, умолчание «в»):
- 2-ТП (отходы) — конверт DATA_PACKET_NI по образцу экспорта Модуля
  природопользователя; загрузка такого файла в ЛКПП программой не
  проверялась (вход через Госуслуги, официальных XSD нет) — шаг «Импорт XML»
  остаётся с этой пометкой и запасным путём «заполните по печатной форме»;
- декларация НВОС и отчёт ПЭК — внутренний XML программы
  (<ДекларацияНВОС>, <ОтчётПЭК>), кабинет его не примет: отчёт заполняется
  в ЛКПП по печатной форме пакета, шага «Импорт XML» нет.
Шаг «Импорт XML» печатается, только если в пакете действительно лежит XML с
корнем DATA_PACKET_NI. Переключатель — build_package(lkpp_xml=...) или
ctx.extra['lkpp_xml']: "unverified" (умолчание) | "print" (XML форм ЛКПП в
пакет не кладётся, подача только по печатной форме — вариант «б» В-034).

МЧД задаётся в ctx.extra['mchd'] = {
    "path": "путь к EMCHD_1 .xml (схема 003)",
    "sig_path": "путь к откреплённой подписи доверителя .sig (необязательно)",
    "number": "номер доверенности (для поля «Реквизиты доверенности» в ЛКПП)",
    "powers": ["RPNDZ_REPORT", ...],
    "doveritel": "ИП Иванов И.И. (ИНН ...)",
    "predstavitel": "ИП Петров П.П. (ИНН ...)"}
"""
from __future__ import annotations

import shutil
from pathlib import Path

from lxml import etree

from .xml_check import check_xml, read_report

_LKPP_INSTR = "https://lk.rpn.gov.ru/instructions"
_LKPP_OPER = "https://lk.rpn.gov.ru/operators-page"


_POWER_REPORT = "RPNDZ_REPORT"


_LKPP_FORMS = ("declaration-nvos", "pek", "2tp-waste")


_LKPP_ENVELOPE_FORMS = ("2tp-waste",)
_ENVELOPE_ROOT = "DATA_PACKET_NI"






LKPP_XML_MODES = ("unverified", "print")
LKPP_XML_DEFAULT = "unverified"


def _lkpp_xml_mode(ctx, lkpp_xml=None) -> str:
    """Режим XML для форм ЛКПП: аргумент build_package → ctx.extra['lkpp_xml'] →
    умолчание. Неизвестное значение — умолчание (не молчаливое «print»)."""
    mode = lkpp_xml
    if mode is None:
        extra = getattr(ctx, "extra", None)
        mode = extra.get("lkpp_xml") if isinstance(extra, dict) else None
    mode = str(mode or "").strip().lower()
    return mode if mode in LKPP_XML_MODES else LKPP_XML_DEFAULT




DRAFT_PREFIX = "ЧЕРНОВИК_"
_NOT_REQUIRED_PREFIX = "НЕ_ТРЕБУЕТСЯ_"
DRAFT_HEAD = "ЧЕРНОВИК — не подавать"





DRAFT_BLOCK_HEAD = "**⛔ Пакет — ЧЕРНОВИК**"
DRAFT_STOP = "не подавайте и не подписывайте, пока не устранено:"
DRAFT_REBUILD = "После исправления данных соберите пакет заново."
DRAFT_ALSO = "Кроме того, файлы выпущены черновиком"
DRAFT_STEPS_NOTE = ("_Пакет — ЧЕРНОВИК: шаги ниже — только после устранения причин из начала "
                    "чек-листа и новой сборки пакета._")


def _is_draft_name(name) -> bool:
    """Имя файла формы — черновик: «ЧЕРНОВИК_…» или «НЕ_ТРЕБУЕТСЯ_ЧЕРНОВИК_…»."""
    core = Path(str(name or "")).name
    if core.startswith(_NOT_REQUIRED_PREFIX):
        core = core[len(_NOT_REQUIRED_PREFIX):]
    return core.startswith(DRAFT_PREFIX)


def draft_reasons(report, files: dict | None = None, year=None) -> list[str]:
    """Почему пакет — ЧЕРНОВИК (пусто — чистовик). П4-16 (волна ЗП-5): пакет
    из ЧЕРНОВИК_-файлов выходил «✅ preflight без ошибок — … подпишите УКЭП»
    — build_package не смотрел report.draft_reasons() (декларация НВОС, ПЭК,
    2-ТП: объект без кода НВОС, невзятые в расчёт записи и пр.).

    Причины — report.draft_reasons() (у форм, где он есть); их нет, а файлы
    выпущены с префиксом ЧЕРНОВИК_ (генератор решил сам; год не указан —
    имя «ЧЕРНОВИК_<форма>») — причина по именам файлов. Сбой
    draft_reasons() — тоже по именам файлов. Причину по именам файлов
    генератор пишет в сам файл формы (пометка «ЧЕРНОВИК» на титуле / в XML) —
    туда и отсылает текст; раздел 1 ЧЕКЛИСТ.md — preflight, причин черновика
    там нет (М5-26)."""
    reasons: list[str] = []
    fn = getattr(report, "draft_reasons", None)
    if callable(fn):
        try:
            reasons = [" ".join(str(r).split()) for r in (fn() or []) if str(r or "").strip()]
        except Exception:
            reasons = []
    if not reasons:
        names = [Path(str(p)).name for p in (files or {}).values() if p]
        drafts = [n for n in names if _is_draft_name(n)]
        if drafts:
            year = year or getattr(getattr(report.ctx, "period", None), "year", None)
            reasons = ["не указан отчётный год" if not year else
                       "файлы формы выпущены как " + DRAFT_PREFIX + " (" + ", ".join(drafts)
                       + ") — причину см. в самом файле формы (пометка «ЧЕРНОВИК»)"]
    return list(dict.fromkeys(reasons))


def build_package(report, out_root, year=None, force: bool = False,
                  lkpp_xml: str | None = None, xml_schemas: dict | None = None) -> dict:
    """Собрать папку пакета к подаче. Возвращает {dir, files, issues, errors,
    checklist, mchd, blocked, destination, draft, draft_reasons}.

    draft / draft_reasons (П4-16): у формы есть причины черновика
    (report.draft_reasons() или файлы ЧЕРНОВИК_) — пакет подавать нельзя:
    destination["next"] — «пакет — ЧЕРНОВИК: не подавайте, пока не
    устранено: …», ready_message — с ⛔ вместо «✅ … подпишите», первая
    строка ЧЕКЛИСТ.md — «ЧЕРНОВИК — не подавать».

    При ошибках preflight файлы НЕ выпускаются без force: пакет с ошибками
    выглядит готовым к подаче, а его завернут в приёмке.

    lkpp_xml — режим XML форм ЛКПП (см. LKPP_XML_MODES; None — из
    ctx.extra['lkpp_xml'], иначе умолчание "unverified").
    destination — {where, xml_import}: xml_import=True, только если в пакете
    лежит XML-конверт Модуля и чек-лист предлагает «Импорт XML» (загрузка
    программой не проверялась) — по нему CLI/GUI пишут итоговую строку."""
    ctx = report.ctx
    o = ctx.organization
    year = year or ctx.period.year
    stem = f"{report.code}_{year}" if year else f"ЧЕРНОВИК_{report.code}"
    pkg = Path(out_root) / f"{(o.inn or 'org')}_{stem}"
    pkg.mkdir(parents=True, exist_ok=True)
    mode = _lkpp_xml_mode(ctx, lkpp_xml)

    issues = report.validate()
    errors = [i for i in issues if i.level == "error"]

    files: dict[str, Path] = {}
    if errors and not force:
        dest = _package_destination(report.code, files, mode, issued=False)
        drafts = draft_reasons(report, files, year)
        checklist = _write_checklist(pkg, report, issues, files, {}, dest, drafts)
        return {"dir": pkg, "files": files, "issues": issues, "errors": errors,
                "checklist": checklist, "mchd": {}, "blocked": True,
                "destination": _dest_summary(dest, drafts),
                "draft": bool(drafts), "draft_reasons": drafts,
                "note": (f"Файлы не выпущены: {len(errors)} ошибок preflight. "
                         f"Исправьте данные (см. ЧЕКЛИСТ.md) или соберите "
                         f"пакет принудительно.")}

    skip_xml = mode == "print" and report.code in _LKPP_FORMS
    if getattr(report, "has_xml", True) and not skip_xml:
        try:
            files["xml"] = report.render_xml(pkg / f"{stem}.xml")
        except NotImplementedError:
            pass
    try:
        files["print"] = report.render_print(pkg / f"{stem}.xlsx")
    except NotImplementedError:
        pass




    issues = _with_render_issues(report, issues)
    errors = [i for i in issues if i.level == "error"]

    mchd = _copy_mchd(ctx, pkg)
    xml_check = (check_xml(report.code, files["xml"], xml_schemas, expected_year=year)
                 if files.get("xml") else None)
    dest = _package_destination(report.code, files, mode, issued=True, xml_check=xml_check)
    drafts = draft_reasons(report, files, year)
    if xml_check:
        dest["xml_check"] = xml_check
        if xml_check["status"] in ("invalid", "error"):
            drafts.append(xml_check["message"])
    checklist = _write_checklist(pkg, report, issues, files, mchd, dest, drafts)
    return {"dir": pkg, "files": files, "issues": issues, "errors": errors,
            "checklist": checklist, "mchd": mchd, "blocked": False, "xml_check": xml_check,
            "destination": _dest_summary(dest, drafts),
            "draft": bool(drafts), "draft_reasons": drafts}


def _with_render_issues(report, issues) -> list:
    """issues (Issue preflight) + замечания рендера формы (server.
    render_issues_unique — общий помощник окна и командной строки) без
    повторов по (level, field, message)."""
    from ecodoc.core.models import Issue
    from ecodoc.core.issues import render_issues_unique
    out = list(issues or [])
    seen = {(i.level, i.field, i.message) for i in out}
    for d in render_issues_unique(report):
        k = (d["level"], d["field"], d["message"])
        if k not in seen:
            seen.add(k)
            out.append(Issue(*k))
    return out


def draft_next(reasons, not_required: bool = False) -> str:
    """Что делать с пакетом-черновиком (П4-16): «пакет — ЧЕРНОВИК: не
    подавайте, пока не устранено: <причины>» — вместо шагов подачи.
    not_required — форма объекту не нужна (пакет собран принудительно): не
    «устраните и соберите заново», а «форма объекту не нужна — не подавайте;
    кроме того, файлы выпущены черновиком: <причины>» (F:GEN-4 (б))."""
    why = "; ".join(str(r) for r in (reasons or []) if str(r or "").strip()) \
        or "причины — в начале ЧЕКЛИСТ.md"
    if not_required:
        return f"форма объекту не нужна — не подавайте; кроме того, файлы выпущены черновиком: {why}."
    return (f"пакет — ЧЕРНОВИК: не подавайте, пока не устранено: {why}. После исправления "
            f"данных соберите пакет заново.")


def _dest_summary(dest: dict, drafts: list | None = None) -> dict:
    """Итог для CLI/GUI: {where, xml_import, lkpp, next, draft, draft_reasons};
    next — что делать с пакетом после чистого preflight (текст после «✅
    preflight без ошибок — »), тот же, что шаги ЧЕКЛИСТ.md. Раньше CLI и GUI
    для любой формы писали «можно загружать XML в ЛКПП» — и для
    ПЭК/декларации (XML внутренний), и для кадастра СПб и форм Росстата (не
    ЛКПП; ревью ЗП-1, зона SUB). Пакет — ЧЕРНОВИК (drafts, П4-16) — next
    «пакет — ЧЕРНОВИК: не подавайте…» (draft_next), draft=True."""
    where = dest["where"]
    xml_import = bool(dest.get("xml_import"))
    lkpp = where == _LKPP_WHERE
    drafts = [str(r) for r in (drafts or []) if str(r or "").strip()]
    if drafts:
        return {"where": where, "xml_import": xml_import, "lkpp": lkpp,
                "next": draft_next(drafts), "draft": True, "draft_reasons": drafts}
    if xml_import:
        nxt = ("после сверки можно загружать XML в ЛКПП для проверки полей. Загрузку такого файла "
               "программа не проверяла — если кабинет его не примет, заполните "
               "отчёт по печатной форме (шаги — в ЧЕКЛИСТ.md).")
    elif lkpp:
        nxt = ("заполните отчёт в ЛКПП по печатной форме пакета и подпишите УКЭП; "
               "XML в кабинет не загружается (шаги — в ЧЕКЛИСТ.md).")
    else:
        nxt = f"куда подавать: {where}; порядок — в ЧЕКЛИСТ.md."
    return {"where": where, "xml_import": xml_import, "lkpp": lkpp, "next": nxt,
            "draft": False, "draft_reasons": []}


def ready_message(destination: dict | None) -> str:
    """Итоговая строка CLI/GUI для пакета без ошибок preflight — по
    res['destination'] build_package. Нет destination (результат старой
    версии) — без обещаний про загрузку в ЛКПП. Пакет — ЧЕРНОВИК
    (destination["draft"], П4-16) — «⛔ пакет — ЧЕРНОВИК: не подавайте…»,
    без «✅» и «подпишите»."""
    d = destination or {}
    if d.get("draft"):
        return "⛔ " + (d.get("next") or draft_next(d.get("draft_reasons")))
    nxt = d.get("next") or "порядок подачи — в ЧЕКЛИСТ.md."
    return "✅ preflight без ошибок — " + nxt


def _xml_root(path) -> str:
    """Корень только полностью прочитанного XML. Файл закрывается до переименования."""
    try:
        return read_report(path)[0].tag
    except (OSError, etree.LxmlError, ValueError, TypeError):
        return ""


def _package_destination(code: str, files: dict, mode: str, issued: bool, xml_check=None) -> dict:
    """Адресат и шаги для чек-листа собранного пакета.

    «Импорт XML» обещается, только если XML-конверт Модуля (корень
    DATA_PACKET_NI) действительно лежит в пакете: файлы выпущены, а XML не
    сформировался или оказался другим — шаги «заполните по печатной форме».
    Пакет заблокирован preflight (issued=False) — шаги по форме как есть:
    они описывают подачу после исправления ошибок."""
    dest = _destination(code, mode)
    if not (dest.get("xml_import") and issued):
        return dest
    xml = files.get("xml")
    if not xml:
        return _lkpp_manual("XML-конверт для этой формы в пакете не сформирован.")
    result = xml_check or check_xml(code, xml)
    if result["root"] != _ENVELOPE_ROOT:
        return _lkpp_manual("XML пакета — не конверт Модуля природопользователя "
                            "(DATA_PACKET_NI), загрузить его в кабинет нельзя.")
    if result["purpose"] != "envelope" or result["status"] in ("error", "invalid"):
        return _lkpp_manual("Не используйте XML пакета до устранения ошибок проверки.")
    return dest


_LKPP_LOGIN = (f"1. Войдите в ЛКПП ({_LKPP_INSTR.rsplit('/', 1)[0]}) через "
               f"ЕСИА/Госуслуги.")
_LKPP_SIGN = ("4. Подпишите отчёт **УКЭП** и отправьте. Статус — в «Мои отчёты» "
              "(цель «Принято»).")


_LKPP_STEPS = [
    _LKPP_LOGIN,
    "2. **Мои отчёты → «Новый отчёт»** → выберите форму → **«Импорт XML»/"
    "«Загрузить из файла»** и укажите XML из этого пакета. Загрузку такого "
    "файла программа не проверяла: если кабинет файл не принял — заполните "
    "отчёт в интерфейсе кабинета по печатной форме из этого пакета.",
    "3. Проверьте подтянувшиеся данные, при необходимости дозаполните в интерфейсе.",
    _LKPP_SIGN,
    f"5. Требования к формату XML — {_LKPP_OPER} и {_LKPP_INSTR}.",
]


def _lkpp_manual_steps(xml_note: str) -> list[str]:
    """Подача в ЛКПП без загрузки файла: отчёт заполняется в интерфейсе
    кабинета по печатной форме пакета (декларация НВОС, ПЭК; любая форма ЛКПП,
    если XML-конверта в пакете нет)."""
    return [
        _LKPP_LOGIN,
        "2. **Мои отчёты → «Новый отчёт»** → выберите форму и заполните отчёт в "
        "интерфейсе кабинета по печатной форме из этого пакета. " + xml_note,
        "3. Сверьте введённое с печатной формой: коды, количества, суммы, реквизиты.",
        _LKPP_SIGN,
    ]


_LKPP_WHERE = "Личный кабинет природопользователя (ЛКПП РПН)"
_LKPP_INNER_LABEL = ("внутренний XML программы — в ЛКПП не загружается; отчёт "
                     "заполняется в кабинете по печатной форме")
_LKPP_INNER_NOTE = ("XML пакета — внутренний формат программы, загрузить его в "
                    "кабинет нельзя.")
_LKPP_PRINT_LABEL = ("Печатная форма — по ней заполняется отчёт в кабинете "
                     "(сам файл не подаётся)")


def _lkpp_manual(xml_note: str = _LKPP_INNER_NOTE) -> dict:
    return {"where": _LKPP_WHERE, "xml_label": _LKPP_INNER_LABEL,
            "print_label": _LKPP_PRINT_LABEL, "xml_import": False,
            "steps": _lkpp_manual_steps(xml_note)}


def _destination(code: str, lkpp_xml: str = LKPP_XML_DEFAULT) -> dict:
    """Куда и как подаётся конкретная форма: {where, xml_label, steps,
    xml_import, [print_label]}.

    Раньше чек-лист всем предлагал «Импорт XML в ЛКПП» — включая кадастр СПб
    (подсистема правительства города) и статистические формы Росстата, а
    декларации НВОС и ПЭК — с подписью «конверт Модуля природопользователя»,
    хотя их XML внутренний (<ДекларацияНВОС>, <ОтчётПЭК>) и кабинет его не
    примет. Теперь «Импорт XML» — только у 2-ТП (отходы), с честной пометкой
    «загрузка программой не проверялась» (В-034, умолчание «в»)."""
    from ecodoc.core.applicability import FZ89_ST18
    inner = ("внутренний XML программы — для ЛКПП не годится, "
             "подавайте печатную форму")
    if code in _LKPP_FORMS:
        if code in _LKPP_ENVELOPE_FORMS and lkpp_xml != "print":
            return {"where": _LKPP_WHERE,
                    "xml_label": ("XML по образцу экспорта Модуля природопользователя "
                                  "(DATA_PACKET_NI); загрузка в ЛКПП программой не "
                                  "проверялась"),
                    "print_label": ("Печатная форма — сверка с XML; по ней же "
                                    "заполняется отчёт в кабинете, если XML не принят"),
                    "xml_import": True, "steps": list(_LKPP_STEPS)}
        if lkpp_xml == "print":
            return _lkpp_manual("XML в пакет не включён (режим подачи по печатной "
                                "форме).")
        return _lkpp_manual()
    if code == "waste-report-iii":





        return {
            "where": "справочный документ — отдельно не подаётся; данные "
                     "переносятся в раздел 4 отчёта ПЭК (форма «pek»)",
            "xml_label": inner,
            "steps": [
                "1. Отдельной формы для этих сведений нет (приказ № 30 отменён с "
                f"01.01.2021): по {FZ89_ST18['iii']} ст. 18 ФЗ-89 они входят в отчёт ПЭК.",
                "2. Перенесите листы «Движение отходов» (табл. 4.2) и «Получатели» "
                "(табл. 4.3) в раздел 4 отчёта ПЭК — сформируйте форму «pek».",
                "3. Отчёт ПЭК подаётся до 25 марта в ЛКПП (федеральный надзор) "
                "или в орган субъекта РФ (региональный надзор).",
            ]}
    if code == "cadastre-spb":
        return {
            "where": "подсистема «Ведение регионального кадастра отходов» ГИС СПб "
                     "(или kadastr@kpoos.gov.spb.ru)",
            "xml_label": inner,
            "steps": [
                "1. Войдите в подсистему кадастра отходов на портале Правительства СПб "
                "(вход по УКЭП организации).",
                "2. Заполните формы 1–5 по данным печатной формы из этого пакета.",
                "3. Подпишите УКЭП и отправьте; при недоступности подсистемы — "
                "подписанный .xlsx на kadastr@kpoos.gov.spb.ru.",
                "4. Для ЛО и других регионов действует свой порядок — сверьте с "
                "региональным НПА.",
            ]}
    if code == "2tp-air":
        return {
            "where": "территориальный орган Росприроднадзора по месту объекта (ЛКПП)",
            "xml_label": "внутренний XML программы, импорт в ЛКПП не поддерживается",
            "xml_import": False,
            "steps": [
                _LKPP_LOGIN,
                "2. Выберите 2-ТП (воздух) за отчётный год отдельно для каждого объекта. "
                "С отчёта за 2026 год действует приказ Росстата № 589 от 02.10.2026.",
                "3. Заполните форму в кабинете по данным первичного учёта. "
                "Сводка ЭКО.DOC за 2026 год и далее служит только для сверки.",
                _LKPP_SIGN,
            ]}
    if code == "2tp-water":
        return {
            "where": "Бассейновое водное управление Росводресурсов",
            "xml_label": "внутренний XML программы, импорт не проверен",
            "steps": [
                "1. Уточните у территориального органа Росводресурсов способ подачи и местные пороги.",
                "2. Перенесите сведения в актуальную форму 2-ТП (водхоз) в Модуле респондента "
                "Росводресурсов или в указанной этим органом системе.",
                "3. Проверьте объёмы и единицы измерения, затем подпишите и отправьте отчёт.",
            ]}
    if code == "4-oos":
        org = "территориальный орган Росстата"
        return {
            "where": f"{org} (форма статистического наблюдения)",
            "xml_label": inner,
            "steps": [
                f"1. Форма сдаётся в {org}, а не в ЛКПП.",
                "2. Используйте систему сбора отчётности респондента "
                "или личный кабинет "
                "респондента websbor.rosstat.gov.ru.",
                "3. Перенесите данные из печатной формы пакета, подпишите УКЭП, отправьте.",
            ]}
    return {"where": "уточните адресата по основанию формы",
            "xml_label": inner,
            "steps": ["1. Способ подачи для этой формы в программе не описан — "
                      "сверьте с НПА из раздела «основание»."]}


def _deadline(code: str, year, ctx=None) -> str:
    """Срок сдачи для ЧЕКЛИСТ.md; ctx — для документа «на год вперёд»
    (декларация о сточных водах: год декларации, а не отчётный год базы)."""
    try:
        from ecodoc.calendar.engine import deadline_note
        return deadline_note(code, year or 0, ctx=ctx)
    except Exception:
        return ""


def _copy_mchd(ctx, pkg: Path) -> dict:
    e = ctx.extra if isinstance(ctx.extra, dict) else {}
    m = e.get("mchd") or {}
    if not m:
        return {}
    out = dict(m)
    for key in ("path", "sig_path"):
        src = m.get(key)
        if src and Path(src).exists():
            dst = pkg / Path(src).name
            try:
                shutil.copy2(src, dst)
                out[key + "_copied"] = str(dst)
            except OSError:
                pass
    return out


def _xml_lines(check) -> list[str]:
    lines = []
    if check:
        lines.append("### Проверка XML\n")
        lines.append(check["message"])
        if check["sha256"]:
            lines.append(f"- SHA-256 XML `{check['sha256']}`")
        for name, digest in check["schema_hashes"].items():
            lines.append(f"- SHA-256 `{name}` `{digest}`")
        if check["errors"]:
            lines.append("Первые замечания проверки\n")

            lines.extend("    " + item for item in check["errors"])
        lines.append("")
    return lines


def refresh_xml_check(path, previous, current) -> bool:
    """Обновить блок в существующем чек-листе после наложения штампа на XML."""
    from ecodoc.core.atomic import write_text_atomic
    if not previous or not current:
        return False
    if previous == current:
        return True
    try:
        path = Path(path)
        text = path.read_text(encoding="utf-8")
        old, new = ("\n".join(_xml_lines(item)) for item in (previous, current))
        if text.count(old) != 1:
            return False
        write_text_atomic(path, text.replace(old, new))
        return True
    except (OSError, UnicodeError):
        return False


def _write_checklist(pkg: Path, report, issues, files, mchd, dest=None, drafts=None) -> Path:
    """ЧЕКЛИСТ.md пакета. drafts — причины черновика (draft_reasons, П4-16):
    первая строка — «# ЧЕРНОВИК — не подавать» и перечень причин, шаги
    подачи — с пометкой «после устранения». Слова «файлы с префиксом
    ЧЕРНОВИК_» — только когда файлы выпущены; пакет не выпущен (ошибки
    preflight, files пуст) — «файлы не выпущены» (М5-26, F:GEN-4 (а))."""
    o = report.ctx.organization
    errors = [i for i in issues if i.level == "error"]
    warns = [i for i in issues if i.level == "warning"]
    is_rep = bool(mchd)
    if dest is None:
        dest = _destination(report.code)
    drafts = [str(r) for r in (drafts or []) if str(r or "").strip()]
    lines = []
    if drafts:
        lines.append(f"# {DRAFT_HEAD}\n")
        what = (f"файлы с префиксом {DRAFT_PREFIX}" if files
                else "файлы не выпущены" + (" — сначала исправьте ошибки из раздела 1" if errors else ""))
        if files and not any(_is_draft_name(str(p)) for p in files.values() if p):
            what = "не пройдена проверка XML" if dest.get("xml_check", {}).get("errors") else "см. причины ниже"
        lines.append(f"{DRAFT_BLOCK_HEAD} ({what}): {DRAFT_STOP}")
        for r in drafts:
            lines.append(f"- {r}")
        lines.append(f"\n{DRAFT_REBUILD}\n")
    lines.append(f"# Чек-лист подачи — {report.title}\n")
    lines.append(f"Организация: **{o.name}** (ИНН {o.inn})  ·  отчётный год: "
                 f"{report.ctx.period.year or '— НЕ УКАЗАН'}\n")
    lines.append(f"**Куда подавать:** {dest['where']}\n")
    note = _deadline(report.code, report.ctx.period.year, report.ctx)
    if note:
        lines.append(f"**Срок:** {note}\n")

    lines.append("## 1. Проверка перед подачей (preflight)\n")
    if errors:
        lines.append("**❌ ОШИБКИ — исправьте до подачи (РПН отклонит):**")
        for i in errors:
            lines.append(f"- ✖ [{i.field}] {i.message}")
        lines.append("")
    if warns:
        lines.append("**⚠ Предупреждения — проверьте:**")
        for i in warns:
            lines.append(f"- ⚠ [{i.field}] {i.message}")
        lines.append("")
    if not errors and not warns:
        lines.append("См. причины черновика в начале чек-листа.\n" if drafts
                     else "✅ Ошибок и предупреждений нет.\n")

    lines.append("## 2. Файлы пакета\n")
    if not files:
        lines.append("- (файлы не выпущены: сначала исправьте ошибки из раздела 1)")
    for kind, p in files.items():
        label = {"xml": dest["xml_label"],
                 "print": dest.get("print_label")
                 or "Печатная форма (проверка глазами, не для подачи)"}.get(kind, kind)
        lines.append(f"- `{Path(p).name}` — {label}")
    if not any(k == "xml" for k in files) and files:
        if report.code in _LKPP_FORMS:
            lines.append("- (XML в пакет не включён — отчёт заполняется в кабинете по "
                         "печатной форме, см. раздел 3)")
        else:
            lines.append("- (XML не формируется — эта форма загрузкой файла не подаётся)")
    lines.append("")

    lines.extend(_xml_lines(dest.get("xml_check")))
    lines.append(f"## 3. Как подать: {dest['where']}\n")
    if drafts:
        lines.append(f"{DRAFT_STEPS_NOTE}\n")
    for step in dest["steps"]:
        lines.append(step)
    lines.append("")

    if is_rep:
        lines.append("## 4. Подача представителем по МЧД\n")
        powers = [str(p).upper() for p in (mchd.get("powers") or [])]
        has_report = _POWER_REPORT in powers
        lines.append(f"- Доверитель: {mchd.get('doveritel', '—')}")
        lines.append(f"- Представитель (подписант): {mchd.get('predstavitel', '—')}")
        lines.append(f"- Номер МЧД: **{mchd.get('number', '— указать')}**")
        lines.append(f"- Полномочия: {', '.join(powers) or '—'}")
        if not has_report:
            lines.append(f"  - ❌ **НЕТ кода `{_POWER_REPORT}`** — без него отчётность подать "
                         "нельзя. Выпустите/дополните МЧД (код «Формирование и подписание "
                         "отчётности через ЛКП»).")
        else:
            lines.append(f"  - ✅ есть `{_POWER_REPORT}` — покрывает 2-ТП, декларацию НВОС, ПЭК.")
        lines.append("- Порядок в ЛКПП: **Сведения об организации → Должностное лицо → "
                     "«Является руководителем» = НЕТ → «Реквизиты доверенности» = номер МЧД**; "
                     "загрузите файл МЧД (`.xml`) в «Скан-образ доверенности» (+ `.sig` "
                     "доверителя в «Подпись доверенности»). Отчёт подписывается УКЭП "
                     "представителя.")
        lines.append("- Рекомендуется заранее загрузить МЧД в распределённый реестр ФНС/ЕСИА "
                     "(пройдёт форматно-логический контроль). МЧД — формат EMCHD_1, схема 003.")
        lines.append("")
    else:
        lines.append("## 4. Подпись\n")
        from ecodoc.core.places import json_place
        where = json_place("машиночитаемая доверенность (МЧД)")
        lines.append("- Отчёт подписывается **УКЭП** руководителя/ИП. Если подаёт "
                     f"представитель, приложите МЧД с кодом полномочия `{_POWER_REPORT}`. "
                     f"Где заполнить — {where}.")
        lines.append("")

    lines.append("---")
    lines.append("_Автоотправка по API РПН в ЭКО.DOC не реализована намеренно: нужна "
                 "индивидуальная заявка на OD@rpn.gov.ru под ОГРН и подпись через "
                 "КриптоПро. Приложение готовит пакет — подача и подпись за пользователем._")

    path = pkg / "ЧЕКЛИСТ.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def checklist_not_required_draft(text: str) -> str:
    """ЧЕКЛИСТ.md пакета формы, которая объекту НЕ НУЖНА (собран
    принудительно, файлы НЕ_ТРЕБУЕТСЯ_), с причинами черновика (F:GEN-4 (б)):
    главное — «форма не нужна, не подавайте»; блок черновика не требует
    «устраните и соберите пакет заново» — его требование заменяется на
    «Кроме того, файлы выпущены черновиком (…):», строки «После исправления
    данных соберите пакет заново.» и пометка шагов подачи «только после
    устранения… и новой сборки» снимаются. Причины черновика остаются
    справкой. Текст без блока черновика — без изменений."""
    out: list[str] = []
    lines = str(text or "").split("\n")
    k = 0
    while k < len(lines):
        ln = lines[k]
        if ln.startswith(DRAFT_BLOCK_HEAD) and ln.rstrip().endswith(DRAFT_STOP):
            out.append("Кроме того, причины черновика формы (файлы не выпущены):"
                       if "файлы не выпущены" in ln else f"{DRAFT_ALSO} (префикс {DRAFT_PREFIX} в имени):")
        elif ln.strip() in (DRAFT_REBUILD, DRAFT_STEPS_NOTE):
            if out and not out[-1].strip() and k + 1 < len(lines) and not lines[k + 1].strip():
                k += 1
        else:
            out.append(ln)
        k += 1
    return "\n".join(out)
