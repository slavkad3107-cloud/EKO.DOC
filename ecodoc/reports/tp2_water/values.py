"""Числа, которые фактически попадут в 2-ТП (водхоз), и их происхождение."""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re


BASE = "Приказ Росстата от 02.10.2024 № 445"


def edition(year):
    if str(year).isdigit() and len(str(year)) == 4:
        if int(year) >= 2026:
            return BASE + " (в ред. приказа от 06.08.2026 № 473)"
        if int(year) >= 2024:
            return BASE
    return "Проверьте редакцию формы для выбранного года"


def number(value):
    if value is None or isinstance(value, bool):
        return None
    s = str(value).strip().replace(",", ".")
    if not re.fullmatch(r"[+]?(?:[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+|[0-9]+)(?:\.[0-9]*)?(?:[eE][+-]?[0-9]{1,3})?", s):
        return None
    try:
        n = Decimal(re.sub(r"\s+", "", s))
    except InvalidOperation:
        return None
    if n.is_finite() and (not n or -100 <= n.adjusted() < 15):
        return n
    return None


def rounded(n, places=2):
    if n is not None:
        return n.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def fmt(n):
    if n is None:
        return "—"
    text = format(n, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")




KG_CODES = frozenset({
    1, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19,
    20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 33, 34, 35, 36, 37, 39,
    41, 42, 43, 44, 46, 47, 48, 49, 50, 51, 54, 55, 56, 57, 58, 59, 60,
    61, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78,
    79, 81, 82, 84, 85, 86, 87, 88, 89, 91, 92, 93, 94, 95, 97, 98, 99,
    106, 107, 108, 109, 110, 111, 112, 115, 117, 119, 120, 121, 122, 123, 124, 125, 126,
    127, 128, 129, 130, 131, 133, 134, 135, 136, 138, 139, 140, 141, 142, 143, 144, 145,
    146, 147, 148, 149, 150, 151, 152, 153, 154, 155, 156, 157, 158, 159, 160, 161, 162,
    163, 164, 165, 166, 167, 168, 169, 170, 171, 172, 173, 174, 175, 176, 200, 201, 204,
    206, 209, 211, 213, 216, 217, 218, 219, 220, 221, 223, 227, 230, 231, 232, 234, 236,
    237, 238, 239, 240, 243, 246, 247, 249, 250, 251, 252, 253, 254, 256, 262, 263, 264,
    265, 266, 267, 268, 269, 270, 271, 272, 273, 274, 276, 277, 278, 279, 280, 281, 282,
    283, 284, 285, 286, 288, 289, 290, 291,
})


def unit(code):
    from .report import ZV_IN_TONNES
    code = str(code or "").strip()
    if not re.fullmatch(r"[0-9]{1,4}", code) or not int(code):
        return ""
    if str(int(code)) in ZV_IN_TONNES:
        return "т"
    return "кг" if int(code) in KG_CODES else ""


def _unit_name_conflict(name, code):
    """Название не даёт менять код. Проверяем риск подмены кг тоннами и наоборот."""
    from .report import ZV_IN_TONNES

    def key(s):
        return re.sub("[^а-яa-z0-9]", "", str(s or "").lower().replace("ё", "е"))

    if not key(name):
        return False
    tonne_names = {key(v): k for k, v in ZV_IN_TONNES.items()}
    tonne_names.update(бпкполн="132", бпкполное="132", бпкполная="132", нефтепродукты="80",
                       сульфаты="40", хлориды="52", фосфаты="90", сухойостаток="83",
                       минерализация="83", общийазот="2", ионаммония="3")
    claimed = tonne_names.get(key(name))
    return (claimed is not None or code in ZV_IN_TONNES) and claimed != code


def mass(item):
    """В старых данных без unit масса уже указана в единице соответствующей графы."""
    n = number(item.get("mass"))
    want = unit(item.get("code"))
    aliases = {"тонна": "т", "т/год": "т", "кг/год": "кг", "т.": "т", "кг.": "кг"}
    units = {str(item.get(key) or "").strip().casefold() for key in ("unit", "mass_unit")}
    units = {aliases.get(u, u) for u in units if u}
    if len(units) > 1:
        return None, "Единицы массы противоречат друг другу", ""
    actual = next(iter(units), want)
    if not want:
        return None, "Проверьте код вещества по приложению 5", ""
    if _unit_name_conflict(item.get("name"), str(int(str(item["code"]).strip()))):
        return None, "Сверьте название, код и единицу по приложению 5. Есть риск перепутать т и кг", ""
    if n is None or actual not in ("кг", "т"):
        return None, "Укажите массу в т или кг. Концентрацию нельзя подставлять вместо массы", ""
    factor = Decimal(1) if want == actual else Decimal("0.001" if want == "т" else "1000")
    formula = f"{fmt(n)} {actual}"
    if factor != 1:
        formula += " × " + fmt(factor)
    if n * factor >= Decimal("1e15"):
        return None, "Слишком большая масса, проверьте единицу", formula
    value = rounded(n * factor, 3)
    warning = "Положительная масса округлена до нуля, сверьте исходник" if n and not value else ""
    return value, warning, formula + " → " + fmt(value) + " " + want


_ANNUAL = ("intake", "discharge", "used_own", "recycled_volume", "reused")


def _valid_snapshot(data):
    return (isinstance(data, dict) and set(data).issubset(_ANNUAL)
            and all(isinstance(data.get(key, []), list)
                    and all(isinstance(row, dict) for row in data.get(key, []))
                    for key in ("intake", "discharge")))


def restore_water(ctx, year, index):
    """Только годовые показатели из сохранённой копии этой площадки."""
    records = ctx.extra.get("water_history")
    if (not year or str(ctx.period.year) != str(year)
            or not isinstance(records, list) or type(index) is not int
            or not 0 <= index < len(records)):
        raise ValueError("Перечитайте данные и выберите сохранённую запись нужного года.")
    record = records[index]
    if (not isinstance(record, dict) or record.get("year") != ctx.period.year
            or not _valid_snapshot(record.get("previous"))):
        raise ValueError("Запись не относится к выбранному году или повреждена.")
    _replace_annual(ctx, record["previous"])


def _replace_annual(ctx, facts):
    water = dict(ctx.extra.get("water") or {})
    for k in _ANNUAL:
        water.pop(k, None)
    if number(water.get("recycled")) is not None:
        water.pop("recycled")
    water.update(deepcopy(facts))
    if water:
        ctx.extra["water"] = water
    else:
        ctx.extra.pop("water", None)


def _annual(water):
    """Только годовые показатели 2-ТП. Сведения ООС остаются у площадки."""
    facts = {k: water[k] for k in _ANNUAL if water.get(k) not in (None, "", [])}

    if number(water.get("recycled")) is not None:
        facts.setdefault("recycled_volume", water["recycled"])
    return facts


def _comparable(value):
    """Окно передаёт числа текстом и добавляет пустые поля таблиц."""
    if isinstance(value, dict):
        return {k: _comparable(v) for k, v in value.items() if v not in (None, "")}
    if isinstance(value, list):
        return [_comparable(item) for item in value]
    n = number(value)
    return n if n is not None else value


def switch_year(prev, ctx):
    """Переключить годовые строки без копирования чисел в другой период.

    Активный год хранится по-прежнему в extra.water, остальные — отдельно.
    Архив принимает только сервер. При конфликте ничего не записываем.
    """
    if prev is None:
        return ""
    old, new = prev.period.year, ctx.period.year
    key = "water_other_years"
    archive = deepcopy(prev.extra.get(key, {}))
    history = prev.extra.get("water_history", [])
    if not isinstance(history, list):
        return "Повреждена история водоучёта. Проверьте копию площадки."
    for field in (key, "water_history"):
        ctx.extra.pop(field, None)
        if field in prev.extra:
            ctx.extra[field] = prev.extra[field]
    before, after = prev.extra.get("water") or {}, ctx.extra.get("water") or {}
    if not isinstance(before, dict) or not isinstance(after, dict):
        return "Проверьте данные на вкладке «Сбросы» перед сохранением."
    source, pending = _annual(before), _annual(after)
    if old == new:
        if old and (source or history) and _comparable(source) != _comparable(pending):
            from datetime import datetime

            when = datetime.now().astimezone().isoformat(timespec="seconds")
            ctx.extra["water_history"] = [dict(year=old, when=when, previous=source)] + history[:19]
        return ""
    if (not isinstance(archive, dict) or str(old) in archive
            or (str(new) in archive and not _valid_snapshot(archive[str(new)]))):
        return "В архиве водоучёта есть спорная запись. Сверьте данные с копией площадки."
    if not old and str(new) not in archive:
        if source and _comparable(source) != _comparable(pending):
            return "Водоучёт без года. Сначала укажите год исходных данных без изменения объёмов."
        return ""
    if not new and (archive or source):
        return "Укажите отчётный год, чтобы сохранить данные водоучёта."
    if not source and str(new) not in archive:
        return ""
    if not old and source:
        return "В карточке есть водоучёт без года и архив этого периода. Сверьте данные перед сменой года."
    if _comparable(source) != _comparable(pending):
        return (f"Изменились и год, и водоучёт. Сначала сохраните правки за {old} год, "
                "затем отдельно смените отчётный год.")
    if source:
        archive[str(old)] = source
    _replace_annual(ctx, archive.pop(str(new), {}))
    if archive:
        ctx.extra[key] = archive
    else:
        ctx.extra.pop(key, None)
    return ""


def prepare(water, year):
    """Одна проекция в точности печатной формы для XML, XLSX и окна сверки."""
    prepared = deepcopy(water)
    rows = []
    for part, label, name_key in (("intake", "Забор", "name"), ("discharge", "Сброс", "receiver")):
        records = prepared.get(part) or []
        if not isinstance(records, list):
            records = [{}]
        prepared[part] = records
        for idx, record in enumerate(records, 1):
            if not isinstance(record, dict):
                record = records[idx-1] = {}
            title = f"{label} {idx} · {record.get(name_key) or 'без названия'}"
            origin = str(record.get("_src") or record.get("source") or "")
            def add(field, subject, raw, formula, result, note, basis):
                rows.append(dict(field=field, title=subject, source=origin,
                                 basis=f"{edition(year)}, {basis}", inputs=raw, formula=formula,
                                 result=result, note=note, part=part, index=idx))
            raw = record.get("volume")
            annual = record["volume"] = rounded(number(raw))
            ms = record.get("months")
            notes = []
            if annual is None:
                notes.append("Укажите годовой объём числом от нуля")
            elif number(raw) and not annual:
                notes.append("Положительный годовой объём округлён до нуля")
            if not isinstance(ms, (list, tuple)):
                ms = []
            months = [rounded(number(x)) for x in ms[:12]]
            record["months"] = months
            total = None
            if len(ms) != 12 or None in months:
                missing = [str(i+1) for i in range(12) if i >= len(months) or months[i] is None]
                notes.append(("Укажите объёмы за месяцы " + ", ".join(missing) + ". Ноль вводите явно")
                             if missing else "Проверьте количество месяцев, требуется 12")
            else:
                total = sum(months)
                if any(number(raw_month) and not month for raw_month, month in zip(ms, months)):
                    notes.append("Положительный объём за месяц округлён до нуля. Сверьте исходник")
                if annual is not None and total != annual:
                    notes.append(f"Сумма за 12 месяцев не сходится с годом на {fmt(abs(total-annual))} тыс. м³")
            add("месяцы", title, f"За год {raw if raw not in (None, '') else '—'} тыс. м³",
                " + ".join(fmt(m) for m in months) + " = " + fmt(total) + " тыс. м³" if months
                else "За январь–декабрь нет разбивки", fmt(annual) + " тыс. м³",
                ". ".join(notes), "пп. 2.1, 2.8" if part=="intake" else "пп. 3.1, 3.12")
            for key, text in (("limit","допустимый объём"), ("measured","учтено приборами"),
                              ("losses","потери"), ("distance_km","расстояние"),
                              ("used_total","использовано"), ("treatment_capacity","мощность"),
                              ("insufficiently_treated","недостаточно очищенные"),
                              ("normatively_clean","нормативно чистые"),
                              ("polluted_no_treat","без очистки"), ("normatively_treated","очищенные")):
                if record.get(key) in (None,""):
                    continue
                value = record[key]
                record[key] = rounded(number(value), 1 if key=="distance_km" else 2)
                if record[key] is None:
                    add("водоучёт", title, str(value), text, "—", "Проверьте поле «"+text+"»", "разд. 1–2")
            bounds = [("measured", "по приборам")]
            if part == "intake":
                from .report import _flag
                bounds.append(("losses", "потери"))
                for key in ("recycled", "reused"):
                    selected = key + "_volume" if record.get(key + "_volume") not in (None, "") else key
                    value = record.get(selected)
                    if value in ("", None) or (key == selected and _flag(value) is not None):
                        continue
                    if number(value) is None:
                        add("оборотная вода", title, str(value),
                            "Объём оборотной или повторно использованной воды", "—",
                            "Проверьте объём по источнику", "пп. 2.12–2.13")
            else:
                bounds.extend([("polluted_no_treat", "без очистки"), ("normatively_clean", "нормативно чистые")])
            for key, text in bounds:
                value = record.get(key)
                if value not in (None, "") and annual is not None and value > annual:
                    add("водоучёт", title, fmt(annual) + " тыс. м³ за год",
                        text.capitalize() + " ≤ объём за год", fmt(value) + " тыс. м³",
                        "Объём «" + text + "» больше годового. Сверьте строку", "контроль части и целого")
            if part == "discharge":
                items = record.get("pollutants") or []
                if not isinstance(items, list):
                    items = [{}]
                record["pollutants"] = items
                for pos, item in enumerate(items, 1):
                    if not isinstance(item, dict):
                        item = items[pos-1] = {}

                    value, warning, formula = mass(item)
                    code = str(item.get("code") or "").strip()
                    dest = unit(code)
                    if dest:
                        code = item["code"] = str(int(code))
                    name = item.get("name") or code or f"вещество {pos}"
                    add("ЗВ", title + " · " + str(name), f"Код {code or '—'} · масса {item.get('mass') if item.get('mass') not in ('', None) else '—'} "
                        f"{item.get('unit') or item.get('mass_unit') or dest}", formula,
                        fmt(value)+" "+dest, warning, "разд. 2, сноска 1 к графам 31–78")
                    item["mass"] = value
                if len(items)>24:
                    add("ЗВ",title,str(len(items)),"Вместимость бланка","24",
                        "Сверьте вещества за пределами 24 пар граф", "разд. 2")
            for group, max_count in (("uses",5), ("transfers",3), ("transfer_after_use",1)):
                entries = record.get(group) or []
                if group == "transfer_after_use" and isinstance(entries,dict):
                    entries = [entries]
                if not entries:
                    continue
                if not isinstance(entries,list):
                    entries = [{}]
                if len(entries)>max_count:
                    add("водоучёт", title, str(len(entries)), "Вместимость бланка", str(max_count),
                        "Видов использования или передач больше, чем граф", "разд. 1")
                for j, entry in enumerate(entries):
                    if not isinstance(entry,dict):
                        entry = entries[j] = {}
                    entry["volume"] = rounded(number(entry.get("volume")))
                    if entry["volume"] is None:
                        add("водоучёт",title,str(entry.get("code") or "—"),"Использование или передача","—",
                            "Не подтверждён объём", "разд. 1")
                record[group] = entries[0] if group=="transfer_after_use" else entries
            if part == "discharge":
                treated = [record[k] for k in ("insufficiently_treated", "normatively_treated")
                           if record.get(k) not in (None, "")]
                if treated and annual is not None:
                    total = sum(treated)
                    add("очистка", title + " · очистка", fmt(annual) + " тыс. м³ за год",
                        " + ".join(map(fmt, treated)) + " (гр. 14 и 17)", fmt(total) + " тыс. м³",
                        "Сумма гр. 14 и 17 не равна гр. 11 (п. 3.10)" if total != annual else "", "п. 3.10")
            elif record.get("uses"):
                parts = [u["volume"] for u in record["uses"]]
                if None not in parts:
                    used = record.get("used_total")
                    total = sum(parts)
                    add("использование", title + " · использование", fmt(None if used == "" else used) + " тыс. м³ за год",
                        " + ".join(map(fmt, parts)), fmt(total) + " тыс. м³",
                        "Сверьте сумму по видам использования с гр. 31 (п. 2.15)" if total != used else "", "п. 2.15")
    return prepared, rows
