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
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Component:
    name: str
    ci: float          # концентрация компонента в отходе, мг/кг
    wi: float          # коэффициент степени опасности Wi, мг/кг
    percent: float | None = None   # содержание, % (если известно)
    wi_source: str = ""            # откуда взят Wi (приказ/БДО/вручную)


@dataclass
class HazardResult:
    k_total: float
    hazard_class: int | None          # None — расчёт не завершён (см. unfinished)
    components: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unfinished: str = ""              # почему класс не определён (пусто — определён)


UNFINISHED = "расчёт не завершён"
MISSING_WI_LABEL = "Не учтены (нет Wi): "
DRAFT_PREFIX = "ЧЕРНОВИК_"

# Алиасы Wi (СР-СОСТ D10): имя компонента из протокола → строка справочника
# waste_refdata.WI_TABLE. «Материалы штукатурные» — тот же затвердевший
# строительный раствор; линолеум — справочно по ПВХ-основе (Wi БДО 316 228),
# в графе «Источник Wi» это видно. «Прочее (неклассифицируемые материалы)»
# алиаса не имеет — Wi задаётся вручную (wi_overrides, ключ «прочее»).
WI_ALIASES = (
    ("материалы штукатурные", "Строительный раствор (затвердевший)", ""),
    ("штукатурный раствор", "Строительный раствор (затвердевший)", ""),
    ("штукатурка", "Строительный раствор (затвердевший)", ""),
    ("линолеум", "Поливинилхлорид", " — справочно, по ПВХ-основе линолеума"),
)


# официальное имя действующих критериев — для документов и сообщений
NPA = "приказ Минприроды России от 31.03.2025 № 158"
SCALE = ("10⁶ ≥ K > 10⁴ — I класс; 10⁴ ≥ K > 10³ — II класс; "
         "10³ ≥ K > 10² — III класс; 10² ≥ K > 10 — IV класс; K ≤ 10 — V класс")


def _class_by_k(k: float) -> int:
    # приложение № 1 к Критериям: верхняя граница включается, нижняя — нет
    if k > 1e4:
        return 1                       # 10^6 >= K > 10^4
    if k > 1e3:
        return 2                       # 10^4 >= K > 10^3
    if k > 1e2:
        return 3                       # 10^3 >= K > 10^2
    if k > 10:
        return 4                       # 10^2 >= K > 10
    return 5                           # K <= 10


def calculate(components: list[Component]) -> HazardResult:
    """K = Σ(Ci/Wi) и класс опасности по действующим Критериям (пр. № 158).

    Класс определяется только по ПОЛНОМУ расчёту: у каждого компонента есть
    Wi и сумма концентраций — 100 % (±5 %). Иначе K посчитан лишь частично,
    hazard_class = None, unfinished — причина (было: при Wi = 0 у всех
    компонентов программа писала «V класс, K = 0»)."""
    res = HazardResult(k_total=0.0, hazard_class=None)
    reasons: list[str] = []
    total_ci = sum(c.ci for c in components)
    if not components:
        reasons.append("нет компонентов")
    if components and any(not math.isfinite(c.ci) or not math.isfinite(c.wi)
                          for c in components):
        raise ValueError("Концентрации и коэффициенты Wi должны быть конечными числами")
    if components and total_ci <= 0:
        reasons.append("не указано положительное содержание компонентов")
    if total_ci and abs(total_ci - 1_000_000) / 1_000_000 > 0.05:
        res.warnings.append(
            f"Сумма концентраций компонентов {total_ci:.0f} мг/кг ≠ 1 000 000 "
            f"(100%) — проверьте состав отхода")
        reasons.append(f"сумма содержаний {total_ci / 10_000:.1f} % вместо 100 %")
    k = 0.0
    missing: list[str] = []
    for c in components:
        if c.ci < 0 or c.ci > 1_000_000:
            reasons.append(f"{c.name} — концентрация вне диапазона 0–1 000 000 мг/кг")
        # Автоматическая подстановка по названию не доказывает уровень
        # содержания в почве или отсутствие примесей в материале.
        if ("содержание в почвах" in c.wi_source or
                ("п. 11 Критериев" in c.wi_source and
                 re.search(r"загрязн|засор[её]н|примес|содерж[аи]|пропитан", c.name, re.I))):
            reasons.append(f"{c.name} — требуется проверить состав и основание для Wi по п. 11")
        if c.wi <= 0:
            missing.append(c.name)
            ki = 0.0
        elif c.ci < 0 or c.ci > 1_000_000:
            ki = 0.0
        else:
            ki = c.ci / c.wi
            k += ki
        pct = c.percent if c.percent is not None else c.ci / 10_000.0
        # Ki и % — без потери значащих цифр малого компонента (ПЛ-226: Ki =
        # 0,009 / 10 000 = 0,0000009 при round(…, 4) становился 0 — в таблице
        # «0», а K его учитывал)
        res.components.append({"name": c.name, "ci": c.ci, "wi": c.wi,
                               "ki": _round_keep(ki, 4), "percent": _round_keep(pct, 4),
                               "wi_source": c.wi_source})
    if missing:
        # одна сводная строка вместо предупреждения на каждый компонент
        # (СР-СОСТ D11: у ТБО было 10 строк «⚠»)
        res.warnings.append(MISSING_WI_LABEL + ", ".join(missing))
        reasons.append("нет Wi у компонентов: " + ", ".join(missing))
    res.k_total = k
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
    b = []
    for s in scores or []:
        try:
            v = int(round(float(str(s).replace(",", "."))))
        except (TypeError, ValueError):
            continue
        if 1 <= v <= 4:
            b.append(v)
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
            "lg_wi": round(lg, 4), "wi": round(math.pow(10, lg), 2)}


def wi_from_logk(log_k: float) -> float:
    """Wi из унифицированного показателя lg(Wi) (приложения к Критериям):
    Wi = 10^(lg Wi). Хелпер, если известен lg Wi компонента."""
    return math.pow(10, log_k)


# ─────────────────────── состав → компоненты с Wi ───────────────────────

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


def components_from_percent(comps: list[dict],
                            wi_overrides: dict | None = None
                            ) -> tuple[list[Component], list[str]]:
    """Нормализованный состав ({name, percent}) → компоненты расчёта:
    Ci = % × 10 000 мг/кг, Wi — из справочника waste_refdata (или из
    wi_overrides {имя: Wi} / поля wi компонента). Возвращает (компоненты,
    имена без Wi): компонент без Wi в K не входит, но остаётся в таблице
    с пометкой."""
    from ecodoc.core import waste_refdata as R

    over = {R._key(k): float(v) for k, v in (wi_overrides or {}).items()
            if v not in (None, "", 0)}
    out: list[Component] = []
    missing: list[str] = []
    for c in comps or []:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip()
        pct = R.parse_value(c.get("percent", c.get("value")))
        if not name or pct is None:
            continue
        wi = None
        src = ""
        manual = R.parse_value(c.get("wi"))
        key = R._key(name)
        if manual:
            wi, src = manual, "задано вручную"
        elif key in over:
            wi, src = over[key], "задано вручную"
        elif key.startswith("проч") and "прочее" in over:
            # «Прочее (неклассифицируемые материалы)» — ручной Wi под общим
            # ключом «прочее» (СР-СОСТ D10)
            wi, src = over["прочее"], "задано вручную (для «Прочее»)"
        elif c.get("scores") or c.get("indicators"):
            # первичные показатели опасности введены — Wi по формуле пп. 7–10
            try:
                calc = wi_from_indicators(c.get("scores") or c.get("indicators"))
                wi = calc["wi"]
                src = (f"расчёт по первичным показателям (n = {calc['n']}, "
                       f"Binf = {calc['binf']}, Xi = {calc['xi']}, "
                       f"Zi = {calc['zi']}, lg Wi = {calc['lg_wi']})")
            except ValueError:
                wi = None
        if wi is None:
            wi, src, canon = R.wi_for(name)
            if wi is not None and canon and canon.lower() != name.lower():
                src = f"{src} [по справочнику: {canon}]"
        if wi is None:
            wi, src = wi_by_alias(name)
        if wi is None:
            missing.append(name)
            wi, src = 0.0, "Wi не определён — взять из БДО"
        out.append(Component(name=name, ci=pct * 10_000.0, wi=wi,
                             percent=pct, wi_source=src))
    return out, missing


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
        # по наименованию (паспорт без кода ФККО или выбор по имени)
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
    src = {"manual": "ручной ввод состава", "protocol": "протокол состава отхода",
           "passport": "паспорт отхода (загруженный)",
           "oos": "проектная документация (ООС/ПНООЛР)"}.get(
        str(d.get("_comp_kind") or ""), "справочник паспортов")
    # конфликт кодов проекта и протокола (В-006 п. 3) и выбор пользователя
    # (waste_details[код].code_choice): при выборе «protocol» расчёт идёт под
    # кодом и наименованием протокола — как паспорт и справка состава того же
    # отхода (waste_passport._printed_waste; Х-13: расчёт оставался под кодом
    # проекта 7 23 102 02 39 4 при паспорте на 7 23 101 01 39 4); выбор «oos» /
    # «project» и без выбора — код проекта
    conflict = str(d.get("_code_conflict") or "")
    choice = str(d.get("code_choice") or "").strip().lower() if conflict else ""
    if choice not in CODE_CHOICES:
        choice = ""
    try:
        hz = int(w.hazard_class or 0)
    except (TypeError, ValueError):
        hz = 0
    pw = wp._printed_waste(w, hz, d)
    return {"name": pw.name, "fkko": pw.fkko_code, "hazard_class": w.hazard_class,
            "components": comps, "source": src, "protocol": proto,
            "note": d.get("_comp_note") or "",
            # надёжность состава — те же признаки, что у паспорта (В-006
            # п. 22; ревизия 28.10, К1): протокол другого лица, конфликт
            # кодов, имена не по словарю; причина черновика и пробелы
            # _details — по ним расчёт выходит только ЧЕРНОВИК_
            "comp_kind": str(d.get("_comp_kind") or ""),
            "foreign_protocol": str(d.get("_foreign_protocol") or ""),
            "code_conflict": conflict,
            # выбор кода при конфликте («protocol» | «oos» | «project» | «») и
            # оба кода — для calculation_policy и имён файлов прежних запусков
            "code_choice": choice,
            "project_fkko": w.fkko_code,
            "unknown_names": list(d.get("_unknown_names") or []),
            "draft_reason": wp.draft_reason(d),
            "gaps": list(d.get("_gaps") or [])}


# выбор пользователя при конфликте кодов проекта и протокола (как в
# waste_composition.CODE_CHOICES, waste_passport.draft_reason)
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
        insert_draft_mark(doc, reason)
        doc.save(str(path))
        return True
    except Exception:
        return False


# ────────────────────────────── документ ──────────────────────────────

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
    if v == 0:
        return "0"
    if abs(v) >= 1000:
        return f"{v:,.0f}".replace(",", " ")
    return _sig_text(v, 4)


def _pct_text(v: float) -> str:
    """Содержание, %: 2 знака; малое ненулевое, которое округлилось бы в
    «0,00», — 3 значащие цифры («0,0000009»), без экспоненты."""
    s = f"{v:.2f}"
    if v and float(s) == 0:
        return _fmt(v)
    return s.replace(".", ",")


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
    # А4 (раньше Letter — Ф1), TNR 12 без интервала после абзаца
    doc = docx_base.new_document(margins=(2.5, 1.5, 2, 2), space_after=0)

    if r.unfinished and not draft:
        doc.add_paragraph("ЧЕРНОВИК — " + r.unfinished)
    # ── титул ──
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

    # ── метод ──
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
            f", МИ {protocol.get('method_doc')}" if protocol.get("method_doc") else "",
        ) if x)
        doc.add_paragraph(line)
    doc.add_paragraph()

    # ── таблица ──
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
        cells[3].text = _fmt(c["ci"])
        cells[4].text = _fmt(c["wi"]) if c["wi"] > 0 else "—"
        cells[5].text = c.get("wi_source") or "—"
        cells[6].text = _fmt(c["ki"]) if c["wi"] > 0 else "—"
        for j in (0, 2, 3, 4, 6):
            cells[j].paragraphs[0].alignment = AL.CENTER
    cells = table.add_row().cells
    cells[1].text = "Итого"
    total_pct = sum(c["percent"] for c in r.components)
    cells[2].text = _pct_text(total_pct)
    cells[3].text = _fmt(sum(c["ci"] for c in r.components))
    cells[6].text = f"K = {_k_text(r.k_total)}"
    for j in (2, 3, 6):
        cells[j].paragraphs[0].alignment = AL.CENTER
    for row in table.rows:
        for cell in row.cells:
            for par in cell.paragraphs:
                for rn in par.runs:
                    rn.font.size = Pt(10)
    doc.add_paragraph()

    # ── результат ──
    p = doc.add_paragraph()
    p.add_run("3. Показатель степени опасности отхода. ").bold = True
    p.add_run(f"K = Σ(Ci / Wi) = {_k_text(r.k_total)}")
    p = doc.add_paragraph()
    p.add_run("4. Отнесение к классу опасности ").bold = True
    p.add_run(f"(приложение № 1 к Критериям): {SCALE}.")
    concl = doc.add_paragraph()
    if r.hazard_class is None:
        # без полного набора Wi и полного состава класс не выводится —
        # ни «V класс, K = 0», ни какой-либо другой
        concl.add_run(f"РАСЧЁТ НЕ ЗАВЕРШЁН: "
                      f"{r.unfinished.split(': ', 1)[-1].replace('.', ',')}. "
                      f"Частичная сумма Ki = {_k_text(r.k_total)}"
                      + " — класс опасности по ней не определяется; дополните "
                        "Wi (БДО Росприроднадзора) и состав до 100 % и "
                        "повторите расчёт.").bold = True
    else:
        concl.add_run(f"ВЫВОД: показатель K = {_k_text(r.k_total)}"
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
    # подтверждение V класса — только протокол своего заказчика: другого лица
    # (foreign) и с неподтверждённым заказчиком (doubt, ЗА-20 — справка о V
    # классе по такому протоколу выходит ЧЕРНОВИК_) не печатаются как
    # подтверждение (ревью W5, волна C: расчёт и справка противоречили); так же
    # протокол, номер которого прочитан нечётко (no_unsure, П4-7 → М5-27), и
    # протокол, выводы листов которого расходятся (result_doubt, П4-R5 →
    # PROT-4): справка о V классе по нему — ЧЕРНОВИК_, расчёт — «подлежит
    # подтверждению» и в черновике ⚠ с причиной (biotest_unconfirmed_reason)
    own_bio = (bool(biotest) and not biotest.get("foreign") and not biotest.get("doubt")
               and not biotest_unconfirmed_reason(biotest))
    if own_bio and (r.hazard_class == 5 or declared == 5):
        doc.add_paragraph("Примечание: " + biotest_line(biotest))
    elif r.hazard_class == 5 or (declared == 5 and biotest):
        doc.add_paragraph("Примечание: " + BIOTEST_PENDING)
        is_draft = (Path(out_path).name.startswith(DRAFT_PREFIX) if draft is None
                    else bool(draft))
        if biotest and not biotest.get("foreign") and is_draft:
            # свой протокол с неподтверждённым заказчиком / с сомнением в
            # номере или выводах — подтверждением не считается; пометка с
            # причиной — только в черновике (ЗА-20; М5-27; PROT-4). Протокол
            # другого лица в теле не упоминается вовсе — ни номера, ни
            # заказчика (В-006 п. 22): предупреждение — в ответе и пробелах
            doc.add_paragraph("⚠ " + foreign_biotest_warning(biotest, org_name))
    missing = [m for m in (missing_wi or []) if m]
    if not missing:
        missing = [c["name"] for c in r.components if c["wi"] <= 0]
    if missing:
        # одна сводная строка на все компоненты без Wi (СР-СОСТ D11)
        doc.add_paragraph(f"⚠ {MISSING_WI_LABEL}{', '.join(missing)} — компоненты "
                          f"в K не учтены; значение Wi взять из БДО "
                          f"Росприроднадзора или рассчитать по первичным "
                          f"показателям (приложения № 2–3 к Критериям).")
    for w in r.warnings:
        if w.startswith(MISSING_WI_LABEL) or w.startswith(UNFINISHED):
            continue                    # уже напечатано: сводная строка / жирный вывод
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
    """«№ 55501.26-2-ТОтх от 11.08.2026» — номер и дата протокола
    биотестирования; номер прочитан нечётко (no_unsure) — bio['ref']
    (waste_passport.protocol_ref: номер как прочитан с пометкой «[номер
    протокола прочитан нечётко — сверьте с протоколом]», М5-27)."""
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
    """«протокол биотестирования № 55502.26-1-ТОтх выписан на другое лицо —
    ООО «Бета» (ИНН …); для подтверждения V класса нужен протокол для
    ООО «Альфа»» (В-006 п. 22; строка — только в ответе и пробелах, в тело
    расчёта не печатается). Протокол, заказчик которого не подтверждён
    (bio['doubt'] — waste_passport.biotest_record_for, ЗА-20: не прочитан
    ни в записи, ни по файлу-источнику; без ИНН лишь похож на нашу
    организацию), — «…: заказчик протокола не подтверждён — подтверждением
    V класса не является, пока не подтверждено, что заказчик — …» (имя в
    именительном падеже — полное наименование не склоняется), без
    «проверьте»; сам текст сомнения — в пробелах справки о V классе
    (v_class_gaps). Свой протокол с сомнением в номере (no_unsure) или с
    расхождением выводов листов (result_doubt) — «протокол биотестирования
    от 27.01.2025: номер протокола прочитан нечётко — сверьте с протоколом
    (OCR: № …) — подтверждением V класса не является, пока протокол не
    сверен» (М5-27, PROT-4; причина — biotest_unconfirmed_reason): номер с
    сомнением и пометка — по одному разу, в причине (М6-31); при одном
    расхождении выводов — «протокол биотестирования № … от …: выводы листов
    … расходятся (…)». В теле расчёта эти строки — только в черновике
    (generate)."""
    proto = _bio_proto(bio)
    unconfirmed = biotest_unconfirmed_reason(bio)
    if not bio.get("foreign") and not bio.get("doubt") and unconfirmed:
        head = "протокол биотестирования: "
        why = "; ".join(x[len(head):] if x.startswith(head) else x
                        for x in unconfirmed.split("; "))
        if bio.get("no_unsure"):
            # номер с сомнением — только в причине («OCR: № …») с одной
            # пометкой; перед причиной — дата без номера (М6-31: номер и
            # пометка печатались дважды)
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
            + f" — {verdict}.")


def report(components: list[Component]) -> str:
    r = calculate(components)
    lines = [f"── Расчёт класса опасности отхода ({NPA}) ──"]
    from ecodoc.core import num
    for c in r.components:
        # числа — обычной записью (ПЛ-226: Ki=9e-07)
        lines.append(f"  {c['name']}: Ci={num.plain(c['ci'])} мг/кг, Wi={num.plain(c['wi'])} → "
                     f"Ki={num.plain(c['ki'])}")
    lines.append(f"K = Σ(Ci/Wi) = {_k_text(r.k_total)}")
    lines.append(f"КЛАСС ОПАСНОСТИ: {r.hazard_class}" if r.hazard_class is not None
                 else f"КЛАСС ОПАСНОСТИ: не определён ({r.unfinished})")
    if r.hazard_class == 5:
        lines.append("⚠ V класс требует подтверждения биотестированием.")
    for w in r.warnings:
        lines.append(f"  ⚠ {w}")
    return "\n".join(lines)
