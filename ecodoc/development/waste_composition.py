"""Справка о компонентном составе отхода — две редакции (проверка объектов,
объект А, СР-СОСТ D5–D8, D18; план обучения 1.3 п. 3, 2.2 О9).

Редакция «по ООС» — пока протокола нет: проект протокола определения
состава по данным проектной документации (ООС/ПНООЛР) — исходные данные
(заявленный состав) для аккредитованной лаборатории.

Замечание эколога (07.09.2026): «ООС — основополагающий документ по отходам;
протоколы для паспортов должны быть сделаны на основе данных из него».
Лаборатории для протокола нужен заявленный состав — вот он, по каждому
отходу, с указанием файла и листа, откуда взят.

Редакция «по протоколу» — когда состав подтверждён протоколом
аккредитованной лаборатории (extra.lab_results): реквизиты лаборатории
заполнены из записи протокола (ИЦ, аттестат, № и дата протокола, акт
приёмки проб, шифр пробы, даты работ), таблица как у листа «Результат
расчёта компонентного состава» лаборатории Л: № / Компонент / % / мг/кг
(= % × 10 000) / МИ / Источник информации (№ протокола), «Итого: 100 %»;
способ определения — по МИ (М-27-2023 → морфологический, ПНД Ф → КХА, оба →
морфологический и количественный химический анализ); примечание —
«состав подтверждён протоколом № …», а не «по данным проектной документации».
Служебные строки (файл и лист источника, контроль суммы) в тело не идут —
они в gaps()/sources().

Структура «по ООС» — по реальным актам приёмки проб и протоколам
лаборатории Л для посредника П (Формы/Разработка/Протоколы: акты отбора и
протоколы ТБО, бетона V класса): реквизиты заказчика
(наименование, адрес, ИНН, ОГРН), место отбора проб (фактический адрес
площадки), цель — «Определение количественного состава отхода»,
наименование вида отхода, код ФККО, агрегатное состояние и физическая
форма пробы, метод («Морфологический состав (содержание каждого
составляющего компонента твёрдых отходов производства и потребления)»,
МИ М-27-2023), таблица «Наименование определяемого показателя
(компонента) — Результат, %», итого 100, ответственный за оформление.

Данные: ctx.extra['waste_passports'] (состав, происхождение, агрегатное
состояние из ИИ-разбора ООС/ПНООЛР/паспортов), ctx.wastes (класс,
наименование), кандидаты площадки (файл и лист-источник строки отхода).

Источники состава (замечание эколога 08.09.2026), по убыванию: протокол
состава отхода из extra.lab_results (таблица протокола, разобранная
parsers/protocol_tables, главнее ИИ-строк) → паспорт из скана → ООС/ПНООЛР
(стадия строительства). Состав приводится к % (normalize_components): сумма
99–101 % → к 100 (кроме состава из протокола лаборатории — он печатается
числами протокола, а сумма не 100 делает справку ЧЕРНОВИК_ с причиной «сумма
состава по протоколу № … — N %, не 100 %», ПЛ-34); иначе строки печатаются
КАК ЕСТЬ с пометкой «[состав распознан не полностью: N % — проверьте …]» и
отход попадает в gaps — никаких
«Прочих компонентов» не дописывается.
Оформление — как в waste_passport (Times New Roman 12, «Table Grid»).
"""
from __future__ import annotations

import re
from pathlib import Path

from ecodoc.core import fkko as _fkko
from ecodoc.core import waste_refdata as R
from ecodoc.core.models import ReportContext
from ecodoc.core.waste_agg import norm_fkko
from ecodoc.development.waste_passport import (_AGG, _fix_widths, _set,
                                               aggregate_state, insert_draft_mark,
                                               owner_by_file_note)

DRAFT_PREFIX = "ЧЕРНОВИК_"
TITLE = "СПРАВКА О КОМПОНЕНТНОМ СОСТАВЕ ОТХОДА"
SUBTITLE = ("(проект протокола определения состава по данным проектной "
            "документации — раздел ООС / ПНООЛР)")
SUBTITLE_PROTO = ("(по протоколу исследований (измерений) аккредитованной "
                  "испытательной лаборатории)")
COMP_KINDS = ("КХА", "хим", "морф", "состав", "компонент")
PURPOSE = "Определение количественного состава отхода"



METHOD_MORPH = ("Морфологический состав (содержание каждого составляющего "
                "компонента твёрдых отходов производства и потребления) — "
                "заявленный состав расчётно, по данным ООС/ПНООЛР")
METHOD_CHEM = ("Химический (компонентный) состав — расчётно, по данным "
               "ООС/ПНООЛР")
NOTE_LAB = ("Настоящая справка составлена по данным проектной документации "
            "(раздел ООС / ПНООЛР) и является исходными данными (заявленным "
            "составом) для отбора проб и протокола аккредитованной "
            "лаборатории. Для паспорта отхода I–IV класса опасности состав "
            "подтверждается протоколом исследований (измерений) "
            "аккредитованной испытательной лаборатории (ст. 14 Федерального "
            "закона от 24.06.1998 № 89-ФЗ; Порядок паспортизации, утв. "
            "приказом Минприроды России от 15.05.2026 № 286).")



METHOD_BY_MI = {
    "morph": "количественный морфологический анализ отхода",
    "chem": "количественный химический анализ отхода",
    "both": "морфологический и количественный химический анализ отхода",
}




_MI_MORPH_WORDS = re.compile(r"морфолог", re.I)
_MI_MORPH = re.compile(r"^[МM]-\d+-\d{4}$")
_MI_CHEM = re.compile(r"ПНД\s*Ф|ФР\.\s*1\.|химическ", re.I)




MORPH_EXTRA = ("линолеум", "штукатур", "рубероид", "битум", "стекловолокн",
               "пенополистирол", "поливинилхлорид", "влаг")



AGG_KEY = "aggregate_state"
AGG_KEY_OLD = _AGG


_ATT_STRICT = re.compile(r"РОСС\s*RU\.0001\.\d{2}[А-ЯA-Z]{2}\d{2}$")


def agg_state_of(d: dict) -> str:
    """Агрегатное состояние из записи waste_details: новый ключ
    aggregate_state, затем старый «агрегатное состояние и физическая форма»."""
    if not isinstance(d, dict):
        return ""
    return (str(d.get(AGG_KEY) or "").strip()
            or str(d.get(AGG_KEY_OLD) or "").strip())


def migrate_aggregate_state(ctx: ReportContext) -> int:
    """Миграция ключа в extra.waste_details (ТАБЛ §7.5, план О11): старый
    «агрегатное состояние и физическая форма» → aggregate_state. Новый ключ
    дописывается, старый не удаляется (базы прежних версий; паспорт после
    М3 пишет только новый ключ, а старый лишь читает — waste_passport
    .agg_state_of, как и инвентаризация и журнал учёта), различие значений
    не трогается — новый ключ главнее при чтении (agg_state_of).
    Возвращает число записей, где ключ добавлен."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    details = extra.get("waste_details")
    if not isinstance(details, dict):
        return 0
    n = 0
    for v in details.values():
        if not isinstance(v, dict):
            continue
        old = str(v.get(AGG_KEY_OLD) or "").strip()
        if old and not str(v.get(AGG_KEY) or "").strip():
            v[AGG_KEY] = old
            n += 1
    return n


def agg_state_for(ctx: ReportContext, code: str, p: dict | None = None) -> str:
    """Ручной ввод (waste_details, новый/старый ключ) → справочник паспортов
    (ИИ-разбор) → по 9–10 знакам кода ФККО; пусто — если ничего нет."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    details = extra.get("waste_details") or {}
    for k, v in details.items():
        if norm_fkko(k) == code and isinstance(v, dict):
            agg = agg_state_of(v)
            if agg:
                return agg
    p = p or {}
    return (str(p.get("aggregate_state") or "").strip()
            or str(p.get(_AGG) or "").strip() or aggregate_state(code))


def _passport_for(ctx: ReportContext, code: str) -> dict:
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    for p in extra.get("waste_passports") or []:
        if isinstance(p, dict) and norm_fkko(p.get("fkko")) == code:
            return p
    return {}


def _components(p: dict) -> list[dict]:
    return [c for c in (p.get("components") or [])
            if isinstance(c, dict) and str(c.get("name") or "").strip()]


def _pct(v):
    return R.parse_value(v)


def pct_text(v) -> str:
    """Процент в справке — как в протоколе и в паспорте того же отхода: до
    двух знаков без хвостовых нулей, «23,1», «100», «12,25» (СР-СОСТ D18,
    tests/etalon/composition.json; ЗА-42: справка печатала «23,10» и
    «100,00» при «Итого: 100 %», паспорт — «23,1»). Пометка (не число) —
    как есть."""
    return R.fmt_pct(v, trim=True)


def _source_lines(ctx: ReportContext, code: str, p: dict,
                  site_dir: str | Path | None) -> list[str]:
    """«файл (лист N)» — из кандидатов wastes[fkko=…] или из _src паспорта."""
    out: list[str] = []
    if site_dir:
        from ecodoc.intake import candidates
        for c in candidates.Store(site_dir).items:
            coll, sel, _attr = candidates.parse_key(c.key)
            if coll == "wastes" and norm_fkko(sel.get("fkko")) == code and c.file:
                line = c.file + (f" (лист {c.page})" if c.page else "")
                if line not in out:
                    out.append(line)
    src = str(p.get("_src") or "").strip()
    if src and src not in out:
        out.append(src)
    return out


def oos_stage_allowed(ctx: ReportContext, code: str) -> bool:
    """Правило эколога (07.09.2026): справки-протоколы делаются по разделу
    СТРОИТЕЛЬНЫХ отходов ООС; эксплуатационные — только если пользователь
    решил их добавить (extra.oos_wastes[*].decision == "add", см.
    ai/analyzer._merge_oos_wastes). Нет записи в oos_wastes — не мешаем."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    rows = [x for x in (extra.get("oos_wastes") or []) if isinstance(x, dict)
            and norm_fkko(x.get("fkko")) == code]
    if not rows:
        return True
    for x in rows:
        stage = str(x.get("stage") or "").lower()
        if "строит" in stage or stage == "construction":
            return True
        if str(x.get("decision") or "").lower() == "add":
            return True
    return False


def _targets(ctx: ReportContext) -> list[tuple[str, str, int, dict]]:
    """(код, наименование, класс, паспорт-словарь) — отходы I–IV класса и
    V класса с известным составом. Записи из ООС/ПНООЛР — только стадии
    строительства (или эксплуатационные с решением «добавить»)."""
    from ecodoc.development.waste_passport import passport_kind

    seen: set[str] = set()
    out = []
    for w in ctx.wastes:
        code = norm_fkko(w.fkko_code)
        if not code or code in seen:
            continue
        seen.add(code)
        try:
            hazard = int(w.hazard_class)
        except (TypeError, ValueError):
            hazard = 0
        p = _passport_for(ctx, code)
        if p and passport_kind(p) == "oos" and not oos_stage_allowed(ctx, code):
            p = {}
        out.append((code, w.name or str(p.get("name") or ""), hazard, p))

    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    for p in extra.get("waste_passports") or []:
        if not isinstance(p, dict):
            continue
        code = norm_fkko(p.get("fkko"))
        if not code or code in seen:
            continue
        if passport_kind(p) == "oos" and not oos_stage_allowed(ctx, code):
            continue
        seen.add(code)
        try:
            hazard = int(p.get("hazard_class") or 0)
        except (TypeError, ValueError):
            hazard = 0
        out.append((code, str(p.get("name") or ""), hazard, p))
    return out


def _lab_with_composition(ctx: ReportContext, w) -> dict | None:
    """Протокол состава отхода, у которого есть строки состава: лучший по
    рангу waste_passport.lab_result_for; если лучший кандидат — запись без
    substances (ИИ-упоминание протокола «КХА N.26-6» без таблицы), ищется
    лучший среди записей со строками (ревью зоны S: пустая запись не должна
    обходить полный протокол и оставлять отход без справки)."""
    from ecodoc.development.waste_passport import lab_result_for

    lab = lab_result_for(ctx, w, kinds=COMP_KINDS)
    if lab is None or lab.get("substances"):
        return lab
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    rest = [l for l in extra.get("lab_results") or []
            if isinstance(l, dict) and l.get("substances")]
    if not rest:
        return lab
    import copy
    ctx2 = copy.copy(ctx)
    ctx2.extra = dict(extra)
    ctx2.extra["lab_results"] = rest
    return lab_result_for(ctx2, w, kinds=COMP_KINDS) or lab


def _details_for(ctx: ReportContext, code: str) -> dict:
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    for k, v in (extra.get("waste_details") or {}).items():
        if norm_fkko(k) == code and isinstance(v, dict):
            return v
    return {}


def prepared(ctx: ReportContext) -> list[dict]:
    """Состав по каждому отходу после нормализации: {code, name, hazard,
    passport, lab, kind, source, raw, components, note, incomplete, mark,
    code_conflict, code_choice, unknown_names} — общий вход для generate()
    и gaps().

    kind: "protocol" (таблица протокола или ИИ-строки из extra.lab_results),
    "passport" (скан паспорта), "oos" (ООС/ПНООЛР); mark — пометка неполноты
    «[состав распознан не полностью: … — проверьте …]» либо пусто;
    code_conflict — код протокола, «мягко» совпавший с кодом отхода (та же
    подгруппа ФККО, В-006 п. 3), code_choice — выбор пользователя
    (waste_details[код].code_choice: protocol|oos); unknown_names — имена
    компонентов протокола, не узнанные по словарю (OCR-мусор, СР-СОСТ D2);
    customer_doubt — сомнение «чей это протокол» (ЧЕРНОВИК_), owner_by_file —
    пометка «заказчик не прочитан, свой по файлу-источнику» (готовая, в gaps);
    sum_mismatch — «сумма состава по протоколу № … — N %, не 100 %» (состав
    протокола 99–101 %, но не 100: числа протокола без пересчёта, ЧЕРНОВИК_;
    ПЛ-34) либо пусто; no_unsure — «номер протокола прочитан нечётко —
    сверьте с протоколом (OCR: № …)» (ocr_no_unsure записи, ЧЕРНОВИК_; П4-7)
    либо пусто."""
    from ecodoc.core.models import WasteFlow
    from ecodoc.development.waste_passport import (bad_rows_mark, passport_kind,
                                                   protocol_label, protocol_rows,
                                                   sum_mismatch_reason, unsure_no_reason)

    from . import waste_passport as wp
    wastes = {norm_fkko(w.fkko_code): w for w in ctx.wastes}
    out = []
    for code, name, hazard, p in _targets(ctx):
        raw: list[dict] = []
        good: list[dict] = []
        bad: list[dict] = []
        source, kind = "", ""
        waste = wastes.get(code) or WasteFlow(fkko_code=code, name=name)
        lab = _lab_with_composition(ctx, waste)


        basis = (wp._details(ctx, waste, composition_record=lab)
                 if 1 <= hazard <= 4 and code in wastes else {})
        proto = basis.get("protocol") or {}
        review = basis.get("_row_review") or {}
        if lab and hazard == 5 and code in wastes:
            review = wp._details(ctx, waste, composition_record=lab).get("_row_review") or {}
        if lab and review.get("confirmed"):
            lab = {**lab, "_row_review": review}
            lab.pop("source_review", None)
        elif lab and review.get("partial"):
            lab = {**lab, "_partial_review": review}
            if review.get("needs_attachment"):
                lab["source_review"] = "Нужен проверенный лист документа заказчика для компонента."
        manual = basis.get("_comp_kind") == "manual"
        if manual:

            lab = {"protocol_no": proto.get("number", ""), "date": proto.get("date"),
                   "lab": proto.get("lab"), "lab_attestation": proto.get("lab_attestation"),
                   "method_doc": proto.get("method_doc"), "_src": "Карточка отхода", "_card": True}
            if basis.get("_source_review"):
                lab["source_review"] = basis["_source_review"]
                lab["method_doc"] = ""
            raw = basis["components"]
            source, kind = "Карточка отхода", "manual"
        elif lab and lab.get("substances"):
            if (proto and basis.get("_comp_kind") == "protocol"
                    and proto.get("number") == str(lab.get("protocol_no") or "").strip()):
                lab = {**lab, "protocol_no": proto.get("number"), "date": proto.get("date"),
                       "lab": proto.get("lab"), "lab_attestation": proto.get("lab_attestation"),
                       "method_doc": proto.get("method_doc")}


            good, bad = protocol_rows(lab)
            raw = [{"name": str(s.get("name") or ""),
                    "percent": s.get("value", s.get("percent", "")),
                    "unit": str(s.get("unit") or ""),
                    "mi": str(s.get("mi") or "")}
                   for s in good]
            source, kind = protocol_label(lab), "protocol"
        if not raw and not bad and not manual:
            lab = None
            raw = _components(p)
            source = str(p.get("_src") or "ООС/ПНООЛР")
            kind = passport_kind(p) if p else ""



        comps, note = R.normalize_components(raw, source=source,
                                             rescale=kind != "protocol")
        if lab:
            _carry_mi(raw, comps)
        incomplete = R.is_incomplete_note(note) or bool(bad)
        mark = ""
        mismatch = ""
        if incomplete:
            m = note.split(";")[0] if R.is_incomplete_note(note) else R.INCOMPLETE_MARK
            if lab is not None and bad:
                m = bad_rows_mark(lab, good, bad)
            elif lab is not None and lab.get("note"):
                m = f"{R.INCOMPLETE_MARK}: {lab['note']}"
            mark = f"[{m}]"
        elif kind == "protocol" and comps and R.is_sum_mismatch_note(note):


            mismatch = sum_mismatch_reason(str((lab or {}).get("protocol_no") or ""), comps)
        details = _details_for(ctx, code)
        conflict, choice, unknown, doubt, by_file = "", "", [], "", ""
        if lab and not manual:
            doubt = customer_doubt_for(ctx, lab)


            by_file = owner_by_file_note(ctx, lab)



            conflict = R.protocol_code_conflict(lab, code, name)
            choice = str(details.get("code_choice") or "").strip().lower()
            if choice not in CODE_CHOICES:
                choice = ""
            unknown = unrecognized_names(comps, known=_known_names(p, details))
        from .place_review import text as address_text
        out.append({"code": code, "name": name, "hazard": hazard, "passport": p,
                    "place_conflict": (basis.get("_place_review") or {}).get("reason", ""),
                    "place": address_text(basis.get("site_address")),
                    "lab": lab, "kind": kind, "source": source, "raw": raw,
                    "protocol_conflict": (basis.get("_protocol_conflict") or
                                          (lab or {}).get("source_review", "")),
                    "protocol_note": basis.get("_protocol_note", ""),
                    "components": comps, "note": note, "incomplete": incomplete,
                    "mark": mark, "code_conflict": conflict, "code_choice": choice,
                    "unknown_names": unknown, "bad_rows": bad, "customer_doubt": doubt,
                    "owner_by_file": by_file, "sum_mismatch": mismatch,



                    "no_unsure": unsure_no_reason(lab) if lab else ""})
    return out





CODE_CHOICES = ("protocol", "oos", "project")


def draft_reasons(ctx: ReportContext, item: dict) -> list[str]:
    """Почему справка выпускается только как ЧЕРНОВИК_: состав распознан не
    полностью; протокол другого лица (В-006 п. 22); заказчик протокола не
    подтверждён (ЗА-20: не прочитан / без ИНН лишь похож, по файлу не
    определить); конфликт кодов без выбора пользователя (В-006 п. 3); имена
    компонентов, не узнанные по словарю (OCR-мусор «Лнножум», «Масоопа ОЛЕ
    ИЛаг» — СР-СОСТ D2); номер протокола прочитан нечётко (ocr_no_unsure —
    П4-7, Х-279). Пусто — готовая. Короткие формулировки — для ответа API;
    первой строкой тела — подробные (draft_detail)."""
    from ecodoc.development.waste_passport import UNSURE_NO_MARK, certificate_site

    out = list(certificate_site(ctx)[2])
    if item.get("place_conflict"):
        out.append(item["place_conflict"])
    if item.get("protocol_conflict"):
        out.append(item["protocol_conflict"])
    lab = item.get("lab")


    if lab and "дата протокола" in protocol_requisites(ctx, lab)["checks"]:
        out.append("дата протокола требует сверки с оригиналом")
    if item.get("incomplete"):
        out.append("состав распознан не полностью")
    if item.get("no_unsure"):
        out.append(UNSURE_NO_MARK)
    if item.get("sum_mismatch"):


        out.append("сумма состава по протоколу не 100 %")
    if lab and item.get("kind") != "manual" and foreign_customer(ctx, lab):
        out.append("протокол другого лица")
    elif lab and item.get("kind") != "manual" and customer_doubt_for(ctx, lab):
        out.append("заказчик протокола не подтверждён")
    if item.get("code_conflict") and not item.get("code_choice"):
        out.append("код в проекте ≠ код в протоколе, выбор не сделан")
    if item.get("unknown_names"):
        out.append("наименования компонентов не распознаны по словарю")
    return out


def draft_detail(ctx: ReportContext, item: dict) -> str:
    """Причина черновика для первой строки тела справки («ЧЕРНОВИК — не для
    утверждения: …», как у паспорта и расчёта класса — ЗА-43): те же
    условия, что draft_reasons, но с подробностями (сколько распознано и где
    сверить, чей протокол, какие коды, какие имена); пусто — справка
    готовая."""
    if not draft_reasons(ctx, item):
        return ""
    from ecodoc.development.waste_passport import certificate_site
    parts = list(certificate_site(ctx)[2])
    if item.get("place_conflict"):
        parts.append(item["place_conflict"])
    if item.get("protocol_conflict"):
        parts.append(item["protocol_conflict"])
    lab = item.get("lab")
    req = protocol_requisites(ctx, lab) if lab else {}
    ref = _proto_ref(req) if req else ""
    if "дата протокола" in req.get("checks", []):
        parts.append("дата протокола требует сверки с оригиналом")
    if item.get("incomplete"):
        parts.append(str(item.get("mark") or "").strip("[]")
                     or "состав распознан не полностью")
    if item.get("no_unsure"):
        parts.append(str(item["no_unsure"]))
    if item.get("sum_mismatch"):
        parts.append(str(item["sum_mismatch"]))
    if lab and item.get("kind") != "manual":
        other = foreign_customer(ctx, lab)
        if other:
            parts.append(f"протокол {ref or ''} выписан на другое лицо — {other}"
                         .replace("  ", " "))
        else:
            doubt = customer_doubt_for(ctx, lab)
            if doubt:
                parts.append(doubt)
    conflict = str(item.get("code_conflict") or "")
    if conflict and not item.get("code_choice"):
        parts.append(f"код в проекте {_fkko.fmt(item['code'])} ≠ код в протоколе "
                     f"{_fkko.fmt(conflict)} — выбор кода не сделан")
    if item.get("unknown_names"):
        parts.append("наименования компонентов не распознаны по словарю: "
                     + ", ".join(f"«{n}»" for n in item["unknown_names"]))
    return "; ".join(parts)


def printed_code_name(item: dict) -> tuple[str, str]:
    """ЭКО.DOC."""
    conflict = str(item.get("code_conflict") or "")
    if conflict and item.get("code_choice") == "protocol":
        return conflict, (R.catalog_name(conflict) or item.get("name") or "")
    return item["code"], item.get("name") or ""








_GENERIC_WORDS = (
    "массовая доля содержание общий общая сухой остаток зольность влажность "
    "потери прокаливании экстрагируемые растворимые нерастворимые органика "
    "органические минеральные вещества соединения компоненты материалы изделия "
    "прочее прочие другие иные неклассифицируемые смесь фракция тара упаковка "
    "обрезки остатки обрывки отсев отходы лом бой осадок шлам ил грунт песок "
    "глина камень щебень гравий вода влага зола сажа уголь масло нефтепродукты "
    "смола краска клей лак ткань волокно кожа кость мех перо пух стружка опилки "
    "кора листья трава ветки щепа бумага картон пластик пластмасса полимер "
    "пленка плёнка резина каучук стекло керамика кирпич бетон раствор гипс "
    "известь цемент металл железо сталь чугун алюминий медь цинк свинец олово "
    "никель хром кадмий ртуть мышьяк сера фосфор азот калий натрий кальций "
    "магний кремний титан углерод оксид диоксид сульфаты хлориды нитраты "
    "фосфаты карбонаты гидроксид кислота соль целлюлоза крахмал белки жиры "
    "углеводы пищевые растительные животные строительный строительные "
    "штукатурка штукатурные линолеум рубероид битум асфальт пенопласт "
    "пенополистирол полистирол полиэтилен полипропилен поливинилхлорид "
    "полиуретан полиамид лавсан стекловолокно стекловата минвата базальт "
    "асбест шифер черепица плитка кафель мрамор гранит известняк доломит мел "
    "абразив электроды обмазка шлак окалина порошок пыль суглинок супесь торф "
    "гумус корни древесина древесные деревянные фанера текстиль текстильные "
    "хлопок шерсть лен синтетика нетканый нетканые ветошь спецодежда обувь "
    "нить пряжа фольга банки бутылки пакеты провода кабель проволока гвозди "
    "скобы фильтры фильтрующие сорбент опил стружки обрезь обрезки лоскут "
    "макулатура полиэтилентерефталат лист листовой лампы светильники "
    "аккумуляторы батареи картриджи тонер шины покрышки камеры масла смазки "
    "растворители эмали грунтовка герметик мастика пена монтажная утеплитель "
    "теплоизоляция гидроизоляция геотекстиль мембрана сетка арматура металлочерепица "
    "профнастил сайдинг гипсокартон вагонка паркет ламинат ковролин обои "
    "сантехника радиаторы трубы трубопровод короб плинтус дверь окно рама "
    "избыточный активный осадочный донный взвешенные"
).split()



_SHORT_OK = frozenset("и из с в на по от до со о у за ил".split())


def _stem(word: str) -> str:
    return word.lower().replace("ё", "е")[:5]


def _vocab() -> set[str]:
    """Основы (первые 5 букв) слов из словарей компонентов, Wi, аналитов КХА
    и общих слов — кэшируется."""
    global _VOCAB
    if _VOCAB is not None:
        return _VOCAB
    words: set[str] = set()
    for src in (R.COMPONENT_NAMES, tuple(R.WI_TABLE.keys()), tuple(R._ANALYTE_NAMES),
                tuple(_GENERIC_WORDS)):
        for name in src:
            for w in re.findall(r"[А-Яа-яЁёA-Za-z]{3,}", str(name)):
                words.add(_stem(w))
            try:
                for alias in R.WI_TABLE.get(name, {}).get("aliases") or ():
                    for w in re.findall(r"[А-Яа-яЁёA-Za-z]{3,}", str(alias)):
                        words.add(_stem(w))
            except AttributeError:
                pass
    _VOCAB = words
    return words


_VOCAB: set[str] | None = None


def ocr_like(name: str) -> bool:
    """Признаки OCR-искажения сверх waste_refdata.has_ocr_signs: заглавная
    буква внутри слова после строчной («ИЛаг»), слово из ≥ 3 заглавных среди
    обычных слов («Масоопа ОЛЕ ИЛаг»), слово без гласных."""
    raw = str(name or "")


    tokens = [w for w in re.findall(r"[^\s]+", raw) if w.lower() not in _SHORT_OK]
    if R.has_ocr_signs(" ".join(tokens) if tokens else raw):
        return True
    words = re.findall(r"[А-Яа-яЁё]+", raw)
    if any(re.search(r"[а-яё][А-ЯЁ]", w) for w in words):
        return True
    if len(words) >= 2 and any(len(w) >= 3 and w.isupper() for w in words) \
            and any(not w.isupper() for w in words):
        return True
    return any(len(w) >= 3 and not (set(w.lower()) & R._VOWELS) for w in words)


def name_recognized(name: str, known: set[str] | None = None) -> bool:
    """Имя компонента узнано: словарь компонентов (canonical_component), Wi
    (wi_for, алиасы расчёта класса), аналиты КХА, имена состава того же отхода
    из ООС/паспорта/ручного ввода (known — ключи R._name_key), либо первое
    слово имени — из словарей (основа 5 букв). OCR-признаки (ocr_like) без
    словарного совпадения — не узнано."""
    key = R._name_key(name)
    if not key:
        return True
    if R.canonical_component(name):
        return True
    if key in (known or set()):
        return True
    if ocr_like(name):
        return False
    if key in R._ANALYTE_NAMES or key.replace(" ", "") in R._ANALYTE_NAMES:
        return True
    if R.wi_for(name)[0] is not None:
        return True
    try:
        from ecodoc.development.hazard_class import wi_by_alias
        if wi_by_alias(name)[0] is not None:
            return True
    except Exception:
        pass
    words = re.findall(r"[А-Яа-яЁёA-Za-z]{3,}", str(name or ""))
    if not words:
        return True
    return _stem(words[0]) in _vocab()


def _known_names(p: dict, details: dict) -> set[str]:
    """Ключи имён состава того же отхода из ООС/паспорта и РУЧНОГО ввода;
    состав в waste_details, записанный самой программой (composition_source
    protocol/passport/oos/…), — кэш прежней генерации с тем же OCR-мусором,
    он имена не подтверждает."""
    from ecodoc.development.waste_passport import _PROGRAM_SOURCES

    out: set[str] = set()
    manual = details.get("components") if (
        str(details.get("composition_source") or "manual") not in _PROGRAM_SOURCES) else []
    for src in (p.get("components") or [], manual or []):
        for c in src:
            if isinstance(c, dict):
                k = R._name_key(str(c.get("name") or ""))
                if k:
                    out.add(k)
    return out


def unrecognized_names(comps: list[dict], known: set[str] | None = None) -> list[str]:
    """Имена компонентов протокола, не узнанные по словарю (в порядке таблицы)."""
    out: list[str] = []
    for c in comps or []:
        nm = str(c.get("name") or "").strip() if isinstance(c, dict) else ""
        if nm and c.get("percent") != "" and not name_recognized(nm, known):
            out.append(nm)
    return out


def _carry_mi(raw: list[dict], comps: list[dict]) -> None:
    """МИ построчно из таблицы протокола (sub["mi"]) → в нормализованный
    состав (normalize_components оставляет только name/percent)."""
    by_name = {R._name_key(str(r.get("name") or "")): str(r.get("mi") or "")
               for r in raw if isinstance(r, dict)}
    for c in comps:
        if isinstance(c, dict) and not c.get("mi"):
            mi = by_name.get(R._name_key(str(c.get("name") or "")), "")
            if mi:
                c["mi"] = mi


def _is_morph(comps: list[dict]) -> bool:
    from ecodoc.development.waste_passport import _MORPH_WORDS
    words = tuple(_MORPH_WORDS) + MORPH_EXTRA
    names = [str(c.get("name") or "").lower() for c in comps]
    morph = sum(1 for n in names if any(k in n for k in words))
    return bool(morph) and morph >= len(names) / 2




def protocol_mis(lab: dict, comps: list[dict] | None = None) -> list[str]:
    """Методики измерений протокола: построчные МИ компонентов + method_doc
    записи (через «;»), без повторов, в порядке появления."""
    out: list[str] = []

    def add(s):
        for part in re.split(r"\s*;\s*", str(s or "")):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    for c in comps or []:
        if isinstance(c, dict):
            add(c.get("mi"))
    for s in lab.get("substances") or []:
        if isinstance(s, dict):
            add(s.get("mi"))
    add(lab.get("method_doc"))
    if str(lab.get("method") or "") not in ("", "table", "ai"):
        add(lab.get("method"))
    return out


def _morph_by_template_only(mis: list[str]) -> bool:
    """Морфология узнана только по шифру «М-NN-ГГГГ», слов «морфолог…» в МИ
    нет — запасной признак."""
    return (not any(_MI_MORPH_WORDS.search(m) for m in mis)
            and any(_MI_MORPH.match(m.replace(" ", "")) for m in mis))


def method_kind_by_mi(mis: list[str]) -> str:
    """«morph» (слова «морфолог…» в МИ; запасной признак — шифр «М-NN-ГГГГ»,
    method_kind_doubt), «chem» (ПНД Ф / ФР.1… / «химический»), «both», «» —
    МИ не дали ответа (тогда решает состав компонентов, _is_morph)."""
    morph = any(_MI_MORPH_WORDS.search(m) for m in mis) or _morph_by_template_only(mis)
    chem = any(_MI_CHEM.search(m) for m in mis)
    if morph and chem:
        return "both"
    if morph:
        return "morph"
    if chem:
        return "chem"
    return ""


def method_kind_doubt(mis: list[str]) -> str:
    """Сомнение в способе определения состава: морфологический анализ узнан
    только по виду шифра МИ «М-NN-ГГГГ» (слов «морфологический» в МИ нет) —
    «способ определения состава … принят морфологическим по виду шифра МИ
    «…» — сверьте с протоколом»; пусто — способ назван словами МИ или
    шифра нет."""
    if not _morph_by_template_only(mis):
        return ""
    codes = [m for m in mis if _MI_MORPH.match(m.replace(" ", ""))]
    return (f"способ определения состава принят морфологическим только по виду шифра МИ "
            f"«{', '.join(codes)}» (в МИ нет слов «морфологический анализ») — сверьте "
            f"способ с протоколом")


def method_for_protocol(lab: dict, comps: list[dict]) -> str:
    """Строка «Метод определения состава» редакции «по протоколу»: способ по
    МИ (СР-СОСТ D8), при их отсутствии — по именам компонентов; МИ списком."""
    mis = protocol_mis(lab, comps)
    kind = method_kind_by_mi(mis) or ("morph" if _is_morph(comps) else "chem")
    text = METHOD_BY_MI[kind]
    if mis:
        text += " — МИ " + "; ".join(mis)
    return text


def _lab_key(name) -> str:
    try:
        from ecodoc.parsers.protocol_tables import _lab_key as key
        return key(name)
    except Exception:
        return R._name_key(name)


def lab_requisites(ctx: ReportContext, lab: dict) -> dict:
    """Реквизиты лаборатории для справки «по протоколу»: имя и аттестат из
    записи протокола; аттестат, не прошедший маску (OCR), заменяется самым
    частым/полным номером той же лаборатории из других записей
    extra.lab_results, затем из справочника площадки extra.labs[] ({name,
    attestation, address}), затем по маске норм. parsers.protocol_tables.
    Возвращает {name, attestation, address}."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    name = str(lab.get("lab") or "").strip()
    att = str(lab.get("lab_attestation") or "").strip()
    key = _lab_key(name)
    address = ""

    for e in extra.get("labs") or []:
        if not isinstance(e, dict):
            continue
        ename = str(e.get("name") or e.get("lab") or "")
        if key and _lab_key(ename) == key:
            address = address or str(e.get("address") or "")
            eatt = str(e.get("attestation") or e.get("lab_attestation") or "").strip()
            if eatt and (not att or not _ATT_STRICT.search(att)):
                att = eatt
            if not name:
                name = ename
    if key and (not att or not _ATT_STRICT.search(att)):

        counts: dict[str, int] = {}
        for l in extra.get("lab_results") or []:
            if not isinstance(l, dict) or (key and _lab_key(l.get("lab")) != key):
                continue
            a = str(l.get("lab_attestation") or "").strip()
            if a and _ATT_STRICT.search(a):
                counts[a] = counts.get(a, 0) + 1
        if counts:
            att = sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0])))[0][0]
    if att and not _ATT_STRICT.search(att):
        try:
            from ecodoc.parsers.protocol_tables import norm_attestation
            att = norm_attestation(att, name) or att
        except Exception:
            pass
    return {"name": name, "attestation": att, "address": address}


def protocol_requisites(ctx: ReportContext, lab: dict) -> dict:
    """Реквизиты листа лаборатории (СР-СОСТ D5): ИЦ, аттестат, № и дата
    протокола, акт приёмки проб (№, дата), шифр пробы, даты работ, заказчик
    протокола; missing — подписи реквизитов, которых в записи нет. Номер
    протокола с сомнением (ocr_no_unsure, Х-239) — как прочитан
    (protocol_no_raw), no_unsure = True: в шапке справки он печатается с
    пометкой «[номер протокола прочитан нечётко — сверьте с протоколом]»,
    справка — ЧЕРНОВИК_ (П4-7, Х-279)."""
    from ecodoc.development.waste_passport import unsure_protocol_no

    req = lab_requisites(ctx, lab)
    act = str(lab.get("sample_act") or "").strip()
    act_date = str(lab.get("sample_act_date") or "").strip()
    if act and act_date and act_date not in act:
        act = f"{act} от {act_date}"
    out = {"lab": req["name"], "attestation": req["attestation"],
           "address": req["address"],
           "number": unsure_protocol_no(lab) or str(lab.get("protocol_no") or "").strip(),
           "no_unsure": bool(lab.get("ocr_no_unsure")),
           "date": str(lab.get("date") or "").strip(),
           "sample_act": act, "sample_id": str(lab.get("sample_id") or "").strip(),
           "work_start": str(lab.get("work_start") or "").strip(),
           "work_end": str(lab.get("work_end") or "").strip(),
           "customer": str(lab.get("customer") or "").strip(),
           "customer_inn": str(lab.get("customer_inn") or "").strip(),
           "src": str(lab.get("_src") or "").strip()}
    missing = []
    for k, label in (("lab", "лаборатория"), ("attestation", "аттестат аккредитации"),
                     ("number", "номер протокола"), ("date", "дата протокола"),
                     ("sample_act", "акт приёмки проб"), ("sample_id", "шифр пробы"),
                     ("work_start", "даты выполнения исследований")):
        if not out.get(k):
            missing.append(label)
    from .component_evidence import date_checks, review_methods
    checks = date_checks(out, act_date, bool(lab.get("ocr")))
    if review_methods(lab) and not lab.get("_row_review"):
        checks.append("методики по компонентам")
    out["checks"] = checks
    out["missing"] = missing + checks
    return out


def foreign_customer(ctx: ReportContext, lab: dict) -> str:
    """Протокол выписан на другое лицо (В-006 п. 22: чужую серию не печатать,
    предупреждать) — тот же вердикт, что у паспорта: waste_passport
    .protocol_owner == 2 (ИНН заказчика не наш; без ИНН — наименование с
    допуском OCR; запись без заказчика — по файлу-источнику). Возвращает
    «ООО «Другое лицо» (ИНН NNNNNNNNNN)» либо пусто."""
    from ecodoc.development.waste_passport import foreign_label, protocol_owner

    if not isinstance(lab, dict):
        return ""
    if protocol_owner(ctx, lab) == 2:
        return foreign_label(ctx, lab)
    return ""


def customer_doubt_for(ctx: ReportContext, lab: dict) -> str:
    """Сомнение «чей это протокол» (waste_passport.protocol_owner == 1:
    заказчик не прочитан или без ИНН лишь похож на нашу организацию, по
    файлу-источнику не определить) — текст waste_refdata.customer_doubt;
    справка по такому протоколу — ЧЕРНОВИК_ (ЗА-20). Пусто — свой или
    другого лица."""
    from ecodoc.development.waste_passport import protocol_doubt, protocol_owner

    if not isinstance(lab, dict) or protocol_owner(ctx, lab) != 1:
        return ""
    return protocol_doubt(ctx, lab)


def _mg_kg(pct) -> str:
    """мг/кг = % × 10 000 (СР-СОСТ D7): целое без разделителей, как в
    «Результате расчёта» лаборатории («23,1 → 231000»); дробное — с запятой."""

    if isinstance(pct, str) and re.search(r"[0-9][EeЕе]", pct):
        from decimal import Decimal, InvalidOperation
        try:
            number = Decimal(pct.strip().replace(",", ".").replace("Е", "E").replace("е", "e"))
            if not number.is_finite() or not 0 <= number <= 100 or (number and number.adjusted() < -100):
                return ""
            pct = format(number, "f") if number else "0"
        except InvalidOperation:
            return ""
    v = R.parse_value(pct)
    if v is None:
        return ""
    mg = v * 10_000.0
    if mg and abs(mg) < 0.1:


        from ecodoc.core import num
        return num.sig(mg, 6)
    if abs(mg - round(mg)) < 1e-6:
        return str(int(round(mg)))
    return f"{mg:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _proto_ref(req: dict) -> str:
    """«№ N.26-1-Отх от ДД.ММ.ГГГГ» — только реквизиты, без файла/листа."""
    date = req.get("date") or ("[сверить дату]" if "дата протокола" in req.get("checks", []) else "")
    return " ".join(x for x in (f"№ {req['number']}" if req.get("number") else "",
                                f"от {date}" if date else "") if x)


def resolved_place(ctx, item, default_address=None):
    """Место пробы из подтверждённого документа или прежний адрес образования."""
    from .sampling_place import confirmed
    if item.get("lab") and not item.get("protocol_conflict"):
        chosen = confirmed(ctx, item["code"], item["lab"])
        if chosen:
            return chosen["address"]
    if default_address is None:
        from .waste_passport import certificate_site
        default_address = certificate_site(ctx)[1]
    value = item.get("place") or default_address
    return default_address if value == ctx.organization.address else value


def _place_line(ctx: ReportContext, obj, site_address: str, with_code: bool) -> str:
    if with_code:
        name, code = (obj.name, obj.code) if obj is not None else ("", "")
        label = f"{name} ({code})" if name and code else (name or code)
        return " ".join(x for x in (label, site_address) if x) or "—"


    place = site_address or ""
    if obj is not None and obj.name and obj.name.lower() not in place.lower():
        place = ", ".join(x for x in (obj.name, place) if x)
    return place or "—"


def generate(ctx: ReportContext, out_dir: str | Path,
             site_dir: str | Path | None = None) -> list[Path]:
    """По одному .docx на отход I–IV класса (и V — если есть состав) с
    компонентным составом, приведённым к 100 %: редакция «по протоколу»
    (состав из extra.lab_results) либо «по ООС» (справочник паспортов)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Cm, Pt

    from ecodoc.core import docx_base

    out_dir = Path(out_dir)
    paths: list[Path] = []
    org = ctx.organization
    from ecodoc.development.waste_passport import certificate_site
    obj, default_address, _ = certificate_site(ctx)
    for item in prepared(ctx):
        site_address = resolved_place(ctx, item, default_address)
        code, name, hazard, p = (item["code"], item["name"], item["hazard"],
                                 item["passport"])
        comps = item["components"]
        lab = item.get("lab")
        if not comps:
            continue
        if not (1 <= hazard <= 4) and hazard != 5:
            continue
        out_dir.mkdir(parents=True, exist_ok=True)

        doc = docx_base.new_document(margins=(2, 1.5, 2, 2), space_after=0)

        req = protocol_requisites(ctx, lab) if lab else {}
        blank_date = "№ __________ от «____» ________________ 20____ г."
        blank_dates = ("«____» ____________ 20____ г. — «____» ____________ "
                       "20____ г.")
        if lab:




            dates = ""
            if req["work_start"] or req["work_end"]:
                dates = " — ".join(x for x in (req["work_start"], req["work_end"]) if x)


            from ecodoc.development.waste_passport import UNSURE_NO_MARK
            proto_line = " ".join(x for x in (
                _proto_ref(req), f"[{UNSURE_NO_MARK}]" if req.get("no_unsure") else "") if x)
            lab_rows = [("Испытательная лаборатория (центр)", req["lab"] or "—"),
                        ("Уникальный номер записи об аккредитации (аттестат)",
                         req["attestation"] or "—"),
                        ("Протокол исследований (измерений)", proto_line or "—"),
                        ("Акт приёмки проб", req["sample_act"] or "—"),
                        ("Регистрационный номер (шифр) пробы", req["sample_id"] or "—"),
                        ("Даты выполнения исследований (начало — окончание)",
                         dates or "—")]
        else:

            lab_rows = [("Испытательная лаборатория (центр)",
                         "__________________________________________"),
                        ("Уникальный номер записи об аккредитации (аттестат)",
                         "№ ________________________"),
                        ("Протокол исследований (измерений)", blank_date),
                        ("Акт приёмки проб", blank_date),
                        ("Регистрационный номер (шифр) пробы", "__________"),
                        ("Даты выполнения исследований (начало — окончание)",
                         blank_dates)]
        tl = doc.add_table(rows=len(lab_rows), cols=2)
        tl.style = "Table Grid"
        _fix_widths(tl, (Cm(7.5), Cm(10)))
        for i, (k, v) in enumerate(lab_rows):
            _set(tl.cell(i, 0), k, AL.LEFT)
            _set(tl.cell(i, 1), v, AL.LEFT)
        doc.add_paragraph()

        for text, bold in ((org.name or "—", True),
                           (" ".join(x for x in (
                               f"ИНН {org.inn}" if org.inn else "",
                               f"ОГРН {org.ogrn}" if org.ogrn else "") if x), False),
                           (org.address or "", False)):
            if text:
                par = doc.add_paragraph()
                par.alignment = AL.CENTER
                par.add_run(text).bold = bold
        doc.add_paragraph()
        h = doc.add_paragraph()
        h.alignment = AL.CENTER
        h.add_run(TITLE).bold = True
        h2 = doc.add_paragraph()
        h2.alignment = AL.CENTER
        h2.add_run("По данным карточки отхода" if item["kind"] == "manual" else SUBTITLE_PROTO if lab else SUBTITLE)
        doc.add_paragraph()

        agg = agg_state_for(ctx, code, p) or "—"
        origin = (str(p.get("origin") or "").strip()
                  or R.origin_for(code, name)
                  or "использование по назначению с утратой потребительских свойств")
        if lab:
            from . import component_evidence
            method = (component_evidence.method(lab["_row_review"]) if lab.get("_row_review")
                      else "Уточнить по строкам листа расчёта"
                      if lab.get("source_review") or component_evidence.review_methods(lab)
                      else method_for_protocol(lab, comps))
        else:
            method = METHOD_MORPH if _is_morph(comps) else METHOD_CHEM

        pcode, pname = printed_code_name(item)
        rows = [("Объект исследований", "Отходы"),
                ("Сведения о заказчике (наименование, адрес, ИНН, ОГРН)",
                 " ".join(x for x in (
                     org.name, f"({org.address})" if org.address else "",
                     f"ИНН {org.inn}" if org.inn else "",
                     f"ОГРН {org.ogrn}" if org.ogrn else "") if x)),
                ("Место отбора проб (место образования отходов), фактический адрес",
                 _place_line(ctx, obj, site_address, with_code=not lab)),
                ("Цель определения состава", PURPOSE),
                ("Наименование вида отхода по ФККО", pname or "—"),
                ("Код вида отхода по ФККО", _fkko.fmt(pcode)),
                ("Класс опасности", _fkko.roman(hazard) or "—"),
                ("Агрегатное состояние и физическая форма", agg),
                ("Происхождение (технологический процесс)", origin),
                ("Метод определения состава", method)]
        t = doc.add_table(rows=len(rows), cols=2)
        t.style = "Table Grid"
        _fix_widths(t, (Cm(7.5), Cm(10)))
        for i, (k, v) in enumerate(rows):
            _set(t.cell(i, 0), k, AL.LEFT)
            _set(t.cell(i, 1), v, AL.LEFT)
        doc.add_paragraph()

        body = list(comps)
        if item["mark"]:


            from ecodoc.core.docx_base import pct_comma
            body.append({"name": pct_comma(item["mark"]), "percent": ""})
        total = R.components_total(comps)
        if lab:
            _results_table_protocol(doc, body, total, req, lab, AL, Cm)
        else:
            _results_table_oos(doc, body, total, item, AL)
        doc.add_paragraph()

        if item["kind"] == "manual" and not lab.get("source_review"):
            doc.add_paragraph("Состав и реквизиты внесены специалистом по карточке отхода. "
                              "Оригинал протокола следует проверять отдельно.")
            doc.add_paragraph("Ответственный за обращение с отходами _______________ /_________________/")
            doc.add_paragraph("Дата составления «____» ________________ 20____ г.")
        elif lab and lab.get("source_review"):
            doc.add_paragraph(str(lab["source_review"]))
            doc.add_paragraph("Связанный протокол " + (_proto_ref(req) or "лаборатории"))
        elif lab and lab.get("_row_review"):
            doc.add_paragraph("Источники приведены отдельно по каждому компоненту. "
                              "Лист " + str(lab["_row_review"]["leaf"]["page"]) + ".")
            doc.add_paragraph("Ответственный за обращение с отходами _______________ /_________________/")
            doc.add_paragraph("Дата составления «____» ________________ 20____ г.")
        elif lab and req.get("checks"):
            doc.add_paragraph("Сверьте с оригиналом протокола — " + ", ".join(req["checks"]) + ".")
        elif lab:


            note = doc.add_paragraph()
            note.add_run("Примечание. ").bold = True
            note.add_run(
                "Состав подтверждён протоколом исследований (измерений) "
                + (_proto_ref(req) + " " if _proto_ref(req) else "")
                + (req["lab"] or "аккредитованной испытательной лаборатории")
                + (f" (аттестат {req['attestation']})" if req["attestation"] else "")
                + "; настоящая справка — выписка из протокола для паспорта "
                  "отхода и программы ПЭК.")
            doc.add_paragraph()
            doc.add_paragraph("Ответственный за обращение с отходами "
                              "_______________ /_________________/")
            doc.add_paragraph("Дата составления «____» ________________ 20____ г.")
        else:
            src = _source_lines(ctx, code, p, site_dir)
            doc.add_paragraph("Источник данных: " + ("; ".join(src) if src
                                                      else "проектная документация "
                                                           "(ООС/ПНООЛР)"))
            doc.add_paragraph("Назначение: заявленный состав для отбора проб, "
                              "протокола определения состава (КХА/морфология) и "
                              "паспорта отхода.")
            note = doc.add_paragraph()
            note.add_run("Примечание. ").bold = True
            note.add_run(NOTE_LAB)
            doc.add_paragraph()
            doc.add_paragraph("Ответственный за обращение с отходами "
                              "_______________ /_________________/")
            doc.add_paragraph("Сотрудник лаборатории, ответственный за оформление "
                              "протокола _______________ /_________________/")
            doc.add_paragraph("Дата составления «____» ________________ 20____ г.")
        _keep_signatures(doc)






        draft = bool(draft_reasons(ctx, item))
        if draft:
            insert_draft_mark(doc, draft_detail(ctx, item))
        prefix = DRAFT_PREFIX if draft else ""
        path = out_dir / f"{prefix}Состав_{pcode}.docx"
        from .component_evidence import check_footer
        from .document_review import composition_checks
        check_footer(doc, composition_checks(ctx, item, address=site_address))
        doc.save(path)
        paths.append(path)
    return paths


def _results_table_oos(doc, body: list[dict], total: float, item: dict, AL) -> None:
    """Редакция «по ООС»: № / Наименование / Содержание, % масс. + «Итого»
    и строка контроля суммы (проект для лаборатории)."""
    from docx.shared import Cm

    cap = doc.add_paragraph()
    cap.add_run("Результаты определения состава").bold = True
    t2 = doc.add_table(rows=len(body) + 2, cols=3)
    t2.style = "Table Grid"
    _fix_widths(t2, (Cm(1.5), Cm(11), Cm(5)))
    for j, head in enumerate(("№", "Наименование определяемого показателя "
                                   "(компонента)", "Содержание, % масс.")):
        _set(t2.cell(0, j), head, AL.CENTER)
    for i, c in enumerate(body, 1):
        _set(t2.cell(i, 0), "" if c.get("percent") == "" else str(i), AL.CENTER)
        _set(t2.cell(i, 1), str(c.get("name", "")), AL.LEFT)
        _set(t2.cell(i, 2), pct_text(c.get("percent", "")), AL.CENTER)
    last = len(body) + 1
    _set(t2.cell(last, 1), "Итого", AL.RIGHT)
    _set(t2.cell(last, 2), pct_text(total), AL.CENTER)
    ctl = doc.add_paragraph()
    from ecodoc.core.docx_base import pct_comma
    if item["incomplete"]:
        ctl.add_run(f"Контроль: сумма состава {pct_text(total)} % "
                    f"— состав распознан не полностью; строки приведены как "
                    f"есть, без дописывания «прочих компонентов». "
                    f"{pct_comma(item['mark'].strip('[]'))}.")
    else:
        ctl.add_run("Контроль: сумма состава 100 % — сходится"
                    + (f" ({pct_comma(item['note'])})" if item["note"] else ""))









PROTOCOL_HEADS = ("№ п/п", "Наименование определяемого показателя (компонента)",
                  "%", "мг/кг", "Методика измерений (МИ)", "Источник информации")


def _keep_signatures(doc):
    """Дата не должна оказываться на отдельной странице без подписи и итога."""
    from docx.shared import Pt
    paragraphs = doc.paragraphs
    for p in paragraphs:
        if not p.text.strip() and not p.runs:
            p.paragraph_format.line_spacing = Pt(5)
    if not paragraphs or not paragraphs[-1].text.startswith("Дата составления"):
        return

    for p in reversed(paragraphs[:-1]):
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.keep_together = True
        if not p.text and p._p.getprevious() is not None and p._p.getprevious().tag.endswith("}tbl"):
            break
    if doc.tables:
        for row in doc.tables[-1].rows[-2:]:
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.paragraph_format.keep_with_next = True


def _results_table_protocol(doc, body: list[dict], total: float, req: dict,
                            lab: dict, AL, Cm) -> None:
    """Редакция «по протоколу» — как лист «Результат расчёта компонентного
    состава» лаборатории Л (СР-СОСТ D7): графы листа «№ п/п / Наименование
    определяемого показателя (компонента) / % / мг/кг / Источник информации»
    (PROTOCOL_HEADS; tests/etalon/composition.json) и графа МИ по правилу
    эталона «при наличии — МИ»; «Итого: 100 %»."""
    cap = doc.add_paragraph()
    cap.paragraph_format.keep_with_next = True
    caption = "Результаты определения состава"
    if lab.get("source_review"):
        caption += " (сверить сноски на листе расчёта)"
    elif not lab.get("_card") and not lab.get("_row_review"):
        caption += " (по протоколу " + (_proto_ref(req) or "лаборатории") + ")"
    cap.add_run(caption).bold = True
    heads = PROTOCOL_HEADS
    t2 = doc.add_table(rows=len(body) + 2, cols=len(heads))
    t2.style = "Table Grid"



    _fix_widths(t2, (Cm(1.2), Cm(6.1), Cm(1.7), Cm(2.3), Cm(2.9), Cm(3.3)))
    for j, head in enumerate(heads):
        _set(t2.cell(0, j), head, AL.CENTER)
    from .component_evidence import review_methods, split_table
    split_table(t2)
    default_mi = [] if review_methods(lab) else protocol_mis(lab)
    source = "Протокол " + (_proto_ref(req) or "лаборатории")
    if lab.get("_card"):
        source = "Карточка отхода " + _proto_ref(req)
    for i, c in enumerate(body, 1):
        is_mark = c.get("percent") == ""
        _set(t2.cell(i, 0), "" if is_mark else str(i), AL.CENTER)
        _set(t2.cell(i, 1), str(c.get("name", "")), AL.LEFT)



        _set(t2.cell(i, 2), pct_text(c.get("percent", "")), AL.CENTER)
        _set(t2.cell(i, 3), "" if is_mark else _mg_kg(c.get("percent")), AL.CENTER)
        mi = str(c.get("mi") or "")
        if not mi and not is_mark and len(default_mi) == 1:
            mi = default_mi[0]
        if lab.get("source_review"):


            source, mi = "Лист расчёта, сверить источник", ""
        if review := lab.get("_row_review") or lab.get("_partial_review"):
            from .component_evidence import source_for, describe
            entry = source_for(review, c, allow_partial=True)
            if not entry:
                raise ValueError("Состав изменился после сверки источников. Повторите сверку.")
            if entry["kind"] in ("document", "footnote"):
                source, mi = describe(entry, review), ""
            else:
                source, mi = "Протокол " + _proto_ref(req), entry["detail"]
        _set(t2.cell(i, 4), mi, AL.CENTER)
        _set(t2.cell(i, 5), "" if is_mark else source, AL.LEFT)
    last = len(body) + 1
    _set(t2.cell(last, 1), "Итого:", AL.RIGHT)
    tot = "100 %" if abs(total - 100.0) < 0.005 else f"{pct_text(total)} %"
    _set(t2.cell(last, 2), tot, AL.CENTER)
    for row in t2.rows:
        for cell in row.cells:
            for par in cell.paragraphs:
                for rn in par.runs:
                    rn.font.size = _pt(10)


def _pt(n):
    from docx.shared import Pt
    return Pt(n)


def sources(ctx: ReportContext) -> list[str]:
    """Служебные строки «откуда состав» (файл, лист) — для журнала/ответа API,
    в тело справки «по протоколу» не печатаются (СР-СОСТ D18)."""
    out: list[str] = []
    for item in prepared(ctx):
        if not item["components"]:
            continue
        label = f"{_fkko.fmt(item['code'])} {item['name'] or ''}".strip()
        out.append(f"{label}: {item['source']}")
    return out


def gaps(ctx: ReportContext) -> list[str]:
    """Отходы I–IV класса без компонентного состава; отходы, чей состав
    распознан не полностью (сумма вне 99–101 %) — с файлом и листом;
    для редакции «по протоколу» — нераспознанные реквизиты протокола и
    протокол, выписанный на другое лицо."""
    from ecodoc.development.waste_passport import certificate_site
    items = prepared(ctx)
    out = list(certificate_site(ctx)[2]) if items else []
    for item in items:
        code, name, hazard = item["code"], item["name"], item["hazard"]
        label = f"{_fkko.fmt(code)} {name or ''}".strip()
        for key in ("protocol_conflict", "protocol_note"):
            if item.get(key):
                out.append(f"{label}: {item[key]}")
        has_rows = bool(item["components"] or item.get("bad_rows"))
        if item["incomplete"] and has_rows:
            out.append(f"{label}: {item['mark'].strip('[]')}")
        elif item.get("sum_mismatch"):

            from ecodoc.development.waste_passport import sum_mismatch_gap
            req0 = protocol_requisites(ctx, item["lab"]) if item.get("lab") else {}
            out.append(f"{label}: " + sum_mismatch_gap(item["sum_mismatch"],
                                                       req0.get("src") or ""))
        elif 1 <= hazard <= 4 and not item["components"]:
            out.append(f"{label}: нет состава — нужен протокол состава отхода "
                       f"(КХА/морфологический) или ООС/ПНООЛР")
        lab = item.get("lab")
        if lab and has_rows and item.get("kind") != "manual":
            req = protocol_requisites(ctx, lab)
            other = foreign_customer(ctx, lab)
            if other:
                out.append(f"{label}: протокол {_proto_ref(req) or ''} выписан на "
                           f"другое лицо — {other}; нужен протокол для "
                           f"{ctx.organization.short_name or ctx.organization.name}"
                           .replace("  ", " "))
            elif item.get("customer_doubt"):


                out.append(f"{label}: {item['customer_doubt']}; справка выпущена как "
                           f"{DRAFT_PREFIX}")
            elif item.get("owner_by_file"):


                out.append(f"{label}: {item['owner_by_file']}")
            if item.get("no_unsure"):

                out.append(f"{label}: {item['no_unsure']}; справка выпущена как "
                           f"{DRAFT_PREFIX}")

            doubt = method_kind_doubt(protocol_mis(lab, item["components"]))
            if doubt:
                out.append(f"{label}: {doubt}")
            conflict = item.get("code_conflict")
            if conflict and not item.get("code_choice"):


                out.append(f"{label}: код в проекте {_fkko.fmt(code)} ≠ код в протоколе "
                           f"{_proto_ref(req) or ''} {_fkko.fmt(conflict)} "
                           f"«{R.catalog_name(conflict) or lab.get('object') or ''}» — "
                           f"выберите код (вкладка ОТХОДЫ: сверка отходов / "
                           f"code_choice = protocol|oos); справка выпущена как "
                           f"{DRAFT_PREFIX}".replace("  ", " "))
            if item.get("unknown_names"):
                names = "», «".join(item["unknown_names"])
                out.append(f"{label}: наименование компонента «{names}» не распознано "
                           f"по словарю — сверьте с протоколом {_proto_ref(req) or ''} "
                           f"({req['src'] or 'лист протокола'}); справка выпущена как "
                           f"{DRAFT_PREFIX}".replace("  ", " "))





            att = str(req.get("attestation") or "").strip()
            if att and R.attestation_gap(R.norm_attestation(att, req.get("lab") or "")):
                out.append(f"{label}: {R.ATTESTATION_PARTIAL}: «{att}» — сверьте с протоколом")
            if req["missing"]:
                out.append(f"{label}: в протоколе {_proto_ref(req) or ''} не "
                           f"распознаны реквизиты: {', '.join(req['missing'])} — "
                           f"проверьте {req['src'] or 'лист протокола'}"
                           .replace("  ", " "))
    return out
