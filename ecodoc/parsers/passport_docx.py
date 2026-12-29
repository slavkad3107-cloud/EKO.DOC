"""Импорт табличной формы паспорта. Приложение с основанием не является первичным КХА."""
from decimal import Decimal
import re

from ecodoc.core import fkko, waste_exclude


def _key(text):
    return " ".join(text.lower().replace("ё", "е").split())


def _pairs(record):
    return sorted((_key(str(r.get("name") or "")), str(r.get("percent")).replace(",", "."))
                  for r in record.get("components") or [] if isinstance(r, dict))


def read_into(ctx, doc):
    """None для иных документов. Для распознанной формы обязательно вернуть итог проверки."""
    if not str(doc.path).lower().endswith(".docx"):
        return None
    text = getattr(doc, "text", "") or "\n".join(doc.pages)
    if not (re.search(r"(?im)^\s*ПАСПОРТ\s+ОТХОДОВ\b", text)
            and "Сведения об отходах\t" in text and "Код вида отходов по ФККО\t" in text):
        return None
    src = doc.path.name
    rows = [[s.strip() for s in line.split("\t")] for line in text.splitlines() if "\t" in line]

    def value(prefix):
        values = [r[1] for r in rows if r[0].startswith(prefix)]
        return values[0] if len(values) == 1 else ""

    def reject(why):
        return f"⚠ {src} — паспорт отхода. {why} Сведения не заменены."

    inn = value("Идентификационный номер налогоплательщика")
    if not re.fullmatch(r"\d{10}(?:\d{2})?", inn) or inn != str(ctx.organization.inn or "").strip():
        return reject("Сверьте ИНН владельца паспорта с карточкой организации.")
    name = value("Наименование вида отходов по федеральному")
    raw_code = value("Код вида отходов по ФККО")
    if not re.fullmatch(r"[\d ]+", raw_code):
        return reject("Уточните код ФККО.")
    check = fkko.check(raw_code, name)
    code = check.code
    if (not check.ok or not check.verified or not name or not check.name
            or _key(name) != _key(check.name) or code[-1] not in "1234"):
        return reject("Проверьте код и наименование по каталогу ФККО.")
    if waste_exclude.is_excluded(ctx, code):
        return reject("Этот отход исключён специалистом.")
    hazard = value("Класс опасности по степени")
    if hazard != ("", "I", "II", "III", "IV")[int(code[-1])]:
        return reject("Класс опасности расходится с ФККО.")
    body = [r for r in rows if r[0].startswith("Химический и (или) компонентный состав")]
    if len(body) < 2 or body[0][1:] != ["Наименование компонента", "Содержание, %"]:
        return reject("Проверьте заголовок таблицы состава и единицы.")
    comps, seen, total = [], set(), Decimal(0)
    for row in body[1:]:
        if (len(row) != 3 or not row[1] or _key(row[1]) in seen
                or not re.fullmatch(r"\d{1,3}(?:[.,]\d{1,8})?", row[2])):
            return reject("Неоднозначная строка состава.")
        seen.add(_key(row[1]))
        v = Decimal(row[2].replace(",", "."))
        if not 0 < v <= 100:
            return reject("Проверьте долю компонента.")
        total += v
        comps.append({"name": row[1], "percent": str(v)})
    if total != 100:
        return reject(f"Сумма долей {total} %. Проверьте строки состава.")

    appendix = next((i for i, r in enumerate(rows) if len(r) == 3 and
                     r[1] == "Наименование компонента (по протоколу)"), None)
    if appendix is not None:
        extra = []
        for r in rows[appendix + 1:]:
            if len(r) != 3 or not r[0].isdigit():
                break
            extra.append({"name": r[1], "percent": r[2]})
        if _pairs({"components": extra}) != _pairs({"components": comps}):
            return reject("Состав в приложении отличается от таблицы паспорта.")
    item = dict(fkko=code, name=name, hazard_class=int(code[-1]), components=comps,
                _kind="passport", _src=src, _method="passport_docx", owner_inn=inn)
    store = ctx.extra.setdefault("waste_passports", [])
    old = next((p for p in store if isinstance(p, dict) and fkko.norm(p.get("fkko")) == code), None)
    if old is not None:
        if _pairs(old) == _pairs(item):
            return f"Паспорт {src} · {code} — состав уже есть в базе."
        return reject(f"Для {code} уже есть другой состав. Сверьте с ранее сохранённым паспортом.")
    store.append(item)
    return (f"Паспорт {src} · {code} — в справочник добавлен состав в процентах "
            f"({len(comps)} строк). Сверьте площадку в разделе «Разработка → Отходы».")
