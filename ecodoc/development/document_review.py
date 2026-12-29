"""Одна проверка реквизитов для колонтитула Word, списка документов и комплекта PDF."""
from __future__ import annotations

from .component_evidence import details_gaps


def _protocol_checks(ctx, lab, review=None):
    if not lab:
        return []
    from .waste_composition import protocol_mis, protocol_requisites



    review = review or lab.get("_row_review") or {}
    confirmed = review.get("confirmed")
    evidence = {**lab, "_row_review": review} if confirmed else lab
    req = protocol_requisites(ctx, evidence)
    checks = list(req["checks"])
    if lab.get("ocr"):
        for field in req["missing"]:
            if field == "даты выполнения исследований" and "период исследований" in checks:
                continue
            if field not in checks:
                checks.append(field)
        if not confirmed and not protocol_mis(lab):
            checks.append("методики по компонентам")
    if lab.get("source_review") and not confirmed:
        checks.append("источники по компонентам")
    return checks


def passport_checks(ctx, d):
    """Проверяется фактически выбранный протокол, без поиска похожего номера."""
    checks = details_gaps(ctx, passport=True, address=d.get("site_address"))
    review = d.get("_row_review") or {}
    if review and not review.get("confirmed"):
        checks.append("источники по компонентам")
    checks.extend(_protocol_checks(ctx, d.get("_lab_record"), review))
    return list(dict.fromkeys(checks))


def composition_checks(ctx, item, *, address=None):
    if address is None:
        from .waste_composition import resolved_place
        address = resolved_place(ctx, item)
    checks = details_gaps(ctx, passport=False, address=address)
    checks.extend(_protocol_checks(ctx, item.get("lab")))
    return list(dict.fromkeys(checks))


def summarize(out):
    """ready и counts — прежняя разбивка по имени файла для интеграций.
    document_state и document_counts различают создание и необходимость сверки.
    Отсутствие найденных пробелов само по себе не означает утверждение.
    """
    counts = dict(generated=0, review=0, draft=0)
    for r in out.get("ready", []):
        r["document_state"] = "review" if r.get("check_fields") else "generated"
        counts[r["document_state"]] += 1
    for r in out.get("drafts", []):
        r["document_state"] = "draft"
        counts["draft"] += 1
    for kit in out.get("kits", []):
        checks = list(kit.get("check_fields") or [])
        if kit.get("error") or not kit.get("pdf"):
            kit["document_state"] = "error"
            counts["error"] = counts.get("error", 0) + 1
            continue
        if kit.get("differs"):
            checks.append("файл Word отличается от данных площадки")
        if kit.get("not_ready"):
            checks.append("данные паспорта изменились")
        if kit.get("snapshot"):
            checks.append("вместо оформления Word использован текстовый снимок")
        if not kit.get("attached"):
            checks.append("листы протокола не подшиты")
        elif kit.get("note"):
            checks.append("приложения к паспорту")
        if checks:
            kit["check_fields"] = list(dict.fromkeys(checks))
        kit["document_state"] = "review" if checks else "generated"
        counts[kit["document_state"]] += 1
    out["document_counts"] = counts
    text = [f"Без замечаний проверки — {counts['generated']}",
            f"для сверки — {counts['review']}", f"черновиков — {counts['draft']}"]
    if counts.get("error"):
        text.append(f"не сформировано — {counts['error']}")
    if out.get("skipped"):
        text.append(f"не выпускаются — {len(out['skipped'])}")
    if counts["review"] or counts["draft"] or counts.get("error"):
        out["approval_ready"] = False
        out["review_status"] = ", ".join(text) + ". До устранения замечаний не утверждайте комплект."
    return out
