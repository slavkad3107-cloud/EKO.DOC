"""Принадлежность строк платы. Разделяем исходные записи до расчёта ставок
и устранения дублей. Целые суммы и массы по умолчанию не делим.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import re

from ecodoc.core import nvos, payment_evidence, sanitize, sanitize_sources, site_profile
from ecodoc.core.waste_agg import norm_fkko
from ecodoc.calendar.engine import category_of
from ecodoc.core.models import Medium, ReportContext
from ecodoc.parsers import oktmo
from .calc import PaymentResult, waste_section
from .editions import KIND_SECTIONS


@dataclass
class Allocation:
    contexts: list[ReportContext] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _text(x):
    return x.strip() if isinstance(x, str) else ""


def _subject(code):
    if not re.fullmatch(r"[0-9]{8}(?:[0-9]{3})?", code):
        return ""
    if not oktmo.describe(code)["known"]:
        return ""
    return oktmo.subject_of_prefix(oktmo.prefix_of_oktmo(code))


def _kind(row):
    if hasattr(row, "fkko_code"):
        section = waste_section(row)
        return next(key for key, sections in KIND_SECTIONS.items() if section in sections)
    return "water" if row.medium == Medium.WATER else ("png" if row.is_flare else "air")


def _records(ctx):
    for i, row in enumerate(ctx.pollutants, 1):
        if row.mass_norm or row.mass_limit or row.mass_over:
            label = "Сбросы" if row.medium == Medium.WATER else "Выбросы"
            yield row, f"{label}, строка {i} ({row.code or row.name})"
    for i, row in enumerate(ctx.wastes, 1):
        if row.placed_norm or row.placed_over:
            yield row, f"Размещение отходов, строка {i} ({row.fkko_code or row.name})"


def _filled(value):
    if isinstance(value, dict):
        return any(_filled(v) for v in value.values())
    return bool(value) and not re.fullmatch(r"0+(?:[.,]0+)?", str(value).strip())


def resolve(ctx: ReportContext, objects) -> Allocation:
    """План для одной декларации. При неполноте привязки оставляем общий
    ориентир черновика. Для нескольких субъектов нужны отдельные декларации.
    """
    plan = Allocation()
    registered = {nvos.normalize(o.code): o for o in objects if nvos.is_valid(o.code)}
    records = list(_records(ctx))
    many = len(registered) > 1
    explicit = any(payment_evidence.linked(r) or r.payment_object or r.payment_source or getattr(r, "payment_point", "")
                   or getattr(r, "payment_oktmo", "") for r, _ in records)
    decl = (ctx.extra or {}).get("declaration")
    if decl is not None and not isinstance(decl, dict):
        plan.problems.append("Проверьте формат реквизитов декларации.")
        return plan
    explicit = explicit or any(_filled((decl or {}).get(k)) for k in
                               ("by_object", "advance", "offset", "deduction", "tko_accepted"))
    if not records and isinstance(decl, dict) and any(_filled(decl.get(k)) for k in
            ("by_object", "advance", "offset", "deduction", "tko_accepted")):
        plan.problems.append("Не найдены строки начислений для расчётов по объектам. Сверьте платежи.")
        return plan
    if not registered or (not many and not explicit):
        for row, label in records:
            if row.payment_object and nvos.normalize(row.payment_object) not in registered:
                plan.problems.append(f"{label} — выбранного кода НВОС больше нет. Выберите объект заново.")
        return plan
    if len(registered) != len(objects) or site_profile.has_mixed_objects(ctx):
        return plan
    if not records:
        return plan
    grouped = {code: [] for code in registered}
    evidence = None
    for row, label in records:
        key = nvos.normalize(row.payment_object)
        if not many and not key:
            key = next(iter(registered))
        if key not in registered:
            plan.problems.append(f"{label} — выберите действующий код НВОС в карточке объекта.")
            continue
        if payment_evidence.linked(row):
            if evidence is None:
                evidence = payment_evidence.Evidence(getattr(ctx, "_loaded_site_dir", None))
            error = evidence.check(row)
            if error:
                plan.notes.append(f"{key} — {label}. {error}")
        elif not _text(row.payment_source):
            plan.notes.append(f"{label} — укажите первичный документ для платы во вкладке ОБЪЕКТ.")
        grouped[key].append(row)
    if plan.problems:
        return plan

    extra = ctx.extra or {}
    declaration = extra.get("declaration") or {}

    if many and (extra.get("emission_sources") or extra.get("air_substances")):
        plan.problems.append("В базе общий перечень источников или веществ. Сверьте инвентаризацию по площадкам.")
    per_object = declaration.get("by_object") or {}
    if not isinstance(per_object, dict) or set(per_object) - set(registered):
        plan.problems.append("Проверьте реквизиты декларации по кодам НВОС. Есть неизвестный код или неверная запись.")
        return plan
    if (many or per_object) and any(_filled(declaration.get(k)) for k in
                                    ("deduction", "advance", "offset", "tko_accepted", "offset_decision", "payment_basis")):
        plan.problems.append("Вычеты, зачёты или авансы заданы общей суммой. Разнесите их по объектам.")
    if many and any(declaration.get(k) for k in ("stationary_source", "water_outlet", "oro", "air_limits",
                                         "water_limits", "waste_limits", "water_permit", "waste_permit",
                                         "oktmo", "byproduct_dates")):
        plan.problems.append("Общие реквизиты источников, лимитов или разрешений требуют сверки по объектам.")
    subjects = set()
    for code, obj in registered.items():
        rows = grouped[code]
        if not rows:
            plan.problems.append(f"{code} — нет строк платы. Отсутствие сведений нельзя считать нулевой платой.")
            continue
        subject = _subject(_text(obj.oktmo))
        if not subject:
            plan.problems.append(f"{code} — сверьте ОКТМО объекта с классификатором.")
        elif code.split("-")[0] != _text(obj.oktmo)[:2]:
            plan.problems.append(f"{code} — проверьте соответствие региона кода НВОС и ОКТМО.")
        subjects.add(subject)
        if category_of(obj) not in {"I", "II", "III", "IV"} or not _text(obj.address):
            plan.notes.append(f"{code} — уточните категорию и адрес объекта.")
        local = dict(declaration)
        local.pop("by_object", None)
        overrides = per_object.get(code, {})
        if not isinstance(overrides, dict):
            plan.problems.append(f"{code} — проверьте формат индивидуальных реквизитов.")
            continue
        local.update(overrides)
        mappings = ("oktmo", "stationary_source", "water_outlet", "oro", "waste_limits",
                    "air_limits", "water_limits", "kbk", "byproduct_dates")
        if any(local.get(k) is not None and not isinstance(local[k], dict) for k in mappings):
            plan.problems.append(f"{code} — проверьте формат сведений о месте платы, источниках и лимитах.")
            continue
        assigned = local.get("oktmo") or {}
        local["oktmo"] = dict(assigned)
        for field in ("waste_permit", "water_permit"):
            permit = local.get(field)
            if not _text(permit.get("number") if isinstance(permit, dict) else permit):
                local.pop(field, None)
        oro = local.get("oro") or {}
        if not (_text(oro.get("name")) or _text(oro.get("number"))):
            local.pop("oro", None)
        limits = local.get("waste_limits") or {}
        cleaned = {norm_fkko(k): v for k, v in limits.items()}
        if len(cleaned) != len(limits):
            plan.notes.append(f"{code} — проверьте повтор кода ФККО в лимитах размещения.")
        if limits:
            local["waste_limits"] = cleaned
        points = {}
        seen = set()
        for row in rows:
            kind = _kind(row)
            if hasattr(row, "fkko_code"):

                location = _text(row.payment_oktmo) or _text(assigned.get(kind))
                fkko = norm_fkko(row.fkko_code)
                if limits and not re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", str(cleaned.get(fkko, "")).strip()):
                    plan.notes.append(f"{code} — проверьте лимит размещения для ФККО {fkko}.")
                if many and ctx.waste_acts and any(norm_fkko(a.fkko_code) == fkko for a in ctx.waste_acts):
                    plan.notes.append(f"{code} — проверьте распределение движения по общим актам для ФККО {fkko}.")
                region = _subject(location)
                if not region:
                    plan.problems.append(f"{code} — укажите ОКТМО места размещения отхода {row.fkko_code} "
                                         "во вкладке ОБЪЕКТ → Плата за НВОС.")
                elif local["oktmo"].setdefault(kind, location) != location:
                    plan.problems.append(f"{code} — ОКТМО места размещения расходится с другой строкой или "
                                         "с ранее заданным ОКТМО декларации. Проверьте оба значения.")
                else:
                    subjects.add(region)
                if kind not in ("waste", "tko"):
                    plan.notes.append(f"{code} — требуется отдельная сверка места складирования или нарушения.")
            else:
                if kind != "water" and sanitize_sources.is_project_mass(row.source) and (
                        many or extra.get("air_fact_confirmed") is not True):
                    plan.notes.append(f"{code} — проверьте фактическую массу «{row.name}» по учёту. "
                                      "В строке указаны проектные данные.")
                point = _text(row.payment_point)
                target = "water_outlet" if kind == "water" else "stationary_source"
                point = point or _text((local.get(target) or {}).get("number"))
                if not point:
                    plan.notes.append(f"{code} — добавьте номер источника или выпуска для «{row.name}».")
                points.setdefault(target, set()).add(point)
                for band in ("mass_norm", "mass_limit", "mass_over"):
                    if not getattr(row, band):
                        continue
                    key = (kind, point, sanitize.norm_code(row.code) or sanitize.norm_name(row.name), band)
                    if key in seen:
                        plan.notes.append(f"{code} — повтор массы «{row.name}» по одному источнику. "
                                          "Сверьте документы и объедините строки только после проверки.")
                    seen.add(key)
        for target, numbers in points.items():
            multiple = len(numbers) > 1
            if multiple:


                affected = [r for r in rows if hasattr(r, "medium") and
                            (r.medium == Medium.WATER) == (target == "water_outlet")]
                if "" in numbers or any(not r.payment_doc for r in affected):
                    plan.notes.append(f"{code} — для разбивки по источникам или выпускам "
                                      "сверьте номера и привяжите лист к каждой массе.")
                limits_key = "water_limits" if target == "water_outlet" else "air_limits"
                if local.get(limits_key) or (local.get(target) or {}).get("number"):
                    plan.notes.append(f"{code} — общие лимиты или реквизиты требуют сверки по каждому источнику.")
                if any(_kind(r) == "png" for r in affected):
                    plan.notes.append(f"{code} — проверьте разбивку ПНГ по факелам.")
            if numbers:
                point = "" if multiple else next(iter(numbers))
                info = dict(local.get(target) or {})
                if info.get("number") and str(info["number"]).strip() != point:
                    plan.problems.append(f"{code} — номер источника или выпуска расходится с реквизитами декларации.")
                kinds = ("water",) if target == "water_outlet" else ("air", "png")
                for kind in kinds:
                    if not any(_kind(row) == kind for row in rows):
                        continue
                    location = _text(info.get("oktmo")) or _text(local["oktmo"].get(kind)) or obj.oktmo
                    if local["oktmo"].setdefault(kind, location) != location or (
                            info.get("oktmo") and info["oktmo"] != location):
                        plan.problems.append(f"{code} — разные ОКТМО в расчёте и реквизитах источника или выпуска.")
                    if _subject(location) != subject:
                        plan.problems.append(f"{code} — проверьте ОКТМО стационарного источника или выпуска.")
                    info["oktmo"] = location
                local[target] = {**info, "number": point}
        data = {k: v for k, v in extra.items() if not many or k not in ("site_address", "site_oktmo")}
        data["declaration"] = local
        plan.contexts.append(replace(ctx, objects=[obj], extra=data, waste_acts=[],
                                     pollutants=[r for r in rows if hasattr(r, "medium")],
                                     wastes=[r for r in rows if hasattr(r, "fkko_code")]))
    if len(subjects - {""}) > 1:
        plan.problems.append("Объекты или места размещения в разных субъектах РФ. Сформируйте отдельные декларации.")
    if plan.problems:
        plan.contexts.clear()
    return plan


def point_contexts(ctx):
    """Отдельная сводка для каждого источника внутри одного объекта."""
    groups = {}
    for row in ctx.pollutants:
        medium = "water" if row.medium == Medium.WATER else "air"
        groups.setdefault((medium, _text(row.payment_point)), []).append(row)
    if len(groups) == len({medium for medium, _ in groups}):
        return
    if ctx.wastes:
        groups[("waste", "")] = []
    for (medium, point), rows in groups.items():
        local = dict(ctx.extra["declaration"])

        for key in ("deduction", "advance", "offset", "tko_accepted", "payment_basis", "offset_decision"):
            local.pop(key, None)
        if medium != "waste":
            target = "water_outlet" if medium == "water" else "stationary_source"
            info = dict(local.get(target) or {})
            info["number"] = point or info.get("number", "")
            local[target] = info
        part = replace(ctx, pollutants=rows, wastes=ctx.wastes if medium == "waste" else [],
                       extra={**ctx.extra, "declaration": local})
        yield medium, point, part


def combine(parts) -> PaymentResult:
    """Складываем уже округлённые суммы объекта, сохраняя исходные строки."""
    out = PaymentResult()
    for part in parts:
        code = part.ctx.objects[0].code
        calc = part.calc
        out.lines.extend(calc.lines)
        for key, amount in calc.by_section.items():
            out.by_section[key] = out.by_section.get(key, 0) + amount
        for key in ("total_air", "total_water", "total_waste", "total"):
            setattr(out, key, getattr(out, key) + getattr(calc, key))
        out.warnings.extend(f"{code} — {w}" for w in calc.warnings)
        out.excluded.extend(dict(e, object_code=code) for e in calc.excluded)
        out.draft_notes.extend(dict(e, object_code=code) for e in calc.draft_notes)
    return out


def sources(part):
    """Строки входа до объединения корзин и пересчёта по ставкам."""
    ob = part.ctx.objects[0]
    for row, label in _records(part.ctx):
        waste = hasattr(row, "fkko_code")
        target = "water_outlet" if _kind(row) == "water" else "stationary_source"
        point = "" if waste else _text(row.payment_point) or part._decl_extra()[target].get("number", "")
        yield (ob.code, ob.name, part._calc_okt(_kind(row))[0], label, point, payment_evidence.label(row),
               row.placed_norm if waste else row.mass_norm, "" if waste else row.mass_limit,
               row.placed_over if waste else row.mass_over)
