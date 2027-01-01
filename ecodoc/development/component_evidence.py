"""Построчная сверка происхождения состава. Сам протокол остаётся неизменным."""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal

from ecodoc.core import waste_refdata as ref
from ecodoc.core.payment_evidence import Evidence, _site_id
from ecodoc.core.waste_agg import norm_fkko

KEY = "component_evidence"


def _signature(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf8")).hexdigest()


def _leaf(ctx, src):
    match = re.fullmatch(r"(.+) \(лист ([1-9][0-9]{0,3})\)", src)
    if not match:
        return None
    ev = Evidence(getattr(ctx, "_loaded_site_dir", None))
    ids = [doc for doc, item in ev.docs.items() if item.get("file") == match[1]]
    page = int(match[2])
    if len(ids) != 1 or not ev.original_pdf(ids[0], page):
        return None
    return {"doc": ids[0], "page": page}


def source_pages(ctx, lab, evidence=None):
    """Проверенные пути к листам одной записи. Номер соседнего листа не вычисляется."""
    if not lab or not isinstance(lab, dict):
        return []
    match = re.fullmatch(r"(.+) \(лист ([1-9][0-9]{0,3})\)", str(lab.get("_src") or ""))
    if not match or str(lab.get("page") or "") != match[2]:
        return []
    ev = evidence or Evidence(getattr(ctx, "_loaded_site_dir", None))
    ids = [doc for doc, item in ev.docs.items() if item.get("file") == match[1]]
    main = int(match[2])
    if len(ids) != 1 or not ev.original_pdf(ids[0], main):
        return []
    doc, = ids
    pages = {main: ["Состав"]}
    for reading in lab.get("readings") or []:
        if not isinstance(reading, dict):
            continue
        page = reading.get("page")
        if type(page) is int and page > 0 and page != main:
            if reading.get("protocol_no") and reading["protocol_no"] != lab.get("protocol_no"):
                continue
            if reading.get("_src") and reading["_src"] != f"{match[1]} (лист {page})":
                continue
            if ev.original_pdf(doc, page):
                pages[page] = ["Сопоставить"]
    dates = lab.get("work_dates_confirmed_page")
    if type(dates) is int and dates in pages:
        pages[dates].append("Сроки")
    names = {}
    for item in lab.get("substances") or []:
        if not isinstance(item, dict):
            continue
        page = item.get("mi_confirmed_page")
        if type(page) is int and page in pages and item.get("mi") and item.get("name"):
            names.setdefault(page, []).append(str(item["name"]))
    result = []
    for page, roles in pages.items():
        if page in names:
            roles.append("Методики")
        if len(roles) > 1 and roles[0] == "Сопоставить" and page in names:
            roles.pop(0)
        result.append(dict(doc=doc, page=page, label=" · ".join(roles), components=names.get(page, [])))
    return result


def _suggestions(lab, rows):
    """Показать уже прочитанное на той же строке, не распространяя общую МИ."""
    if lab.get("source_review"):
        return rows
    hints = {}
    for s in lab.get("substances") or []:
        if not isinstance(s, dict) or s.get("unit") != "%" or not _clean(s.get("mi"), 180):
            continue
        key = _key(dict(name=s.get("name"), percent=s.get("value")))
        hints.setdefault(key, []).append(s["mi"].strip())
    return [{**r, "suggested": hints[_key(r)][0]} if len(hints.get(_key(r), [])) == 1 else r for r in rows]


def _key(row):
    return str(row.get("name", "")).casefold().strip(), ref.parse_value(row.get("percent"))


def _lines(lab):
    from .waste_passport import protocol_rows
    good, bad = protocol_rows(lab)
    if not good or bad or lab.get("incomplete"):
        return []
    raw = [dict(name=s.get("name"), percent=s.get("value", s.get("percent")),
                unit=s.get("unit", "")) for s in good]
    normalized, note = ref.normalize_components(raw, rescale=False)
    if len(normalized) != len(raw) or ref.is_incomplete_note(note):
        return []
    keys = [_key(r) for r in normalized]
    if len(set(keys)) != len(keys) or any(not name or v is None or not 0 <= v <= 100 for name, v in keys):
        return []
    if sum(Decimal(str(v)) for _, v in keys) != Decimal(100):
        return []
    return [{"name": r["name"], "percent": str(r["percent"])} for r in normalized]


def _clean(s, limit):
    if not isinstance(s, str) or len(s) > limit or any(ord(c) < 32 for c in s):
        return ""
    return s.strip()


def review_methods(lab):
    """Общая МИ при OCR бывает лишь первым прочитанным значением столбца."""
    items = lab.get("substances") or []
    return bool(lab.get("ocr") and len(items) > 1 and
                any(isinstance(s, dict) and not str(s.get("mi") or "").strip() for s in items))


def _document_reference(text):
    """Отличать ссылку на документ от метода, общего слова и указателя на сноску."""
    value = re.sub(r"\s+", " ", text.casefold())
    if re.search(r"\b(?:нет|без|отсутств\w*|не\s+(?:предостав\w*|найден\w*|имее\w*|подтверж\w*))\b", value):
        return False
    if re.search(r"(?:\*{2}|сноск|неизвест|не указан|нет данн|не представлен|уточнит)", value):
        return False
    if re.search(r"(?:^|[\s(])(?:пнд\s*ф|м[вуи]?[-–\s]*\d|методик\w*\s+измер|протокол\b)", value):
        return False

    name = re.search(r"\b(?:ту|гост|сто|тр|тс|тп|паспорт\w*|регламент\w*|акт\w*|проект\w*|спецификац\w*|"
                     r"письм\w*|справк\w*|сертификат\w*|инструкц\w*|ведомост\w*|декларац\w*|"
                     r"накладн\w*|технологическ\w+ карт\w*|черт[её]ж\w*|рецептур\w*|сведени\w*|"
                     r"техдокументаци\w*|документаци\w*|решени\w*|заключени\w*|раздел)\b", value)
    significant = re.sub(r"\b(?:стр(?:аница)?|лист|табл(?:ица)?|пункт|п|приложение)\.?\s*№?\s*\d+(?:[.-]\d+)*", "", value)
    significant = re.sub(r"\b(?:раздел|строк[аи]|граф[ае]|позиция|компонент|глава|рисунок)\s*№?\s*\d+(?:[.-]\d+)*", "", significant)
    significant = re.sub(r"[\d\s.,]+\s*(?:%|(?:мг|г|кг)\s*/\s*(?:кг|г|т)|процент\w*)", " ", significant)
    significant = re.sub(r"\b\d{11}\b", "", significant)
    if not name or not re.search(r"\d", significant):
        return False
    if re.fullmatch(r"(?:сведени\w*|техдокументаци\w*|документаци\w*|раздел)", name[0]):
        return bool(re.search(r"(?:№\s*[\w/-]*\d|\d{1,2}[./-]\d{1,2}[./-]\d{2,4})", significant))
    return True


def document_options(ctx):
    """Индекс для выбора. Проверка содержимого выполняется при каждом применении."""
    ev = Evidence(getattr(ctx, "_loaded_site_dir", None))
    options = []
    for doc, item in ev.docs.items():
        name, pages = item.get("file"), item.get("pages_total")
        if (isinstance(name, str) and name.lower().endswith(".pdf") and
                re.fullmatch(r"[1-9][0-9]{0,3}", str(pages))):
            options.append(dict(doc=doc, file=name, pages=int(pages)))
    return sorted(options, key=lambda x: x["file"].casefold())


def _document_page(ev, attachment, lab_doc):
    if not isinstance(attachment, dict):
        return None
    doc, page = attachment.get("doc"), attachment.get("page")
    if (not isinstance(doc, str) or doc == lab_doc or type(page) is not int or
            not (1 <= page <= 9999)):
        return None
    path = ev.original_pdf(doc, page)
    if not path:
        return None
    return dict(doc=doc, page=page, file=path.name)


def _validated(rows, decisions, require_document, *, evidence, lab_doc, reading=False, ctx=None):
    if not rows or not isinstance(decisions, list) or len(rows) != len(decisions):
        return []
    result = []
    for line, choice in zip(rows, decisions):
        if not isinstance(choice, dict):
            return []
        kind = choice.get("kind")
        text = _clean(choice.get("detail"), 180)
        if any(choice.get(k) != line[k] for k in ("name", "percent")):
            return []
        if kind == "footnote" and require_document:
            result.append(dict(name=line["name"], percent=line["percent"], kind=kind, detail=""))
            continue
        if kind == "protocol" and (not re.search(r"\d", text) or re.search(
                r"заказчик|сноск|не\s+указан|неизвест|нет\s+(?:данных|методики)|отсутств|протокол\s*№|%|мг\s*/\s*кг",
                text, re.I)):
            return []
        line = {"name": line["name"], "percent": line["percent"]}
        if kind == "document":
            if not _document_reference(text):
                return []
            if "attachment" in choice:
                proof = _document_page(evidence, choice["attachment"], lab_doc)
                if proof:
                    line["attachment"] = proof
                    if reading:
                        from .document_identity import verify
                        line["verification"] = verify(evidence, proof, text, line["name"], line["percent"], ctx=ctx)
                elif reading:
                    line["lost"] = True
                else:
                    return []
        if (kind not in ("protocol", "document") or not re.search(r"[а-яёa-z]", text, re.I)
                or len(re.findall(r"[а-яёa-z0-9]", text, re.I)) < 3):
            return []
        if text.casefold().strip(" .?!-") in (
            "неизвестно", "нет", "нет данных", "не указано", "уточнить", "нет сведений",
            "документ", "документация", "документация заказчика", "протокол", "методика",
            "см протокол", "см. протокол", "без данных", "отсутствует", "нет информации",
        ):
            return []
        result.append({**line, "kind": kind, "detail": text})

    if require_document and not any(r["kind"] in ("document", "footnote") for r in result):
        return []
    methods = {r["detail"].casefold() for r in result if r["kind"] == "protocol"}
    if any(r["detail"].casefold() in methods for r in result if r["kind"] == "document"):
        return []
    return result


def inspect(ctx, code, lab):
    from .waste_passport import protocol_owner, unsure_protocol_no
    from .protocol_basis import document
    src = str(lab.get("source_review_src") or lab.get("_src") or "")
    leaf = _leaf(ctx, src)
    primary = str(lab.get("_src") or "")
    original = _leaf(ctx, primary) if primary != src else leaf
    note_page = re.search(r"на листе\s+([0-9]+)\b", str(lab.get("source_review") or ""), re.I)
    if (not original or not leaf or original["doc"] != leaf["doc"]
            or str(lab.get("page") or "") != str(original["page"])
            or (note_page and int(note_page[1]) != leaf["page"])
            or (leaf != original and not any(
                isinstance(r, dict) and str(r.get("page")) == str(leaf["page"])
                for r in lab.get("readings") or []))):
        leaf = None
    rows = _lines(lab)
    proto = document(lab)
    block = ""
    if not rows:
        block = "Проверьте все компоненты и сумму долей в исходной таблице."
    elif not leaf:
        block = "Нужен доступный оригинал PDF с однозначным номером листа на этой площадке."
    elif (protocol_owner(ctx, lab) != 0 or unsure_protocol_no(lab) or
          not proto["number"] or not proto["date"] or norm_fkko(lab.get("fkko")) != code):
        block = "Сначала проверьте код отхода, заказчика, дату и номер протокола."
    site = getattr(ctx, "_loaded_site_dir", None)
    identity = {k: lab.get(k) for k in (
        "_src", "page", "customer", "customer_inn", "object", "sample_act", "sample_act_date",
        "sample_id", "sample_place", "work_start", "work_end", "lab", "lab_attestation", "method_doc", "readings",
    )}
    key = _signature([identity, code, ctx.organization.inn, ctx.organization.name, ctx.extra.get("site_name"),
                      _site_id(site) if site else "",
                      proto, src, leaf, lab.get("substances"), lab.get("source_review"), rows])
    saved = ctx.extra.get(KEY)
    saved = saved.get(code) if isinstance(saved, dict) else None
    choices = []
    if not block and isinstance(saved, dict) and saved.get("signature") == key:
        content = [key, src, saved.get("rows")]
        if saved.get("source") == src and saved.get("check") == _signature(content):
            choices = _validated(rows, saved.get("rows"), lab.get("source_review"),
                                 evidence=Evidence(site), lab_doc=leaf["doc"], reading=True, ctx=ctx)
    lost = any(r.get("lost") for r in choices)
    unlinked = any(r["kind"] == "document" and not r.get("attachment") for r in choices)
    mismatch = any(r.get("verification", {}).get("status", "matched") != "matched" for r in choices)
    partial = unlinked or mismatch or any(r["kind"] == "footnote" for r in choices)
    pages = source_pages(ctx, lab) if leaf else []
    for row in choices:
        if proof := row.get("attachment"):
            pages.append({**proof, "label": proof["file"], "components": [row["name"]]})
            heading = row.get("verification", {}).get("page")
            if heading and heading != proof["page"]:
                pages.append({**proof, "page": heading, "label": "Реквизиты", "components": [row["name"]]})
    return dict(fkko=code, source=src, leaf=leaf, signature=key, number=proto["number"],
                date=proto["date"], require_document=bool(lab.get("source_review")),
                message=lab.get("source_review") or (
                    "Методики распознаны не для всех строк. Сравните с таблицей измерений протокола. "
                    "Одна общая методика может относиться только к первому компоненту."), block=block,
                confirmed=bool(choices) and not partial, partial=partial, stale=lost or bool(saved and not choices), rows=choices or _suggestions(lab, rows),
                needs_attachment=unlinked or mismatch, mismatch=mismatch, source_pages=pages)


def decide(ctx, changes):
    from .waste_passport import _details, passport_targets
    if not isinstance(changes, dict) or not changes:
        return ["Укажите код отхода и данные строк состава."], []
    updated = dict(ctx.extra.get(KEY) or {})
    changed = []
    for code, request in changes.items():
        matches = [w for w, _, skip in passport_targets(ctx) if not skip and norm_fkko(w.fkko_code) == code]
        matches.extend(w for w in ctx.wastes if str(w.hazard_class) == "5" and norm_fkko(w.fkko_code) == code)
        if len(matches) != 1:
            return ["Выберите одну действующую позицию перечня отходов."], []
        d = _details(ctx, matches[0])
        review = d.get("_row_review")
        if not review or not isinstance(request, dict) or request.get("signature") != review["signature"]:
            return ["Исходные данные изменились. Перечитайте площадку и повторите сверку."], []
        if request.get("undo") is True:
            updated.pop(code, None)
        else:
            if review["block"] or d.get("_protocol_review", {}).get("reason") or d.get("_comp_kind") != "protocol":
                return [review["block"] or "Сначала устраните расхождение карточки и протокола."], []
            rows = _validated(review["rows"], request.get("rows"), review["require_document"],
                              evidence=Evidence(getattr(ctx, "_loaded_site_dir", None)),
                              lab_doc=review["leaf"]["doc"])
            if not rows or request.get("checked") is not True:
                hint = ("Проверьте вид документа, реквизиты и выбранный лист PDF этой площадки. "
                        "Если файл изменился, откройте площадку заново. "
                        "Название методики или слово «заказчик» не заменяет документ.")
                if review["require_document"]:
                    hint += " Если реквизитов нет, выберите «Только сноска в расчёте». Сохранится черновик."
                return [hint], []
            updated[code] = {
                "signature": review["signature"], "rows": rows, "source": review["source"],
                "check": _signature([review["signature"], review["source"], rows]),
            }
        changed.append(f"component_evidence:{code}")
    if updated:
        ctx.extra[KEY] = updated
    else:
        ctx.extra.pop(KEY, None)
    return [], changed


def source_for(review, component, *, allow_partial=False):
    if review and (review["confirmed"] or (allow_partial and review.get("partial"))):
        return next((r for r in review["rows"] if _key(r) == _key(component)), None)


def partial_method(review):
    return "Сверено по строкам. " + ". ".join(
        f'{r["name"]} {r["percent"].replace(".", ",")} % — {describe(r, review)}'
        for r in review["rows"])


def method(review):
    parts = []
    if any(r["kind"] == "protocol" for r in review["rows"]):
        from .waste_passport import _METHOD_BY_KIND
        methods = list(dict.fromkeys(r["detail"] for r in review["rows"] if r["kind"] == "protocol"))
        label = _METHOD_BY_KIND.get(ref.analysis_kind_by_mi("; ".join(methods)), "анализ")
        parts.append(f'{label} по протоколу № {review["number"]} от {review["date"]} ({", ".join(methods)})')
    if any(r["kind"] == "document" for r in review["rows"]):
        parts.append("по документации заказчика")
    return " и ".join(parts)


def describe(line, review):
    if line["kind"] == "footnote":
        return f'Сноска на листе {review["leaf"]["page"]} расчёта. Нужен первичный документ'
    if line["kind"] == "document":
        if (line.get("verification") or {}).get("status") != "matched":
            return "Требуется сверка с первичным документом заказчика"
        if proof := line.get("attachment"):
            return f'{line["detail"]}, лист {proof["page"]}'
        return "Требуется сверка с первичным документом заказчика"
    return f'протокол № {review["number"]} от {review["date"]}, {line["detail"]}'


def date_checks(out, act_date, ocr):
    """Проверяем печатную копию. Распознанное значение в исходнике не меняется."""
    from datetime import datetime
    checks = []
    def read(raw):
        try:
            return datetime.strptime(raw, "%d.%m.%Y").date()
        except ValueError:
            return None

    issue, start, end = (read(out[key]) for key in ("date", "work_start", "work_end"))
    act_dates = re.findall(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b", out["sample_act"])
    accepted = read(act_date or (act_dates[-1] if act_dates else ""))
    if ((act_date or act_dates) and (not accepted or any(read(s) != accepted for s in act_dates))
            or ocr and not out["sample_act"]):
        out["sample_act"] = ""
        checks.append("акт приёмки проб")
    if ((ocr and (not start or not end))
            or (start and end and end < start)
            or any(out[k] and not d and re.fullmatch(r"[\d.]+", out[k])
                   for k, d in (("work_start", start), ("work_end", end)))):
        out["work_start"] = out["work_end"] = ""
        checks.append("период исследований")
    if accepted and start and start != accepted and ocr:

        checks.append("даты акта и начала работ различаются")
    if ((issue and any(d and issue < d for d in (accepted, start, end)))
            or (out["date"] and not issue and re.fullmatch(r"[\d.]+", out["date"]))):
        out["date"] = ""
        checks.append("дата протокола")
    return checks


def details_gaps(ctx, *, passport, address=None):
    """Отдельно проверяем заполнение формы и достоверность компонентного состава."""
    org = ctx.organization
    if address is None:
        address = ref.site_address_for(ctx)
    labels = [("наименование", org.name), ("ИНН", org.inn),
              ("адрес организации", org.address), ("место образования", address)]
    if passport:
        from ecodoc.core.approver import approver
        signer = approver(ctx)
        labels.extend([("ОКПО", org.okpo), ("ОКВЭД", org.okved),
                       ("подписант", signer["fio"] if signer else org.director_name)])
        if signer:
            labels.append(("должность подписанта", signer["lines"]))
    else:
        labels.append(("ОГРНИП" if org.is_individual else "ОГРН", org.ogrn))
    def empty(value):
        if isinstance(value, (list, tuple)):
            return all(empty(v) for v in value)
        return str(value or "").strip(" —–-_") == ""
    missing = [key for key, value in labels if empty(value)]
    if str(address).startswith("Место образования не указано"):
        missing.append("место образования")
    if address and address == org.address and ref.site_address_source(ctx) == "org":
        missing.append("подтвердить совпадение адресов")
    return missing


def split_table(table):
    """На следующей странице Word нужны и названия граф, и единицы."""
    from docx.oxml import OxmlElement
    for i, row in enumerate(table.rows):
        props = row._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        if i == 0:
            props.append(OxmlElement("w:tblHeader"))
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.paragraph_format.keep_with_next = True


def check_footer(doc, gaps):
    if not gaps:
        return
    from docx.shared import Pt, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    footer = doc.sections[-1].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.paragraph_format.space_before = footer.paragraph_format.space_after = Pt(0)
    run = footer.add_run("ДЛЯ СВЕРКИ · НЕ ДЛЯ УТВЕРЖДЕНИЯ\n" + ", ".join(gaps))
    run.font.size = Pt(9)
    run.bold = True
    run.font.color.rgb = RGBColor.from_string("8C301C")
