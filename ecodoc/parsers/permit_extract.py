"""Детерминированный разбор разрешения на строительство (форма приказа
Минстроя № 1017/пр) и титула тома ООС — без ИИ. Этап 1, П2, П3, П13.

Приёмочная проверка, объект А (СР-ЗАЯВ З1, З2, З7, §7 п. 2): ИИ пересказывал РНС
— имя объекта «Здание бытового обслуживания» (п. 3.1 — это ОКС, а объект
НВОС стройки — «Строительство объекта „…“»), адрес без «муниципальный
округ …» (ОКТМО не определялся), экспертиза (разд. 6.1) терялась.
Форма 1017/пр — нумерованные графы «N.N.N. Подпись графы: значение»;
значение может оказаться между строками подписи при переносе страницы
(объект В, п. 3.2), поэтому подпись графы вычитается по словам, а не
отрезается по двоеточию.

Что берём (ничего не выдумываем — чего нет в тексте, то пусто):
  * 1.1 дата, 1.2 номер, 1.3 орган, 1.4 срок действия;
  * 2.2.1.1–2.2.1.3 застройщик (наименование, ИНН, ОГРН) — ЮЛ; 2.1.x — ФЛ/ИП;
  * 3.1 наименование ОКС, 3.2 вид работ (строительство/реконструкция);
  * 3.3.1–3.3.7 адрес: субъект → МО/район → поселение → населённый пункт →
    элемент планировочной структуры (муниципальный округ) → улица → дом;
    в городах федерального значения административный район («Невский
    район») при известном муниципальном округе в адрес не пишется —
    он не элемент ОКТМО-адреса (план, раздел 4);
  * 4.1.1 кадастровые номера (первый — в объект), 4.2.1 площадь;
  * 5.2.x проектировщик (справочно, в extra); 6.1.1.1–6.1.1.3 экспертиза.

Имя объекта НВОС для стройки = «Строительство объекта „<3.1>“» (при 3.2 =
строительство), для реконструкции — «Реконструкция объекта „<3.1>“»; если
п. 3.1 сам начинается со «Строительство…»/«Проектирование строительства…»,
берётся как есть. Имя ОКС хранится отдельно (objects[].oks_name).

Титул ООС (П13): шифр тома («N-ООС», «N/АБ-22-ООС») → extra.oos_cipher;
реквизиты заключения экспертизы с титула → extra.expertise, если их не дал
РНС.
"""
from __future__ import annotations

import re

_TITLE_RX = re.compile(r"разрешени[ея]\s+на\s+строительство", re.I)
_FORM_RX = re.compile(r"(?:реквизиты|номер|дата)\s+разрешения\s+на\s+строительство", re.I)
_OBJECT_SECTION_RX = re.compile(r"информаци\w+\s+об\s+объекте\s+капитального\s+строительства", re.I)
_HEAD_SPAN = 2500
# графа формы: «3.3.1. Субъект…» (с точкой после номера и заглавной буквой)
_FIELD_RX = re.compile(r"(?<![\d.])(\d{1,2}(?:\.\d{1,2}){1,4})\.\s+(?=[А-ЯЁ])")
_SECTION_LINE_RX = re.compile(r"^\s*Раздел\s+\d+\.", re.I)
_FIELD_LINE_RX = re.compile(r"^\s*\d{1,2}(?:\.\d{1,2}){1,4}\.\s+\S")
_PAGE_LINE_RX = re.compile(r"^\s*стр\.\s*\d+\s*$", re.I)
_DATE_RX = re.compile(r"\b(\d{2}\.\d{2}\.\d{4})\b")
_CADASTRAL_RX = re.compile(r"\b\d{2}:\d{2}:\d{6,7}:\d+\b")
_FEDERAL_CITIES = ("санкт-петербург", "москва", "севастополь")

# подписи граф формы 1017/пр — вычитаются из текста графы по словам
LABELS: dict[str, str] = {
    "1.1": "Дата разрешения на строительство",
    "1.2": "Номер разрешения на строительство",
    "1.3": "Наименование органа (организации)",
    "1.4": "Срок действия настоящего разрешения",
    "2.1.1": "Фамилия, имя, отчество (при наличии)",
    "2.1.2": "ИНН",
    "2.1.3": "ОГРНИП",
    "2.2.1.1": "Полное наименование",
    "2.2.1.2": "ИНН",
    "2.2.1.3": "ОГРН",
    "3.1": "Наименование объекта капитального строительства (этапа) в соответствии с проектной документацией",
    "3.2": "Вид выполняемых работ в отношении объекта капитального строительства в соответствии с проектной документацией",
    "3.3.1": "Субъект Российской Федерации",
    "3.3.2": "Муниципальный район, муниципальный округ, городской округ или внутригородская территория "
             "(для городов федерального значения) в составе субъекта Российской Федерации, федеральная территория",
    "3.3.3": "Городское или сельское поселение в составе муниципального района (для муниципального района) "
             "или внутригородского района городского округа (за исключением зданий, строений, сооружений, "
             "расположенных на федеральных территориях)",
    "3.3.4": "Тип и наименование населенного пункта",
    "3.3.5": "Наименование элемента планировочной структуры",
    "3.3.6": "Наименование элемента улично-дорожной сети",
    "3.3.7": "Тип и номер здания (сооружения)",
    "4.1.1": "Кадастровый номер земельного участка (земельных участков), в границах которого (которых) "
             "расположен или планируется расположение объекта капитального строительства",
    "4.2.1": "Площадь земельного участка (земельных участков), в границах которого (которых) расположен "
             "или планируется расположение объекта капитального строительства",
    "5.2.1": "Полное наименование",
    "5.2.2": "ИНН",
    "5.2.3": "ОГРН",
    "6.1.1.1": "Дата утверждения",
    "6.1.1.2": "Номер",
    "6.1.1.3": "Наименование органа или организации, выдавшей положительное заключение экспертизы "
               "проектной документации",
    "7.1": "Наименование объекта капитального строительства, предусмотренного проектной документацией",
}


def _tok(w: str) -> str:
    return w.lower().strip(" :;,.()«»\"'“”").replace("ё", "е")


def _prep_lines(pages: list[str]) -> str:
    """Текст формы одной строкой: без «стр. N», без заголовков «Раздел N. …»
    (и их переносов на следующие строки до первой графы)."""
    out: list[str] = []
    skipping = False
    for page in pages:
        for ln in (page or "").replace("\r", "").split("\n"):
            if _PAGE_LINE_RX.match(ln) or not ln.strip():
                continue
            if _SECTION_LINE_RX.match(ln):
                skipping = True
                continue
            if skipping:
                if _FIELD_LINE_RX.match(ln):
                    skipping = False
                else:
                    continue
            out.append(ln.strip())
    return re.sub(r"\s{2,}", " ", " ".join(out))


def parse_fields(pages: list[str]) -> dict[str, str]:
    """{номер графы: текст графы без её номера} по тексту формы."""
    flat = _prep_lines(pages)
    hits = list(_FIELD_RX.finditer(flat))
    fields: dict[str, str] = {}
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(flat)
        num = m.group(1)
        body = flat[m.end():end].strip()
        if num in fields:
            fields[num] += " " + body            # повтор графы — склеиваем
        else:
            fields[num] = body
    return fields


def field_value(fields: dict[str, str], num: str) -> str:
    """Значение графы: из текста графы вычитаются слова её подписи (в
    порядке подписи), что осталось — значение. Для граф без известной
    подписи — текст после первого двоеточия."""
    body = fields.get(num, "")
    if not body:
        return ""
    label = LABELS.get(num)
    if not label:
        return body.split(":", 1)[1].strip() if ":" in body else ""
    lab = [_tok(w) for w in label.split()]
    j = 0
    rest: list[str] = []
    for w in body.split():
        if j < len(lab) and _tok(w) == lab[j]:
            j += 1
            continue
        rest.append(w)
    val = " ".join(rest).strip()
    val = re.sub(r"^[:;,\s]+", "", val)
    return val.strip()


def is_permit_doc(doc) -> bool:
    """Разрешение на строительство по форме 1017/пр: заголовок в начале
    текста и графы «Реквизиты/Номер разрешения на строительство» +
    «Информация об объекте капитального строительства»."""
    text = getattr(doc, "text", "") or ""
    if not text.strip():
        return False
    head = re.sub(r"\s+", " ", text[:_HEAD_SPAN])
    if not _TITLE_RX.search(head):
        return False
    flat = re.sub(r"\s+", " ", text[:20000])
    return bool(_FORM_RX.search(flat) and _OBJECT_SECTION_RX.search(flat))


def _strip_city_prefix(s: str) -> str:
    return re.sub(r"^(?:г\.?|гор\.|город)\s*", "", s.strip(), flags=re.I).strip(" ,")


def _planning_element(s: str) -> str:
    """«внутригородское муниципальное образование города федерального
    значения Санкт-Петербурга муниципальный округ Народный» → «муниципальный
    округ Народный»; прочее — как есть."""
    s = re.sub(r"\s+", " ", s).strip(" ,")
    m = re.search(r"(муниципальн\w+\s+округ\s+.+)$", s, re.I)
    if m:
        return m.group(1).strip(" ,")
    return s


def assemble_address(fields: dict[str, str]) -> str:
    """Адрес объекта из граф 3.3.1–3.3.7 (см. шапку модуля)."""
    v = {k: re.sub(r"\s+", " ", field_value(fields, k)).strip(" ,") for k in
         ("3.3.1", "3.3.2", "3.3.3", "3.3.4", "3.3.5", "3.3.6", "3.3.7")}
    subject = _strip_city_prefix(v["3.3.1"])
    locality = _strip_city_prefix(v["3.3.4"])
    planning = _planning_element(v["3.3.5"])
    federal = subject.lower() in _FEDERAL_CITIES or locality.lower() in _FEDERAL_CITIES
    has_okrug = bool(re.search(r"муниципальн\w+\s+(округ|образовани)|поселени", (planning + " " + v["3.3.2"]), re.I))
    settlement = v["3.3.3"]
    if federal and has_okrug and re.search(r"район\b", settlement, re.I):
        settlement = ""                 # административный район — не элемент ОКТМО-адреса
    parts: list[str] = []
    seen: set[str] = set()
    for p in (subject, v["3.3.2"], settlement, locality, planning, v["3.3.6"], v["3.3.7"]):
        key = p.lower().replace("ё", "е")
        if not p or key in seen:
            continue
        seen.add(key)
        parts.append(p)
    return ", ".join(parts)


def object_name(oks: str, works: str) -> str:
    """Имя объекта НВОС стройплощадки по п. 3.1/3.2 (см. шапку модуля)."""
    oks = re.sub(r"\s+", " ", oks).strip(" .;")
    if not oks:
        return ""
    low = oks.lower()
    if re.match(r"^(?:проектирование\s+)?(?:строительств|реконструкц|капитальн\w+\s+ремонт)", low):
        return oks
    w = works.lower()
    if "реконструкц" in w:
        return f"Реконструкция объекта „{oks}“"
    if "строительств" in w:
        return f"Строительство объекта „{oks}“"
    return oks


def extract(doc) -> dict | None:
    """РНС → {permit_number, permit_date, permit_valid_until, authority,
    developer, developer_inn, developer_ogrn, oks_name, works, name, address,
    address_parts, cadastral, cadastrals, area_m2, designer, designer_inn,
    expertise{number, date, body}, _src}. None — не РНС."""
    if doc is None or not is_permit_doc(doc):
        return None
    pages = list(getattr(doc, "pages", None) or [getattr(doc, "text", "") or ""])
    f = parse_fields(pages)

    def v(num: str) -> str:
        return re.sub(r"\s+", " ", field_value(f, num)).strip()

    def date_of(num: str) -> str:
        m = _DATE_RX.search(v(num))
        return m.group(1) if m else ""

    def digits(num: str, n: tuple[int, ...]) -> str:
        rx = r"(?<!\d)(" + "|".join(r"\d{%d}" % x for x in n) + r")(?!\d)"
        m = re.search(rx, v(num))
        return m.group(1) if m else ""

    from ecodoc.core.sanitize_records import normalize_org_name
    oks = v("3.1") or v("7.1")
    works = v("3.2")
    cads = _CADASTRAL_RX.findall(v("4.1.1"))
    developer = v("2.2.1.1") or v("2.1.1")
    rec = {
        "permit_number": re.sub(r"\s+", "", v("1.2")),
        "permit_date": date_of("1.1"),
        "permit_valid_until": date_of("1.4"),
        "authority": v("1.3"),
        "developer": normalize_org_name(developer) if developer else "",
        "developer_inn": digits("2.2.1.2", (10, 12)) or digits("2.1.2", (12, 10)),
        "developer_ogrn": digits("2.2.1.3", (13, 15)) or digits("2.1.3", (15, 13)),
        "oks_name": oks,
        "works": works,
        "name": object_name(oks, works),
        "address": assemble_address(f),
        "address_parts": {k: v(k) for k in ("3.3.1", "3.3.2", "3.3.3", "3.3.4", "3.3.5", "3.3.6", "3.3.7")},
        "cadastral": cads[0] if cads else "",
        "cadastrals": cads,
        "area_m2": v("4.2.1"),
        "designer": normalize_org_name(v("5.2.1")) if v("5.2.1") else "",
        "designer_inn": digits("5.2.2", (10, 12)),
        "expertise": {"number": v("6.1.1.2"), "date": date_of("6.1.1.1"), "body": v("6.1.1.3")},
        "_src": getattr(getattr(doc, "path", None), "name", "") or "",
    }
    if not (rec["permit_number"] or rec["oks_name"] or rec["cadastral"]):
        return None
    return rec


_PERMIT_KEYS = ("permit_number", "permit_date", "permit_valid_until", "authority", "developer",
                "developer_inn", "developer_ogrn", "oks_name", "works", "name", "address",
                "address_parts", "cadastral", "cadastrals", "area_m2", "designer", "designer_inn")


def _permit_record(rec: dict, src: str) -> dict:
    out = {k: rec.get(k, "") for k in _PERMIT_KEYS}
    out["expertise"] = dict(rec.get("expertise") or {})
    out["src"] = src
    return out


def _remember_permit(ctx, rec: dict, src: str, merged: bool) -> None:
    """extra.permits — список всех РНС площадки (по номеру), merged=True у
    того, что влит в объект; extra.permit_extract — первый влитый РНС."""
    permits = ctx.extra.get("permits") if isinstance(ctx.extra.get("permits"), list) else []
    row = _permit_record(rec, src)
    row["merged"] = merged
    for i, x in enumerate(permits):
        if isinstance(x, dict) and x.get("permit_number") and x.get("permit_number") == row["permit_number"]:
            permits[i] = row
            break
    else:
        permits.append(row)
    ctx.extra["permits"] = permits


def _other_plot_reason(target, rec: dict) -> str:
    """Второе РНС на другой участок/этап: у объекта уже есть кадастр или №
    РНС, и они не совпадают с документом. Пусто — тот же участок/новый объект."""
    if target is None:
        return ""
    cad_cur = str(getattr(target, "cadastral", "") or "").strip()
    cad_new = str(rec.get("cadastral") or "").strip()
    no_cur = str(getattr(target, "permit_number", "") or "").strip()
    no_new = str(rec.get("permit_number") or "").strip()
    if cad_cur and cad_new:
        if cad_cur == cad_new:
            return ""
        return (f"РНС № {no_new or '—'} (кадастр {cad_new}) — другой участок: в базе объект "
                f"{getattr(target, 'code', '') or 'без кода'} с кадастром {cad_cur}"
                + (f", РНС № {no_cur}" if no_cur else ""))
    if no_cur and no_new and no_cur != no_new:
        return (f"РНС № {no_new} — не тот, что в базе (№ {no_cur}"
                + (f", кадастр {cad_cur}" if cad_cur else "") + "): другой участок или этап")
    return ""


def _dkey(s: str) -> tuple[int, int, int]:
    """«10.08.2026» → (2026, 8, 10); пусто/мусор → (0, 0, 0)."""
    m = re.match(r"^\s*(\d{2})\.(\d{2})\.(\d{4})\s*$", str(s or ""))
    return (int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else (0, 0, 0)


def _version_order(target, rec: dict) -> str:
    """Два документа с ОДНИМ № РНС — версии одного разрешения (продление,
    внесение изменений; у объекта В файл так и назван «…новая версия…»).
    По дате разрешения (п. 1.1), затем по сроку действия (п. 1.4):
    «newer» — документ новее объекта, «older» — старее, «same» — те же
    даты (повтор), «conflict» — даты разошлись в разные стороны."""
    d_cur, d_new = _dkey(getattr(target, "permit_date", "")), _dkey(rec.get("permit_date"))
    u_cur, u_new = _dkey(getattr(target, "permit_valid_until", "")), _dkey(rec.get("permit_valid_until"))
    d = (d_new > d_cur) - (d_new < d_cur) if d_cur != (0, 0, 0) and d_new != (0, 0, 0) else 0
    u = (u_new > u_cur) - (u_new < u_cur) if u_cur != (0, 0, 0) and u_new != (0, 0, 0) else 0
    if d == 0 and u == 0:
        return "same"
    if d >= 0 and u >= 0:
        return "newer"
    if d <= 0 and u <= 0:
        return "older"
    return "conflict"


_VERSION_ATTRS = ("permit_date", "permit_valid_until", "developer")


def _apply_newer_version(ctx, target, rec: dict, src: str, rep) -> None:
    """Новая версия того же РНС: дата/срок/застройщик — из неё, с переездом
    замка на новый файл и строкой «обновлено по новой версии РНС» (ревью
    четвёртого захода, R2: новая дата упиралась в замок старой и отклонялась,
    а extra.permit_extract уже держал новую — база расходилась сама с собой)."""
    from ecodoc.ai.analyzer import Accepted, lock_text_field
    for attr in _VERSION_ATTRS:
        val = str(rec.get(attr) or "").strip()
        cur = str(getattr(target, attr, "") or "").strip()
        if not val or val == cur:
            continue
        setattr(target, attr, val)
        lock_text_field(ctx, attr, src, "permit", obj=target)
        rep.accepted.append(Accepted(f"объект.{attr}", val[:120]
                                     + (f" (обновлено по новой версии РНС, было: «{cur[:60]}»)" if cur else ""), src))


def merge_into(ctx, rec: dict, src: str, rep=None, docs=None, site_dir=None) -> dict:
    """РНС → объект (через analyzer._merge_objects с видом «permit»: объект
    без кода заводится/дополняется, у объекта с кодом заполняются пустые
    поля — РНС на реконструкцию у завода объект не переименовывает),
    oks_name, замок текстовых полей по объекту (ИИ того же документа — только
    дополнение), extra.expertise из разд. 6.1, extra.permit_extract /
    extra.permits, и сразу — ОКТМО по собранному адресу (autopick_oktmo,
    источник «адрес РНС»).

    Второе РНС на другой участок/этап (у объекта свой кадастр/№ РНС, и они
    не совпадают; ревью второго захода, A1-5): объект не трогается (ни
    oks_name, ни permit_extract), сомнение «РНС на другой участок», запись
    в extra.permits, экспертиза с другим номером — конфликт, не молчание."""
    from ecodoc.ai.analyzer import (Accepted, Conflict, ExtractionReport, Rejected,
                                    _merge_objects, lock_text_field)
    if rep is None:
        rep = ExtractionReport()
    out = {"added": 0, "rep": rep, "object": None, "oktmo": [], "other_plot": "", "version": ""}
    if not rec:
        return out
    if not isinstance(getattr(ctx, "extra", None), dict):
        ctx.extra = {}
    obj = {"code": "", "name": rec.get("name") or "", "address": rec.get("address") or "",
           "cadastral": rec.get("cadastral") or "", "permit_number": rec.get("permit_number") or "",
           "permit_date": rec.get("permit_date") or "", "permit_valid_until": rec.get("permit_valid_until") or "",
           "developer": rec.get("developer") or ""}
    exp = rec.get("expertise") or {}

    def _same_site(o) -> bool:
        return bool((obj["cadastral"] and getattr(o, "cadastral", "") == obj["cadastral"])
                    or (obj["permit_number"] and getattr(o, "permit_number", "") == obj["permit_number"]))

    # куда пойдёт запись: свой участок (кадастр/№ РНС совпал) или тот объект,
    # который выберет _merge_unregistered_object (с кодом, иначе без кода)
    candidate = next((o for o in ctx.objects if _same_site(o)), None)
    if candidate is None:
        candidate = next((o for o in ctx.objects if (o.code or "").strip()), None) or \
            next((o for o in ctx.objects if not (o.code or "").strip()), None)
    why = _other_plot_reason(candidate, rec)
    if why:
        out["other_plot"] = why
        rep.doubts.append(Rejected("объект (РНС)", f"{rec.get('name') or rec.get('oks_name') or '—'}"[:120],
                                   why + " — сведения РНС в объект не внесены, проверьте площадку", src))
        _remember_permit(ctx, rec, src, merged=False)
        cur = ctx.extra.get("expertise") if isinstance(ctx.extra.get("expertise"), dict) else {}
        if exp.get("number") and cur.get("number") and cur.get("number") != exp["number"]:
            rep.conflicts.append(Conflict("extra.expertise", f"№ {cur['number']}", f"№ {exp['number']}", src))
        elif exp.get("number") and not cur.get("number"):
            rep.doubts.append(Rejected("extra.expertise", f"№ {exp['number']}",
                                       "экспертиза из РНС на другой участок — не взята", src))
        return out
    # версия того же разрешения (тот же № РНС у объекта): новее — поля и
    # экспертиза обновляются, старее — не перезаписывает, видно в отчёте;
    # даты разошлись в разные стороны — конфликт, не молчание и не отказ
    newer = False
    if candidate is not None and obj["permit_number"] \
            and str(getattr(candidate, "permit_number", "") or "").strip() == obj["permit_number"]:
        ver = _version_order(candidate, rec)
        out["version"] = ver
        what = (f"№ {obj['permit_number']} от {rec.get('permit_date') or '—'}"
                f" до {rec.get('permit_valid_until') or '—'}")
        was = (f"от {getattr(candidate, 'permit_date', '') or '—'}"
               f" до {getattr(candidate, 'permit_valid_until', '') or '—'}")
        if ver == "older":
            rep.rejected.append(Rejected("объект (РНС)", what,
                                         f"старая версия РНС — в базе более новая ({was}); "
                                         "не перезаписана", src))
            return out
        if ver == "conflict":
            # ни одна версия не главнее — объект и extra.permit_extract не трогаем
            rep.conflicts.append(Conflict("объект (РНС)", was, what[len(f"№ {obj['permit_number']} "):], src))
            return out
        if ver == "newer":
            newer = True
            _apply_newer_version(ctx, candidate, rec, src, rep)
    before = len(ctx.objects)
    addr_before = str(getattr(candidate, "address", "") or "").strip() if candidate is not None else ""
    _merge_objects(ctx, {"objects": [obj]}, src, rep, kind="permit")
    out["added"] = max(0, len(ctx.objects) - before)
    target = next((o for o in ctx.objects if _same_site(o)), None)
    if target is None:
        target = next((o for o in ctx.objects if not (o.code or "").strip()), None)
    if target is not None:
        out["object"] = target
        if rec.get("oks_name") and getattr(target, "oks_name", "") != rec["oks_name"]:
            target.oks_name = rec["oks_name"]
            rep.accepted.append(Accepted("объект.oks_name", rec["oks_name"][:120], src))
        for attr in ("name", "address", "cadastral", "permit_number", "permit_date",
                     "permit_valid_until", "developer"):
            if obj.get(attr) and str(getattr(target, attr, "") or "") == obj[attr]:
                lock_text_field(ctx, attr, src, "permit", obj=target)
        if rec.get("cadastrals") and len(rec["cadastrals"]) > 1:
            ctx.extra["site_cadastrals"] = list(dict.fromkeys(
                list(ctx.extra.get("site_cadastrals") or []) + list(rec["cadastrals"])))
    if exp.get("number"):
        cur = ctx.extra.get("expertise") if isinstance(ctx.extra.get("expertise"), dict) else {}
        if not cur or not cur.get("number") or cur.get("source") != "РНС п. 6.1" \
                or (newer and cur.get("number") != exp["number"]):
            ctx.extra["expertise"] = {"number": exp["number"], "date": exp.get("date") or "",
                                      "body": exp.get("body") or "", "source": "РНС п. 6.1", "src": src}
            rep.accepted.append(Accepted("extra.expertise", f"№ {exp['number']}"
                                         + (f" от {exp['date']}" if exp.get("date") else "")
                                         + (f", {exp['body'][:60]}" if exp.get("body") else "")
                                         + (f" (обновлено по новой версии РНС, было № {cur['number']})"
                                            if newer and cur.get("number") else ""), src))
        elif cur.get("number") != exp["number"]:
            rep.conflicts.append(Conflict("extra.expertise", f"№ {cur['number']}", f"№ {exp['number']}", src))
    _remember_permit(ctx, rec, src, merged=True)
    pe = ctx.extra.get("permit_extract") if isinstance(ctx.extra.get("permit_extract"), dict) else None
    if not pe or not pe.get("permit_number") or pe.get("permit_number") == rec.get("permit_number"):
        ctx.extra["permit_extract"] = {k: rec.get(k, "") for k in _PERMIT_KEYS}
        ctx.extra["permit_extract"]["src"] = src
    # П3: ОКТМО сразу после сборки адреса (офлайн; пометка источника — по
    # тому, чей адрес у объекта: замок РНС → «адрес РНС», замок выписки →
    # «адрес выписки НВОС»). К3 (ревизия плана 28.10.2026): адрес заменён
    # этим РНС (была заглушка площадки или ИИ-адрес), а ОКТМО уже подобран
    # автоматически по старому адресу (на объекте А — «по документу
    # площадки», 0.9, из ПОС по заглушке) — подбираем заново по новому
    # адресу; подтверждённый/введённый вручную код не трогаем; не вышло —
    # прежний код и пометка остаются.
    if target is not None and str(getattr(target, "address", "") or "").strip():
        addr_now = str(getattr(target, "address", "") or "").strip()
        label = _address_source_label(ctx, target)
        replaced = bool(candidate is not None and target is candidate
                        and addr_before and addr_before != addr_now)
        if not str(getattr(target, "oktmo", "") or "").strip():
            try:
                from ecodoc.intake.intake import autopick_oktmo
                out["oktmo"] = autopick_oktmo(ctx, objects=[target], docs=docs, site_dir=site_dir,
                                              address_source=label)
            except Exception as e:               # подбор ОКТМО не рушит приём
                rep.errors.append(f"ОКТМО по адресу РНС не подобран: {e}")
        elif replaced and _oktmo_is_auto(ctx, target):
            out["oktmo"] = _repick_oktmo(ctx, target, label, docs, site_dir, rep, src)
    return out


def _address_source_label(ctx, target) -> str:
    """Чей адрес у объекта — для пометки автоподбора ОКТМО (objects[].oktmo_source,
    extra.oktmo_auto[].address_source): по замку текстового поля, но лишь
    когда у объекта стоит адрес ЭТОГО парсера; иначе «адрес объекта» (ЗА-9,
    закрытие волны A: адрес поправлен поверх замка РНС без пометки GUI или в
    старой базе — подпись «адрес РНС» не выдумывается). Введённый вручную
    (происхождение «user») — «адрес объекта» при любом замке. Адрес РНС
    сверяется с записью происхождения «text» того же файла либо с адресом
    РНС в extra.permits / extra.permit_extract (базы без записей о
    происхождении); адрес выписки — по замку (nvos_extract свою запись о
    происхождении не ведёт, ручная правка идёт через GUI с пометкой «user»)."""
    cur = str(getattr(target, "address", "") or "").strip()
    try:
        from ecodoc.ai.analyzer import text_field_lock
        lock = text_field_lock(ctx, "address", obj=target) or {}
    except Exception:
        lock = {}
    kind = str(lock.get("kind") or "")
    try:
        from ecodoc.core.workspace import object_field_origin, same_object_value
        origin = object_field_origin(ctx, target, "address")
    except Exception:
        origin, same_object_value = {}, None
    if not cur or origin.get("by") == "user":
        return "адрес объекта"
    if kind == "permit":
        if origin.get("by") == "text" and str(origin.get("src") or "") == str(lock.get("src") or ""):
            return "адрес РНС"
        extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
        permits = [p for p in (extra.get("permits") or []) if isinstance(p, dict)]
        if isinstance(extra.get("permit_extract"), dict):
            permits.append(extra["permit_extract"])
        for p in permits:
            addr = str(p.get("address") or "").strip()
            if addr and (same_object_value("address", addr, cur) if same_object_value else addr == cur):
                return "адрес РНС"
        return "адрес объекта"
    if kind == "nvos_cert":
        return "адрес выписки НВОС"
    return "адрес объекта"


def _oktmo_mark(ctx, target) -> dict | None:
    """Пометка автоподбора этого объекта в extra.oktmo_auto (по ярлыку объекта)."""
    from ecodoc.intake.intake import _object_label
    label = _object_label(target)
    marks = ctx.extra.get("oktmo_auto") if isinstance(ctx.extra, dict) else None
    for m in marks or []:
        if isinstance(m, dict) and m.get("object") == label:
            return m
    return None


def _oktmo_is_auto(ctx, target) -> bool:
    """ОКТМО объекта подобран автоматически и пользователем не подтверждён и
    не введён вручную (GUI: status «confirmed» / source «user» в пометке)."""
    how = str(getattr(target, "oktmo_source", "") or "")
    if not how.startswith("подобран автоматически"):
        return False
    m = _oktmo_mark(ctx, target)
    return not (m and (m.get("status") == "confirmed" or m.get("source") == "user"))


def _repick_oktmo(ctx, target, label: str, docs, site_dir, rep, src: str) -> list[dict]:
    """Переподбор ОКТМО по новому адресу объекта (см. merge_into). Тот же код
    — источник уточняется (строка ✓), другой — сомнение с прежним кодом;
    подбор не удался — прежний код и пометка возвращаются."""
    from ecodoc.ai.analyzer import Accepted, Rejected
    from ecodoc.intake.intake import _object_label, autopick_oktmo
    old_code = str(getattr(target, "oktmo", "") or "")
    old_how = str(getattr(target, "oktmo_source", "") or "")
    old_mark = _oktmo_mark(ctx, target)
    target.oktmo = ""
    try:
        recs = autopick_oktmo(ctx, objects=[target], docs=docs, site_dir=site_dir, address_source=label)
    except Exception as e:                       # подбор ОКТМО не рушит приём
        recs = []
        rep.errors.append(f"ОКТМО по адресу РНС не подобран: {e}")
    rec = recs[0] if recs else None
    if not (rec and rec.get("status") == "picked" and str(getattr(target, "oktmo", "") or "")):
        target.oktmo, target.oktmo_source = old_code, old_how
        if old_mark is not None and isinstance(ctx.extra, dict):
            label_obj = _object_label(target)
            ctx.extra["oktmo_auto"] = [m for m in (ctx.extra.get("oktmo_auto") or [])
                                       if not (isinstance(m, dict) and m.get("object") == label_obj)] + [old_mark]
        return recs
    value = str(rec.get("value") or "")
    if target.oktmo == old_code:
        new_how = str(getattr(target, "oktmo_source", "") or "")
        if new_how == old_how or rec.get("source") == "document":
            # подбор снова прошёл по документу площадки (адрес РНС без округа:
            # другой регион, форма без п. 3.3.2) — источник не уточнился, и
            # отчёт этого не утверждает (ревью A2 28.10.2026, мелочь 4)
            rep.accepted.append(Accepted("объект.oktmo", f"{target.oktmo}" + (f" ({value})" if value else "")
                                         + f" (подтверждён заново по новому адресу — {label}; "
                                           f"источник прежний: {new_how or old_how})", src))
        else:
            rep.accepted.append(Accepted("объект.oktmo", f"{target.oktmo}" + (f" ({value})" if value else "")
                                         + f" (источник уточнён: {label}; было: {old_how})", src))
    else:
        rep.doubts.append(Rejected("объект.oktmo", f"{target.oktmo}" + (f" ({value})" if value else ""),
                                   f"подобран заново по новому адресу ({label}); прежний код {old_code} "
                                   f"({old_how}) заменён — проверьте", src))
    return recs


def sync_oktmo_source(ctx, objects=None, docs=None, site_dir=None, rep=None, src: str = "",
                      timeout: int = 3) -> list[dict]:
    """ОКТМО, подобранный автоматически по ПРЕЖНЕМУ адресу объекта, после
    замены адреса (выписка НВОС поверх адреса РНС в более поздней партии:
    объект А, 02.10.2026, партии 1827 → 1844) подтверждается заново по
    нынешнему адресу — подпись источника («адрес РНС» / «адрес выписки НВОС»
    / «адрес объекта») соответствует адресу, который стоит у объекта в итоге
    (ЗА-9, закрытие волны A; раньше подпись «адрес РНС» оставалась при
    адресе из выписки). Тот же код — пометка extra.oktmo_auto и
    objects[].oktmo_source обновляются, в отчёт ✓ «источник уточнён»;
    другой код или подбор не удался — код и подпись прежние, в пометке
    примечание «адрес объекта заменён … — прежний код оставлен, проверьте»
    (и сомнение в rep), по тому же адресу повторно не проверяется.
    Подтверждённый/введённый вручную код и объект без пометки с адресом
    подбора (старые базы) не трогаются. Вызывается из
    workspace._complete_objects (каждая загрузка площадки, без rep —
    пометка и oktmo_source в базе); приём/GUI могут вызвать с rep — тогда
    ✓/сомнение попадают в отчёт. Возвращает пометки по проверенным объектам."""
    from ecodoc.ai.analyzer import Accepted, Rejected
    from ecodoc.core.workspace import same_object_value
    from ecodoc.intake.intake import _object_label, autopick_oktmo
    out: list[dict] = []
    if not isinstance(getattr(ctx, "extra", None), dict):
        return out
    for o in (objects if objects is not None else list(getattr(ctx, "objects", None) or [])):
        if not _oktmo_is_auto(ctx, o):
            continue
        mark = _oktmo_mark(ctx, o)
        addr = str(getattr(o, "address", "") or "").strip()
        was = str((mark or {}).get("address") or "").strip()
        if not (mark and addr and was) or same_object_value("address", addr, was):
            continue
        if str(mark.get("resync_checked") or "").strip() == addr:
            continue
        label = _address_source_label(ctx, o)
        old_code = str(getattr(o, "oktmo", "") or "")
        old_how = str(getattr(o, "oktmo_source", "") or "")
        old_mark = dict(mark)
        o.oktmo = ""
        try:
            recs = autopick_oktmo(ctx, objects=[o], timeout=timeout, docs=docs, site_dir=site_dir,
                                  address_source=label)
        except Exception as e:                   # подбор ОКТМО не рушит загрузку/приём
            recs = []
            if rep is not None:
                rep.errors.append(f"ОКТМО по новому адресу объекта не подобран: {e}")
        rec = recs[0] if recs else None
        new_code = str(getattr(o, "oktmo", "") or "")
        if rec and rec.get("status") == "picked" and new_code == old_code:
            value = str(rec.get("value") or "")
            note = f"подтверждён заново по нынешнему адресу ({label}); было: {old_how}"
            rec["note"] = "; ".join(x for x in (str(rec.get("note") or ""), note) if x)
            if rep is not None:
                rep.accepted.append(Accepted("объект.oktmo", f"{old_code}" + (f" ({value})" if value else "")
                                             + f" (источник уточнён: {label}; было: {old_how})", src))
            out.append(rec)
            continue
        # другой код или не подобран — прежний код и подпись остаются, расхождение видно
        o.oktmo, o.oktmo_source = old_code, old_how
        if rec and rec.get("status") == "picked" and new_code:
            other = (f"по нынешнему адресу подбирается другой код {new_code}"
                     + (f" ({rec.get('value')})" if rec.get("value") else ""))
        else:
            other = "по нынешнему адресу код не подобран"
        why = (f"адрес объекта заменён ({label}: «{addr[:80]}»), а код {old_code} подобран по прежнему "
               f"адресу «{was[:80]}»; {other} — прежний код оставлен, проверьте")
        old_mark["note"] = "; ".join(x for x in (str(old_mark.get("note") or ""), why) if x)
        old_mark["resync_checked"] = addr
        label_obj = _object_label(o)
        ctx.extra["oktmo_auto"] = [m for m in (ctx.extra.get("oktmo_auto") or [])
                                   if not (isinstance(m, dict) and m.get("object") == label_obj)] + [old_mark]
        if rep is not None:
            rep.doubts.append(Rejected("объект.oktmo", old_code, why, src))
        out.append(old_mark)
    return out


def render_lines(rec: dict, src_name: str) -> list[str]:
    out = [f"  ▸ {src_name} — РНС № {rec.get('permit_number') or '—'}"
           + (f" от {rec['permit_date']}" if rec.get("permit_date") else "")
           + (f" до {rec['permit_valid_until']}" if rec.get("permit_valid_until") else "")
           + (f"; застройщик {rec['developer'][:60]}" if rec.get("developer") else "")]
    out.append(f"      объект: {(rec.get('name') or '—')[:80]}; ОКС: {(rec.get('oks_name') or '—')[:60]}")
    out.append(f"      адрес: {(rec.get('address') or '—')[:100]}"
               + (f"; кадастр {rec['cadastral']}" if rec.get("cadastral") else ""))
    exp = rec.get("expertise") or {}
    if exp.get("number"):
        out.append(f"      экспертиза: № {exp['number']}" + (f" от {exp['date']}" if exp.get("date") else "")
                   + (f", {exp['body'][:60]}" if exp.get("body") else ""))
    return out


# ── титул тома ООС (П13) ─────────────────────────────────────────────────
_CIPHER_RX = re.compile(r"(?<![\w/.\-])([A-ZА-ЯЁ0-9]{1,6}(?:[-/][A-ZА-ЯЁ0-9]{1,8}){0,4}[-/] ?(?:ПМООС|ООС|ОВОС))(?![\w]|\.[А-ЯA-Z])")
_EXPERTISE_RX = re.compile(
    r"заключени\w*\s+(?:(?:государственн|негосударственн)\w+\s+)?экспертиз\w*[^№\n]{0,120}?"
    r"№\s*(?P<no>[\d]{2}-\d-\d-\d-\d{6}-\d{4}|[\d-]{10,})\s*(?:от\s*(?P<d>\d{2}\.\d{2}\.\d{4}))?", re.I)
_OOS_TITLE_PAGES = 3


def oos_title_facts(doc) -> dict:
    """Шифр тома ООС и реквизиты экспертизы с титульных листов (первые три):
    {cipher, expertise{number, date}}; пусто — если на титуле нет."""
    pages = list(getattr(doc, "pages", None) or [getattr(doc, "text", "") or ""])[:_OOS_TITLE_PAGES]
    text = "\n".join(p or "" for p in pages)
    out: dict = {"cipher": "", "expertise": {}}
    counts: dict[str, int] = {}
    for m in _CIPHER_RX.finditer(text):
        c = re.sub(r"\s+", "", m.group(1))
        counts[c] = counts.get(c, 0) + 1
    if counts:
        out["cipher"] = max(counts.items(), key=lambda kv: (kv[1], -len(kv[0])))[0]
    m = _EXPERTISE_RX.search(re.sub(r"[ \t]*\n[ \t]*", " ", text))
    if m:
        out["expertise"] = {"number": m.group("no"), "date": m.group("d") or ""}
    return out


def merge_oos_title(ctx, facts: dict, src: str, rep=None) -> list[str]:
    """extra.oos_cipher (+ extra.oos_ciphers по файлам), extra.expertise —
    только если не задана из РНС. Возвращает строки отчёта приёма."""
    from ecodoc.ai.analyzer import Accepted, ExtractionReport
    if rep is None:
        rep = ExtractionReport()
    if not isinstance(getattr(ctx, "extra", None), dict):
        ctx.extra = {}
    lines: list[str] = []
    cipher = (facts or {}).get("cipher") or ""
    if cipher:
        ciphers = ctx.extra.get("oos_ciphers") if isinstance(ctx.extra.get("oos_ciphers"), dict) else {}
        ciphers[src] = cipher
        ctx.extra["oos_ciphers"] = ciphers
        if not ctx.extra.get("oos_cipher"):
            ctx.extra["oos_cipher"] = cipher
            rep.accepted.append(Accepted("extra.oos_cipher", cipher, src))
        lines.append(f"  ▸ {src}: шифр тома ООС {cipher}")
    exp = (facts or {}).get("expertise") or {}
    if exp.get("number"):
        cur = ctx.extra.get("expertise") if isinstance(ctx.extra.get("expertise"), dict) else {}
        if not cur or not cur.get("number"):
            ctx.extra["expertise"] = {"number": exp["number"], "date": exp.get("date") or "",
                                      "body": "", "source": "титул ООС", "src": src}
            rep.accepted.append(Accepted("extra.expertise", f"№ {exp['number']}"
                                         + (f" от {exp['date']}" if exp.get("date") else ""), src))
            lines.append(f"  ▸ {src}: экспертиза № {exp['number']}"
                         + (f" от {exp['date']}" if exp.get("date") else "") + " (с титула ООС)")
    return lines


__all__ = ["extract", "is_permit_doc", "parse_fields", "field_value", "assemble_address",
           "object_name", "merge_into", "render_lines", "oos_title_facts", "merge_oos_title",
           "LABELS"]
