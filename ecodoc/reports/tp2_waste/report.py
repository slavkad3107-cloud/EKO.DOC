"""ЭКО.DOC."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from pathlib import Path

from ecodoc.core import fkko as _fkko
from ecodoc.core import waste_agg as _wa
from ecodoc.core.models import Issue
from ecodoc.core.num import doc as _num_doc
from decimal import Decimal, ROUND_HALF_UP
from ecodoc.core.money import D
from ecodoc.core.registry import register
from ecodoc.reports import _site
from ecodoc.render import xlsx
from ecodoc.render.xmlutil import _is_nvos_code as _is_nvos, data_packet_ni, el, write_tree
from ecodoc.reports.base import Report


def _protocol_hint(ctx) -> str:
    """Реквизиты рядом на листе — повод для сверки, без записи в карточку."""
    import re
    from ecodoc.core.payment_evidence import Evidence
    from ecodoc.core.validators import inn_valid, ogrn_valid
    from ecodoc.intake import textcache

    inn = str(ctx.organization.inn or "").strip()
    if not inn.strip("0") or not inn_valid(inn) or not re.fullmatch(r"[0-9]{10}|[0-9]{12}", inn):
        return ""
    records = (ctx.extra or {}).get("lab_results")
    if not isinstance(records, list):
        return ""
    names = set()
    for rec in records:
        if isinstance(rec, dict) and str(rec.get("customer_inn")) == inn:
            m = re.fullmatch(r"(.+) \(лист [1-9][0-9]{0,3}\)", str(rec.get("_src") or ""))
            if m:
                names.add(m[1])
    if not names:
        return ""
    evidence = Evidence(getattr(ctx, "_loaded_site_dir", None))
    label, length = ("ОГРНИП", 15) if len(inn) == 12 else ("ОГРН", 13)
    pair = re.compile(rf"\bИНН\s*[:№]?\s*{inn}[\s,;.]+{label}\s*[:№]?\s*([0-9]{{{length}}})\b", re.I)
    hits = {}
    for name in sorted(names):
        ids = [sha for sha, row in evidence.docs.items() if row.get("file") == name]
        if len(ids) != 1:
            continue
        sha, = ids
        meta = evidence.docs[sha]
        try:
            if textcache.path_for(evidence.site, sha).resolve().parent != evidence.site / "texts":
                continue
            doc, _ = textcache.load_checked(evidence.site, sha, expected=meta.get("pages_total"))
            if not doc or doc.path.name != name:
                continue
            for page, text in enumerate(doc.pages, 1):
                for match in pair.finditer(text):
                    value = match[1]
                    if value not in hits and value.strip("0") and ogrn_valid(value) and evidence.original_pdf(sha, page):
                        hits.setdefault(value, (name, page))
        except (OSError, ValueError, TypeError, RuntimeError):
            continue
    if len(hits) > 1:
        return f". В протоколах разные {label} рядом с этим ИНН. Сверьте с выпиской"
    if hits:
        value, (name, page) = next(iter(hits.items()))
        return (f". В файле «{name}», лист {page}, рядом с ИНН {inn} прочитано "
                f"«{label} {value}». Сверьте с выпиской и внесите в карточку организации")
    return ""



DRAFT_PREFIX = "ЧЕРНОВИК_"


NOT_REQUIRED_PREFIX = "НЕ_ТРЕБУЕТСЯ_"


ORG_OKTMO_LABEL = "организация (юридический адрес)"



TITLE_OKTMO_MODES = ("org", "object")


def _title_oktmo_place() -> str:
    """Где переключается код территории титула (поля в окне нет) — словами,
    без ключа базы (ЗП-10, GEN9-3)."""
    from ecodoc.core import places
    return places.json_place("код территории титула 2-ТП (отходы) по объекту",
                             '"tp2_waste": {"title_oktmo": "object"}')






_S3_ROWS = [
    (11, "Количество эксплуатируемых респондентом объектов захоронения отходов, ед"),
    (12, "из них ТКО, ед"),
    (13, "Количество эксплуатируемых респондентом объектов хранения отходов, ед"),
    (14, "Количество эксплуатируемых респондентом объектов захоронения отходов, "
         "отвечающих установленным требованиям, ед"),
    (15, "из них ТКО, ед"),
    (16, "Количество эксплуатируемых респондентом объектов хранения отходов, "
         "отвечающих установленным требованиям, ед"),
    (17, "Вместимость эксплуатируемых респондентом объектов захоронения отходов "
         "согласно проектной документации, т"),
    (18, "из них ТКО, т"),
    (19, "Остаточная вместимость эксплуатируемых респондентом объектов "
         "захоронения отходов, т"),
    (20, "из них ТКО, т"),
    (21, "Вместимость эксплуатируемых респондентом объектов захоронения отходов "
         "согласно проектной документации, м3"),
    (22, "из них ТКО, м3"),
    (23, "Остаточная вместимость эксплуатируемых респондентом объектов "
         "захоронения отходов, м3"),
    (24, "из них ТКО, м3"),
    (25, "Вместимость эксплуатируемых респондентом объектов хранения отходов "
         "согласно проектной документации, т"),
    (26, "Остаточная вместимость эксплуатируемых респондентом объектов "
         "хранения отходов, т"),
    (27, "Вместимость эксплуатируемых респондентом объектов хранения отходов "
         "согласно проектной документации, м3"),
    (28, "Остаточная вместимость эксплуатируемых респондентом объектов "
         "хранения отходов, м3"),
    (29, "Площадь, занимаемая эксплуатируемыми респондентом объектами "
         "захоронения отходов, га"),
    (30, "из них ТКО, га"),
    (31, "Площадь, занимаемая эксплуатируемыми респондентом объектами "
         "хранения отходов, га"),
]


_S1_TITLE = ("Раздел I. Сведения об образовании, обработке, утилизации, "
             "обезвреживании, размещении отходов производства и потребления; "
             "сведения об образовании и передаче твердых коммунальных отходов "
             "региональному оператору, тонна")
_S2_TITLE = ("Раздел II. Сведения об образовании, обработке, утилизации, "
             "обезвреживании, размещении отходов производства и потребления, "
             "представляемые региональными операторами, осуществляющими "
             "деятельность с твердыми коммунальными отходами, тонна")


_SERVICE = [("А", "N строки"), ("Б", "Наименование видов отходов"),
            ("В", "Код отхода по федеральному классификационному каталогу отходов"),
            ("Г", "Класс опасности отхода")]








_P_IN_OTHER = "Поступление отходов из других хозяйствующих субъектов"
_P_IN_OWN = "Поступление отходов с собственных объектов"
_P_UTIL = "Утилизировано отходов"
_P_TR = "Передача отходов (за исключением ТКО) другим хозяйствующим субъектам"
_P_TR_OWN = "Передача отходов (за исключением ТКО) на собственные объекты"
_P_PLACE = "Размещение отходов на эксплуатируемых объектах за отчетный год"
_OTHER_RF = "из них в другие субъекты РФ"
_G29 = [
    (1, ["Наличие отходов на начало отчетного года"]),
    (2, ["Образование отходов за отчетный год"]),
    (3, [_P_IN_OTHER, "всего"]),
    (4, [_P_IN_OTHER, "из графы 3", "из других субъектов РФ"]),
    (5, [_P_IN_OTHER, "из графы 3", "по импорту из других государств"]),
    (6, [_P_IN_OWN, "всего"]),
    (7, [_P_IN_OWN, "из них из других субъектов РФ"]),
    (8, ["Образование других видов отходов после обработки за отчетный год"]),
    (9, ["Обработано отходов"]),
    (10, [_P_UTIL, "всего"]),
    (11, [_P_UTIL, "из графы 10", "для повторного применения (рециклинг)"]),
    (12, [_P_UTIL, "из графы 10", "предварительно прошедших обработку"]),
    (13, ["Обезврежено отходов"]),
    (14, ["Передача ТКО региональному оператору"]),
    (15, [_P_TR, "для обработки", "всего передано для обработки"]),
    (16, [_P_TR, "для обработки", _OTHER_RF]),
    (17, [_P_TR, "для утилизации", "всего передано для утилизации"]),
    (18, [_P_TR, "для утилизации", _OTHER_RF]),
    (19, [_P_TR, "для обезвреживания", "всего передано для обезвреживания"]),
    (20, [_P_TR, "для обезвреживания", _OTHER_RF]),
    (21, [_P_TR, "для хранения", "всего передано для хранения"]),
    (22, [_P_TR, "для хранения", _OTHER_RF]),
    (23, [_P_TR, "для захоронения", "всего передано для захоронения"]),
    (24, [_P_TR, "для захоронения", _OTHER_RF]),
    (25, [_P_TR_OWN, "всего"]),
    (26, [_P_TR_OWN, _OTHER_RF]),
    (27, [_P_PLACE, "хранение"]),
    (28, [_P_PLACE, "захоронение"]),
    (29, ["Наличие отходов на конец отчетного года"]),
]



_P2_IN = ("Поступление ТКО к региональному оператору от других хозяйствующих "
          "субъектов, населения и субъектов РФ")
_P2_AFTER = ("Образование ТКО после обработки за отчетный год "
             "(отходы после обработки ТКО)")
_P2_TR = "Передача ТКО региональным оператором другим операторам"
_P2_TR_LONG = (_P2_TR + " (передача отходов после обработки ТКО другим "
               "операторам)")
_P2_BURIAL = "Захоронение ТКО на эксплуатируемых объектах за отчетный год"
_OTHER_RF_TKO = ("из них ТКО, переданных хозяйствующим субъектам (операторам), "
                 "осуществляющим деятельность в других субъектах Российской "
                 "Федерации")
_G29_II = [
    (1, ["Наличие ТКО на начало отчетного года"]),
    (2, ["Образование ТКО за отчетный год"]),
    (3, [_P2_IN, "всего ТКО"]),
    (4, [_P2_IN, "из графы 3", "ТКО, образованных в жилых помещениях в субъекте РФ"]),
    (5, [_P2_IN, "из графы 3", "ТКО, образованных в других субъектах РФ (по соглашению)"]),
    (6, [_P2_AFTER, "всего"]),
    (7, [_P2_AFTER, "из графы 6", "на объектах обработки регионального оператора"]),
    (8, [_P2_AFTER, "из графы 6", "на объектах оператора, осуществляющего обработку "
         "ТКО, передающего их после обработки региональному оператору"]),
    (9, [_P2_AFTER, "из графы 6", "на объектах оператора, осуществляющего обработку "
         "ТКО, не передающего их после обработки региональному оператору"]),
    (10, ["Обработано ТКО", "всего ТКО"]),
    (11, ["Обработано ТКО", "из них ТКО, образованных в жилых помещениях"]),
    (12, ["Утилизировано ТКО", "всего ТКО"]),
    (13, ["Утилизировано ТКО", "из графы 12", "для повторного применения (рециклинг)"]),
    (14, ["Утилизировано ТКО", "из графы 12", "энергетическая утилизация"]),
    (15, ["Обезврежено ТКО"]),
    (16, [_P2_TR, "для обработки", "всего ТКО"]),
    (17, [_P2_TR, "для обработки", _OTHER_RF_TKO]),
    (18, [_P2_TR_LONG, "для утилизации", "всего ТКО"]),
    (19, [_P2_TR_LONG, "для утилизации", "из графы 18",
          "ТКО, переданных хозяйствующим субъектам (операторам), осуществляющим "
          "деятельность в других субъектах Российской Федерации"]),
    (20, [_P2_TR_LONG, "для утилизации", "из графы 18", "на энергетическую утилизацию",
          "всего ТКО"]),
    (21, [_P2_TR_LONG, "для утилизации", "из графы 18", "на энергетическую утилизацию",
          "из них ТКО переданных в другие субъекты Российской Федерации на "
          "энергетическую утилизацию"]),
    (22, [_P2_TR_LONG, "для обезвреживания", "всего ТКО"]),
    (23, [_P2_TR_LONG, "для обезвреживания", _OTHER_RF_TKO]),
    (24, [_P2_TR_LONG, "для захоронения", "всего ТКО"]),
    (25, [_P2_TR_LONG, "для захоронения", _OTHER_RF_TKO]),
    (26, ["Хранение отходов после обработки ТКО"]),
    (27, [_P2_BURIAL, "всего"]),
    (28, [_P2_BURIAL, "из них ТКО, образованных в жилых помещениях"]),
    (29, ["Наличие ТКО на конец отчетного года"]),
]



_S2_SPLITS = [(1, 9), (10, 17), (18, 29)]


_S2_LEGACY = {3: "received", 10: "processed", 27: "placed"}


_RESPONDENTS = (
    "юридические лица, физические лица, занимающиеся предпринимательской "
    "деятельностью без образования юридического лица (индивидуальные "
    "предприниматели), осуществляющие деятельность в области обращения с "
    "отходами производства и потребления, региональные операторы по обращению "
    "с твердыми коммунальными отходами, операторы по обращению с твердыми "
    "коммунальными отходами:")
_NOTE_CONFID = "КОНФИДЕНЦИАЛЬНОСТЬ ГАРАНТИРУЕТСЯ ПОЛУЧАТЕЛЕМ ИНФОРМАЦИИ"
_NOTE_KOAP = ("Нарушение порядка предоставления первичных статистических данных "
              "или несвоевременное предоставление этих данных, либо предоставление "
              "недостоверных первичных статистических данных влечет "
              "ответственность, установленную Кодексом Российской Федерации об "
              "административных правонарушениях")
_NOTE_152FZ = ("В соответствии с пунктом 9 части 1 статьи 6 Федерального закона от "
               "27 июля 2006 г. N 152-ФЗ \"О персональных данных\" обработка "
               "персональных данных осуществляется для статистических целей при "
               "условии обязательного обезличивания персональных данных")
_SIGN_TITLE = ("Должностное лицо, ответственное за предоставление первичных "
               "статистических данных (лицо, уполномоченное предоставлять "
               "первичные статистические данные от имени юридического лица или "
               "от имени физического лица, занимающегося предпринимательской "
               "деятельностью без образования юридического лица)")

_S2_NOTE = ("— раздел не заполняется: по п. 14 Указаний его заполняют "
            "региональные операторы по обращению с ТКО; операторы по обращению "
            "с ТКО в субъекте РФ; юридические лица (ИП), эксплуатирующие "
            "собственные объекты размещения ТКО; операторы, не передающие "
            "отходы после обработки ТКО региональному оператору — респондент "
            "к ним не относится")


def _header_tree(ws, top_row: int, first_col: int, cols: list, depth: int,
                 size: int = 7):
    """Напечатать многоуровневую шапку граф по «путям» подписей.

    cols — [(номер_графы, [подпись_уровня_1, …])]; строки top_row..top_row+depth-1
    — уровни, строка top_row+depth — номера граф. Соседние графы с одинаковым
    началом пути объединяются по горизонтали; последний элемент пути тянется
    вниз до последнего уровня (так бланк рисует «всего» рядом с «из графы 3»)."""
    from openpyxl.utils import get_column_letter
    n = len(cols)
    done = [[False] * depth for _ in range(n)]
    for i, (num, path) in enumerate(cols):
        col = get_column_letter(first_col + i)
        xlsx.cell(ws, f"{col}{top_row + depth}", num, italic=True, size=8)
        for lvl, label in enumerate(path):
            if done[i][lvl]:
                continue
            last = lvl == len(path) - 1

            j = i
            while (j + 1 < n and len(cols[j + 1][1]) > lvl
                   and cols[j + 1][1][:lvl + 1] == path[:lvl + 1]):
                j += 1
            bottom = top_row + (depth - 1 if last else lvl)
            for k in range(i, j + 1):
                for lv in range(lvl, bottom - top_row + 1):
                    done[k][lv] = True
            rng = (f"{col}{top_row + lvl}:"
                   f"{get_column_letter(first_col + j)}{bottom}")
            if rng.split(":")[0] == rng.split(":")[1]:
                xlsx.cell(ws, rng.split(":")[0], label, bold=True, fill=True, size=size)
            else:
                xlsx.merge(ws, rng, label, bold=True, fill=True, size=size)


def _service_header(ws, top_row: int, depth: int):
    """Графы А|Б|В|Г: подпись на всю высоту шапки + буква в строке номеров."""
    from openpyxl.utils import get_column_letter
    for i, (g, lbl) in enumerate(_SERVICE):
        col = get_column_letter(i + 1)
        if depth > 1:
            xlsx.merge(ws, f"{col}{top_row}:{col}{top_row + depth - 1}", lbl,
                       bold=True, fill=True, size=8)
        else:
            xlsx.cell(ws, f"{col}{top_row}", lbl, bold=True, fill=True, size=8)
        xlsx.cell(ws, f"{col}{top_row + depth}", g, italic=True, size=8)


def _s2_val(op: dict, num: int):
    """Значение графы Раздела II: op['gN'], иначе старый ключ, иначе «-».

    Ничего не выдумываем: для графы без источника печатается прочерк,
    как в принятых отчётах."""
    v = op.get(f"g{num}")
    if v in (None, ""):
        v = op.get(_S2_LEGACY.get(num, ""), "")
    return v if v not in (None, "") else "-"


def _n(v) -> float:
    return float(D(v))


def _f6(v) -> str:
    return f"{_n(v):.6f}"


def _prec(hazard_class) -> int:
    """Точность массы по Указаниям: I–III класс — 3 знака, IV–V — 1 знак."""
    try:
        return 3 if int(hazard_class) <= 3 else 1
    except (TypeError, ValueError):
        return 1


def _mass_class(w):
    """Класс, по которому печатается точность массы строки: у строки-суммы
    записей одного кода с разными классами (merge_same_code — форма в
    черновике) — самый опасный класс записей, чтобы масса записи I–III
    класса не округлялась до 1 знака; иначе — класс строки."""
    return getattr(w, "_tp2_mass_class", None) or w.hazard_class


def _rounded(v, hazard_class) -> Decimal:
    """Единое десятичное округление 2-ТП для печати и XML."""
    return D(v).quantize(Decimal(1).scaleb(-_prec(hazard_class)), rounding=ROUND_HALF_UP)


def _fmt_class(v, hazard_class) -> str:
    return format(_rounded(v, hazard_class), "f")


def _round_class(v, hazard_class) -> float:
    return float(_rounded(v, hazard_class))


def _is_tko(fkko) -> bool:
    """ТКО — блок ФККО «7 3…» (передаётся региональному оператору, графа 14).
    Единое определение для всех форм — core/waste_agg.is_tko."""
    from ecodoc.core.waste_agg import is_tko
    return is_tko(fkko)


def _by_kind(w) -> D:
    """Сумма передачи по видам (гр.15+17+19+21+23)."""
    return (D(w.transferred_processing) + D(w.transferred_util)
            + D(w.transferred_neutral) + D(w.transferred_storage)
            + D(w.transferred_burial))




PLACED_LEGACY = "legacy"


PLACED_PAID_TRANSFER = "paid_transfer"


def _placed(w) -> tuple[D, D, str]:
    """(на хранение — гр.27, на захоронение — гр.28, признак: «» — вид
    размещения указан или размещения нет, PLACED_LEGACY, PLACED_PAID_TRANSFER).

    placed_norm/over (в пределах/сверх лимита) — масса для платы, не вид
    размещения (models.WasteFlow; плату декларация берёт только из них). Вид
    размещения не указан (placed_storage = placed_burial = 0):
      * масса не больше переданного на хранение и захоронение (transferred_
        storage + transferred_burial) — завод передал отход на полигон и задал
        плату за его размещение (штатный путь core/waste_agg; ЗП-6, OBJUI-5 /
        F:docs-F1): своё размещение 0 (гр.27, 28 пустые), признак
        PLACED_PAID_TRANSFER — validate() предупреждает. Раньше эта масса шла в
        гр.28 сверх переданной, баланс уходил в минус и форма — в ЧЕРНОВИК_;
      * иначе (старые базы) — всё размещённое считаем захоронением, как раньше,
        признак PLACED_LEGACY — validate() предупреждает, причина черновика при
        минусе говорит о виде размещения."""
    st, bu = D(w.placed_storage), D(w.placed_burial)
    if st == 0 and bu == 0:
        legacy = D(w.placed_norm) + D(w.placed_over)
        if legacy > 0:
            if legacy <= D(w.transferred_storage) + D(w.transferred_burial):
                return D(0), D(0), PLACED_PAID_TRANSFER
            return D(0), legacy, PLACED_LEGACY
    return st, bu, ""




PLACED_SHOWN_TP2 = "показано как захоронение (гр. 28)"


def _legacy_mass(w) -> D:
    """Масса записи, показанная захоронением на своём объекте без вида
    размещения (_placed, PLACED_LEGACY); иначе 0 — для
    waste_agg.placed_unknown_by_row."""
    _st, bu, fallback = _placed(w)
    return bu if fallback == PLACED_LEGACY else D(0)


def _end_stock(w):
    """Гр. 29. Остатки хранения и накопления из тех же полей, что в журнале."""
    return D(w.accumulated_end) + D(w.accumulated_end_nakopl)


def _balance(w) -> D:
    """Расчётный баланс гр.29 по п. 13 Указаний: начало (хранение +
    накопление) + образовано + поступило − обработано − утилизировано −
    обезврежено − передано − захоронено. При размещении на хранение (гр.27)
    масса остаётся на объекте. Поступление
    с собственных объектов / образование после обработки в модели нет —
    гр.6/гр.8 печатаются нулями. Разноска того же transferred по гр.15–23
    (transferred_processing / _util / _neutral / _storage / _burial) сюда НЕ
    входит — это не второй расход. Один расчёт для сверки с наличием на конец
    (validate, «баланс/…») и для причины ЧЕРНОВИК_ (draft_reasons: расход
    больше прихода; ЗП-5, Х-307)."""
    _, bu, _ = _placed(w)
    return (D(w.accumulated_start) + D(w.accumulated_start_nakopl)
            + D(w.generated) + D(w.received)
            - D(w.processed) - D(w.used) - D(w.neutralized)
            - D(w.transferred) - bu)




_NEGATIVE_BALANCE = D("-0.001")





_SUM_FIELDS = _wa.SUM_FIELDS
_SAME_ATTRS = _wa.SAME_ATTRS
_class_of = _wa.hazard_class_of
_same_data = _wa.same_record_data
_times = _wa.times_text
same_code_draft_reasons = _wa.same_code_draft_reasons
same_code_warnings = _wa.same_code_warnings


def merge_same_code(wastes) -> tuple[list, list[dict]]:
    """Записи перечня отходов → строки Раздела I 2-ТП: общее правило «строка —
    вид отхода» core/waste_agg.merge_same_code (то же у отчёта ПЭК, справки о
    движении отходов, кадастра, журнала учёта), размещение на своём объекте
    строки-суммы — по каждой записи (_placed: гр.27 / гр.28; вид размещения
    одной записи не подменяет массу «для платы» другой). Точность массы
    строки (п. 8) — по самому опасному классу записей (_mass_class). Сведения
    о повторах — notes общего помощника (count, summed, same, dup_sizes,
    zero_dup_sizes, classes, class …). Перечень не меняется."""
    return _wa.merge_same_code(wastes, placed=_placed)


def _sort_key(w):
    """Порядок строк Раздела I по п. 7 Указаний: с I по V класс, внутри
    класса — по коду ФККО (неизвестный класс — в конец)."""
    try:
        hc = int(w.hazard_class)
    except (TypeError, ValueError):
        hc = 9
    return (hc, _fkko.norm(w.fkko_code) or "9" * 11, (w.name or "").lower())


@register
class TP2Waste(Report):
    code = "2tp-waste"
    title = "2-ТП (отходы)"


    def _receivers(self, fkko) -> list[dict]:
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        code = _fkko.norm(fkko)
        return [r for r in (e.get("waste_receivers") or [])
                if isinstance(r, dict) and _fkko.norm(r.get("fkko")) == code]

    def _regop_mass(self, w):
        """Масса ТКО, переданная региональному оператору (по получателям из
        актов/справок с признаком regional_operator). None — по этому отходу
        получатели вообще не известны (ручной ввод без актов)."""
        recs = self._receivers(w.fkko_code)
        if not recs:
            return None
        return sum((D(r.get("mass") or 0) for r in recs
                    if r.get("regional_operator")), D(0))

    def _g14(self, w) -> D:
        """Графа 14 — ТКО региональному оператору (п. 13 Указаний).

        По актам масса регоператору не раскладывается по видам, поэтому
        гр.14 = transferred − сумма по видам. Ручной ввод без получателей
        (как в принятых отчётах: всё ТКО — регоператору) даёт то же самое.
        Если получатели известны и среди них регоператора нет — гр.14 = 0,
        а нераспознанный остаток ловит validate()."""
        if not _is_tko(w.fkko_code):
            return D(0)
        rest = D(w.transferred) - _by_kind(w)
        regop = self._regop_mass(w)
        if regop is not None and regop == 0:
            return D(0)
        return max(rest, D(0))

    def _merged(self) -> tuple[list, list[dict]]:
        """Строки Раздела I и сведения о повторах кода — merge_same_code по
        перечню: строка формы — вид отхода (код ФККО), записи одного кода
        сводятся, баланс считается по коду (ЗП-7)."""
        return merge_same_code(self.ctx.wastes or [])

    def _sorted_wastes(self):
        return sorted(self._merged()[0], key=_sort_key)

    def _same_code_draft_reasons(self) -> list[str]:
        """Записи-дубли и разные классы опасности в записях одного кода ФККО
        — причины ЧЕРНОВИК_ (merge_same_code)."""
        return same_code_draft_reasons(self._merged()[1])

    def _official(self) -> str:
        """Должность подписанта — одна для XML (<OFFICIAL>) и подписи печатной
        формы (ЗБ-59: печать читала director_position напрямую и у ИП давала
        «Генеральный директор» при «Индивидуальный предприниматель» в XML).
        По данным базы — org_guard.head_title_for: у ИП «Индивидуальный
        предприниматель», явная должность — как задана, при умолчании карточки
        — должность по выписке ЕГРЮЛ базы, у хозяйственного общества —
        «Генеральный директор». По данным не определена (ГУП, учреждение, ОПФ
        не распознана) — значение карточки, как раньше
        (Organization.official_title: поле <OFFICIAL> в XML обязательно), с
        предупреждением в validate()."""
        from ecodoc.core import org_guard
        return str(org_guard.head_title_for(self.ctx)
                   or self.ctx.organization.official_title or "")

    def _signer_fio(self) -> str:
        """ФИО подписанта (<FIO_OFFICIAL> и подпись стр.3): director_name; у ИП
        без руководителя — ФИО самого ИП из наименования карточки
        (Organization.head_fio): ИП подписывает форму сам (ПЛ-222, Х-89 —
        было: <FIO_OFFICIAL> пуст, validate молчал)."""
        return str(self.ctx.organization.head_fio or "")

    def _extra(self) -> dict:
        return self.ctx.extra if isinstance(self.ctx.extra, dict) else {}

    def _title_mode(self) -> str:
        """Вариант графы титула «Код территории по ОКТМО» (В-030): умолчание
        «org»; extra.tp2_waste.title_oktmo = «object» — по объекту."""
        cfg = self._extra().get("tp2_waste")
        mode = str((cfg or {}).get("title_oktmo") or "").strip().lower() if isinstance(cfg, dict) else ""
        return mode if mode in TITLE_OKTMO_MODES else "org"

    def _form_objects(self) -> list:
        """Объекты формы (ЗП-6, H-R2): на учёте НВОС (nvos.registered_objects),
        объекты без кода — только если на учёте нет ни одного. Раньше — ctx.
        objects: объект без кода первым давал OKATO / RPT_OKATO / ID_EO
        стройки без кода при REG_NUMBER объекта на учёте (ОКТМО не того
        объекта в чистовике). Объект площадки на учёте без своего адреса — с
        адресом площадки, взятым у объекта той же площадки без кода (РНС;
        core/applicability.report_objects): ADDR_EO — адрес площадки, а не
        юридический адрес организации."""
        return _site.objects(self.ctx)

    def _object_oktmo(self) -> str:
        objs = self._form_objects()
        return str(objs[0].oktmo or "").strip() if objs else ""

    def _title_oktmo(self) -> str:
        """Код территории по ОКТМО титула (графа 4) и XML <OKATO>: вариант
        «org» — ОКТМО организации (юридический адрес), «object» — ОКТМО
        объекта НВОС (без подстановки кода организации)."""
        if self._title_mode() == "object":
            return self._object_oktmo()
        return str(self.ctx.organization.oktmo or "").strip()

    def _org_oktmo_mark(self) -> dict | None:
        """Запись автоподбора ОКТМО организации (extra.oktmo_auto, метка
        ORG_OKTMO_LABEL) или None."""
        marks = self._extra().get("oktmo_auto")
        return next((m for m in (marks if isinstance(marks, list) else [])
                     if isinstance(m, dict) and m.get("object") == ORG_OKTMO_LABEL), None)

    def _signer_draft_reasons(self) -> list[str]:
        """У ИП нет ФИО — подписать форму некому (ПЛ-222)."""
        o = self.ctx.organization
        if o.is_individual and not self._signer_fio():
            return ["индивидуальный предприниматель подписывает форму сам, а его ФИО в "
                    "карточке организации нет (ни в наименовании, ни в поле руководителя)"]
        return []

    def _balance_draft_reasons(self) -> list[str]:
        """ЭКО.DOC."""
        out: list[str] = []
        ai_rows = None

        rows, notes = self._merged()
        sources = {id(n["row"]): n["sources"] for n in notes}
        for w in sorted(rows, key=_sort_key):
            bal = _balance(w)
            if bal < _NEGATIVE_BALANCE:
                if ai_rows is None:
                    ai_rows = self._ai_act_rows()
                srcs = sources.get(id(w), [w])
                ident = (_fkko.fmt(w.fkko_code) or str(w.fkko_code or "").strip()
                         or f"«{str(w.name or '').strip() or 'без наименования'}»")
                hints = []
                if any(_placed(s)[2] == PLACED_LEGACY for s in srcs):
                    hints.append("размещение в пределах/сверх лимита (для платы) посчитано "
                                 "захоронением на своём объекте — укажите вид размещения или, если "
                                 "отход передан на полигон, проверьте графу передачи")
                if any(s is x for s in srcs for x in ai_rows):
                    hints.append("проверьте движение отхода (масса из акта, записанная ИИ-строкой? "
                                 "см. «Проверку данных»)")
                if not hints:
                    hints.append("проверьте движение отхода: образовано, поступило, передано, "
                                 "утилизировано, размещено (вкладка ОТХОДЫ)")
                out.append(f"по отходу {ident} расход больше прихода на {_num_doc(-bal)} т "
                           "(наличие на конец отрицательное) — " + "; ".join(hints))
        return out

    def _ai_act_rows(self) -> list:
        """Позиции ctx.wastes, по которым в «Проверке данных» есть карточка
        массы движения, взятой ИИ из акта (intake.insight.ai_act_waste_cards).
        Сбой проверки — карточек нет: ссылка на «Проверку данных» не
        печатается (подсказка — какие поля движения проверить)."""
        wastes = list(self.ctx.wastes or [])
        try:
            from ecodoc.intake import insight
            idx = {i for i, _card in insight.ai_act_waste_cards(self.ctx)}
        except Exception:
            return []
        return [wastes[i] for i in sorted(idx) if 0 <= i < len(wastes)]

    def draft_reasons(self) -> list[str]:
        """Почему форма выходит только как ЧЕРНОВИК_ (пусто — чистовик): у ИП
        нет ФИО — подписать форму некому (ПЛ-222); код ФККО записан в перечне
        несколько раз с одинаковыми данными — двойной ввод или две партии —
        либо с разными классами опасности (merge_same_code); по отходу расход
        больше прихода — отрицательный
        расчётный баланс гр.29 по коду (Х-307)."""
        from ecodoc.core.validators import ogrn_valid
        reasons = (self._signer_draft_reasons() + self._same_code_draft_reasons()
                   + self._balance_draft_reasons())
        org = self.ctx.organization
        number = str(org.ogrn or "").strip()
        digits = 15 if org.is_individual else 13
        if number and (not number.isascii() or len(number) != digits
                       or not number.strip("0") or not ogrn_valid(number)):
            kind = "ОГРНИП" if org.is_individual else "ОГРН"
            reasons.append(f"{kind} не проходит проверку. Сверьте номер в выписке")
        return reasons

    def _out_path(self, out_path: Path) -> Path:
        """Путь файла (xlsx и xml): при draft_reasons — с префиксом ЧЕРНОВИК_
        (как у 2-ТП (воздух)); НЕ_ТРЕБУЕТСЯ_ остаётся первым, префиксы не
        задваиваются; вызывающий (окно, пакет, CLI) берёт возвращённый путь."""
        out_path = self._ensure_dir(out_path)
        name = out_path.name
        marked = name.startswith(NOT_REQUIRED_PREFIX)
        core = name[len(NOT_REQUIRED_PREFIX):] if marked else name
        if self.draft_reasons() and not core.startswith(DRAFT_PREFIX):
            core = DRAFT_PREFIX + core
        return out_path.with_name((NOT_REQUIRED_PREFIX if marked else "") + core)

    def _oktmo_issues(self) -> list[Issue]:
        """Код территории титула (ПЛ-53, P3-21 шаг 2; В-030, умолчание —
        вариант 1): пусто / не ОКТМО — как раньше; ОКТМО организации подобран
        приёмом по юридическому адресу и не подтверждён — предупреждение;
        ОКТМО организации и объекта в разных муниципальных образованиях —
        предупреждение (какой код ставить — вопрос В-030)."""
        out: list[Issue] = []
        o = self.ctx.organization
        mode = self._title_mode()
        okt = self._title_oktmo()
        if not okt:
            out.append(Issue("error", "ОКТМО",
                             "не указан ОКТМО территории (Код по ОКТМО)"
                             + (" — выбран код по объекту ("
                                + _title_oktmo_place() + "), а у объекта НВОС ОКТМО нет"
                                if mode == "object" else "")))
        elif len(okt) not in (8, 11) or not okt.isdigit():
            out.append(Issue("warning", "ОКТМО",
                             f"ОКТМО «{okt}» — ожидается 8 или 11 цифр; проверьте, что это "
                             "именно ОКТМО, а не ОКАТО"))
        org_okt = str(o.oktmo or "").strip()
        mark = self._org_oktmo_mark()
        if (mode == "org" and org_okt and mark and mark.get("status") == "picked"
                and str(mark.get("oktmo") or "").strip() == org_okt):
            out.append(Issue("warning", "ОКТМО",
                             f"ОКТМО территории {org_okt} подобран автоматически по юридическому "
                             "адресу — подтвердите во вкладке ОРГАНИЗАЦИЯ"))
        obj = [str(ob.oktmo).strip() for ob in self._form_objects()
               if str(getattr(ob, "oktmo", "") or "").strip()]
        other = list(dict.fromkeys(c for c in obj if c[:8] != org_okt[:8]))
        if org_okt and other:
            if mode == "org":
                out.append(Issue("warning", "ОКТМО",
                                 f"код территории на титуле — по юридическому адресу ({org_okt}), "
                                 f"объект расположен в {', '.join(other)}; сверьте с указаниями по "
                                 "заполнению формы"))
            else:
                out.append(Issue("warning", "ОКТМО",
                                 f"код территории на титуле — по объекту ({okt}), юридический адрес — "
                                 f"в {org_okt}; сверьте с указаниями по заполнению формы"))
        return out

    def validate(self) -> list[Issue]:
        from ecodoc.core.validators import inn_valid, ogrn_valid
        issues: list[Issue] = _site.issues(self.ctx)
        o = self.ctx.organization
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        if not o.inn:
            issues.append(Issue("error", "ИНН", "не указан ИНН"))
        elif not inn_valid(o.inn):
            issues.append(Issue("error", "ИНН", f"ИНН {o.inn} не проходит проверку — опечатка"))
        if not o.okpo:
            issues.append(Issue("warning", "ОКПО", "для 2-ТП обязателен код ОКПО"))


        from ecodoc.core import org_guard
        if org_guard.head_title_gap(self.ctx):
            issues.append(Issue(
                "warning", "должность руководителя",
                "должность руководителя по данным не определена (ОПФ в наименовании — не "
                "хозяйственное общество либо не распознана, в карточке — умолчание формы): "
                f"в графе «(должность)» и в XML (<OFFICIAL>) стоит значение карточки "
                f"«{self._official()}» — проверьте его, укажите должность в карточке "
                "организации или загрузите выписку ЕГРЮЛ"))



        from ecodoc.core import approver
        fio_gap = approver.head_fio(self.ctx, "в форме", self._signer_fio(), card=True)[1]
        if fio_gap:
            issues.append(Issue("warning", "руководитель", fio_gap))

        number = str(o.ogrn or "").strip()
        kind, digits = ("ОГРНИП", 15) if o.is_individual else ("ОГРН", 13)
        if not number.strip(" 0.—–-\t\r\n"):
            issues.append(Issue("error", kind,
                                f"не указан {kind} — обязателен для сверки с ЕГРЮЛ/ЕГРИП "
                                "при загрузке в ЛКПП" + _protocol_hint(self.ctx)))
        elif not number.isascii() or not number.isdecimal() or len(number) != digits:
            issues.append(Issue("error", kind, f"для {kind} нужно {digits} цифр. Сверьте вид организации и номер в выписке"))
        elif not ogrn_valid(number):
            issues.append(Issue("warning", kind, f"{kind} {number} не проходит проверку — сверьте"))
        issues.extend(self._oktmo_issues())

        for why in self._signer_draft_reasons():
            issues.append(Issue(
                "warning", "подпись",
                f"{why} — графа «(Ф.И.О.)» и <FIO_OFFICIAL> пусты, форма выпускается только "
                f"как {DRAFT_PREFIX}"))



        issues.extend(_wa.same_code_issues(self._merged()[1]))

        issues.extend(_wa.class_digit_issues(self.ctx.wastes))

        for why in self._balance_draft_reasons():
            issues.append(Issue("warning", "черновик",
                                f"{why}; форма выпускается только как {DRAFT_PREFIX}"))
        if not any(_is_nvos(ob.code) for ob in self.ctx.objects):
            issues.append(Issue("warning", "объект",
                                "нет кода объекта НВОС (напр. 41-0247-000123-П) — если объект "
                                "на учёте, укажите код, иначе РПН отклонит «объект не стоит на учёте»"))
        else:

            skipped = [ob for ob in self.ctx.objects if not _is_nvos(ob.code)]
            if skipped:
                from ecodoc.core.applicability import _object_label
                issues.append(Issue("warning", "объект",
                                    "без кода НВОС: " + ", ".join(f"«{_object_label(ob)}»" for ob in skipped)
                                    + " — в XML (объекты НВОС, ОКТМО объекта) только объекты на "
                                      "учёте; объект без кода — после постановки на учёт"))

        for msg in e.get("waste_agg_warnings") or []:
            issues.append(Issue("warning", "акты", str(msg)))
        eps = D("0.0005")





        for code, mass in _wa.placed_unknown_by_row(self.ctx.wastes or [], mass=_legacy_mass):
            issues.append(Issue("warning", f"размещение/{code}",
                                _wa.placed_unknown_text(mass, PLACED_SHOWN_TP2)))
        for row, recs in _wa.records_by_row(self.ctx.wastes or []):
            paid = [x for x in recs if _placed(x)[2] == PLACED_PAID_TRANSFER]
            if not paid:
                continue
            issues.append(Issue(
                "warning", f"размещение/{_wa.issue_code(row.fkko_code, row.name)}",
                "масса для платы за размещение "
                f"{_num_doc(sum((D(x.placed_norm) + D(x.placed_over) for x in paid), D(0)))} т "
                "покрыта передачей на хранение/захоронение ("
                f"{_num_doc(sum((D(x.transferred_storage) + D(x.transferred_burial) for x in paid), D(0)))}"
                " т, гр.21 и 23) — на своём объекте не показана (гр.27, 28 пустые); если отход "
                "размещён на собственном объекте — укажите, хранение это или захоронение, "
                + _wa.PLACED_KIND_PLACE))

        for w in self._merged()[0]:
            code = _wa.issue_code(w.fkko_code, w.name)


            rest = D(w.transferred) - _by_kind(w)
            if rest < -eps:
                issues.append(Issue(
                    "error", f"передача/{code}",
                    f"сумма передачи по видам {_num_doc(_by_kind(w))} больше «передано всего» "
                    f"{_num_doc(D(w.transferred))}"))
            elif rest > eps and self._g14(w) < rest - eps:
                issues.append(Issue(
                    "error", f"передача/{code}",
                    f"«передано всего» больше суммы по видам передачи: не указано назначение "
                    f"передачи по акту — {_num_doc(rest)} т не разнесено по гр.15–23 "
                    "(утилизация/обезвреживание/захоронение/хранение/обработка)"
                    + (" или гр.14 (региональному оператору)" if _is_tko(code) else "")))


            bal = _balance(w)
            if abs(bal - _end_stock(w)) > D("0.001"):
                issues.append(Issue(
                    "warning", f"баланс/{code}",
                    f"наличие на конец {_num_doc(_end_stock(w))} ≠ расчётный баланс "
                    f"{_num_doc(bal)} (гр.29 = приход − расход)"))
        if not self.ctx.period.year:
            issues.append(Issue("error", "период", "не указан отчётный год"))
        if not self.ctx.wastes:
            issues.append(Issue("error", "отходы", "нет позиций отходов"))
        else:
            from ecodoc.core.applicability import tp2_waste_zero_check
            status = tp2_waste_zero_check(self.ctx)
            if status and status.get("movement_warning"):
                issues.append(Issue("warning", "движение отходов", status["movement_warning"]))
        return issues


    def render_xml(self, out_path: Path) -> Path:
        out_path = self._out_path(out_path)
        exp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")



        view = copy.copy(self.ctx)
        view.objects = self._form_objects()
        root = data_packet_ni(view, doc_type=3, body_fn=self._body, exp_date=exp)
        write_tree(root, out_path)
        return out_path

    def _body(self, org, obj, exp_date):
        o = self.ctx.organization
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}


        for node, row in zip(org.findall("EMISS_OBJECT"), self._form_objects()):
            if not row.address:
                node.find("ADDR_EO").text = ""
        ob, eo_id = obj if obj else (None, "")
        okato = (ob.oktmo if ob else "") or o.oktmo
        rpt = el(org, "RPT_2TP_WASTE")
        el(rpt, "DOC_YEAR", self.ctx.period.year)
        el(rpt, "RPN_CODE", str(e.get("rpn_to", "") or "1"))
        el(rpt, "ROSPRIR", e.get("rospr", ""))
        el(rpt, "FNAME", o.name)
        el(rpt, "SNAME", o.short_name or o.name)
        el(rpt, "ADDR_STR", o.address)
        el(rpt, "OGRN", o.ogrn)
        el(rpt, "INN", o.inn)
        el(rpt, "KPP", o.kpp)
        el(rpt, "OKPO", o.okpo)
        el(rpt, "OFFICIAL", self._official())

        el(rpt, "FIO_OFFICIAL", self._signer_fio())
        el(rpt, "CREATE_DATE", exp_date[:10])

        el(rpt, "OKATO", self._title_oktmo())
        el(rpt, "RPT_OKATO", okato)
        el(rpt, "ID_EO", eo_id)
        codes = [c.strip() for c in (o.okved or "").replace(";", ",").split(",") if c.strip()]
        if codes:
            okv = el(rpt, "OKVED")
            el(okv, "OKVED_CODE", codes[0])

        for w in self._sorted_wastes():
            hc = _mass_class(w)
            st, bu, _ = _placed(w)
            fact = el(rpt, "RPT_2TP_WASTE_FACT")
            el(fact, "NONE_FKKO_NAME", w.name)
            el(fact, "WST_CODE", _fkko.norm(w.fkko_code) or str(w.fkko_code))
            el(fact, "WSTYPE", w.hazard_class)

            el(fact, "TP2_BP_ACCUM_WASTE",
               _fmt_class(D(w.accumulated_start) + D(w.accumulated_start_nakopl), hc))
            el(fact, "TP2_FORMING", _fmt_class(w.generated, hc))
            el(fact, "TP2_ARRIVAL", _fmt_class(w.received, hc))
            el(fact, "TP2_TRANSF", _fmt_class(w.transferred, hc))


            el(fact, "TP2_TR_ISPOTX", _fmt_class(w.transferred_util, hc))
            el(fact, "TP2_TR_SOTX", _fmt_class(w.transferred_neutral, hc))
            el(fact, "TP2_TR_DISP", _fmt_class(w.transferred_burial, hc))


            el(fact, "TP2_RAZM", _fmt_class(bu, hc))
            el(fact, "TP2_RAZM_STOR", _fmt_class(st, hc))
            el(fact, "TP2_ACCUM_WASTE", _fmt_class(_end_stock(w), hc))


    def render_print(self, out_path: Path) -> Path:
        out_path = self._out_path(out_path)
        wb = xlsx.new_workbook()
        self._page1(wb)
        self._page2(wb)
        self._page3(wb)
        from ecodoc.reports._print_layout import prepare
        prepare(wb, self.code)
        return xlsx.save(wb, out_path)

    def _page1(self, wb):
        """Титул — по бланку № 614 (образец заполнения, таблицы 0–7)."""
        ws = wb.create_sheet("стр.1")
        o = self.ctx.organization
        year = self.ctx.period.year or ""
        xlsx.widths(ws, {"A": 26, "B": 26, "C": 18, "D": 22, "E": 18, "F": 24})

        xlsx.merge(ws, "A1:F1", "ФЕДЕРАЛЬНОЕ СТАТИСТИЧЕСКОЕ НАБЛЮДЕНИЕ", bold=True)
        xlsx.merge(ws, "A2:F2", _NOTE_CONFID, bold=True)
        xlsx.merge(ws, "A3:F3", _NOTE_KOAP, size=9)
        xlsx.merge(ws, "A4:F4", _NOTE_152FZ, size=9)


        xlsx.merge(ws, "A6:F7", "СВЕДЕНИЯ ОБ ОБРАЗОВАНИИ, ОБРАБОТКЕ, УТИЛИЗАЦИИ, "
                   "ОБЕЗВРЕЖИВАНИИ, РАЗМЕЩЕНИИ ОТХОДОВ ПРОИЗВОДСТВА И ПОТРЕБЛЕНИЯ "
                   f"за {year} г.", bold=True, border=False)


        xlsx.merge(ws, "A9:C9", "Предоставляют:", bold=True, align="left")
        xlsx.cell(ws, "D9", "Сроки предоставления", bold=True)
        xlsx.merge(ws, "E9:F9", "Форма N 2-ТП (отходы)", bold=True)
        xlsx.merge(ws, "A10:C10", _RESPONDENTS, align="left", size=9)
        xlsx.cell(ws, "D10", "")
        xlsx.merge(ws, "E10:F11", "Приказ Росстата:\nОб утверждении формы\n"
                   "от 06.11.2025 N 614\nО внесении изменений (при наличии)\n"
                   "от ______ N ___\nот ______ N ___", size=9, align="left")
        xlsx.merge(ws, "A11:C11", "- территориальному органу Росприроднадзора в "
                   "субъекте Российской Федерации", align="left", size=9)
        xlsx.cell(ws, "D11", "1 февраля после отчетного периода", size=9)
        xlsx.merge(ws, "A12:C12", "- Росприроднадзору", align="left", size=9)
        xlsx.cell(ws, "D12", "15 марта после отчетного периода", size=9)
        xlsx.merge(ws, "E12:F12", "Годовая", bold=True)
        xlsx.heights(ws, {3: 40, 4: 40, 6: 24, 7: 24, 10: 96, 11: 30})

        xlsx.cell(ws, "A14", "Наименование отчитывающейся организации:",
                  border=False, align="left")
        xlsx.merge(ws, "B14:F14", o.name, border=False, align="left")
        xlsx.cell(ws, "A15", "Почтовый адрес:", border=False, align="left")
        xlsx.merge(ws, "B15:F15", o.address, border=False, align="left")

        head = ["Код Формы по ОКУД",
                "Код отчитывающейся организации (индивидуального предпринимателя) "
                "по ОКПО (для обособленного подразделения и головного "
                "подразделения юридического лица - идентификационный номер)",
                "Код вида деятельности по ОКВЭД", "Код территории по ОКТМО",
                "ИНН", "ОГРН (ОГРНИП)"]
        okved1 = next((c.strip() for c in (o.okved or "").replace(";", ",").split(",")
                       if c.strip()), "")
        vals = ["0609013", o.okpo, okved1, self._title_oktmo(), o.inn, o.ogrn]
        for i, (h, v) in enumerate(zip(head, vals)):
            col = chr(65 + i)
            xlsx.cell(ws, f"{col}17", h, bold=True, fill=True, size=8)
            xlsx.cell(ws, f"{col}18", i + 1, italic=True, size=9)
            xlsx.cell(ws, f"{col}19", v or "")
        xlsx.heights(ws, {17: 96})
        reasons = self.draft_reasons()
        if reasons:
            xlsx.merge(ws, "A21:F21", "ЧЕРНОВИК — не для подачи: " + "; ".join(reasons),
                       border=False, align="left", bold=True)

    def _row_values(self, w) -> list[float]:
        """29 граф Раздела I для одного отхода (индекс 0 = графа 1); точность
        массы — по классу строки (_mass_class)."""
        hc = _mass_class(w)
        rc = lambda v: _round_class(v, hc)
        st, bu, _ = _placed(w)
        g = [0.0] * 29

        g[0] = rc(D(w.accumulated_start) + D(w.accumulated_start_nakopl))
        g[1] = rc(w.generated)
        g[2] = rc(w.received)
        g[8] = rc(w.processed)
        g[9] = rc(w.used)
        g[12] = rc(w.neutralized)


        g[13] = rc(self._g14(w))
        g[14] = rc(w.transferred_processing)
        g[16] = rc(w.transferred_util)
        g[18] = rc(w.transferred_neutral)
        g[20] = rc(w.transferred_storage)
        g[22] = rc(w.transferred_burial)
        g[26] = rc(st)
        g[27] = rc(bu)
        g[28] = rc(_end_stock(w))
        return g



    _S1_DEPTH = 3
    _S1_FIRST_ROW = 6

    def _page2(self, wb):
        from openpyxl.utils import get_column_letter
        ws = wb.create_sheet("стр.2")


        xlsx.merge(ws, "A1:AG1", _S1_TITLE, bold=True, border=False)
        _service_header(ws, 2, self._S1_DEPTH)
        _header_tree(ws, 2, 5, _G29, self._S1_DEPTH)
        cols = [get_column_letter(5 + i) for i in range(29)]


        r = self._S1_FIRST_ROW
        for row_no, w in enumerate(self._sorted_wastes(), start=1):
            g = self._row_values(w)
            xlsx.cell(ws, f"A{r}", row_no)
            xlsx.cell(ws, f"B{r}", w.name, align="left")


            xlsx.cell(ws, f"C{r}", _fkko.fmt(w.fkko_code))
            xlsx.cell(ws, f"D{r}", w.hazard_class)
            for c, v in zip(cols, g):
                xlsx.cell(ws, f"{c}{r}", v)
            r += 1
        xlsx.widths(ws, {"A": 5, "B": 28, "C": 13, "D": 7,
                         **{c: 10 for c in cols}})
        xlsx.heights(ws, {2: 60, 3: 48, 4: 60})

    def _page3(self, wb):
        """стр.3 — Раздел II (регоператоры ТКО) + Раздел III (объекты размещения)
        + подпись. Разделы II/III — из ctx.extra."""
        from openpyxl.utils import get_column_letter
        ws = wb.create_sheet("стр.3")
        o = self.ctx.organization
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}




        xlsx.widths(ws, {"A": 25, "B": 62, "C": 25, "D": 9,
                         **{get_column_letter(5 + i): 11 for i in range(12)}})




        xlsx.merge(ws, "A1:P2", _S2_TITLE, bold=True, border=False)
        tko_ops = e.get("tko_operators", [])
        r = 3
        for start, end in _S2_SPLITS:
            if start > 1:
                xlsx.merge(ws, f"A{r}:D{r}", "продолжение раздела II",
                           border=False, italic=True, align="left")
                r += 1
            sub = [(num, path) for num, path in _G29_II if start <= num <= end]
            depth = max(len(p) for _, p in sub)
            _service_header(ws, r, depth)
            _header_tree(ws, r, 5, sub, depth)
            xlsx.heights(ws, {rr: 48 for rr in range(r, r + depth)})
            r += depth + 1
            for idx, op in enumerate(tko_ops, start=1):
                xlsx.cell(ws, f"A{r}", idx)
                xlsx.cell(ws, f"B{r}", op.get("name", ""), align="left")
                xlsx.cell(ws, f"C{r}", _fkko.fmt(op.get("fkko", "")))
                xlsx.cell(ws, f"D{r}", op.get("hazard_class", ""))
                for i, num in enumerate(range(start, end + 1)):
                    xlsx.cell(ws, f"{get_column_letter(5 + i)}{r}",
                              _s2_val(op, num))
                r += 1
        if not tko_ops:
            xlsx.merge(ws, f"A{r}:P{r}", _S2_NOTE, border=False, italic=True,
                       align="left")
            xlsx.heights(ws, {r: 44})
            r += 1


        r += 1
        self._s3_row = r
        xlsx.merge(ws, f"A{r}:C{r}", "Раздел III. Сведения об эксплуатируемых "
                   "объектах размещения отходов", bold=True, border=False)
        r += 1
        xlsx.header_row(ws, r, ["N строки", "Наименование показателя", "Фактически"])
        r += 1
        s3 = e.get("disposal_objects_s3", {}) or {}
        for num, label in _S3_ROWS:
            value = s3.get(str(num), s3.get(num, ""))
            xlsx.data_row(ws, r, [num, label, value if value not in (None, "") else "-"])
            r += 1

        r += 2
        self._sign_row = r
        xlsx.merge(ws, f"A{r}:C{r}", _SIGN_TITLE, border=False, align="left", size=9)
        xlsx.heights(ws, {r: 48})



        xlsx.cell(ws, f"A{r+2}", self._official(), border=False)

        xlsx.cell(ws, f"B{r+2}", self._signer_fio(), border=False)
        xlsx.cell(ws, f"C{r+2}", "", border=False)
        xlsx.cell(ws, f"A{r+3}", "(должность)", border=False, italic=True, size=8)
        xlsx.cell(ws, f"B{r+3}", "(Ф.И.О.)", border=False, italic=True, size=8)
        xlsx.cell(ws, f"C{r+3}", "(подпись)", border=False, italic=True, size=8)
        xlsx.cell(ws, f"A{r+4}", o.phone or "", border=False)
        xlsx.cell(ws, f"B{r+4}", o.email or "", border=False)
        xlsx.cell(ws, f"C{r+4}", "«____» __________ 20___ г.", border=False)
        xlsx.cell(ws, f"A{r+5}", "(номер контактного телефона)", border=False,
                  italic=True, size=8)
        xlsx.cell(ws, f"B{r+5}", "(e-mail)", border=False, italic=True, size=8)
        xlsx.cell(ws, f"C{r+5}", "(дата составления документа)", border=False,
                  italic=True, size=8)


        ws.print_area = [f"A1:P{self._s3_row - 2}", f"A{self._s3_row}:C{r + 5}"]
