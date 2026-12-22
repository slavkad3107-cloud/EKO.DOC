"""Санитар входных данных: что пускать в базу, а что вернуть пользователю.

Зачем. ИИ читает документы и предлагает значения; раньше они писались в базу
как есть. На реальных объектах это дало мусор: одно вещество под кодами «301»
и «0301», группы суммации и названия работ («сварочные работы») в перечне
веществ, виды сточных вод («ливневые стоки») вместо загрязняющих веществ,
значения ПДК из справочной колонки вместо массы выброса, выдуманные коды ФККО
и один отход под четырьмя кодами.

Здесь — правила, по которым значение либо принимается, либо отклоняется с
понятной причиной. Отклонённое НЕ пропадает: оно уходит в отчёт приёма и в
кандидаты, где пользователь решает сам. Программа не выдумывает данные и не
исправляет их молча.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# массы в ответах окну (строки чистки / удалённые позиции) — обычной
# десятичной записью: str(Decimal) малой массы — «9E-7» (ПЛ-226)
from ecodoc.core.num import plain as _plain_num

# ── коды веществ ────────────────────────────────────────────────────────
# Коды загрязняющих веществ атмосферного воздуха — четырёхзначные; в
# документах их пишут и с ведущим нулём («0301»), и без («301»), поэтому в
# базе храним в одном виде — иначе одно вещество двоится.
CODE_LEN = 4
SUM_GROUP_MIN, SUM_GROUP_MAX = 6000, 6999   # группы суммации, не вещества


@dataclass
class Verdict:
    """Решение по одному значению."""
    ok: bool = True
    code: str = ""            # нормализованный код (может отличаться от входа)
    reason: str = ""          # почему отклонено / на что обратить внимание
    suspect: bool = False     # принять, но показать пользователю
    fixed: list = field(default_factory=list)   # что нормализовано


def norm_code(value) -> str:
    """Код вещества к единому виду: «301» → «0301», «0301» → «0301».

    Возвращает пустую строку, если это не код вещества (буквы, точки,
    больше четырёх цифр — например «01.01.00.11.01» из классификатора видов
    сточных вод)."""
    s = str(value or "").strip()
    if not s:
        return ""
    if not s.isdigit():
        return ""
    if len(s) > CODE_LEN:
        return ""
    return s.zfill(CODE_LEN)


def is_sum_group(code: str) -> bool:
    """Код группы суммации (6001, 6204…) — это не вещество, а их сочетание."""
    c = norm_code(code)
    return bool(c) and SUM_GROUP_MIN <= int(c) <= SUM_GROUP_MAX


def norm_name(value) -> str:
    """Наименование к сравнимому виду: регистр, ё, скобки-уточнения, пробелы.

    «Бытовая канализация» и «бытовая канализация» — одно и то же;
    «Азота диоксид (Двуокись азота)» и «Азота диоксид» — тоже."""
    s = str(value or "").lower().replace("ё", "е")
    s = re.sub(r"\([^)]*\)", " ", s)        # уточнения в скобках
    s = re.sub(r"[«»\"']", " ", s)
    s = re.sub(r"[^\w\s\-]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# ── что веществом не является ───────────────────────────────────────────
# Работы и процессы: попадают в перечень, когда ИИ читает таблицу источников
# выбросов и принимает столбец «наименование источника» за вещество.
_OPERATION_WORDS = (
    "работ", "движение", "эксплуатац", "погрузк", "разгрузк", "укладк",
    "сварк", "сварочн", "покрасочн", "окрасочн", "заправк", "хранение",
    "стоянк", "проезд", "техник", "автотранспорт", "автомобил", "машин",
    "оборудован", "источник", "участок", "площадк", "цех", "котельн",
    "труба", "вентиляц", "выделяющиеся",
)
# Виды сточных вод: это ПОТОКИ водоотведения, а не загрязняющие вещества.
_WATER_FLOW_WORDS = (
    "сточные воды", "сточных вод", "стоки", "стоков", "канализац",
    "водоотведен", "водопотреблен", "ливнев", "дождев", "хоз-бытов",
    "хозбытов", "хозяйственно-бытов", "поверхностн сток",
)
# Наименования ОТХОДОВ (Х-240, ревью ЗП-4): формы слов «отход(ы)», «мусор»,
# «смет», сокращения ТКО/ТБО — целым словом («отходящие газы», «мусоросжигат…»,
# «сметана» сюда не попадают); после norm_name (строчные, ё → е, без скобок)
_WASTE_NAME_RE = re.compile(
    r"(?<![а-яa-z0-9])(?:отход(?:ы|ов|ам|ами|ах|а|у|ом|е)?|мусор(?:а|у|ом|е|ы|ов)?"
    r"|смет|тко|тбо)(?![а-яa-z0-9])")


def _hits(name: str, words) -> str:
    low = norm_name(name)
    for w in words:
        if w in low:
            return w
    return ""


# ── сверка «код ↔ наименование» по официальному перечню ─────────────────
# Ошибки распознавания дают записи вроде «0325 Керосин» (0325 — мышьяк),
# «0333 Азот (II) оксид» (0333 — сероводород), «3003 диоксид серы» (такого
# кода нет). Каждая — дубль настоящего вещества под чужим кодом; без сверки
# с перечнем санитар их пропускал, и вещество двоилось в отчётности.
#
# Сравнение осторожное: русские окончания («углерод»/«углерода») сводятся
# основой слова, одно общее слово («углеводороды») совпадением не считается,
# а код меняется только когда наименованию соответствует РОВНО один код.
_STOP = {"в", "на", "по", "и", "с", "смесь", "пересчете", "пересчёте",
         "прочие", "соединения", "соединений", "его"}
_ENDINGS = ("ами", "ями", "ого", "его", "ому", "ему", "ыми", "ими",
            "ов", "ев", "ах", "ях", "ой", "ей", "ий", "ый", "ая", "яя",
            "ое", "ее", "ые", "ие", "ом", "ем", "ам", "ям",
            "а", "я", "ы", "и", "у", "ю", "е", "о")


def _stem(word: str) -> str:
    if len(word) <= 4 or not re.fullmatch(r"[а-я]+", word):
        return word
    for end in _ENDINGS:
        if word.endswith(end) and len(word) - len(end) >= 4:
            return word[: -len(end)]
    return word


def _tokens(text: str) -> set:
    t = str(text or "").lower().replace("ё", "е")
    t = re.sub(r"\([^)]*\)", " ", t)
    return {_stem(w) for w in re.findall(r"[а-яa-z0-9]+", t)} - _STOP


def _name_variants(official: str) -> list:
    """Главное имя и каждый синоним из скобок — отдельными наборами слов."""
    out = [_tokens(official)]
    for inner in re.findall(r"\(([^)]*)\)", str(official or "")):
        for syn in inner.split(";"):
            t = _tokens(syn)
            if t:
                out.append(t)
    return [v for v in out if v]


def _strong(nm: set, var: set) -> bool:
    """Сильное совпадение двух наборов слов-основ."""
    if not nm or not var:
        return False
    if nm == var:
        return True
    common = nm & var
    if len(common) >= 2:
        return True
    # одно слово — только если это полное имя с обеих сторон и слово длинное
    if len(nm) == 1 and len(var) == 1:
        w = next(iter(common), "")
        return len(w) >= 5
    return False


def _names_agree(ours: str, official: str) -> bool:
    """Не противоречит ли наше наименование официальному для этого кода."""
    nm = _tokens(ours)
    if not nm:
        return True                     # нечего сравнивать — код решает
    for var in _name_variants(official):
        if _strong(nm, var):
            return True
        if nm & var:                    # хоть одно общее слово — не спорим
            return True
    return False


def codes_for_name(name: str) -> list:
    """Коды официального перечня, которым наименование соответствует сильно."""
    from ecodoc.core.refdata import official_air
    nm = _tokens(name)
    if not nm:
        return []
    hits = []
    for code, official in official_air().items():
        if any(_strong(nm, var) for var in _name_variants(official)):
            hits.append(code)
    return hits


def code_name_conflict(code: str, name: str) -> tuple:
    """(причина, верный_код) если код расходится с наименованием.

    Верный код возвращается ТОЛЬКО когда он единственный; если кандидатов
    несколько или нет — причина есть, кода нет (пользователь решит сам)."""
    from ecodoc.core.refdata import official_air
    table = official_air()
    if not table or not code:
        return "", ""
    official = table.get(code)
    if official is not None and _names_agree(name, official):
        return "", ""
    want = codes_for_name(name)
    if official is not None:
        if not want:
            return "", ""               # имя незнакомое — код решает
        if code in want:
            return "", ""
        fix = want[0] if len(want) == 1 else ""
        return (f"код {code} — это «{official[:40]}», а наименование "
                f"«{name[:40]}» соответствует коду "
                f"{fix or '/'.join(want[:3])}"), fix
    if want:
        fix = want[0] if len(want) == 1 else ""
        return (f"кода {code} нет в перечне загрязняющих веществ, а "
                f"наименование соответствует коду "
                f"{fix or '/'.join(want[:3])}"), fix
    return "", ""


def check_substance(code, name, medium: str = "air") -> Verdict:
    """Пускать ли позицию в перечень веществ (выбросы/сбросы).

    medium — «air» или «water»: для воды коды атмосферного перечня не
    применяются, поэтому четырёхзначный код там подозрителен."""
    raw = str(code or "").strip()
    nm = str(name or "").strip()
    v = Verdict(code=norm_code(raw))

    if not raw and not nm:
        return Verdict(ok=False, reason="пустая позиция: нет ни кода, ни наименования")

    hit = _hits(nm, _OPERATION_WORDS)
    if hit and v.code and medium != "water":
        # «2735 Масло минеральное нефтяное (веретённое, машинное…)»: слово
        # «машин» — часть официального наименования, а не работа. Если код
        # есть в перечне и наименование с ним согласуется — это вещество.
        try:
            from ecodoc.core.refdata import official_air
            official = official_air().get(v.code)
        except Exception:
            official = None
        if official and _tokens(nm) & set().union(*_name_variants(official)):
            hit = ""
    if hit:
        return Verdict(ok=False, code=v.code,
                       reason=f"это не вещество, а работа/источник выброса "
                              f"(«{hit}» в наименовании) — место таким строкам "
                              f"в перечне источников, не в перечне веществ")

    flow = _hits(nm, _WATER_FLOW_WORDS)
    if flow:
        return Verdict(ok=False, code=v.code,
                       reason=f"это вид сточных вод («{flow}»), а не "
                              f"загрязняющее вещество — учитывается объёмом "
                              f"водоотведения, а не массой вещества")

    waste = _WASTE_NAME_RE.search(norm_name(nm))
    if waste:
        # Х-240, ревью ЗП-4 (зона CC, точечная правка): наименование ОТХОДА —
        # позиция перечня отходов (ФККО), а не вещество. На одном из объектов
        # проверки ключ кандидата pollutants[water;name=пищевые отходы] — с числом в
        # значении гейт пускал сброс «пищевые отходы» (и «Мусор от офисных…»,
        # «Твердые коммунальные отходы»), автоприём заводил его без вопроса
        return Verdict(ok=False, code=v.code,
                       reason=f"это отход («{waste.group(0)}» в наименовании), а не "
                              f"загрязняющее вещество — его место в перечне "
                              f"отходов (ФККО), не в выбросах и сбросах")

    if is_sum_group(raw):
        return Verdict(ok=False, code=v.code,
                       reason=f"код {v.code} — группа суммации, а не вещество; "
                              f"в отчётность идут вещества, входящие в группу")

    if raw and not v.code:
        # код есть, но это не код вещества: точки, буквы, длинные номера
        return Verdict(ok=True, code="", suspect=True,
                       reason=f"код «{raw}» не похож на код загрязняющего "
                              f"вещества (ожидаются 4 цифры) — принято по "
                              f"наименованию, код не сохранён",
                       fixed=["код отброшен"])

    if medium == "water" and v.code:
        return Verdict(ok=True, code=v.code, suspect=True,
                       reason=f"код {v.code} — из перечня веществ АТМОСФЕРНОГО "
                              f"воздуха, а позиция отнесена к сбросам: "
                              f"проверьте среду",
                       fixed=[])

    if v.code and medium != "water":
        reason, want = code_name_conflict(v.code, nm)
        if reason:
            # дубль настоящего вещества под чужим кодом: если верный код
            # единственный — чиним и показываем; если нет — только показываем
            v.suspect = True
            v.reason = reason
            if want:
                v.fixed.append(f"код {v.code} → {want}")
                v.code = want
            return v

    if v.code and v.code != raw:
        v.fixed.append(f"код {raw} → {v.code}")
    return v


_NOX_RE = re.compile(r"(оксид\w*\s+азота|азота\s+оксиды|nox|no\s*x)")


def is_nox_total(code, name) -> bool:
    """«Оксиды азота (NOx)» без кода — сумма NO2 (0301) и NO (0304).

    В ООС её печатают строкой расчёта рядом с 0301/0304; взятая в перечень,
    она задваивает выброс (на проверке объектов: масса NOx поверх 0301 и 0304)."""
    if norm_code(code):
        return False
    low = str(name or "").lower().replace("ё", "е")
    if not _NOX_RE.search(low):
        return False
    return not any(w in low for w in ("диоксид", "(iv)", "(ii)", "монооксид"))


def pdk_conflict(code: str, value) -> str:
    """Похоже ли, что вместо массы выброса записали ПДК из справочника.

    Частая ошибка распознавания: в таблице перечня веществ рядом стоят
    колонки «ПДК» и «выброс», и в базу попадает ПДК. Точное совпадение с
    ПДК — повод показать значение пользователю, а не принять молча.

    Сверяются все ПДК вещества: м.р. и с.с. из data/substances.json и
    дополнения справочника refdata (AIR_PDK_MR, AIR_PDK_SS, AIR_PDK_SG —
    среднегодовая; у части веществ, например 0304, значение из колонки ПДК
    лежит только там)."""
    try:
        from ecodoc.core import refdata
    except Exception:
        return ""
    c = norm_code(code)
    if not c or value in (None, ""):
        return ""
    try:
        val = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return ""
    if val <= 0:
        return ""
    refs: list[tuple[object, str]] = []
    try:
        for s in refdata.substances():
            if norm_code(s.get("code")) == c:
                refs += [(s.get("pdk_mr"), "ПДК м.р."), (s.get("pdk_ss"), "ПДК с.с.")]
    except Exception:
        pass
    for table, label in (("AIR_PDK_MR", "ПДК м.р."), ("AIR_PDK_SS", "ПДК с.с."),
                         ("AIR_PDK_SG", "ПДК с.г.")):
        refs.append(((getattr(refdata, table, None) or {}).get(c), label))
    for ref, label in refs:
        try:
            num = float(str(ref).replace(",", "."))
        except (TypeError, ValueError):
            continue
        if num > 0 and abs(num - val) < 1e-12:
            return (f"значение {_plain_num(val)} совпадает с {label} вещества "
                    f"{c} — похоже, вместо массы выброса (т/год) взято "
                    f"значение ПДК из справочной колонки")
    return ""


# ── отходы ──────────────────────────────────────────────────────────────
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}


def hazard_int(value) -> int:
    """Класс опасности из любого написания: 4, «4», «IV», «4 класс», «IV класс»
    → 4; пусто/мусор → 0 (перепрогон 22.10.2026: ИИ вернул «IV» в строке ООС
    одного из объектов, int("IV") ронял разбор всего тома)."""
    if value in (None, "", False):
        return 0
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value) if 1 <= int(value) <= 5 else 0
    s = str(value).strip().upper().replace("КЛАСС", "").strip(" .-:")
    s = s.split()[0] if s.split() else ""
    if s.isdigit():
        n = int(s)
        return n if 1 <= n <= 5 else 0
    return _ROMAN.get(s, 0)


def hazard_from_code(fkko) -> int:
    """Класс опасности по коду ФККО: 11-й знак валидного кода (1–5); 0 — код
    не из 11 цифр или знак «0» (групповой заголовок). Единственное правило
    класса для базы: значение документа/ИИ, отличное от кода, — повод
    проверить код, а не класс (пачка 6, F)."""
    d = re.sub(r"\D", "", str(fkko or ""))
    return int(d[-1]) if len(d) == 11 and d[-1] in "12345" else 0


_LETTERS_RX = re.compile(r"[^\W\d_]")


def fkko_template_problem(code) -> str:
    """Шаблон вместо кода ФККО ('' — не шаблон): все цифры одинаковые
    («1 11 111 11 11 1», «11111111111») или в графе кода слово с одной-тремя
    цифрами («11 цифр»). Правило не зависит от каталога: настоящих кодов из
    одной цифры в ФККО нет, а модель заполняет так схему промпта «fkko: 11
    цифр» (ЭКОДОК-10, 06.11.2026: ИИ по договору ТКО вернул «11111111111» —
    акт «1 11 111 11 11 1 = 12,73688 т» и лишний отход I класса в базе).
    Пустое поле и слово без цифр — не шаблон, а «кода нет»: решает вызывающий
    (подбор по наименованию или отказ «нет кода»)."""
    raw = str(code or "").strip()
    d = re.sub(r"\D", "", raw)
    if not d:
        return ""
    if len(set(d)) == 1:
        return (f"шаблонный код ФККО «{raw[:30]}»: все цифры одинаковые — это образец "
                f"формата («1 11 111 11 11 1»), а не код отхода")
    if len(d) <= 3 and _LETTERS_RX.search(raw):
        return (f"шаблонный код ФККО «{raw[:30]}»: в графе кода слово вместо 11 цифр "
                f"(образец формата, а не код отхода)")
    return ""


def fkko_code_problem(code) -> str:
    """Почему код ФККО из ИИ-ответа нельзя принять в базу ('' — можно).
    Общее правило для актов и перечня отходов (analyzer._merge_acts,
    _merge_wastes): шаблон (fkko_template_problem), структура (11 цифр, не с
    нуля, 11-й знак — класс 1–5) и действующий каталог ФККО (core.fkko.check:
    «кода нет в каталоге ФККО (снимок от …)»). Пустой код — '' (кода нет —
    решает вызывающий). Каталог не загружен или частичный — сверяются только
    шаблон и структура: отсутствие кода в неполном каталоге ничего не доказывает."""
    from ecodoc.core import fkko as cat
    raw = str(code or "").strip()
    if not cat.norm(raw):
        return ""
    tpl = fkko_template_problem(raw)
    if tpl:
        return tpl
    chk = cat.check(raw)
    return "" if chk.ok else chk.problem


def check_waste(fkko, name="", hazard=0) -> Verdict:
    """Пускать ли отход в перечень: код сверяется с каталогом ФККО.

    Каталог полный (все действующие позиции), поэтому отсутствие кода —
    основание не пускать значение в базу молча, а показать пользователю.
    Шаблон вместо кода («11111111111») не пускается и без каталога
    (fkko_template_problem)."""
    from ecodoc.core import fkko as cat
    raw = str(fkko or "").strip()
    nm = str(name or "").strip()
    code = cat.norm(raw)
    if not raw and not nm:
        return Verdict(ok=False, reason="пустая позиция: нет ни кода, ни наименования")
    if not raw:
        return Verdict(ok=True, code="", suspect=True,
                       reason="отход без кода ФККО — подберите код по каталогу")
    tpl = fkko_template_problem(raw)
    if tpl:
        return Verdict(ok=False, code=code, reason=tpl)

    chk = cat.check(code, nm)
    if not chk.ok:
        return Verdict(ok=False, code=code, reason=chk.problem)
    if not chk.verified:
        return Verdict(ok=True, code=code, suspect=True, reason=chk.note)

    v = Verdict(ok=True, code=code)
    if code != raw:
        v.fixed.append(f"код {raw} → {code}")
    if chk.name_mismatch:
        v.suspect = True
        v.reason = (f"наименование расходится с каталогом ФККО: "
                    f"у нас «{nm[:40]}», в каталоге «{chk.name_mismatch[:40]}»")
    elif chk.hazard and hazard_int(hazard) and hazard_int(hazard) != chk.hazard:
        v.suspect = True
        v.reason = (f"класс опасности {hazard} не совпадает с каталогом "
                    f"({chk.hazard}) — последняя цифра кода задаёт класс")
    return v


# ── чистка уже накопленной базы ─────────────────────────────────────────
def audit_context(ctx) -> dict:
    """Разобрать данные площадки: что достоверно, что мусор, где дубли.

    Ничего не меняет — только отчёт, по которому пользователь решает."""
    from ecodoc.core.models import Medium

    out = {"pollutants": [], "wastes": [], "duplicates": []}
    seen: dict[tuple, int] = {}
    for i, p in enumerate(ctx.pollutants):
        medium = "water" if p.medium == Medium.WATER else "air"
        v = check_substance(p.code, p.name, medium)
        row = {"index": i, "medium": medium, "code": p.code, "name": p.name,
               "ok": v.ok, "suspect": v.suspect, "reason": v.reason,
               "norm_code": v.code}
        mass = p.mass_norm + p.mass_limit + p.mass_over
        note = pdk_conflict(p.code, p.mass_norm)
        if note:
            row["suspect"] = True
            row["reason"] = "; ".join(x for x in (row["reason"], note) if x)
        row["mass"] = _plain_num(mass)
        if v.ok and not mass:
            row["suspect"] = True
            row["reason"] = "; ".join(x for x in (
                row["reason"], "нет ни одной массы — позиция ничего не даёт "
                               "отчётности") if x)
        out["pollutants"].append(row)

        key = (medium, v.code or norm_name(p.name))
        if key in seen:
            out["duplicates"].append(
                {"kind": "вещество", "index": i, "same_as": seen[key],
                 "label": f"{p.code} {p.name}"[:60]})
        else:
            seen[key] = i

    from ecodoc.core import fkko as _cat
    wseen: dict[str, int] = {}
    for i, w in enumerate(ctx.wastes):
        v = check_waste(w.fkko_code, w.name, w.hazard_class)
        mass = sum([w.generated, w.transferred, w.placed_norm, w.placed_over,
                    w.accumulated_end, w.used, w.neutralized])
        row = {"index": i, "fkko": w.fkko_code, "name": w.name,
               "hazard": w.hazard_class, "ok": v.ok, "suspect": v.suspect,
               "reason": v.reason, "norm_code": v.code, "mass": _plain_num(mass)}
        if not v.ok and w.name:
            # код неверный, но наименование обычно верное — предлагаем замену
            row["suggest"] = [s for s in _cat.suggest_by_name(w.name, 2)
                              if s["score"] >= 0.5]
        out["wastes"].append(row)
        key = v.code or norm_name(w.name)
        if key in wseen:
            out["duplicates"].append(
                {"kind": "отход", "index": i, "same_as": wseen[key],
                 "label": f"{w.fkko_code} {w.name}"[:60]})
        else:
            wseen[key] = i

    # справки-акты: движение отходов пересчитывается из них, поэтому мусорный
    # код в акте вернёт мусор в перечень даже после чистки перечня
    out["acts"] = []
    for i, a in enumerate(ctx.waste_acts):
        v = check_waste(a.fkko_code, a.name, a.hazard_class)
        if v.ok and not v.suspect:
            continue
        out["acts"].append(
            {"index": i, "fkko": a.fkko_code, "name": a.name, "ok": v.ok,
             "suspect": v.suspect, "reason": v.reason, "norm_code": v.code,
             "mass": _plain_num(a.mass), "date": a.date, "receiver": a.receiver})

    from ecodoc.core.sanitize_sources import audit_sources
    from ecodoc.core import sanitize_records as recs
    out["sources"] = audit_sources(ctx)
    out["passports"] = recs.check_passports(ctx)
    # Х-236: объект стройки без кода (наименование или кадастр) — «подлежит
    # постановке на учёт», а не «…объектами не являются» (sanitize_records.
    # audit_object_problem, то же условие, что у clean_objects)
    out["objects"] = [{"code": ob.code, "name": ob.name,
                       "problem": recs.audit_object_problem(ob)} for ob in ctx.objects]
    o = ctx.organization
    out["organization"] = {"short_name_problem": recs.short_name_problem(o.name, o.short_name, o.inn),
                           "short_name_suggest": recs.suggest_short_name(o.name, o.inn)}
    out["act_licenses"] = [
        {"index": i, "field": f, "value": getattr(a, f), "problem": recs.license_problem(getattr(a, f))}
        for i, a in enumerate(ctx.waste_acts) for f in ("license", "carrier_license")
        if recs.license_problem(getattr(a, f))]
    out["totals"] = {
        "sources": len(out["sources"]),
        "sources_bad": sum(1 for r in out["sources"] if not r["ok"]),
        "sources_dupes": sum(1 for r in out["sources"] if "duplicate_of" in r),
        "acts": len(ctx.waste_acts),
        "acts_bad": sum(1 for r in out["acts"] if not r["ok"]),
        "acts_suspect": sum(1 for r in out["acts"] if r["ok"] and r["suspect"]),
        "pollutants": len(ctx.pollutants),
        "pollutants_bad": sum(1 for r in out["pollutants"] if not r["ok"]),
        "pollutants_suspect": sum(1 for r in out["pollutants"]
                                  if r["ok"] and r["suspect"]),
        "wastes": len(ctx.wastes),
        "wastes_bad": sum(1 for r in out["wastes"] if not r["ok"]),
        "wastes_suspect": sum(1 for r in out["wastes"]
                              if r["ok"] and r["suspect"]),
        "duplicates": len(out["duplicates"]),
    }
    return out


def _looks_like_real_waste(name) -> bool:
    """Есть ли в ФККО отход с таким наименованием (по подбору кода).

    Разделяет «опечатка в коде у настоящего отхода» (оставить, предложить
    замену) и «строка из сметы/чужой таблицы с выдуманным кодом» (убрать)."""
    nm = str(name or "").strip()
    if not nm:
        return False
    from ecodoc.core import fkko as _cat
    return any(s["score"] >= 0.5 for s in _cat.suggest_by_name(nm, 1))


def clean_context(ctx, drop_bad: bool = True, drop_dupes: bool = True,
                  drop_empty: bool = False) -> dict:
    """Убрать из данных то, что признано мусором. Возвращает отчёт о правках.

    drop_bad — отбракованные позиции (не вещества, коды вне ФККО);
    drop_dupes — повторы одного вещества/отхода (остаётся тот, у кого есть
    массы, иначе первый);
    drop_empty — позиции без единой массы."""
    from ecodoc.core.models import Medium

    report = {"removed_pollutants": [], "removed_wastes": [], "fixed_codes": [],
              "removed_acts": [], "fixed_classes": []}

    def _fix_class(obj, label: str) -> None:
        # класс = 11-й знак валидного кода; иной класс в базе — от ИИ/документа
        # (на объекте проверки: код «…5» с классом 4 и паспорта по ним), правится видимо
        hc = hazard_from_code(getattr(obj, "fkko_code", ""))
        try:
            cur = int(getattr(obj, "hazard_class", 0) or 0)
        except (TypeError, ValueError):
            cur = 0
        if hc and cur != hc:
            report["fixed_classes"].append({"label": label, "was": cur, "now": hc})
            obj.hazard_class = hc

    # ── справки-акты (первичны: движение считается из них) ──────────
    keep_a = []
    for a in ctx.waste_acts:
        v = check_waste(a.fkko_code, a.name, a.hazard_class)
        label = f"{a.fkko_code} {a.name}".strip()[:70]
        if drop_bad and not v.ok and not _looks_like_real_waste(a.name):
            # акт с негодным кодом остаётся, только если наименование —
            # настоящий отход из каталога (код чинится подсказкой ФККО)
            report["removed_acts"].append(
                {"label": label, "reason": v.reason, "mass": _plain_num(a.mass),
                 "date": a.date})
            continue
        if v.code and v.code != a.fkko_code:
            report["fixed_codes"].append(
                {"label": label, "was": a.fkko_code, "now": v.code})
            a.fkko_code = v.code
        _fix_class(a, label)
        keep_a.append(a)
    ctx.waste_acts = keep_a

    # ── вещества ────────────────────────────────────────────────────
    keep_p, groups = [], {}
    for p in ctx.pollutants:
        medium = "water" if p.medium == Medium.WATER else "air"
        v = check_substance(p.code, p.name, medium)
        label = f"{p.code} {p.name}".strip()[:70]
        if drop_bad and not v.ok:
            report["removed_pollutants"].append(
                {"label": label, "reason": v.reason})
            continue
        if v.code and v.code != p.code:
            report["fixed_codes"].append(
                {"label": label, "was": p.code, "now": v.code})
            p.code = v.code
        mass = p.mass_norm + p.mass_limit + p.mass_over
        if drop_empty and not mass:
            report["removed_pollutants"].append(
                {"label": label, "reason": "нет ни одной массы"})
            continue
        key = (medium, p.code or norm_name(p.name))
        if drop_dupes and key in groups:
            prev = groups[key]
            prev_mass = prev.mass_norm + prev.mass_limit + prev.mass_over
            if mass and not prev_mass:      # у первой масс нет — берём эту
                keep_p[keep_p.index(prev)] = p
                groups[key] = p
                report["removed_pollutants"].append(
                    {"label": f"{prev.code} {prev.name}".strip()[:70],
                     "reason": "повтор того же вещества (без масс)"})
            elif mass and prev_mass and mass != prev_mass:
                # обе с массами и они разные — не выбираем молча большую:
                # остаётся первая (из основного документа), а расхождение
                # показываем, чтобы пользователь сверил с источником
                report["removed_pollutants"].append(
                    {"label": label,
                     "reason": f"повтор того же вещества с ДРУГОЙ массой "
                               f"({_plain_num(mass)} против {_plain_num(prev_mass)}) — "
                               f"оставлена первая, сверьте с источником"})
                report.setdefault("mass_conflicts", []).append(
                    {"code": prev.code, "name": prev.name[:60],
                     "kept": _plain_num(prev_mass), "dropped": _plain_num(mass)})
            else:
                report["removed_pollutants"].append(
                    {"label": label, "reason": "повтор того же вещества"})
            continue
        groups[key] = p
        keep_p.append(p)
    ctx.pollutants = keep_p

    # ── отходы ──────────────────────────────────────────────────────
    keep_w, wgroups = [], {}
    for w in ctx.wastes:
        v = check_waste(w.fkko_code, w.name, w.hazard_class)
        label = f"{w.fkko_code} {w.name}".strip()[:70]
        mass = sum([w.generated, w.transferred, w.placed_norm, w.placed_over,
                    w.accumulated_end, w.used, w.neutralized])
        if drop_bad and not v.ok and not _looks_like_real_waste(w.name):
            # негодный код + наименование, которому в ФККО ничего не
            # соответствует («Газон обыкновенный» из сметы) — мусор;
            # а отход с опечаткой в коде (43110001515 вместо 43111001515),
            # чьё наименование есть в каталоге, остаётся — его чинят
            # кнопкой «Заменить» по подсказке, а не теряют
            report["removed_wastes"].append({"label": label, "reason": v.reason,
                                             "mass": _plain_num(mass)})
            continue
        if v.code and v.code != w.fkko_code:
            report["fixed_codes"].append(
                {"label": label, "was": w.fkko_code, "now": v.code})
            w.fkko_code = v.code
        _fix_class(w, label)
        if drop_empty and not mass:
            report["removed_wastes"].append(
                {"label": label, "reason": "нет ни одной массы", "mass": "0"})
            continue
        key = v.code or norm_name(w.name)
        if drop_dupes and key in wgroups:
            prev = wgroups[key]
            prev_mass = sum([prev.generated, prev.transferred, prev.placed_norm,
                             prev.placed_over, prev.accumulated_end,
                             prev.used, prev.neutralized])
            if mass > prev_mass:
                keep_w[keep_w.index(prev)] = w
                wgroups[key] = w
                report["removed_wastes"].append(
                    {"label": f"{prev.fkko_code} {prev.name}".strip()[:70],
                     "reason": "повтор того же отхода (меньше данных)",
                     "mass": _plain_num(prev_mass)})
            else:
                report["removed_wastes"].append(
                    {"label": label, "reason": "повтор того же отхода",
                     "mass": _plain_num(mass)})
            continue
        wgroups[key] = w
        keep_w.append(w)
    ctx.wastes = keep_w

    # ── источники выбросов: двери из ПБ, источники шума, дубли номеров ──
    from ecodoc.core.sanitize_sources import clean_sources
    src_rep = clean_sources(ctx, drop_bad=drop_bad, drop_dupes=drop_dupes)
    report["removed_sources"] = src_rep["removed_sources"]
    report["merged_sources"] = src_rep["merged_sources"]
    # стадия, переставленная по дублю, и источники без номера — тоже в отчёт
    # очистки (ревью пачки 4: ключи до GUI не доходили)
    report["restaged_sources"] = src_rep.get("restaged_sources", [])
    report["unnumbered_sources"] = src_rep.get("unnumbered_sources", [])
    # авто-массы, снятые вместе с записями (техника, ИИ-источник без
    # подтверждения таблицей УПРЗА): в отчёт и в счётчик «веществ N» GUI —
    # иначе 0401 одного из объектов исчезал из базы молча (ревью пачки 6, зона G)
    report["removed_masses"] = src_rep.get("removed_masses", [])
    for row in report["removed_masses"]:
        report["removed_pollutants"].append({"label": row["label"], "reason": row["reason"]})

    # ── массы выбросов: только т/год и только отчётной стадии ───────
    # (после чистки источников: стадии и коды веществ уже приведены)
    from ecodoc.core import sanitize_sources as _ss
    if drop_bad:
        foreign = _ss.other_stage_codes(ctx)
        # стадия — умолчание (объект с кодом НВОС и РНС, М10)? в причине об
        # этом сказано прямо (волна ЗА-1, ЗА-31)
        stage_note = _ss.default_stage_note(ctx)
        has_no2_no = any(p.medium == Medium.AIR and norm_code(p.code) in ("0301", "0304")
                         for p in ctx.pollutants)
        keep_air = []
        for p in ctx.pollutants:
            label = f"{p.code} {p.name}".strip()[:70]
            if p.medium == Medium.AIR and norm_code(p.code) in foreign:
                report["removed_pollutants"].append(
                    {"label": label,
                     "reason": f"вещество есть только у источников другой стадии — "
                               f"отчётность площадки ведётся по стадии "
                               f"«{_ss.site_stage(ctx)}» (сменить: extra.site_stage)"
                               + (f"; {stage_note}" if stage_note else "")})
                continue
            if p.medium == Medium.AIR and has_no2_no and is_nox_total(p.code, p.name):
                report["removed_pollutants"].append(
                    {"label": label,
                     "reason": "«оксиды азота (NOx)» без кода — сумма 0301 и 0304, "
                               "которые уже есть в перечне: двойной счёт"})
                continue
            keep_air.append(p)
        ctx.pollutants = keep_air
    # ОЧИСТКА — действие пользователя: вопрос о стадии по умолчанию (М10,
    # ЗА-31) и сомнения-просьбы по веществам, которые остаются в перечне
    # (чужая стадия, введённое руками; ЗА-25) задаются заново, пока
    # extra.site_stage не задан / вещество не убрано
    _ss.reset_stage_question(ctx)
    mass_rep = _ss.rebuild_air_masses(ctx)
    report["fixed_masses"] = [{"label": a, "now": b} for a, b in mass_rep["accepted"]
                              if "mass_norm" in a]
    report["mass_doubts"] = [{"label": a, "value": b, "reason": c}
                             for a, b, c in mass_rep["doubts"]]
    # вещества, снятые самим пересчётом (К5: масса по сводной строке, которая
    # в сводку стадии не идёт), — тоже в отчёт очистки: при drop_bad=False
    # clean_sources их не снимает, и «12 → 10» выходило без единой строки
    # (волна ЗА-1, ЗА-29); при drop_bad=True пересчёт уже ничего не снимает
    for label, reason in mass_rep.get("removed", []):
        report["removed_pollutants"].append({"label": label, "reason": reason})

    # ── объекты не формата НВОС, мусорные лицензии в актах, паспорта из
    #    чужих документов (расчёт платы, жалоба) и их дубли ──
    from ecodoc.core import sanitize_records as recs
    if drop_bad:
        report["removed_objects"] = recs.clean_objects(ctx)
        report["fixed_licenses"] = recs.clean_act_licenses(ctx)
    report["removed_passports"] = recs.clean_passports(
        ctx, drop_bad_source=drop_bad, drop_dupes=drop_dupes)

    # движение пересчитываем из оставшихся актов: иначе очищенный перечень
    # снова наполнится мусором при первой же загрузке площадки
    if ctx.waste_acts:
        try:
            from ecodoc.core.waste_agg import apply_acts
            apply_acts(ctx)
        except Exception:
            pass
    return report
