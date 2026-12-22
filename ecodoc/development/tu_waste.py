"""ТУ — письмо-запрос технических условий на приём отходов (у стройплощадки —
грунтов и отходов строительства).

Когда застройщик вывозит грунт и строительные отходы на карьер (рекультивация),
полигон или площадку переработки, оператор объекта выдаёт технические условия
(ТУ) на приём: какие отходы, в каком объёме, с какими документами и по какому
графику он готов принять. Запрос ТУ — обычное деловое письмо (ГОСТ Р
7.0.97-2016: бланк с реквизитами, дата/№, адресат, заголовок к тексту, текст,
отметка о приложениях, подпись, исполнитель); образцы и требования операторов —
Формы/Разработка/ТУ/ИСТОЧНИК.txt. Эталона-письма у эколога нет (опись
эталонов объекта А), ожидаемая структура — tests/etalon/tu_request.json.

Перечень: нормативы стадии раздела ООС (extra.oos_wastes: т, м³, плотность,
графа «Цели накопления» со сносками — получатель и лицензия; строки склеены по
(стадия, код, получатель) — merge_oos_rows: один код у двух получателей — две
позиции, у одного — сумма), иначе — перечень отходов объекта (waste_inventory.
collect: масса по актам/движению, объём — по плотности). Получатель известен
(сноска ООС, акт) — в его письмо идут ВСЕ его строки; без получателя — только
то, что принимает объект приёма грунтов (_for_landfill); ТКО — никогда
(региональный оператор по договору). Что и почему не вошло — excluded().

Письмо — на КАЖДОГО приёмщика (СР-ЗАЯВ Т1, Т5; план 1.10, З3): получатель
отхода — адресат из запроса (receiver: одно письмо — на его отходы, а если его
нет в базе, на грунты и отходы строительства), иначе сноска ООС к графе «Цели
накопления», иначе приёмщик по актам/получателям той же группы ФККО (акт
8 11 111 12 49 5 ↔ ООС 8 11 100 01 49 5 — act_code_map). Объект А (ООС табл.
7.5, сноски 2–4): грунт → приёмщик 1, семь строк сноски 2 (осадок,
строительный мусор, линолеум, кровля, штукатурка, бумага, плёнка) →
приёмщик 2, лом чёрных металлов → приёмщик 3 — три письма в одном
файле, каждое с новой страницы (gui/server ждёт один путь на документ: штамп
черновика и НЕ_ТРЕБУЕТСЯ_ ставятся на этот файл). Отход без получателя —
отдельное письмо с адресатом «[получатель не определён]» только в черновике
(в чистовике — прочерк, причина в gaps()). Расхождение получателей (ООС ↔
акт) показывается в gaps(), письмо адресуется по ООС. Факт по актам
отчётного года больше норматива ООС — в gaps() (over_norm) и пометкой в
черновике, не в тексте чистовика; акты других лет в факт не входят, акт без
года — отдельной строкой «без даты» (ПЛ-219).

Приложения — только документы отходов ЭТОГО письма: протоколы, привязанные к
отходу (waste_refdata.protocol_matches_waste), выписанные на нашу организацию
(протокол другого лица не печатается — В-006 п. 22, предупреждение в gaps()),
паспорта I–IV класса из базы, копия выписки из государственного реестра
объектов НВОС (не «свидетельства» — СР-ЗАЯВ Т3) при extra.nvos_extract,
выписка из раздела ООС при объёмах по ООС. Раньше — «Копии протоколов … (38
шт.)» по всем lab_results и «свидетельство о постановке на учёт». Отход V
класса без своего протокола биотестирования (biotests_for) — пробел и у строки
ООС, и у перечня объекта.

Формулировки стадии — только по стадии площадки (waste_passport.site_stage:
РНС, «подлежит постановке на учёт», extra.site_stage), не по аргументу stage
(GUI всегда шлёт «строительство»): у завода/котельной/ИП — «осуществляет
хозяйственную деятельность», «О выдаче технических условий на приём отходов»
(ревизия 28.10 ОБЩ-4); «(код объекта НВОС …)» — только при коде (Т2). Пробелы
стройки («нет нормативов стадии строительства из ООС», «в ООС нет таблицы
стадии строительства») — тоже только у стройки: у завода и котельной объёмы
по данным учёта — не пробел, письмо не становится вечным черновиком.

Бланк и подпись: реквизиты через стража core/org_guard — чужое / расходящееся
с выпиской или карточкой значение, а в режиме org_guard.unverified_mode =
draft и «не сверенное», печатается прочерком по правилу программы ПЭК
(pek_program.blocked_fields) с пробелом «<поле> — не сверено с выпиской /
документом организации» (ПЛ-220), чистовик при таком
расхождении выходит ЧЕРНОВИК_ со штампом первой строкой (К1); должность —
org_guard.head_title_for (у ИП «Индивидуальный предприниматель», не
«Генеральный директор»), ФИО — фамилия и инициалы в именительном падеже
(«Зверева Евгения Николаевича» из договора → «Зверев Е.Н.»); исполнитель —
ответственный за обращение с отходами / ПЭК (extra.pek), не руководитель
(Т6). Лист А4, числа с запятой, ФККО с пробелами — core/docx_base (Ф1, Т7).
Плейсхолдеров «[требуется…]» в чистовике нет: чего не хватает — в gaps().
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from ecodoc.core.models import ReportContext
from ecodoc.core import site_profile as SP

TITLE = "Запрос технических условий на приём грунтов и отходов строительства"
NA = "—"
# адресат письма без получателя в базе — только в черновике (в чистовике прочерк)
UNKNOWN_RECEIVER = "[получатель не определён]"
DRAFT_PREFIX = "ЧЕРНОВИК_"
STAGE_BUILD = "строительство"

# группы ФККО, которые считаем «грунтами и отходами строительства» при отборе
# из общего перечня объекта (когда нормативов ООС нет)
_CONSTRUCTION_PREFIXES = ("81", "82", "83", "89", "343", "34", "4041", "4051", "46")


def _dec(value) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        d = Decimal(str(value).replace(",", "."))
    except Exception:
        return None
    return d if d else None


def _f(v) -> str:
    """Число для письма: запятая, не больше 3 знаков, 0/None — «—» (docx_base.num)."""
    from ecodoc.core import docx_base
    return docx_base.num(v, 3, zero=NA)


# что везут приёмщику грунтов (карьер, полигон, отвал) по коду ФККО:
# грунты 8 1, бетон/ж/б 8 22, кирпич 8 23, асфальт 8 30, строительный мусор
# в смеси 8 90; древесина 1 52/1 54 — только если по ООС идёт на размещение.
# Линолеум 8 27, ТКО, осадок, кабель — не его (сводка проверки объектов, С26, ревью Opus
# мелочь 6: прежнее правило исключало всё на «4»/«7» и заодно делало
# мёртвыми префиксы 34/4041/4051/46). Отбор работает только там, где
# получателя нет или он задан как объект приёма грунтов; письмо получателю
# из сноски ООС/акта — на все его отходы (ревью W2 № 1)
_LANDFILL_PREFIXES = ("81", "822", "823", "830", "89")
_WOOD_PREFIXES = ("152", "154")
_LANDFILL_HANDLING = re.compile(r"полигон|размещ|захорон|при[её]м\w*\s+грунт|отвал|рекультивац")


def _for_landfill(x: dict) -> bool:
    """Строка ООС относится к приёмщику грунтов/отходов строительства."""
    from ecodoc.core.waste_agg import norm_fkko
    code = norm_fkko(x.get("fkko"))
    handling = str(x.get("handling") or "").lower()
    if _LANDFILL_HANDLING.search(handling):
        return True
    if code.startswith(_WOOD_PREFIXES):
        return False                        # древесина — только при размещении
    return code.startswith(_LANDFILL_PREFIXES)


def _hazard(value, code: str) -> int:
    """Класс опасности 1–5 из записи (число или «4»), иначе 11-й знак кода."""
    try:
        hz = int(str(value).strip())
    except (TypeError, ValueError):
        hz = 0
    if hz in (1, 2, 3, 4, 5):
        return hz
    return int(code[-1]) if code and code[-1] in "12345" else 0


def _row_amounts(x: dict) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """(т, м³, т/м³) строки ООС; недостающее из пары т/м³ — по плотности той же строки."""
    t, m3, dens = _dec(x.get("mass_t")), _dec(x.get("volume_m3")), _dec(x.get("density"))
    if m3 is None and t is not None and dens:
        m3 = (t / dens).quantize(Decimal("0.001"))
    if t is None and m3 is not None and dens:
        t = (m3 * dens).quantize(Decimal("0.001"))
    return t, m3, dens


def merge_oos_rows(rows: list[dict]) -> list[dict]:
    """Строки ООС → позиции письма: склейка по (стадия, код ФККО, получатель
    из сноски). Строки одного кода с РАЗНЫМИ получателями — отдельные
    позиции (каждая уходит в письмо своему получателю); с одним получателем
    (в любом написании — same_receiver) — одна позиция, т и м³ суммируются
    в Decimal; если у какой-то из строк массы (объёма) нет — итог неизвестен
    (None, пробел в gaps), а не занижен. Прежде повтор кода отбрасывался
    целиком: вторая строка с другим получателем и своей массой пропадала
    (ревью W2 № 3)."""
    from ecodoc.core.waste_agg import norm_fkko
    groups: list[dict] = []
    for x in rows:
        code = norm_fkko(x.get("fkko"))
        if not code:
            continue
        st = str(x.get("stage") or "").strip()
        rec = re.sub(r"\s+", " ", str(x.get("receiver") or "")).strip()
        t, m3, dens = _row_amounts(x)
        lic = str(x.get("license") or "").strip()
        handling = re.sub(r"\s+", " ", str(x.get("handling") or "")).strip()
        g = next((g for g in groups if g["stage"] == st and g["fkko"] == code
                  and ((not g["receiver"] and not rec) or same_receiver(g["receiver"], rec))),
                 None)
        if g is None:
            groups.append({"fkko": code, "name": str(x.get("name") or "").strip(),
                           "hazard": _hazard(x.get("hazard_class"), code),
                           "_t": t, "_m3": m3, "_dens": {dens}, "_handling": [handling],
                           "source": "ООС", "stage": st, "receiver": rec,
                           "license": lic if _looks_like_license(lic) else "", "rows": 1})
            continue
        g["rows"] += 1
        g["_t"] = None if (g["_t"] is None or t is None) else g["_t"] + t
        g["_m3"] = None if (g["_m3"] is None or m3 is None) else g["_m3"] + m3
        g["_dens"].add(dens)
        g["_handling"].append(handling)
        g["receiver"] = _display_name(g["receiver"], rec)
        if not g["license"] and _looks_like_license(lic):
            g["license"] = lic
        if not g["name"]:
            g["name"] = str(x.get("name") or "").strip()
    out: list[dict] = []
    for g in groups:
        t, m3, dens = g.pop("_t"), g.pop("_m3"), g.pop("_dens")
        hand = [h for h in dict.fromkeys(g.pop("_handling")) if h]
        d = next(iter(dens)) if len(dens) == 1 else None
        out.append(dict(g, t=float(t) if t is not None else None,
                        m3=float(m3) if m3 is not None else None,
                        density=float(d) if d else None, handling="; ".join(hand)))
    return out


def _tko(item: dict) -> bool:
    """ТКО (блок ФККО 7 3…, waste_agg.is_tko — единое определение программы):
    передаются региональному оператору по договору на оказание услуг по
    обращению с ТКО — технические условия на приём у оператора объекта не
    запрашиваются; в письма не идут (ООС объекта А, сноска 1: ТКО —
    региональному оператору)."""
    from ecodoc.core.waste_agg import is_tko
    return is_tko(item.get("fkko"))


def _oos_items(ctx: ReportContext, stage: str) -> list[dict]:
    """Позиции ООС стадии stage (нет строк этой стадии — все строки ООС),
    склеенные merge_oos_rows, без ТКО."""
    from ecodoc.core.waste_agg import norm_fkko
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    oos = [x for x in (extra.get("oos_wastes") or []) if isinstance(x, dict)
           and norm_fkko(x.get("fkko"))]
    picked = [x for x in oos if x.get("stage") == stage] or oos
    return [i for i in merge_oos_rows(picked) if not _tko(i)]


def wastes_for_tu(ctx: ReportContext, stage: str = "строительство") -> list[dict]:
    """Перечень для писем: [{fkko, name, hazard, t, m3, density, handling, source,
    stage, receiver, license, …}].

    source: «ООС» — из нормативов раздела ООС (stage; receiver/license — сноска
    к графе «Цели накопления»; строки склеены по (стадия, код, получатель) —
    merge_oos_rows), «объект» — из перечня отходов объекта (waste_inventory.
    collect; receivers/licenses — по актам).

    Отбор (ревью W2 № 1): получатель строки известен (сноска ООС, акт или
    получатель той же группы ФККО) — в перечень идут ВСЕ его строки: письмо
    приёмщику 2 — семь строк ООС сноски 2 (осадок, строительный мусор,
    линолеум, кровля, штукатурка, бумага, плёнка), а не одна. Без получателя
    — только то, что принимает объект приёма грунтов (_for_landfill: грунты,
    бетон, кирпич, асфальт, строительный мусор в смеси, что по ООС идёт на
    размещение; сводка проверки объектов, С26); ничего из этого нет — весь перечень. ТКО —
    никогда (_tko). Отброшенное и причина — excluded()."""
    from ecodoc.development.waste_inventory import collect

    oos = _oos_items(ctx, stage)
    if oos:
        out = [i for i in oos if i["receiver"] or _for_landfill(i) or receiver_candidates(ctx, i)]
        return out or oos
    out: list[dict] = []
    rows = [r for r in collect(ctx) if not _tko(r)]
    cons = [r for r in rows if r["fkko"].startswith(_CONSTRUCTION_PREFIXES)] or rows
    for r in cons:
        t = r["fact_year"] or r["generated"] or r["transferred"] or None
        # объём — только через плотность (сумма м³ из актов за все годы к
        # массе за отчётный год не относится; collect() уже отбросил
        # неправдоподобные пары т/м³)
        m3 = round(t / r["density"], 3) if (t and r["density"]) else None
        # источник плотности (collect: «паспорт отхода» — насыпная плотность из
        # строки состава паспорта) и пометка к ней — для справки notes(): объём
        # по паспортной плотности не печатается без источника (ЗП-10)
        out.append({"fkko": r["fkko"], "name": r["name"], "hazard": r["hazard"],
                    "t": t, "m3": m3, "density": r["density"],
                    "density_src": str(r.get("density_src") or ""),
                    "density_note": str(r.get("passport_density_note") or ""),
                    "handling": ", ".join(r["operations"]), "source": "объект", "stage": "",
                    "receivers": list(r["receivers"]), "licenses": list(r["licenses"]),
                    "passport": r["passport"], "has_biotest": r["has_biotest"]})
    return out


def default_receiver(ctx: ReportContext, items: list[dict]) -> tuple[str, str]:
    """(получатель, лицензия) — самый частый приёмщик этих отходов по актам."""
    from collections import Counter
    from ecodoc.core.waste_agg import act_code_map, norm_fkko
    codes = {i["fkko"] for i in items}
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    cnt: Counter = Counter()
    lic: dict[str, str] = {}
    # акт на грунт с другим кодом той же группы ФККО, что проектный грунт
    # (акт 8 11 111 12 49 5 ↔ ООС 8 11 100 01 49 5), — приёмщик того же
    # отхода (план 2.1 П5)
    remap = act_code_map(ctx)
    for a in ctx.waste_acts:
        if remap.get(norm_fkko(a.fkko_code), norm_fkko(a.fkko_code)) in codes and a.receiver:
            cnt[a.receiver.strip()] += 1
            if _looks_like_license(a.license):
                lic.setdefault(a.receiver.strip(), a.license)
    for x in extra.get("waste_receivers") or []:
        if isinstance(x, dict) and norm_fkko(x.get("fkko")) in codes and x.get("receiver"):
            cnt[str(x["receiver"]).strip()] += 1
            if _looks_like_license(x.get("license")):
                lic.setdefault(str(x["receiver"]).strip(), str(x["license"]))
    if not cnt:
        return "", ""
    name = cnt.most_common(1)[0][0]
    return name, lic.get(name, "")


def _looks_like_license(text) -> bool:
    """«Л020-00113-NN/NNNNNNNN от ДД.ММ.ГГГГ», «(NN)-NNNN-СТОУР» — да; «51.0» — нет."""
    s = str(text or "").strip()
    return len(s) >= 8 and any(ch.isdigit() for ch in s) and \
        (any(ch.isalpha() for ch in s) or "№" in s or "-" in s or "/" in s)


def same_receiver(a, b) -> bool:
    """Одна организация-получатель в разном написании: «ЗАО «Полигон»» ≡
    «ЗАО «ПОЛИГОН»» (собственное имя совпало, ОПФ не противоречат —
    sanitize_records.same_org_name); пустое имя — False."""
    a = re.sub(r"\s+", " ", str(a or "")).strip()
    b = re.sub(r"\s+", " ", str(b or "")).strip()
    if not a or not b:
        return False
    if a.lower() == b.lower():
        return True
    try:
        from ecodoc.core.sanitize_records import same_org_name
        return bool(same_org_name(a, b))
    except Exception:
        return False


# признак наименования организации в строке получателя: кавычки или ОПФ
# (сокращённая или полная) — тогда это организация, а не роль
_ORG_MARK_RX = re.compile(
    r"[«»\"“”„]|(?<![а-яa-z])(?:ооо|оао|зао|пао|нао|ао|ип|гуп|муп|фгуп|гбу|мбу|гку|мку|ано|фгбу)"
    r"(?![а-яa-z])|обществ\w*\s+с\s+ограниченн|акционерн\w*\s+обществ|унитарн\w*\s+предприяти"
    r"|учреждени|индивидуальн\w*\s+предпринимател", re.I)


def role_only(name) -> str:
    """Получатель — роль без наименования организации: вернуть роль
    «региональный оператор» (analyzer.REGOP_RECEIVER, то же написание у строк
    таблиц ООС; адресатом письма её не печатать), иначе «». Роль — строка без
    кавычек и ОПФ, в которой одно правило регоператора программы
    (waste_agg.is_regional_operator: «региональный оператор», «регоператор»,
    «оператор по обращению с ТКО») узнаёт статус: «Региональный оператор по
    обращению с ТКО», «Региональный оператор (по договору)», «Регоператор».
    «АО «Условный экологический оператор»», «АО «Условный региональный
    оператор»» — организация, не роль."""
    try:
        from ecodoc.ai.analyzer import REGOP_RECEIVER
    except Exception:                                   # pragma: no cover
        REGOP_RECEIVER = "региональный оператор"
    s = re.sub(r"\s+", " ", str(name or "")).strip().strip(".,;:").lower().replace("ё", "е")
    if not s or _ORG_MARK_RX.search(s):
        return ""
    if s == REGOP_RECEIVER.replace("ё", "е"):
        return REGOP_RECEIVER
    from types import SimpleNamespace

    from ecodoc.core.waste_agg import is_regional_operator
    return REGOP_RECEIVER if is_regional_operator(SimpleNamespace(receiver=s, operation="")) else ""


def _display_name(cur: str, new: str) -> str:
    """Какое из двух написаний одного получателя печатать: не капсом
    («ЗАО «Полигон»» из ООС/акта, а не «ЗАО «ПОЛИГОН»» из договора)."""
    def caps(s: str) -> bool:
        core = re.sub(r"^\s*[А-ЯЁA-Z]{2,4}\s+", "", str(s or ""))       # без ОПФ
        letters_ = [ch for ch in core if ch.isalpha()]
        return bool(letters_) and all(ch.isupper() for ch in letters_)
    return new if (caps(cur) and new and not caps(new)) else cur


def _contract_license(ctx: ReportContext, receiver: str) -> str:
    """Лицензия получателя по договору с ним (extra.waste_contracts: сторона-
    приёмщик/оператор, не перевозчик) — сведения о самом получателе."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    for c in extra.get("waste_contracts") or []:
        if not isinstance(c, dict) or "перевоз" in str(c.get("role") or "").lower():
            continue
        if (same_receiver(c.get("counterparty"), receiver) or same_receiver(c.get("receiver"), receiver)) \
                and _looks_like_license(c.get("license")):
            return str(c["license"]).strip()
    return ""


def _receiver_license(ctx: ReportContext, receiver: str) -> str:
    """Лицензия получателя: акты → получатели (waste_receivers) → сноски ООС →
    договоры с ним. Пусто — в базе нет."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    if not (receiver or "").strip():
        return ""
    for a in ctx.waste_acts:
        if _looks_like_license(a.license) and same_receiver(a.receiver, receiver):
            return a.license
    for key in ("waste_receivers", "oos_wastes"):
        for x in extra.get(key) or []:
            if isinstance(x, dict) and _looks_like_license(x.get("license")) and \
                    same_receiver(x.get("receiver"), receiver):
                return str(x["license"]).strip()
    return _contract_license(ctx, receiver)


# ── получатели и письма ──────────────────────────────────────────────────

def _other_oos_receivers(ctx: ReportContext, item: dict) -> list[str]:
    """Получатели ДРУГИХ строк ООС того же кода (той же стадии): у каждой из
    них своя позиция и своё письмо (merge_oos_rows), поэтому их акты — не
    «расхождение» с этой строкой и не её получатель."""
    from ecodoc.core.waste_agg import norm_fkko
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    code, st = item.get("fkko") or "", str(item.get("stage") or "").strip()
    own = item.get("receiver") if item.get("source") == "ООС" else ""
    out: list[str] = []
    for x in extra.get("oos_wastes") or []:
        if not isinstance(x, dict) or not code or norm_fkko(x.get("fkko")) != code:
            continue
        if st and str(x.get("stage") or "").strip() not in ("", st):
            continue
        rec = re.sub(r"\s+", " ", str(x.get("receiver") or "")).strip()
        if rec and not same_receiver(rec, own) and not any(same_receiver(rec, o) for o in out):
            out.append(rec)
    return out


def receiver_candidates(ctx: ReportContext, item: dict) -> list[dict]:
    """Получатели отхода по приоритету: [{name, license, sources}] — сноска ООС
    к графе «Цели накопления» (у самой позиции ООС), затем приёмщик по актам
    той же группы ФККО (act_code_map, план 2.1 П5) и получатели
    extra.waste_receivers. Получатель другой строки ООС того же кода — не
    кандидат: у той строки своё письмо (merge_oos_rows, ревью W2 № 3). Одна
    организация в разном написании — одна запись. Пусто — получателя в базе
    нет."""
    from ecodoc.core.waste_agg import act_code_map, norm_fkko
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    code = item.get("fkko") or ""
    out: list[dict] = []
    others = _other_oos_receivers(ctx, item)

    def add(name, lic, source: str) -> None:
        name = re.sub(r"\s+", " ", str(name or "")).strip()
        if not name:
            return
        if source != "ООС" and any(same_receiver(name, o) for o in others):
            return                          # получатель другой строки ООС того же кода
        lic = str(lic or "").strip()
        lic = lic if _looks_like_license(lic) else ""
        for c in out:
            if same_receiver(c["name"], name):
                c["name"] = _display_name(c["name"], name)
                if not c["license"] and lic:
                    c["license"] = lic
                if source not in c["sources"]:
                    c["sources"].append(source)
                return
        out.append({"name": name, "license": lic, "sources": [source]})

    if item.get("source") == "ООС":
        add(item.get("receiver"), item.get("license"), "ООС")
    remap = act_code_map(ctx) if code else {}
    # сначала последний по периоду акт: у завода с актами за несколько лет
    # адресат — нынешний приёмщик, прежние — расхождением в gaps()
    from ecodoc.core.waste_agg import act_period
    for a in sorted(ctx.waste_acts, key=lambda x: act_period(x), reverse=True):
        ac = norm_fkko(a.fkko_code)
        if code and remap.get(ac, ac) == code:
            add(a.receiver, a.license, "акт")
    for x in extra.get("waste_receivers") or []:
        if isinstance(x, dict) and code and norm_fkko(x.get("fkko")) == code:
            add(x.get("receiver"), x.get("license"), "акт")
    for name in item.get("receivers") or []:          # перечень объекта (collect)
        add(name, "", "акт")
    return out


def _acts_for(ctx: ReportContext, item: dict, receiver: str) -> list:
    """Акты передачи отхода письма этому получателю (код акта — тот же или той
    же группы ФККО, act_code_map)."""
    from ecodoc.core.waste_agg import act_code_map, norm_fkko
    remap = act_code_map(ctx)
    out = []
    for a in ctx.waste_acts:
        ac = norm_fkko(a.fkko_code)
        if remap.get(ac, ac) == item.get("fkko") and same_receiver(a.receiver, receiver):
            out.append(a)
    return out


def letters(ctx: ReportContext, receiver: str = "",
            stage: str = "строительство") -> list[dict]:
    """Письма запроса ТУ: по одному на получателя (СР-ЗАЯВ Т1, Т5).

    receiver задан — одно письмо этому адресату (решение пользователя): если
    это получатель из базы (сноска ООС / акт) — на его отходы; иначе — письмо
    на объект приёма грунтов («Адресат (полигон…)», цель «рекультивация,
    отсыпка»): грунты и отходы строительства (_for_landfill), а нет их — весь
    перечень. Иначе отходы группируются по получателю (receiver_candidates:
    сноска ООС → акт по группе ФККО); отходы без получателя — одно письмо без
    адресата (последним). Порядок писем — по массе, большие первыми; отходы в
    письме — по коду ФККО (группами).

    Запись: {receiver, receiver_source («задан» / «ООС» / «акт» / «»),
    license, items, conflicts [(отход, [кандидаты])], role}.

    Получатель-роль без наименования (role_only: «региональный оператор» —
    сноска ООС / ИИ-строка) адресатом не считается: письмо без адресата,
    role — эта роль (в gaps «укажите организацию регионального оператора»);
    названная организация-кандидат того же отхода (акт) — адресат."""
    # внутри письма — по группам ФККО (код по возрастанию; без кода — в конце)
    items = sorted(wastes_for_tu(ctx, stage), key=lambda i: (not i.get("fkko"), i.get("fkko") or ""))
    rec = (receiver or "").strip()
    if rec:
        mine = [it for it in items
                if any(same_receiver(c["name"], rec) for c in receiver_candidates(ctx, it))]
        chosen = mine or [it for it in items if _for_landfill(it)] or items
        role = role_only(rec)
        if role:
            # адресатом задана роль — письмо на те же отходы, но без адресата
            return [{"receiver": "", "receiver_source": "задан", "license": "",
                     "items": list(chosen), "conflicts": [], "role": role}]
        return [{"receiver": rec, "receiver_source": "задан",
                 "license": _receiver_license(ctx, rec), "items": list(chosen), "conflicts": [],
                 "role": ""}]
    groups: list[dict] = []
    for it in items:
        every = receiver_candidates(ctx, it)
        cands = [c for c in every if not role_only(c["name"])]
        role = role_only(every[0]["name"]) if every and not cands else ""
        main = cands[0] if cands else None
        grp = None
        for g in groups:
            if (main is None and not g["receiver"] and g["role"] == role) or \
                    (main is not None and g["receiver"] and same_receiver(g["receiver"], main["name"])):
                grp = g
                break
        if grp is None:
            grp = {"receiver": main["name"] if main else "",
                   "receiver_source": (main["sources"][0] if main else ""),
                   "license": "", "items": [], "conflicts": [], "role": role}
            groups.append(grp)
        grp["items"].append(it)
        if main is not None:
            grp["receiver"] = _display_name(grp["receiver"], main["name"])
            if not grp["license"] and main["license"]:
                grp["license"] = main["license"]
            if "ООС" in main["sources"] and grp["receiver_source"] != "ООС":
                grp["receiver_source"] = "ООС"
        if len(cands) > 1:
            grp["conflicts"].append((it, cands))
    for g in groups:
        if g["receiver"] and not g["license"]:
            g["license"] = _receiver_license(ctx, g["receiver"])

    def mass(g: dict) -> float:
        return sum(float(i.get("t") or 0) for i in g["items"])

    groups.sort(key=lambda g: (0 if g["receiver"] else 1, -mass(g)))
    return groups


def excluded(ctx: ReportContext, receiver: str = "",
             stage: str = "строительство") -> list[dict]:
    """Отходы перечня (ООС стадии / перечень объекта), не вошедшие ни в одно
    письмо, и причина: [{fkko, name, receiver, reason}]. ТКО — региональному
    оператору по договору (ТУ не запрашиваются); без получателя и не грунт /
    не отходы строительства — запрос ТУ не формируется (сводка проверки объектов, С26);
    адресат задан — отходы других получателей. Это правила отбора, а не
    нехватка данных: в gaps() они не идут — там любой пункт делает письмо в
    GUI черновиком (ревью W2 № 1; ср. № 4 — вечный ЧЕРНОВИК_ у завода)."""
    from ecodoc.core.waste_agg import norm_fkko
    from ecodoc.development.waste_inventory import collect
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    oos = [x for x in (extra.get("oos_wastes") or []) if isinstance(x, dict)
           and norm_fkko(x.get("fkko"))]
    picked = [x for x in oos if x.get("stage") == stage] or oos
    from_oos = bool(_oos_items(ctx, stage))          # тот же источник, что у wastes_for_tu
    every = merge_oos_rows(picked) if from_oos else \
        [{"fkko": r["fkko"], "name": r["name"], "receiver": "", "stage": ""} for r in collect(ctx)]

    def key(i: dict) -> tuple:
        return (i.get("fkko") or str(i.get("name") or "").lower(), str(i.get("stage") or ""),
                re.sub(r"\s+", " ", str(i.get("receiver") or "")).strip().lower())

    lets = letters(ctx, receiver, stage)
    sent = {key(i) for lt in lets for i in lt["items"]}
    rec = (receiver or "").strip()
    # адресат задан и он получатель из базы — письмо на его отходы (letters)
    known = bool(rec) and any(any(same_receiver(c["name"], rec) for c in receiver_candidates(ctx, it))
                              for it in wastes_for_tu(ctx, stage))
    out: list[dict] = []
    for i in every:
        if key(i) in sent:
            continue
        if _tko(i):
            why = ("ТКО — передаются региональному оператору по договору на оказание услуг "
                   "по обращению с ТКО; технические условия не запрашиваются")
        elif rec:
            other = i.get("receiver") or ""
            why = (f"адресат задан («{rec}») — отход другого получателя «{other}»" if other else
                   f"адресат задан («{rec}») — письмо на отходы этого получателя по ООС/актам"
                   if known else
                   f"адресат задан («{rec}») — письмо на приём грунтов и отходов строительства")
        elif from_oos:
            why = ("получатель не известен (нет сноски ООС, акта) и это не грунт / не отходы "
                   "строительства — запрос ТУ не формируется; укажите получателя, если ТУ нужны")
        else:
            why = ("не грунт / не отходы строительства (перечень объекта, раздела ООС нет) — "
                   "в запрос ТУ на приём грунтов и отходов строительства не включён")
        out.append({"fkko": i.get("fkko") or "", "name": i.get("name") or "",
                    "receiver": i.get("receiver") or "", "reason": why})
    return out


# ── стадия площадки и формулировки ───────────────────────────────────────

def is_construction(ctx: ReportContext) -> bool:
    """Площадка — стройка по данным базы (waste_passport.site_stage — правила
    ядра sanitize_sources.site_stage: РНС / «подлежит постановке на учёт»,
    extra.site_stage пользователя; объект с кодом НВОС без РНС — завод,
    котельная, ИП — не стройка). Аргумент stage генератора сюда не входит:
    GUI шлёт «строительство» всегда (ревизия 28.10 ОБЩ-4)."""
    try:
        from ecodoc.development.waste_passport import site_stage
        return site_stage(ctx) == STAGE_BUILD
    except Exception:
        try:
            from ecodoc.core import sanitize_sources as ss
            return ss.site_stage(ctx) == ss.STAGE_BUILD
        except Exception:
            return False


def _kinds(items: list[dict]) -> tuple[bool, bool, bool]:
    """(есть грунт 8 1…, есть другие отходы строительства 8…, есть прочие)."""
    soil = any(str(i.get("fkko") or "").startswith("81") for i in items)
    build = any(str(i.get("fkko") or "").startswith("8") and not str(i.get("fkko")).startswith("81")
                for i in items)
    other = any(not str(i.get("fkko") or "").startswith("8") for i in items)
    return soil, build, other


def _subject_gen(items: list[dict]) -> str:
    """Что принимать (родительный падеж): «грунтов и отходов строительства»,
    «грунта», «отходов строительства», «отходов»."""
    soil, build, other = _kinds(items)
    if soil and not build and not other:
        return "грунта" if len(items) == 1 else "грунтов"
    if soil:
        return "грунтов и отходов строительства" if not other else "грунтов и отходов"
    if build and not other:
        return "отходов строительства"
    return "отходов"


def _subject_nom(items: list[dict]) -> str:
    soil, build, other = _kinds(items)
    if soil and not build and not other:
        return "грунт" if len(items) == 1 else "грунты"
    if soil:
        return "грунты и отходы строительства" if not other else "грунты и отходы"
    if build and not other:
        return "отходы строительства"
    return "отходы"


def heading_text(items: list[dict]) -> str:
    """Заголовок к тексту письма."""
    return f"О выдаче технических условий на приём {_subject_gen(items)}"


def _main_object(ctx: ReportContext):
    return SP.document_site(ctx)[0]


def _object_code(o) -> str:
    """Код объекта НВОС — только настоящий код (nvos.is_valid; кадастровый
    номер в поле кода — не код, ЗА-38). Пусто — кода нет (Т2)."""
    from ecodoc.core import nvos
    code = re.sub(r"\s+", "", str(getattr(o, "code", "") or "")) if o is not None else ""
    return code if code and nvos.is_valid(nvos.normalize(code)) else ""


def object_address(ctx: ReportContext, o) -> str:
    """Место образования отходов. Другому объекту не приписываем адрес площадки."""
    main, addr, _ = SP.document_site(ctx)
    if o is None or o is main:
        profile = SP.site_profile(ctx)
        cad = profile["cadastral"] if profile["address_source"] in (SP.SOURCE_OBJECT, SP.SOURCE_SITE) else ""
    else:
        addr = str(o.address or "").strip()
        cad = str(o.cadastral or "").strip()
    addr = re.sub(r"\s+", " ", addr)
    if addr and cad and cad not in addr:
        addr += f", кадастровый номер {cad}"
    return addr


def object_name(o, ctx) -> str:
    """Наименование объекта для письма: объект НВОС → имя площадки, если оно
    похоже на название объекта (не «Проверка — …», не служебная метка)."""
    name = str(getattr(o, "name", "") or "").strip() if o else ""
    if name:
        return name
    site = str((ctx.extra or {}).get("site_name") or "").strip()
    if site and len(site.split()) >= 3 and not re.search(r"проверк|тест|test|копи|черновик", site, re.I):
        return site
    return "[требуется: наименование объекта]"


def _permit(ctx: ReportContext, o) -> tuple[str, str]:
    """(вид работ по РНС — «строительство»/«реконструкция»/«», «разрешение на
    строительство № … от …» или «»)."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    works = ""
    pe = extra.get("permit_extract")
    recs = [pe] if isinstance(pe, dict) else []
    recs += [p for p in (extra.get("permits") or []) if isinstance(p, dict)]
    for p in recs:
        w = str(p.get("works") or "").lower()
        if "реконструк" in w:
            works = "реконструкция"
            break
        if "строит" in w:
            works = "строительство"
            break
    num = str(getattr(o, "permit_number", "") or "").strip() if o is not None else ""
    day = str(getattr(o, "permit_date", "") or "").strip() if o is not None else ""
    ref = f"разрешение на строительство № {num}" + (f" от {day}" if day else "") if num else ""
    return works, ref


# ── организация: страж реквизитов, подписант, исполнитель ────────────────

_VIEW_FIELDS = ("name", "short_name", "inn", "kpp", "ogrn", "address", "director_name",
                "phone", "email")


def _org_problems(ctx: ReportContext) -> list[dict]:
    """Проблемы карточки организации (core/org_guard.requisites_problems; тексты
    площадки страж находит сам). Сбой стража письмо не рушит, но и в «проблем
    нет» не превращается (ЗБ-55) — одна блокирующая запись check='error'
    (org_guard.checked_problems): документ только ЧЕРНОВИК_, причина — в
    blockers / gaps()."""
    from ecodoc.core import org_guard
    return org_guard.checked_problems(ctx)


def requisite_view(ctx: ReportContext, problems: list[dict] | None = None) -> dict:
    """Реквизиты для бланка и подписи: значения карточки, у которых страж нашёл
    «чужое», БЛОКИРУЮЩУЮ запись или заглушку, — пусто (печатается прочерк,
    причина — в gaps(), К1). Ключи: поля _VIEW_FIELDS, hidden {поле:
    причина}, hidden_kind {поле: «чужое» / «расходится» / «не сверено» /
    «заглушка»}, hidden_label / hidden_value {поле: «ИНН» / значение карточки}
    — для строки пробела hidden_requisites_gap, blockers [строки причин
    черновика] (is_ready_for_clean).

    Правило прочерка — как у программы ПЭК, её же функцией
    (pek_program.blocked_fields по тем же org_guard.checked_problems; ПЛ-220,
    Х-87 п. 2): «чужое», расхождение с выпиской НВОС / карточкой реквизитов и
    «не сверено» в режиме org_guard.unverified_mode = draft (запись
    check='unverified' тогда блокирующая). Раньше письмо в этом режиме
    печатало само не сверенное значение (ЧЕРНОВИК_ с КПП, ОГРН, телефоном и
    e-mail на бланке), а программа и отчёт ПЭК, НДВ, 2-ТП — прочерк. Запись о
    сбое стража (поле org_guard.GUARD_FIELD) прочерков не даёт — поля такого
    нет, — только причину черновика."""
    org = ctx.organization
    problems = _org_problems(ctx) if problems is None else problems
    try:
        from ecodoc.development.pek_program import blocked_fields
        blocked = set(blocked_fields(problems))
    except Exception:                                   # pragma: no cover
        blocked = {str(p.get("field") or "") for p in problems if p.get("blocking")}
    view = {f: re.sub(r"\s+", " ", str(getattr(org, f, "") or "")).strip() for f in _VIEW_FIELDS}
    hidden: dict[str, str] = {}
    kinds: dict[str, str] = {}
    labels: dict[str, str] = {}
    values: dict[str, str] = {}
    for p in problems:
        f, sev, check = p.get("field"), p.get("severity"), p.get("check")
        placeholder = sev == "пусто" and check == "placeholder"
        hide = sev == "чужое" or (p.get("blocking") and f in blocked) or placeholder
        if hide and f in view and view[f]:
            hidden[f] = str(p.get("reason") or "")
            kinds[f] = ("заглушка" if placeholder else "не сверено" if check == "unverified"
                        else str(sev or ""))
            labels[f] = str(p.get("label") or f)
            values[f] = view[f]
            view[f] = ""
    view["hidden"] = hidden
    view["hidden_kind"], view["hidden_label"], view["hidden_value"] = kinds, labels, values
    view["blockers"] = [re.sub(r"\s+", " ", f"{p.get('label', '')} {p.get('value', '')}: "
                                              f"{p.get('reason', '')}").strip()
                        for p in problems if p.get("blocking")]
    return view


# те же слова, что у программы ПЭК / инвентаризации выбросов / заявки НВОС /
# ПНООЛР / инвентаризации отходов (air_inventory._HIDDEN_WORDS, ПЛ-215–218)
_HIDDEN_WORDS = {"чужое": "чужое значение (документ другого лица)",
                 "расходится": "расходится с выпиской НВОС / карточкой реквизитов",
                 "не сверено": "не сверено с выпиской / документом организации",
                 "заглушка": "заглушка вместо значения"}


def hidden_requisites_gap(view: dict) -> str:
    """Строка gaps() о реквизитах, которые письмо печатает прочерком
    (requisite_view; ПЛ-220): «реквизиты организации в документе не
    напечатаны (прочерк): ИНН — не сверено с выпиской / документом
    организации (в карточке 7813675404) — …». Пусто — всё печатается как в
    карточке. Сами записи стража (причина, документ) — свои строки gaps()."""
    parts = []
    for field, kind in (view.get("hidden_kind") or {}).items():
        label = (view.get("hidden_label") or {}).get(field) or field
        value = (view.get("hidden_value") or {}).get(field, "")
        parts.append(f"{label} — {_HIDDEN_WORDS.get(kind, kind)}"
                     + (f" (в карточке {value})" if value and kind != "заглушка" else ""))
    if not parts:
        return ""
    return ("реквизиты организации в документе не напечатаны (прочерк): " + "; ".join(parts)
            + " — подтвердите значения документом организации (выписка НВОС с реквизитами "
              "заявителя, карточка реквизитов, выписка ЕГРЮЛ) либо исправьте карточку организации")


def head_title(ctx: ReportContext) -> str:
    """Должность подписанта по данным (org_guard.head_title_for: у ИП —
    «Индивидуальный предприниматель», «Генеральный директор» — по ОПФ
    хозяйственного общества или по документу); пусто — неизвестна."""
    try:
        from ecodoc.core import org_guard
        return str(org_guard.head_title_for(ctx) or "")
    except Exception:
        return str(getattr(ctx.organization, "head_title", "") or "")


def signer_fio(ctx: ReportContext, view: dict | None = None) -> str:
    """Фамилия и инициалы подписанта в именительном падеже (waste_passport.
    short_fio: «Зверева Евгения Николаевича» из «в лице …» договора → «Зверев
    Е.Н.»); у ИП без руководителя — из наименования; скрытое стражем ФИО и
    заглушка — пусто."""
    import copy
    org = ctx.organization
    view = requisite_view(ctx) if view is None else view
    hidden = view.get("hidden") or {}
    fio = "" if "director_name" in hidden else view.get("director_name", "")
    if not fio and getattr(org, "is_individual", False) and not ({"name", "short_name"} & set(hidden)):
        o2 = copy.copy(org)
        o2.director_name = ""
        fio = str(getattr(o2, "head_fio", "") or "")
    if not fio:
        return ""
    try:
        from ecodoc.development.waste_passport import short_fio
        return short_fio(fio) or fio
    except Exception:
        return fio


def executor(ctx: ReportContext) -> tuple[str, str]:
    """(исполнитель, его телефон) — ответственный за обращение с отходами /
    за ПЭК из базы (extra.pek.waste_responsible → pek.responsible →
    extra.waste_responsible: «инженер-эколог Иванов И.И.» или {position,
    name, phone}); руководитель исполнителем не подставляется (СР-ЗАЯВ Т6).
    («», «») — в базе нет."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    pek = extra.get("pek") if isinstance(extra.get("pek"), dict) else {}
    for r in (pek.get("waste_responsible"), pek.get("responsible"), extra.get("waste_responsible")):
        if isinstance(r, dict):
            who = " ".join(str(r.get(k) or "").strip() for k in ("position", "name")).strip()
            if who:
                return who, str(r.get("phone") or "").strip()
        elif str(r or "").strip():
            return re.sub(r"\s+", " ", str(r)).strip(), ""
    return "", ""


# ── документы к письму ───────────────────────────────────────────────────

def _norm_no(no) -> str:
    return re.sub(r"\s+", "", str(no or "")).lower()


def _protocol_key(lab: dict) -> tuple:
    """Один протокол — одна запись: номер без хвоста «-Отх»/«-ТОтх» (OCR и
    разные файлы пакета дают «N.26-8-Отх» и «N.26-8», «M.26-3-ТОтх» и
    «M.26-3-Отх») + биотест или состав; без номера — сама запись."""
    from ecodoc.parsers.protocol_tables import is_biotest_kind
    no = _norm_no(lab.get("protocol_no"))
    if not no:
        return ("id", id(lab))
    return (re.sub(r"[-–—]?т?отх$", "", no), bool(is_biotest_kind(str(lab.get("kind") or ""))))


def _lab_owner_ranks(ctx: ReportContext) -> dict[str, set[int]]:
    """Файл протоколов → ранги заказчиков его записей (customer_rank 0 — наша
    организация, 2 — другое лицо): у биотеста (-ТОтх) заказчик не читается —
    он тот же, что у протоколов состава из того же файла (В-006 п. 22)."""
    from ecodoc.core import waste_refdata as R
    from ecodoc.parsers.protocol_tables import src_file
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    out: dict[str, set[int]] = {}
    for lab in extra.get("lab_results") or []:
        if not isinstance(lab, dict):
            continue
        rank = R.customer_rank(lab, ctx.organization)
        f = src_file(lab.get("_src"))
        if rank != 1 and f:
            out.setdefault(f, set()).add(rank)
    return out


def protocols_for(ctx: ReportContext, items: list[dict]) -> dict[str, list[dict]]:
    """Протоколы, привязанные к отходам письма (waste_refdata.protocol_matches_
    waste — как в паспорте и инвентаризации): {"own": […], "foreign": […],
    "doubt": […]} — записи {lab, item, rank, conflict}. own — выписаны на нашу
    организацию (или биотест из файла её протоколов), foreign — на другое лицо
    (в письмо не идут, В-006 п. 22), doubt — заказчик не прочитан (в письмо
    идут с сомнением в gaps(), ЗА-20). Один протокол — одна запись
    (_protocol_key): из записей одного номера берётся своя, затем с
    сомнением, затем чужая; при равных — с датой."""
    from ecodoc.core import waste_refdata as R
    from ecodoc.parsers.protocol_tables import is_biotest_kind, src_file
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    labs = [lab for lab in (extra.get("lab_results") or []) if isinstance(lab, dict)]
    ranks = _lab_owner_ranks(ctx) if labs else {}
    out: dict[str, list[dict]] = {"own": [], "foreign": [], "doubt": []}
    best: dict[tuple, dict] = {}
    for it in items:
        code, name = it.get("fkko") or "", it.get("name") or ""
        for lab in labs:
            kind = str(lab.get("kind") or "")
            kinds = ("биотест", "токсик") if is_biotest_kind(kind) else None
            try:
                if not R.protocol_matches_waste(lab, code, name, kinds=kinds):
                    continue
            except Exception:
                continue
            rank = R.customer_rank(lab, ctx.organization)
            if rank == 1:
                file_ranks = ranks.get(src_file(lab.get("_src")) or "", set())
                if file_ranks == {0}:
                    rank = 0
                elif file_ranks == {2}:
                    rank = 2
            lab_code = re.sub(r"\D", "", str(lab.get("fkko") or ""))
            conflict = lab_code if (len(lab_code) == 11 and len(code) == 11 and lab_code != code) else ""
            rec = {"lab": lab, "item": it, "rank": rank, "conflict": conflict}
            key = _protocol_key(lab)
            cur = best.get(key)
            # при равном заказчике — запись без сомнения в номере (ocr_no_unsure,
            # PROT-1 / F:prot-9), затем с датой
            if cur is None or (rank, bool(lab.get("ocr_no_unsure")), not lab.get("date")) < (
                    cur["rank"], bool(cur["lab"].get("ocr_no_unsure")), not cur["lab"].get("date")):
                best[key] = rec                  # порядок ключей — по первому появлению
    for rec in best.values():
        out["own" if rec["rank"] == 0 else "foreign" if rec["rank"] == 2 else "doubt"].append(rec)
    return out


def biotests_for(ctx: ReportContext, item: dict) -> list[dict]:
    """Протоколы биотестирования отхода, которые можно приложить к письму:
    привязанные к нему (protocols_for) и выписанные на нашу организацию или с
    непрочитанным заказчиком (own + doubt; протокол другого лица — нет, В-006
    п. 22). Одинаково для строк ООС и перечня объекта: прежде у строки ООС
    проверки не было вовсе, и грунт V класса без биотеста уходил в письмо
    молча (ревью W2 № 2, СР-ЗАЯВ Т3 «грунт без биотеста»)."""
    from ecodoc.parsers.protocol_tables import is_biotest_kind
    prot = protocols_for(ctx, [item])
    return [r for r in prot["own"] + prot["doubt"]
            if is_biotest_kind(str(r["lab"].get("kind") or ""))]


def _protocol_kind_text(lab: dict) -> str:
    from ecodoc.parsers.protocol_tables import is_biotest_kind
    kind = str(lab.get("kind") or "")
    low = kind.lower()
    if is_biotest_kind(kind):
        return "протокола биотестирования"
    if "морф" in low:
        return "протокола исследования морфологического состава отхода"
    return "протокола исследования (КХА) состава отхода"


def _lab_no(lab: dict) -> str:
    """Номер записи протокола для пробелов письма: у записи с сомнением в
    номере (ocr_no_unsure) — как прочитан, с пометкой «[номер протокола
    прочитан нечётко — сверьте с протоколом]» (PROT-1); нет номера — «—»."""
    from ecodoc.development.waste_passport import UNSURE_NO_MARK, unsure_protocol_no
    no = unsure_protocol_no(lab) or str(lab.get("protocol_no") or "").strip()
    if lab.get("ocr_no_unsure"):
        return f"{no or '—'} [{UNSURE_NO_MARK}]"
    return no or "—"


def unsure_reasons(ctx: ReportContext, letter: dict) -> list[str]:
    """Причины черновика письма: протокол из приложений (свой или с
    непрочитанным заказчиком — protocols_for own + doubt), номер которого
    прочитан нечётко (ocr_no_unsure, П4-7 → PROT-1): «приложение письма —
    протокол биотестирования («<отход>»): номер протокола прочитан нечётко —
    сверьте с протоколом (OCR: № …; акт приёмки проб — № …)». Пусто — таких
    нет. Признак — флаг записи, а не буква в номере."""
    from ecodoc.development.waste_passport import unsure_no_reason
    from ecodoc.parsers.protocol_tables import is_biotest_kind
    prot = protocols_for(ctx, letter.get("items") or [])
    out: list[str] = []
    for rec in prot["own"] + prot["doubt"]:
        lab = rec["lab"]
        if not lab.get("ocr_no_unsure"):
            continue
        what = ("протокол биотестирования" if is_biotest_kind(str(lab.get("kind") or ""))
                else "протокол состава")
        line = unsure_no_reason(
            lab, f"приложение письма — {what} («{rec['item'].get('name') or rec['item'].get('fkko')}»)")
        if line not in out:
            out.append(line)
    return out


def _protocol_line(rec: dict) -> str:
    from ecodoc.development.waste_passport import protocol_ref
    lab, it = rec["lab"], rec["item"]
    # номер с сомнением (ocr_no_unsure) — как прочитан, с пометкой; письмо с
    # таким приложением — только ЧЕРНОВИК_ (PROT-1, unsure_reasons)
    ref = protocol_ref(lab)
    who = re.sub(r"\s+", " ", str(lab.get("lab") or "")).strip()
    text = f"Копия {_protocol_kind_text(lab)}" + (f" {ref}" if ref else "")
    if who:
        text += f" ({who})"
    return text + f" — «{it.get('name') or it.get('fkko')}»."


def _passport_rows(ctx: ReportContext) -> dict[str, dict]:
    """Строки перечня объекта (waste_inventory.collect) по коду: признаки
    паспорта (passport — загружен, passport_generated — сформирован программой)."""
    try:
        from ecodoc.development.waste_inventory import collect
        return {r["fkko"]: r for r in collect(ctx) if r.get("fkko")}
    except Exception:
        return {}


def nvos_extract_for(ctx: ReportContext, o) -> dict:
    """Выписка из реестра объектов НВОС объекта письма: extra.nvos_extracts[код]
    → extra.nvos_extract (если её коды — этот объект или кодов нет). Пусто —
    выписки в базе нет."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    code = _object_code(o)
    by_code = extra.get("nvos_extracts") if isinstance(extra.get("nvos_extracts"), dict) else {}
    rec = by_code.get(code) if code else None
    if isinstance(rec, dict) and rec.get("number"):
        return rec
    lead = extra.get("nvos_extract")
    if isinstance(lead, dict) and lead.get("number"):
        codes = [c for c in (lead.get("codes") or []) if c] if isinstance(lead.get("codes"), list) else []
        if (code and code in codes) or (not codes and len(SP.distinct_codes(ctx)) <= 1):
            return lead
    return {}


def attachments(ctx: ReportContext, letter: dict, o=None, passports: dict | None = None) -> list[str]:
    """Приложения письма — только документы его отходов: паспорта I–IV класса,
    свои протоколы (protocols_for: own + doubt), выписка из реестра НВОС,
    выписка из раздела ООС (объёмы по ООС). Без документов — пусто (отметки о
    приложениях в письме нет)."""
    o = _main_object(ctx) if o is None else o
    items = letter["items"]
    rows = _passport_rows(ctx) if passports is None else passports
    out: list[str] = []
    for it in items:
        if it.get("hazard") not in (1, 2, 3, 4):
            continue
        r = rows.get(it.get("fkko") or "") or {}
        if r.get("passport") or r.get("passport_generated") or it.get("passport"):
            out.append(f"Копия паспорта отхода I–IV класса опасности «{it.get('name') or it['fkko']}» "
                       f"(код по ФККО {_fkko(it['fkko'])}).")
    prot = protocols_for(ctx, items)
    for rec in prot["own"] + prot["doubt"]:
        out.append(_protocol_line(rec))
    ex = nvos_extract_for(ctx, o)
    if ex:
        code = _object_code(o) or next(iter(ex.get("codes") or []), "")
        out.append("Копия выписки из государственного реестра объектов, оказывающих негативное "
                   f"воздействие на окружающую среду, № {ex['number']}"
                   + (f" от {ex['date']}" if ex.get("date") else "")
                   + (f" (код объекта {code})" if code else "") + ".")
    if items and all(i.get("source") == "ООС" for i in items):
        extra = ctx.extra if isinstance(ctx.extra, dict) else {}
        cipher = str(extra.get("oos_cipher") or "").strip()
        stage = next((i.get("stage") for i in items if i.get("stage")), "")
        what = {"строительство": " строительства", "эксплуатация": " при эксплуатации"}.get(stage, "")
        out.append("Выписка из раздела «Перечень мероприятий по охране окружающей среды» "
                   "проектной документации" + (f" ({cipher})" if cipher else "")
                   + f" — расчёт объёмов образования отходов{what}.")
    return out


def _fkko(code: str) -> str:
    from ecodoc.core import docx_base
    return docx_base.fkko_fmt(code) if code else NA


def _roman(cls) -> str:
    from ecodoc.core import fkko
    try:
        return fkko.roman(cls) or ""
    except Exception:
        return ""


def _act_when(a) -> str:
    """«за 2 квартал 2026 г.» / «от 15.08.2026» — период акта для справки."""
    from ecodoc.core.waste_agg import act_period
    raw = str(a.date or "").strip()
    if re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}", raw):
        return f"от {raw}"
    y, q, m = act_period(a)
    months = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август",
              "сентябрь", "октябрь", "ноябрь", "декабрь")
    if y and q:
        return f"за {q} квартал {y} г."
    if y and m:
        return f"за {months[m - 1]} {y} г."
    if y:
        return f"за {y} г."
    return ""


def _split_by_year(ctx: ReportContext, acts: list) -> tuple[list, list]:
    """(акты отчётного года, акты без года) — тем же отбором по году, что
    движение отходов (core/waste_agg.act_year_quarter: явные поля периода,
    иначе разбор даты). Акты других лет не входят ни туда, ни сюда. Без
    отчётного года (ctx.period.year пуст) — все акты, как waste_agg._in_period:
    сравнивать не с чем, о годе — свой пробел gaps()."""
    from ecodoc.core.waste_agg import act_year_quarter
    year = int(getattr(ctx.period, "year", 0) or 0)
    if not year:
        return list(acts), []
    dated, undated = [], []
    for a in acts:
        ay = act_year_quarter(a)[0]
        if ay is None:
            undated.append(a)
        elif int(ay) == year:
            dated.append(a)
    return dated, undated


def _fact_lines(ctx: ReportContext, letter: dict, *,
                undated: bool = False) -> list[tuple[dict, float, list]]:
    """[(отход, т по актам этому получателю за отчётный год, акты)] — факт
    передачи по письму (Х-67 п. 1, ПЛ-219: прежде суммировались все акты
    получателю за все годы — акт 2025 г. входил в «передано больше норматива»
    письма за 2026 г.). undated=True — то же по актам без года (в сумму года
    они не входят: год передачи не известен — отдельная строка «без даты»)."""
    out = []
    if not letter.get("receiver"):
        return out
    for it in letter["items"]:
        year_acts, no_year = _split_by_year(ctx, _acts_for(ctx, it, letter["receiver"]))
        acts = no_year if undated else year_acts
        mass = sum((_dec(a.mass) or Decimal(0) for a in acts), Decimal(0))
        if acts and mass:
            out.append((it, float(mass), acts))
    return out


def over_norm(ctx: ReportContext, letter: dict) -> list[str]:
    """Факт передачи этому получателю по актам больше норматива ООС в письме:
    ««Грунт…»: по акту за 2 квартал 2026 г. (код в акте 8 11 111 12 49 5)
    передано 350 т — больше норматива ООС 179,2 т; …». Это вопрос к
    пользователю (В-006 п. 11: база = акт, расхождение подсвечивать) —
    только в gaps() и пометкой в черновике; в чистовике письма факта нет:
    прежняя строка «Справочно: … передано 350 т» под таблицей 179,2 т
    раскрывала стороннему оператору превышение норматива и противоречила
    самому запросу, а в эталоне/ИСТОЧНИК.txt её нет (ревью W2 № 5).

    Факт — по актам ОТЧЁТНОГО года (_fact_lines, отбор по году как в
    движении отходов; Х-67 п. 1, ПЛ-219): акты других лет в сумму не входят.
    Акт без года в сумму тоже не входит (год передачи не известен) — о нём
    отдельная строка «…: без даты: по акту … передано N т …» у каждой позиции
    ООС с нормативом, чтобы масса не пропала молча."""
    out = []
    year = int(getattr(ctx.period, "year", 0) or 0)

    def ref_of(it: dict, acts: list, with_when: bool = True) -> str:
        when = "; ".join(dict.fromkeys(w for w in (_act_when(a) for a in acts) if w)) \
            if with_when else ""
        codes = list(dict.fromkeys(
            c for c in (re.sub(r"\D", "", a.fkko_code or "") for a in acts) if c and c != it["fkko"]))
        word = "акту" if len(acts) == 1 else "актам"
        return f"по {word}" + (f" {when}" if when else "") + (
            f" (код в акте {', '.join(_fkko(c) for c in codes)})" if codes else "")

    def has_norm(it: dict) -> bool:
        return it.get("source") == "ООС" and bool(it.get("t"))

    in_year: dict[int, float] = {}
    for it, mass, acts in _fact_lines(ctx, letter):
        in_year[id(it)] = mass
        if not has_norm(it) or mass <= float(it["t"]) + 1e-9:
            continue
        out.append(f"«{it.get('name') or it.get('fkko')}»: {ref_of(it, acts)} передано "
                   f"{_f(mass)} т — больше норматива ООС {_f(it['t'])} т; в письме — норматив "
                   f"ООС, проверьте объём")
    for it, mass, acts in _fact_lines(ctx, letter, undated=True):
        if not has_norm(it):
            continue
        # сумма с актами года — то же число, что факт перечня отходов и движение
        # (там акт без года учтён в отчётном году, waste_inventory.fact_year)
        dated = in_year.get(id(it), 0.0)
        total = (f"вместе с актами {year} г. — {_f(Decimal(str(dated)) + Decimal(str(mass)))} т "
                 f"при нормативе ООС {_f(it['t'])} т" if dated else
                 f"норматив ООС {_f(it['t'])} т")
        out.append(f"«{it.get('name') or it.get('fkko')}»: без даты: {ref_of(it, acts, False)} "
                   f"получателю «{letter['receiver']}» передано {_f(mass)} т — год передачи не "
                   f"известен, в сумму за {year} г. не входит ({total}); укажите дату или "
                   f"период акта")
    return out


# ── пробелы ──────────────────────────────────────────────────────────────

def _letter_gaps(ctx: ReportContext, letter: dict, *, many: bool) -> list[str]:
    """Пробелы и замечания одного письма."""
    from ecodoc.core import waste_refdata as R
    out: list[str] = []
    rec, src = letter["receiver"], letter["receiver_source"]
    names = "; ".join(f"«{i.get('name') or i.get('fkko')}»" for i in letter["items"])
    if not rec and letter.get("role"):
        # получатель по документам — роль без наименования (role_only): адресат
        # письма — организация, а не роль (N-10)
        who = "адресат задан" if src == "задан" else "получатель указан"
        out.append((f"{names}: " if names else "")
                   + f"{who} ролью «{letter['role']}» без наименования организации — "
                     f"письмо выпущено без адресата; укажите организацию регионального оператора "
                     f"(поле «Адресат», вкладка ОТХОДЫ)")
    elif not rec:
        if many:
            # у завода без ООС о сносках ООС не говорим (ревью W2 № 4)
            where = ("нет сноски ООС к графе «Цели накопления», акта или получателя" if any(
                i.get("source") == "ООС" for i in letter["items"]) else "нет акта или получателя")
            out.append(f"{names}: получатель не определён — {where} этого отхода; письмо "
                       f"выпущено без адресата — укажите получателя (поле «Адресат», "
                       f"вкладка ОТХОДЫ)")
    elif src == "акт":
        out.append(f"адресат не задан — подставлен фактический приёмщик по актам «{rec}»; "
                   f"укажите получателя ТУ (поле «Адресат»), если письмо другому оператору")
    if rec and not letter.get("license"):
        out.append(f"нет реквизитов лицензии получателя «{rec}» — укажите в акте/"
                   f"получателях (вкладка ОТХОДЫ), иначе в письме просим сообщить их")
    for it, cands in letter.get("conflicts") or []:
        oos = [c["name"] for c in cands if "ООС" in c["sources"]]
        acts = [c["name"] for c in cands if "ООС" not in c["sources"]]
        by = "; ".join(x for x in (
            ("по ООС — " + ", ".join(f"«{n}»" for n in oos)) if oos else "",
            ("по актам — " + ", ".join(f"«{n}»" for n in acts)) if acts else "") if x)
        out.append(f"«{it.get('name') or it.get('fkko')}»: получатели расходятся ({by}); письмо "
                   f"адресовано «{cands[0]['name']}»"
                   + ("" if oos else " (по последнему акту)")
                   + " — проверьте, кому направлять запрос")
    out.extend(over_norm(ctx, letter))
    prot = protocols_for(ctx, letter["items"])
    # номер записи с сомнением (ocr_no_unsure) — как прочитан, с пометкой (PROT-1)
    for r in prot["foreign"]:
        lab = r["lab"]
        who = R.customer_label(lab) or "заказчик не наша организация"
        out.append(f"протокол № {_lab_no(lab)} («{r['item'].get('name')}») выписан "
                   f"на другое лицо — {who}: в приложения не включён")
    for r in prot["doubt"]:
        doubt = R.customer_doubt(r["lab"], ctx.organization) or \
            f"заказчик протокола № {_lab_no(r['lab'])} не прочитан — проверьте"
        out.append(f"приложение письма: {doubt}")
    for r in prot["own"] + prot["doubt"]:
        if r["conflict"]:
            out.append(f"протокол № {_lab_no(r['lab'])}: код в протоколе "
                       f"{_fkko(r['conflict'])} отличается от кода в перечне "
                       f"{_fkko(r['item'].get('fkko'))} — сверьте код")
    # протокол из приложений с сомнением в номере — письмо только ЧЕРНОВИК_
    for why in unsure_reasons(ctx, letter):
        out.append(f"{why} — письмо выпущено как {DRAFT_PREFIX}")
    return out


def gaps(ctx: ReportContext, receiver: str = "", stage: str = "строительство") -> list[str]:
    """Чего не хватает для полноценного письма-запроса ТУ (и замечания по
    данным: расхождение получателей, факт по актам больше норматива, протокол
    другого лица). Непустой список — в GUI письмо выходит черновиком
    (docx_base.devdoc), поэтому здесь только то, что пользователь может
    закрыть данными: требования стройки (нормативы стадии строительства из
    ООС) — только у стройки по стадии площадки (is_construction), а не по
    аргументу stage, который GUI шлёт всегда «строительство»: у завода и
    котельной без ООС объёмы по данным учёта — не пробел (ревью W2 № 4,
    ОБЩ-4). Исключения по правилу (ТКО, отходы без получателя вне группы
    грунтов) — excluded(), не пробел. Реквизит «не сверен» без блокировки
    (режим стража по умолчанию, В-043) — не пробел, а напоминание: notes()."""
    org = ctx.organization
    out: list[str] = []
    items = wastes_for_tu(ctx, stage)
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    oos_rows = [x for x in (extra.get("oos_wastes") or []) if isinstance(x, dict) and x.get("fkko")]
    construction = is_construction(ctx)
    if not items:
        out.append("перечень отходов пуст — " + (
            "загрузите раздел ООС (таблица отходов стадии строительства) или "
            "справки-акты по грунтам/отходам строительства" if construction else
            "загрузите справки-акты на отходы или заполните перечень отходов объекта "
            "(вкладка ОТХОДЫ)"))
    elif construction and not oos_rows:
        out.append("нет нормативов стадии строительства из раздела ООС — перечень и "
                   "объёмы взяты по актам/движению объекта; загрузите ООС, чтобы в "
                   "письме были проектные объёмы (м³ и т)")
    elif construction and not any(str(x.get("stage") or "").strip().lower() == STAGE_BUILD
                                  for x in oos_rows):
        out.append(f"в ООС нет таблицы отходов стадии «{STAGE_BUILD}» — "
                   + ("взяты отходы другой стадии" if all(i.get("source") == "ООС" for i in items)
                      else "перечень взят по данным учёта объекта"))
    if any(i.get("source") == "объект" for i in items):
        # перечень письма — по записям движения объекта (collect): записи-дубли
        # одного кода массу не удваивают, но пробел «объедините записи» — теми
        # же словами, что у форм отчётности (ЗП-10)
        from ecodoc.development.waste_inventory import same_code_gaps
        out.extend(same_code_gaps(ctx))
    lets = letters(ctx, receiver, stage) if items else []
    # письма без адресата только с получателем-ролью — своя строка в _letter_gaps
    if not ((receiver or "").strip() and not role_only(receiver)) \
            and not any(lt["receiver"] for lt in lets) \
            and not (lets and all(lt.get("role") for lt in lets)):
        out.append("не указан адресат письма (оператор объекта приёма грунтов/"
                   "отходов: полигон, карьер рекультивации, площадка переработки) "
                   "— передайте receiver в запросе или укажите приёмщика в актах"
                   + (" (сноске ООС)" if oos_rows else ""))
    for lt in lets:
        out.extend(_letter_gaps(ctx, lt, many=any(x["receiver"] for x in lets)))
    passports = _passport_rows(ctx) if items else {}
    # отходы писем (адресат задан — только вошедшие в его письмо)
    for it in [i for lt in lets for i in lt["items"]]:
        label = it["name"] or it["fkko"]
        what = "грунт" if str(it.get("fkko") or "").startswith("81") else "отходы"
        if not it.get("m3") and not it.get("t"):
            out.append(f"{label}: нет ни объёма (м³), ни массы (т) — укажите в "
                       + ("ООС/актах" if it.get("source") == "ООС" else "актах/перечне отходов"))
        elif not it.get("m3"):
            out.append(f"{label}: нет объёма в м³ (нет плотности) — операторы принимают "
                       f"{what} по объёму")
        elif not it.get("t"):
            out.append(f"{label}: нет массы в т (нет плотности)")
        r = passports.get(it["fkko"]) or {}
        if it["hazard"] in (1, 2, 3, 4):
            if not (r.get("passport") or r.get("passport_generated") or it.get("passport")):
                out.append(f"{label}: нет паспорта отхода (I–IV класс) — приложение к письму")
            elif r.get("passport_generated") and not r.get("passport"):
                out.append(f"{label}: паспорт сформирован программой ({r['passport_generated']}) "
                           f"— к письму приложите утверждённый")
        # V класс — и у строки ООС, и у перечня объекта: свой (или с непрочитанным
        # заказчиком) протокол биотестирования, привязанный к отходу (ревью W2 № 2)
        if it["hazard"] == 5 and not biotests_for(ctx, it):
            out.append(f"{label}: V класс не подтверждён протоколом биотестирования — "
                       f"операторы требуют его для приёма "
                       f"{'грунта' if what == 'грунт' else 'отходов V класса'}")
    # бланк и подписант: реквизиты — через стража (чужое / расходится / заглушки)
    problems = _org_problems(ctx)
    if not (org.name or org.short_name):
        out.append("не указано наименование организации-отправителя")
    if not org.inn:
        out.append("не указан ИНН организации (бланк письма)")
    if not org.address:
        out.append("не указан адрес организации (бланк письма)")
    if not (org.phone or org.email):
        out.append("не указаны телефон/e-mail организации (бланк письма)")
    if not (org.director_name or getattr(org, "head_fio", "")):
        out.append("не указан руководитель (подписант письма)")
    else:
        # ФИО в карточке в родительном падеже, а именительный падеж фамилии по
        # форме однозначно не определяется («Сорока Ивана Петровича», «Толстого
        # Льва Николаевича»): в подписи — как в карточке, не молча (Х-11;
        # waste_passport.fio_case_gap). Однозначный перевод («Зверева» →
        # «Зверев Е.Н.») пробелом письма не считается — письмо остаётся готовым
        try:
            from ecodoc.development.waste_passport import fio_case_gap
            # скрытое стражем ФИО в подпись не идёт (requisite_view) — и пробела нет
            fio_gap = fio_case_gap(requisite_view(ctx, problems).get("director_name", ""),
                                   "в подписи письма")
        except Exception:
            fio_gap = ""
        if "проверьте падеж ФИО" in fio_gap:
            out.append(fio_gap)
    if not head_title(ctx):
        out.append("не определена должность подписанта (ОПФ наименования её не даёт, в "
                   "документах её нет) — в подписи «Руководитель»; укажите должность в карточке")
    own = {"name", "inn", "address", "director_name"}
    from ecodoc.core import org_guard
    for p in problems:
        if p.get("severity") == "пусто" and p.get("check") == "empty" and p.get("field") in own:
            continue                         # сказано своей строкой выше
        if org_guard.is_reminder(p):
            # «не сверено» без блокировки (режим по умолчанию, В-043) — не
            # пробел, а напоминание: notes(ctx); в режиме 'draft' запись
            # блокирующая и остаётся здесь
            continue
        head = (f"{p.get('label', '')} {p.get('value', '')}".strip()
                if p.get("severity") != "пусто" else str(p.get("label", "")))
        out.append(f"реквизиты организации: {head} — {p.get('severity')}: {p.get('reason')}")
    # что из этого письмо печатает прочерком — одной строкой, как программа ПЭК
    # и соседние генераторы (ПЛ-220, Х-87 п. 2)
    dash = hidden_requisites_gap(requisite_view(ctx, problems))
    if dash:
        out.append(dash)
    if not executor(ctx)[0]:
        # место ввода — словами окна (H-R6, ЗП-9): своего поля у ответственного
        # нет — данные площадки в «Расширенно: все поля в формате JSON»
        out.append("не указан исполнитель письма — ответственный за обращение с отходами / "
                   "ПЭК (данные площадки, вкладка ОБЪЕКТ → «Расширенно: все поля в формате "
                   "JSON»); руководитель исполнителем не подставляется")
    o, _, site_notes = SP.document_site(ctx)
    out.extend(site_notes)
    if not o:
        out.append("не задан объект НВОС (код формата NN-NNNN-NNNNNN-Б)")
    elif object_name(o, ctx).startswith("[требуется"):
        out.append("не указано наименование объекта, на котором образуются отходы")
    if not object_address(ctx, o):
        out.append("не указан адрес объекта (площадки), откуда вывозятся отходы")
    if not ctx.period.year:
        out.append("не указан год — планируемый период передачи отходов")
    return list(dict.fromkeys(out))


def notes(ctx: ReportContext) -> list[str]:
    """Напоминания к письму-запросу ТУ, которые документ черновиком не
    делают (В-043, умолчание «чистовик с напоминанием «не сверено»»):
    реквизит бланка не удалось сверить с документом-источником (запись стража
    check = 'unverified', blocking False — org_guard.reminder_lines). В gaps()
    такие строки не входят; окно показывает их отдельно (docx_base.devdoc(…,
    notes=…) → ответ 'notes'). В режиме org_guard.unverified_mode = 'draft'
    запись блокирующая — она в gaps(), письмо — ЧЕРНОВИК_, здесь её нет."""
    from ecodoc.core import org_guard
    out = list(org_guard.reminder_lines(_org_problems(ctx)))
    out += density_notes(ctx)
    return list(dict.fromkeys(out))


#: источник плотности строки перечня — строка состава паспорта отхода
#: (waste_inventory.collect: density_src)
PASSPORT_DENSITY_SRC = "паспорт отхода"


def density_notes(ctx: ReportContext, stage: str = "строительство") -> list[str]:
    """Справки об объёме, посчитанном по насыпной плотности из паспорта
    отхода (density_src «паспорт отхода»; ЗП-10): «объём «<отход>» рассчитан
    по насыпной плотности из паспорта отхода (1,2 т/м³) — сверьте с
    актами/проектом»; единица плотности в паспорте не указана — с пометкой.
    Объём в письме остаётся (данные лаборатории), но не без источника."""
    from ecodoc.development.waste_inventory import fmt_num
    out: list[str] = []
    for it in wastes_for_tu(ctx, stage):
        if it.get("density_src") != PASSPORT_DENSITY_SRC or not it.get("m3"):
            continue
        note = str(it.get("density_note") or "").strip()
        out.append(f"объём «{it.get('name') or _fkko(it.get('fkko') or '')}» рассчитан по насыпной "
                   f"плотности из паспорта отхода ({fmt_num(it.get('density'))} т/м³"
                   + (f"; {note}" if note else "") + ") — сверьте с актами/проектом")
    return out


# ── документ ─────────────────────────────────────────────────────────────

def _hr(paragraph) -> None:
    """Нижняя линия под шапкой бланка."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    p_pr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "8"), ("w:space", "1"), ("w:color", "000000")):
        bottom.set(qn(k), v)
    borders.append(bottom)
    p_pr.append(borders)


def _para(doc, text: str, *, bold: bool = False, align: str = "", size: float | None = None):
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Pt
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = bold
    if size:
        run.font.size = Pt(size)
    if align:
        p.alignment = {"center": AL.CENTER, "right": AL.RIGHT, "justify": AL.JUSTIFY,
                       "left": AL.LEFT}[align]
    return p


def _table(doc, header: list[str], rows: list[list[str]], widths_cm: list[float],
           font_size: float = 9, empty_text: str = NA):
    """Таблица «Table Grid» с жирной шапкой; пустая — одной строкой."""
    from docx.shared import Cm, Pt
    table = doc.add_table(rows=1, cols=len(header))
    table.style = "Table Grid"

    def fill(cell, text, bold=False):
        cell.text = ""
        run = cell.paragraphs[0].add_run(str(text))
        run.bold = bold
        run.font.size = Pt(font_size)

    for i, text in enumerate(header):
        fill(table.rows[0].cells[i], text, bold=True)
    for r in rows:
        cells = table.add_row().cells
        for i, text in enumerate(r):
            fill(cells[i], NA if text in (None, "") else text)
    if not rows:
        cells = table.add_row().cells
        merged = cells[0].merge(cells[-1]) if len(cells) > 1 else cells[0]
        fill(merged, empty_text)
    table.autofit = False
    for row in table.rows:
        for cell, w in zip(row.cells, widths_cm):
            cell.width = Cm(w)
    doc.add_paragraph()
    return table


def _letterhead(doc, ctx: ReportContext, view: dict) -> None:
    """Бланк: наименование (+ краткое), адрес, ИНН/КПП/ОГРН, тел./e-mail, линия.
    Значение, скрытое стражем (чужое / расходится), — прочерк (К1)."""
    org = ctx.organization
    hidden = view.get("hidden") or {}

    def val(field: str) -> str:
        if view.get(field):
            return view[field]
        return NA if field in hidden else ""

    name = view.get("name") or view.get("short_name") or (NA if {"name", "short_name"} & set(hidden) else "")
    _para(doc, name, bold=True, align="center", size=14)
    short = view.get("short_name")
    if short and view.get("name") and short != view.get("name"):
        _para(doc, f"({short})", align="center", size=11)
    lines = []
    if val("address"):
        lines.append(val("address"))
    ids = []
    if val("inn"):
        ids.append(f"ИНН {val('inn')}")
    if val("kpp") and not getattr(org, "is_individual", False):
        ids.append(f"КПП {val('kpp')}")
    if val("ogrn"):
        ids.append(f"ОГРН{'ИП' if getattr(org, 'is_individual', False) else ''} {val('ogrn')}")
    if ids:
        lines.append(", ".join(ids))
    contacts = []
    if val("phone"):
        contacts.append(f"тел. {val('phone')}")
    if val("email"):
        contacts.append(f"e-mail: {val('email')}")
    if contacts:
        lines.append(", ".join(contacts))
    last = None
    for line in lines:
        last = _para(doc, line, align="center", size=10)
    if last is None:
        last = doc.add_paragraph()
    _hr(last)


def _addressee(doc, ctx: ReportContext, letter: dict, year: int, draft: bool) -> None:
    """Дата/№ слева, адресат справа (таблица без границ)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Cm, Pt
    head = doc.add_table(rows=1, cols=2)
    head.autofit = False
    left, right = head.rows[0].cells
    left.width, right.width = Cm(8), Cm(8.5)
    left.text = ""
    p = left.paragraphs[0]
    p.add_run(f"«___» __________ {year} г.  № ______").font.size = Pt(11)
    p2 = left.add_paragraph()
    p2.add_run("На № ________ от __________").font.size = Pt(11)
    right.text = ""
    rp = right.paragraphs[0]
    rp.alignment = AL.LEFT
    rp.add_run("Руководителю\n").font.size = Pt(11)
    rec = letter.get("receiver") or (UNKNOWN_RECEIVER if draft else NA)
    r2 = rp.add_run(rec)
    r2.bold = bool(letter.get("receiver"))
    r2.font.size = Pt(11)
    doc.add_paragraph()


def _activity_text(ctx: ReportContext, view: dict, o, construction: bool, draft: bool) -> str:
    """Кто и что делает на объекте: у стройки — работы по строительству (по
    РНС), иначе — хозяйственная деятельность (ОБЩ-4); код — только при коде."""
    who = view.get("short_name") or view.get("name") or "Организация"
    inn = view.get("inn")
    who += f" (ИНН {inn})" if inn else ""
    name = object_name(o, ctx)
    place = f"на объекте «{name}»" if (draft or not name.startswith("[требуется")) else "на объекте"
    works, permit = _permit(ctx, o) if construction else ("", "")
    if construction:
        what = {"строительство": "работы по строительству",
                "реконструкция": "работы по реконструкции"}.get(works, "строительные работы")
        text = f"{who} выполняет {what} {place}" + (f" ({permit})" if permit else "")
    else:
        text = f"{who} осуществляет хозяйственную деятельность {place}"
    addr = object_address(ctx, o)
    if addr:
        text += f", расположенном по адресу: {addr}"
    elif draft:
        text += ", расположенном по адресу: [требуется: адрес объекта]"
    code = _object_code(o)
    if code:
        text += f" (код объекта НВОС {code})"
    return text + "."


def _items_intro(ctx: ReportContext, letter: dict, construction: bool, year: int) -> str:
    """Вводная к таблице: у стройки — «в ходе строительных работ» (объёмы ООС
    — на период строительства), иначе — «в процессе деятельности» / «по
    расчёту раздела ООС (стадия …)»: стадия текста — по площадке (ОБЩ-4)."""
    items = letter["items"]
    what = _subject_nom(items)
    one = what == "грунт"
    verb, which, due = (("образуется", "следующий", "подлежащий") if one else
                        ("образуются", "следующие", "подлежащие"))
    from_oos = bool(items) and all(i.get("source") == "ООС" for i in items)
    stage = next((i.get("stage") for i in items if i.get("stage")), "") if from_oos else ""
    build_text = construction and (not from_oos or stage in ("", STAGE_BUILD))
    if build_text:
        if from_oos:
            return (f"В ходе строительных работ {verb} {which} {what}, {due} вывозу "
                    f"(объёмы — по расчёту раздела ООС проектной документации на период "
                    f"строительства):")
        return (f"В ходе строительных работ {verb} {which} {what}, {due} вывозу"
                + (f" в {year} году:" if year else ":"))
    if from_oos:
        st = {"строительство": " (стадия строительства)",
              "эксплуатация": " (стадия эксплуатации)"}.get(stage, "")
        return (f"По расчёту раздела ООС проектной документации{st} на объекте {verb} "
                f"{which} {what}:")
    return (f"В процессе деятельности {verb} {which} {what}, {due} передаче"
            + (f" в {year} году:" if year else ":"))


def _write_letter(doc, ctx: ReportContext, letter: dict, view: dict, *, o, year: int,
                  construction: bool, purpose: str, draft: bool, passports: dict) -> None:
    items = letter["items"]
    _letterhead(doc, ctx, view)
    from ecodoc.core import refdata
    _addressee(doc, ctx, letter, year or refdata.today().year, draft)   # «сегодня» программы

    # ── заголовок к тексту ───────────────────────────────────────────────
    _para(doc, heading_text(items), bold=True)

    # ── текст ────────────────────────────────────────────────────────────
    _para(doc, _activity_text(ctx, view, o, construction, draft) + " "
          + _items_intro(ctx, letter, construction, year), align="justify")
    rows = []
    for i, it in enumerate(items, start=1):
        rows.append([str(i), it["name"] or NA, _fkko(it["fkko"]),
                     _roman(it["hazard"]) or "не определён",
                     _f(it["m3"]) if it.get("m3") else NA,
                     _f(it["t"]) if it.get("t") else NA,
                     it.get("handling") or "передача на объект приёма"])
    _table(doc, ["№", "Наименование отхода по ФККО", "Код ФККО", "Класс опасности",
                 "Объём, м³", "Масса, т", "Планируемое обращение"],
           rows, [0.8, 6, 2.6, 1.6, 1.7, 1.7, 3.6], font_size=9,
           empty_text=("[требуется: перечень отходов — раздел ООС (стадия строительства) "
                       "или справки-акты]" if draft else NA))
    if items:
        def total(key: str):
            if not all(it.get(key) for it in items):
                return None
            return sum((Decimal(str(it[key])) for it in items), Decimal(0))
        m3, t = total("m3"), total("t")
        from_oos = all(i.get("source") == "ООС" for i in items)
        _para(doc, f"Итого: {_f(m3) if m3 else NA} м³ / {_f(t) if t else NA} т"
              + (" (по расчёту раздела ООС проектной документации)." if from_oos else
                 " (по данным учёта отходов объекта)."))
    # факт по актам больше норматива ООС — вопрос к пользователю (gaps), а не
    # сведения для оператора: в чистовике его нет, в черновике — пометка
    # (ревью W2 № 5; прежняя строка «Справочно: … передано 350 т» удалена)
    if draft:
        for note in over_norm(ctx, letter):
            _para(doc, f"[требуется: {note}]", align="justify")

    soil = _kinds(items)[0]
    subject = _subject_gen(items).replace(" строительства", "")
    subject = "указанного грунта" if subject == "грунта" else f"указанных {subject}"
    _para(doc, (
        "В соответствии со ст. 11, 14 и 19 Федерального закона от 24.06.1998 "
        "№ 89-ФЗ «Об отходах производства и потребления» просим выдать "
        f"технические условия на приём {subject} на "
        "эксплуатируемый Вами объект"
        + (f" для {purpose.strip()}" if purpose and purpose.strip() else "")
        + " с указанием:"), align="justify")
    for line in [
        "возможности приёма и предельного объёма по каждому виду отхода"
        + (" (грунта);" if soil else ";"),
        "требований к качеству (класс опасности, подтверждение протоколами "
        "биотестирования и КХА, паспортами отходов I–IV классов, отсутствие "
        "включений);",
        "требований к транспортированию, режима и графика завоза, оформления "
        "сопроводительных документов (талоны, акты приёма-передачи);",
        "реквизитов лицензии на деятельность по обращению с отходами и объекта "
        "(№ в ГРОРО" + (" либо проект рекультивации / технические условия на "
                        "использование грунта);" if soil else ");"),
        "стоимости приёма и порядка заключения договора.",
    ]:
        _para(doc, "– " + line, align="justify")
    if letter.get("receiver") and letter.get("license"):
        lic = str(letter["license"]).strip()
        # «1303 от 15 февраля 2021» (сноска 4 ООС: «лиц. №1303 от …») — с «№»
        lic = f"№ {lic}" if lic[:1].isdigit() and "№" not in lic else lic
        _para(doc, f"По имеющимся у нас сведениям, деятельность осуществляется на основании "
                   f"лицензии {lic}; просим подтвердить актуальность её "
                   f"реквизитов.", align="justify")

    # ── приложения: только документы отходов этого письма (Т3) ───────────
    apps = attachments(ctx, letter, o, passports)
    if apps:
        _para(doc, "Приложения:", bold=True)
        for i, a in enumerate(apps, start=1):
            _para(doc, f"{i}. {a}", align="justify")

    # ── подпись, исполнитель ─────────────────────────────────────────────
    doc.add_paragraph()
    title = head_title(ctx) or "Руководитель"
    fio = signer_fio(ctx, view)
    _para(doc, f"{title}\t\t_____________\t{fio or '________________'}")
    who, phone = executor(ctx)
    phone = phone or view.get("phone") or ""
    if who:
        doc.add_paragraph()
        _para(doc, "Исп.: " + who + (f", тел. {phone}" if phone else "")
              + (f", {view['email']}" if view.get("email") else ""), size=10)
    elif draft:
        doc.add_paragraph()
        _para(doc, "Исп.: [требуется: исполнитель — ответственный за обращение с отходами / "
                   "ПЭК, не руководитель]", size=10)


def generate(ctx: ReportContext, out_path: str | Path,
             receiver: str = "", purpose: str = "",
             stage: str = "строительство", draft: bool | None = None) -> Path:
    """Письмо(а)-запрос ТУ (.docx) на бланке организации, А4: по одному письму
    на получателя (letters), каждое с новой страницы. draft=None →
    extra['tu_waste']['draft'] (по умолчанию False): пометки «[требуется: …]»
    и «[получатель не определён]» — только в черновике, в чистовике — прочерк,
    пропуски называет gaps() (Ф1). Чистовик при реквизитах, которые страж
    org_guard не пропускает (чужое / расходится с выпиской или карточкой), и
    при протоколе в приложениях с сомнением в номере (ocr_no_unsure —
    unsure_reasons, PROT-1) сохраняется как ЧЕРНОВИК_<имя> со штампом первой
    строкой (К1); путь возвращается фактический."""
    from ecodoc.core import docx_base

    draft = docx_base.draft_flag(ctx, "tu_waste", draft)
    lets = letters(ctx, receiver, stage)
    if not lets:
        role = role_only(receiver)
        rec = "" if role else (receiver or "").strip()
        lets = [{"receiver": rec, "receiver_source": "задан" if rec else "",
                 "license": "", "items": [], "conflicts": [], "role": role}]
    o = _main_object(ctx)
    year = int(ctx.period.year or 0)
    construction = is_construction(ctx)
    view = requisite_view(ctx)
    passports = _passport_rows(ctx)

    doc = docx_base.new_document(margins=(3.0, 1.5, 2.0, 2.0))
    for n, letter in enumerate(lets):
        if n:
            doc.add_page_break()
        _write_letter(doc, ctx, letter, view, o=o, year=year, construction=construction,
                      purpose=purpose, draft=draft, passports=passports)

    docx_base.strip_marks(doc, draft)          # чистовик — без «[требуется…]»
    out = Path(out_path)
    blockers = list(view.get("blockers") or [])
    # протокол из приложений с сомнением в номере (ocr_no_unsure) — номер
    # напечатан как прочитан, с пометкой: письмо только ЧЕРНОВИК_ (PROT-1)
    unsure = [x for lt in lets for x in unsure_reasons(ctx, lt)]
    reasons = (["реквизиты организации не подтверждены: " + "; ".join(blockers)]
               if blockers else []) + list(dict.fromkeys(unsure))
    reasons.extend(SP.document_site(ctx)[2])
    if reasons and not draft and not out.name.startswith(DRAFT_PREFIX):
        out = out.with_name(DRAFT_PREFIX + out.name)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    if reasons and not draft:
        docx_base.stamp_draft(out, "; ".join(reasons))
    return out
