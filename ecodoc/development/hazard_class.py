"""Расчёт класса опасности отхода по критериям Минприроды России.

Действующие критерии — приказ Минприроды от 31.03.2025 № 158 (в силе
с 01.09.2025, заменил приказ № 536 от 04.12.2014; шкала K не менялась).

Компонентный метод (раздел II Критериев): по каждому компоненту отхода
известен коэффициент степени опасности Wi (мг/кг), рассчитывается
K = Σ(Ci / Wi), где Ci — концентрация компонента (мг/кг). Класс — по
приложению № 1 к Критериям:
  10^6 ≥ K > 10^4 → I класс (чрезвычайно опасные)
  10^4 ≥ K > 10^3 → II класс (высокоопасные)
  10^3 ≥ K > 10^2 → III класс (умеренно опасные)
  10^2 ≥ K > 10   → IV класс (малоопасные)
  K ≤ 10          → V класс (практически неопасные)
Верхняя граница каждого диапазона включается, нижняя — нет:
K = 10^4 — это II класс, K = 10 — это V.

Wi компонентов — из справочника core/waste_refdata.WI_TABLE (п. 11 и
приложение № 4 к Критериям, БДО — с указанием источника у каждого) либо
задаётся вручную. Состав (Ci) — из протокола состава отхода / паспорта /
ООС (extra.waste_passports), в % → мг/кг (× 10 000). Биотестирование (для
подтверждения V класса) в расчёт не входит — это отдельная процедура
(раздел III Критериев).
"""
from __future__ import annotations

import math
import re
from decimal import Decimal
from fractions import Fraction
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Component:
    name: str
    ci: float
    wi: float
    percent: float | None = None
    wi_source: str = ""
    review: str = ""


@dataclass
class HazardResult:
    k_total: float
    hazard_class: int | None
    components: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unfinished: str = ""
    provisional: bool = False
    review_note: str = ""


UNFINISHED = "расчёт не завершён"
MISSING_WI_LABEL = "Не учтены (нет Wi): "
DRAFT_PREFIX = "ЧЕРНОВИК_"






WI_ALIASES = (
    ("материалы штукатурные", "Строительный раствор (затвердевший)", ""),
    ("штукатурный раствор", "Строительный раствор (затвердевший)", ""),
    ("штукатурка", "Строительный раствор (затвердевший)", ""),
    ("линолеум", "Поливинилхлорид", " — справочно, по ПВХ-основе линолеума"),
)



NPA = "приказ Минприроды России от 31.03.2025 № 158"
SCALE = ("10⁶ ≥ K > 10⁴ — I класс; 10⁴ ≥ K > 10³ — II класс; "
         "10³ ≥ K > 10² — III класс; 10² ≥ K > 10 — IV класс; K ≤ 10 — V класс")


def _class_by_k(k: float) -> int:

    if k > 1e4:
        return 1
    if k > 1e3:
        return 2
    if k > 1e2:
        return 3
    if k > 10:
        return 4
    return 5


def calculate(components: list[Component]) -> HazardResult:
    """K = Σ(Ci/Wi) и класс опасности по действующим Критериям (пр. № 158).

    Класс определяется только по ПОЛНОМУ расчёту: у каждого компонента есть
    Wi и сумма концентраций — 100 %. Неполная сумма не даёт класса.
    Допуск на представление float не покрывает содержательных пропусков."""
    res = HazardResult(k_total=0.0, hazard_class=None)
    reasons: list[str] = []
    if not components:
        reasons.append("нет компонентов")
    if any(isinstance(v, bool) or not math.isfinite(v)
           for c in components for v in (c.ci, c.wi, c.percent if c.percent is not None else 0)):
        raise ValueError("Концентрации, доли и коэффициенты Wi должны быть конечными числами")
    total_ci = sum(Fraction(str(c.ci)) for c in components)
    if components and total_ci <= 0:
        reasons.append("не указано положительное содержание компонентов")
    if total_ci and abs(total_ci - 1_000_000) > Fraction(1, 1_000_000):
        res.warnings.append(
            f"Сумма концентраций компонентов {_value_text(float(total_ci))} мг/кг ≠ 1 000 000 "
            f"(100%) — проверьте состав отхода")
        reasons.append(f"сумма содержаний {float(total_ci / 10000)} % вместо 100 %")


    k = Fraction(0)
    missing: list[str] = []
    review: list[str] = []
    for c in components:
        if c.review and c.review not in reasons:
            reasons.append(c.review)
        if not str(c.name or "").strip():
            reasons.append("компонент без наименования")
        valid = 0 <= c.ci <= 1_000_000
        if not valid:
            reasons.append(f"{c.name} — концентрация вне диапазона 0–1 000 000 мг/кг")
        if c.percent is not None and (not 0 <= c.percent <= 100 or
                not math.isclose(c.percent * 10000, c.ci, rel_tol=1e-12, abs_tol=1e-9)):
            reasons.append(f"{c.name} — содержание в процентах не согласуется с Ci в мг/кг")
        source = c.wi_source or ""
        if ("содержание в почвах" in source or
                ("п. 11 Критериев" in source and
                 re.search(r"загрязн|засор[её]н|примес|содерж[аи]|пропитан", c.name, re.I))):
            reasons.append(f"{c.name} — требуется проверить состав и основание для Wi по п. 11")
            valid = False
        if "уточните степень окисления" in source:
            reasons.append(f"{c.name} — уточните степень окисления хрома для выбора Wi")
            valid = False
        if "сверить с БДО" in source or "справочно" in source or "алиас «" in source:
            review.append(c.name)
        if c.wi <= 0:
            missing.append(c.name)
            valid = False
        ki = Fraction(str(c.ci)) / Fraction(str(c.wi)) if valid else Fraction(0)
        if ki > 1_000_000:
            reasons.append(f"{c.name} — Ki больше максимума шкалы. Проверьте Wi и единицы.")
            valid = False
            ki = Fraction(0)
        k += ki
        pct = c.percent if c.percent is not None else c.ci / 10_000.0
        res.components.append({"name": c.name, "ci": c.ci, "wi": c.wi,
                               "ki": _round_keep(float(ki), 4), "percent": pct,
                               "ki_exact": float(ki) if valid else None,
                               "wi_source": source})
    if k > 1_000_000:
        reasons.append("показатель K выше диапазона приложения № 1")
    if review:
        res.provisional = True
        res.review_note = ("Предварительный расчёт. Проверьте исходные данные Wi для "
                           + ", ".join(dict.fromkeys(review)))
    if missing:


        res.warnings.append(MISSING_WI_LABEL + ", ".join(missing))
        reasons.append("нет Wi у компонентов: " + ", ".join(missing))
    res.k_total = float(k)
    if reasons:
        res.unfinished = f"{UNFINISHED}: " + "; ".join(reasons)
        res.warnings.append(res.unfinished)
    else:
        res.hazard_class = _class_by_k(k)
    return res


def binf_score(n: int) -> int:
    """Балл показателя информационного обеспечения (приложение № 3 к
    Критериям): n/12 < 0,5 (n < 6) → 1; 0,5–0,7 (n = 6–8) → 2;
    0,71–0,9 (n = 9–10) → 3; > 0,9 (n ≥ 11) → 4."""
    n = int(n)
    if n < 6:
        return 1
    if n <= 8:
        return 2
    if n <= 10:
        return 3
    return 4


def wi_from_indicators(scores: list) -> dict:
    """Wi по первичным показателям опасности компонента (пп. 7–10 Критериев,
    приложения № 2–3): scores — баллы Bj (1..4) по оценённым показателям.
      Xi = (ΣBj + Binf) / (n + 1);   Zi = 4·Xi/3 − 1/3;
      lg Wi = 4 − 4/Zi (1 < Zi < 2);  lg Wi = Zi (2 ≤ Zi ≤ 4);
      lg Wi = 2 + 4/(6 − Zi) (4 < Zi < 5).
    Возвращает {n, binf, xi, zi, lg_wi, wi}; пустой список — ValueError."""
    if not isinstance(scores, (list, tuple)) or len(scores) > 19:
        raise ValueError("Укажите до 19 первичных показателей из приложения № 2")
    b = []
    for s in scores:
        value = str(s).strip().replace(",", ".")
        if not re.fullmatch(r"[1-4](?:\.0+)?", value):
            raise ValueError("Балл первичного показателя должен быть целым числом 1–4")
        b.append(int(value[0]))
    if not b:
        raise ValueError("нет баллов первичных показателей (Bj = 1..4)")
    n = len(b)
    binf = binf_score(n)
    xi = (sum(b) + binf) / (n + 1)
    zi = 4 * xi / 3 - 1 / 3
    if zi <= 1:
        lg = 0.0
    elif zi < 2:
        lg = 4 - 4 / zi
    elif zi <= 4:
        lg = zi
    elif zi < 5:
        lg = 2 + 4 / (6 - zi)
    else:
        lg = 6.0
    return {"n": n, "binf": binf, "xi": round(xi, 4), "zi": round(zi, 4),
            "lg_wi": round(lg, 4), "wi": math.pow(10, lg)}


def wi_from_logk(log_k: float) -> float:
    """Wi из унифицированного показателя lg(Wi) (приложения к Критериям):
    Wi = 10^(lg Wi). Хелпер, если известен lg Wi компонента."""
    if isinstance(log_k, bool) or not math.isfinite(log_k) or not 0 <= log_k <= 6:
        raise ValueError("Показатель lg Wi должен быть в диапазоне от 0 до 6")
    return math.pow(10, log_k)




def wi_by_alias(name: str) -> tuple[float | None, str]:
    """Wi по алиасам WI_ALIASES (имя протокола → строка справочника): (Wi,
    источник с пометкой алиаса) либо (None, '')."""
    from ecodoc.core import waste_refdata as R

    key = R._key(name)
    if not key:
        return None, ""
    for alias, canon, note in WI_ALIASES:
        if alias == key or re.search(r"(^|\W)" + re.escape(alias) + r"(\W|$)", key):
            wi, src, hit = R.wi_for(canon)
            if wi is not None:
                return wi, f"{src} [по справочнику: {hit or canon} — алиас «{alias}»{note}]"
    return None, ""


def biotest_for(ctx, w) -> dict | None:
    """Протокол биотестирования отхода для расчёта класса (СР-СОСТ D20):
    та же запись, что печатает справка о V классе
    (waste_passport.biotest_record_for) — {number, date, lab, lab_attestation,
    test_organisms, result, medium, sample_act, conclusion, foreign, doubt,
    no_unsure, result_doubt, ref, …} либо None (foreign — протокол другого
    лица, doubt — заказчик не подтверждён, no_unsure — номер прочитан
    нечётко, result_doubt — выводы листов расходятся: ни одно из них
    подтверждением V класса не печатается — biotest_unconfirmed_reason)."""
    from ecodoc.development import waste_passport as wp
    return wp.biotest_record_for(ctx, w)


def _number(value, label: str, *, percent=False) -> float:
    """Не превращать «<0,1», интервал или строку с ошибкой в точное число."""
    raw = str(value).strip().replace(",", ".")
    if percent:
        raw = raw.removesuffix("%").strip()
    if not re.fullmatch(r"[+-]?(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:\.\d+)?|"
                        r"\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?", raw):
        raise ValueError(f"{label} — нужно одно числовое значение")
    result = float("".join(raw.split()))
    if not math.isfinite(result) or (not result and any(n in raw.lower().split("e")[0] for n in "123456789")):
        raise ValueError(f"{label} — значение вне диапазона")
    return result


def _concentration(c: dict, name: str) -> tuple[float, float]:
    from ecodoc.core import waste_refdata as R

    u = "".join(str(c.get("unit") or "%").lower().split())
    kind = R._unit_kind(u)
    if kind not in {"%", "г/кг", "мг/кг", "доли"} or (
            kind != "доли" and u not in {"%", "г/кг", "g/kg", "мг/кг", "mg/kg", "ppm"}):
        raise ValueError(f"{name} — проверьте единицу содержания компонента")
    if kind != "%" and c.get("percent") not in (None, ""):
        raise ValueError(f"{name} — у поля percent указана другая единица измерения")
    value = _number(c.get("percent", c.get("value")), name, percent=kind == "%")
    ci = Decimal(str(value)) * {"%": 10_000, "г/кг": 1000, "мг/кг": 1, "доли": 1_000_000}[kind]
    if not 0 <= ci <= 1_000_000:
        raise ValueError(f"{name} — содержание компонента вне 0–100 %, проверьте единицы")
    return float(ci / 10_000), float(ci)


def components_from_percent(comps: list[dict],
                            wi_overrides: dict | None = None
                            ) -> tuple[list[Component], list[str]]:
    """Нормализованный состав ({name, percent}) → компоненты расчёта:
    Ci = % × 10 000 мг/кг, Wi — из справочника waste_refdata (или из
    wi_overrides {имя: Wi} / поля wi компонента). Возвращает (компоненты,
    имена без Wi): компонент без Wi в K не входит, но остаётся в таблице
    с пометкой."""
    from ecodoc.core import waste_refdata as R

    over = {R._key(k): _number(v, f"Wi ({k})") for k, v in (wi_overrides or {}).items()
            if v not in (None, "", 0)}
    out: list[Component] = []
    missing: list[str] = []
    for c in comps or []:
        if not isinstance(c, dict) or not str(c.get("name") or "").strip():
            raise ValueError("Компонент без наименования. Проверьте состав отхода")
        name = str(c["name"]).strip()
        pct, ci = _concentration(c, name)
        wi = None
        src = ""
        manual = (_number(c["wi"], f"Wi ({name})")
                  if c.get("wi") not in (None, "") else None)
        key = R._key(name)
        if manual:
            wi, src = manual, "задано вручную"
        elif key in over:
            wi, src = over[key], "задано вручную"
        elif key.startswith("проч") and "прочее" in over:


            wi, src = over["прочее"], "задано вручную (для «Прочее»)"
        elif c.get("scores") or c.get("indicators"):

            calc = wi_from_indicators(c.get("scores") or c.get("indicators"))
            wi = calc["wi"]
            src = (f"расчёт по первичным показателям (n = {calc['n']}, "
                   f"Binf = {calc['binf']}, Xi = {calc['xi']}, "
                   f"Zi = {calc['zi']}, lg Wi = {calc['lg_wi']})")
        if wi is None:
            wi, src, canon = R.wi_for(name)
            if wi is not None and canon and canon.lower() != name.lower():
                src = f"{src} [по справочнику: {canon}]"
        if wi is None:
            wi, src = wi_by_alias(name)
        if wi is None:
            missing.append(name)
            wi, src = 0.0, "Wi не определён — взять из БДО"
        out.append(Component(name=name, ci=ci, wi=wi, percent=pct, wi_source=src,
                             review=str(c.get("source_review") or "")))
    return out, missing


def _special_waste(name: str) -> str:
    """Явное указание на угольные отходы п. 16. Не все шлаки угольные."""
    text = (name or "").lower().replace("ё", "е")
    if (re.search(r"\bуг(?:л(?:я|ей|е|и|ь|я[хм]|ьн\w*)|оль)\b", text)
            and (re.search(r"\b(?:добыч|обогащ)\w*", text) or
                 (re.search(r"\b(?:зол[аыоу]|шла[кг])\w*", text)
                  and re.search(r"\bсжиган\w*", text)))):
        return ("Угольные отходы по п. 16 Критериев. Для установления класса "
                "требуется Критерий 2 по результатам биотестирования")
    return ""


def for_waste(ctx, selector) -> dict:
    """Состав отхода из базы для расчёта одной кнопкой: selector — код ФККО
    (в любом написании) или индекс в extra.waste_passports. Берётся то же,
    что печатает паспорт (waste_passport._details: ручной ввод → протокол
    состава → справочник паспортов/ООС), состав приведён к 100 %.
    Возвращает {name, fkko, hazard_class, components, source, protocol, …}
    либо {'error': …}; name и fkko — как печатает паспорт: при конфликте
    кодов и выборе пользователя «protocol» — код и наименование протокола
    (code_conflict, code_choice, project_fkko — в ответе)."""
    from ecodoc.core.models import WasteFlow
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.development import waste_passport as wp

    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    passports = [p for p in extra.get("waste_passports") or [] if isinstance(p, dict)]
    import re as _re

    code, rec = "", {}
    sel = str(selector).strip() if selector is not None else ""
    if isinstance(selector, int) or (sel.isdigit() and len(sel) < 11):
        idx = int(selector)
        if not 0 <= idx < len(passports):
            return {"error": f"нет паспорта с индексом {idx}"}
        rec = passports[idx]
        code = norm_fkko(rec.get("fkko"))
    elif _re.search(r"[а-яёa-z]", sel, _re.I):

        low = sel.lower()
        rec = next((p for p in passports
                    if str(p.get("name") or "").strip().lower() == low), {})
        if not rec:
            rec = next((p for p in passports if low[:40] in
                        str(p.get("name") or "").strip().lower()), {})
        if not rec:
            return {"error": f"паспорт «{sel[:60]}» не найден в справочнике "
                             f"паспортов"}
        code = norm_fkko(rec.get("fkko"))
    else:
        code = norm_fkko(sel)
        if not code:
            return {"error": "не указан код ФККО отхода"}
        rec = next((p for p in passports if norm_fkko(p.get("fkko")) == code), {})


    from ecodoc.core.waste_exclude import is_excluded
    if is_excluded(ctx, code):
        return {"error": f"Отход {code} исключён пользователем. Для расчёта сначала верните его в перечень."}
    w = next((x for x in ctx.wastes if code and norm_fkko(x.fkko_code) == code),
             None)
    if w is None:
        if not rec:
            return {"error": f"отход {selector} не найден ни в перечне отходов, "
                             f"ни в справочнике паспортов"}
        try:
            hz = int(rec.get("hazard_class") or 0)
        except (TypeError, ValueError):
            hz = 0
        w = WasteFlow(fkko_code=code, name=str(rec.get("name") or ""),
                      hazard_class=hz)
    d = wp._details(ctx, w)
    comps = d.get("components") or []
    if not comps:
        return {"error": f"у отхода {w.fkko_code} {w.name} нет состава — нужен "
                         f"протокол состава или ООС/ПНООЛР",
                "gaps": d.get("_gaps") or []}
    proto = d.get("protocol") if isinstance(d.get("protocol"), dict) else {}

    if not proto and d.get("_foreign_protocol"):
        proto = d.get("_rejected_protocol") or {}
    src = {"manual": "ручной ввод состава", "protocol": "протокол состава отхода",
           "passport": "паспорт отхода (загруженный)",
           "oos": "проектная документация (ООС/ПНООЛР)"}.get(
        str(d.get("_comp_kind") or ""), "справочник паспортов")






    if (decision := d.get("_row_review")) and decision.get("confirmed"):
        from .component_evidence import describe
        src = "источники по компонентам. " + ". ".join(
            row["name"] + " — " + describe(row, decision) for row in decision["rows"])
        proto = {**proto, "method_doc": ""}
    elif decision:
        src += ", общая МИ протокола не подтверждает методику каждой строки, требуется сверка"
    source_review = str(d.get("_source_review") or "")
    source_review_src = ""
    if source_review:
        lab = wp.lab_result_for(ctx, w, kinds=wp._COMP_KINDS) or {}
        source_review_src = str(lab.get("source_review_src") or lab.get("_src") or "")


        proto = {**proto, "method_doc": "", "source_review": source_review,
                 "source_review_src": source_review_src}
        src = "состав по нескольким источникам, требуется сверка сноски"
    conflict = str(d.get("_code_conflict") or "")
    choice = str(d.get("code_choice") or "").strip().lower() if conflict else ""
    if choice not in CODE_CHOICES:
        choice = ""
    try:
        hz = int(w.hazard_class or 0)
    except (TypeError, ValueError):
        hz = 0
    pw = wp._printed_waste(w, hz, d)
    review = [source_review, _special_waste(pw.name)]
    note = str(d.get("_comp_note") or "")
    if (d.get("_bad_rows") or d.get("_comp_incomplete") or d.get("_sum_mismatch")
            or "приведена к 100 %" in note or "без содержания пропущены" in note):
        review.append(note or "Проверьте пропущенные строки состава")
    if any(review):
        comps = [dict(c, source_review=" ".join(filter(None, review))) for c in comps]
    return {"name": pw.name, "fkko": pw.fkko_code, "hazard_class": w.hazard_class,
            "components": comps, "source": src, "protocol": proto,
            "note": d.get("_comp_note") or "",
            "source_review": source_review,
            "source_review_src": source_review_src,




            "comp_kind": str(d.get("_comp_kind") or ""),
            "foreign_protocol": str(d.get("_foreign_protocol") or ""),
            "code_conflict": conflict,


            "code_choice": choice,
            "project_fkko": w.fkko_code,
            "unknown_names": list(d.get("_unknown_names") or []),
            "draft_reason": wp.draft_reason(d),
            "gaps": list(d.get("_gaps") or [])}




CODE_CHOICES = ("protocol", "oos", "project")


def calculation_policy(info: dict) -> tuple[bool, str]:
    """В-006 п. 21 (умолчание «да»): расчёт класса — только по кнопке (явный
    запрос) или для спорных кодов; эколог для кодов ФККО расчёта не делает,
    класс — по 11-му знаку кода. Спорный код: не 11 знаков / нет в каталоге
    ФККО (fkko.check); класс отхода в перечне не задан или не равен 11-му
    знаку; код протокола состава расходится с кодом проекта (конфликт кодов,
    В-006 п. 3) и выбор кода не сделан. Выбор сделан (info['code_choice'] =
    protocol | oos | project — waste_details[код].code_choice): конфликт
    решён пользователем, код больше не спорный — проверяется выбранный код
    (info['fkko'] у for_waste — уже он), фразы «выбор кода не сделан» нет
    (Х-13: после выбора расчёт так и назывался спорным). Возвращает (нужен
    ли расчёт без явного запроса, почему) — info как у for_waste (fkko,
    hazard_class, code_conflict, code_choice, project_fkko)."""
    from ecodoc.core import fkko as _fkko

    code = _fkko.norm(info.get("fkko"))
    chk = _fkko.check(code)
    if not chk.ok:
        return True, f"код {_fkko.fmt(code) or '—'}: {chk.problem}"
    try:
        declared = int(info.get("hazard_class") or 0)
    except (TypeError, ValueError):
        declared = 0
    by_code = int(code[-1]) if len(code) == 11 and code[-1] in "12345" else 0
    if not declared:
        return True, f"класс опасности отхода {_fkko.fmt(code)} в перечне не задан"
    if by_code and declared != by_code:
        return True, (f"класс {_fkko.roman(declared)} в перечне ≠ {_fkko.roman(by_code)} "
                      f"по 11-му знаку кода {_fkko.fmt(code)}")
    conflict = _fkko.norm(info.get("code_conflict"))
    choice = str(info.get("code_choice") or "").strip().lower()
    chosen = ""
    if conflict and choice not in CODE_CHOICES:
        return True, (f"код проекта {_fkko.fmt(code)} ≠ код протокола состава "
                      f"{_fkko.fmt(conflict)} — выбор кода не сделан")
    if conflict:
        project = _fkko.norm(info.get("project_fkko"))
        if choice == "protocol":
            chosen = " (выбран пользователем — код протокола состава" + (
                f"; код проекта {_fkko.fmt(project)}" if project and project != code else "") + ")"
        else:
            chosen = (f" (выбран пользователем — код проекта; код протокола состава "
                      f"{_fkko.fmt(conflict)})")
    where = "есть в каталоге ФККО" if chk.verified else \
        "верной структуры (каталог ФККО не загружен — по каталогу не сверялся)"
    return False, (f"код {_fkko.fmt(code)}{chosen} {where}, класс {_fkko.roman(declared)} — по "
                   f"11-му знаку кода: по умолчанию расчёт не делается, только по "
                   f"запросу")


def stamp_draft(path, reason: str) -> bool:
    """Видимая отметка «ЧЕРНОВИК — …» первой строкой готового .docx расчёта
    (та же, что у черновика паспорта: waste_passport.insert_draft_mark) —
    префикс ЧЕРНОВИК_ в имени файла не единственный признак (ревизия
    28.10, К1/М2)."""
    try:
        from docx import Document

        from ecodoc.development.waste_passport import insert_draft_mark
        doc = Document(str(path))
        if doc.paragraphs and doc.paragraphs[0].text == "ЧЕРНОВИК — требуется проверка исходных данных":
            p = doc.paragraphs[0]._p
            p.getparent().remove(p)
        insert_draft_mark(doc, reason)
        doc.save(str(path))
        return True
    except Exception:
        return False




def _round_keep(v: float, digits: int) -> float:
    """round(v, digits), но малое ненулевое число, которое округлилось бы в
    0, — до digits значащих цифр (0,0000009 остаётся 0,0000009)."""
    r = round(v, digits)
    if r == 0 and v:
        return float(f"{v:.{digits}g}")
    return r


def _sig_text(v: float, sig: int) -> str:
    """sig значащих цифр с запятой и без экспоненты (f"{v:.3g}" давал
    «9e-07», «1e+05» — ПЛ-226)."""
    from ecodoc.core import num
    return num.sig(v, sig)


def _value_text(v: float) -> str:
    """Сохранить десятичную часть и не округлять показатель до соседней границы."""
    number = Decimal(str(v))
    s = format(number, ",f").replace(",", " ")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def _fmt(v: float) -> str:
    """Число таблицы расчёта: ≥ 1000 — целое с пробелами; ≥ 1 — 4 значащие
    цифры; меньше — 3 значащие; запятая, без экспоненты (ПЛ-226)."""
    if v == 0:
        return "0"
    if abs(v) >= 1000:
        return f"{v:,.0f}".replace(",", " ")
    if abs(v) >= 1:
        return _sig_text(v, 4)
    return _sig_text(v, 3)


def _k_text(v: float) -> str:
    """Показатель K в тексте: 4 значащие цифры, ≥ 1000 — целое с пробелами;
    без экспоненты (f"{K:.4g}" у I–II класса, K ≥ 10⁴, давал «K = 1e+05»)."""
    if abs(v) >= 1000:
        return _value_text(v)

    rounded = float(f"{v:.6g}")
    if any(rounded == edge and v != edge for edge in (10, 100, 1000)):
        return _value_text(v)
    return _value_text(rounded)


def _pct_text(v: float) -> str:
    """Содержание, %: 2 знака; малое ненулевое, которое округлилось бы в
    «0,00», — 3 значащие цифры («0,0000009»), без экспоненты."""
    return _value_text(v) if round(v, 2) != v else f"{v:.2f}".replace(".", ",")


def generate(components: list[Component], out_path,
             waste_name: str = "", fkko: str = "", org_name: str = "",
             basis: str = "", org_inn: str = "", protocol: dict | None = None,
             missing_wi: list[str] | None = None,
             declared_class=None, biotest: dict | None = None,
             draft: bool | None = None) -> Path:
    """Оформить расчёт документом (.docx) — прикладывается к паспорту отхода
    и к материалам отнесения отхода к классу опасности.

    Структура: титул (организация, отход, ФККО) → метод и формулы →
    исходные данные (таблица: компонент, C %, Ci мг/кг, Wi и его источник,
    Ki) → K = ΣKi → шкала классов → вывод (для V класса — о биотестировании:
    при biotest {number, date, lab, lab_attestation, result, test_organisms}
    печатаются реквизиты протокола, иначе «подлежит подтверждению», СР-СОСТ
    D20; протокол другого лица (foreign) — только «Примечание: подлежит
    подтверждению», без номера, даты, лаборатории и заказчика чужого
    протокола (В-006 п. 22: чужую серию не печатать — предупреждение
    foreign_biotest_warning только в ответе и пробелах); с неподтверждённым
    заказчиком (doubt, ЗА-20), с номером, прочитанным нечётко (no_unsure,
    М5-27), или с расхождением выводов листов (result_doubt, PROT-4) —
    «подлежит подтверждению», а строка «⚠ …» с причиной — только в
    черновике: служебная пометка в чистовик не идёт)
    → протокол-основание состава → подпись. basis — откуда взят состав.
    Компоненты без Wi — одной сводной строкой (СР-СОСТ D11). draft —
    документ черновик (None — по имени файла: префикс ЧЕРНОВИК_, так
    его называет вызывающий код)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Cm, Pt

    from ecodoc.core import docx_base
    from ecodoc.core import fkko as _fkko

    r = calculate(components)

    doc = docx_base.new_document(margins=(2.5, 1.5, 2, 2), space_after=0)

    review = (protocol or {}).get("source_review") or _special_waste(waste_name)
    if review and review not in r.unfinished:
        r.unfinished = f"{r.unfinished or UNFINISHED}. {review}"
        r.hazard_class = None
    if r.unfinished or draft:
        doc.add_paragraph("ЧЕРНОВИК — требуется проверка исходных данных")
    elif r.provisional:
        doc.add_paragraph("ПРЕДВАРИТЕЛЬНАЯ ОЦЕНКА — проверьте основания Wi")

    for text, bold in ((org_name, True), (f"ИНН {org_inn}" if org_inn else "", False)):
        if text:
            head = doc.add_paragraph()
            head.alignment = AL.CENTER
            head.add_run(text).bold = bold
    doc.add_paragraph()
    title = doc.add_paragraph()
    title.alignment = AL.CENTER
    run = title.add_run("РАСЧЁТ КЛАССА ОПАСНОСТИ ОТХОДА")
    run.bold = True
    run.font.size = Pt(14)
    sub = doc.add_paragraph()
    sub.alignment = AL.CENTER
    sub.add_run("по степени негативного воздействия на окружающую среду "
                f"(Критерии, утв. {NPA})")
    doc.add_paragraph()
    code_fmt = _fkko.fmt(fkko) if fkko else ""
    t0 = doc.add_table(rows=2, cols=2)
    t0.style = "Table Grid"
    for i, (k, v) in enumerate((("Наименование вида отхода", waste_name or "—"),
                                ("Код по ФККО", code_fmt or "—"))):
        t0.cell(i, 0).text, t0.cell(i, 1).text = k, v
    doc.add_paragraph()


    p = doc.add_paragraph()
    p.add_run("1. Метод расчёта. ").bold = True
    p.add_run("Класс опасности определяется расчётным методом по показателю "
              "степени опасности отхода K, равному сумме показателей степени "
              "опасности компонентов (п. 4–5 Критериев): K = Σ Ki, Ki = Ci / Wi, "
              "где Ci — концентрация i-го компонента в отходе (мг/кг), Wi — "
              "коэффициент степени опасности i-го компонента для окружающей "
              "среды (мг/кг). Содержание компонентов в % переведено в мг/кг "
              "(1 % = 10 000 мг/кг).")
    p = doc.add_paragraph()
    p.add_run("2. Исходные данные. ").bold = True
    p.add_run(basis or ("Состав указан по приведённому ниже протоколу."
                        if protocol and any(protocol.values()) else
                        "Источник сведений о составе не указан. Сверьте данные с первичным документом."))
    if protocol and any(protocol.values()):
        line = " ".join(x for x in (
            "Протокол определения состава:",
            f"№ {protocol.get('number')}" if protocol.get("number") else "",
            f"от {protocol.get('date')}" if protocol.get("date") else "",
            f"— {protocol.get('lab')}" if protocol.get("lab") else "",
            f"(аттестат {protocol.get('lab_attestation')})"
            if protocol.get("lab_attestation") else "",
            f", МИ {protocol.get('method_doc')}" if protocol.get("method_doc") and not review else "",
        ) if x)
        doc.add_paragraph(line)
    doc.add_paragraph()


    heads = ["№", "Компонент отхода", "Содержание C, %", "Ci, мг/кг",
             "Wi, мг/кг", "Источник Wi", "Ki = Ci/Wi"]
    table = doc.add_table(rows=1, cols=len(heads))
    table.style = "Table Grid"
    for i, text in enumerate(heads):
        cell = table.rows[0].cells[i]
        cell.text = text
        cell.paragraphs[0].alignment = AL.CENTER
    for i, c in enumerate(r.components, start=1):
        cells = table.add_row().cells
        cells[0].text = str(i)
        cells[1].text = c["name"]
        cells[2].text = _pct_text(c["percent"])
        cells[3].text = _value_text(c["ci"])
        cells[4].text = _value_text(c["wi"]) if c["wi"] > 0 else "—"
        cells[5].text = c.get("wi_source") or "—"
        cells[6].text = _k_text(c["ki_exact"]) if c["ki_exact"] is not None else "—"
        for j in (0, 2, 3, 4, 6):
            cells[j].paragraphs[0].alignment = AL.CENTER
    cells = table.add_row().cells
    cells[1].text = "Итого"
    total_pct = float(sum(Decimal(str(c["percent"])) for c in r.components))
    cells[2].text = _pct_text(total_pct)
    cells[3].text = _value_text(sum(Decimal(str(c["ci"])) for c in r.components))
    label = "Частичная сумма Ki" if any(c["ki_exact"] is None for c in r.components) else "Сумма Ki"
    cells[6].text = (label if r.unfinished else "K") + " = " + _k_text(r.k_total)
    for j in (2, 3, 6):
        cells[j].paragraphs[0].alignment = AL.CENTER
    for row in table.rows:
        for cell in row.cells:
            for par in cell.paragraphs:
                for rn in par.runs:
                    rn.font.size = Pt(10)
    doc.add_paragraph()


    p = doc.add_paragraph()
    p.add_run("3. Показатель степени опасности отхода. ").bold = True
    p.add_run((label + " = " if r.unfinished else "K = Σ(Ci / Wi) = ")
              + _k_text(r.k_total))
    p = doc.add_paragraph()
    p.add_run("4. Отнесение к классу опасности ").bold = True
    p.add_run(f"(приложение № 1 к Критериям): {SCALE}.")
    concl = doc.add_paragraph()
    if r.hazard_class is None:


        why = r.unfinished.split(": ", 1)[-1].rstrip(".")
        why = re.sub(r"(сумма содержаний \d+)\.(\d+)", r"\1,\2", why)
        concl.add_run(f"РАСЧЁТ НЕ ЗАВЕРШЁН: {why}. "
                      f"{label} = {_k_text(r.k_total)}. "
                      "Класс опасности не определён. После проверки исходных "
                      "данных повторите расчёт.").bold = True
    else:
        concl.add_run(f"ВЫВОД: по Критерию 1 показатель K = {_k_text(r.k_total)}"
                      + f" — отход относится к {_fkko.roman(r.hazard_class)} "
                        f"({r.hazard_class}) классу опасности по степени негативного "
                        f"воздействия на окружающую среду.").bold = True
    if declared_class not in (None, "", 0) and r.hazard_class is not None:
        try:
            dc = int(declared_class)
        except (TypeError, ValueError):
            dc = 0
        if dc and dc != r.hazard_class:
            doc.add_paragraph(
                f"⚠ Класс опасности по ФККО/паспорту — {_fkko.roman(dc)}: "
                f"расчёт даёт {_fkko.roman(r.hazard_class)}. Проверьте состав "
                f"(Ci) и значения Wi; при расхождении с ФККО действует класс "
                f"по ФККО.")
    try:
        declared = int(declared_class or 0)
    except (TypeError, ValueError):
        declared = 0








    own_bio = (bool(biotest) and not biotest.get("foreign") and not biotest.get("doubt")
               and not biotest_unconfirmed_reason(biotest))
    if own_bio and (r.hazard_class == 5 or declared == 5):
        doc.add_paragraph("Примечание: " + biotest_line(biotest))
        if r.hazard_class and r.hazard_class != 5:
            doc.add_paragraph("При расхождении расчёта и биотестирования применяют результат "
                              "по Критерию 2 (п. 17 Критериев).")
    elif r.hazard_class == 5 or (declared == 5 and biotest):
        doc.add_paragraph("Примечание: " + BIOTEST_PENDING)
        is_draft = (Path(out_path).name.startswith(DRAFT_PREFIX) if draft is None
                    else bool(draft))
        if biotest and not biotest.get("foreign") and is_draft:





            doc.add_paragraph("⚠ " + foreign_biotest_warning(biotest, org_name))
    doc.add_paragraph("Для зол и шлаков от сжигания углей, отходов добычи и обогащения угля "
                      "и при сухом остатке вытяжки более 6 г/дм³ нужен Критерий 2 (п. 16). "
                      "Для такой вытяжки подтвердите солеустойчивость тест-объектов "
                      "из разных систематических групп.")
    missing = [m for m in (missing_wi or []) if m]
    if not missing:
        missing = [c["name"] for c in r.components if c["wi"] <= 0]
    if missing:

        doc.add_paragraph(f"⚠ {MISSING_WI_LABEL}{', '.join(missing)} — компоненты "
                          f"в K не учтены; значение Wi взять из БДО "
                          f"Росприроднадзора или рассчитать по первичным "
                          f"показателям (приложения № 2–3 к Критериям).")
    if r.review_note:
        doc.add_paragraph(r.review_note)
    for w in r.warnings:
        if w.startswith(MISSING_WI_LABEL) or w.startswith(UNFINISHED):
            continue
        doc.add_paragraph(f"⚠ {w}")

    doc.add_paragraph()
    doc.add_paragraph("Расчёт выполнил: ____________________ "
                      "/______________________/    «____» ____________ 20____ г.")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out


BIOTEST_PENDING = ("отнесение отхода к V классу опасности подлежит подтверждению "
                   "биотестированием водной вытяжки из отхода (раздел III Критериев "
                   "— кратность разведения, при которой вредное воздействие на "
                   "гидробионты отсутствует; для V класса используется сама водная "
                   "вытяжка без разведения, приложение № 5).")


def _bio_proto(bio: dict) -> str:
    """ЭКО.DOC."""
    if bio.get("ref"):
        return str(bio["ref"])
    return " ".join(x for x in (f"№ {bio.get('number')}" if bio.get("number") else "",
                                f"от {bio.get('date')}" if bio.get("date") else "") if x)


def biotest_unconfirmed_reason(bio: dict | None) -> str:
    """Почему свой протокол биотестирования не подтверждает V класс в расчёте
    (то же, что делает справку о V классе ЧЕРНОВИК_ — waste_passport.
    v_class_draft_reason): номер прочитан нечётко (bio['no_unsure'], П4-7 →
    М5-27) и/или выводы листов протокола расходятся (bio['result_doubt'],
    П4-R5 → PROT-4) — тот же текст причины. Пусто — сомнений нет (протокол
    другого лица и неподтверждённый заказчик — свои признаки foreign / doubt)."""
    bio = bio or {}
    why: list[str] = []
    if bio.get("no_unsure"):
        why.append(str(bio["no_unsure"]))
    if bio.get("result_doubt"):
        why.append(f"выводы листов протокола биотестирования расходятся ({bio['result_doubt']})")
    if not why and bio:
        from .biotest import evidence_gap
        if not str(bio.get("number") or "").strip():
            why.append("номер протокола биотестирования не распознан")
        gap = evidence_gap(bio)
        if gap:
            why.append(gap)
    return "; ".join(why)


def foreign_biotest_warning(bio: dict, org_name: str = "") -> str:
    """ЭКО.DOC."""
    proto = _bio_proto(bio)
    unconfirmed = biotest_unconfirmed_reason(bio)
    if not bio.get("foreign") and not bio.get("doubt") and unconfirmed:
        head = "протокол биотестирования: "
        why = "; ".join(x[len(head):] if x.startswith(head) else x
                        for x in unconfirmed.split("; "))
        if bio.get("no_unsure"):



            proto = f"от {bio['date']}" if bio.get("date") else ""
            return (f"протокол биотестирования{(' ' + proto) if proto else ''}: {why} — "
                    f"подтверждением V класса не является, пока протокол не сверен")
        return (f"протокол биотестирования {proto or '(номер не распознан)'}: {why} — "
                f"подтверждением V класса не является, пока протокол не сверен")
    if not bio.get("foreign") and bio.get("doubt"):
        return (f"протокол биотестирования {proto or '(номер не распознан)'}: заказчик "
                f"протокола не подтверждён — подтверждением V класса не является, пока не "
                f"подтверждено, что заказчик — {org_name or 'наша организация'}")
    return (f"протокол биотестирования {proto or '(номер не распознан)'} выписан на "
            f"другое лицо — {bio.get('foreign') or 'заказчик не наша организация'}; "
            f"подтверждением V класса не является — нужен протокол для "
            f"{org_name or 'организации'}")


def biotest_line(bio: dict) -> str:
    """«отнесение отхода к V классу опасности подтверждено биотестированием
    водной вытяжки: протокол № … от …, ИЦ ООО «Лаборатория» (аттестат …),
    тест-объекты Daphnia magna, Chlorella vulgaris — не оказывает острого
    токсического действия» (СР-СОСТ D20). Результат — из записи протокола;
    без результата — «результат не распознан». Номер с сомнением (no_unsure)
    — bio['ref'] с пометкой (М5-27; такой протокол generate подтверждением не
    печатает — biotest_unconfirmed_reason)."""
    from .biotest import organisms
    orgs = organisms(bio)
    proto = _bio_proto(bio)
    if bio.get("foreign") or bio.get("doubt"):
        return BIOTEST_PENDING
    why = biotest_unconfirmed_reason(bio)
    if why:
        return f"протокол {proto or '(номер не распознан)'} — V класс не подтверждён. {why}."
    verdict = "не оказывает острого токсического действия — V класс подтверждён"
    return ("отнесение отхода к V классу опасности подтверждается биотестированием "
            "водной вытяжки из отхода (раздел III Критериев)"
            + f": протокол {proto or '(номер не распознан)'}"
            + (f", {bio['lab']}" if bio.get("lab") else "")
            + (f" (аттестат {bio['lab_attestation']})" if bio.get("lab_attestation") else "")
            + (f", тест-объекты {', '.join(orgs)}" if orgs else "")
            + f" — {verdict}."
            + ("" if bio.get("date") else
               " Дата протокола биотестирования не указана. Сверьте оригинал."))


def report(components: list[Component]) -> str:
    r = calculate(components)
    lines = [f"── Расчёт класса опасности отхода ({NPA}) ──"]
    from ecodoc.core import num
    for c in r.components:

        lines.append(f"  {c['name']}: Ci={num.plain(c['ci'])} мг/кг, Wi={num.plain(c['wi'])} → "
                     f"Ki={num.plain(c['ki_exact']) if c['ki_exact'] is not None else '—'}")
    lines.append(("Частичная сумма Ki = " if r.unfinished else "K = Σ(Ci/Wi) = ") + _k_text(r.k_total))
    lines.append(f"КЛАСС ОПАСНОСТИ: {r.hazard_class}" if r.hazard_class is not None
                 else f"КЛАСС ОПАСНОСТИ: не определён ({r.unfinished})")
    if r.hazard_class == 5:
        lines.append("⚠ V класс требует подтверждения биотестированием.")
    if r.review_note:
        lines.append(r.review_note)
    for w in r.warnings:
        lines.append(f"  ⚠ {w}")
    return "\n".join(lines)
