"""Протокол измерений атмосферного воздуха (мониторинг ПЭК) — детерминированно,
по тексту (этап 1 обучения по эталонам, П11; ревизия 28.10.2026, волна 2, К4).

Образец — протокол лаборатории Л № N-АТМ от 17.09.2026 (объект А, «МОН 3 кв
26 …pdf», текстовый PDF из Excel): шапка лаборатории (полное и
краткое наименование, адрес, ИНН/КПП/ОГРН, «Уникальный номер записи об
аккредитации … RA.RU.21НН00»), заявитель (п. 1), объект с кадастром (п. 2),
дата и время измерений (п. 3), основание (п. 5), НД на методы (п. 6), условия
измерений, таблица «11. Результаты измерений»: место отбора «Т.1 – на границе
земельного участка, кад №78:00:0000000:1 … (координаты точки:
59.900000,30.400000)», графы 4 «Фактическое значение концентрации (См.р)»,
5 «Погрешность измерений U0.95», 6 «Величина ПДК, ОБУВ», 7 «НД на методы»:
Азота диоксид 0,088 / 0,018 / 0,2; Массовая концентрация пыли = Взвешенные
вещества 0,13 / 0,03 / 0,5 мг/м³ (сверено по снимку листа 2, ЗБ-104).
Вёрстка PDF перемешивает графы: за названием в тексте стоят графы 5 и 6
(0,018 0,2), а значения графы 4 — отдельно, после шапки и в обратном порядке
строк. Показатели находятся по именам веществ справочника (core/refdata), а
графа числа — по положению в таблице: координаты слов листа (исходный PDF или
searchable PDF FineReader'а) — число берётся только из полосы строки своего
названия в графе наименований; сетка таблицы .docx; пара «значение ±
погрешность»; порядок граф шапки в тексте, если чисел за названием столько же,
сколько числовых граф, и число на месте ПДК совпало со справочником. Иначе при
графе погрешности в шапке (или признаках вынесенной графы) значение пусто и
сомнение в отчёте, а не «первое число за названием». Без графы погрешности —
как раньше: какое из двух чисел ПДК, сверяется со справочником (СанПиН
1.2.3685-21, на который ссылается и протокол); не подтверждено — первое число
значение, второе ПДК с сомнением в отчёте.

Куда кладётся (ключи — те, что читают pek_program.monitoring_points и
reports/pek/report._monitoring_rows/_observed_names/_lab_rows):
  * extra.pek.air_monitoring — строка на (точка × вещество): point_no,
    address, coords, cadastral, substance, code, max_conc, pdk_mr (из
    протокола), pdk_ss (справочник — только если ПДКм.р. протокола совпала со
    справочником), unit, date, time, method, who, protocol, protocol_date,
    lab, note, src, page; period/months — пусто (протокол их не содержит);
  * extra.pek.air_observed — перечень веществ наблюдений;
  * extra.labs — лаборатория с аттестатом и адресом (+ лаборатории протоколов
    отходов extra.lab_results, чтобы справочник площадки был полным: отчёт ПЭК
    при непустом extra.labs печатает только его).
Заявитель не наша организация (генподрядчик в шапке протокола по объекту
заказчика) при совпавшем объекте (кадастр) — принимается с сомнением; чужой
объект и чужой заявитель — отказ. Протокол другой лаборатории с иной
вёрсткой: что не распознано — пусто и в сомнениях, исключений нет.

Несколько точек наблюдений (ЗБ-105): у каждой точки — показатели её отрезка
текста (от метки «Т.N –» до следующей); число пишется точке, только когда
привязка подтверждена (у каждой точки есть свои строки — показатели или
вещества вне справочника, до первой метки показателей нет), иначе значения
пусты с сомнением по каждой строке «точка × вещество» — числа другой точки не
приписываются. Формы меток — _POINT_RX / _POINT_LINE_RX («Т.1 –», «точка
№ 2:», «ТИ №1 – (501) …» протокола лаборатории Л по объекту Г, «Пост №1:»,
«Точка 2 жилая застройка» с начала строки…). Одно имя показателя с числами
больше одного раза — у точки (метка следующей точки встала после части её
строк, точка названа дважды с разными измерениями) или во всём протоколе
при одной точке и без узнанных меток (форма метки не узнана, номер точки
отдельной графой, две пробы) — места по-прежнему сливаются по коду, но не
молча: в сомнении названы числа каждого места. Под узнанной меткой точки
число берётся (по тексту — первого места: оно стоит под своей меткой); ни
одна метка не узнана либо первое место стоит до метки — значение пусто, как
при неподтверждённой привязке. Место после сносок и «Примечание:» повтором
не считается. По координатам слов
показатель в нескольких строках таблицы — значение пусто с сомнением, пара
«значение ± погрешность» из текста при этом не берётся.
Строки таблицы результатов, не попавшие в показатели (ЗБ-106): вещества нет в
справочнике программы («Метан 12,5 50») или числа стоят не сразу за известным
названием — в базу не пишутся, но называются: rec["unknown"], сомнения
разбора, в отчёте приёма — ✖ с причиной. Источники: строки текста (с начала
строки; в тексте .docx / .xlsx с табуляцией — ячейка названия перед ячейкой
числа; число — и «значение±погрешность» слитно: «Метан 12,5±2,5 50»),
строки таблицы по координатам слов и по сетке .docx (в т. ч. когда
по тексту не распознан ни один показатель). Условия измерений («Атмосферное
давление 756») и пояснения под таблицей (после сносок, «Примечание:»)
строками результатов не считаются; таблица, начавшаяся после сносок заново
(своя таблица у следующей точки), — считается.
"""
from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path

_TITLE_RX = re.compile(r"протокол[^\n]{0,200}?атмосферн\w+\s+воздух", re.I)
_RESULTS_RX = re.compile(r"результат\w*\s+(?:измерен|исследован|испытан)|место\s+отбора|мг/м[3³]", re.I)
_WASTE_RX = re.compile(r"фкко|компонентн\w+\s+состав|биотест|класс\w*\s+опасност\w*\s+отход|"
                       r"отход\w*\s+(?:производства|потребления)", re.I)
_SKIP_KINDS = frozenset({"pek_report", "pek_program", "declaration", "expertise", "hearings", "journal",
                         "passport", "biotest", "act", "license", "egrul", "requisites", "nvos_cert",
                         "payment", "contract"})
_ORG_RX = re.compile(r"(?P<opf>Общество\s+с\s+ограниченной\s+ответственностью|Акционерное\s+общество|"
                     r"Федеральное\s+бюджетное\s+учреждение\s+здравоохранения|ООО|АО|ЗАО|ПАО|ФБУЗ|ФГБУ|ГБУ|АНО|"
                     r"ИП)\s*[«\"“]\s*(?P<name>[^»\"”\n]{2,80}?)\s*[»\"”]", re.I)
_NO_RX = re.compile(r"атмосферн\w+\s+воздух\w*\s*№\s*([\w./-]+)", re.I)
_NO_FALLBACK_RX = re.compile(r"протокол\s*№\s*([\w./-]+)", re.I)
_DATE_RX = re.compile(r"дата\s+утверждения[^\d]{0,60}(\d{2}\.\d{2}\.\d{4})", re.I)
_DATE_FALLBACK_RX = re.compile(r"протокол[^№]{0,200}?№\s*[\w./-]+\s+от\s+(\d{2}\.\d{2}\.\d{4})", re.I)
_MEASURED_RX = re.compile(r"дата\s+и\s+время\s+проведения\s+измерени\w*[^\d]{0,40}(\d{2}\.\d{2}\.\d{4})"
                          r"(?:\s*\(?\s*(\d{1,2}[.:]\d{2}\s*[–—-]\s*\d{1,2}[.:]\d{2})\s*\)?)?", re.I)
_OBJECT_RX = re.compile(r"наименование\s+и\s+(?:фактический\s+)?адрес\s+объекта[^:]{0,20}:\s*(.+?)"
                        r"(?=\s*\d{1,2}\.\s+[А-ЯЁ]|$)", re.I)
_BASIS_RX = re.compile(r"основани\w+\s+для\s+проведения\s+измерени\w*\s*:\s*(.+?)(?=\s*\d{1,2}\.\s+[А-ЯЁ]|$)",
                       re.I)
_APPLICANT_MARK_RX = re.compile(r"заявител", re.I)
_LAB_MARK_RX = re.compile(r"испытательн\w+\s+лаборатор|аккредитованн\w+\s+лиц|аттестат\w*\s+аккредитац", re.I)
_LAB_REQ_RX = re.compile(r"ИНН\s*(\d{10})\s*,?\s*КПП\s*(\d{9})\s*,?\s*ОГРН\s*(\d{13})")
_ADDR_RX = re.compile(r"(\d{6},[^\n]{10,180})")
_METHOD_RX = re.compile(r"([А-ЯA-Z]{3,6}\s+\d{5,7}(?:\.\d{1,3})+\s+РЭ|ПНД\s*Ф\s*[\d.:/-]+(?:-\d+)?|"
                        r"РД\s*\d[\d.-]+(?:-\d+)?|ГОСТ\s*(?:Р\s*)?[\d.-]+(?:-\d+)?|МУК\s*[\d.-]+(?:-\d+)?|"
                        r"МИ\s*[\d.-]{3,}|М-\d{1,3}-\d{2,4})")
# метка точки наблюдений (номер — первая непустая группа, _point_no): «Т.1 –», «точка № 2:», «точка отбора
# №3 –», «ТИ №1 –» (так размечен протокол лаборатории Л № N-АТМ по объекту Г), «Т.И. 1 –», «Пост №1:»,
# «КТ-1 –» / «КТ №1 –» («КТ 5 –» без дефиса и «№» — класс точности прибора, не точка) — за номером тире или
# двоеточие; у слов «точка / ТИ / пост» со знаком «№» тире не обязательно («Точка №1 граница СЗЗ»). Без «№» и
# без тире метка узнаётся только с начала строки текста (_POINT_LINE_RX). Неузнанная форма метки («Пункт 2»,
# номер точки отдельной графой) чужих чисел точке не приписывает: повтор имени показателя — сомнение, без
# единой узнанной метки — ещё и пустое значение (_merge_by_code: again, extract).
_PT_WORD = (r"(?:точк\w*(?:\s+(?:измерени\w*|отбора(?:\s+проб\w*)?|наблюдени\w*|контроля))?"
            r"|пост(?:\s+(?:наблюдени\w*|контроля))?(?![а-яё])|(?-i:ТИ|Т\.\s?И\.))")
_POINT_RX = re.compile(r"(?<![\w.])(?:Т\.?\s*(\d{1,2})\s*[–—:-]\s*"
                       r"|" + _PT_WORD + r"\s*(?:№\s*)?(\d{1,2})\s*[–—:-]\s*"
                       r"|(?-i:КТ)\s*(?:[-–]\s*(?:№\s*)?|№\s*)(\d{1,2})\s*[–—:-]\s*"
                       r"|" + _PT_WORD + r"\s*№\s*(\d{1,2})(?![\d.,]*\d)[.,;]?\s*)", re.I)
# с начала строки текста (ячейки): «Точка 2 жилая застройка», «Точка 1.», «Т.1 (59.88, 30.45)»
_POINT_LINE_RX = re.compile(r"(?:точка\s+(\d{1,2})(?![\d.,]*\d)[.,]?(?:\s+|$)|Т\.\s?(\d{1,2})\s*(?=\())", re.I)
# за «т. 8-» стоит телефон («812-000-00-00», «(81371) 2-34-56»), а не описание точки; «т. 2-34-56» — тоже телефон
_PHONE_TAIL_RX = re.compile(r"\(?\d{3,5}\)?[\s\-–—]*\d{1,3}[\s\-–—]*\d{2}[\s\-–—]*\d{2}(?!\d)")
_PHONE_SHORT_RX = re.compile(r"т\.?\s*\d{1,2}-\d{2}-\d{2}(?!\d)", re.I)
_COORDS_RX = re.compile(r"\(\s*координат\w*[^:)]*:\s*(\d{1,3}[.,]\d{3,}),?\s*(\d{1,3}[.,]\d{3,})\s*\)", re.I)
_NUM_TOKEN_RX = re.compile(r"^<?\d+(?:[.,]\d+)?[,;]?$")
_PM_TOKEN_RX = re.compile(r"^<?\d+(?:[.,]\d+)?±(?:\d+(?:[.,]\d+)?)?[,;]?$")     # «12,5±2,5» слитно, «12,5±»
_EMPTY_CELL_RX = re.compile(r"^(?:[-–—]+|н/о|н\.о\.?|н/д)[,;]?$", re.I)
_TAIL_TOK_RX = re.compile(r"±|[^\s±]+")
_CAD_RX = re.compile(r"(?<![\d:])(\d{2})\s*:\s*(\d{2})\s*:\s*(\d{6,7})\s*:\s*(\d{1,6})(?![\d:])")
_COND_T_RX = re.compile(r"t\s*°?\s*,?\s*[CС]\s*[-–—]?\s*([+\-]?\d+[.,]?\d*)")
_COND_R_RX = re.compile(r"R\s*,?\s*%\s*[-–—]?\s*(\d+[.,]?\d*)")
_COND_V_RX = re.compile(r"V\s*,?\s*м/с\s*[-–—]?\s*(<?\s*\d+[.,]?\d*)")
_COND_P_RX = re.compile(r"p\s*,?\s*мм\.?\s*рт\.?\s*ст\.?\s*[-–—]?\s*(\d+)")
_WIND_RX = re.compile(r"ветер\s+([А-Яа-яё, -]{3,60}?)(?=\.|\s+Направлени|\s*$)", re.I)

# синонимы наименований показателей → код вещества (справочник core/refdata)
_ALIASES = {
    "массовая концентрация пыли": "2902", "взвешенные вещества": "2902", "взвешенные частицы": "2902",
    "пыль общая": "2902", "диоксид азота": "0301", "азота диоксид": "0301", "азот (iv) оксид": "0301",
    "азота (iv) оксид": "0301", "оксид азота": "0304", "азота оксид": "0304", "азот (ii) оксид": "0304",
    "оксид углерода": "0337", "углерода оксид": "0337", "углерод оксид": "0337", "диоксид серы": "0330",
    "серы диоксид": "0330", "сера диоксид": "0330", "ангидрид сернистый": "0330", "сероводород": "0333",
    "дигидросульфид": "0333", "аммиак": "0303", "формальдегид": "1325", "бензол": "0602", "фенол": "1071",
    "гидроксибензол": "1071", "бенз(а)пирен": "0703", "сажа": "0328", "углерод (сажа)": "0328",
    "керосин": "2732", "бензин": "2704", "пыль неорганическая": "2908", "толуол": "0621", "ксилол": "0616",
}


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _catalogue() -> list[tuple[str, str]]:
    """[(наименование в нижнем регистре, код)] — справочник программы +
    синонимы, длинные имена первыми (чтобы «азота диоксид» не перехватил
    «азота диоксид (двуокись азота)»)."""
    names: dict[str, str] = {}
    try:
        from ecodoc.core import refdata
        for r in refdata.substances():
            if r.get("medium", "air") != "air":
                continue
            code, name = str(r.get("code") or ""), _flat(r.get("name") or "").lower()
            if code and name:
                names.setdefault(name, code)
                base = re.sub(r"\s*\(.*?\)\s*", " ", name).strip()
                if base and len(base) >= 4:
                    names.setdefault(base, code)
    except Exception:
        pass
    for k, v in _ALIASES.items():
        names.setdefault(k, v)
    return sorted(names.items(), key=lambda kv: -len(kv[0]))


def _canonical_name(code: str, fallback: str) -> str:
    try:
        from ecodoc.core import refdata
        name = refdata.air_substance(code).get("name") or ""
    except Exception:
        name = ""
    return name or fallback


def _pdk(code: str) -> tuple[str, str]:
    try:
        from ecodoc.core import refdata
        ref = refdata.air_substance(code)
        return str(ref.get("pdk_mr") or ""), str(ref.get("pdk_ss") or "")
    except Exception:
        return "", ""


def _dec(s: str):
    try:
        return Decimal(str(s).replace(",", ".").replace("<", "").replace(" ", ""))
    except (InvalidOperation, ValueError):
        return None


def is_air_protocol(doc) -> bool:
    """Протокол измерений атмосферного воздуха: заголовок «протокол …
    атмосферного воздуха» + признаки таблицы результатов; не протокол
    отходов/биотест, не проектный том, не отчёт/программа ПЭК."""
    try:
        from ecodoc.intake import classify
        c = classify.classify(doc)
        if c.project or c.kind in _SKIP_KINDS:
            return False
    except Exception:
        pass
    head = (getattr(doc, "text", "") or "")[:8000]
    if not _title(head) or not _RESULTS_RX.search(head):
        return False
    return len(_WASTE_RX.findall(head)) < 2


def _title(head: str) -> bool:
    """Заголовок «ПРОТОКОЛ … АТМОСФЕРНОГО ВОЗДУХА» — в одной строке либо
    разорванный переносом: «ПРОТОКОЛ ПО РЕЗУЛЬТАТАМ … И ИЗМЕРЕНИЙ ⏎
    АТМОСФЕРНОГО ВОЗДУХА № N-АТМ» (лаборатория Л, объект Г; ПЛ-208, Х-73).
    Переносы и лишние пробелы между строками заголовка склеиваются, но не
    больше одного переноса (заголовок в две строки), перенос внутри слова
    («атмосфер-⏎ного») — без пробела."""
    if _TITLE_RX.search(head):
        return True
    joined = re.sub(r"(?<=[А-Яа-яЁё])[-\xad]\s*\n\s*(?=[А-Яа-яЁё])", "", head)
    return bool(_TITLE2_RX.search(joined))


# заголовок в две строки: один перенос между «протокол…» и «…атмосферного воздуха»
_TITLE2_RX = re.compile(r"протокол[^\n]{0,200}?[ \t]*\n[ \t]*[^\n]{0,60}?атмосферн\w+\s+воздух", re.I)


def _orgs(text: str) -> list[dict]:
    out = []
    for m in _ORG_RX.finditer(text):
        opf = _flat(m.group("opf"))
        low = opf.lower()
        short = ("ООО" if "ограниченной" in low else "АО" if low == "акционерное общество" else
                 "ФБУЗ" if "бюджетное учреждение здравоохранения" in low else opf.upper())
        out.append({"pos": m.start(), "end": m.end(), "full": f"{opf} «{_flat(m.group('name'))}»",
                    "short": f"{short} «{_flat(m.group('name'))}»", "key": _flat(m.group("name")).lower()})
    return out


def _lab(text: str) -> dict:
    """Лаборатория: ближайшая организация перед маркером «испытательная
    лаборатория / аккредитация»; аттестат — по маске parsers/protocol_tables."""
    try:
        from ecodoc.parsers.protocol_tables import _ATT_RX, norm_attestation
    except Exception:                      # pragma: no cover
        _ATT_RX, norm_attestation = None, None
    lab: dict = {"name": "", "full_name": "", "address": "", "certificate": "", "inn": "", "kpp": "", "ogrn": ""}
    orgs = _orgs(text)
    marks = [m.start() for m in _LAB_MARK_RX.finditer(text)]
    att_m = _ATT_RX.search(text) if _ATT_RX else None
    if att_m:
        marks.append(att_m.start())
        lab["certificate"] = norm_attestation(att_m.group(0)) if norm_attestation else _flat(att_m.group(0))
    anchor = min(marks) if marks else None
    cand = [o for o in orgs if anchor is not None and o["pos"] < anchor and anchor - o["pos"] < 2500]
    if cand:
        best = cand[-1]
        same = [o for o in orgs if o["key"] == best["key"]]
        lab["full_name"] = next((o["full"] for o in same if o["full"].lower().startswith(("общество", "акционерное", "федеральное"))), best["full"])
        lab["name"] = best["short"] if not best["full"].lower().startswith(("общество", "акционерное", "федеральное")) \
            else next((o["short"] for o in same if o["short"] != best["full"]), best["short"])
        zone = text[best["pos"]:best["pos"] + 900]
        am = _ADDR_RX.search(zone)
        if am:
            lab["address"] = _flat(am.group(1)).rstrip(" .")
        rm = _LAB_REQ_RX.search(zone)
        if rm:
            lab["inn"], lab["kpp"], lab["ogrn"] = rm.group(1), rm.group(2), rm.group(3)
    return lab


def _applicant(text: str, lab: dict) -> str:
    """Заявитель (п. 1 протокола): организация, ближайшая к слову «заявител»,
    кроме лаборатории; вёрстка ставит её строку и до, и после метки."""
    orgs = [o for o in _orgs(text) if o["key"] != (lab.get("name") or "").split("«")[-1].rstrip("»").lower()]
    marks = [m.start() for m in _APPLICANT_MARK_RX.finditer(text)]
    if not orgs or not marks:
        return ""
    best = min(orgs, key=lambda o: min(abs(o["pos"] - m) for m in marks))
    if min(abs(best["pos"] - m) for m in marks) > 1500:
        return ""
    return best["short"]


def _methods(zone: str, text: str) -> list[dict]:
    """[{code, kind}] — НД на методы в порядке появления в зоне результатов;
    kind: gas (газоанализатор) / dust (анализатор пыли, аэрозоли) / ''."""
    out: list[dict] = []
    seen: set[str] = set()
    for m in _METHOD_RX.finditer(zone):
        code = _flat(m.group(1))
        if code in seen:
            continue
        seen.add(code)
        kind = ""
        for cm in re.finditer(re.escape(code), text):
            around = text[max(0, cm.start() - 250):cm.end() + 250].lower()
            if re.search(r"газоанализатор", around):
                kind = kind or "gas"
            if re.search(r"пыл|аэрозол|взвеш", around):
                kind = "dust" if kind != "gas" else kind
        out.append({"code": code, "kind": kind})
    return out


def _cells_end(zone: str, start: int, limit: int = 80) -> int:
    """Место в зоне, где кончаются ячейки с числами за названием: числа,
    пустые ячейки («–», «н/о») и пары «± число» подряд — те же правила, что у
    cells в _occurrences."""
    toks = list(_TAIL_TOK_RX.finditer(zone, start, min(len(zone), start + limit)))
    end, k = start, 0
    while k < len(toks):
        t = toks[k].group(0)
        if _NUM_TOKEN_RX.match(t) or _EMPTY_CELL_RX.match(t):
            end = toks[k].end()
        elif t == "±" and end > start and k + 1 < len(toks) and _NUM_TOKEN_RX.match(toks[k + 1].group(0)):
            end = toks[k + 1].end()
            k += 2
            continue
        else:
            break
        k += 1
    return end


def _occurrences(zone: str) -> list[dict]:
    """Показатели в зоне результатов, каждое место отдельно, по порядку
    текста: [{code, name, raw, nums, pm, pos, end, cells, spans, before}] — имя
    вещества и числа сразу за ним (в порядке текста; какая это графа — решает
    _choose); pm — явная пара «значение ± погрешность» («0,088±0,018»),
    погрешность в nums не входит; cells — те же числа и пустые ячейки («–»,
    «н/о») подряд, для сверки с числом граф шапки; spans — место названия в
    тексте; end — конец его ячеек с числами; before — слово перед названием
    (номер строки таблицы); диапазоны приборов «(0,02-40) мг/м3» чисел не
    дают."""
    found: list[dict] = []
    taken: list[tuple[int, int]] = []
    for name, code in _catalogue():
        rx = re.compile(r"(?<![а-яё])" + r"\s+".join(re.escape(w) for w in name.split()) + r"(?![а-яё])[,;:]?",
                        re.I)
        for m in rx.finditer(zone):
            if any(a <= m.start() < b for a, b in taken):
                continue
            tail = re.sub(r"\s*±\s*", " ± ", zone[m.end():m.end() + 80]).split()
            nums: list[str] = []
            pm = None
            k = 0
            while k < len(tail):
                tok = tail[k]
                if _NUM_TOKEN_RX.match(tok):
                    nums.append(tok.rstrip(",;"))
                elif (tok == "±" and nums and pm is None and k + 1 < len(tail)
                      and _NUM_TOKEN_RX.match(tail[k + 1])):
                    pm = (nums[-1], tail[k + 1].rstrip(",;"))
                    k += 2
                    continue
                else:
                    break
                k += 1
            if not nums:
                continue
            cells: list[str] = []
            k = 0
            while k < len(tail):
                tok = tail[k]
                if _NUM_TOKEN_RX.match(tok):
                    cells.append(tok.rstrip(",;"))
                elif _EMPTY_CELL_RX.match(tok):
                    cells.append("")
                elif tok == "±" and cells and k + 1 < len(tail) and _NUM_TOKEN_RX.match(tail[k + 1]):
                    k += 2
                    continue
                else:
                    break
                k += 1
            taken.append((m.start(), m.end()))
            found.append({"code": code, "name": _canonical_name(code, _flat(m.group(0)).rstrip(",;:")),
                          "raw": _flat(m.group(0)).rstrip(",;:"), "nums": nums, "pm": pm, "pos": m.start(),
                          "end": _cells_end(zone, m.end()), "cells": cells, "spans": [(m.start(), m.end())],
                          "before": (zone[max(0, m.start() - 12):m.start()].split() or [""])[-1]})
    found.sort(key=lambda x: x["pos"])
    return found


def _merge_by_code(found: list[dict]) -> list[dict]:
    """Места одного вещества — одна запись (числа, ячейки и места названия
    подряд): строка таблицы, названная в тексте двумя именами («Массовая
    концентрация пыли 0,03» и «Взвешенные вещества, 0,5» — одна строка
    протокола лаборатории Л). Места разных точек наблюдений сливать нельзя (ЗБ-105)
    — при нескольких точках сливаются только места внутри отрезка своей
    точки (extract). places — места по отдельности [(имя, числа, место в
    таблице результатов — _mark_table_places)]; again — сколько раз среди
    мест таблицы стоит одно и то же имя: больше одного — это уже не одна
    строка под двумя именами, а несколько строк (другая точка с неузнанной
    меткой, вторая проба, вторая таблица) — число молча не берётся (extract
    ставит сомнение с числами каждого места)."""
    merged: list[dict] = []
    for f in found:
        prev = next((x for x in merged if x["code"] == f["code"]), None)
        if prev:
            prev["nums"] += f["nums"]
            prev["cells"] += f["cells"]
            prev["spans"] += f["spans"]
            prev["raw"] += " / " + f["raw"]
            prev["pm"] = prev.get("pm") or f.get("pm")
            prev["end"] = max(prev["end"], f["end"])
            prev["places"].append((f["raw"].lower(), list(f["nums"]), f.get("in_table", True)))
        else:
            merged.append({**f, "nums": list(f["nums"]), "cells": list(f["cells"]), "spans": list(f["spans"]),
                           "places": [(f["raw"].lower(), list(f["nums"]), f.get("in_table", True))]})
    for s in merged:
        # место после сносок («* ПДК справочно. Азота диоксид 0,04 среднесуточная») — не строка таблицы
        s["again"] = max(Counter(raw for raw, _nums, tab in s["places"] if tab).values(), default=1)
    return merged


def _substances(zone: str) -> list[dict]:
    """Показатели в зоне результатов, вещество — одна запись (_occurrences,
    слитые по коду): протокол с одной точкой наблюдений."""
    return _merge_by_code(_occurrences(zone))


def _value_pdk(code: str, nums: list[str]) -> tuple[str, str, str]:
    """(значение, ПДКм.р., сомнение) из чисел за показателем."""
    ref_mr, _ = _pdk(code)
    if len(nums) >= 2:
        if ref_mr:
            r = _dec(ref_mr)
            for i, n in enumerate(nums):
                if _dec(n) is not None and r is not None and _dec(n) == r:
                    value = next((x for j, x in enumerate(nums) if j != i), "")
                    return value, n, ""
        return nums[0], nums[1], ("порядок граф «значение / ПДК» справочником не подтверждён — взято: "
                                  f"значение {nums[0]}, ПДК {nums[1]}")
    return nums[0], "", ""


def _pdk_in(code: str, nums: list[str]) -> str:
    """Число за показателем, равное ПДКм.р. справочника, — иначе пусто."""
    ref = _dec(_pdk(code)[0])
    if ref is None:
        return ""
    return next((n for n in nums if _dec(n) == ref), "")


# ── графа значения по положению в таблице (ЗБ-104) ───────────────────────
# Снимок листа 2 протокола лаборатории Л № N-АТМ: графа 4 «Фактическое
# значение концентрации (См.р)» — NO₂ 0,088, пыль 0,13; графа 5 «Погрешность
# измерений U0.95» — 0,018 и 0,03; графа 6 «ПДК» — 0,2 и 0,5. Текстовый слой
# PDF ставит за названием графы 5 и 6, а графу 4 — после шапки и в обратном
# порядке строк: «первое число за названием» давало погрешность вместо
# концентрации (база, табл. 2.4 отчёта ПЭК, инвентарь эталонов). Значение
# берётся по положению в таблице:
#   * координаты слов листа (PyMuPDF): searchable PDF FineReader'а
#     (doc.ocr_path), исходный PDF с текстовым слоем (doc.path; у текста из
#     кэша исходника нет) или переданные явно (extract(doc, layout=…)).
#     Шапка — полоса подписей граф (подпись графы значения + хотя бы одна из
#     «наименование / погрешность / ПДК»), графы — по вертикальным просветам
#     между подписями. Строка показателя — полоса его названия в графе
#     наименований (название в несколько строк — одна ячейка); число графы
#     значения, погрешности и ПДК относится к показателю, только если стоит в
#     этой полосе. Строки без названия (условия измерений, нумерация граф,
#     колонтитул) — не строки данных; сноски и «Конец протокола» таблицу
#     обрывают. Название, искажённое OCR («Азага диоксид»), узнаётся по
#     сходству с названием из текста и по своим числам из текста. Число
#     сверяется с текстом протокола — есть ли оно там и не чаще ли стоит в
#     таблице, чем в тексте;
#   * сетка таблицы .docx (python-docx) — графа по подписи в шапке;
#   * явная пара «значение ± погрешность» за названием;
#   * порядок граф шапки в тексте — если чисел (и прочерков) за названием
#     столько же, сколько числовых граф, число на месте ПДК равно ПДК
#     справочника, а погрешность меньше значения;
# иначе при графе погрешности в шапке (нумерации граф с пропуском, лишних
# числовых графах) — значение пусто и сомнение в отчёте приёма, ПДК — только
# подтверждённая справочником.

_SEP = r"[\s\-‐‑–—\xad]{0,3}"   # перенос или разрыв внутри слова подписи


def _stems(*stems: str) -> str:
    """Основы слов подписи графы — с допуском переноса («Погреш-\\nность») и
    разрыва OCR («Погре шность») внутри слова."""
    return r"(?<![а-яёa-z])(?:" + "|".join(
        _SEP.join("[её]" if ch in "её" else re.escape(ch) for ch in s) for s in stems) + ")"


_VS_STEMS = ("фактическ", "измеренн", "результат", "обнаружен", "найденн", "полученн")
_VW_STEMS = ("концентрац", "значени", "содержан")
_UNC_STEMS = ("погрешн", "неопределенн", "точност", "доверительн")
_PDK_STEMS = ("норматив", "гигиеническ", "допустим")
_NAME_STEMS = ("наименован", "показател", "определяем", "веществ", "ингредиент", "загрязн", "компонент",
               "параметр", "примес")
_X_STEMS = ("кратност", "превышени", "диапазон", "фонов")
_OTHER_STEMS = ("место", "отбор", "метод", "точк", "дата", "время", "единиц", "номер", "шифр", "проб")
_CAP_X_RX = re.compile(_stems(*_X_STEMS), re.I)
_CAP_UNC_WORD_RX = re.compile(_stems(*_UNC_STEMS), re.I)
_CAP_UNC_SYM_RX = re.compile(r"(?<![a-zа-яё0-9])u\s*(?:0\s*[.,]\s*9|\(|,|(?:k|p|р)\s*=)|[±Δ∆δ]", re.I)
_CAP_VS_RX = re.compile(_stems(*_VS_STEMS), re.I)
_CAP_VW_RX = re.compile(_stems(*_VW_STEMS), re.I)
_CAP_PDK_RX = re.compile(r"(?<![а-яёa-z])(?:пдк|пду|обув)(?![а-яё])|" + _stems(*_PDK_STEMS), re.I)
_CAP_NAME_RX = re.compile(_stems(*_NAME_STEMS), re.I)
_CAP_OTHER_RX = re.compile(r"№|(?<![а-яёa-z])(?:нд|п/п)(?![а-яё])|" + _stems(*_OTHER_STEMS), re.I)
_HEAD_TITLE_RX = re.compile(r"результат\w*\s+(?:измерени|исследовани|испытани|анализ)\w*", re.I)
_HEAD_END_RX = re.compile(r"(?i:сведени\w*\s+о\s+средств|условн\w*\s+обозначени|измерени\w*\s+пров[её]л|"
                          r"примечани|«?\s*конец\s+протокол)|(?<!\S)\*+(?=[\s\-–—A-Za-zА-Яа-яЁё])|"
                          r"(?<![\d.,])\d{1,2}\.\s+[А-ЯЁ][а-яё]{2,}")
_TABLE_END_RX = re.compile(r"\s*(?:[*★]|примечани|условные\s+обозначени|«?\s*конец\s+протокол|"
                           r"(?:\d{1,2}\s*\.\s*)?измерени\w*\s+пров[её]л|(?:\d{1,2}\s*\.\s*)?исполнител|"
                           r"страница\s+\d|протокол\s+№)", re.I)
_UNIT_RX = re.compile(r"мк?г\s*/\s*(?:н\.?\s*)?д?м\s*[3³]", re.I)
_NUMBERING_RX = re.compile(r"(?<![\w.,/-])1\s+2(?:\s+\d{1,2}){2,}(?![\w.,/-])")
_WORD_NUM_RX = re.compile(r"^[<>]?\d+(?:[.,]\d+)?$")
_CELL_NUM_RX = re.compile(r"(?<![\w.,<>])[<>]?\d+(?:[.,]\d+)?(?!\w)")
_DASH_RX = re.compile(r"^(?:[-–—]+|н/о|н\.о\.?|н/д)$", re.I)
_GLUED_RX = re.compile(r"(?<=[а-яё0-9³])(?=[А-ЯЁ][а-яё])")


def _unglue(s: str) -> str:
    """Подписи соседних граф, слипшиеся в текстовом слое без пробела
    («концентрацияПогрешность», «мг/м3Погрешность»), — раздельно."""
    return _GLUED_RX.sub(" ", str(s or ""))


def _caption_kind(t: str) -> str:
    """Графа по подписи в шапке: value (значение: «Фактическое/Измеренное
    значение», «Результат измерений», «Концентрация», «Значение показателя») /
    unc (погрешность, неопределённость, U0.95, ±, Δ) / pdk / name
    (наименование показателя) / x (числовая графа не про значение: кратность
    превышения, диапазон, фон) / other («№», место отбора, НД…) / ''."""
    low = _flat(_unglue(t)).lower()
    if not low:
        return ""
    if _CAP_X_RX.search(low):
        return "x"
    vs, vw = _CAP_VS_RX.search(low), _CAP_VW_RX.search(low)
    uw, us = _CAP_UNC_WORD_RX.search(low), _CAP_UNC_SYM_RX.search(low)
    if uw or us:
        v = min((m.start() for m in (vs, vw) if m), default=None)
        pm = low.find("±")
        if v is not None and pm > v and not (uw and uw.start() < pm):
            return "value"                     # «Результат измерений ± погрешность» — значение до «±»
        return "unc"
    if vs:
        return "value"
    if _CAP_PDK_RX.search(low):
        return "pdk"
    if vw:
        return "value"
    if _CAP_NAME_RX.search(low):
        return "name"
    if _CAP_OTHER_RX.search(low):
        return "other"
    return ""


def _numkey(t: str):
    t = str(t or "").strip()
    sign = t[:1] if t[:1] in ("<", ">") else ""
    return sign, _dec(t.lstrip("<>"))


def _text_numbers(text: str) -> tuple[dict, Counter]:
    """({(знак, число): написания в тексте}, {(знак, число): сколько раз}) —
    числа текста протокола: число, прочитанное по координатам (в т. ч. OCR),
    принимается, только если оно есть в тексте, и не чаще, чем в тексте."""
    forms: dict = {}
    counts: Counter = Counter()
    for m in _CELL_NUM_RX.finditer(text or ""):
        key = _numkey(m.group(0))
        if key[1] is not None:
            counts[key] += 1
            if m.group(0) not in forms.setdefault(key, []):
                forms[key].append(m.group(0))
    return forms, counts


def _spell(forms: dict, tok: str) -> str:
    """Число листа — как оно написано в тексте протокола: то же написание
    («0,20» графы значения не превращается в «0,2» графы ПДК), иначе с
    точностью до «.»/«,» (OCR), иначе первое написание; нет в тексте — ''."""
    got = forms.get(_numkey(tok)) or []
    norm = str(tok).replace(".", ",")
    return next((f for f in got if f == tok), next((f for f in got if f.replace(".", ",") == norm),
                                                    got[0] if got else ""))


def _name_hits(text: str) -> list[tuple[str, tuple[int, int]]]:
    """[(код, (начало, конец))] — названия веществ справочника в тексте,
    длинные первыми, без перекрытий."""
    out: list[tuple[str, tuple[int, int]]] = []
    taken: list[tuple[int, int]] = []
    for name, code in _catalogue():
        rx = re.compile(r"(?<![а-яё])" + r"\s+".join(re.escape(w) for w in name.split()) + r"(?![а-яё])", re.I)
        for m in rx.finditer(text or ""):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            out.append((code, (m.start(), m.end())))
    return out


# ── шапка таблицы результатов в тексте (без координат слов) ──────────────

def _head_caps(head: str) -> list[dict]:
    """Подписи граф в тексте шапки, по порядку: [{k, a, b, pm, weak}], k — как
    в _caption_kind. Слова одной подписи склеиваются: того же рода; после
    «кратность / превышение / диапазон…»; «±» и погрешность после значения —
    одна графа «значение ± погрешность» (pm); «значение ПДК», «значение
    погрешности» — графа ПДК / погрешности (weak — подпись из одного слова
    «значение»); «…, доли ПДК» — всё ещё значение;
    со строчной буквы после подписи значения, погрешности или ПДК («значение
    показателя», «погрешность результата измерений», «ПДК (предельно
    допустимая концентрация)»). Единица измерения между словами и больше 40
    знаков — граница подписей."""
    marks: list[tuple[int, int, str]] = []
    for m_kind, rx in (("x", _CAP_X_RX), ("unc", _CAP_UNC_WORD_RX), ("sym", _CAP_UNC_SYM_RX), ("vs", _CAP_VS_RX),
                       ("vw", _CAP_VW_RX), ("pdk", _CAP_PDK_RX), ("name", _CAP_NAME_RX), ("other", _CAP_OTHER_RX)):
        for m in rx.finditer(head):
            b = m.end()
            while b < len(head) and head[b].isalpha():
                b += 1
            marks.append((m.start(), b, m_kind))
    marks.sort()
    caps: list[dict] = []
    for a, b, m_kind in marks:
        k = {"vs": "value", "vw": "value", "sym": "unc"}.get(m_kind, m_kind)
        weak = m_kind == "vw" and head[a:b].lower().startswith("значени")
        p = caps[-1] if caps else None
        if p is not None and a < p["b"]:               # совпадение внутри уже взятого слова
            continue
        gap = head[p["b"]:a] if p is not None else ""
        lower = head[a:a + 1].islower()
        if p is None or len(gap) > 40 or _UNIT_RX.search(gap):
            caps.append({"k": k, "a": a, "b": b, "pm": False, "weak": weak})
        elif p["k"] == k:
            p["b"], p["weak"] = b, p["weak"] and weak
        elif p["k"] == "x" and k in ("pdk", "value", "unc"):
            p["b"] = b
        elif p["k"] == "value" and k == "unc" and (p["pm"] or "±" in head[p["b"]:b]):
            p["b"], p["pm"] = b, True
        elif p["k"] == "value" and p["weak"] and (k == "pdk" or (k == "unc" and lower)):
            p["b"], p["k"], p["weak"] = b, k, False
        elif p["k"] == "value" and k == "pdk" and re.search(r"дол\w*\s*$", gap):
            p["b"] = b
        elif lower and p["k"] in ("value", "unc", "pdk") and k in ("value", "name"):
            p["b"] = b
        else:
            caps.append({"k": k, "a": a, "b": b, "pm": False, "weak": weak})
    return caps


def _cap_label(text: str) -> str:
    """Короткая подпись графы для отчёта: одно-два слова до знака препинания
    («Фактическое значение», «Результат измерений», «Концентрация»)."""
    m = re.match(r"\s*([А-Яа-яЁёA-Za-z]+(?:\s+[а-яёa-z]+)?)", text or "")
    return m.group(1) if m else ""


def _numbering_gap(zone: str) -> bool:
    """Нумерация граф в тексте идёт с пропуском («1 2 3 5 6 … 4»): одна из
    граф вынесена вёрсткой из строк таблицы — порядку чисел за названием
    верить нельзя."""
    for m in _NUMBERING_RX.finditer(zone or ""):
        ints: list[int] = []
        for t in m.group(0).split():
            if ints and int(t) <= ints[-1]:
                break
            ints.append(int(t))
        if len(ints) < 4 or ints[-1] > 15:
            continue
        missing = sorted(set(range(1, ints[-1] + 1)) - set(ints))
        if 1 <= len(missing) <= 2 and sum(1 for n in ints if n > missing[0]) >= 2:
            return True
    return False


def _text_head(zone: str, subs: list[dict]) -> dict:
    """Шапка таблицы результатов в тексте протокола: {caps — числовые графы
    (value / unc / pdk / x) по порядку подписей, unc — есть графа погрешности,
    unc_label — «U0.95», если так названа, label — подпись графы значения,
    units — сколько раз в шапке названа единица измерения, gap — нумерация
    граф с пропуском, short — числовых граф по единицам три и больше, а чисел
    за названием у каждого показателя меньше}. Шапка — от заголовка «Результаты
    измерений/исследований…» до первого показателя с числами, сносок («* …»,
    «Примечание»), «Конец протокола», следующего раздела и не дальше 700
    знаков: не таблица средств измерений с её «±20 %» перед результатами и не
    сноска про погрешность под таблицей. Из нескольких заголовков — тот, за
    которым больше разных подписей (при равенстве поздний); заголовка нет —
    шапка вокруг подписи графы значения. Меньше двух разных подписей и нет
    графы погрешности — шапка не найдена (caps пусто)."""
    starts = sorted(a for s in subs for a, _b in (s.get("spans") or []))

    def cut(a: int, limit: int) -> str:
        b = min([a + limit, len(zone)] + [x for x in starts if x >= a][:1])
        e = _HEAD_END_RX.search(zone, a, b)
        return _unglue(zone[a:e.start() if e else b])

    def score(caps: list[dict]) -> int:
        return len({c["k"] for c in caps} & {"name", "value", "unc", "pdk"})

    best: tuple[int, str, list[dict]] | None = None
    for t in _HEAD_TITLE_RX.finditer(zone):
        head = cut(t.end(), 700)
        caps = _head_caps(head)
        if best is None or score(caps) >= best[0]:
            best = (score(caps), head, caps)
    if best is None or best[0] < 2:
        for v in _CAP_VS_RX.finditer(zone):
            if any(a <= v.start() < b for s in subs for a, b in (s.get("spans") or [])):
                continue
            a = max([max(0, v.start() - 250)] + [b for s in subs for _a, b in (s.get("spans") or []) if b <= v.start()])
            head = _unglue(zone[a:v.start()]) + cut(v.start(), 400)
            caps = _head_caps(head)
            if best is None or score(caps) > best[0]:
                best = (score(caps), head, caps)
    head, caps = (best[1], best[2]) if best is not None else ("", [])
    if score(caps) < 2 and not any(c["k"] == "unc" or c["pm"] for c in caps):
        head, caps = "", []
    vcap = next((c for c in caps if c["k"] == "value"), None)
    label = _cap_label(head[vcap["a"]:]) if vcap else ""
    if not label:                                     # подпись графы значения вынесена за данные
        for v in _CAP_VS_RX.finditer(zone):
            if (not any(a <= v.start() < b for s in subs for a, b in (s.get("spans") or []))
                    and not any(t.start() <= v.start() < t.end() for t in _HEAD_TITLE_RX.finditer(zone))):
                label = _cap_label(zone[v.start():])
                break
    units = len(_UNIT_RX.findall(head))
    return {"caps": [c["k"] for c in caps if c["k"] in ("value", "unc", "pdk", "x")],
            "unc": any(c["k"] == "unc" or c["pm"] for c in caps),
            "unc_label": "U0.95" if re.search(r"(?<![a-zа-яё0-9])u\s*0\s*[.,]\s*95", head, re.I) else "",
            "label": label, "units": units, "gap": _numbering_gap(zone),
            "short": units >= 3 and bool(subs) and max(len(s.get("cells") or []) for s in subs) < units}


def _by_order(s: dict, th: dict) -> tuple[str, str, str] | None:
    """(значение, погрешность, ПДК) по порядку граф шапки в тексте — только
    когда порядок подтверждён: чисел и прочерков за названием столько же,
    сколько числовых граф, графа значения одна, нумерация граф без пропуска,
    число на месте ПДК равно ПДК справочника и (или) погрешность меньше
    значения. Лишнее число в конце — номер следующей строки таблицы («1 Азота
    диоксид 0,2 0,088 0,018 2 Углерода оксид…») — не графа. В протоколе
    лаборатории Л за названием 2 числа при 3 графах — None."""
    caps, cells = th.get("caps") or [], list(s.get("cells") or [])
    if (len(cells) == len(caps) + 1 and re.fullmatch(r"\d{1,2}", cells[-1])
            and re.fullmatch(r"\d{1,2}", str(s.get("before") or "")) and int(cells[-1]) == int(s["before"]) + 1):
        cells.pop()
    if (th.get("gap") or caps.count("value") != 1 or len(cells) != len(caps)
            or caps.count("unc") > 1 or caps.count("pdk") > 1):
        return None
    value, unc, pdk = (cells[caps.index(k)] if k in caps else "" for k in ("value", "unc", "pdk"))
    if not value:
        return None
    ok = False
    if pdk:
        ref = _dec(_pdk(s["code"])[0])
        if ref is None or _dec(pdk) != ref:
            return None
        ok = True
    if unc:
        v, u = _dec(value), _dec(unc)
        if value.startswith(("<", ">")) or v is None or u is None or not u < v:
            return None
        ok = True
    return (value, unc, pdk) if ok else None


def _order_clash(s: dict, th: dict) -> str:
    """Числа за названием идут не в порядке граф шапки: их столько же, сколько
    числовых граф, но на месте графы ПДК стоит не ПДК справочника, а ПДК
    справочника — на месте другой графы (графа вынесена или переставлена
    вёрсткой, подпись одной из граф не узнана). '' — такого признака нет."""
    caps, cells = th.get("caps") or [], s.get("cells") or []
    ref = _dec(_pdk(s["code"])[0])
    if ref is None or len(cells) != len(caps) or caps.count("pdk") != 1 or "value" not in caps:
        return ""
    at = cells[caps.index("pdk")]
    if at and _dec(at) != ref and any(c and _dec(c) == ref for c in cells):
        return (f"числа за названием идут не в порядке граф шапки: на месте графы ПДК — {at}, а ПДК справочника "
                f"{str(ref).replace('.', ',')} — на месте другой графы")
    return ""


# ── таблица результатов по координатам слов листа ────────────────────────

_W_KINDS = (("unc", ("погрешн", "неопредел", "точност", "доверит")),
            ("value", _VS_STEMS + _VW_STEMS),
            ("pdk", ("пдк", "пду", "обув") + _PDK_STEMS),
            ("name", _NAME_STEMS),
            ("other", _OTHER_STEMS + _X_STEMS + ("нд",)))


def _word_kind(t: str) -> tuple[str, bool]:
    """(род слова подписи шапки, сильная ли это подпись значения) — для
    поиска полосы шапки на листе; слово с переносом или оборванное OCR
    («Погреш-», «Погре») узнаётся по началу основы."""
    raw = t.strip(" .,;:*²¹³’'\"«»()[]")
    low = raw.lower().replace("ё", "е")
    if not low:
        return "", False
    if raw[:1] in "±Δ∆δ" or re.match(r"/?u\s*0[.,]?9|/?u\(", low):
        return "unc", False
    if low == "№":
        return "other", False
    cut = low.rstrip("-‐")
    for k, stems in _W_KINDS:
        for s in stems:
            if low.startswith(s) or (5 <= len(cut) < len(s) and s.startswith(cut)):
                return k, k == "value" and s in _VS_STEMS
    return "", False


def page_words(pdf_path, page_no: int = 1) -> list[tuple]:
    """Слова листа PDF с координатами (PyMuPDF): [(x0, y0, x1, y1, слово)];
    [] — нет файла, листа или текстового слоя."""
    try:
        import fitz
        with fitz.open(str(pdf_path)) as pdf:
            if not 1 <= int(page_no) <= len(pdf):
                return []
            return [tuple(w[:5]) for w in (pdf[int(page_no) - 1].get_text("words") or []) if str(w[4]).strip()]
    except Exception:
        return []


def _pdf_words(pdf_path, limit: int = 12) -> dict[int, list[tuple]]:
    """{лист: слова с координатами} первых листов PDF."""
    out: dict[int, list[tuple]] = {}
    try:
        import fitz
        with fitz.open(str(pdf_path)) as pdf:
            for n in range(min(len(pdf), limit)):
                ws = [tuple(w[:5]) for w in (pdf[n].get_text("words") or []) if str(w[4]).strip()]
                if ws:
                    out[n + 1] = ws
    except Exception:
        return {}
    return out


def _norm_words(words) -> list[dict]:
    out: list[dict] = []
    for w in words or []:
        try:
            x0, y0, x1, y1, t = float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]).strip()
        except (TypeError, ValueError, IndexError):
            continue
        if t and x1 > x0 and y1 > y0:
            k, strong = _word_kind(t)
            out.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1, "t": t, "xc": (x0 + x1) / 2, "yc": (y0 + y1) / 2,
                        "k": k, "s": strong})
    return out


def _median(xs: list[float], default: float = 0.0) -> float:
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else default


def _lines(ws: list[dict], tol: float) -> list[list[dict]]:
    """Слова → строки текста сверху вниз (по середине слова, допуск tol от
    первого слова строки), в строке — слева направо."""
    out: list[list[dict]] = []
    for w in sorted(ws, key=lambda w: (w["yc"], w["x0"])):
        if out and abs(w["yc"] - out[-1][0]["yc"]) <= tol:
            out[-1].append(w)
        else:
            out.append([w])
    return [sorted(ln, key=lambda w: w["x0"]) for ln in out]


def _head_cells(hw: list[dict], h: float) -> list[dict]:
    """Подписи граф: слова полосы шапки, разделённые вертикальными просветами
    (проекция на ось x), → [{x0, x1, ws, text, k, n}] слева направо; k —
    _caption_kind всего текста подписи (в т. ч. с переносом «Погрешно / сть»);
    n — сколько в ней подписей числовых граф (больше одной — подписи соседних
    граф слиплись без просвета, графы по такой шапке не разделить). Просвет
    не шире пробела между словами (0,36 высоты слова) — одна подпись; до 0,9
    высоты — одна, если по обе стороны подписи одного рода или с одной из
    сторон обрывок без рода («измерений,», «мг/м3», «Величина»; ближний
    просвет — первым); подписи разных граф («Фактическое значение» и
    «Погрешность» при просвете в полстроки) не сливаются."""
    def make(ws: list[dict]) -> dict:
        text = " ".join(w["t"] for ln in _lines(ws, 0.45 * h) for w in ln)
        return {"x0": min(w["x0"] for w in ws), "x1": max(w["x1"] for w in ws), "ws": ws, "text": text,
                "k": _caption_kind(text)}

    groups: list[list[dict]] = []
    edge = 0.0
    for w in sorted(hw, key=lambda w: w["x0"]):
        if groups and w["x0"] - edge <= 0.36 * h:
            groups[-1].append(w)
            edge = max(edge, w["x1"])
        else:
            groups.append([w])
            edge = w["x1"]
    cells = [make(g) for g in groups]
    while True:
        pairs = [(b["x0"] - a["x1"], i) for i, (a, b) in enumerate(zip(cells, cells[1:]))
                 if b["x0"] - a["x1"] <= 0.9 * h and (a["k"] == b["k"] or not a["k"] or not b["k"])]
        if not pairs:
            break
        _gap, i = min(pairs)
        cells[i:i + 2] = [make(cells[i]["ws"] + cells[i + 1]["ws"])]
    for c in cells:
        c["n"] = sum(1 for x in _head_caps(_unglue(c["text"])) if x["k"] in ("value", "unc", "pdk", "x"))
    return cells


def _heads(W: list[dict]) -> list[dict]:
    """Шапки таблиц результатов на листе, сверху вниз: [{cells, lo, hi}].
    Шапка — полоса вокруг слова подписи графы значения, в которой подпись
    значения — отдельная графа и есть хотя бы одна графа «наименование /
    погрешность / ПДК» (сплошной текст сносок и условных обозначений таким не
    бывает); полоса — по подписям рядом и выше первого числа под подписью
    значения. Строка-заголовок раздела («11. Результаты измерений:») — не
    подпись. Полоса, где подписи двух числовых граф слиплись в одну (без
    просвета между ними), шапкой не считается — графы по ней не разделить.
    Из пересекающихся полос — лучшая (больше граф, «Фактическое / Измеренное
    / Результат» раньше «значение / концентрация», ниже на листе); вторая
    такая же шапка ниже — вторая таблица."""
    numw = [w for w in W if _WORD_NUM_RX.match(w["t"].rstrip(".,;:*"))]
    title: set[int] = set()
    for ln in _lines(W, 0.45 * _median([w["y1"] - w["y0"] for w in W])):
        txt = " ".join(w["t"] for w in ln)
        if _HEAD_TITLE_RX.search(txt) and (re.match(r"\s*\d{1,2}\s*\.", txt) or re.search(r":\s*$", txt)):
            title.update(id(w) for w in ln)
    cands: list[dict] = []
    for va in W:
        if va["k"] != "value" or id(va) in title:
            continue
        h = va["y1"] - va["y0"]
        line = sorted((w for w in W if abs(w["yc"] - va["yc"]) <= 0.45 * h), key=lambda w: w["x0"])
        i = j = next(n for n, w in enumerate(line) if w is va)
        while i > 0 and line[i]["x0"] - line[i - 1]["x1"] <= 0.9 * h and line[i - 1]["k"] in ("", "value"):
            i -= 1
        while j + 1 < len(line) and line[j + 1]["x0"] - line[j]["x1"] <= 0.9 * h and line[j + 1]["k"] in ("", "value"):
            j += 1
        vx0, vx1 = line[i]["x0"], line[j]["x1"]
        below = [w["yc"] for w in numw
                 if w["y0"] >= va["y1"] - 0.2 * h and vx0 - 1.5 * h <= w["xc"] <= vx1 + 1.5 * h]
        stop = min([va["yc"] + 3 * h] + [y - 0.5 * h for y in below])
        spec = [w for w in W if w["k"] in ("unc", "pdk", "name") and id(w) not in title
                and -4 * h <= w["yc"] - va["yc"] and w["yc"] <= stop]
        if not spec:
            continue
        lo = min([va["yc"]] + [w["yc"] for w in spec]) - 0.6 * h
        hi = min(max([va["yc"]] + [w["yc"] for w in spec]) + 0.6 * h, max(stop, va["yc"]))
        hw = [w for w in W if lo <= w["yc"] <= hi and id(w) not in title]
        cells = _head_cells(hw, _median([w["y1"] - w["y0"] for w in hw], h))
        mine = next((c for c in cells if any(w is va for w in c["ws"])), None)
        kinds = sorted(c["k"] for c in cells if c["k"] in ("name", "value", "unc", "pdk"))
        if (mine is None or mine["k"] != "value" or not set(kinds) - {"value"}
                or any(c["n"] > 1 for c in cells)):
            continue
        cands.append({"key": (len(set(kinds)), va["s"], va["yc"]), "lo": lo, "hi": hi, "cells": cells,
                      "kinds": kinds})
    if not cands:
        return []
    cands.sort(key=lambda c: c["key"], reverse=True)
    heads = [cands[0]]
    for c in cands[1:]:
        if (c["key"][0] == cands[0]["key"][0] and c["kinds"] == cands[0]["kinds"]
                and all(c["hi"] < x["lo"] or c["lo"] > x["hi"] for x in heads)):
            heads.append(c)
    return sorted(heads, key=lambda c: c["lo"])


def _continues(a: str, b: str) -> bool:
    """Строка b графы наименований продолжает ячейку a: незакрытая скобка,
    начало со скобки, запятая или перенос в конце a."""
    a, b = a.strip(), b.strip()
    return a.count("(") > a.count(")") or b.startswith("(") or a.endswith((",", "-", "‐"))


def _body_rows(W: list[dict], head: dict, bottom: float) -> list[dict]:
    """Строки одной таблицы результатов (ниже её шапки, до сносок / «Конец
    протокола» / следующей шапки): [{y, name, codes, value, unc, pdk, amb,
    extra}] — см. _word_rows."""
    cells = sorted(head["cells"], key=lambda c: c["x0"])
    body = [w for w in W if head["hi"] < w["yc"] < bottom]
    if not body:
        return []
    h = _median([w["y1"] - w["y0"] for w in body])
    B: list[dict] = []
    for ln in _lines(body, 0.45 * h):
        if _TABLE_END_RX.match(" ".join(w["t"] for w in ln)):
            break                                     # сноски, подписи, колонтитул — таблица кончилась
        toks = [w["t"].rstrip(".") for w in ln]
        if (len(toks) >= 3 and all(re.fullmatch(r"\d{1,2}", t) for t in toks)
                and all(int(b) - int(a) == 1 for a, b in zip(toks, toks[1:]))):
            continue                                  # нумерация граф «1 2 3 …»
        B += ln
    # границы граф — посередине свободного от слов просвета между соседними подписями
    bounds: list[float] = []
    for a, b in zip(cells, cells[1:]):
        lo, hi = a["x1"], b["x0"]
        free, cur = (lo, lo), lo
        for x0, x1 in sorted((max(w["x0"], lo), min(w["x1"], hi)) for w in B if w["x1"] > lo and w["x0"] < hi):
            if x0 - cur > free[1] - free[0]:
                free = (cur, x0)
            cur = max(cur, x1)
        if hi - cur > free[1] - free[0]:
            free = (cur, hi)
        bounds.append((free[0] + free[1]) / 2 if free[1] - free[0] >= 0.5 else (lo + hi) / 2)

    def kind(w: dict) -> str:
        return cells[sum(1 for x in bounds if w["xc"] > x)]["k"]

    def tok(w: dict) -> str:
        t = w["t"].rstrip(".,;:*")
        return t if _WORD_NUM_RX.match(t) else ""

    num = [(w, tok(w), kind(w)) for w in B if tok(w) and kind(w) in ("value", "unc", "pdk")]
    names = [w for w in B if kind(w) == "name"]
    if not any(c["k"] == "name" for c in cells):       # подпись графы наименований не узнана
        names = [w for w in B if kind(w) == "" and not tok(w)]
    if not names:
        return []
    hb = _median([w["y1"] - w["y0"] for w, _t, _k in num] + [w["y1"] - w["y0"] for w in names], h)
    pad = 0.35 * hb
    # ячейки графы наименований: название из справочника (в несколько строк —
    # одна ячейка) или строка без известного названия
    nlines = _lines(names, 0.45 * hb)
    text, spans = "", []
    for li, ln in enumerate(nlines):
        for w in ln:
            text += " " if text else ""
            spans.append((len(text), len(text) + len(w["t"]), li))
            text += w["t"]
    blocks: list[dict] = []
    for code, (a, b) in _name_hits(text):
        lis = {li for s0, s1, li in spans if s0 < b and s1 > a}
        same = [x for x in blocks if x["lis"] & lis]
        blocks = [x for x in blocks if not (x["lis"] & lis)]
        blocks.append({"codes": {code}.union(*(x["codes"] for x in same)),
                       "lis": lis.union(*(x["lis"] for x in same)), "hit": True})
    used = {li for x in blocks for li in x["lis"]}
    blocks += [{"codes": set(), "lis": {li}, "hit": False} for li in range(len(nlines)) if li not in used]
    for x in blocks:
        ws = [w for li in x["lis"] for w in nlines[li]]
        x["y0"], x["y1"] = min(w["y0"] for w in ws), max(w["y1"] for w in ws)
    blocks.sort(key=lambda x: x["y0"])

    def own(x: dict) -> bool:
        """У ячейки есть своё: название из справочника или число в её строках."""
        return x["hit"] or any(x["y0"] + 0.2 * hb <= w["yc"] <= x["y1"] - 0.2 * hb for w, _t, _k in num)

    def join(dst: dict, src: dict) -> None:
        dst["lis"] |= src["lis"]
        dst["codes"] |= src["codes"]
        dst["hit"] = dst["hit"] or src["hit"]
        dst["y0"], dst["y1"] = min(dst["y0"], src["y0"]), max(dst["y1"], src["y1"])
        dst["text"] = " ".join(w["t"] for li in sorted(dst["lis"]) for w in nlines[li])
        dst["own"] = own(dst)

    # строка без своего названия и без своих чисел — продолжение соседней
    # ячейки (перенос названия, число по центру ячейки), если нижняя из двух
    # строк начинается не с прописной буквы (с прописной — новое название);
    # строка с названием из справочника и строка со своими числами не сливаются
    # никогда — у строки «н/о» не появится число соседа
    for x in blocks:
        x["text"] = " ".join(w["t"] for li in sorted(x["lis"]) for w in nlines[li])
        x["own"] = own(x)
    i = 0
    while i < len(blocks):
        x = blocks[i]
        up = blocks[i - 1] if i > 0 and x["y0"] - blocks[i - 1]["y1"] <= 0.8 * hb else None
        dn = blocks[i + 1] if i + 1 < len(blocks) and blocks[i + 1]["y0"] - x["y1"] <= 0.8 * hb else None
        if up is not None and x["text"][:1].isupper():
            up = None
        if dn is not None and dn["text"][:1].isupper():
            dn = None
        if x["own"] or (up is None and dn is None):
            i += 1
            continue
        to = up if up is not None else dn
        if up is not None and dn is not None:
            yc = (x["y0"] + x["y1"]) / 2
            b_up = any(up["y1"] - 0.2 * hb < w["yc"] < yc - 0.3 * hb for w, _t, _k in num)
            b_dn = any(yc + 0.3 * hb < w["yc"] < dn["y0"] + 0.2 * hb for w, _t, _k in num)
            if (b_dn and not b_up) or (b_dn == b_up and dn["y0"] - x["y1"] < x["y0"] - up["y1"]):
                to = dn
        join(to, x)
        del blocks[i]
        i = 0
    i = 1
    while i < len(blocks):                             # «Углерод оксид (Углерод окись; / углерод моноокись)»
        up, x = blocks[i - 1], blocks[i]
        if (not x["hit"] and x["y0"] - up["y1"] <= 0.8 * hb and _continues(up["text"], x["text"])
                and not any(k == "value" and up["y0"] - pad <= w["yc"] <= up["y1"] + pad for w, _t, k in num)):
            join(up, x)
            del blocks[i]
            continue
        i += 1
    # число — показателю, в полосе ячейки которого оно стоит
    rows = [{"y": (x["y0"] + x["y1"]) / 2, "name": x["text"], "codes": set(x["codes"]), "value": [], "unc": [],
             "pdk": [], "amb": [], "extra": []} for x in blocks]
    orphans: list[tuple[dict, str]] = []
    for w, t, k in num:
        at = [n for n, x in enumerate(blocks) if x["y0"] - pad <= w["yc"] <= x["y1"] + pad]
        if len(at) > 1:
            strict = [n for n in at if blocks[n]["y0"] <= w["yc"] <= blocks[n]["y1"]]
            at = strict if len(strict) == 1 else at
        if len(at) == 1:
            rows[at[0]][k].append(t)
        elif k == "value":
            if at:
                for n in at:
                    rows[n]["amb"].append(t)
            else:
                orphans.append((w, t))
    # число графы значения без названия вплотную к строке показателя (объединённая
    # ячейка названия на несколько строк значений) — сомнение для этой строки;
    # строка с текстом в числовых графах (условия измерений) — не строка данных
    for w, t in orphans:
        same = [x for x in B if abs(x["yc"] - w["yc"]) <= 0.45 * h and kind(x) in ("value", "unc", "pdk", "x")]
        if any(not tok(x) and not _DASH_RX.match(x["t"]) for x in same):
            continue
        above = [n for n, x in enumerate(blocks) if x["y1"] < w["yc"]]
        under = [n for n, x in enumerate(blocks) if x["y0"] > w["yc"]]
        for n in above[-1:] + under[:1]:
            x = blocks[n]
            if x["hit"] and max(x["y0"] - w["yc"], w["yc"] - x["y1"]) <= 2.0 * hb:
                rows[n]["extra"].append(t)
    return [r for r in rows if r["codes"] or r["value"] or r["unc"] or r["pdk"]]


def _word_rows(words) -> list[dict]:
    """Строки таблицы результатов по координатам слов листа: [{y, name,
    codes: {код по названию}, value, unc, pdk: [числа граф в полосе ячейки
    названия], amb: [числа графы значения между двумя строками], extra:
    [числа графы значения без названия рядом со строкой]}]. Строка — ячейка
    графы наименований (название из справочника, в т. ч. в несколько строк,
    или строка без известного названия — со своими числами, чтобы они не
    достались соседу); число относится к строке, только если его середина
    лежит в полосе этой ячейки (± 0,35 высоты строки). Нумерация граф,
    строки после сносок и «Конец протокола» в таблицу не входят. [] — шапка
    таблицы на листе не найдена."""
    W = _norm_words(words)
    heads = _heads(W) if W else []
    rows: list[dict] = []
    for i, hd in enumerate(heads):
        rows += _body_rows(W, hd, heads[i + 1]["lo"] if i + 1 < len(heads) else float("inf"))
    return rows


def _cell_nums(t: str, kind: str) -> list[str]:
    t = _flat(t)
    if kind == "value" and "±" in t:                 # «0,088 ± 0,018» в графе значения
        return _CELL_NUM_RX.findall(t.split("±", 1)[0])[-1:]
    return _CELL_NUM_RX.findall(t.replace("±", " "))


def _docx_rows(path) -> list[dict]:
    """Строки таблицы результатов из .docx (python-docx): графа — по подписи
    в шапке (_caption_kind; в многострочной шапке — нижняя непустая подпись
    графы), показатель — по названию в графе наименований; объединённая ячейка
    считается один раз. Строка шапки — без названий веществ и без чисел
    (строка данных с неизвестным веществом и нумерация граф шапку не меняют);
    строка-заголовок во всю ширину таблицы — не подписи граф.
    Строка с числами без вещества справочника («Метан | 12,5 | 2,5 | 50»,
    ЗБ-106) — тоже строка таблицы, с пустым codes: название — из графы
    наименований (подпись графы узнана) и похоже на название показателя
    (_row_name: не нумерация граф, не условия измерений). point — номер
    точки, если в строке есть ячейка с меткой «Т.N – …»."""
    try:
        from docx import Document
        tables = Document(str(path)).tables
    except Exception:
        return []
    out: list[dict] = []
    for tb in tables:
        kinds: dict[int, str] = {}
        data = []
        rest = []
        for n, row in enumerate(tb.rows):
            cells = list(row.cells)
            texts = [_flat(c.text) for c in cells]
            codes = [{c for c, _span in _name_hits(t)} for t in texts]
            if "value" in kinds.values() and any(codes):
                data.append((n, cells, texts, codes))
                continue
            wide = len(cells) > 1 and len({id(getattr(c, "_tc", c)) for c in cells}) == 1
            numeric = any(_CELL_NUM_RX.fullmatch(t) for t in texts)
            if "value" in kinds.values() and numeric and not wide and not any(codes):
                rest.append((n, cells, texts, codes))      # вещества вне справочника; шапку не меняет
                continue
            if data or any(codes) or numeric or wide:
                continue
            ks = [_caption_kind(t) for t in texts]
            if kinds or ("value" in ks and {"name", "unc", "pdk"} & set(ks)):
                kinds.update({j: k for j, k in enumerate(ks) if k})
        if "value" not in kinds.values():
            continue
        name_cols = [j for j, k in kinds.items() if k == "name"]
        for _n, cells, texts, codes in sorted(data + rest, key=lambda x: x[0]):
            cols = [j for j in (name_cols or range(len(texts))) if j < len(texts)]
            got = set().union(*(codes[j] for j in cols))
            if got:
                name = " ".join(texts[j] for j in cols if codes[j])
            else:
                name = " ".join(texts[j] for j in name_cols if j < len(texts) and texts[j])
                if any(codes) or not name_cols or not _row_name(name):
                    continue
            point = ""
            for t in texts:
                pm = _POINT_RX.match(t) or _POINT_LINE_RX.match(t)
                if pm and not _is_phone(t, pm):
                    point = _point_no(pm)
                    break
            r = {"y": 0.0, "name": name, "codes": got, "value": [], "unc": [], "pdk": [], "amb": [], "extra": [],
                 "point": point}
            seen: set = set()
            for j, k in sorted(kinds.items()):
                tc = id(getattr(cells[j], "_tc", cells[j])) if j < len(cells) else None
                if k in ("value", "unc", "pdk") and tc is not None and tc not in seen:
                    seen.add(tc)
                    r[k] += _cell_nums(texts[j], k)
            if got or r["value"] or r["unc"] or r["pdk"]:
                out.append(r)
    return out


def _layout_file(doc):
    """Файл, по которому видны положения граф: searchable PDF FineReader'а
    (doc.ocr_path, листы 1:1 с doc.pages), исходный PDF или .docx (doc.path);
    у текста из кэша исходника нет — None."""
    for attr in ("ocr_path", "path"):
        p = getattr(doc, attr, None)
        if not p:
            continue
        try:
            p = Path(p)
            if p.suffix.lower() in (".pdf", ".docx") and p.is_file():
                return p
        except (OSError, TypeError, ValueError):
            continue
    return None


def _table_rows(doc, layout: dict | None) -> tuple[list[dict], str, str]:
    """(строки таблицы результатов с графами по положению, как получены,
    причина, если строк нет)."""
    try:
        if layout:
            rows = [r for _p, ws in sorted(layout.items()) for r in _word_rows(ws)]
            return rows, "координаты слов", ("" if rows else "по координатам слов таблица результатов не найдена")
        src = _layout_file(doc)
        if src is None:
            suffix = Path(str(getattr(doc, "path", "") or "")).suffix.lower()
            return [], "", ("координат слов нет: текст из кэша, исходного файла нет" if getattr(doc, "from_cache", False)
                            else f"положения граф по формату {suffix} не определяются"
                            if suffix and suffix not in (".pdf", ".docx")
                            else "координат слов нет: исходного файла нет")
        if src.suffix.lower() == ".docx":
            rows = _docx_rows(src)
            return rows, "таблица docx", ("" if rows else "в таблицах .docx шапка с графой значения не найдена")
        rows = [r for _n, ws in sorted(_pdf_words(src).items()) for r in _word_rows(ws)]
        return rows, "координаты слов", ("" if rows else "по координатам слов PDF таблица результатов не найдена")
    except Exception as e:                       # разбор положений граф не рушит приём
        return [], "", f"положения граф не разобраны ({str(e)[:60]})"


def _name_ratio(code: str, raw: str, text: str) -> float:
    """Сходство названия строки таблицы (как его прочитал OCR: «Азага
    диоксид») с названием показателя из текста протокола и справочника."""
    def norm(s: str) -> str:
        return re.sub(r"[^а-яёa-z0-9]+", " ", str(s or "").lower()).strip()

    t = norm(text)
    names = {norm(p) for p in str(raw or "").split(" / ")} | {norm(n) for n, c in _catalogue() if c == code}
    return max((SequenceMatcher(None, t, n).ratio() for n in names if n), default=0.0) if t else 0.0


def _resolve(subs: list[dict], rows: list[dict], forms: dict, counts: Counter, how: str,
             used: set | None = None) -> dict:
    """{ключ: {value, unc, pdk, how} | {why, row}} — графы показателя по строке
    таблицы; ключ — код вещества, а у показателя одной из нескольких точек —
    его key (точка, код). Строка — по названию (codes); названия нет (OCR
    исказил) — строка без известного названия, похожая на него по написанию
    (≥ 0,7) и содержащая все числа, стоящие за названием в тексте (и это не
    одна только ПДК справочника). row=True — строка найдена, а значение не
    определено (тексту тогда не верим): несколько строк, строка у двух
    показателей, в графе значения не одно число, число между строками или без
    названия рядом, числа нет в тексте или в таблице оно стоит чаще, чем в
    тексте (OCR прочитал одно число как другое). multi=True — показатель стоит
    в нескольких строках таблицы, а по тексту он один (одна точка, метки
    других точек не узнаны): какая строка нужна, не определено — тогда не
    берётся и пара «значение ± погрешность» из текста (она — первой из этих
    строк, _choose). У показателя, разделённого по точкам (of > 1), пара стоит
    в тексте своей точки и берётся, как раньше.
    Несколько точек с одним веществом (ЗБ-105; у записи of > 1 — столько точек
    с ним, nth — которая по порядку, seg_nums — числа текста этой точки):
    строка точки — nth-я по порядку строк таблицы с этим веществом, только если
    таких строк столько же, сколько точек, и все числа строки стоят в тексте
    у этой точки; иначе row=True («показатель стоит в нескольких строках»).
    used — сюда складываются номера строк таблицы, отнесённых к показателям
    (остальные строки с числами — показатели, не попавшие в базу, ЗБ-106)."""
    rc = Counter(_numkey(n) for r in rows for n in r["value"] + r["unc"] + r["pdk"])
    over = {k for k, n in rc.items() if k[1] is not None and n > counts.get(k, 0)}

    def one(xs: list[str]) -> str:
        return _spell(forms, xs[0]) if len(xs) == 1 and _numkey(xs[0]) not in over else ""

    out: dict = {}
    pick: dict = {}
    for s in subs:
        code = s["code"]
        key = s.get("key", code)
        idx = [i for i, r in enumerate(rows) if code in r["codes"]]
        if used is not None:
            used.update(idx)
        if idx and int(s.get("of") or 1) > 1:
            mine = idx[s["nth"]] if len(idx) == s["of"] else None
            if mine is None or not ({_numkey(n) for n in rows[mine]["value"] + rows[mine]["unc"] + rows[mine]["pdk"]}
                                    <= set(s.get("seg_nums") or ())):
                out[key] = {"why": (f"показатель стоит в нескольких строках таблицы ({len(idx)}), точек с ним — "
                                    f"{s['of']}: строка этой точки по положению не определена"), "row": True}
                continue
            idx = [mine]
        if not idx:
            sig = {k for k in (_numkey(n) for n in s["nums"]) if k[1] is not None}
            ref = _dec(_pdk(code)[0])
            if len(sig) >= 2 or any(k[1] != ref for k in sig):
                cand = sorted(((_name_ratio(code, s["raw"], r.get("name") or ""), i) for i, r in enumerate(rows)
                               if not r["codes"] and sig <= {_numkey(n) for n in r["value"] + r["unc"] + r["pdk"]}),
                              reverse=True)
                cand = [(q, i) for q, i in cand if q >= 0.7]
                idx = [i for _q, i in cand[:1]] if len(cand) == 1 or (cand and cand[0][0] - cand[1][0] >= 0.08) \
                    else [i for _q, i in cand]
                if used is not None:
                    used.update(idx)
        if len(idx) == 1:
            pick[key] = idx[0]
        elif idx:
            out[key] = {"why": "показатель стоит в нескольких строках таблицы", "row": True, "multi": True}
        else:
            out[key] = {"why": "строка показателя по положению в таблице не найдена", "row": False}
    for key, i in pick.items():
        r = rows[i]
        if sum(1 for j in pick.values() if j == i) > 1 or len(r["codes"]) > 1:
            why = "одна строка таблицы приходится на несколько показателей"
        elif r.get("amb"):
            why = f"число {', '.join(r['amb'])} графы значения стоит между двумя строками таблицы"
        elif r.get("extra"):
            why = f"в графе значения рядом со строкой есть числа без названия показателя: {', '.join(r['extra'])}"
        elif len(r["value"]) != 1:
            why = "в графе значения строки " + ("нет числа" if not r["value"]
                                               else "несколько чисел: " + ", ".join(r["value"]))
        elif not _spell(forms, r["value"][0]):
            why = f"число {r['value'][0]} графы значения не найдено в тексте протокола"
        elif _numkey(r["value"][0]) in over:
            k = _numkey(r["value"][0])
            why = (f"число {r['value'][0]} по координатам стоит в таблице {rc[k]} раз(а), а в тексте протокола — "
                   f"{counts.get(k, 0)}: чтение листа расходится с текстом")
        else:
            out[key] = {"value": _spell(forms, r["value"][0]), "unc": one(r["unc"]), "pdk": one(r["pdk"]),
                         "how": how}
            continue
        out[key] = {"why": why, "row": True}
    return out


def _choose(s: dict, got: dict | None, th: dict, page: int) -> dict:
    """{value, pdk_mr, uncertainty, doubt, how} показателя: по положению в
    таблице (got — из _resolve); из пары «значение ± погрешность» (кроме
    показателя, стоящего в нескольких строках таблицы: пара в тексте — первой
    из них, а какая строка нужна, не определено, — пусто с сомнением); по порядку
    граф шапки в тексте (_by_order); пусто с сомнением — строка в таблице
    найдена, а значение по ней не определено, либо в шапке есть графа
    погрешности / нумерация граф с пропуском / числовых граф больше, чем
    чисел за названием / ПДК справочника стоит не на месте графы ПДК
    (_order_clash), либо за названием одно число, равное ПДК, при графах
    «значение» и «ПДК»; иначе по тексту, как раньше (_value_pdk)."""
    code, nums = s["code"], s["nums"]
    got = got or {}
    if got.get("value"):
        return {"value": got["value"], "pdk_mr": got.get("pdk") or _pdk_in(code, nums),
                "uncertainty": got.get("unc") or "", "doubt": "", "how": got["how"]}
    if s.get("pm") and not got.get("multi"):
        value, unc = s["pm"]
        return {"value": value, "pdk_mr": _pdk_in(code, [n for n in nums if n != value]), "uncertainty": unc,
                "doubt": "", "how": "значение ± погрешность"}
    lab = f"графа «{th['label']}»" if th.get("label") else "графа значения (концентрации)"
    seen = f"за названием в тексте {', '.join(nums)}"
    tail = f"; значение не взято — внесите по листу {page} протокола"
    why = got.get("why", "")
    empty = {"value": "", "pdk_mr": _pdk_in(code, nums), "uncertainty": "", "how": ""}
    if got.get("row"):
        return {**empty, "doubt": f"{lab} не определена: {why} ({seen}){tail}"}
    by = _by_order(s, th)
    if by:
        return {"value": by[0], "pdk_mr": by[2] or _pdk_in(code, nums), "uncertainty": by[1], "doubt": "",
                "how": "порядок граф шапки"}
    reason = ("в таблице есть графа погрешности" + (f" ({th['unc_label']})" if th.get("unc_label") else "")
              if th.get("unc") else
              "нумерация граф в тексте идёт с пропуском — одна из граф вынесена из строк таблицы"
              if th.get("gap") else
              f"числовых граф в шапке (по единицам измерения) — {th['units']}, чисел за названием меньше"
              if th.get("short") else _order_clash(s, th))
    if reason:
        return {**empty, "doubt": (f"{lab} не определена: {reason}, {seen} — какое из чисел концентрация, по тексту "
                                   "не различить" + (f" ({why})" if why else "") + tail)}
    ref = _dec(_pdk(code)[0])
    if len(nums) == 1 and ref is not None and _dec(nums[0]) == ref and "pdk" in (th.get("caps") or []):
        return {**empty, "doubt": (f"{lab} не определена: за названием в тексте одно число {nums[0]}, равное ПДК "
                                   "справочника, — концентрация это или ПДК, по тексту не различить"
                                   + (f" ({why})" if why else "") + tail)}
    value, pdk, doubt = _value_pdk(code, nums)
    return {"value": value, "pdk_mr": pdk, "uncertainty": "", "doubt": doubt, "how": "текст"}


def _clean_address(s: str) -> str:
    s = re.sub(r"(\w)-\s+(?=[А-ЯЁ])", r"\1-", s)                 # «Санкт- Петербург»
    s = re.sub(r"кад\.?\s*№\s*", "кад. № ", s, flags=re.I)
    s = re.sub(r"\s+,", ",", _flat(s))
    return s.strip(" ,;")


def _point_no(m) -> str:
    """Номер точки из совпадения _POINT_RX / _POINT_LINE_RX."""
    return str(next((g for g in m.groups() if g), ""))


def _is_phone(text: str, m) -> bool:
    """Совпадение метки точки — на самом деле телефон: «т. 8-812-000-00-00»,
    «т. 8 (812) 000-00-00», «т. 2-34-56»."""
    return bool(_PHONE_TAIL_RX.match(text, m.end()) or _PHONE_SHORT_RX.match(text, m.start()))


def _points(zone: str, line_starts=()) -> list[dict]:
    """Метки точек наблюдений в зоне результатов («Т.1 – …», «точка № 2: …»,
    «ТИ №1 – …», «Пост №3: …», «КТ-1 – …», «Точка №2 жилая застройка» —
    _POINT_RX): [{point_no, address, coords, cadastral, seg, at, desc_end}].
    line_starts — начала строк (ячеек) текста в зоне: с начала строки метка
    узнаётся и без «№» и тире («Точка 2 жилая застройка», «Точка 1.»,
    «Т.1 (59.88, 30.45)» — _POINT_LINE_RX). Телефон («т. 8-812-000-00-00»,
    «т. 2-34-56») — не метка точки: при нескольких точках числа
    пишутся только с подтверждённой привязкой (ЗБ-105), и ложная «точка 8»
    оставила бы без значений единственную настоящую."""
    starts = [m for m in _POINT_RX.finditer(zone) if not _is_phone(zone, m)]
    for ls in sorted(set(line_starts or ())):
        m = _POINT_LINE_RX.match(zone, ls)
        if m and not _is_phone(zone, m) and not any(x.start() < m.end() and m.start() < x.end() for x in starts):
            starts.append(m)
    starts.sort(key=lambda m: m.start())
    out = []
    for i, m in enumerate(starts):
        seg_end = starts[i + 1].start() if i + 1 < len(starts) else len(zone)
        seg = zone[m.end():seg_end]
        no = _point_no(m)
        cm = _COORDS_RX.search(seg)
        coords = f"{cm.group(1).replace(',', '.')}, {cm.group(2).replace(',', '.')}" if cm else ""
        desc = seg[:cm.start()] if cm else seg
        # описание места — до первого НД/числа/конца протокола
        cut = re.search(r"\s(?:[А-ЯA-Z]{3,6}\s+\d{5,7}\.|ПНД\s*Ф|ГОСТ|РД\s*\d|МУК|<?\d+[.,]\d+\s|«Конец)", desc)
        if cut and not cm:
            desc = desc[:cut.start()]
        cad = _CAD_RX.search(desc)
        out.append({"point_no": str(no), "address": _clean_address(desc), "coords": coords,
                    "cadastral": ":".join(cad.groups()) if cad else "",
                    "seg": (m.start(), seg_end), "at": m.end(),
                    "desc_end": m.end() + cm.end() if cm else m.end()})
    return out


# ── несколько точек наблюдений (ЗБ-105) ──────────────────────────────────
# Протокол с двумя точками (Т.1 и Т.2, у каждой свои NO₂ и CO): места одного
# вещества сливались по коду на весь протокол, и точке без «своих» показателей
# приписывались все показатели со значениями первой точки. Теперь при
# нескольких точках (разные номера) показатели делятся по отрезкам текста
# своих точек (от метки «Т.N –» до следующей метки) и число пишется точке,
# только когда привязка подтверждена: у каждой точки в её отрезке есть свои
# показатели и ни одного показателя нет до первой метки. В протоколе лаборатории Л
# строки таблицы стоят в тексте ДО метки «Т.1 –» (вёрстка выносит ячейку места
# отбора) — при двух точках такой текст привязки не даёт: значения пусты, по
# строке «точка × вещество» с сомнением, а не числа чужой точки. По
# координатам слов строка точки — по порядку строк таблицы с этим веществом
# (_resolve). Один номер точки, названный дважды (перечень мест отбора и
# строка таблицы), — одна точка.

def _point_groups(pts: list[dict]) -> list[dict]:
    """Точки по номерам, в порядке первого упоминания: [{point_no, address,
    coords, cadastral, segs: [отрезки текста точки]}]. Описание — первого
    упоминания; если у него нет координат (адреса), а у следующего есть —
    следующего."""
    groups: dict[str, dict] = {}
    for p in pts:
        g = groups.get(p["point_no"])
        if g is None:
            groups[p["point_no"]] = {"point_no": p["point_no"], "address": p["address"], "coords": p["coords"],
                                     "cadastral": p["cadastral"], "segs": [p["seg"]]}
            continue
        g["segs"].append(p["seg"])
        if (p["coords"] and not g["coords"]) or (p["address"] and not g["address"]):
            g.update(address=p["address"], coords=p["coords"] or g["coords"],
                     cadastral=p["cadastral"] or g["cadastral"])
        elif p["cadastral"] and not g["cadastral"]:
            g["cadastral"] = p["cadastral"]
    return list(groups.values())


def _table_ends(zone: str, first: int) -> list[int]:
    """Места после первой строки показателя (first), где таблица результатов
    кончается: сноска «* …», «Примечание: …», «Условные обозначения»,
    «Измерения провёл», «Конец протокола» (_ZONE_END_RX). Слово «Примечание»
    без двоеточия, точки или тире за ним — подпись графы таблицы, а не сноска;
    звёздочка, за которой идёт не текст, а число («0,088 * 0,2»), — знак
    сноски в ячейке, а не сама сноска."""
    return [m.start() for m in _ZONE_END_RX.finditer(zone, first)
            if not (m.group(0).lower().startswith("примечани")
                    and not re.match(r"[а-яё]*\s*[:.–—-]", zone[m.end():m.end() + 12], re.I))
            and not (m.group(0).startswith("*")
                     and not re.match(r"[\s\-–—]*[A-Za-zА-Яа-яЁё]", zone[m.end():m.end() + 6]))]


def _in_table(zone: str, ends: list[int], labels, pos: int) -> bool:
    """Место pos стоит в таблице результатов: до первой отметки конца таблицы
    (_table_ends) либо после отметки, за которой таблица начинается заново —
    подпись графы значения или заголовок «Результаты измерений…» (в т. ч. в
    колонтитуле следующего листа) либо метка точки (labels — начала меток).
    Иначе это пояснение под таблицей («* ПДК справочно. Азота диоксид 0,04
    среднесуточная»). В сомнительном случае место считается строкой таблицы:
    лишнее сомнение безопаснее молча слитых или потерянных строк."""
    e = max((x for x in ends if x <= pos), default=None)
    return e is None or bool(_CAP_VS_RX.search(zone, e, pos)) or any(e <= x <= pos for x in labels)


def _mark_table_places(zone: str, occ: list[dict], labels=()) -> None:
    """Каждому месту показателя — in_table: стоит ли оно в таблице результатов
    (_in_table). Место под таблицей, после сносок, — не строка таблицы и
    повтором показателя не считается (_merge_by_code: again)."""
    if not occ:
        return
    ends = _table_ends(zone, min(o["pos"] for o in occ))
    for o in occ:
        o["in_table"] = _in_table(zone, ends, labels, o["pos"])


# ── строки таблицы, не попавшие в показатели (ЗБ-106) ────────────────────
# «Метан 12,5 50» и «Пропан-бутан 3 10» рядом с «Азота диоксид 0,088 0,2»:
# веществ нет в справочнике программы (core/refdata) и в синонимах — строки
# пропадали без следа. Так же пропадала строка с известным названием, за
# которым числа стоят не сразу («Азота диоксид (двуокись азота) 0,088 0,2»).
# Выдумывать код и ПДК нельзя — строка в базу не пишется, но называется в
# отчёте приёма (✖ с причиной) и в сомнениях разбора: «принято + отклонено +
# сомнения = пришло». Строка узнаётся по форме (с начала строки текста:
# необязательный номер, название с прописной буквы, за ним числа) и по месту:
# между строками известных показателей или вплотную к ним (между строками —
# только номер строки и шифр НД); подписи граф, условия измерений, приборы,
# адрес точки, сноски и колонтитул строками не считаются. По координатам слов
# — строки таблицы с числами, не отнесённые ни к одному показателю.

_ROW_TOK_RX = re.compile(r"\S+")
_ROW_NO_RX = re.compile(r"\d{1,2}[.)]?")
_ROW_NAME_RX = re.compile(r"[А-ЯЁA-Z][а-яёa-z]{2,}")
_ROW_RANGE_RX = re.compile(r"\d\s*[-–—]\s*\d+(?:[.,]\d+)?\s*\)?\s*мк?г\s*/", re.I)   # диапазон прибора «(0,02-40) мг/м3»
_ROW_BAD_CHARS = frozenset(":№«»=@\"“”")
_ROW_ADDR_RX = re.compile(r"(?:ул|улица|дом|д|г|гор|город|пр|пр-т|просп|проспект|пер|переулок|наб|набережная|шоссе|"
                          r"литера?|лит|корп|корпус|строение|уч|участок|участка|кад|обл|область|район|р-н|пос|"
                          r"пос[её]лок|дер|деревня|село|кв|оф|офис|тел|факс|инн|кпп|огрн)\.?,?", re.I)
_ROW_STOP_RX = re.compile(
    r"(?:лист(?:а|ов|ы)?|страниц\w*|стр|всего|итого|приложени\w*|таблиц\w*|форм[аыу]?|рисун\w*|рис|экземпляр\w*|"
    r"экз|протокол\w*|договор\w*|заявк\w*|акт\w{0,2}|свидетельств\w*|поверк\w*|заводск\w*|диапазон\w*|"
    r"температур\w*|влажност\w*|давлени\w*|скорост\w*|направлени\w*|ветер|ветра|штиль|погод\w*|облачност\w*|"
    r"осадк\w*|услови\w*|время|времени|дата|даты|период\w*|срок\w*|номер\w*|шифр\w*|проб[аыу]?|точк\w*|мест[оа]|"
    r"пункт\w*|пост|постановлени\w*|приказ\w*|"
    r"адрес\w*|телефон\w*|примечани\w*|результат\w*|измерени\w*|исследовани\w*|испытани\w*|наименовани\w*|"
    r"показател\w*|определяем\w*|ингредиент\w*|компонент\w*|параметр\w*|загрязняющ\w*|веществ\w*|примес\w*|"
    r"газоанализатор\w*|анализатор\w*|секундомер\w*|барометр\w*|термометр\w*|гигрометр\w*|термогигрометр\w*|"
    r"анемометр\w*|метеометр\w*|метеоскоп\w*|аспиратор\w*|прибор\w*|средств\w*|измерител\w*|весы|рулетк\w*|"
    r"пробоотборн\w*|хроматограф\w*|фотометр\w*|спектрофотометр\w*|дальномер\w*|навигатор\w*|ведущ\w*|"
    r"специалист\w*|инженер\w*|начальник\w*|руководител\w*|директор\w*|лаборант\w*|исполнител\w*)", re.I)
_ZONE_END_RX = re.compile(r"(?i:примечани|условн\w*\s+обозначени|измерени\w*\s+пров[её]л|«?\s*конец\s+протокол)|"
                          r"(?<!\S)\*+(?=[\s\-–—A-Za-zА-Яа-яЁё])")
# условия измерений, названные не с первого слова («Атмосферное давление 756», «Относительная влажность воздуха 65»,
# «Средняя скорость ветра 2,1»): в названиях загрязняющих веществ этих слов нет
_ROW_METEO_RX = re.compile(r"(?:давлени\w*|влажност\w*|температур\w*|ветер|ветр(?:а|у|ом|е)|штиль|облачност\w*|"
                           r"осадк\w*)", re.I)


def _flat_lines(text: str, cells: bool = False) -> tuple[str, list[int]]:
    """(_flat(text), места в нём, где в исходном тексте начинается строка) —
    строка таблицы результатов в тексте начинается с новой строки. cells —
    вместо начал строк начала ячеек: в тексте .docx / .xlsx / .xls ячейки
    строки таблицы разделены табуляцией (начало строки — тоже начало ячейки)."""
    out, starts = "", []
    for line in str(text or "").split("\n"):
        f = _flat(line)
        if not f:
            continue
        if out:
            out += " "
        if cells:
            pos = len(out)
            for part in line.split("\t"):
                p = _flat(part)
                if p:
                    starts.append(pos)
                    pos += len(p) + 1
        else:
            starts.append(len(out))
        out += f
    return out, starts


def _row_name(raw: str) -> str:
    """Название строки-кандидата без единицы измерения и знаков в конце; '' —
    это не название показателя (подпись графы, адрес, прибор, условия
    измерений, колонтитул…)."""
    toks = _flat(raw).split()
    if _ROW_RANGE_RX.search(" ".join(toks)):
        return ""
    while toks and (_UNIT_RX.fullmatch(toks[-1].strip(",;*")) or not re.search(r"[A-Za-zА-Яа-яЁё]", toks[-1])):
        toks.pop()
    name = " ".join(toks).strip(" ,;.*")
    if not toks or not _ROW_NAME_RX.match(toks[0]) or len(toks) > 8 or len(name) > 90:
        return ""
    if set(name) & _ROW_BAD_CHARS or any(_ROW_ADDR_RX.fullmatch(t) for t in toks):
        return ""
    if _ROW_STOP_RX.fullmatch(re.sub(r"[^А-Яа-яЁёA-Za-z-]+$", "", toks[0])):
        return ""
    if any(_ROW_METEO_RX.fullmatch(t.strip(",;.()")) for t in toks):
        return ""                                          # «Атмосферное давление», «Относительная влажность воздуха»
    return name


def _cell_start(tok: str) -> bool:
    """Слово — начало ячеек с числами за названием: число, пустая ячейка
    («–», «н/о») или «значение±погрешность», записанные слитно («12,5±2,5» —
    так пишет результат протокол лаборатории Л по объекту Г: «0,067±0,013»)."""
    return bool(_NUM_TOKEN_RX.match(tok) or _EMPTY_CELL_RX.match(tok) or _PM_TOKEN_RX.match(tok))


def _row_candidates(zone: str, starts: list[int], occ: list[dict], skip: tuple = (),
                    cells: tuple = ()) -> list[dict]:
    """Строки текста, похожие на строки таблицы результатов и не взятые как
    показатели: [{start, at, end, name, nums, known}] — с начала строки текста
    необязательный номер строки, название (_row_name) и числа за ним (в т. ч.
    «12,5±2,5» слитно — _cell_start; одни
    прочерки — не строка); known — в названии есть вещество справочника (числа
    стоят не сразу за ним). Подпись графы (_caption_kind), метка точки,
    сноска и колонтитул — не строки; «Ленина, 5» (запятая перед числом) — не
    строка; skip — отрезки описаний мест отбора (от метки точки до её
    координат), в них строк таблицы нет. start — начало строки таблицы в
    тексте, at — начало названия.
    cells — начала ячеек внутри строк текста с табуляцией (текст .docx / .xlsx
    / .xls: «1⇥Т.1 – граница СЗЗ⇥Метан⇥12,5⇥50»): название — ячейка целиком,
    сразу за ней ячейка с числом, числа — до конца строки текста; название,
    идущее через границу ячеек («Граница СЗЗ⇥Метан»), — не название."""
    out: list[dict] = []
    seen: set[int] = set()
    inner = sorted(set(cells) - set(starts))
    bounds = sorted(set(starts) | set(inner))
    for ls, in_cell in sorted([(s, False) for s in starts] + [(c, True) for c in inner]):
        line_start = max((s for s in starts if s <= ls), default=ls)
        line_end = next((s for s in starts if s > ls), len(zone))
        tabbed = any(line_start < c < line_end for c in inner)
        if in_cell:
            nxt = next((s for s in bounds if s > ls), len(zone))
            toks = list(_ROW_TOK_RX.finditer(zone, ls, line_end))
            i, j = 0, next((n for n, t in enumerate(toks) if t.start() >= nxt), len(toks))
            if (not 0 < j < len(toks) or toks[0].start() in seen or not _ROW_NAME_RX.match(toks[0].group(0))
                    or any(x <= toks[0].start() < y for x, y in skip) or not _cell_start(toks[j].group(0))):
                continue
        else:
            toks = list(_ROW_TOK_RX.finditer(zone, ls, min(len(zone), ls + 220)))
            i = 1 if len(toks) > 1 and _ROW_NO_RX.fullmatch(toks[0].group(0)) else 0
            if (i >= len(toks) or toks[i].start() in seen or not _ROW_NAME_RX.match(toks[i].group(0))
                    or any(x <= toks[i].start() < y for x, y in skip)):
                continue
            j = i
            while j < len(toks) and j - i <= 8 and not _cell_start(toks[j].group(0)):
                j += 1
            if j >= len(toks) or j - i > 8:
                continue
            if any(toks[i].start() < c <= toks[j - 1].start() for c in inner):
                continue                                   # название через границу ячеек
        a, b = toks[i].start(), toks[j - 1].end()
        end = _cells_end(zone, b, max(0, line_end - b)) if tabbed else _cells_end(zone, b)
        nums_at = [t for t in _TAIL_TOK_RX.finditer(zone, b, end) if _NUM_TOKEN_RX.match(t.group(0))]
        if (i and len(nums_at) > 1 and re.fullmatch(r"\d{1,2}", nums_at[-1].group(0))
                and int(nums_at[-1].group(0)) == int(re.sub(r"\D", "", toks[0].group(0))) + 1):
            end = nums_at.pop().start()                    # номер следующей строки таблицы — не число этой
        nums = [t.group(0).rstrip(",;") for t in nums_at]
        name = _row_name(zone[a:b])
        if not nums or not name or _TABLE_END_RX.match(zone, a) or _POINT_RX.match(zone, a):
            continue
        if any(a <= o["pos"] < end for o in occ):          # строка известного показателя — она уже взята
            continue
        known = bool(_name_hits(zone[a:b]))
        # подпись графы — по словам до первой ячейки с числом, без слов с цифрами: знак «±» числа («Метан
        # (12,5±2,5) 50») не делает строку «подписью погрешности»; знак «№» перед числом — подпись, не название
        cap = " ".join(t for t in zone[a:b].split() if not any(ch.isdigit() for ch in t))
        if not known and (_caption_kind(cap) in ("value", "unc", "pdk", "x", "other")
                          or (not in_cell and toks[j - 1].group(0).endswith(","))):
            continue
        seen.add(a)
        out.append({"start": line_start if in_cell else toks[0].start() if i else a, "at": a, "end": end,
                    "name": name, "nums": nums, "known": known})
    return out


def _lost_rows(zone: str, starts: list[int], occ: list[dict], skip: tuple = (), cells: tuple = (),
               labels: tuple = ()) -> list[dict]:
    """Строки таблицы результатов, не попавшие в показатели (_row_candidates),
    — только из самой таблицы: между первой и последней строками известных
    показателей либо вплотную к такой строке или к уже принятому кандидату
    (между ними — только номер строки, шифр НД, единица измерения); после
    сносок и «Конец протокола» — не таблица (_in_table), пока она не
    начинается заново (вторая таблица после сносок первой — со своими первой
    и последней строками известных показателей). В строке текста с табуляцией
    (cells) строка таблицы начинается с начала строки текста — номер, метка
    и описание точки перед названием соседству строк не мешают. labels —
    начала меток точек («Т.2 – …»): метка следующей точки с её описанием (до
    400 знаков) между двумя строками соседству тоже не мешает."""
    if not occ:
        return []
    inner = set(cells) - set(starts)

    def lead(pos: int) -> int:
        return max((s for s in starts if s <= pos), default=pos) if pos in inner else pos

    ends = _table_ends(zone, min(o["pos"] for o in occ))

    def part(pos: int) -> int:                             # которая по счёту таблица (между отметками конца)
        return sum(1 for x in ends if x <= pos)

    known = [{"start": lead(o["pos"]), "end": o["end"], "keep": True} for o in occ
             if _in_table(zone, ends, labels, o["pos"])]
    span: dict[int, tuple[int, int]] = {}
    for r in known:
        a, b = span.get(part(r["start"]), (r["start"], r["end"]))
        span[part(r["start"])] = (min(a, r["start"]), max(b, r["end"]))

    def inside(pos: int) -> bool:                          # между первой и последней известными строками своей таблицы
        a, b = span.get(part(pos), (0, 0))
        return a <= pos < b

    rows = sorted(known + [{**c, "keep": inside(c["start"])} for c in _row_candidates(zone, starts, occ, skip, cells)
                           if _in_table(zone, ends, labels, c["start"])], key=lambda r: r["start"])

    def near(a: dict, b: dict) -> bool:
        if any(a["end"] <= e < b["start"] for e in ends):  # между строками — сноска: это строки разных таблиц
            return False
        cut = next((x for x in sorted(labels) if a["end"] <= x < b["start"]), None)
        if cut is not None and b["start"] - cut > 400:
            return False
        gap = zone[a["end"]:b["start"] if cut is None else cut]
        return len(gap) <= 80 and not any(re.search(r"[а-яёa-z]{3,}", t) for t in gap.split())

    for n in range(1, len(rows)):                          # вплотную за принятой строкой
        if not rows[n]["keep"] and rows[n - 1]["keep"] and near(rows[n - 1], rows[n]):
            rows[n]["keep"] = True
    for n in range(len(rows) - 2, -1, -1):                 # вплотную перед принятой строкой
        if not rows[n]["keep"] and rows[n + 1]["keep"] and near(rows[n], rows[n + 1]):
            rows[n]["keep"] = True
    return [r for r in rows if r["keep"] and "name" in r]


def _grid_lost(grid: list[dict], used: set, codes: set) -> list[dict]:
    """Строки таблицы по координатам слов (или сетке .docx) с числами, не
    отнесённые ни к одному показателю: [{name, cols: {value, unc, pdk},
    known, point_no}] — название не из справочника либо вещество справочника,
    которого нет среди показателей текста; point_no — метка точки в самой
    строке сетки .docx (иначе пусто)."""
    out: list[dict] = []
    for i, r in enumerate(grid):
        if i in used or (r["codes"] and r["codes"] & codes) or not (r["value"] or r["unc"] or r["pdk"]):
            continue
        name = _row_name(r.get("name") or "")
        if not name or (not r["codes"] and _caption_kind(name) in ("value", "unc", "pdk", "x", "other")):
            continue
        out.append({"name": name, "known": bool(r["codes"]), "point_no": str(r.get("point") or ""),
                    "cols": {k: list(r[k]) for k in ("value", "unc", "pdk") if r[k]}})
    return out


def _lost_report(lost: list[dict], grid_lost: list[dict], page: int) -> list[dict]:
    """Строки, не попавшие в базу, для отчёта: [{name, point_no, nums, value,
    reason, doubt}] — по тексту и по положению в таблице. Строка сетки и
    строка текста с тем же названием (и той же точкой, если она известна у
    обеих) — одна строка отчёта; одно название у разных точек или дважды в
    тексте — разные строки (каждая пришедшая строка названа)."""
    def norm(s: str) -> str:
        return re.sub(r"[^а-яёa-z0-9]+", "", str(s or "").lower())

    rows = [{"name": r["name"], "point_no": r.get("point_no", ""), "known": r["known"], "nums": list(r["nums"]),
             "cols": {}} for r in lost]
    for g in grid_lost:
        gp = g.get("point_no", "")
        u = next((x for x in rows if not x["cols"] and norm(x["name"]) == norm(g["name"])
                  and (not gp or not x["point_no"] or x["point_no"] == gp)), None)
        if u is None:
            u = {"name": g["name"], "point_no": gp, "known": g["known"], "nums": [], "cols": {}}
            rows.append(u)
        u["cols"], u["point_no"] = g["cols"], u["point_no"] or gp
    out: list[dict] = []
    for u in rows:
        cols = u.pop("cols")
        if cols:
            value = "; ".join(f"{lab} {', '.join(cols[k])}" for k, lab in (("value", "графа значения"),
                                                                            ("unc", "погрешность"), ("pdk", "ПДК"))
                              if cols.get(k))
        else:
            value = "за названием в тексте " + ", ".join(u["nums"])
        reason = (("название есть в справочнике веществ программы, но числа в тексте стоят не сразу за ним — строка "
                   "не разобрана" if u.pop("known") else "вещества нет в справочнике программы (код и ПДК не "
                   "подбираются)") + f": в базу наблюдений не записано, при необходимости внесите вручную по листу "
                  f"{page} протокола")
        out.append({**u, "value": value, "reason": reason, "doubt": f"показатель «{u['name']}» ({value}) — {reason}"})
    return out


def _trim_address(zone: str, starts: list[int], p: dict, row_starts: list[int]) -> None:
    """Описание места отбора без названия первого показателя: у точки без
    координат описание шло до первого числа с запятой и захватывало название
    («граница СЗЗ, ул. Ленина, 5 Углерода оксид»). Обрезается по началу строки
    текста с первой строкой таблицы в отрезке точки (и её номером строки)."""
    if p.get("coords"):
        return
    a, b = p["at"], p["seg"][1]
    first = min((x for x in row_starts if a <= x < b), default=None)     # строка сразу за меткой («Точка 1.»)
    if first is None:
        return
    cut = max((s for s in starts if a < s <= first), default=first)
    prev = max((s for s in starts if a < s < cut), default=None)
    if prev is not None and _ROW_NO_RX.fullmatch(zone[prev:cut].strip()):
        cut = prev                                         # номер строки таблицы отдельной строкой текста
    addr = _clean_address(zone[a:cut])                     # строка таблицы сразу за меткой — описания нет
    if len(addr) < len(p["address"]):
        p["address"] = addr


def extract(doc, layout: dict | None = None) -> dict | None:
    """Протокол → {number, date, measured_date, measured_time, lab, applicant,
    object, cadastrals, basis, conditions, methods, points [{point_no, address,
    coords, cadastral, substances [{code, name, value, pdk_mr, uncertainty,
    value_how, method, doubt, nums}]}], unknown, doubts}. None — это не
    протокол измерений воздуха. value — графа значения по положению в таблице
    (value_how — как определена: «координаты слов», «таблица docx», «значение
    ± погрешность», «порядок граф шапки», «текст»); не определить — пусто и
    сомнение (ЗБ-104); nums — числа за названием в тексте.
    Несколько точек (ЗБ-105): у точки — показатели её отрезка текста; привязка
    по тексту не подтверждена — у каждой точки все показатели протокола с
    пустым значением и сомнением (nums пусто), числа чужой точки не пишутся.
    Одно имя показателя с числами несколько раз (у точки; при одной точке или
    без меток — во всей таблице) — сомнение, где названы числа каждого места:
    под узнанной меткой точки значение берётся (по тексту — первого места),
    без единой узнанной метки или когда первое место стоит до метки — пусто
    (nums пусто).
    unknown (ЗБ-106) — строки таблицы результатов, не попавшие в показатели
    [{name, point_no, nums, value, reason, doubt}]: вещества нет в справочнике
    программы или числа стоят не сразу за названием; они же — в doubts.
    layout — {лист документа: слова с координатами [(x0, y0, x1, y1, слово)]}
    (например, searchable PDF FineReader'а по снимку листа); без него —
    координаты из doc.ocr_path / исходного PDF / .docx, если они есть."""
    if not is_air_protocol(doc):
        return None
    pages = list(getattr(doc, "pages", None) or []) or [getattr(doc, "text", "") or ""]
    text = "\n".join(pages)
    flat, line_starts = _flat_lines(text)
    src = str(getattr(getattr(doc, "path", None), "name", "") or "протокол")
    rec: dict = {"src": src, "number": "", "date": "", "measured_date": "", "measured_time": "",
                 "lab": _lab(text), "applicant": "", "object": "", "cadastrals": [], "basis": "",
                 "conditions": {}, "methods": [], "points": [], "unknown": [], "doubts": [], "page": 1}
    m = _NO_RX.search(flat) or _NO_FALLBACK_RX.search(flat)
    rec["number"] = _flat(m.group(1)).rstrip(".,;") if m else ""
    m = _DATE_RX.search(flat) or _DATE_FALLBACK_RX.search(flat)
    rec["date"] = m.group(1) if m else ""
    m = _MEASURED_RX.search(flat)
    if m:
        rec["measured_date"] = m.group(1)
        rec["measured_time"] = _flat(m.group(2) or "").replace(" ", "")
    rec["applicant"] = _applicant(text, rec["lab"])
    m = _OBJECT_RX.search(flat)
    if m:
        rec["object"] = _flat(m.group(1))[:300]
        rec["cadastrals"] = sorted({":".join(c.groups()) for c in _CAD_RX.finditer(rec["object"])})
    m = _BASIS_RX.search(flat)
    rec["basis"] = _flat(m.group(1))[:200] if m else ""
    cond = {}
    for key, rx in (("t", _COND_T_RX), ("humidity", _COND_R_RX), ("wind", _COND_V_RX), ("pressure", _COND_P_RX)):
        cm = rx.search(flat)
        if cm:
            cond[key] = cm.group(1).replace(" ", "")
    wm = _WIND_RX.search(flat)
    if wm:
        cond["wind_direction"] = _flat(wm.group(1)).strip(" ,")
    rec["conditions"] = cond
    # зона результатов: страница с таблицей результатов (или весь текст)
    rz = re.search(r"результат\w*\s+измерени\w*", flat, re.I)
    z0 = max(0, rz.start() - 2500) if rz else 0
    zone = flat[z0:]
    starts = sorted({0} | {s - z0 for s in line_starts if s >= z0})
    rec["methods"] = _methods(zone, text)
    occ = _occurrences(zone)
    # начала ячеек в строках текста с табуляцией (.docx / .xlsx / .xls) — кроме начал строк
    cell_starts = tuple(sorted({s - z0 for s in _flat_lines(text, cells=True)[1] if s >= z0} - set(starts)))
    pts = _points(zone, set(starts) | set(cell_starts))
    _mark_table_places(zone, occ, [p["seg"][0] for p in pts])
    subs = _merge_by_code(occ)
    page_of_results = next((n for n, t in enumerate(pages, start=1) if re.search(r"результат\w*\s+измерени", t, re.I)), 1)
    rec["page"] = page_of_results
    # строки таблицы, не попавшие в показатели (ЗБ-106); описание точки — без названия первой строки
    try:
        lost = _lost_rows(zone, starts, occ, tuple((p["seg"][0], p["desc_end"]) for p in pts if p["coords"]),
                          cell_starts, tuple(p["seg"][0] for p in pts))
    except Exception as e:                           # поиск таких строк не рушит разбор протокола
        lost = []
        rec["doubts"].append("строки таблицы результатов вне справочника веществ не проверены "
                             f"({str(e)[:60]}) — сверьте число показателей с протоколом")
    for p in pts:
        _trim_address(zone, starts, p, [o["pos"] for o in occ] + [r["at"] for r in lost])
    if not pts and subs:
        rec["doubts"].append("место отбора (точка наблюдений) в протоколе не распознано — строки без адреса точки")
        pts = [{"point_no": "", "address": "", "coords": "", "cadastral": "", "seg": (0, len(zone))}]
    if not subs:
        rec["doubts"].append("показатели (вещества) и результаты в протоколе не распознаны")
    # несколько точек (ЗБ-105): показатели — по отрезкам текста своих точек, если привязка подтверждена
    groups = _point_groups(pts)
    all_subs, unbound = subs, ""
    if len(groups) > 1:
        for g in groups:
            g["subs"] = _merge_by_code([o for o in occ if any(a <= o["pos"] < b for a, b in g["segs"])])
        # своя строка точки — и строка вещества вне справочника (точка, где измерен один «Метан», не пуста)
        bare = [g["point_no"] for g in groups
                if not g["subs"] and not any(a <= r["at"] < b for r in lost for a, b in g["segs"])]
        if any(not any(a <= o["pos"] < b for g in groups for a, b in g["segs"]) for o in occ):
            unbound = "показатели стоят в тексте до метки первой точки"
        elif bare:
            unbound = "в тексте нет своих показателей у точки " + ", ".join(bare)
        else:
            total = Counter(s["code"] for g in groups for s in g["subs"])
            nth: Counter = Counter()
            for g in groups:
                seg_nums = {k for a, b in g["segs"] for k in _text_numbers(zone[a:b])[1]}
                for s in g["subs"]:
                    s.update(key=(g["point_no"], s["code"]), of=total[s["code"]], nth=nth[s["code"]],
                             seg_nums=seg_nums)
                    nth[s["code"]] += 1
            all_subs = [s for g in groups for s in g["subs"]]
    if len(groups) <= 1 or unbound:
        for g in groups:
            g["subs"] = list(subs)
    # графа значения — по положению в таблице (ЗБ-104)
    th = _text_head(zone, all_subs)
    resolved: dict = {}
    used: set = set()
    grid, how, why = _table_rows(doc, layout)        # и без показателей: строки вне справочника (ЗБ-106)
    if all_subs:
        resolved = (_resolve(all_subs, grid, *_text_numbers(zone), how, used) if grid
                    else {s.get("key", s["code"]): {"why": why, "row": False} for s in all_subs})
    by_kind = {}
    for mt in rec["methods"]:
        by_kind.setdefault(mt["kind"], []).append(mt["code"])
    state_asked: set[str] = set()                     # сомнение о состоянии — одно на код (ПЛ-209)
    for g in groups:
        own = g["subs"]
        rows = []
        for j, s in enumerate(own):
            loose = False                              # повтор имени без единой узнанной метки точки
            if unbound:
                ch = {"value": "", "pdk_mr": _pdk_in(s["code"], s["nums"]), "uncertainty": "", "how": "",
                      "doubt": (f"в протоколе точек — {len(groups)} ({', '.join(x['point_no'] for x in groups)}), а к "
                                f"какой из них относятся числа показателя (за названием в тексте "
                                f"{', '.join(s['nums'])}), по тексту не определить — {unbound}; значение не взято — "
                                f"внесите по листу {page_of_results} протокола")}
            else:
                ch = _choose(s, resolved.get(s.get("key", s["code"])), th, page_of_results)
                if int(s.get("again") or 1) > 1 and ch["value"] and not ch["doubt"]:
                    # одно имя показателя с числами несколько раз (у точки — в её отрезках текста, при одной
                    # точке или без меток — во всей зоне): метка другой точки не узнана или встала после части
                    # её строк, вторая проба, вторая таблица — молча число не берётся, названы числа каждого места
                    each = " / ".join(", ".join(n) for _raw, n, tab in s["places"] if tab)
                    said = (f"показатель назван в тексте {'у этой точки ' if len(groups) > 1 else ''}{s['again']} "
                            f"раз(а) под одним именем (числа за названием: {each})")
                    if g["point_no"] and any(a <= s["pos"] < b for a, b in g["segs"]):
                        # первое место стоит под меткой своей точки — число её (по тексту — первого места)
                        ch["doubt"] = (f"{said} — взято {ch['value']}; другое место может относиться к другой точке "
                                       f"или пробе, сверьте с листом {page_of_results} протокола")
                    else:
                        # ни одна метка точки не узнана либо первое место стоит до метки (таблица приборов,
                        # вынесенные вёрсткой строки): ни одно из мест к точке не привязано — как при
                        # неподтверждённой привязке нескольких точек, число не пишется
                        loose = True
                        ch = {"value": "", "pdk_mr": _pdk_in(s["code"], s["nums"]), "uncertainty": "", "how": "",
                              "doubt": (f"{said}, а " + ("первое из этих мест стоит в тексте до метки точки"
                                                         if g["point_no"] else
                                                         "точки наблюдений в протоколе не распознаны")
                                        + " — к какой точке или пробе относится каждое место, по тексту не определить; "
                                        f"значение не взято — внесите по листу {page_of_results} протокола")}
            if ch["doubt"] and len(groups) > 1:
                ch["doubt"] = f"точка {g['point_no']}: {ch['doubt']}"
            # агрегатное состояние — по справочнику: твёрдое / жидкое-газообразное;
            # кода нет в справочнике — состояние не определено (None), а не «газ»
            # молча (ПЛ-209, ЗБ-64): сомнение в отчёте приёма, метод — только по
            # порядку граф (метод газоанализатора ему не приписывается)
            try:
                from ecodoc.core import refdata
                state = refdata.air_state(s["code"])
            except Exception:
                state = ""
            solid = True if state == "solid" else False if state == "gas" else None
            method = ""
            kind = "dust" if solid else "gas" if solid is False else ""
            if kind and len(by_kind.get(kind) or []) == 1:
                method = by_kind[kind][0]
            elif len(rec["methods"]) == len(own) and not any(mt["kind"] for mt in rec["methods"]):
                method = rec["methods"][j]["code"]
            elif len(rec["methods"]) == len(own):
                method = rec["methods"][j]["code"]
            if solid is None and s["code"] not in state_asked:
                state_asked.add(s["code"])
                rec["doubts"].append(f"агрегатное состояние вещества {s['code']} не определено — уточните")
            # nums — числа, стоящие за названием у этой точки; привязки нет — пусто (число чужой точки
            # не «стоит за названием» этой: merge_into по nums снимает прежние значения)
            rows.append({"code": s["code"], "name": s["name"], "raw": s["raw"], "value": ch["value"],
                         "pdk_mr": ch["pdk_mr"], "uncertainty": ch["uncertainty"], "value_how": ch["how"],
                         "method": method, "doubt": ch["doubt"], "solid": solid,
                         "nums": [] if unbound or loose else list(s["nums"])})
            if ch["doubt"]:
                rec["doubts"].append(f"{s['name']}: {ch['doubt']}")
        rec["points"].append({"point_no": g["point_no"], "address": g["address"], "coords": g["coords"],
                              "cadastral": g["cadastral"], "substances": rows})
    # строки таблицы, не попавшие в показатели (ЗБ-106): в сомнения разбора и ✖ отчёта приёма
    for r in lost:
        r["point_no"] = next((g["point_no"] for g in groups if any(a <= r["at"] < b for a, b in g["segs"])), "") \
            if len(groups) > 1 and not unbound else ""
    rec["unknown"] = _lost_report(lost, _grid_lost(grid, used, {s["code"] for s in subs}), page_of_results)
    for u in rec["unknown"]:
        if len(groups) == 1:
            u["point_no"] = groups[0]["point_no"]
        rec["doubts"].append(u["doubt"])
    if not rec["lab"].get("name"):
        rec["doubts"].append("лаборатория в шапке протокола не распознана")
    if not rec["number"]:
        rec["doubts"].append("номер протокола не распознан")
    return rec


# ── слияние в базу ───────────────────────────────────────────────────────

def _our_org(ctx, name: str) -> bool:
    org = getattr(ctx, "organization", None)
    if org is None or not name:
        return False
    try:
        from ecodoc.core.sanitize_records import same_org_name, same_person_name
        return any(same_org_name(name, getattr(org, a, "")) or same_person_name(name, getattr(org, a, ""))
                   for a in ("name", "short_name") if getattr(org, a, ""))
    except Exception:
        return False


def _site_cadastrals(ctx) -> set[str]:
    try:
        from ecodoc.intake.intake import site_cadastrals
        return site_cadastrals(ctx)
    except Exception:
        return set()


def _lab_key(name: str, cert: str) -> str:
    att = re.sub(r"[\s№#]", "", str(cert or "")).lower()
    if att:
        return "att:" + att
    try:
        from ecodoc.parsers.protocol_tables import _lab_key as key
        return "name:" + key(name)
    except Exception:
        return "name:" + str(name or "").lower()


def sync_site_labs(ctx, rep=None, src: str = "") -> int:
    """Лаборатории протоколов отходов (extra.lab_results) → справочник площадки
    extra.labs, если его уже ведёт приём (иначе отчёт ПЭК, печатающий при
    непустом extra.labs только его, потерял бы лабораторию протоколов отходов). Возвращает число
    добавленных."""
    from ecodoc.ai.analyzer import Accepted
    e = ctx.extra if isinstance(ctx.extra, dict) else {}
    labs = e.get("labs")
    if not isinstance(labs, list) or not labs:
        return 0
    keys = {_lab_key(l.get("name") or l.get("lab"), l.get("certificate") or l.get("attestation"))
            for l in labs if isinstance(l, dict)}
    names = {_lab_key(l.get("name") or l.get("lab"), "") for l in labs if isinstance(l, dict)}
    try:
        from ecodoc.development.waste_composition import lab_requisites
    except Exception:                     # pragma: no cover
        return 0
    added = 0
    for l in e.get("lab_results") or []:
        if not isinstance(l, dict) or not l.get("lab"):
            continue
        req = lab_requisites(ctx, l)
        name, att = str(req.get("name") or l.get("lab") or ""), str(req.get("attestation") or "")
        k_att, k_name = _lab_key(name, att), _lab_key(name, "")
        if k_att in keys or k_name in names or (k_att.startswith("name:") and k_att in keys):
            continue
        labs.append({"name": name, "address": str(req.get("address") or ""), "certificate": att,
                     "attestation": att, "scope": "", "src": "протоколы отходов (extra.lab_results)"})
        keys.add(k_att)
        names.add(k_name)
        added += 1
        if rep is not None:
            rep.accepted.append(Accepted("лаборатория (справочник площадки)", f"{name} {att}".strip(),
                                         src or "extra.lab_results", "по протоколам отходов"))
    return added


# графы строки наблюдений, которых протокол не содержит и которые вносит
# пользователь (табл. 2.4 отчёта ПЭК, графы 6–8; план-график программы ПЭК):
# повторный приём того же протокола их не стирает (ПЛ-10, P3-18 шаг 3)
_MANUAL_KEYS = (("period", "периодичность"), ("months", "полных месяцев наблюдений"),
                ("violations", "нарушений периодичности"), ("avg_conc", "средняя концентрация"),
                ("exceed_le10", "превышений ПДК до 10 раз"), ("exceed_gt10", "превышений ПДК более 10 раз"))


def _carry_manual(old: dict, row: dict) -> list[tuple[str, str]]:
    """Перенести из прежней строки того же протокола, пункта и вещества
    непустые ручные графы (_MANUAL_KEYS) в новую строку; вернуть
    [(подпись, значение)] перенесённых."""
    out: list[tuple[str, str]] = []
    for key, label in _MANUAL_KEYS:
        v = old.get(key) if isinstance(old, dict) else None
        if v is None or not str(v).strip():
            continue
        row[key] = v
        out.append((label, str(v).strip()))
    return out


def _carried_reason(carried: list[tuple[str, str]]) -> str:
    """«оставлена внесённая ранее периодичность 1 раз в 3 квартале; оставлено
    внесённое ранее: полных месяцев наблюдений 3 — в протоколе этих граф нет,
    сверьте с планом-графиком наблюдений»."""
    parts = []
    period = [v for lab, v in carried if lab == "периодичность"]
    if period:
        parts.append(f"оставлена внесённая ранее периодичность {period[0]}")
    rest = [f"{lab} {v}" for lab, v in carried if lab != "периодичность"]
    if rest:
        parts.append("оставлено внесённое ранее: " + ", ".join(rest))
    return "; ".join(parts) + " — в протоколе этих граф нет, сверьте с планом-графиком наблюдений"


def merge_into(ctx, rec: dict, src: str, rep=None) -> dict:
    """Записать протокол в базу: extra.pek.air_monitoring (строка на точку ×
    вещество, повторный приём того же протокола заменяет свои строки),
    extra.pek.air_observed, extra.labs. Возвращает {rows, observed, labs,
    rejected (bool), unknown — строк таблицы, не попавших в показатели: они
    в базу не пишутся и идут в отчёт строкой ✖ с причиной (ЗБ-106)}.
    Концентрация по протоколу не определена (пусто с
    сомнением), а в прежней строке того же протокола, точки и вещества она
    есть: внесённое ранее значение остаётся (⚠ «оставлено…»), кроме числа,
    которое стоит в тексте за названием (погрешность / ПДК, записанные
    прежним приёмом как концентрация) — оно снимается строкой ✖. Иное
    значение по протоколу заменяет прежнее с ⚠ «заменено». Графы, которых в
    протоколе нет и которые вносит пользователь (периодичность, полные
    месяцы, нарушения периодичности, средняя, превышения — _MANUAL_KEYS),
    переносятся из прежней строки с ⚠ «оставлена внесённая ранее
    периодичность …» (ПЛ-10)."""
    from ecodoc.ai.analyzer import Accepted, Rejected
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    e = ctx.extra
    res = {"rows": 0, "observed": 0, "labs": 0, "rejected": False, "unknown": 0}
    lab = rec.get("lab") or {}
    applicant = rec.get("applicant") or ""
    ours_cads = _site_cadastrals(ctx)
    doc_cads = set(rec.get("cadastrals") or [])
    same_object = bool(ours_cads and doc_cads and (ours_cads & doc_cads))
    foreign_object = bool(ours_cads and doc_cads and not (ours_cads & doc_cads))
    label = f"протокол № {rec.get('number') or '—'}" + (f" от {rec['date']}" if rec.get("date") else "")
    if applicant and not _our_org(ctx, applicant):
        if foreign_object:
            if rep is not None:
                rep.rejected.append(Rejected("наблюдения за воздухом", label,
                                             f"протокол другого лица ({applicant}) по другому объекту "
                                             f"(кадастр {', '.join(sorted(doc_cads))}) — не принят", src))
            res["rejected"] = True
            return res
        if rep is not None:
            rep.doubts.append(Rejected("наблюдения за воздухом", label, (
                f"заявитель по протоколу — {applicant}, не наша организация"
                + (f"; объект совпадает по кадастру {', '.join(sorted(ours_cads & doc_cads))} — принято, проверьте"
                   if same_object else "; объект по кадастру не сверен — принято, проверьте")), src))
    elif foreign_object:
        if rep is not None:
            rep.rejected.append(Rejected("наблюдения за воздухом", label,
                                         f"объект протокола (кадастр {', '.join(sorted(doc_cads))}) — не наш", src))
        res["rejected"] = True
        return res
    pek = e.get("pek") if isinstance(e.get("pek"), dict) else {}
    e["pek"] = pek
    rows = [x for x in (pek.get("air_monitoring") or []) if isinstance(x, dict)]
    mine = [x for x in rows if (str(x.get("protocol") or "") == str(rec.get("number") or "")
                                and str(x.get("src") or "") == src)]
    prev = {(str(x.get("point_no") or ""), str(x.get("code") or "")): x for x in mine}
    rows = [x for x in rows if not any(x is y for y in mine)]
    who = (lab.get("name") or "") + (f" ({lab['certificate']})" if lab.get("certificate") else "")
    note = (label + (f" ({lab['name']}" if lab.get("name") else "")
            + (f"; измерения {rec['measured_date']}" + (f" {rec['measured_time']}" if rec.get("measured_time") else "")
               if rec.get("measured_date") else "")
            + (")" if lab.get("name") else ""))
    observed = [str(x) for x in (pek.get("air_observed") or []) if str(x).strip()]
    settled: Counter = Counter()                       # сомнения разбора, закрытые внесённым ранее значением
    for p in rec.get("points") or []:
        for s in p.get("substances") or []:
            ref_mr, ref_ss = _pdk(s["code"])
            pdk_ss = ref_ss if (ref_mr and s.get("pdk_mr") and _dec(ref_mr) == _dec(s["pdk_mr"])) else ""
            field = f"наблюдения за воздухом: точка {p['point_no'] or '—'} — {s['name']}"
            value, how, kept = s["value"].replace(",", "."), "text", False
            old = prev.get((str(p["point_no"] or ""), str(s["code"]))) or {}
            was = str(old.get("max_conc") or "").strip()
            if was and not value:
                near = {_dec(n) for n in [*(s.get("nums") or []), s.get("uncertainty") or "", s.get("pdk_mr") or ""]}
                if _dec(was) is not None and _dec(was) in near:
                    if rep is not None:
                        rep.rejected.append(Rejected(field, was, (
                            "прежнее значение снято: это число стоит в тексте протокола за названием показателя "
                            "(графа погрешности или ПДК), а не в графе значения"), src))
                else:
                    value, how, kept = was, str(old.get("_method") or "manual"), True
                    if s.get("doubt"):
                        settled[f"{s['name']}: {s['doubt']}"] += 1
                    if rep is not None:
                        rep.doubts.append(Rejected(field, was, (
                            f"по протоколу графа значения не определена — оставлено внесённое ранее значение {was} "
                            f"мг/м³, сверьте с листом {rec.get('page', 1)} протокола"), src))
            elif was and value and _dec(was) != _dec(value) and rep is not None:
                rep.doubts.append(Rejected(field, was, f"прежнее значение {was} заменено значением из протокола — "
                                                       f"{value}", src))
            row = {"point_no": p["point_no"], "address": p["address"], "coords": p["coords"],
                   "cadastral": p["cadastral"], "substance": s["name"], "code": s["code"],
                   "max_conc": value, "pdk_mr": s["pdk_mr"].replace(",", "."),
                   "pdk_ss": pdk_ss.replace(",", "."), "unit": "мг/м3", "date": rec.get("measured_date", ""),
                   "time": rec.get("measured_time", ""), "period": "", "months": "",
                   "method": s["method"], "who": who, "protocol": rec.get("number", ""),
                   "protocol_date": rec.get("date", ""), "lab": lab.get("name", ""), "note": note,
                   "src": src, "page": rec.get("page", 1), "_method": how}
            # графы, которых в протоколе нет (периодичность, полные месяцы,
            # нарушения периодичности, средняя, превышения) — внесённое ранее
            # вручную переживает повторный приём того же протокола (ПЛ-10, P3-18)
            carried = _carry_manual(old, row)
            if carried and rep is not None:
                rep.doubts.append(Rejected(field, carried[0][1], _carried_reason(carried), src))
            rows.append(row)
            res["rows"] += 1
            if s["name"] not in observed:
                observed.append(s["name"])
                res["observed"] += 1
            if rep is not None:
                rep.accepted.append(Accepted(
                    field,
                    (f"{s['value']} мг/м³" if s["value"] else f"{was} мг/м³ (оставлено внесённое ранее)" if kept
                     else "концентрация не определена (см. сомнение)")
                    + (f" (U0.95 {s['uncertainty']})" if s.get("uncertainty") else "")
                    + (f" (ПДКм.р. {s['pdk_mr']})" if s["pdk_mr"] else "")
                    + (f", {s['method']}" if s["method"] else ""), src, p["address"][:100]))
    pek["air_monitoring"] = rows
    pek["air_observed"] = observed
    if lab.get("name"):
        labs = [l for l in (e.get("labs") or []) if isinstance(l, dict)]
        keys = {_lab_key(l.get("name") or l.get("lab"), l.get("certificate") or l.get("attestation")) for l in labs}
        k = _lab_key(lab["name"], lab.get("certificate"))
        if k not in keys and _lab_key(lab["name"], "") not in {_lab_key(l.get("name") or l.get("lab"), "") for l in labs}:
            labs.append({"name": lab["name"], "full_name": lab.get("full_name", ""),
                         "address": lab.get("address", ""), "certificate": lab.get("certificate", ""),
                         "attestation": lab.get("certificate", ""), "inn": lab.get("inn", ""),
                         "kpp": lab.get("kpp", ""), "ogrn": lab.get("ogrn", ""), "scope": "",
                         "src": src, "role": "измерения атмосферного воздуха"})
            res["labs"] += 1
            if rep is not None:
                rep.accepted.append(Accepted("лаборатория", f"{lab['name']} {lab.get('certificate', '')}".strip(),
                                             src, lab.get("address", "")[:80]))
        e["labs"] = labs
        res["labs"] += sync_site_labs(ctx, rep, src)
    # строки таблицы, не попавшие в показатели (ЗБ-106), — ✖ с причиной, а не молча
    for u in rec.get("unknown") or []:
        settled[str(u.get("doubt") or "")] += 1
        res["unknown"] += 1
        if rep is not None:
            rep.rejected.append(Rejected(f"наблюдения за воздухом: точка {u.get('point_no') or '—'} — {u.get('name')}",
                                         str(u.get("value") or ""), str(u.get("reason") or ""), src))
    for d in rec.get("doubts") or []:
        if settled[d] > 0:
            settled[d] -= 1
            continue
        if rep is not None:
            rep.doubts.append(Rejected("наблюдения за воздухом", d[:80], d, src))
    return res


def render_lines(rec: dict, src_name: str) -> list[str]:
    lab = rec.get("lab") or {}
    pts = rec.get("points") or []
    n_sub = sum(len(p.get("substances") or []) for p in pts)
    out = [f"  ▸ {src_name}: протокол измерений атмосферного воздуха № {rec.get('number') or '—'}"
           + (f" от {rec['date']}" if rec.get("date") else "")
           + (f", {lab['name']}" if lab.get("name") else "")
           + (f" ({lab['certificate']})" if lab.get("certificate") else "")
           + (f"; измерения {rec['measured_date']}" if rec.get("measured_date") else "")
           + f" — точек {len(pts)}, показателей {n_sub} → pek.air_monitoring / air_observed / extra.labs"]
    if rec.get("applicant"):
        out.append(f"      заявитель по протоколу: {rec['applicant']}")
    for p in pts:
        out.append(f"      точка {p.get('point_no') or '—'}: {p.get('address') or '—'}"
                   + (f" ({p['coords']})" if p.get("coords") else ""))
    return out


__all__ = ["is_air_protocol", "extract", "merge_into", "render_lines", "sync_site_labs", "page_words"]
