"""Расшифровка расчётов по сохранённому снимку. Не изменяет базу и не выпускает файлы."""
from __future__ import annotations

import logging
import re
from decimal import Decimal, InvalidOperation

from .payment_evidence import Evidence


def _join(*parts):
    return " · ".join(str(p) for p in parts if p is not None and str(p).strip())


def _qty(n, unit):
    if n is None or n == "":
        return ""
    return f"{str(n).replace('.', ',')} {unit}".strip()


def _item(title, inputs, basis, formula, result, source="", note="", page=None):
    return dict(title=title, inputs=inputs, basis=basis, formula=formula, result=result,
                source=source, note=note, page=page)


def _payment(ctx, evidence):
    from ecodoc.reports.declaration_nvos.report import DeclarationNVOS
    from ecodoc.reports.declaration_nvos.calc import payment_trace

    from types import SimpleNamespace

    declaration = DeclarationNVOS(ctx)
    rows = []
    for r in payment_trace(ctx, declaration.calc):
        page, note = None, r["warning"]
        if r.get("source_ref"):


            ref = SimpleNamespace(**r["source_ref"])
            error = evidence.check(ref)
            if error:
                note = _join(note, error)
            else:
                page = dict(doc=ref.payment_doc, page=int(ref.payment_page))
        elif "документ не указан" in r["source"]:
            note = _join(note, "Уточните источник в карточке")
        rows.append(_item(_join(r["section"], r["code"], r["name"], r["band"]),
                          _qty(r["mass"], r["unit"]), r["basis"], r["formula"],
                          _qty(r["amount"], "₽") or "Нет начисления", r["source"],
                          note or ("Нет основания для начисления" if r["amount"] == "" else ""), page))


    notes = declaration.draft_reasons() if rows else [
        issue["text"] for issue in declaration.calc.draft_notes if issue.get("text")]
    return rows, notes


def _acts(ctx, evidence):
    from .waste_summary import act_calculations
    from .waste_agg import report_period

    rows = []
    for r in act_calculations(ctx, *report_period(ctx)):
        source = r["source"] or "Акт № строки " + str(r["index"])
        if r["by_oos"] or r["calculated_mass"] is not None:
            source = _join(source, r["oos_source"] or "ООС",
                           f'лист {r["oos_page"]}' if r["oos_page"] else "")
        result = _join(_qty(r["mass"], "т"), _qty(r["volume"], "м³"))
        if r["calculated_mass"] is not None:
            result = _join(result, "оценка " + _qty(r["calculated_mass"], "т"))
        rows.append(_item(_join(r["period"], r["fkko"], r["name"]),
                          _join(_qty(r["mass"], "т"), _qty(r["reported_volume"], "м³"),
                                _qty(r["density"], "т/м³")),
                          r["basis"], r["formula"], result if r["included"] else "Исключено",
                          source, _join(r["note"], "" if r["source"] else "Нет однозначной ссылки на акт")))
    return rows, []


def _water(ctx, evidence):
    from ecodoc.reports.tp2_water.report import TP2Water

    report = TP2Water(ctx)
    rows = report.calculation_rows()
    return rows, report.draft_reasons() if rows else []


def _composition(ctx, evidence):
    from ecodoc.development.waste_composition import _mg_kg

    rows = []
    for lab in (ctx.extra or {}).get("lab_results") or []:
        if not isinstance(lab, dict) or lab.get("kind") != "состав/КХА":
            continue
        source = lab.get("_src") or ""
        note = _join(lab.get("source_review"), lab.get("note"),
                     "Неполный состав" if lab.get("incomplete") else "",
                     "Уточните реквизиты протокола" if not lab.get("protocol_no") or not lab.get("date") else "")
        decision = None
        from ecodoc.development.component_evidence import inspect, review_methods
        if lab.get("source_review") or review_methods(lab):
            from .waste_agg import norm_fkko
            decision = inspect(ctx, norm_fkko(lab.get("fkko")), lab)
            if decision["confirmed"]:
                note = str(lab.get("note") or "")
            elif not lab.get("source_review"):
                note = _join(note, decision["message"])
        for sub in lab.get("substances") or []:
            if not isinstance(sub, dict):
                continue
            unit = sub.get("unit") or lab.get("unit")
            raw = sub.get("value")
            try:
                pct = Decimal(str(raw).strip().replace(",", "."))
                valid = (unit == "%" and pct.is_finite() and 0 <= pct <= 100
                         and (not pct or pct.adjusted() >= -100))
            except InvalidOperation:
                valid = False
            converted = _mg_kg(format(pct, "f") if pct else "0") if valid else ""
            inputs = _qty(raw, unit or "без единицы")
            origin = ""
            if decision and decision["confirmed"]:
                from ecodoc.development.component_evidence import describe, source_for
                from .waste_refdata import normalize_components
                normalized, _ = normalize_components([dict(name=sub.get("name"), percent=raw, unit=unit)],
                                                     rescale=False)
                entry = source_for(decision, normalized[0]) if normalized else None
                if entry:
                    origin = describe(entry, decision)
            rows.append(_item(_join(lab.get("fkko"), lab.get("protocol_no"), lab.get("date"), sub.get("name")),
                              _join(inputs, f'На скане «{sub["raw_name"]}»' if sub.get("raw_name") else ""),
                              _join(origin or "Массовая доля по листу расчёта", "1 % = 10 000 мг/кг"),
                              inputs + " × 10 000" if converted else "", _qty(converted, "мг/кг"), source,
                              _join(note, sub.get("source_review"), sub.get("note"),
                                    "" if converted else "Проверьте значение и единицу измерения")))
    return rows, ["Показаны исходные анализы. Применимость к конкретному паспорту проверяйте отдельно."] if rows else []


def _standards(ctx, evidence):
    from ecodoc.development import pnoolr

    rows = []
    for row in pnoolr.rows(ctx):
        stat = row.get("statistics")
        if not stat:
            continue
        history = stat["history"]
        inputs = " + ".join(f'({h["year"]} г. — {_qty(h["mass"], "т")} / {_qty(h["volume"], h["unit"])})'
                            for h in history)
        sources = list(dict.fromkeys(h["source"] for h in history if h["source"]))
        for plan in stat["plans"] or [{}]:
            specific = _qty(stat["specific"], "т/" + stat["unit"])
            formula = (f'Среднее за {len(history)} лет × план. {specific} × '
                       + _qty(plan.get("volume"), stat["unit"])) if specific and plan.get("volume") is not None else ""
            rows.append(_item(_join(row.get("fkko"), row.get("name"), plan.get("year")), inputs,
                              _join("ПНООЛР. Статистический метод", stat["basis"]), formula,
                              _qty(plan.get("annual"), "т/год"), _join(*sources, plan.get("source")),
                              _join(*stat["gaps"])))
    return rows, []


def build(ctx, site_dir):
    """Каждая группа независима. К листу ведёт только однозначная ссылка этой площадки."""
    evidence = Evidence(site_dir)
    documents = {}
    groups = []
    for key, title, function in (("fees", "Плата за НВОС", _payment),
                                 ("acts", f"Акты за {ctx.period.quarter} квартал" if ctx.period.quarter else "Акты за год", _acts),
                                 ("water", "2-ТП (водхоз)", _water),
                                 ("lab", "Состав по КХА", _composition),
                                 ("norms", "Нормативы по статистике", _standards)):
        try:
            rows, notes = function(ctx, evidence)
            for row in rows:
                if not row.get("source"):
                    row["note"] = _join(row.get("note"), "Уточните источник в карточке")
                elif key != "fees" and (match := re.fullmatch(r"(.+) \(лист (\d+)\)", str(row["source"]))):
                    file, number = match[1], int(match[2])
                    if file not in documents:
                        documents[file] = [d for d in evidence.options() if d["file"] == file]
                    docs = documents[file]
                    if len(docs) == 1 and (number in docs[0]["image_pages"] or
                                           evidence.original_pdf(docs[0]["doc"], number)):
                        row["page"] = dict(doc=docs[0]["doc"], page=number)
                    else:
                        row["note"] = _join(row.get("note"), "Лист не сохранён или источник неоднозначен")
        except Exception:
            logging.getLogger(__name__).exception("Ошибка расшифровки %s", key)
            rows, notes = [], ["Не удалось получить расчёт. Проверьте исходные данные этого раздела."]
        groups.append(dict(key=key, title=title, rows=rows, notes=notes))
    return dict(year=ctx.period.year, groups=groups)
