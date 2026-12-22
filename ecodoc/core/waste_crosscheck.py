"""Сверка отходов по источникам: ООС/ПНООЛР ↔ паспорта ↔ протоколы ↔ акты.

Замечание эколога: «ООС — основополагающий документ по отходам; протоколы
для паспортов должны быть сделаны на основе данных из него; добавить сверку
данных из ООС и других документов и протоколов исследований». Поэтому по
каждому коду ФККО собираем, ЧТО о нём говорит КАЖДЫЙ вид документа, и
показываем расхождения.

Откуда берутся сведения:
  * ctx.wastes / ctx.waste_acts — база (наименование, класс, массы актов);
  * ctx.extra['waste_passports'] — справочник из ИИ-разбора (паспорта,
    протоколы, таблицы характеристики отходов из ООС/ПНООЛР) с `_src`/`_kind`;
  * ctx.extra['lab_results'] — протоколы КХА/биотестирования;
  * ctx.extra['disposal_acts'] — акты с именем файла-источника;
  * кандидаты (intake/candidates.Store) — значения с файлом-источником:
    именно они говорят, что «норматив образования 1,2 т/год» пришёл из
    файла «ООС.pdf», а не из справки оператора.

Класс файла-источника — sources.kind_of (doc_type реестра, иначе по имени).
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ecodoc.core import fkko as _fkko
from ecodoc.core.waste_agg import (act_in_period, act_period, carrier_duplicates, carrier_rule,
                                   norm_fkko, period_label)
from ecodoc.intake import candidates, classify, sources

# группы источников в выдаче
KINDS = ("oos", "pnoolr", "passport", "protocol", "act", "journal",
         "inventory_waste", "other")
_PROJECT = ("oos", "pnoolr")                 # где заложен норматив образования
# откуда состав считается обоснованным (см. правило «з»)
_COMPOSITION_OK = frozenset({"oos", "pnoolr", "protocol", "passport"})
OVERRUN = Decimal("1.10")                    # факт > норматива более чем на 10 %


def bucket(kind: str) -> str:
    """Машинный класс документа → группа источников сверки."""
    k = str(kind or "")
    if k in ("protocol_kha", "biotest"):
        return "protocol"
    return k if k in KINDS else "other"


def _norm_name(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower().replace("ё", "е")


def _int_class(v) -> int:
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError):
        return 0
    return n if 1 <= n <= 5 else 0


def _dec(v) -> Decimal | None:
    if isinstance(v, Decimal):
        return v
    s = str(v if v is not None else "").replace(",", ".").replace(" ", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return Decimal(m.group(0))
    except InvalidOperation:
        return None


def _file_of(src) -> str:
    """«имя файла (лист N)» → имя файла."""
    return str(src or "").split(" (лист")[0].strip()


def _plain(v):
    """Сериализуемое: Decimal → float, set → отсортированный список."""
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (set, frozenset)):
        return sorted(_plain(x) for x in v)
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


class _Row:
    def __init__(self, fkko: str):
        self.fkko = fkko
        self.name = ""
        self.hazard_class = 0
        self.sources: dict[str, dict] = {}
        self.raw_kinds: set[str] = set()     # классы файлов без группировки
        self.has_biotest = False
        self.composition_kinds: set[str] = set()   # откуда пришёл состав
        self.composition_files: set[str] = set()
        # коды ФККО протоколов того же отхода (та же группа — 5 первых знаков —
        # и наименование), не равные коду в ООС/базе — на объекте: 7 23 102 02
        # 39 4 (ООС) ↔ 7 23 101 01 39 4 (протокол)
        self.code_conflicts: dict[str, str] = {}   # код протокола → файл
        # акты-двойники перевозчика отчётного года, не вошедшие в факт:
        # (масса, получатель, период, получатель парного акта полигона)
        self.carrier_twins: list[tuple] = []
        # объём актов отчётного года без массы (только м³) — в факт не вошёл
        self.m3_only = Decimal("0")
        # из них — объём актов без даты и без года (отнесены к отчётному году)
        self.m3_only_np = Decimal("0")

    def src(self, kind: str) -> dict:
        return self.sources.setdefault(kind, {
            "files": set(), "names": set(), "classes": set(),
            "norm_t": None, "fact_t": None, "volume_m3": None, "density": None,
            "stage": ""})

    def note(self, kind: str, *, file: str = "", name: str = "", hazard=None,
             raw_kind: str = ""):
        s = self.src(kind)
        if file:
            s["files"].add(file)
        if _norm_name(name):
            s["names"].add(str(name).strip())
        c = _int_class(hazard)
        if c:
            s["classes"].add(c)
        if raw_kind:
            self.raw_kinds.add(raw_kind)


def _rows_from_ctx(ctx, site_dir, rows: dict[str, _Row], kind_cache: dict):
    def kind_of(file: str) -> str:
        f = _file_of(file)
        if not f:
            return ""
        if f not in kind_cache:
            kind_cache[f] = (sources.kind_of(site_dir, f) if site_dir
                             else classify.classify_name(f).kind)
        return kind_cache[f]

    def row(code: str) -> _Row | None:
        code = norm_fkko(code)
        if not code:
            return None
        return rows.setdefault(code, _Row(code))

    # база: наименование и класс — как в контексте
    for w in ctx.wastes:
        r = row(w.fkko_code)
        if r is None:
            continue
        r.name = r.name or (w.name or "")
        r.hazard_class = r.hazard_class or _int_class(w.hazard_class)

    # акты: наименования, классы, факт за год. Акт-двойник перевозчика (без
    # конечного вида обращения, совпадает по коду, массе и периоду с актом
    # полигона — waste_agg.carrier_duplicates) при правиле базы «skip» в факт
    # не идёт (та же масса дважды давала ложное «факт превышает норматив»);
    # его масса — в carrier_skipped_t источника «act», сам акт — сомнением в
    # замечаниях строки (_Row.carrier_twins).
    # Акты отчётного года — тем же отбором, что движение отходов и факт
    # перечня (waste_agg.act_in_period): акт без даты и без года — акт
    # отчётного года (было: a_year == year — такой акт в факт сверки не
    # входил, и превышение норматива, видное в движении, сверка не называла);
    # его масса — ещё и в no_period_t источника «act» (сомнение в замечании).
    # Акт только в м³ (масса не указана) в факт по массе не входит — его объём
    # в _Row.m3_only (сомнение в замечаниях: масса по плотности ООС)
    year = int(getattr(ctx.period, "year", 0) or 0)
    dups = carrier_duplicates(ctx.waste_acts) if carrier_rule(ctx) != "sum" else {}
    fact: dict[str, Decimal] = {}
    skipped: dict[str, Decimal] = {}
    no_period: dict[str, Decimal] = {}
    for a in ctx.waste_acts:
        r = row(a.fkko_code)
        if r is None:
            continue
        r.note("act", name=a.name, hazard=a.hazard_class, raw_kind="act")
        if not act_in_period(a, year or None):
            continue
        mass = _dec(a.mass) or Decimal("0")
        twin = dups.get(id(a))
        if twin is not None:
            skipped[r.fkko] = skipped.get(r.fkko, Decimal("0")) + mass
            r.carrier_twins.append((mass, (a.receiver or "").strip(), period_label(a),
                                    (twin.receiver or "").strip()))
            continue
        fact[r.fkko] = fact.get(r.fkko, Decimal("0")) + mass
        if year and act_period(a)[0] == 0:
            no_period[r.fkko] = no_period.get(r.fkko, Decimal("0")) + mass
        vol = _dec(a.volume_m3) or Decimal("0")
        if vol > 0 and not mass:
            r.m3_only += vol
            if year and act_period(a)[0] == 0:
                r.m3_only_np += vol
    for code, m in fact.items():
        rows[code].src("act")["fact_t"] = m
    for code, m in skipped.items():
        rows[code].src("act")["carrier_skipped_t"] = m
    for code, m in no_period.items():
        if m:
            rows[code].src("act")["no_period_t"] = m
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    for d in extra.get("disposal_acts") or []:
        if not isinstance(d, dict):
            continue
        r = row(d.get("fkko"))
        if r is None:
            continue
        r.note("act", file=_file_of(d.get("_src")), name=d.get("waste_name"),
               hazard=d.get("hazard_class"), raw_kind="act")

    # справочник паспортов: класс файла-источника решает, чей это голос
    for p in extra.get("waste_passports") or []:
        if not isinstance(p, dict):
            continue
        r = row(p.get("fkko"))
        if r is None:
            continue
        file = _file_of(p.get("_src"))
        raw = p.get("_kind") or kind_of(file) or "passport"
        k = bucket(raw)
        r.note(k, file=file, name=p.get("name"), hazard=p.get("hazard_class"),
               raw_kind=raw)
        if raw == "biotest":
            r.has_biotest = True
        if [c for c in (p.get("components") or []) if isinstance(c, dict)]:
            r.composition_kinds.add(k)
            if file:
                r.composition_files.add(file)

    # протоколы лабораторий: по коду или по наименованию объекта исследования
    for lab in extra.get("lab_results") or []:
        if not isinstance(lab, dict):
            continue
        kind = str(lab.get("kind") or "").lower()
        target = str(lab.get("object") or "")
        tcode = norm_fkko(lab.get("fkko") or "") or norm_fkko(target)
        hits = [rows[tcode]] if tcode in rows else []
        if not hits and _norm_name(target):
            t = _norm_name(target)
            for r in rows.values():
                names = {_norm_name(r.name)} | {
                    _norm_name(n) for s in r.sources.values() for n in s["names"]}
                names.discard("")
                if any(n[:40] in t or t[:40] in n for n in names if len(n) > 8):
                    hits.append(r)
        if len(tcode) == 11 and tcode not in rows:
            # код протокола ≠ коду в ООС/базе при той же группе ФККО (5 первых
            # знаков: 7 23 101 01 39 4 ↔ 7 23 102 02 39 4) и совпадающем
            # наименовании — тот же отход, конфликт кодов
            from ecodoc.parsers.protocol_tables import names_match
            for r in rows.values():
                if r.fkko[:5] != tcode[:5] or r.fkko == tcode:
                    continue
                names = {r.name} | {n for s in r.sources.values() for n in s["names"]}
                if any(names_match(n, target) for n in names if n):
                    r.code_conflicts[tcode] = _file_of(lab.get("_src"))
                    if r not in hits:
                        hits.append(r)
        for r in hits:
            r.note("protocol", file=_file_of(lab.get("_src")), raw_kind="protocol_kha")
            if "биотест" in kind:
                r.has_biotest = True

    # кандидаты: значения с файлом-источником
    if site_dir:
        for c in candidates.Store(site_dir).items:
            if c.state == candidates.REJECTED:
                continue
            coll, sel, attr = candidates.parse_key(c.key)
            if coll not in ("wastes", "waste_acts") or not sel.get("fkko"):
                continue
            # код только из кандидатов (в базе его нет) — сверяем с каталогом:
            # иначе в таблицу лезут «3 11 000 00 00 0» и прочий шум распознавания
            from ecodoc.core import sanitize
            code = norm_fkko(sel["fkko"])
            if code not in rows and not sanitize.check_waste(code).ok:
                continue
            r = row(sel["fkko"])
            if r is None:
                continue
            raw = kind_of(c.file) or "other"
            k = bucket(raw)
            r.note(k, file=_file_of(c.file), raw_kind=raw,
                   name=c.value if attr == "name" else "",
                   hazard=c.value if attr == "hazard_class" else None)
            if raw == "biotest":
                r.has_biotest = True
            if coll == "wastes" and attr == "generated" and k in _PROJECT:
                s = r.src(k)
                val = _dec(c.value)
                if val is not None and (s["norm_t"] is None
                                        or c.state == candidates.ACCEPTED):
                    s["norm_t"] = val

    # нормативы из таблиц ООС/ПНООЛР (extra.oos_wastes: т, м³, т/м³, стадия) —
    # это и есть «основа по отходам» (правило эколога 07.09); строительные
    # главнее эксплуатационных
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    for ow in sorted([x for x in (extra.get("oos_wastes") or []) if isinstance(x, dict)],
                     key=lambda x: 0 if x.get("stage") == "строительство" else 1):
        r = row(ow.get("fkko", ""))
        if r is None:
            continue
        raw = kind_of(_file_of(ow.get("src"))) if site_dir else ""
        k = "pnoolr" if raw == "pnoolr" else "oos"
        r.note(k, file=_file_of(ow.get("src")), raw_kind=raw or "oos",
               name=ow.get("name", ""), hazard=ow.get("hazard_class"))
        s_ = r.src(k)
        if s_["norm_t"] is None and _dec(ow.get("mass_t")) is not None:
            s_["norm_t"] = _dec(ow.get("mass_t"))
            s_["stage"] = ow.get("stage", "")
        if s_["volume_m3"] is None and _dec(ow.get("volume_m3")) is not None:
            s_["volume_m3"] = _dec(ow.get("volume_m3"))
        if s_["density"] is None and _dec(ow.get("density")) is not None:
            s_["density"] = _dec(ow.get("density"))
    # имя/класс для строк, которых нет в ctx.wastes — из любого источника
    for r in rows.values():
        if not r.name:
            for k in ("passport", "oos", "pnoolr", "act", "protocol",
                      "inventory_waste", "journal", "other"):
                names = r.sources.get(k, {}).get("names") or set()
                if names:
                    r.name = sorted(names)[0]
                    break
        if not r.hazard_class:
            for k in ("passport", "oos", "pnoolr", "act"):
                cl = r.sources.get(k, {}).get("classes") or set()
                if cl:
                    r.hazard_class = sorted(cl)[0]
                    break


def _issues(r: _Row, any_project: bool) -> list[str]:
    out: list[str] = []
    proj = {k: r.sources[k] for k in _PROJECT if k in r.sources}
    in_oos = bool(proj)
    act = r.sources.get("act")
    has_acts = bool(act and (act["files"] or act["fact_t"] is not None
                             or act["names"] or act["classes"]))
    ref_names = {_norm_name(n) for k in ("oos", "pnoolr", "passport")
                 for n in r.sources.get(k, {}).get("names", ())}
    act_names = {_norm_name(n) for n in (act or {}).get("names", ())}
    # (а) в ООС есть, актов нет — НЕ замечание: ООС задаёт норматив, а факт
    # берётся только из справок-актов приёмки (правило эколога 08.09.2026)
    # (б) акты есть, в ООС нет (только когда ООС вообще загружен)
    if has_acts and not in_oos and any_project:
        out.append("передаётся по актам, но в ООС/ПНООЛР не предусмотрен")
    # (в) наименование в актах отличается от ООС/паспорта
    if act_names and ref_names and not (act_names & ref_names):
        a = sorted(act_names)[0]
        b = sorted(ref_names)[0]
        out.append(f"наименование в актах («{a}») отличается от ООС/паспорта («{b}»)")
    # (г) класс опасности расходится между источниками
    by_kind = {k: s["classes"] for k, s in r.sources.items() if s["classes"]}
    all_cls = set().union(*by_kind.values()) if by_kind else set()
    if len(all_cls) > 1:
        parts = ", ".join(f"{k}: {'/'.join(_fkko.roman(c) for c in sorted(cl))}"
                          for k, cl in sorted(by_kind.items()))
        out.append(f"класс опасности расходится между источниками ({parts})")
    # (д) факт по актам > норматива ООС более чем на 10 %
    norm = next((s["norm_t"] for k in _PROJECT
                 for s in [r.sources.get(k)] if s and s["norm_t"] is not None), None)
    fact = act["fact_t"] if act else None
    np_t = (act or {}).get("no_period_t")
    over = bool(norm is not None and fact is not None and norm > 0 and fact > norm * OVERRUN)
    if over:
        # акты без даты отнесены к отчётному году (как в движении) — сомнение
        out.append(f"факт по актам {fmt_t(fact)} т превышает норматив "
                   f"ООС/ПНООЛР {fmt_t(norm)} т более чем на 10 %"
                   + (f" (в т. ч. {fmt_t(np_t)} т по актам без даты — отнесены к "
                      "отчётному году)" if np_t else ""))
    # (д1) акты только в м³ (масса не указана): в факт по массе не вошли —
    # сомнение с массой по плотности ООС (м³ × ρ ООС, как остаток матрицы
    # периодов); без плотности ООС — только объём
    if r.m3_only > 0:
        rho = None
        for s in proj.values():
            if s["density"] and s["density"] > 0:
                rho = s["density"]
            elif s["norm_t"] and s["volume_m3"] and s["norm_t"] > 0 and s["volume_m3"] > 0:
                rho = s["norm_t"] / s["volume_m3"]
            if rho:
                break
        # из них акты без даты (отнесены к отчётному году) — названы, как
        # и в замечании о превышении (матрица периодов — no_period_t остатка)
        np_m3 = (f", в т. ч. {fmt_t(r.m3_only_np)} м³ по актам без даты"
                 if r.m3_only_np > 0 else "")
        txt = f"акты без массы ({fmt_t(r.m3_only)} м³{np_m3}) в факт по актам не вошли"
        if rho:
            est = (r.m3_only * rho).quantize(Decimal("0.001"))
            txt += f"; по плотности ООС это {fmt_t(est)} т"
            total = (fact or Decimal("0")) + est
            if norm is not None and norm > 0 and not over and total > norm * OVERRUN:
                txt += (f" — с ними факт {fmt_t(total)} т превышает норматив ООС/ПНООЛР "
                        f"{fmt_t(norm)} т более чем на 10 %")
        out.append(txt)
    # (д2) акт-двойник перевозчика (waste_agg.carrier_duplicates) в факт не
    # включён — сомнение, чтобы масса не пропадала молча
    for mass, recv, per, twin in r.carrier_twins:
        out.append(f"акт {per} «{recv or 'получатель не указан'}», {fmt_t(mass)} т совпадает "
                   f"по коду, массе и периоду с актом полигона «{twin or 'получатель не указан'}» "
                   "— возможно, акт перевозчика, в факт не включён; если это отдельная "
                   "передача — укажите вид обращения в акте (или правило «sum» для актов "
                   "перевозчика базы)")
    # (е) для I–IV класса нет паспорта
    has_passport = "passport" in r.raw_kinds or bool(r.sources.get("passport", {}).get("files")) \
        or "passport" in r.sources
    if 1 <= r.hazard_class <= 4 and not has_passport:
        out.append(f"класс {_fkko.roman(r.hazard_class)} — паспорта отхода нет")
    # (г2) код ФККО в протоколе отличается от кода в ООС/базе
    for code, file in sorted(r.code_conflicts.items()):
        out.append(f"код в протоколе {_fkko.fmt(code)} ({file or 'протокол'}) ≠ код в "
                   f"ООС/базе {_fkko.fmt(r.fkko)} — уточните код ФККО, иначе состав "
                   f"к отходу не привяжется")
    # (ж) для паспорта нет протокола; для V класса — нет биотеста
    has_protocol = "protocol" in r.sources
    if has_passport and not has_protocol:
        out.append("для паспорта нет протокола КХА (состав должен быть подтверждён "
                   "протоколом на основе ООС)")
    if r.hazard_class == 5 and not r.has_biotest:
        out.append("V класс — нет протокола биотестирования")
    # (з) состав есть, но источник состава — не ООС/протокол/паспорт
    bad = r.composition_kinds - _COMPOSITION_OK
    if bad and not (r.composition_kinds & _COMPOSITION_OK):
        files = ", ".join(sorted(r.composition_files)) or "неизвестный документ"
        out.append(f"состав отхода взят не из ООС/протокола ({files})")
    return out


def _stems(name: str) -> set[str]:
    """Основы значимых слов наименования (первые 5 букв слов длиннее 4)."""
    return {w[:5] for w in re.findall(r"[а-яё]{5,}", _norm_name(name)) if w not in _STOP_WORDS}


_STOP_WORDS = frozenset({"отходы", "отход", "отходов", "проведении", "работ", "работах",
                         "прочие", "прочих", "незагрязненные", "незагрязненный", "практически",
                         "неопасные", "содержащие", "материалов", "изделий"})


def _stems4(name: str) -> set[str]:
    """Основы по 4 буквы (слова длиннее 4): «грунта»/«грунт» → «грун»,
    «земляных»/«землеройных» → «земл» — две общие основы у пары грунта
    «акт ↔ ООС»."""
    return {w[:4] for w in re.findall(r"[а-яё]{5,}", _norm_name(name)) if w not in _STOP_WORDS}


def _alike(a: "_Row", o: "_Row") -> bool:
    """Похожи по коду (первые 6 знаков — группа) или по имени (≥ 2 общих
    основ, не только «грунт»; имена из источников строки ООС тоже годятся)."""
    if a.fkko[:6] == o.fkko[:6]:
        return True
    sa = _stems4(a.name)
    names = [o.name] + [n for s in o.sources.values() for n in s["names"]]
    return any(len(sa & _stems4(n)) >= 2 for n in names)


def _cross_candidates(rows: dict[str, "_Row"]) -> list[tuple["_Row", "_Row"]]:
    """Единственные в подтипе ФККО пары «строка только по актам ↔ строка
    только по ООС/ПНООЛР» с похожим именем/кодом — без учёта класса."""
    act_only, oos_only = [], []
    for r in rows.values():
        if len(r.fkko) != 11:
            continue                        # обрывок кода («8111112495») — не кандидат в пару
        has_act = "act" in r.sources
        in_oos = any(k in r.sources for k in _PROJECT)
        if has_act and not in_oos:
            act_only.append(r)
        elif in_oos and not has_act:
            oos_only.append(r)
    out = []
    for a in act_only:
        cands = [o for o in oos_only if o.fkko[:3] == a.fkko[:3] and _alike(a, o)]
        if len(cands) != 1:
            continue
        o = cands[0]
        # и у строки ООС этот акт — единственный кандидат в подтипе
        back = [x for x in act_only if x.fkko[:3] == o.fkko[:3] and _alike(x, o)]
        if len(back) == 1:
            out.append((a, o))
    return out


def cross_class_doubts(rows: dict[str, "_Row"]) -> list[dict]:
    """Похожая пара акт ↔ ООС, но класс опасности (11-й знак) разный: это
    НЕ тот же отход (К4 из РЕВЬЮ_OPUS §4 — подбор кода по части имени
    запрещён), а сомнение «уточните код» без снятия «в ООС не предусмотрен».
    Акт IV класса «отходы грунта … малоопасные» 8 11 111 11 49 4 против
    норматива V класса 8 11 100 01 49 5 → сомнение, не пара."""
    return [{"act": a.fkko, "oos": o.fkko, "act_name": a.name, "oos_name": o.name,
             "act_class": a.fkko[-1], "oos_class": o.fkko[-1]}
            for a, o in _cross_candidates(rows) if a.fkko[-1] != o.fkko[-1]]


def cross_code_pairs(rows: dict[str, "_Row"]) -> list[dict]:
    """Акт под одним кодом, норматив ООС под другим — тот же отход?

    На объекте А акт грунта N т выписан на 8 11 111 12 49 5, а ООС
    нормирует грунт X т как 8 11 100 01 49 5 — по кодам это разные строки,
    и «факт > норматива» молчал. Пара находится
    детерминированно: строка только по актам и строка только по ООС/ПНООЛР
    из одного подтипа ФККО (первые 3 знака), ОДИН класс опасности (11-й
    знак), совпадение группы (первые 6 знаков) либо ≥ 2 общих основ
    наименований («грунт» + «земл»), и такая пара в подтипе единственная
    (иначе ничего не угадываем). → [{act, oos, fact_t, norm_t, act_files,
    oos_files, over}]."""
    out: list[dict] = []
    for a, o in _cross_candidates(rows):
        if a.fkko[-1] != o.fkko[-1]:
            continue                        # другой класс — не пара (cross_class_doubts)
        fact = a.sources["act"].get("fact_t")
        norm = next((o.sources[k]["norm_t"] for k in _PROJECT
                     if k in o.sources and o.sources[k]["norm_t"] is not None), None)
        out.append({"act": a.fkko, "oos": o.fkko, "fact_t": fact, "norm_t": norm,
                    "act_name": a.name, "oos_name": o.name,
                    "act_files": sorted(a.sources["act"]["files"]),
                    "oos_files": sorted(set().union(*[o.sources[k]["files"] for k in _PROJECT
                                                      if k in o.sources])),
                    "over": bool(fact is not None and norm is not None and norm > 0
                                 and fact > norm * OVERRUN)})
    return out


def fmt_t(v: Decimal) -> str:
    """Масса для текста замечания: без хвостовых нулей и без экспоненты
    (Decimal('350.00').normalize() печатается как «3.5E+2»; здесь — «350»)."""
    return format(v.normalize(), "f")


def build(ctx, site_dir: str | Path | None) -> dict:
    """Сверка по каждому коду ФККО: что говорит каждый источник + замечания.

    {"rows": [{fkko, fkko_fmt, name, hazard_class, sources: {kind: {files,
    names, classes, norm_t, fact_t}}, issues: [...]}], "totals": {fkko,
    with_issues, oos_only, acts_only}, "no_oos": bool}."""
    site_dir = Path(site_dir) if site_dir else None
    rows: dict[str, _Row] = {}
    kind_cache: dict[str, str] = {}
    _rows_from_ctx(ctx, site_dir, rows, kind_cache)
    # есть ли вообще ООС/ПНООЛР среди источников площадки
    any_project = any(k in _PROJECT for k in kind_cache.values()) or any(
        k in r.sources for r in rows.values() for k in _PROJECT)
    if site_dir and not any_project:
        any_project = any(bucket(rec.get("doc_type")) in _PROJECT
                          for rec in sources.load(site_dir)["docs"].values())
    out_rows = []
    oos_only = acts_only = 0
    from ecodoc.core.waste_exclude import excluded_codes
    skip = excluded_codes(ctx)
    # (д2) акт и норматив ООС под разными кодами одного подтипа (П14)
    pairs = cross_code_pairs(rows)
    cross_by_code: dict[str, list[str]] = {}
    for p in pairs:
        fact = f"{fmt_t(p['fact_t'])} т" if p["fact_t"] is not None else "масса не распознана"
        norm = f"{fmt_t(p['norm_t'])} т" if p["norm_t"] is not None else "норматив без массы"
        files_a = ", ".join(p["act_files"]) or "акт"
        files_o = ", ".join(p["oos_files"]) or "ООС"
        head = (f"факт по акту {fact} (код {_fkko.fmt(p['act'])}, {files_a}) "
                f"{'превышает' if p['over'] else 'против'} норматив{'' if p['over'] else 'а'} ООС "
                f"{norm} (код {_fkko.fmt(p['oos'])}, {files_o})"
                + (" более чем на 10 %" if p["over"] else ""))
        cross_by_code.setdefault(p["act"], []).append(
            head + " — коды разные, по наименованию это тот же отход: уточните код ФККО в акте или ООС")
        cross_by_code.setdefault(p["oos"], []).append(
            f"по актам тот же отход передаётся под кодом {_fkko.fmt(p['act'])} ({files_a}): {fact}"
            + (f" против норматива {norm}" + (" — превышение более чем на 10 %" if p["over"] else ""))
            + " — уточните код ФККО")
    # похожий отход, но другой класс опасности — сомнение, «не предусмотрен» остаётся
    class_doubts = cross_class_doubts(rows)
    doubt_by_code: dict[str, list[str]] = {}
    for d in class_doubts:
        doubt_by_code.setdefault(d["act"], []).append(
            f"похожий отход другого класса опасности в ООС: {_fkko.fmt(d['oos'])} «{d['oos_name']}» "
            f"({d['oos_class']} класс против {d['act_class']} в акте) — уточните код ФККО")
        doubt_by_code.setdefault(d["oos"], []).append(
            f"по актам похожий отход другого класса опасности: {_fkko.fmt(d['act'])} «{d['act_name']}» "
            f"({d['act_class']} класс против {d['oos_class']} в ООС) — уточните код ФККО")
    for code in sorted(rows):
        if code in skip:
            continue                        # удалён пользователем — не воскрешаем
        r = rows[code]
        issues = _issues(r, any_project)
        if code in cross_by_code:
            # «в ООС не предусмотрен» снимается: отход найден под другим кодом
            issues = [i for i in issues if "не предусмотрен" not in i] + cross_by_code[code]
        issues += doubt_by_code.get(code, [])
        in_oos = any(k in r.sources for k in _PROJECT)
        has_acts = "act" in r.sources
        oos_only += in_oos and not has_acts
        acts_only += has_acts and not in_oos
        out_rows.append({
            "fkko": r.fkko, "fkko_fmt": _fkko.fmt(r.fkko), "name": r.name,
            "hazard_class": r.hazard_class,
            "sources": {k: _plain(s) for k, s in r.sources.items()},
            "issues": issues})
    return {"rows": out_rows,
            "totals": {"fkko": len(out_rows),
                       "with_issues": sum(1 for r in out_rows if r["issues"]),
                       "oos_only": oos_only, "acts_only": acts_only},
            "no_oos": not any_project,
            "cross_code": [_plain(p) for p in pairs if p["act"] not in skip and p["oos"] not in skip],
            "cross_class": [d for d in class_doubts if d["act"] not in skip and d["oos"] not in skip]}
