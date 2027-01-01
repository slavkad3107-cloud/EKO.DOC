"""Сверка явных реквизитов с текстовым слоем документа заказчика."""
from __future__ import annotations

from datetime import date
import re
import unicodedata
from decimal import Decimal, InvalidOperation


_KIND = re.compile(
    r"\b(технические\s+условия|ту|tu|гост(?:\s+р)?|сто|тр|тс|тп|паспорт|регламент|акт|"
    r"проект|спецификация|письмо|справка|сертификат|инструкция|ведомость|декларация|"
    r"накладная|технологическая карта|чертеж|рецептура|документация|заключение)\b")
_REF = re.compile(
    r"\s*(?:[:№]|no\.?|n°)?\s*([a-zа-я0-9]+(?:[./-][a-zа-я0-9]+)*)(?![\w/-]|\.\w)")
_DATE = re.compile(r"(?<![\d./-])(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?!\d)")
_TABLE = re.compile(r"\b(?:табл(?:ица|ицы)?\.?|table)\s*№?\s*(\d+(?:\.\d+)*)(?![\w/-]|\.\d)")


def _normalize(text):
    text = unicodedata.normalize("NFC", text).casefold().replace("ё", "е")
    return " ".join(re.sub("[\u00ad‑‐–—−]", "-", text).split())


def _refs(text):
    found = []
    for kind in _KIND.finditer(text):
        ref = _REF.match(text, kind.end())
        if not ref or not re.search("[0-9]", ref[1]):
            continue
        name = "ту" if kind[1] in {"tu", "технические условия"} else kind[1]
        found.append(((name, ref[1]), kind.start(), ref.end()))
    return found


def _result(status, message, page=0, fragment=""):
    return dict(status=status, message=message, page=page, fragment=fragment)


def _date_after(tail):
    match = re.match(r"[\s,]*(?:от\s+)?", tail)
    return _DATE.match(tail, match.end())


def _next_number(tail):
    return not _date_after(tail) and re.match(r"(?:\s*[,;/№-]|\s+(?:и\b|and\b)?)[\s№]*\d", tail)


def _share_conflict(text, name, percent):
    """Только явный процент сразу за полным названием на той же строке."""
    if not name or percent is None:
        return False
    pattern = (r"(?<!\w)" + re.escape(_normalize(name)) +
               r"\s*[,;:–—-]?\s*(\d{1,3}(?:[.,]\d+)?)\s*%")
    try:
        return any(Decimal(value.replace(",", ".")) != Decimal(str(percent))
                   for line in text.splitlines() for value in re.findall(pattern, _normalize(line)))
    except InvalidOperation:
        return True


_REVISION = re.compile(r"\b(?:ред(?:акция|акции)?\.?|версия|версии|изм(?:енение)?\.?)\s*[:№]?\s*"
                       r"(\d+(?:[.-]\d+)*[а-яa-z]?)(?![\w/-]|\.\d)")
_REVOKED = re.compile(r"\b(?:отмен[её]н\w*|аннулирован\w*|утратил\w*\s+силу|"
                      r"не\s+(?:действу\w*|применя\w*)|недействител\w*|взамен|замен[её]н\w*)\b")
_PARTY = re.compile(r"\b(заказчик[ау]?|исполнител[ьяю]|лаборатори[ия]|поставщик[ау]?|"
                    r"подрядчик[ау]?|изготовител[ьяю]|разработчик[ау]?|продав(?:ец|ца)|"
                    r"заявител[ьяю]|покупател[ьяю]|производител[ьяю])\b")
_ID = re.compile(r"\b(инн|огрнип|огрн)(?:\s*/\s*кпп)?\b\s*"
                 r"(?:(заказчика|исполнителя|лаборатории|поставщика|изготовителя|подрядчика)\b)?"
                 r"\s*[:№-]?\s*([0-9]{10,15})(?!\d)")
_SITE = re.compile(r"\b(?:(?:код|номер)\s+)?(?:объекта?\s+(?:нвос|онв)|онв|код\s+нвос)"
                   r"\s*[:№-]?\s*([0-9]{2}\s*-\s*\d{4}\s*-\s*\d{6}\s*-\s*[а-яa-z0-9])\b")
_OTHER_SITE = re.compile(r"(?:\s*[,;/]|\s+и)\s*\d{2}-\d{4}-\d{6}-[а-яa-z0-9]\b")


def _owner_conflict(ctx, text):
    """Сверяем явные указания на заказчика. ИНН лаборатории сам по себе ничего не доказывает."""
    org = ctx.organization


    customer = re.compile(r'\bзаказчик\s*[:—-]?\s*(?:ооо|пао|ао|зао|оао)\s*[«"„“]([^»"“”]{1,140})[»"“”]')
    for m in customer.finditer(text):
        name = " ".join(re.findall(r"\w+", m[1]))
        known = " ".join(re.findall(r"\w+", _normalize(str(org.name or ""))))
        known = re.sub(r"^(?:ооо|пао|ао|зао|оао|общество с ограниченной ответственностью) ", "", known)
        if not name or name != known:
            return "Проверьте наименование заказчика в документе и карточке организации."
    role, pos = "", 0
    for hit in _ID.finditer(text):
        for party in _PARTY.finditer(text, pos, hit.start()):
            role = party[1]
        pos = hit.end()
        role = hit[2] or role
        label = hit[1].upper()
        expected = org.inn if label == "ИНН" else org.ogrn
        if not role and str(expected or "").strip() != hit[3]:
            return f"Уточните, кому принадлежит {label} в документе. Роль стороны не указана."
        if not role.startswith("заказчик"):
            continue
        if not str(expected or "").strip():
            return f"В карточке нет {label} для сверки с документом заказчика."
        if str(expected).strip() != hit[3]:
            return f"{label} заказчика в документе отличается от карточки. Проверьте организацию."
    codes = {_normalize(str(o.code)).replace(" ", "") for o in ctx.objects if o.code}
    for hit in _SITE.finditer(text):
        if _OTHER_SITE.match(text, hit.end()):
            return "В документе несколько кодов объектов НВОС. Уточните площадку."
        if hit[1].replace(" ", "") not in codes:
            return "Код объекта НВОС не подтверждён на этой площадке. Проверьте объект в карточке."
    return ""


def compare(detail, selected, page, header="", *, name="", percent=None, ctx=None):
    """Лист с таблицей без номера можно связать только с явной шапкой и номером таблицы."""
    printed = selected
    detail, selected, header = map(_normalize, (detail, selected, header))
    wanted = _refs(detail)
    if len(wanted) != 1:
        return _result("unclear", "Укажите вид и один номер документа, как на листе.")
    key, _, end = wanted[0]
    if _DATE.fullmatch(key[1]) or _next_number(detail[end:]):
        return _result("unclear", "Сверьте номер отдельно от даты и других номеров.")
    if not selected:
        return _result("unreadable", "Не удалось подтвердить видимый текст листа. Для скана нужен читаемый оригинал с реквизитами.")
    tables = set(_TABLE.findall(detail))
    if tables and (len(tables) != 1 or tables != set(_TABLE.findall(selected))):
        return _result("conflict", "Проверьте номер таблицы на выбранном листе.")
    text, source = selected, page

    if not _refs(selected) and page == 2 and tables and not _KIND.search(selected):
        text, source = header, 1
    found = _refs(text)
    if not found:
        return _result("unreadable", "На листе не найден вид документа с номером. Сверьте лист и реквизиты.")
    _, start, stop = found[0]
    fragment = text[max(0, start - 12):stop + 55]
    if (len({r[0] for r in found}) > 1 or any(_next_number(text[r[2]:]) for r in found)
            or re.search(r"\b(?:взамен|отменен\w*|не (?:применя\w+|действ\w+))\s*$", text[:start])):
        return _result("ambiguous", "На листе есть разные номера. Укажите лист с однозначным основанием.",
                       source, fragment)
    if key != found[0][0]:
        return _result("conflict", "Вид или номер документа расходится с текстом PDF.", source, fragment)


    parts = [(page, selected)]
    if page > 1 and header and (source == 1 or key in {r[0] for r in _refs(header)}):
        parts.append((1, header))
    revisions = set()
    for leaf, body in parts:
        if _REVOKED.search(body):
            return _result("ambiguous", "Есть отметка об отмене или замене. Проверьте редакцию документа.",
                           leaf, fragment)
        revisions.update(_REVISION.findall(body))
        if ctx is not None:
            problem = _owner_conflict(ctx, body)
            if problem:
                return _result("conflict", problem, leaf, fragment)
    requested_revisions = set(_REVISION.findall(detail))
    if (len(revisions) > 1 or (requested_revisions and revisions != requested_revisions)
            or _REVOKED.search(detail)):
        return _result("conflict", "Сверьте редакцию документа с оригиналом.", source, fragment)
    if re.search(r"(?<![\d./-])\d{1,2}[./-]\d{1,2}[./-]\d{1,3}(?!\d)", detail[end:]):
        return _result("unclear", "Укажите год документа четырьмя цифрами.", source, fragment)
    dates = _DATE.findall(detail[end:])
    if dates or re.search(r"\bот\b", detail[end:]):
        try:
            day, month, year = dates[0]
            requested = date(int(year), int(month), int(day))
            attached = [_date_after(text[r[2]:]) for r in found]
            actual = {date(int(m[3]), int(m[2]), int(m[1])) for m in attached if m}
        except (IndexError, ValueError):
            return _result("unclear", "Проверьте дату документа. Укажите день, месяц и год четырьмя цифрами.",
                           source, fragment)
        if len(dates) != 1 or actual != {requested} or not _date_after(detail[end:]):
            return _result("conflict", "Введённая дата не подтверждается рядом с номером в PDF.", source, fragment)
    if _share_conflict(printed, name, percent):
        return _result("conflict", "Доля компонента расходится с процентом на выбранном листе.", page)
    return _result("matched", f"Реквизиты найдены на листе {source}. Сверьте саму строку и долю.",
                   source, fragment)


def _visible_text(page):


    import pymupdf
    traces = page.get_texttrace()
    shapes = [(idx, pymupdf.Rect(box)) for idx, (kind, box) in enumerate(page.get_bboxlog())
              if kind in {"fill-path", "fill-image", "fill-shade"}]
    if len(shapes) * len(traces) > 2_000_000:
        return ""
    for span in traces:
        color = span.get("color")
        if (span.get("type") == 3 or span.get("opacity", 1) < .1 or
                isinstance(color, tuple) and len(color) in (1, 3) and min(color) >= .95):
            return ""
        box = pymupdf.Rect(span["bbox"])
        for idx, cover in shapes:
            if idx > span["seqno"] and box.intersects(cover):

                if any(pymupdf.Rect(c[3]).get_area() > 0 and
                       (pymupdf.Rect(c[3]) & cover).get_area() >= .5 * pymupdf.Rect(c[3]).get_area()
                       for c in span["chars"] if c[0] != 32):
                    return ""
    return page.get_text("text", sort=True)


def verify(evidence, proof, detail, name, percent, *, ctx=None):
    """Проверяем оригинал заново, результаты из карточки и браузера не используем."""
    path = evidence.original_pdf(proof["doc"], proof["page"])
    if path:
        try:
            import pymupdf
            with pymupdf.open(path) as pdf:
                page = proof["page"]
                text = _visible_text(pdf[page-1])
                header = _visible_text(pdf[0]) if page > 1 else ""
                return compare(detail, text, page, header, name=name, percent=percent, ctx=ctx)
        except (OSError, ValueError, RuntimeError, IndexError, ImportError):
            pass
    return _result("unreadable", "Не удалось прочитать лист оригинала. Проверьте вложение.")
