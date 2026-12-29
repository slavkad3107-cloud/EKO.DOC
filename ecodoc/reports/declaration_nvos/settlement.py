"""Плата после корректировок. Суммы одного вида не гасят возврат по другому."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
import re

from .calc import waste_section
from .editions import KIND_RU, KIND_SECTIONS

ZERO = Decimal("0.00")
QUARTERS = ("q1", "q2", "q3")
DEDUCTIBLE = ("air", "water", "waste", "tko")


def money(value):
    """Пустая графа означает отсутствие корректировки. Копейки не округляем."""
    if value is None or value == "":
        return ZERO
    s = str(value).strip().replace(",", ".")
    if not re.fullmatch(r"(?:[0-9]{1,15}|[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3}){1,4})(?:\.[0-9]{1,2})?", s):
        raise ValueError("Укажите сумму в рублях без знака, не более двух цифр после запятой.")
    return Decimal(re.sub(r"\s+", "", s)).quantize(ZERO)


def _mapping(d, name):
    return d.get(name) if isinstance(d.get(name), dict) else {}


def input_error(ctx, previous):
    """Проверка новых сумм до записи. Существующие ошибки не мешают
    сохранять правки в других разделах, но блокируют чистовой расчёт.
    """
    def values(card):
        if card is None:
            return {}
        decl = _mapping(card.extra or {}, "declaration")
        result = {}
        for code, block in [("", decl), *_mapping(decl, "by_object").items()]:
            if not isinstance(block, dict):
                continue
            for name in ("deduction", "offset", "advance"):
                for kind, raw in _mapping(block, name).items():
                    if name == "advance" and isinstance(raw, dict):
                        for q, x in raw.items():
                            result[code, name, kind, q] = x
                    else:
                        result[code, name, kind, ""] = raw
        return result

    before = values(previous)
    labels = {"deduction": "вычет", "offset": "зачёт", "advance": "аванс"}
    for key, x in values(ctx).items():
        if key in before and x == before[key] and type(x) is type(before[key]):
            continue
        try:
            money(x)
        except ValueError as exc:
            code, name, kind, q = key
            where = ", ".join(filter(None, (code, KIND_RU.get(kind, kind), labels[name],
                                             f"{q[-1]} квартал" if q in QUARTERS else "")))
            return f"Плата за НВОС. {where}. {exc} Изменения не сохранены."
    return ""


def _text(x):
    if not isinstance(x, str) or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", x):
        return ""
    value = x.strip()
    if not any(c.isalnum() for c in value) or value.casefold() in {"нет", "н/д", "нет данных", "0"}:
        return ""
    return value


def for_excel(value):

    if isinstance(value, Decimal) and len(value.as_tuple().digits) > 15:
        return format(value, "f")
    return value


@dataclass
class Payment:
    kind: str
    base: Decimal
    deduction: Decimal = ZERO
    offset: Decimal = ZERO
    quarter: dict = field(default_factory=lambda: dict.fromkeys(QUARTERS, ZERO))
    unsplit: Decimal = ZERO
    document: str = ""

    @property
    def adjusted_base(self):
        return self.base if self.kind not in DEDUCTIBLE or self.deduction else ZERO

    @property
    def payable(self):
        return self.base - self.deduction

    @property
    def advance(self):
        return sum(self.quarter.values(), self.unsplit)

    @property
    def balance(self):
        return self.payable - self.offset - self.advance

    @property
    def due(self):
        return max(ZERO, self.balance)

    @property
    def refund(self):
        return max(ZERO, -self.balance)


@dataclass
class Settlement:
    rows: dict
    issues: list = field(default_factory=list)
    decision: str = ""
    tko_accepted: Decimal = ZERO

    def total(self, field):
        return sum((getattr(row, field) for row in self.rows.values()), ZERO)

    def amounts(self, field):
        return {key: getattr(row, field) for key, row in self.rows.items()}


def _unique_target(report, kind):
    sections = KIND_SECTIONS[kind]
    if kind in ("air", "water"):
        keys = {ln.code or ln.name for ln in report.calc.lines if ln.section in sections}
    else:
        keys = {str(w.hazard_class or "") for w in report.ctx.wastes
                if (w.placed_norm or w.placed_over) and waste_section(w) in sections}
    return len(keys) == 1 and bool(next(iter(keys)))


def compute(report):
    decl = report._decl_extra()
    rows = {k: Payment(k, amount) for k, amount in report._kind_base().items()}
    result = Settlement(rows, decision=_text(decl.get("offset_decision")))
    warn = result.issues.append

    def number(x, label):
        try:
            return money(x)
        except ValueError as exc:
            warn(f"{label}. {exc} Значение не учтено.")
            return ZERO

    names = {"deduction": "Вычет", "offset": "Зачёт", "advance": "Авансы"}
    for field, name in names.items():
        raw = decl.get(field)
        if raw is not None and not isinstance(raw, dict):
            warn(f"{name} — неверный формат сведений по видам платы.")
        for k, v in _mapping(decl, field).items():
            if k not in report.edition.five:
                if field == "advance" and k in QUARTERS:
                    amount = number(v, name)
                    if amount:
                        warn(f"Аванс {amount} руб. за {k[-1]} квартал не отнесён к виду платы. "
                             "Уточните назначение. В итогах он не учтён.")
                elif v not in (0, "", None):
                    warn(f"{name} — проверьте неподдерживаемый вид платы «{k}». Значение не учтено.")
                continue
            row = rows[k]
            label = f"{name}, {KIND_RU[k]}"
            if field == "advance":
                if isinstance(v, dict):
                    for q, x in v.items():
                        if q in QUARTERS:
                            row.quarter[q] = number(x, f"{label}, {q[-1]} квартал")
                        else:
                            warn(f"{label} — проверьте квартал «{q}». Значение не учтено.")
                else:
                    row.unsplit = number(v, label)
                    if row.unsplit:
                        warn(f"{label} — распределите {row.unsplit} руб. по трём кварталам.")
            elif field == "offset":
                row.offset = number(v, label)
            else:
                value = number(v, label)
                if value and k not in DEDUCTIBLE:
                    warn(f"{label} — бланк предусматривает нулевой вычет. Значение не учтено.")
                elif value:
                    if value > row.base:
                        warn(f"{label} — {value} руб. больше начисления {row.base} руб. "
                             "В расчёте вычет ограничен начислением.")
                    row.deduction = min(value, row.base)
                    if row.deduction and not _unique_target(report, k):
                        warn(f"{label} — разнесите затраты по веществам или классам опасности отходов. "
                             "Общий вычет показан предварительно.")

    result.tko_accepted = number(decl.get("tko_accepted"), "Принятые ТКО")
    if result.tko_accepted:
        warn("Сверьте плату за принятые ТКО. Строка 121 не включена в итог автоматически.")
    for key, row in rows.items():
        row.document = _text(_mapping(decl, "payment_basis").get(key))
        if (row.advance or row.offset) and not row.base:
            warn(f"{KIND_RU[key].capitalize()} — при нулевом начислении проверьте принадлежность платежа "
                 "объекту и основание возврата.")
        if (row.advance or row.deduction) and not row.document:
            warn(f"{KIND_RU[key].capitalize()} — укажите документы, подтверждающие вычет или авансы.")
        if row.offset and not result.decision:
            warn(f"{KIND_RU[key].capitalize()} — укажите номер решения о зачёте для строки 186.")
        if row.offset and row.advance and row.balance:
            warn(f"{KIND_RU[key].capitalize()} — одновременно заданы зачёт и авансы. "
                 "Проверьте итог по виду платы в личном кабинете.")
    if result.total("due") and result.total("refund"):
        warn("По разным видам есть и доплата, и возврат. Строки 200 и 210 показаны раздельно. "
             "Их суммы по видам расходятся с общим сальдо. Сверьте с личным кабинетом.")
    elif result.total("offset") and result.total("advance") and (result.total("due") or result.total("refund")):
        warn("При одновременном зачёте и авансах сверьте контрольные соотношения строк 200 и 210 "
             "с личным кабинетом.")
    return result
