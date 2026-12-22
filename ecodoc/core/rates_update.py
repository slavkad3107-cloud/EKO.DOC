"""Ставки платы за НВОС: проверка новизны в интернете и обновление справочника.

Требование эколога (08.09.2026): «при запуске искать ставки в интернете и
использовать всегда». Что реально возможно без ключей и подписок:

  check_online(timeout) — открытые страницы (КонсультантПлюс: карточка
      Распоряжения № 2409-р с пометкой «ред. от ДД.ММ.ГГГГ», поиск на
      publication.pravo.gov.ru) → дата новейшей редакции акта о ставках →
      сравнение с тем, что вшито в data/rates_nvos.json (_source_2026).
      Возвращает {latest_act, latest_date, our_act, our_date, newer, url, …}.
      Сеть недоступна → newer=False и текст ошибки, старт GUI не блокируется.

  apply(url) — скачивает документ (PDF/HTML/JSON) и обновляет ставки.
      Честно: сами акты — это PDF-таблицы «№ | наименование | 2026 … 2030»
      БЕЗ кодов веществ; извлечение регэкспом по строкам работает на
      машиночитаемом тексте (текстовый слой PDF, HTML КонсультантПлюс) и
      сопоставляет позиции по наименованию с уже вшитыми (sanitize.norm_name).
      Скан без текстового слоя не разбирается — apply сообщает об этом и
      ничего не меняет. Перед записью — бэкап rates_nvos.json.bak-<дата>.
      Надёжный путь — JSON того же вида, что rates_by_year[год]
      ({"year": 2026, "air": {...}, "water": {...}, "waste_by_class": {...}}).

Волна ЗП-1, зона S1 (P9-22, 14.11.2026): отметка о проверке (mark_checked)
больше не переписывает справочник ставок программы (418 КБ при каждом
запуске окна на каждом компьютере — синхронизация OneDrive, «изменённый»
файл в дереве разработки, неполный файл для параллельного чтения) — она
лежит в папке настроек config_dir()/rates_check.json и читается our_act(),
если свежее вшитой. Вшитые checked_online / latest_seen_online — «состояние
на момент выпуска», их больше никто не переписывает. apply пишет справочник
атомарно (core/atomic: временный файл с уникальным именем + замена) после
обратного разбора собранного текста; сбой на любом шаге оставляет прежний
справочник целым, в ответе — причина.
"""
from __future__ import annotations

import json
import re
import shutil
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path

from ecodoc.core import sanitize
from ecodoc.core.atomic import write_text_atomic
from ecodoc.core.refdata import DATA_DIR, rates_nvos

RATES_PATH = DATA_DIR / "rates_nvos.json"
CHECK_FILE = "rates_check.json"


def check_path() -> Path:
    """Отметка о последней проверке ставок в интернете — в папке настроек
    машины (ECODOC_HOME), не в справочнике программы."""
    from ecodoc.ai.config import config_dir
    return config_dir() / CHECK_FILE


def last_check() -> dict:
    """{checked, checked_at, latest_seen_online{act, date, url}} из
    rates_check.json; {} — отметки нет или файл не читается."""
    try:
        data = json.loads(check_path().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) EKO.DOC"}

# Открытые источники, где видна дата последней редакции акта о ставках.
# kind: consultant — карточка документа «(ред. от ДД.ММ.ГГГГ)»;
#       pravo — поиск официального опубликования по названию.
SOURCES = [
    {"name": "КонсультантПлюс — Распоряжение № 2409-р (ставки 2026-2030)",
     "url": "https://www.consultant.ru/document/cons_doc_LAW_513952/", "kind": "consultant"},
    # официальное опубликование: поиск по названию находит постановления
    # «О ставках платы…», «О дополнительных коэффициентах к ставкам платы…»
    # (распоряжения со ставками в этом поиске не показываются — их ведёт
    # карточка КонсультантПлюс выше)
    {"name": "publication.pravo.gov.ru — поиск «платы за негативное воздействие»",
     "url": "http://publication.pravo.gov.ru/search?name=%D0%BF%D0%BB%D0%B0%D1%82%D1%8B+%D0%B7%D0%B0+%D0%BD%D0%B5%D0%B3%D0%B0%D1%82%D0%B8%D0%B2%D0%BD%D0%BE%D0%B5+%D0%B2%D0%BE%D0%B7%D0%B4%D0%B5%D0%B9%D1%81%D1%82%D0%B2%D0%B8%D0%B5",
     "kind": "pravo"},
]
_PRAVO_ACT = re.compile(
    r"(Постановление|Распоряжение)\s+Правительства\s+Российской\s+Федерации\s+от\s+"
    r"(\d{2}\.\d{2}\.\d{4})\s+№\s*([\d\-рp]+)\s*\n?\s*[\"«]([^\"»]{0,200})")

_RU_DATE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")


def _iso(d: str) -> str:
    m = _RU_DATE.search(d or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else str(d or "")


def _checked(embedded: str) -> str:
    """Дата последней проверки: из rates_check.json папки настроек, если она
    свежее вшитой в справочник (состояние на момент выпуска), иначе вшитая."""
    mine = str(last_check().get("checked") or "")
    return mine if mine and mine > str(embedded or "") else str(embedded or "")


def our_act() -> dict:
    """Что вшито: акт, дата его последней известной редакции, ссылка."""
    src = rates_nvos().get("_source_2026") or {}
    known = src.get("latest_known_act") or {}
    if known.get("date"):
        # учтённые смежные акты (доп. коэффициенты и т. п.) — «мы знаем и про них»
        date_ = max([known["date"]] + [str(r.get("date") or "")
                                       for r in (known.get("related") or [])])
        return {"act": known.get("act", src.get("act", "")), "date": date_,
                "url": known.get("url", ""), "checked": _checked(src.get("checked_online", ""))}
    s4110 = src.get("source_4110r") or {}
    return {"act": src.get("act", ""), "date": _iso(s4110.get("publish_date", "")),
            "url": s4110.get("pdf", ""), "checked": _checked(src.get("checked_at", ""))}


def _fetch(url: str, timeout: float) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), str(r.headers.get("Content-Type") or "")


def _parse_consultant(html: str) -> dict:
    """Карточка КонсультантПлюс: заголовок и «(ред. от ДД.ММ.ГГГГ)»."""
    title = ""
    m = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
    if m:
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip()
    red = re.search(r"ред\.\s*от\s*(\d{2}\.\d{2}\.\d{4})", html)
    act = re.search(r"(Распоряжение|Постановление)\s+Правительства\s+РФ\s+от\s+"
                    r"(\d{2}\.\d{2}\.\d{4})\s+N\s*([\d\-рp]+)", html)
    out = {"title": title[:200]}
    if red:
        out["date"] = _iso(red.group(1))
        out["act"] = f"редакция от {red.group(1)}"
    elif act:
        out["date"] = _iso(act.group(2))
        out["act"] = f"{act.group(1)} Правительства РФ от {act.group(2)} № {act.group(3)}"
    if act:
        out["base_act"] = f"{act.group(1)} Правительства РФ от {act.group(2)} № {act.group(3)}"
    return out


def _parse_pravo(html: str) -> dict:
    """Результаты поиска на pravo.gov.ru: берём самую свежую дату документа
    со словами «ставк… платы за негативное воздействие»."""
    text = re.sub(r"<[^>]+>", "\n", html)
    text = re.sub(r"[ \t\r]+", " ", text)
    best: dict = {}
    for m in _PRAVO_ACT.finditer(text):
        kind, d, num, title = m.groups()
        # только акты о ставках / коэффициентах к ставкам платы за НВОС
        if not re.search(r"ставк\w*\s+платы\s+за\s+негативное", title, re.I):
            continue
        iso = _iso(d)
        if iso > best.get("date", ""):
            best = {"act": f"{kind} Правительства РФ от {d} № {num} «{title.strip()}»",
                    "date": iso}
    return best


def check_online(timeout: float = 10) -> dict:
    """Есть ли акт о ставках новее вшитого. Никогда не бросает исключений."""
    ours = our_act()
    res = {"our_act": ours.get("act", ""), "our_date": ours.get("date", ""),
           "our_url": ours.get("url", ""), "latest_act": "", "latest_date": "",
           "newer": False, "url": "", "checked": date.today().isoformat(),
           "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
           "sources": [], "error": ""}
    errors = []
    for src in SOURCES:
        try:
            body, ctype = _fetch(src["url"], timeout)
            html = body.decode("utf-8", "replace")
            info = _parse_consultant(html) if src["kind"] == "consultant" else _parse_pravo(html)
            entry = {"name": src["name"], "url": src["url"], **info}
            res["sources"].append(entry)
            if info.get("date") and info["date"] > res["latest_date"]:
                res["latest_date"] = info["date"]
                res["latest_act"] = info.get("act", "")
                res["url"] = src["url"]
        except (urllib.error.URLError, OSError, ValueError) as e:
            errors.append(f"{src['name']}: {str(e)[:120]}")
    if errors:
        res["error"] = "; ".join(errors)
    if res["latest_date"] and res["our_date"]:
        res["newer"] = res["latest_date"] > res["our_date"]
    res["text"] = summary(res)
    return res


def summary(res: dict) -> str:
    """Одна строка для плашки при запуске."""
    if res.get("newer"):
        return (f"⚠ ставки платы за НВОС: в интернете найдена более новая редакция "
                f"({res.get('latest_act') or res.get('latest_date')}) — в программе "
                f"редакция от {res.get('our_date')}. Проверьте и обновите "
                f"(Сервис → Ставки платы за НВОС).")
    if res.get("latest_date"):
        return (f"ставки платы за НВОС актуальны: последняя редакция {res['latest_date']} "
                f"(проверено в интернете {res.get('checked')})")
    if res.get("error"):
        return (f"ставки платы за НВОС: проверка в интернете не удалась "
                f"({res['error'][:100]}) — работаем по вшитым ставкам "
                f"(редакция от {res.get('our_date')})")
    return f"ставки платы за НВОС: редакция от {res.get('our_date')}"


# ── обновление ───────────────────────────────────────────────────────────────
# строка таблицы: «№. наименование ставка …». Наименование может начинаться с
# цифры, если за ней — дефис («1,2,3-трихлорпропан», «2,4-Д», «4,4'-ДДТ»,
# «1-Бутантиол»): раньше такие строки не разбирались и в unmatched не попадали
_ROW = re.compile(
    r"^\s*(?P<n>\d{1,3})[.)]?\s+(?P<name>(?:\d[\d,'’ʼ]*-|[^\d\s]).*?)\s+"
    r"(?P<nums>(?:\d[\d ]*(?:[.,]\d+)?\s+){0,9}\d[\d ]*(?:[.,]\d+)?)\s*$")

# заголовок раздела ставок (№ 2409-р в ред. № 2887-р): «I. Ставки платы за
# выбросы …», «II. … сбросы …», «III. … размещение отходов …», «IV / V … крестьянских
# (фермерских) хозяйств», «VI / VII … централизованные системы водоотведения …
# I / II категории»
_SECTION_HDR = re.compile(
    r"^\s*(?:(?P<rn>[IVXІ]{1,4})\.\s*)?Ставки\s+платы\s+за\s+(?P<what>выброс|сброс|размещени)",
    re.I)
_ROMAN = {"I": "air", "II": "water", "III": "", "IV": "air_kfh", "V": "water_kfh",
          "VI": "water_vo1", "VII": "water_vo2"}
#: таблицы ставок года, которые apply обновляет (общие и разделы IV–VII)
SECTION_TABLES = ("air", "water", "air_kfh", "water_kfh", "water_vo1", "water_vo2")


def section_of_header(line: str) -> str | None:
    """Таблица ставок по заголовку раздела: air / water / air_kfh / water_kfh /
    water_vo1 / water_vo2; "" — раздел, который apply не обновляет (III,
    отходы); None — строка не заголовок раздела."""
    m = _SECTION_HDR.match(line or "")
    if not m:
        return None
    low = line.lower()
    what = m.group("what").lower()
    if what.startswith("размещени"):
        return ""
    medium = "air" if what.startswith("выброс") else "water"
    if "крестьянск" in low or "фермерск" in low:
        return "air_kfh" if medium == "air" else "water_kfh"
    if "водоотведени" in low and medium == "water":
        if re.search(r"(?<![IVXІ])II\s+категори", line):
            return "water_vo2"
        if re.search(r"(?<![IVXІ])I\s+категори", line):
            return "water_vo1"
    rn = (m.group("rn") or "").upper().replace("І", "I")
    if rn in _ROMAN and _ROMAN[rn] and _ROMAN[rn].startswith(medium):
        return _ROMAN[rn]
    return medium


# число в строке акта: «1 965,9» — пробел бывает и границей ставок, и
# разделителем тысяч; неразрывный / узкий пробел между цифрами — только
# разделитель тысяч
_PLAIN_RX = re.compile(r"\d+(?:[.,]\d+)?")
_NBSP_THOUSANDS = re.compile(r"(?<=\d)[" + chr(0xA0) + chr(0x202F) + chr(0x2009)  # неразрывный,
                             + r"](?=\d{3}(?!\d))")                             # узкий, тонкий
#: причина пустых ставок строки (apply пишет её в unmatched)
AMBIGUOUS = ("числа неоднозначны — пробел и граница ставок, и разделитель тысяч "
             "(«1 965,9») или число в наименовании; внесите ставки вручную")


def _num(s: str) -> float:
    return float(s.replace(" ", "").replace(",", "."))


def _gluable(a: str, b: str) -> bool:
    """«a b» может быть одним числом с разделителем тысяч: a — целое из 1–3
    цифр (или группа из трёх цифр), b — ровно три цифры целой части."""
    return bool(re.fullmatch(r"\d{1,3}", a) and re.fullmatch(r"\d{3}(?:[.,]\d+)?", b))


def _parses(toks: list[str], counts: tuple) -> dict:
    """Разбор чисел toks в k ставок для k из counts: {k: [строки] | None}.
    Склеить можно только соседей, где _gluable (места склейки независимы):
    k = len(toks) — без склейки, k = len(toks) − «мест склейки» — склеено всё
    (оба разбора единственны); k между ними — несколько разборов (None —
    неоднозначно); k вне — разбора нет (ключа нет)."""
    gl = [i for i in range(len(toks) - 1) if _gluable(toks[i], toks[i + 1])]
    hi, lo = len(toks), len(toks) - len(gl)
    out: dict = {}
    for k in counts:
        if k == hi:
            out[k] = list(toks)
        elif k == lo:
            full, cur = [], toks[0]
            for i in range(1, len(toks)):
                if i - 1 in gl:
                    cur += " " + toks[i]
                else:
                    full.append(cur)
                    cur = toks[i]
            full.append(cur)
            out[k] = full
        elif lo < k < hi:
            out[k] = None
    return out


def _split_nums(text: str, years: list[int]) -> tuple[list[str], list[float], str]:
    """Ставки строки: (хвост наименования, ставки, причина отказа). Не угадываем:
      • чисел ровно len(years) (или одно) — ставки без склейки («219 294,9
        491,5 983 1965,9» — пять ставок, а не 219294,9 и сдвиг лет);
      • иначе — склейка «1 965,9», если она даёт ровно len(years) (или одно)
        число единственным способом;
      • число в конце наименования («БПК 5») — только если после первого числа
        склейка даёт ровно len(years) ставок;
      • несколько разборов («219 294,9 491,5 983 1 965,9»: склеить «219 294,9»
        или «1 965,9»; «БПК 5 885,2 …»: «5885,2» или «БПК 5») — ставок нет,
        причина AMBIGUOUS (раньше лишнее число уходило в наименование и ставки
        сдвигались по годам);
      • склейка всех чисел в одно — только для двух чисел («1 965,9»): у
        строки «300 400 500 600» (ставок меньше, чем лет) склейка в
        300400500600 — лишь один из разборов (четыре ставки, частичная
        склейка), ставок нет, причина AMBIGUOUS (раньше 300400500600 молча
        становилось ставкой первого года)."""
    n = len(years)
    toks = _PLAIN_RX.findall(text)
    if not toks:
        return [], [], ""
    if len(toks) in (1, n):
        return [], [_num(x) for x in toks], ""
    counts = (n, 1) if n != 1 else (1,)
    main = _parses(toks, counts)
    alt = (_parses(toks[1:], (n,)) if re.fullmatch(r"\d+", toks[0]) and len(toks) > 1 else {})
    if n in main:
        if main[n] is None or n in alt:
            return [], [], AMBIGUOUS
        return [], [_num(x) for x in main[n]], ""
    if n in alt:
        if alt[n] is None:
            return [], [], AMBIGUOUS
        return [toks[0]], [_num(x) for x in alt[n]], ""
    if main.get(1):
        # склейка всех чисел в одно — только одна склейка («1 965,9»); при
        # n == 1 сюда не доходим (разбор на одну ставку — ветка «n in main»)
        if len(toks) == 2:
            return [], [_num(x) for x in main[1]], ""
        return [], [], AMBIGUOUS
    return [], [], ""


def parse_rows(text: str, years: list[int] | None = None) -> list[dict]:
    """Строки «№ | наименование | ставка(и)» из текста акта.

    Возвращает [{'n', 'name', 'rates': {год: ставка}, 'section'}]. Если в
    строке одна ставка — она относится к первому году из years (или к
    'rate'). section — таблица ставок по последнему заголовку раздела выше
    строки (section_of_header: air / water / air_kfh / …; "" — раздел III;
    None — заголовка не было). Строка, числа которой не разобраны или
    неоднозначны (_split_nums), — с пустыми rates и причиной 'why' (apply
    называет её в unmatched)."""
    years = years or [2026, 2027, 2028, 2029, 2030]
    rows = []
    section = None
    for line in text.splitlines():
        hdr = section_of_header(line)
        if hdr is not None:
            section = hdr
            continue
        line = _NBSP_THOUSANDS.sub("", line)
        m = _ROW.match(line)
        if not m:
            continue
        head, nums, why = _split_nums(m.group("nums"), years)
        name = " ".join([m.group("name").strip()] + head).strip(" -–—|")
        if len(name) < 3:
            continue
        if not nums:
            rates = {}
        elif len(nums) == 1:
            rates = {years[0]: nums[0]}
        else:
            rates = {y: v for y, v in zip(years, nums[-len(years):])}
        row = {"n": int(m.group("n")), "name": name, "rates": rates, "section": section}
        if why:
            row["why"] = why
        rows.append(row)
    return rows


def _pdf_page_lines(page) -> list[str]:
    """Строки страницы PDF по координатам слов (ЗП-10, X9-11): слова с
    близкой вертикальной координатой (центры отличаются меньше чем на
    половину высоты строки) — одна строка, слева направо. page.get_text
    ('text') отдаёт каждую ячейку таблицы отдельной строкой («1.» /
    наименование / «219» / «294,9» …), и parse_rows не находил ни одной
    строки акта."""
    words = page.get_text("words") or []
    rows: list = []                     # [центр y, высота, [(x0, слово)]]
    for w in sorted(words, key=lambda t: ((t[1] + t[3]) / 2, t[0])):
        x0, y0, x1, y1, word = w[0], w[1], w[2], w[3], w[4]
        yc, h = (y0 + y1) / 2, max(y1 - y0, 1.0)
        if rows and abs(yc - rows[-1][0]) < 0.5 * min(h, rows[-1][1]):
            rows[-1][2].append((x0, word))
        else:
            rows.append([yc, h, [(x0, word)]])
    return [" ".join(word for _x, word in sorted(r[2], key=lambda t: t[0])) for r in rows]


# строка таблицы — только самый внутренний <tr>: внутри него нет ни <tr, ни
# <table (ЗП-10, второй заход): иначе в таблице вёрстки, обёрнутой вокруг
# акта, внешний <tr> захватывал заголовок раздела, шапку лет и первую строку
# данных до первого </tr> — и первая строка раздела пропадала молча
_TR_RX = re.compile(r"<tr\b[^>]*>(?:(?!<tr\b|<table\b).)*?</tr\s*>", re.I | re.S)


def _html_row(tr: str) -> str:
    """Строка таблицы HTML (<tr>…</tr>) — одна строка текста (ЗП-10,
    NORMS9-5): ячейки через два пробела, внутри ячейки теги, &nbsp; и любые
    пробельные символы (в том числе переводы строк вёрстки и <p> внутри
    ячейки, как на странице КонсультантПлюс) — один пробел."""
    cells = re.split(r"</t[dh]\s*>", tr, flags=re.I)
    out = []
    for cell in cells:
        # индексы формул («PM<sub>10</sub>», «C<sub>6</sub>H<sub>14</sub>») —
        # слитно, без пробела: иначе цифры индекса читались как ставка
        s = re.sub(r"</?su[bp]\b[^>]*>", "", cell, flags=re.I)
        s = re.sub(r"<[^>]+>", " ", s)
        s = re.sub(r"&nbsp;|&#160;|&#xa0;", " ", s, flags=re.I)
        s = re.sub(r"\s+", " ", s).strip()
        if s:
            out.append(s)
    return "  ".join(out)


def _html_text(txt: str) -> str:
    """Текст страницы HTML: строки таблиц — по одной строке текста на <tr>
    (_html_row; заголовок раздела в <td colspan> — своя строка), вне таблиц —
    перевод строки по <br>, </p>, </div>, </li>, </h1…6>, как раньше."""
    def plain(part: str) -> str:
        part = re.sub(r"<br\s*/?>|</(p|tr|div|li|h\d)>", "\n", part, flags=re.I)
        part = re.sub(r"</t[dh]>", " | ", part, flags=re.I)
        part = re.sub(r"<[^>]+>", " ", part)
        part = re.sub(r"&nbsp;", " ", part)
        part = re.sub(r"[ \t]+", " ", part)
        return part.replace(" | ", "  ")
    out, pos = [], 0
    for m in _TR_RX.finditer(txt):
        out.append(plain(txt[pos:m.start()]))
        out.append("\n" + _html_row(m.group(0)) + "\n")
        pos = m.end()
    out.append(plain(txt[pos:]))
    return "".join(out)


def _text_of(body: bytes, ctype: str, url: str) -> tuple[str, str]:
    """(вид, текст): json / text. PDF читаем через PyMuPDF, если он есть:
    строки — по координатам слов (_pdf_page_lines); HTML — строка таблицы
    одной строкой текста (_html_text)."""
    head = body[:8]
    if head.startswith(b"%PDF"):
        try:
            import fitz  # PyMuPDF — уже есть в проекте
        except ImportError:
            raise ValueError("PDF без PyMuPDF не прочитать — установите pymupdf")
        doc = fitz.open(stream=body, filetype="pdf")
        text = "\n".join("\n".join(_pdf_page_lines(page)) for page in doc)
        if len(text.strip()) < 200:
            raise ValueError("в PDF нет текстового слоя (скан) — таблицу ставок "
                             "автоматически не извлечь, обновите вручную")
        return "text", text
    txt = body.decode("utf-8", "replace")
    if "json" in ctype or url.lower().endswith(".json") or txt.lstrip().startswith("{"):
        return "json", txt
    if "<" in txt[:500]:
        txt = _html_text(txt)
    return "text", txt


def _backup() -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = RATES_PATH.with_name(f"{RATES_PATH.name}.bak-{stamp}")
    shutil.copy2(RATES_PATH, dst)
    return dst


def _synonyms(name: str) -> set[str]:
    """Наименование и его синонимы в скобках, нормализованные."""
    out = {sanitize.norm_name(name)}
    for grp in re.findall(r"\(([^)]*)\)", str(name or "")):
        for syn in re.split(r"[;,]", grp):
            s = sanitize.norm_name(syn)
            if len(s) >= 4:
                out.add(s)
    out.discard("")
    return out


# ── год ставок по шапке таблицы (волна ЗП-9) ────────────────────────────────
# ячейка шапки «2026 год» / «2026 г.»; строка шапки — только такие ячейки
# (сноски «ставка, установленная на 2026 год, …» шапкой не считаются)
_YEAR_CELL = re.compile(r"(?<!\d)(20\d{2})\s*(?:год(?![а-яё])|г\.)", re.I)


def _years_of(text: str) -> list[int]:
    """Годы граф таблицы ставок из шапки акта: первая строка (или подряд
    идущие строки), состоящая только из ячеек «2026 год», «2027 год» …
    (порядок как в шапке, без повторов); [] — шапки с годами нет."""
    years: list[int] = []
    started = False
    for line in str(text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        cells = _YEAR_CELL.findall(s)
        rest = re.sub(r"[\s|;,.:]", "", _YEAR_CELL.sub("", s))
        if cells and not rest:
            started = True
            for c in cells:
                if int(c) not in years:
                    years.append(int(c))
            continue
        if started:
            break
    return years


# ── сопоставление строки акта с позицией справочника (волна ЗП-9) ──────────
#: строка подходит к нескольким позициям таблицы или позиция получает разные
#: ставки от нескольких строк — ставки не пишутся (apply: в unmatched)
AMBIGUOUS_MATCH = "неоднозначное сопоставление"
#: общие слова в скобках («смесь изомеров», «в пересчете на …») — не синоним
#: вещества: раньше «Амилены (смесь изомеров; …)» и «Гидроксиметилбензол
#: (крезол; смесь изомеров …)» сопоставлялись друг с другом
_GENERIC_SYN = re.compile(r"^(?:смес|сумм|изомер|в пересчете|по молекуле|в том числе|включая)")
_LAT_CYR = str.maketrans("aceopxyk", "асеорхук")


def _nm(name) -> str:
    """Наименование для сравнения: sanitize.norm_name (без уточнений в
    скобках), дефис без пробелов вокруг («C1 - C5» ≡ «C1-C5»), латинские
    буквы-двойники — кириллицей («o-Диметилфталат» ≡ «о-Диметилфталат»)."""
    return re.sub(r"\s*-\s*", "-", sanitize.norm_name(name)).translate(_LAT_CYR)


def _head(name) -> str:
    """Наименование до первой скобки / «/в пересчете…/» — для проверки, что
    номер позиции строки акта и позиция справочника — одно вещество."""
    return _nm(re.split(r"[(/]", str(name or ""), maxsplit=1)[0])


def _syn(name) -> set[str]:
    """Наименование и его синонимы в скобках (как _synonyms), для сравнения."""
    out = {_nm(name)}
    for grp in re.findall(r"\(([^)]*)\)", str(name or "")):
        for part in re.split(r"[;,]", grp):
            s = _nm(part)
            if len(s) >= 4:
                out.add(s)
    out.discard("")
    return out


class _Index:
    """Позиции таблицы раздела одного года: ключ → позиция (копии alias_of /
    as_code той же таблицы — к своей позиции), наименования, номера pos,
    синонимы. Синоним, который есть у нескольких позиций, — общий, им не
    сопоставляем."""

    def __init__(self, sect: dict):
        self.sect = sect
        self.group: dict = {}
        self.members: dict = {}
        self.names: dict = {}
        self.by_nm: dict = {}
        self.by_pos: dict = {}
        self.by_syn: dict = {}
        for k, rec in sect.items():
            if not isinstance(rec, dict):
                continue
            g = rec.get("alias_of") or rec.get("as_code") or k
            g = g if isinstance(sect.get(g), dict) else k
            self.group[k] = g
            self.members.setdefault(g, []).append(k)
        for k, g in self.group.items():
            rec = sect[k]
            name = str(rec.get("name") or "")
            if name:
                self.names.setdefault(g, []).append(name)
                self.by_nm.setdefault(_nm(name), set()).add(g)
                for s in _syn(name):
                    self.by_syn.setdefault(s, set()).add(g)
            if rec.get("pos") not in (None, ""):
                try:
                    self.by_pos.setdefault(int(rec["pos"]), set()).add(g)
                except (TypeError, ValueError):
                    pass

    def title(self, g) -> str:
        return (self.names.get(g) or [g])[0][:60]

    def compatible(self, name, g) -> bool:
        """Наименование строки и позиция g — одно вещество: совпадает
        наименование или его начало до скобки, одно продолжает другое целым
        словом, или общий синоним, который есть только у этой позиции."""
        a, h = _nm(name), _head(name)
        mine = {s for s in _syn(name) if not _GENERIC_SYN.match(s)}
        for other in self.names.get(g) or ():
            b = _nm(other)
            if not a or not b:
                continue
            if a == b or (h and len(h) >= 4 and h == _head(other)):
                return True
            short, long_ = (a, b) if len(a) < len(b) else (b, a)
            if long_.startswith(short) and not long_[len(short)].isalnum():
                return True
            if any(self.by_syn.get(s) == {g} for s in mine & _syn(other)):
                return True
        return False

    def match(self, n, name) -> tuple[str | None, str]:
        """(позиция, причина): номер строки — по pos таблицы раздела, если
        позиция с этим номером — то же вещество; иначе точное наименование;
        иначе синоним в скобках, который есть ровно у одной позиции (общие
        слова и синонимы нескольких позиций не в счёт). Несколько кандидатов
        или номер и наименование указывают на разные позиции — (None,
        «неоднозначное сопоставление …»); не найдено — (None, "")."""
        by_name = self.by_nm.get(_nm(name), set())
        by_pos = self.by_pos.get(int(n), set()) if n is not None else set()
        pos_ok = {g for g in by_pos if self.compatible(name, g)}
        if len(by_name) > 1:
            return None, (f"{AMBIGUOUS_MATCH}: наименование есть у нескольких позиций ("
                          + "; ".join(f"«{self.title(g)}»" for g in sorted(by_name)) + ")")
        if by_name:
            g = next(iter(by_name))
            if pos_ok and g not in pos_ok:
                other = sorted(pos_ok)[0]
                return None, (f"{AMBIGUOUS_MATCH}: по номеру позиции {n} — «{self.title(other)}», "
                              f"по наименованию — «{self.title(g)}»")
            return g, ""
        if len(pos_ok) == 1:
            return next(iter(pos_ok)), ""
        if len(pos_ok) > 1:
            return None, (f"{AMBIGUOUS_MATCH}: позиций с номером {n} несколько ("
                          + "; ".join(f"«{self.title(g)}»" for g in sorted(pos_ok)) + ")")
        cand: set = set()
        for s in _syn(name):
            groups = self.by_syn.get(s) or set()
            if _GENERIC_SYN.match(s) or len(groups) != 1:
                continue                # общий синоним — не признак вещества
            cand |= groups
        if len(cand) > 1:
            return None, (f"{AMBIGUOUS_MATCH}: по синонимам в скобках подходят несколько позиций ("
                          + "; ".join(f"«{self.title(g)}»" for g in sorted(cand)) + ")")
        if cand:
            g = next(iter(cand))
            if by_pos:
                other = sorted(by_pos)[0]
                return None, (f"{AMBIGUOUS_MATCH}: по номеру позиции {n} — «{self.title(other)}», "
                              f"по синониму в скобках — «{self.title(g)}»")
            return g, ""
        return None, ""


#: ставка из текста отличается от прежней больше чем во столько раз — не
#: применяется (ошибка разбора: склейка чисел, потерянная запятая), а
#: называется в unmatched
PLAUSIBLE_RATIO = 10


def _implausible(new, old) -> bool:
    """Новая ставка отличается от прежней больше чем в PLAUSIBLE_RATIO раз
    (прежней нет или она 0 — сравнить не с чем, не отказ)."""
    try:
        new, old = float(new), float(old)
    except (TypeError, ValueError):
        return False
    if old <= 0:
        return False
    return new <= 0 or new / old > PLAUSIBLE_RATIO or new / old < 1 / PLAUSIBLE_RATIO


def _rate_text(v) -> str:
    return (f"{v:,.4f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",")
            if isinstance(v, (int, float)) else str(v))


def _implausible_text(y, rate, old) -> str:
    """Причина отказа неправдоподобной ставки (unmatched) — одни слова для
    текста акта и JSON."""
    return (f"ставка {y} года {_rate_text(rate)} отличается от прежней "
            f"{_rate_text(old)} больше чем в {PLAUSIBLE_RATIO} раз — проверьте "
            f"разбор строки и внесите ставку вручную")


#: место ручного ввода ставок словами окна (сообщения apply — без пути файла)
MANUAL_PLACE = "Сервис → Ставки платы за НВОС"

# номер официального опубликования акта в адресе publication.pravo.gov.ru:
# …/document/<16 цифр> или …?eoNumber=<16 цифр>
_PRAVO_EO = re.compile(r"publication\.pravo\.gov\.ru/.*?(?:document/|eoNumber=)(\d{16})(?!\d)", re.I)
# наименование акта в тексте документа: «Распоряжение Правительства Российской
# Федерации от 10.07.2025 № 1852-р» / «ПОСТАНОВЛЕНИЕ от 15 сентября 2020 г. № 1430»
_ACT_IN_TEXT = re.compile(
    r"((?:Постановление|Распоряжение)\s+Правительства\s+Российской\s+Федерации\s+от\s+"
    r"\d{2}\.\d{2}\.\d{4}\s+№\s*[\d\-рp]+)|"
    r"(?:^|\n)\s*(ПОСТАНОВЛЕНИЕ|РАСПОРЯЖЕНИЕ)\s+от\s+(\d{1,2}\s+[а-яё]+\s+\d{4})\s*г?\.?\s+№\s*([\d\-рp]+)",
    re.I)


def pravo_eo_number(src: str) -> str:
    """Номер официального опубликования (16 цифр) из адреса документа на
    publication.pravo.gov.ru; не такой адрес — ""."""
    m = _PRAVO_EO.search(str(src or ""))
    return m.group(1) if m else ""


def _act_title(text: str, eo: str) -> str:
    """Наименование акта для списка учтённых актов: из текста документа
    («Распоряжение Правительства Российской Федерации от … № …»), иначе —
    нейтрально по номеру опубликования (не выдумываем)."""
    m = _ACT_IN_TEXT.search(str(text or "")[:20000])
    if m and m.group(1):
        return re.sub(r"\s+", " ", m.group(1)).strip()
    if m:
        kind = m.group(2).capitalize()
        return f"{kind} Правительства Российской Федерации от {m.group(3)} г. № {m.group(4)}"
    return f"акт официального опубликования № {eo} (publication.pravo.gov.ru)"


def _mark_accounted(data: dict, src: str, text: str) -> str:
    """Отметить акт по адресу publication.pravo.gov.ru учтённым (accounted_acts
    справочника: eo_number, act, url, checked) — ревизор норм больше не
    называет его новым (ЗП-10, T9-20). Возвращает номер опубликования ("" —
    адрес не publication.pravo.gov.ru). Уже в списке — дата сверки
    обновляется."""
    eo = pravo_eo_number(src)
    if not eo:
        return ""
    acts = data.setdefault("accounted_acts", [])
    today = date.today().isoformat()
    for a in acts:
        if isinstance(a, dict) and str(a.get("eo_number") or "") == eo:
            a["checked"] = today
            return eo
    acts.append({"eo_number": eo, "act": _act_title(text, eo),
                 "url": f"http://publication.pravo.gov.ru/document/{eo}", "checked": today})
    return eo


def _err_text(e) -> str:
    """Текст сбоя для пользователя без пути и имени файла справочника (место
    — словами: «файл справочника ставок»)."""
    return re.sub(r"'?[^'\s]*rates_nvos\.json[^'\s]*'?", "файл справочника ставок", str(e))


def _years_text(years) -> str:
    ys = sorted({int(y) for y in years})
    if not ys:
        return ""
    if len(ys) == 1:
        return f"{ys[0]} год"
    if ys == list(range(ys[0], ys[-1] + 1)):
        return f"{ys[0]}–{ys[-1]} годы"
    return ", ".join(str(y) for y in ys) + " годы"


def apply(url_or_path: str, year: int | None = None, timeout: float = 30,
          medium: str | None = None) -> dict:
    """Обновить ставки из документа по ссылке (или локальному файлу).

    Возвращает {'ok', 'updated', 'unmatched', 'backup', 'message'}. Изменяет
    только те позиции, чьи наименования сопоставились с вшитыми; новые
    вещества добавляет под ключом «имя:…» (без кода).

    Текст акта разбирается по разделам (волна ЗП-8): строка обновляет только
    таблицу своего раздела — заголовок «I. Ставки платы за выбросы…» → air,
    «II. … сбросы…» → water, «IV / V … крестьянских (фермерских) хозяйств» →
    air_kfh / water_kfh, «VI / VII … водоотведения … I / II категории» →
    water_vo1 / water_vo2, «III. … размещение отходов» — не трогаем. Раньше
    строки раздела IV (КФХ) переписывали общие ставки, а строки сбросов —
    ставки выбросов. Строки до первого заголовка — в таблицу medium, если он
    указан явно; без заголовка и без medium строки не применяются (раздел не
    определён — в unmatched).

    Волна ЗП-9: строка акта обновляет ровно одну позицию таблицы раздела (и её
    копии alias_of / as_code) — по номеру позиции (pos), если под этим номером
    то же вещество, иначе по точному наименованию, иначе по синониму в скобках,
    который есть только у одной позиции (общие слова «смесь изомеров» и
    синонимы нескольких позиций не в счёт; раньше любой общий синоним
    переносил ставки одной позиции в другую). Несколько кандидатов, номер и
    наименование про разные позиции, разные ставки одной позиции от
    нескольких строк — «неоднозначное сопоставление» в unmatched, без записи.
    Ставка, отличающаяся от прежней больше чем в 10 раз, не пишется (причина
    в unmatched). Годы граф — из шапки таблицы («2026 год …»), без неё — year
    (строка с одной ставкой — ставка этого года; при шапке и year пишется
    только графа year); без шапки и без year строка с одной ставкой не
    применяется. В сообщении — годы записи, число несопоставленных и
    неоднозначных строк."""
    src = str(url_or_path or "").strip()
    if not src:
        return {"ok": False, "message": "не указана ссылка на документ"}
    try:
        if re.match(r"^https?://", src, re.I):
            body, ctype = _fetch(src, timeout)
        else:
            p = Path(src)
            body, ctype = p.read_bytes(), ""
            src = p.name
        kind, text = _text_of(body, ctype, src)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"ok": False, "message": f"документ не прочитан: {str(e)[:200]}"}

    data = json.loads(RATES_PATH.read_text(encoding="utf-8"))
    by_year = data.setdefault("rates_by_year", {})
    updated = 0
    unmatched: list[str] = []
    n_matched = 0
    n_waste = 0                             # строк раздела III (отходы) пропущено
    if kind == "json":
        try:
            new = json.loads(text)
        except ValueError as e:
            return {"ok": False, "message": f"JSON не разобран: {e}"}
        y = str(new.get("year") or year or "")
        if not y:
            return {"ok": False, "message": "в JSON нет поля year"}
        table = by_year.setdefault(y, {"air": {}, "water": {}, "waste_by_class": {}})
        for section in SECTION_TABLES + ("waste_by_class",):
            for code, rec in (new.get(section) or {}).items():
                if not isinstance(rec, dict) or "rate" not in rec:
                    continue
                prev = (table.get(section) or {}).get(code)
                old = prev.get("rate") if isinstance(prev, dict) else None
                if _implausible(rec.get("rate"), old):
                    # та же проверка правдоподобия, что у текста акта (ЗП-10,
                    # T9-19): ошибка единиц (руб./кг вместо руб./т) не пишется
                    name = str(rec.get("name") or (prev or {}).get("name") or code)[:80]
                    unmatched.append(f"{name} ({_implausible_text(y, rec.get('rate'), old)})")
                    continue
                cur = table.setdefault(section, {}).setdefault(code, {})
                cur.update(rec)
                updated += 1
        applied_years = [y]
    else:
        # годы граф — из шапки таблицы акта («2026 год … 2030 год»), без неё —
        # выбранный год (строка с одной ставкой — ставка этого года); без
        # шапки и без года строка с одной ставкой не применяется (раньше она
        # молча становилась ставкой 2026 года, а year не использовался)
        hdr_years = _years_of(text)
        years = hdr_years or ([int(year)] if year else None)
        rows = parse_rows(text, years=years)
        if not rows:
            return {"ok": False, "updated": 0,
                    "message": "таблица «№ | наименование | ставка» в документе не "
                               "распознана — автоматическое обновление невозможно, "
                               f"внесите ставки вручную: {MANUAL_PLACE}"}
        n_years = len(years) if years else 5
        applied_years = []
        # разбор строк → план записи {(год, таблица, позиция): [(строка, ставка)]};
        # пишется только то, что сопоставилось однозначно и правдоподобно
        plan: dict = {}
        fails: dict = {}                    # № строки → причина отказа
        indexes: dict = {}
        accepted: list = []
        for i, row in enumerate(rows):
            target = row.get("section")
            if target == "":
                # раздел III (отходы) — не обновляем, но считаем: акт с такими
                # строками не учтён полностью (ЗП-10, второй заход)
                n_waste += 1
                continue
            if target is None:
                target = medium if medium in SECTION_TABLES else None
            rates = dict(row["rates"])
            why = ""
            if target is None:
                why = "раздел ставок (выбросы / сбросы) не определён — нет заголовка раздела"
            elif not rates:
                why = row.get("why") or (
                    f"в строке несколько ставок, а годы граф таблицы в тексте не найдены (указан "
                    f"один {_years_text([year])}) — внесите ставки вручную"
                    if years and not hdr_years else "ставки в строке не разобраны")
            elif len(rates) == 1 and n_years > 1:
                why = ("год ставки не указан — в тексте нет шапки таблицы с годами («2026 год …»); "
                       "укажите год" if not years else
                       f"в строке одна ставка, а в шапке таблицы {n_years} лет — год ставки не определён")
            elif year and hdr_years:
                # выбран год — пишется только его графа, прочие годы не меняются
                rates = {y: v for y, v in rates.items() if int(y) == int(year)}
                if not rates:
                    why = f"в шапке таблицы нет графы {_years_text([year])}"
            if why:
                fails[i] = why
                continue
            spots = []
            for y, rate in rates.items():
                table = by_year.get(str(y))
                if not table or not isinstance(table.get(target), dict):
                    continue
                ix = indexes.get((str(y), target))
                if ix is None:
                    ix = indexes[(str(y), target)] = _Index(table[target])
                g, why = ix.match(row.get("n"), row["name"])
                if why:
                    break
                if g is None:
                    continue
                old = ix.sect[g].get("rate")
                if _implausible(rate, old):
                    why = _implausible_text(y, rate, old)
                    break
                spots.append((str(y), target, g, rate))
            if why:
                fails[i] = why
                continue
            if not spots:
                fails[i] = ""               # позиция не найдена
                continue
            accepted.append(i)
            for y, t, g, rate in spots:
                plan.setdefault((y, t, g), []).append((i, rate))
        # одна позиция получает разные ставки от нескольких строк — ни одной
        for (y, t, g), got in plan.items():
            if len({r for _i, r in got}) > 1:
                title = indexes[(y, t)].title(g)
                for i, _r in got:
                    fails.setdefault(i, f"{AMBIGUOUS_MATCH}: несколько строк с разными ставками "
                                        f"для позиции «{title}»")
        for (y, t, g), got in plan.items():
            if any(i in fails for i, _r in got):
                continue
            ix = indexes[(y, t)]
            rate = got[0][1]
            for key in ix.members.get(g) or [g]:
                rec = ix.sect[key]
                if rec.get("rate") != rate:
                    rec["rate"] = rate
                    updated += 1
            if y not in applied_years:
                applied_years.append(y)
        for i in sorted(fails):
            name = rows[i]["name"][:80]
            unmatched.append(f"{name} ({fails[i]})" if fails[i] else name)
        applied_years.sort()
        n_matched = sum(1 for i in accepted if i not in fails)
    n_ambiguous = sum(1 for u in unmatched if AMBIGUOUS_MATCH in u or AMBIGUOUS in u)
    counts = ((f"; не сопоставлено строк: {len(unmatched) - n_ambiguous}"
               if len(unmatched) > n_ambiguous else "")
              + (f"; неоднозначных: {n_ambiguous}" if n_ambiguous else "")
              # строки раздела III не применяются — называем, а не молчим
              + (f"; раздел III (ставки за размещение отходов, строк: {n_waste}) "
                 f"автоматически не применяется — внесите вручную: {MANUAL_PLACE}"
                 if n_waste else ""))
    if not updated:
        no_section = any("раздел ставок" in u for u in unmatched)
        implausible = any(f"больше чем в {PLAUSIBLE_RATIO} раз" in u for u in unmatched)
        ambiguous = any(AMBIGUOUS in u for u in unmatched)
        no_year = any("год ставки" in u for u in unmatched)
        return {"ok": False, "updated": 0, "unmatched": unmatched[:30],
                "ambiguous": n_ambiguous,
                "message": ("ни одна ставка не изменилась: ставки сопоставленных строк "
                            f"({n_matched}) совпадают со справочником" if n_matched else
                            "ставки не применены: в тексте нет заголовка раздела («I. Ставки "
                            "платы за выбросы…», «II. … сбросы…») — укажите, выбросы это или "
                            "сбросы" if no_section else
                            "ставки не применены: " + AMBIGUOUS if ambiguous else
                            f"ставки не применены: ставка отличается от прежней больше чем в "
                            f"{PLAUSIBLE_RATIO} раз (проверьте единицы — руб. за тонну)"
                            if implausible else
                            "ставки не применены: год ставок не определён — в тексте нет шапки "
                            "таблицы с годами, укажите год" if no_year else
                            "ни одна ставка не изменилась (документ совпадает с "
                            "вшитыми ставками или позиции не сопоставились)") + counts}
    src26 = data.setdefault("_source_2026", {})
    src26["last_apply"] = {"url": src, "date": date.today().isoformat(),
                           "updated": updated, "years": applied_years}
    # акт по адресу publication.pravo.gov.ru — в список учтённых, если учтён
    # полностью (все строки сопоставлены); иначе — не отмечаем и говорим
    # почему (ЗП-10, T9-20: раньше список не пополнял никто, и ревизор норм
    # каждый прогон называл применённый акт неучтённым)
    eo_note = ""
    if pravo_eo_number(src):
        if unmatched:
            eo_note = ("; акт не отмечен учтённым — часть строк не применена (см. список "
                       "несопоставленных), после ручного учёта ставок проверьте их по акту")
        elif n_waste:
            # строки раздела III не применены — акт учтён не полностью: ревизор
            # норм должен и дальше напоминать о нём
            eo_note = ("; акт не отмечен учтённым — ставки раздела III (размещение "
                       "отходов) внесите вручную и проверьте по акту")
        else:
            eo = _mark_accounted(data, src, text)
            eo_note = f"; акт № {eo} отмечен учтённым"
    # текст справочника собирается и проверяется обратным разбором ДО записи:
    # обновляемые годы на месте; запись — атомарная (временный файл рядом с
    # уникальным именем + замена). Сбой на любом шаге — прежний справочник цел
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    try:
        back = json.loads(text)
        lost = [y for y in applied_years if str(y) not in (back.get("rates_by_year") or {})]
        if lost:
            raise ValueError(f"после сборки в справочнике нет лет {', '.join(lost)}")
    except ValueError as e:
        return {"ok": False, "updated": 0, "unmatched": unmatched[:30],
                "message": f"справочник не записан — собранный текст не прошёл проверку "
                           f"({_err_text(e)}); "
                           f"прежние ставки целы"}
    try:
        backup = _backup()
    except OSError as e:
        return {"ok": False, "updated": 0, "unmatched": unmatched[:30],
                "message": f"справочник не записан — не удалось сделать резервную копию "
                           f"({_err_text(e)}); "
                           f"прежние ставки целы"}
    try:
        write_text_atomic(RATES_PATH, text)
    except OSError as e:
        try:
            backup.unlink()                # ничего не изменилось — копия не нужна
        except OSError:
            pass
        return {"ok": False, "updated": 0, "unmatched": unmatched[:30],
                "message": f"справочник не записан ({_err_text(e)}) — прежние ставки целы, "
                           f"повторите позже"}
    when = _years_text(applied_years) if all(str(y).isdigit() for y in applied_years) else ""
    return {"ok": True, "updated": updated, "unmatched": unmatched[:30],
            "backup": str(backup), "years": applied_years, "ambiguous": n_ambiguous,
            "message": f"обновлено ставок: {updated}" + (f" ({when})" if when else "")
                       + "; прежний справочник сохранён в резервной копии" + eo_note + counts}


def mark_checked(res: dict) -> None:
    """Записать дату проверки и найденную в интернете редакцию — в папку
    настроек (config_dir()/rates_check.json), атомарно. Справочник ставок
    программы не открывается на запись (P9-22). Сбой записи запуск не ломает."""
    try:
        data = last_check()
        data["checked"] = str(res.get("checked") or date.today().isoformat())
        if res.get("checked_at"):
            data["checked_at"] = str(res["checked_at"])
        if res.get("latest_date"):
            data["latest_seen_online"] = {"act": res.get("latest_act", ""),
                                          "date": res["latest_date"], "url": res.get("url", "")}
        p = check_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(p, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    except (OSError, ValueError):
        pass
