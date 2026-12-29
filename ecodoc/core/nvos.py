"""ЭКО.DOC."""
from __future__ import annotations

import re


CATEGORY_LETTERS = "ПТОЛБ"
_LAT_TO_CYR = str.maketrans({"P": "П", "T": "Т", "O": "О", "L": "Л", "B": "Б",
                             "p": "П", "t": "Т", "o": "О", "l": "Л", "b": "Б"})


CODE_RE = re.compile(r"^\d{2}-\d{4}-\d{5,7}-[" + CATEGORY_LETTERS + r"]$")
STRICT_RE = re.compile(r"^\d{2}-\d{4}-\d{6}-[" + CATEGORY_LETTERS + r"]$")

SEARCH_RE = re.compile(r"\b(\d{2}-\d{4}-\d{5,7}-[A-Za-zА-Яа-я])\b")





OBJECT_TYPE_NAME = {"П": "площадной", "Л": "линейный", "Т": "точечный"}
CATEGORY_NAME: dict = {}


def normalize(code) -> str:
    """Привести к каноническому виду: убрать пробелы, латиницу → кириллица."""
    s = re.sub(r"\s+", "", str(code or "")).upper()
    return s.translate(_LAT_TO_CYR)


def is_valid(code, strict: bool = False) -> bool:
    """Валиден ли код объекта НВОС. strict — ровно 6 цифр в третьей группе."""
    s = normalize(code)
    return bool((STRICT_RE if strict else CODE_RE).match(s))


def region(code) -> str:
    """Код региона (первые две цифры) — по нему определяется, куда сдавать."""
    s = normalize(code)
    return s[:2] if is_valid(s) else ""


def category(code) -> str:
    """Категория по коду НЕ определяется (буква — тип объекта); всегда «»."""
    return ""


def object_type(code) -> str:
    """Тип объекта по последней букве кода: площадной / линейный / точечный."""
    s = normalize(code)
    return OBJECT_TYPE_NAME.get(s[-1], "") if is_valid(s) else ""


def find_all(text: str) -> list[str]:
    """Все коды НВОС в тексте документа, в каноническом виде, без повторов."""
    out = []
    for raw in SEARCH_RE.findall(text or ""):
        code = normalize(raw)
        if is_valid(code) and code not in out:
            out.append(code)
    return out


def problem(code) -> str:
    """Человекочитаемое объяснение, почему код не годится («» — код в порядке)."""
    s = normalize(code)
    if not s:
        return "код объекта НВОС не заполнен"
    if CODE_RE.match(s):
        return ""
    if re.match(r"^\d{2}:\d{2}:\d{6,7}:\d+$", s):
        return "это кадастровый номер участка, а не код объекта НВОС"
    return ("код не в формате объекта НВОС: нужно 40-0278-013459-П "
            "(2 цифры − 4 цифры − 6 цифр − буква П/Т/О/Л/Б)")










OKTMO_PREFIX_TO_SUBJECT = {
    "40": "78",
    "41": "47",
    "45": "77",
    "46": "50",
    "67": "67",
}













DOC_FORMS = {"declaration-nvos": ("декларация", "декларацию"),
             "pek": ("отчёт ПЭК", "отчёт ПЭК")}

_NO_CODE_TMPL = ("объект не поставлен на учёт НВОС (нет кода объекта) — {acc} подаёт лицо, "
                 "поставившее объект на учёт; сначала заявка о постановке на учёт")
_NO_OBJECTS_TMPL = ("не указан ни один объект НВОС (нет кода объекта) — {nom} подаётся только "
                    "по объекту, поставленному на учёт НВОС: укажите объект и его код (вкладка "
                    "ОБЪЕКТ); объект не поставлен на учёт НВОС — сначала заявка о постановке на учёт")



NO_CODE_REASON = _NO_CODE_TMPL.format(acc="декларацию")

NO_OBJECTS_REASON = _NO_OBJECTS_TMPL.format(nom="декларация")


def _doc_forms(doc: str) -> tuple[str, str]:
    forms = DOC_FORMS.get(str(doc or ""))
    if forms:
        return forms
    s = str(doc or "").strip() or "документ"
    return s, s


def registered_objects(ctx) -> list:
    """Объекты базы на учёте НВОС — код проходит is_valid (та же проверка, что
    render/xmlutil._is_nvos_code и core/applicability._registered_objects);
    порядок — как в ctx.objects. По ним — <ОбъектыНВОС>, «Код объекта»
    листов и стр.2 декларации, отчёт ПЭК; объект без кода — только после
    постановки на учёт."""
    return [o for o in (getattr(ctx, "objects", None) or [])
            if is_valid(getattr(o, "code", "") or "")]


def no_object_code(ctx) -> bool:
    """Ни один объект базы не на учёте НВОС (registered_objects пуст), в том
    числе объектов нет вовсе: форму по объекту подать нельзя — только
    черновик (Х-287)."""
    return not registered_objects(ctx)


def no_code_reason(ctx, doc: str = "declaration-nvos") -> str:
    """Причина черновика «объект не поставлен на учёт НВОС» (пусто — хоть один
    объект на учёте). Объектов нет — причина «не указан ни один объект НВОС».
    Код есть, но не проходит проверку формата, — назван в причине («123» — не
    код НВОС), чтобы не путать с пустым полем. doc — код формы (DOC_FORMS:
    «declaration-nvos» по умолчанию — прежний текст NO_CODE_REASON, «pek») или
    наименование документа как есть."""
    if not no_object_code(ctx):
        return ""
    nom, acc = _doc_forms(doc)
    objs = list(getattr(ctx, "objects", None) or [])
    if not objs:
        return _NO_OBJECTS_TMPL.format(nom=nom)
    reason = _NO_CODE_TMPL.format(acc=acc)
    bad = [str(o.code).strip() for o in objs if str(getattr(o, "code", "") or "").strip()]
    if not bad:
        return reason
    shown = ", ".join(f"«{c}»" for c in dict.fromkeys(bad))
    return reason.replace(
        "(нет кода объекта)",
        f"(нет кода объекта: {shown} — не код НВОС, формат 40-0278-013459-П)", 1)


def subject_code(region_or_nvos) -> str:
    """ЭКО.DOC."""
    s = str(region_or_nvos or "").strip()
    if not s:
        return ""
    if "-" in s:
        s = region(s) or s.split("-")[0]
    s = s.zfill(2)[:2] if s.isdigit() else s[:2]
    return OKTMO_PREFIX_TO_SUBJECT.get(s, s)
