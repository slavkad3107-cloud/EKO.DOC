"""Паспорт отходов I–IV классов опасности — типовая форма (приложение № 2).

Две редакции формы, выбираются по дате утверждения паспорта:
  * до 01.09.2026 — приказ Минприроды России от 08.12.2020 № 1026
    (воспроизведена по принятым паспортам заказчика З, 2025);
  * с 01.09.2026 — приказ Минприроды России от 15.05.2026 № 286
    (рег. Минюст 02.06.2026 № 86840; п. 2 — № 1026 утратил силу, п. 3 —
    действует с 01.09.2026 по 01.09.2032). Формулировки строк — дословно
    по приложению № 2 к № 286 (consultant.ru, cons_doc_LAW_535862).

Лист 1 — гриф (слово грифа — настройка passport_approval_word, без неё по
редакции формы: № 1026 — «УТВЕРЖДЕНО», как паспорта эталона по этой форме,
№ 286 — «УТВЕРЖДАЮ» типовой формы; В-006 п. 20, ЗА-44) + таблица «Сведения
об отходах», затем таблица «Сведения о лице, которое образовало отходы».

Данные берутся из ReportContext:
  * ctx.wastes — перечень отходов (код ФККО, наименование, класс опасности);
  * ctx.extra['waste_details'][<код>] — состав и реквизиты отхода (ручной ввод);
  * ctx.extra['lab_results'] — протокол СОСТАВА именно этого отхода
    (waste_refdata.protocol_matches_waste: вид КХА/морфология и объект —
    отход, а не воздух/вода/почва);
  * ctx.extra['waste_passports'] — то же, но из ИИ-разбора приложенных паспортов
    и ООС/ПНООЛР (fallback, если waste_details не заполнен);
  * происхождение — waste_refdata.origin_for (эталоны ПОО → группа ФККО),
    адрес места образования — waste_refdata.site_address_for (объект НВОС).

Замечания эколога 07.09.2026 (закрыты здесь): состав только в % (мг/кг → %),
«Происхождение…» не плейсхолдер, а формулировка из справочника; адрес
площадки обязателен.

Замечание эколога 08.09.2026: строки «Прочие компоненты (неидентифицированные)»
в паспорте недопустимы — состав берётся из ТАБЛИЦЫ протокола (детерминированный
разбор parsers/protocol_tables, записи lab_results с method == "table" главнее
ИИ-строк), сумма 99–101 % приводится к 100; если состав распознан не полностью,
он печатается КАК ЕСТЬ с пометкой «[состав распознан не полностью: N % —
проверьте протокол № … лист …]» и попадает в gaps, ничего не дописывается.
Составы, которые прежние версии сохранили в waste_details со своими «Прочими»,
вычищаются (waste_refdata.strip_synthetic) и перечитываются из протокола.

Паспорт оформляется только на отходы I–IV класса: для V класса он не нужен —
требуется подтверждение отнесения к V классу (протокол биотестирования).

Сверено 22.08.2026 со ВСЕМИ паспортами из «Формы/Разработка/ПОО» (заказчик З:
ТБО, банки ЛКМ, осадки мойки, раствор, теплоизоляция): состав паспорта — это
результаты протокола КХА/морфологии лаборатории Л (протокол № N, аттестат
аккредитации, МИ лаборатории), сам протокол
подшит к паспорту, дата в грифе заполнена («28» февраля 2025 г.), способ
определения — «количественный морфологический анализ отхода». Поэтому:
  * дата утверждения печатается в грифе, если известна;
  * реквизиты протокола и лаборатории (extra['waste_details'][код]
    ['protocol'] = {number, date, lab, lab_attestation, method_doc} либо
    extra['lab_results'] вида {kind: "КХА", protocol_no, date, lab, object,
    substances}) печатаются третьим листом «Основание…» — у типовой формы
    строки для них нет, а в принятых паспортах протокол приложен;
  * состав без ручного ввода берётся из extra['lab_results'] (substances →
    компоненты), как из протокола;
  * для V класса generate_v_class() делает справку об отнесении к V классу
    по акту/протоколу биотестирования (в ПОО: акт отбора проб на биотест V
    класса и протоколы — 3 пробы лаборатории Л, цель «подтверждение V класса»).
"""
from __future__ import annotations

import datetime as _dt
import re as _re_mod
from pathlib import Path

from ecodoc.core.models import Organization, ReportContext, WasteFlow
from ecodoc.core import site_profile as SP
from ecodoc.core.waste_agg import norm_fkko

_AGG = "агрегатное состояние и физическая форма"
# ключ агрегатного состояния в waste_details: новый — aggregate_state (как в
# WasteFlow и записях waste_passports; ТАБЛ §7.5, план О11), старый
# кириллический _AGG только читается (базы прежних версий), пишется новый
AGG_KEY = "aggregate_state"


def agg_state_of(d: dict | None) -> str:
    """Агрегатное состояние из записи waste_details / сведений _details:
    новый ключ aggregate_state, затем старый «агрегатное состояние и
    физическая форма»; пусто — если нет ни того, ни другого."""
    if not isinstance(d, dict):
        return ""
    return (str(d.get(AGG_KEY) or "").strip()
            or str(d.get(_AGG) or "").strip())


# строка состава, когда протокола ещё нет: не плейсхолдер «‹…›», а указание,
# откуда состав должен взяться (замечание эколога 07.09.2026)
_NO_COMP_ROW = ("состав определяется по протоколу КХА / морфологического "
                "анализа аккредитованной лаборатории (протокол не приложен)")
_TITLE = "ПАСПОРТ ОТХОДОВ I - IV КЛАССОВ ОПАСНОСТИ,"

# Дата смены формы: п. 3 приказа № 286 — «вступает в силу с 1 сентября
# 2026 г.», п. 2 — № 1026 признан утратившим силу. Паспорт, утверждаемый
# с этой даты, оформляется уже по новой типовой форме.
SWITCH_DATE = _dt.date(2026, 9, 1)
FORM_1026 = "1026"
FORM_286 = "286"

# ── формулировки по редакциям: ключ → {форма: текст}. Тексты взяты дословно
# из приложений № 2 к приказам (№ 1026 сверен с эталонами заказчика З,
# № 286 — с consultant.ru); менять «для красоты» нельзя ──
_TEXT = {
    # подзаголовок: в № 286 «федеральный» со строчной
    "subtitle": {
        FORM_1026: "включенных в Федеральный классификационный каталог отходов",
        FORM_286: "включенных в федеральный классификационный каталог отходов",
    },
    # под датой в грифе: «М.П.» (№ 1026) против «место печати» (№ 286)
    "seal": {FORM_1026: "М.П.", FORM_286: "место печати"},
    "name": {
        FORM_1026: "Наименование вида отходов по ФККО",
        FORM_286: "Наименование вида отходов по федеральному классификационному "
                  "каталогу отходов (далее - ФККО)",
    },
    "origin": {
        FORM_1026: ("Происхождение отходов (указывается наименование "
                    "технологического процесса, в результате которого "
                    "образовался отход, или процесса, в результате которого "
                    "товар (продукция) утратил свои потребительские свойства, "
                    "с указанием наименования исходного товара)"),
        FORM_286: ("Происхождение и условия образования отходов (указывается "
                   "наименование технологического процесса, в результате "
                   "которого образовался отход, или процесса, в результате "
                   "которого товар (продукция) утратил (утратила) свои "
                   "потребительские свойства, с указанием наименования "
                   "исходного товара)"),
    },
    "method": {
        FORM_1026: ("Способ определения химического и (или) компонентного "
                    "состава вида отходов (указывается согласно документации "
                    "и (или) с использованием количественного химического "
                    "анализа)"),
        FORM_286: ("Способ определения химического и (или) компонентного "
                   "состава вида отходов (указывается согласно "
                   "технологическим регламентам, техническим условиям, "
                   "стандартам, руководствам по эксплуатации, проектной "
                   "документации и (или) с использованием количественного "
                   "химического анализа)"),
    },
    # «Сведения о лице»: в № 286 полное и сокращённое наименования — одной
    # строкой, ИНН — «Идентификационный», адреса переименованы
    "person": {
        FORM_1026: ("Фамилия, имя, отчество (при наличии) индивидуального "
                    "предпринимателя или полное наименование юридического лица"),
        FORM_286: ("Фамилия, имя, отчество (при наличии) индивидуального "
                   "предпринимателя или полное и (или) сокращенное "
                   "наименования юридического лица"),
    },
    "inn": {
        FORM_1026: "Индивидуальный номер налогоплательщика (ИНН)",
        FORM_286: "Идентификационный номер налогоплательщика (ИНН)",
    },
    "location": {
        FORM_1026: "Место нахождения",
        FORM_286: ("Адрес регистрации индивидуального предпринимателя по месту "
                   "жительства или адрес юридического лица в пределах места "
                   "нахождения юридического лица"),
    },
    "site": {
        FORM_1026: "Адрес (адреса) фактического осуществления деятельности",
        FORM_286: "Адрес (адреса) места (мест) образования отходов",
    },
}

_L_COMP = ("Химический и (или) компонентный состав (указывается в порядке "
           "убывания содержания компонентов)")
_L_HAZARD = ("Класс опасности по степени негативного воздействия на "
             "окружающую среду")
# шапка грифа по типовой форме № 286 (в № 1026 подставляется должность
# подписанта — так оформлены принятые паспорта заказчика З)
_L_HEAD_286 = "Руководитель юридического лица (индивидуальный предприниматель)"

_DEFAULT_METHOD = "количественный химический анализ отхода"

# Агрегатное состояние и физическая форма по 9–10-му знакам кода ФККО.
# Источник: структура кода ФККО (приказ Росприроднадзора от 22.05.2017 № 242,
# вводная часть; та же кодировка — Порядок ведения государственного кадастра
# отходов). Значения «как в каталоге» — так их печатают принятые паспорта
# (эталон: «…39 4» → «Прочие дисперсные системы», «…21 4» → «Кусковая форма»).
AGG_STATE_BY_CODE = {
    "00": "Не требует определения агрегатного состояния и физической формы",
    "10": "Жидкое",
    "20": "Твердое",
    "21": "Кусковая форма",
    "22": "Стружка",
    "23": "Волокно",
    "29": "Прочие формы твердых веществ",
    "30": "Дисперсные системы",
    "31": "Жидкое в жидком (эмульсия)",
    "32": "Твердое в жидком (суспензия)",
    "33": "Твердое в жидком (паста)",
    "39": "Прочие дисперсные системы",
    "40": "Твердые сыпучие материалы",
    "41": "Порошок",
    "42": "Пыль",
    "43": "Опилки",
    "49": "Прочие сыпучие материалы",
    "50": "Изделия из твердых материалов, за исключением волокон",
    "51": "Изделие из одного материала",
    "52": "Изделия из нескольких материалов",
    "53": "Изделия, содержащие жидкость",
    "54": "Изделия, содержащие газ",
    "60": "Изделия из волокон",
    "61": "Изделие из одного волокна",
    "62": "Изделия из нескольких волокон",
    "70": "Смеси твердых материалов и изделий",
    "71": "Смесь твердых материалов (включая волокна)",
    "72": "Смесь твердых материалов (включая волокна) и изделий",
}


def aggregate_state(fkko_code: str) -> str:
    """Агрегатное состояние по 9–10-му знакам 11-значного кода ФККО.

    Пустая строка — если код неполный или пара знаков не из таблицы:
    выдумывать значение нельзя, пусть в документе останется плейсхолдер.
    """
    from ecodoc.core.waste_agg import norm_fkko

    code = norm_fkko(fkko_code or "")
    if len(code) != 11:
        return ""
    return AGG_STATE_BY_CODE.get(code[8:10], "")


def form_for(approved_date: _dt.date | None = None, extra: dict | None = None) -> str:
    """Какая редакция формы действует на дату утверждения паспорта.

    Настройка площадки extra['passport_form'] («1026» / «286») главнее даты
    (СР-ПАСП № 4, В-006 п. 2: эталон объекта А сделан по № 1026 уже в
    сентябре 2026 — выбор за пользователем); без настройки — по дате
    утверждения (approved_date / extra['passport_approved_date']); совсем без
    даты — по сегодняшней (form_source говорит, откуда взята редакция)."""
    setting = str((extra or {}).get("passport_form") or "").strip() if isinstance(extra, dict) else ""
    digits = "".join(ch for ch in setting if ch.isdigit())
    if digits in (FORM_1026, FORM_286):
        return digits
    from ecodoc.core import refdata
    day = approved_date or _parse_date((extra or {}).get("passport_approved_date")
                                       if isinstance(extra, dict) else None) \
        or refdata.today()                     # «сегодня» программы
    return FORM_286 if day >= SWITCH_DATE else FORM_1026


def form_source(approved_date, extra: dict | None) -> str:
    """Откуда редакция формы: «setting» (extra.passport_form), «date» (дата
    утверждения) или «today» (ничего не задано — по сегодняшней дате,
    пробел в gaps)."""
    setting = str((extra or {}).get("passport_form") or "") if isinstance(extra, dict) else ""
    if "".join(ch for ch in setting if ch.isdigit()) in (FORM_1026, FORM_286):
        return "setting"
    if approved_date or (isinstance(extra, dict)
                         and _parse_date(extra.get("passport_approved_date"))):
        return "date"
    return "today"


def _parse_date(value) -> _dt.date | None:
    """Дата из параметра/поля: date, datetime или строка ДД.ММ.ГГГГ / ГГГГ-ММ-ДД."""
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if isinstance(value, str) and value.strip():
        for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
            try:
                return _dt.datetime.strptime(value.strip(), fmt).date()
            except ValueError:
                continue
    return None


_MORPH_WORDS = ("бумага", "картон", "полиэтилен", "полипропилен", "полистирол",
                "полиэтилентерефталат", "текстиль", "ткань", "древесина",
                "стекло", "металл", "резина", "пищевые", "пластик", "пластмасс",
                "волокно", "раствор", "бетон", "кирпич", "керамика", "прочее",
                "прочие", "лакокрасочные", "фольга", "тара", "минеральное",
                # протоколы лаборатории Л объекта А (СР-ПАСП № 9, СР-СОСТ D8)
                "линолеум", "штукатур", "рубероид", "битум", "стекловолокно",
                "пенополистирол", "поливинилхлорид", "материалы", "влаг")

_METHOD_MORPH = "количественный морфологический анализ отхода"
# обе методики в одном протоколе (осадок: М-27-2023 + ПНД Ф 16.1:2.2:2.3:3.58-08)
_METHOD_BOTH = "морфологический и количественный химический анализ отхода"
# способ определения по МИ протокола (waste_refdata.analysis_kind_by_mi)
_METHOD_BY_KIND = {"morph": _METHOD_MORPH, "kha": _DEFAULT_METHOD, "both": _METHOD_BOTH}
_METHOD_OOS = ("согласно проектной документации (раздел ООС / ПНООЛР) — до "
               "получения протокола аккредитованной лаборатории")

# полоса сходства со словарём, в которой прочитанное имя «похоже на»
# словарное, но не узнано (canonical_component для чистой кириллицы берёт
# ≥ 0,85): «Лнножум» ↔ «Линолеум» ≈ 0,6, «Масоопа ОЛЕ ИЛаг» ↔ «Массовая доля
# влаги» ≈ 0,65 — подсказка «похоже на …» в gaps (ревью зоны P № 1)
_SIMILAR_BAND = (0.55, 0.85)


def _stems5(text) -> set[str]:
    import re as _re
    return {w[:5] for w in _re.findall(r"[а-яё]{4,}", str(text or "").lower().replace("ё", "е"))}


def name_in_waste(name, waste_name) -> bool:
    """Компонент назван тем же словом, что и отход: «Линолеум» ∈ «Отходы
    линолеума незагрязненные», «Материалы штукатурные» ∈ «Отходы штукатурки
    затвердевшей» (основы 5 букв)."""
    return bool(_stems5(name) & _stems5(waste_name))


def component_name_status(name, waste_name: str = "", single: bool = False) -> tuple[bool, str]:
    """Имя компонента из ПРОТОКОЛА узнано? → (узнано, подсказка).

    Узнано: словарное (canonical_component), то же слово, что в наименовании
    отхода (name_in_waste), либо словарь имён зоны состава
    (waste_composition.name_recognized: компоненты, Wi, аналиты КХА, общие
    слова; OCR-признаки без словарного совпадения — не узнано). Чисто
    кириллический OCR-мусор без латиницы и обрывков («Лнножум», «Масоопа ОЛЕ
    ИЛаг») has_ocr_signs не видит, а canonical_component даёт сходство 0,6–0,7
    ниже порога — потому прежний пробел «не распознано по словарю» не ставился
    и мусор уходил в готовый паспорт (ревью зоны P № 1). single — единственный
    компонент на 100 %: он должен быть назван как сам отход либо по словарю."""
    from ecodoc.core import waste_refdata as R

    nm = str(name or "").strip()
    if not nm:
        return True, ""
    canon, ratio = R.similar_component(nm)
    hint = (f"похоже на «{canon}»" if canon and _SIMILAR_BAND[0] <= ratio < _SIMILAR_BAND[1]
            else "")
    if R.canonical_component(nm):
        return True, ""
    if name_in_waste(nm, waste_name):
        return True, ""
    if R.has_ocr_signs(nm):
        return False, hint
    known = False
    try:
        from ecodoc.development.waste_composition import name_recognized
        known = bool(name_recognized(nm))
    except Exception:
        # запасной словарь: компоненты, Wi, аналиты КХА
        key = R._name_key(nm)
        known = (key in R._ANALYTE_NAMES or key.replace(" ", "") in R._ANALYTE_NAMES
                 or R.wi_for(nm)[0] is not None)
    if not known:
        return False, hint
    if single:
        # 100 % одного компонента — это сам материал отхода: имя не из словаря
        # и не из наименования отхода — сверить (линолеум ∈ «Отходы линолеума»)
        return False, hint or "единственный компонент (100 %) не назван как отход"
    return True, ""


def _passport_record(extra: dict, code: str) -> dict:
    for p in extra.get("waste_passports") or []:
        if (code and isinstance(p, dict)
                and norm_fkko(str(p.get("fkko") or "")) == code):
            return p
    return {}


_PROGRAM_SOURCES = ("protocol", "passport", "oos", "pnoolr", "table", "generated",
                    "inventory_waste", "protocol_kha", "scan")
# виды протоколов, из которых берётся состав (КХА / морфология / компонентный)
_COMP_KINDS = ("КХА", "хим", "морф", "состав", "компонент")


def protocol_label(lab: dict) -> str:
    """«протокол № N.26-1-Отх от ДД.ММ.ГГГГ (файл.pdf (лист 2))»."""
    return " ".join(x for x in (
        "протокол", f"№ {lab.get('protocol_no')}" if lab.get("protocol_no") else "",
        f"от {lab.get('date')}" if lab.get("date") else "",
        f"({lab.get('_src')})" if lab.get("_src") else "") if x)


# ─────────────── номер протокола прочитан нечётко (Х-239 → П4-7, Х-279) ───────────────

# Пометка у номера записи протокола с сомнением в номере (lab_results
# ocr_no_unsure: номер пробы прочитан с OCR-двойником «Ю», а акт приёмки проб
# той же записи называет другой номер, — protocol_tables, Х-239). Ровно эту
# фразу ищет чекер (tools/check_txs.py, Х-290 п. 1): номер серии с буквой
# вместо номера пробы допустим только в ЧЕРНОВИК_ с этой пометкой.
UNSURE_NO_MARK = "номер протокола прочитан нечётко — сверьте с протоколом"


def unsure_protocol_no(lab: dict | None) -> str:
    """Номер записи протокола с сомнением в номере (ocr_no_unsure) — как
    прочитан OCR: protocol_no_raw, иначе protocol_no. Пусто — сомнения нет
    (номер печатается как обычно)."""
    if not isinstance(lab, dict) or not lab.get("ocr_no_unsure"):
        return ""
    return str(lab.get("protocol_no_raw") or lab.get("protocol_no") or "").strip()


def unsure_no_reason(lab: dict | None, what: str = "") -> str:
    """Причина черновика (паспорт, справка состава, справка о V классе) для
    записи протокола с сомнением в номере (ocr_no_unsure, П4-7 / Х-279):
    «номер протокола прочитан нечётко — сверьте с протоколом (OCR: № N.26-
    Ю-Отх; акт приёмки проб — № N.26-11 от ДД.ММ.ГГГГ)»; what — чей
    протокол («протокол морфологии»). Пусто — сомнения нет."""
    if not isinstance(lab, dict) or not lab.get("ocr_no_unsure"):
        return ""
    raw = unsure_protocol_no(lab)
    act = str(lab.get("sample_act") or "").strip()
    act_date = str(lab.get("sample_act_date") or "").strip()
    if act and not act.startswith("№"):
        act = f"№ {act}"
    if act and act_date and act_date not in act:
        act = f"{act} от {act_date}"
    why = [x for x in (f"OCR: № {raw}" if raw else "",
                       f"акт приёмки проб — {act}" if act else "") if x]
    return ((f"{what}: " if what else "") + UNSURE_NO_MARK
            + (f" ({'; '.join(why)})" if why else ""))


def protocol_ref(lab: dict | None) -> str:
    """«№ N.26-9-Отх от ДД.ММ.ГГГГ» — номер и дата записи протокола для
    тела документа; у записи с сомнением в номере (ocr_no_unsure) — номер как
    прочитан (protocol_no_raw) с пометкой: «№ N.26-Ю-Отх от ДД.ММ.ГГГГ
    [номер протокола прочитан нечётко — сверьте с протоколом]» (документ по
    такой записи — только ЧЕРНОВИК_)."""
    if not isinstance(lab, dict):
        return ""
    no = unsure_protocol_no(lab) or str(lab.get("protocol_no") or "").strip()
    ref = " ".join(x for x in (f"№ {no}" if no else "",
                               f"от {lab.get('date')}" if lab.get("date") else "") if x)
    if lab.get("ocr_no_unsure"):
        ref = (ref + " " if ref else "") + f"[{UNSURE_NO_MARK}]"
    return ref


# ─────────────── чей протокол: свой / не подтверждён / другого лица ───────────────

def protocol_owner(ctx: ReportContext, lab: dict | None,
                   owners: dict[str, set[str]] | None = None) -> int:
    """Чей протокол для документов: 0 — своего заказчика, 1 — заказчик не
    подтверждён, 2 — другого лица (В-006 п. 22).

    Сначала заказчик самой записи (waste_refdata.customer_rank: ИНН, иначе
    наименование с допуском OCR). Запись, у которой заказчик не прочитан
    вовсе (ни имени, ни ИНН — биотест «-ТОтх», ИИ-запись листа), решается по
    файлу-источнику: в сшивке лаборатории («…Л для ООО «Наша».pdf»)
    все протоколы одного заказчика, так что составы того же файла с ИНН
    говорят и за неё (так же — биотест справки о V классе и
    waste_inventory.protocol_owner). Заказчик прочитан, но не подтверждён
    (без ИНН лишь похож на нашу организацию, ИНН прочитан при карточке без
    ИНН) — файл не решает: 1. Ранг 1 — сомнение: документ по такому
    протоколу — только ЧЕРНОВИК_ с причиной (ЗА-20, К1: протокол без
    заказчика шёл в готовый паспорт, справку и расчёт класса молча).

    Файл, в котором кроме протоколов с нашим ИНН есть и протокол с ИНН
    другого лица, решает так же, как файл одного заказчика: своя (0). Это
    обычная сшивка лаборатории с посредником — «…посредник П для заказчика
    З.pdf», где на части листов заказчиком стоит посредник (снимок объекта
    А: два листа); правило «такой файл не
    решает» одной записью посредника переводило в ЧЕРНОВИК_ все документы
    объекта по записям «своим по файлу» (ревью ЗБ-69: 7 справок о V классе
    из 7), а инвентаризация отходов (waste_inventory.protocol_owner — то же
    правило «наш ИНН есть в файле») считала те же записи своими. Запись,
    принятая своей по файлу, идёт в документы не молча: owner_by_file_note
    → пробел, в нём названы и протоколы другого заказчика из того же файла."""
    from ecodoc.core import waste_refdata as R

    if not isinstance(lab, dict):
        return 1
    rank = R.customer_rank(lab, ctx.organization)
    if rank != 1:
        return rank
    if str(lab.get("customer") or "").strip() or _re_mod.sub(r"\D", "", str(lab.get("customer_inn") or "")):
        return 1
    try:
        from ecodoc.parsers.protocol_tables import src_file
        f = src_file(lab.get("_src"))
    except Exception:
        f = ""
    if not f:
        return 1
    if owners is None:
        extra = ctx.extra if isinstance(ctx.extra, dict) else {}
        owners = _file_customers(extra)
    inns = {_re_mod.sub(r"\D", "", str(i)) for i in owners.get(f, set())} - {""}
    our = _re_mod.sub(r"\D", "", str(getattr(ctx.organization, "inn", "") or ""))
    if inns and our:
        return 0 if our in inns else 2
    return 1


_OTHER_CUSTOMERS_SHOWN = 3      # протоколов другого заказчика в пометке — не больше


def _other_customers_in_file(ctx: ReportContext, f: str) -> list[tuple[str, list[str]]]:
    """Протоколы файла-источника f, заказчик которых прочитан с ИНН не нашей
    организации: [(«ООО «Посредник» (ИНН NNNNNNNNNN)», [«№ N.26-1-Отх (лист
    2)», …])] — по заказчикам (по ИНН), у каждого его записи с листами.
    Пусто — в файле только протоколы с нашим ИНН и без заказчика."""
    from ecodoc.core import waste_refdata as R
    from ecodoc.parsers.protocol_tables import src_file

    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    our = _re_mod.sub(r"\D", "", str(getattr(ctx.organization, "inn", "") or ""))
    by_inn: dict[str, dict] = {}
    for l in extra.get("lab_results") or []:
        if not isinstance(l, dict) or not f or src_file(l.get("_src")) != f:
            continue
        inn = _re_mod.sub(r"\D", "", str(l.get("customer_inn") or ""))
        if not inn or inn == our:
            continue
        rec = by_inn.setdefault(inn, {"label": "", "refs": []})
        if not rec["label"] and str(l.get("customer") or "").strip():
            rec["label"] = R.customer_label(l)
        no = str(l.get("protocol_no") or "").strip()
        m = _re_mod.search(r"\((листы?\s[^()]*)\)\s*$", str(l.get("_src") or ""))
        ref = " ".join(x for x in (f"№ {no}" if no else "", f"({m.group(1)})" if m else "") if x)
        if ref and ref not in rec["refs"]:
            rec["refs"].append(ref)
    return [(by_inn[inn]["label"] or f"ИНН {inn}", by_inn[inn]["refs"]) for inn in sorted(by_inn)]


def owner_by_file_note(ctx: ReportContext, lab: dict | None,
                       owners: dict[str, set[str]] | None = None) -> str:
    """Пометка о записи протокола, принятой своей только по файлу-источнику
    (заказчик на листе не прочитан, protocol_owner == 0 при customer_rank ==
    1): «заказчик протокола № … на листе не прочитан — протокол принят как
    протокол <организация> по файлу-источнику «…» …; сверьте». Пусто —
    заказчик записи прочитан (свой / другое лицо) либо файл не решает.

    Принцип «принято + отклонено + сомнения = пришло» (ЗБ-69): приём ставит
    такой записи сомнение «чей это протокол» (customer_doubt в note и отчёте
    приёма), а документ по ней выходил готовым без единого слова о заказчике.
    Документ остаётся готовым (в сшивке лаборатории все протоколы одного
    заказчика), пометка идёт в пробелы — основание решения видно. Если в том
    же файле есть и протокол с ИНН другого лица (посредник в графе заказчика
    либо общий скан двух заказчиков), пометка называет его — кто, № и лист:
    что сверять, видно из одной строки, а правится это одной записью."""
    from ecodoc.core import waste_refdata as R

    if not isinstance(lab, dict) or R.customer_rank(lab, ctx.organization) != 1:
        return ""
    if protocol_owner(ctx, lab, owners) != 0:
        return ""
    try:
        from ecodoc.parsers.protocol_tables import src_file
        f = src_file(lab.get("_src"))
        others = _other_customers_in_file(ctx, f)
    except Exception:
        f, others = "", []
    no = str(lab.get("protocol_no") or "").strip()
    org = ctx.organization
    head = (f"заказчик протокола{' № ' + no if no else ''} на листе не прочитан — протокол "
            f"принят как протокол {org.short_name or org.name or 'нашей организации'} по "
            f"файлу-источнику" + (f" «{f}»" if f else ""))
    if others:
        def one(label: str, refs: list[str]) -> str:
            shown = refs[:_OTHER_CUSTOMERS_SHOWN]
            more = len(refs) - len(shown)
            return label + (": " + ", ".join(shown) + (f" и ещё {more}" if more else "")
                            if shown else "")

        many = len(others) > 1 or len(others[0][1]) > 1
        return (head + " (в том же файле есть протоколы с ИНН организации, но есть и "
                + ("протоколы " if many else "протокол ")
                + ("других заказчиков" if len(others) > 1 else "другого заказчика") + " — "
                + "; ".join(one(*o) for o in others) + "); сверьте с протоколом, чей он")
    return head + " (в том же файле — только протоколы с ИНН организации); сверьте с протоколом"


def foreign_label(ctx: ReportContext, lab: dict) -> str:
    """«ООО «Другое лицо» (ИНН NNNNNNNNNN)» — чей протокол другого лица: из
    самой записи, иначе заказчики составов того же файла-источника (у
    биотеста и ИИ-записи без заказчика)."""
    from ecodoc.core import waste_refdata as R

    who = R.customer_label(lab) if isinstance(lab, dict) else ""
    if who:
        return who
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    return _file_customer_label(extra, lab) or "заказчик не наша организация"


def protocol_doubt(ctx: ReportContext, lab: dict) -> str:
    """Сомнение «чей это протокол» для записи с protocol_owner == 1 — текст
    waste_refdata.customer_doubt (один на отчёт приёма, паспорт, справку
    состава, расчёт класса; ЗА-20); карточка организации пуста — сравнить
    не с чем, так и сказано."""
    from ecodoc.core import waste_refdata as R

    if not isinstance(lab, dict):
        return ""
    doubt = R.customer_doubt(lab, ctx.organization)
    if doubt:
        return doubt
    # номер с сомнением (ocr_no_unsure) — как прочитан, с пометкой; номер,
    # восстановленный программой, без пометки не печатается (H-2)
    no = R.protocol_no_marked(lab)
    return (f"заказчик протокола{' № ' + no if no else ''} не подтверждён — в карточке "
            f"организации нет ни ИНН, ни наименования, сравнить не с чем; проверьте")


# ─────────────── строки протокола, которых быть не может (ЗА-19, ЗА-46) ───────────────

def protocol_rows(lab: dict | None) -> tuple[list[dict], list[dict]]:
    """Строки состава записи протокола → (годные, с величиной, которой быть
    не может). Невозможная величина — больше 100 % в пересчёте («Кирпич
    (бой) 852352000 мг/кг»: OCR склеил «35,2» и «352000», ЗА-19) — в состав
    не идёт, как у приёма после ЗА-19 (protocol_tables.split_impossible по
    единице таблицы; базы до него хранят такую строку в substances);
    строки, которые приём уже отложил (rows_bad), — тоже невозможные."""
    if not isinstance(lab, dict):
        return [], []
    subs = [x for x in (lab.get("substances") or []) if isinstance(x, dict)
            and str(x.get("name") or "").strip()]
    bad = [dict(b) for b in (lab.get("rows_bad") or []) if isinstance(b, dict)]
    try:
        from ecodoc.parsers import protocol_tables as PT
        hint = PT._table_unit(subs, str(lab.get("unit") or "")) \
            if hasattr(PT, "_table_unit") else ""
        good, more = PT.split_impossible(subs, hint)
    except Exception:
        good, more = subs, []
    return good, bad + more


def _rows_word(n: int) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} строка"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} строки"
    return f"{n} строк"


def bad_rows_mark(lab: dict, good: list[dict], bad: list[dict]) -> str:
    """Пометка состава, в протоколе которого есть строки с величиной, которой
    быть не может (ЗА-46): вместо «распознано 85242,1 % (2 строки)» — какая
    строка прочитана неверно и почему, что дают остальные и где сверить.
    Начинается с «состав распознан не полностью» (waste_refdata
    .is_incomplete_note) — документ только ЧЕРНОВИК_."""
    from ecodoc.core import waste_refdata as R

    def one(b: dict) -> str:
        why = str(b.get("reason") or "").strip() or "величина больше 100 %"
        alts = [a for a in (b.get("alts") or []) if isinstance(a, (int, float))]
        if alts:
            why += "; возможно, потеряна запятая: " + " или ".join(
                f"{_fmt_pct(a)} %" for a in alts)
        return f"«{b.get('name') or '?'}» ({why})"

    many = len(bad) > 1
    no = str(lab.get("protocol_no") or "").strip()
    try:
        from ecodoc.parsers.protocol_tables import total_percent
        total = total_percent(good)
    except Exception:
        total = sum(R.parse_value(x.get("value")) or 0.0 for x in good)
    rest = (f"остальные строки дают {_fmt_pct(round(total, 2))} % ({_rows_word(len(good))})"
            if good else "других строк состава нет")
    src = str(lab.get("_src") or "").strip()
    # «файл.pdf (лист 9)» → «файл.pdf, лист 9» — без скобки в скобке
    m = _re_mod.match(r"^(.*?)\s*\((листы?\s[^()]*)\)\s*$", src)
    if m:
        src = f"{m.group(1)}, {m.group(2)}"
    return (f"{R.INCOMPLETE_MARK}: в протоколе{' № ' + no if no else ''} "
            f"{'строки' if many else 'строка'} {', '.join(one(b) for b in bad)} "
            f"{'прочитаны неверно и в состав не включены' if many else 'прочитана неверно и в состав не включена'}"
            f"; {rest} — сверьте с протоколом" + (f" ({src})" if src else ""))


def sum_mismatch_reason(protocol_no: str, comps: list[dict]) -> str:
    """Причина черновика (ПЛ-34, P2-1 шаг 2): сумма строк состава из протокола
    лаборатории в 99–101 %, но не 100 — «сумма состава по протоколу
    № N.26-1-Отх — 100,26 %, не 100 %». Числа в документе — как в
    протоколе (normalize_components(rescale=False)), без пересчёта к 100."""
    from ecodoc.core import waste_refdata as R
    no = str(protocol_no or "").strip()
    return (f"сумма состава по протоколу{' № ' + no if no else ''} — "
            f"{_fmt_pct(R.components_total(comps))} %, не 100 %")


def sum_mismatch_gap(reason: str, src: str = "") -> str:
    """Пробел к причине sum_mismatch_reason: что напечатано и где сверить."""
    src = str(src or "").strip()
    return (f"{reason}: числа напечатаны как в протоколе, без пересчёта к 100 % — "
            f"сверьте с листом «Результат расчёта компонентного состава»"
            + (f" ({src})" if src else "")
            + "; при расхождении введите состав вручную (вкладка ОТХОДЫ); "
              f"документ выпущен как {DRAFT_PREFIX}")


def _details(ctx: ReportContext, w: WasteFlow) -> dict:
    """Сведения об отходе: ручной ввод главнее; затем протокол состава
    отхода (extra.lab_results: таблица протокола главнее ИИ-строк) и
    справочник паспортов (extra.waste_passports); происхождение — из
    справочника ФККО, адрес — площадки. Состав приводится к %
    (waste_refdata.normalize_components); неполный — как есть, с пометкой;
    состав протокола лаборатории с суммой 99–101 %, но не 100, — числами
    протокола, без пересчёта (_sum_mismatch → ЧЕРНОВИК_, ПЛ-34).

    Состав в waste_details, записанный самой программой (composition_source
    protocol/passport/oos/…), — кэш прежней генерации: если в базе есть
    протокол или паспорт, состав перечитывается из них (так вычищаются
    «Прочие компоненты», дописанные прежними версиями)."""
    from ecodoc.core import waste_refdata as R

    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    details = extra.get("waste_details")
    if not isinstance(details, dict):
        details = {}
    code = norm_fkko(w.fkko_code or "")
    # запись отхода не словарём (строка, список — правка context.json руками)
    # — как записи нет, без исключения (ЗА-51; remember_details так же берёт
    # rec = {})
    rec = details.get(w.fkko_code)
    d = dict(rec) if isinstance(rec, dict) else {}
    if not d and code:
        for k, v in details.items():
            if norm_fkko(k) == code and isinstance(v, dict):
                d = dict(v)
                break
    gaps: list[str] = []

    # справочник из ИИ-разбора (паспорта, протоколы, ООС/ПНООЛР)
    p = _passport_record(extra, code)
    p_kind = passport_kind(p) if p else ""
    # протокол состава именно этого отхода (не воздуха/воды/почвы); первыми —
    # протоколы своего заказчика (ИНН организации), чужие — только когда
    # своих нет, с пробелом (СР-СОСТ D1, В-006 п. 22)
    lab = lab_result_for(ctx, w, kinds=_COMP_KINDS)
    # строки с величиной, которой быть не может (> 100 %), в состав не идут
    # — пометка говорит, какая строка и почему (ЗА-46, ЗА-19)
    lab_comps, bad_rows = protocol_rows(lab)
    d["_foreign_protocol"] = ""
    d["_customer_doubt"] = ""
    d["_owner_by_file"] = ""
    d["_code_conflict"] = ""
    d["_bad_rows"] = []
    if lab:
        owner = protocol_owner(ctx, lab)
        if owner == 2:
            d["_foreign_protocol"] = foreign_label(ctx, lab)
            gaps.append(f"протокол № {lab.get('protocol_no') or '?'} выписан на другое "
                        f"лицо — {d['_foreign_protocol']}; нужен протокол для "
                        f"{ctx.organization.short_name or ctx.organization.name}")
        elif owner == 1:
            # заказчик не прочитан / без ИНН лишь похож на нашу организацию и
            # по файлу-источнику не определяется: сомнение в пробелах, состав
            # из такого протокола — только ЧЕРНОВИК_ (draft_reason; ЗА-20, К1)
            d["_customer_doubt"] = protocol_doubt(ctx, lab)
            gaps.append(d["_customer_doubt"])
        else:
            # заказчик на листе не прочитан, протокол принят своим по
            # файлу-источнику — документ готовый, основание — в пробелах (ЗБ-69)
            by_file = owner_by_file_note(ctx, lab)
            if by_file:
                d["_owner_by_file"] = by_file
                gaps.append(by_file)
        # код протокола той же подгруппы ФККО, но другой (ООС 7 23 102 02 39 4
        # ↔ протокол 7 23 101 01 39 4): кандидат с флагом, выбор за пользователем
        # (СР-ПАСП № 3; В-006 п. 3 — показывать конфликт, не решать)
        conflict = R.protocol_code_conflict(lab, w.fkko_code, w.name)
        if conflict:
            d["_code_conflict"] = conflict
            choice = str(d.get("code_choice") or "").strip().lower()
            if choice not in ("protocol", "oos", "project"):
                from ecodoc.core import fkko as _fkko
                gaps.append(f"код в проекте {_fkko.fmt(w.fkko_code)} ≠ код в протоколе "
                            f"№ {lab.get('protocol_no') or '?'} {_fkko.fmt(conflict)} "
                            f"«{R.catalog_name(conflict) or lab.get('object') or ''}» — "
                            f"выберите код (вкладка ОТХОДЫ: сверка отходов / "
                            f"code_choice = protocol|oos)")
    comp_source = ""
    manual = bool(d.get("components")) and (
        str(d.get("composition_source") or "manual") not in _PROGRAM_SOURCES)
    if d.get("components") and not manual:
        # кэш прошлой генерации: годится только если источников больше нет
        cached = R.strip_synthetic(d.get("components") or [])
        if lab_comps or bad_rows or p.get("components") or not cached:
            d.pop("components", None)
        else:
            d["components"] = cached
            d["_comp_kind"] = str(d.get("composition_source") or "passport")
            comp_source = "сведения, сохранённые при прошлой генерации паспорта"
    # приоритет источников состава (замечание эколога 07.09.2026): ручной
    # ввод → протокол состава (таблица > ИИ) → паспорт из скана → ООС/ПНООЛР
    if not d.get("components"):
        if lab_comps or bad_rows:
            # как в принятых паспортах заказчика З: состав = результаты протокола;
            # протокол, все строки которого невозможны, — тоже источник (пустой,
            # с пометкой), а не повод молча взять состав из ООС
            d["components"] = [{"name": x.get("name", ""),
                                "percent": x.get("value", x.get("percent", "")),
                                "unit": x.get("unit", "")} for x in lab_comps]
            comp_source = protocol_label(lab)
            d["_comp_kind"] = "protocol"
            d["_comp_method"] = str(lab.get("method") or "ai")
            d["_bad_rows"] = bad_rows
        elif p.get("components"):
            d["components"] = list(p.get("components") or [])
            comp_source = str(p.get("_src") or "справочник паспортов")
            d["_comp_kind"] = p_kind
    elif manual:
        d["_comp_kind"] = "manual"
        comp_source = "сведения, введённые вручную (вкладка ОТХОДЫ)"
    if p:
        if not d.get("origin") and p.get("origin"):
            d["origin"] = str(p["origin"])
        if not agg_state_of(d) and p.get("aggregate_state"):
            d[AGG_KEY] = str(p["aggregate_state"])
    if lab:
        # «method» у табличных записей — способ разбора («table»), методика
        # измерений лежит в method_doc; у ИИ-записей method = сама методика
        method_doc = str(lab.get("method_doc") or "")
        if not method_doc and str(lab.get("method") or "") != "table":
            method_doc = str(lab.get("method") or "")
        mis = [str(x.get("mi") or "") for x in lab_comps if str(x.get("mi") or "").strip()]
        if mis and not method_doc:
            method_doc = "; ".join(dict.fromkeys(m.strip() for m in mis))
        proto = d.get("protocol") if isinstance(d.get("protocol"), dict) else None
        if not proto or (d.get("_comp_kind") == "protocol"
                         and str(proto.get("number") or "") != str(lab.get("protocol_no") or "")):
            # реквизиты протокола — того, из которого взят состав (кэш прежней
            # генерации мог запомнить чужой протокол серии M при своей серии N)
            d["protocol"] = {
                "number": lab.get("protocol_no", ""), "date": lab.get("date", ""),
                "lab": lab.get("lab", ""),
                "lab_attestation": lab.get("lab_attestation", ""),
                "method_doc": method_doc}
        d["_analysis_kind"] = R.analysis_kind_by_mi(method_doc, lab_comps)
        d["_lab_src"] = str(lab.get("_src") or "")
        d["_lab_pages"] = list(lab.get("pages") or [])
        d["_lab_no"] = str(lab.get("protocol_no") or "")
        d["_lab_sample"] = str(lab.get("sample_id") or lab.get("sample_act") or "")
    # номер протокола прочитан нечётко (ocr_no_unsure, Х-239): состав или
    # реквизиты протокола взяты из такой записи — паспорт только ЧЕРНОВИК_
    # (draft_reason), номер в листе «Основание» — как прочитан, с пометкой
    # (П4-7, Х-279: был чистовик с сырым номером «N.26-Ю-Отх»). Ручной
    # протокол другого номера (вкладка ОТХОДЫ) при ручном составе — не она.
    d["_no_unsure"] = ""
    d["_no_unsure_ref"] = ""
    if lab and lab.get("ocr_no_unsure"):
        proto = d.get("protocol") if isinstance(d.get("protocol"), dict) else {}
        if (d.get("_comp_kind") == "protocol"
                or str(proto.get("number") or "") == str(lab.get("protocol_no") or "")):
            d["_no_unsure"] = unsure_no_reason(lab)
            d["_no_unsure_ref"] = protocol_ref(lab)
            gaps.append(f"{d['_no_unsure']} — документ выпущен как {DRAFT_PREFIX}")
    proto = d.get("protocol")
    if isinstance(proto, dict) and proto:
        # аттестат по маске «РОСС RU.0001.NNXXNN»: OCR-мусор правится по маске
        # («…NNXXNС» → «…NNXXN0»); для одной лаборатории берётся самый полный
        # номер из её записей (СР-ПАСП № 13, СР-СОСТ D12); обрезанный номер без
        # полного двойника остаётся как прочитан и идёт с пометкой «прочитан не
        # полностью» (H-R1). Ручной ввод (waste_details) меняется только на
        # полный номер ТОЙ ЖЕ лаборатории; без имени лаборатории по чужим
        # записям не ищется (ревью зоны P № 4)
        from_lab = bool(lab) and str(proto.get("number") or "") == str(lab.get("protocol_no") or "")
        raw_att = str(proto.get("lab_attestation") or "")
        lab_name = str(proto.get("lab") or "")
        att = R.best_attestation(extra.get("lab_results") or [], lab_name, raw_att) \
            if (from_lab or R.lab_key(lab_name)) else R.norm_attestation(raw_att, lab_name)
        if att and (from_lab or R.attestation_complete(att)):
            proto["lab_attestation"] = att
        # неполный номер — строка общего помощника (та же, что у справки о
        # составе: waste_refdata.attestation_gap, ЗП-10)
        att_gap = R.attestation_gap(proto.get("lab_attestation")) if (from_lab and raw_att) else ""
        if att_gap:
            gaps.append(att_gap)
        elif proto.get("number") and not str(proto.get("lab_attestation") or "").strip():
            gaps.append(f"аттестат аккредитации лаборатории по протоколу "
                        f"№ {proto['number']} не указан — впишите (вкладка ОТХОДЫ) "
                        f"или сверьте с протоколом")

    # происхождение: ручное → из движения отхода → справочник по ФККО; кэш
    # прежней генерации с типовой формулировкой программы уступает точному
    # эталону эколога (ORIGIN_EXACT: «Строительные, ремонтные работы»)
    stored_origin = str(d.get("origin") or "").strip()
    if stored_origin and code in R.ORIGIN_EXACT and R.is_program_origin(stored_origin, code, w.name):
        d["origin"] = R.ORIGIN_EXACT[code]
    if not str(d.get("origin") or "").strip():
        d["origin"] = (str(getattr(w, "origin", "") or "").strip()
                       or R.origin_for(code or w.fkko_code, w.name))
    # адрес места образования: ручной → площадка (объект НВОС) → организация
    org_addr = str(getattr(ctx.organization, "address", "") or "").strip()
    stored = str(d.get("site_address") or "").strip()
    if stored and not isinstance(d.get("site_address"), (list, tuple)):
        # кэш прежней генерации без номера участка/дома («…набережная
        # (строительная площадка)») дополняется адресом объекта
        # с кадастровым номером, а не остаётся как есть (СР-ПАСП № 7)
        fresh = R.site_address_for(ctx)
        if fresh and fresh != stored and (not R._has_number(stored) or stored in fresh):
            stored = fresh
            d["site_address"] = fresh
    if stored and org_addr and stored == org_addr:
        # в waste_details лежит юр. адрес (кэш прежней генерации, ревью Opus
        # В6): появился адрес площадки — берём его; нет — предупреждаем
        # каждый раз, пока адрес площадки не задан
        fresh = R.site_address_for(ctx)
        if fresh and fresh != org_addr:
            d["site_address"] = fresh
        else:
            gaps.append("адрес места образования совпадает с юридическим адресом организации — "
                        "если площадка в другом месте, укажите её адрес (вкладка ОБЪЕКТ / адрес площадки)")
    elif not stored:
        d["site_address"] = R.site_address_for(ctx)
        if not d["site_address"]:
            gaps.append("не указан адрес площадки (места образования отходов)")
        elif d["site_address"] == org_addr:
            # проверка объектов, объект А: в 9 паспортах молча стоял юр. адрес организации,
            # хотя площадка — по другому адресу
            gaps.append("адрес места образования взят из юридического адреса организации — "
                        "укажите адрес площадки (вкладка ОБЪЕКТ / адрес площадки)")
    # агрегатное состояние: ручное (новый ключ aggregate_state; старый
    # кириллический читается) → по 9–10 знакам кода ФККО; в сведениях —
    # всегда под новым ключом (О11)
    d[AGG_KEY] = agg_state_of(d) or aggregate_state(w.fkko_code)
    if not d[AGG_KEY]:
        gaps.append("не определено агрегатное состояние — код ФККО не "
                    "11 знаков или знаки 9–10 вне справочника")

    # состав из протокола лаборатории — числами протокола: сумма 99–101 %, но
    # не 100, к 100 не пересчитывается (ПЛ-34, P2-1 шаг 2: снимок ЭКОДОК-12
    # печатал 23,04 / 12,87 / 12,17 вместо 23,1 / 12,9 / 12,2 протокола из-за
    # строки-даты «августа»); ООС/ПНООЛР, паспорт-скан, ручной ввод — пересчёт
    # к 100, как прежде (правило эколога 07.09.2026)
    from_protocol = d.get("_comp_kind") == "protocol"
    comps, note = R.normalize_components(d.get("components") or [],
                                         source=comp_source, rescale=not from_protocol)
    d["components"], d["_comp_note"] = comps, note
    d["_comp_incomplete"] = False
    d["_sum_mismatch"] = ""
    bad = d.get("_bad_rows") if from_protocol else []
    if R.is_incomplete_note(note) or bad:
        # состав распознан не полностью: печатаем как есть, с пометкой;
        # у табличной записи точнее её own note (сколько строк, какой лист);
        # строка с величиной, которой быть не может, — по-человечески: какая
        # и почему (ЗА-46: было «распознано 85242,1 % (2 строки)»), даже если
        # остальные строки сходятся в 100 % — протокол прочитан с ошибкой
        mark = note.split(";")[0] if R.is_incomplete_note(note) else R.INCOMPLETE_MARK
        if lab and d.get("_comp_kind") == "protocol":
            if bad:
                mark = bad_rows_mark(lab, protocol_rows(lab)[0], bad)
            elif lab.get("note"):
                mark = f"{R.INCOMPLETE_MARK}: {lab['note']}"
        d["_comp_incomplete"] = True
        d["_comp_mark"] = f"[{mark}]"
        gaps.append(mark)
    elif from_protocol and comps and R.is_sum_mismatch_note(note):
        # сумма строк протокола 99–101 %, но не 100: числа напечатаны как в
        # протоколе, документ — только ЧЕРНОВИК_ (draft_reason); выход для
        # пользователя прежний — ручной состав (вкладка ОТХОДЫ)
        proto = d.get("protocol") if isinstance(d.get("protocol"), dict) else {}
        proto_no = str(d.get("_lab_no") or proto.get("number") or "").strip()
        d["_sum_mismatch"] = sum_mismatch_reason(proto_no, comps)
        gaps.append(sum_mismatch_gap(d["_sum_mismatch"], d.get("_lab_src") or ""))
    if not comps and not bad:
        gaps.append("нет состава — нужен протокол состава отхода (КХА/"
                    "морфологический) или ООС/ПНООЛР")
    # имена компонентов — по словарю (canonical_component/clean_component_name
    # уже применены в normalize_components); не узнанные — в gaps и в
    # _unknown_names (паспорт — только ЧЕРНОВИК_), в документ ничего не
    # додумывается (СР-ПАСП № 1, СР-СОСТ D2; ревью зоны P № 1). Для состава
    # из протокола (OCR сшивки) проверка строгая — component_name_status;
    # для прочих источников — прежняя, по признакам OCR
    d["_waste_name"] = str(w.name or "")
    d["_unknown_names"] = []
    single = len(comps) == 1 and (R.parse_value(comps[0].get("percent")) or 0) >= 99
    for c in comps:
        nm = str(c.get("name") or "")
        if d.get("_comp_kind") == "protocol":
            ok, hint = component_name_status(nm, w.name, single=single)
            if ok:
                continue
            d["_unknown_names"].append(nm)
            gaps.append(f"наименование компонента «{nm}» не распознано по словарю"
                        + (f" ({hint})" if hint else "") + " — сверьте с "
                        + (protocol_label(lab).replace("протокол ", "протоколом ", 1)
                           if lab else "протоколом"))
        elif R.has_ocr_signs(nm) and not R.canonical_component(nm):
            gaps.append(f"наименование компонента «{nm}» не распознано по словарю "
                        f"— сверьте с протоколом")
    if not d.get("method"):
        d["method"] = _method_for(d)
        if (d.get("_comp_kind") == "protocol" and comps and not d.get("_analysis_kind")
                and d["method"] == _DEFAULT_METHOD):
            # МИ в записи протокола не прочитана, по именам компонентов способ
            # не угадывается — в документе типовой текст, пробел в gaps
            gaps.append("методика измерений (МИ) в протоколе не прочитана — способ "
                        "определения состава указан типовой («количественный "
                        "химический анализ отхода»), сверьте с протоколом")
    d["_gaps"] = gaps
    return d


def passport_kind(p: dict) -> str:
    """Откуда запись справочника паспортов: явный _kind, иначе по имени
    файла-источника — ООС/ПНООЛР/проект/инвентаризация → «oos», всё прочее
    (сканы паспортов, протоколы) → «passport»."""
    kind = str(p.get("_kind") or "").strip().lower()
    if kind:
        return kind
    src = str(p.get("_src") or "").lower()
    if any(k in src for k in ("оос", "пноолр", "проект", "инвентар", "пмоос",
                              "охрана окруж", "пд ", "раздел 8")):
        return "oos"
    return "passport"


def _method_for(d: dict) -> str:
    """Способ определения состава: по протоколу — морфологический (материалы)
    или химический (вещества); по ООС/ПНООЛР — «согласно проектной
    документации»; иначе типовой КХА."""
    comps = d.get("components") or []
    kind = str(d.get("_comp_kind") or "")
    if not comps:
        return _DEFAULT_METHOD
    if kind == "oos":
        return _METHOD_OOS
    # сначала по МИ протокола: М-27-2023 → морфологический, ПНД Ф → КХА,
    # обе → «морфологический и количественный химический анализ» (СР-ПАСП № 9)
    by_mi = _METHOD_BY_KIND.get(str(d.get("_analysis_kind") or ""))
    if by_mi and kind == "protocol":
        return by_mi
    names = [str(c.get("name") or "").lower() for c in comps]
    morph = sum(1 for n in names if any(k in n for k in _MORPH_WORDS))
    if morph and morph >= len(names) / 2:
        return _METHOD_MORPH
    if len(comps) == 1 and kind == "protocol":
        # единственный компонент 100 %, названный как сам отход (линолеум,
        # штукатурка) — морфология материала, не КХА (ревью зоны P № 1)
        from ecodoc.core.waste_refdata import parse_value
        if (parse_value(comps[0].get("percent")) or 0) >= 99 \
                and name_in_waste(names[0], d.get("_waste_name") or ""):
            return _METHOD_MORPH
    return _DEFAULT_METHOD


def lab_result_for(ctx: ReportContext, w: WasteFlow, kinds=()) -> dict | None:
    """Протокол из extra['lab_results'] для отхода: только протокол нужного
    вида (kinds: состав — КХА/морфология; биотест), объект которого — этот
    отход (код ФККО или наименование целиком/по основе слов). Протоколы
    воздуха, воды, почвы с похожим обрывком имени не подходят.

    Порядок предпочтения: заказчик протокола = наша организация (ИНН, имя;
    waste_refdata.customer_rank — СР-СОСТ D1: пакет N.26-K «для нашей
    организации», а не M.26-K «для другого лица») > заказчик не прочитан >
    другое лицо; точный код ФККО > «мягкое» совпадение кодов одной подгруппы
    (protocol_code_conflict); с результатами > без; полный состав (99–101 %) >
    неполный (проверка объектов, объект Б № 4: неполная таблица вытесняла полный
    ИИ-состав); номер прочитан без сомнения > с сомнением (ocr_no_unsure,
    F:prot-9); таблица протокола (method == "table") > ИИ-строки; больше
    строк > меньше. Чей протокол — protocol_owner: запись без заказчика из
    файла, где составы нашего ИНН, — своя, из файла чужого заказчика —
    чужая (снимок объекта А: морфология плёнки № M.26-9-Отх из сшивки «для
    другого лица» без заказчика шла в справку о V классе как «не прочитан»)."""
    from ecodoc.core.waste_agg import norm_fkko as _nf
    from ecodoc.core.waste_refdata import protocol_matches_waste
    from ecodoc.parsers import protocol_tables as PT

    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    cands = [lab for lab in extra.get("lab_results") or []
             if protocol_matches_waste(lab, w.fkko_code, w.name,
                                       kinds=tuple(kinds) or None)]
    if not cands:
        return None
    code = _nf(w.fkko_code)
    owners = _file_customers(extra)

    def complete(lab: dict) -> bool:
        if "incomplete" in lab:
            return not lab.get("incomplete")
        subs = lab.get("substances") or []
        return bool(subs) and PT.is_complete(PT.total_percent(subs))

    def rank(lab: dict):
        subs = lab.get("substances") or []
        tcode = _nf(lab.get("fkko") or "")
        # запись без строк состава (ИИ-упоминание протокола) бесполезна для
        # состава при любом заказчике — она последняя
        return (0 if subs else 1,
                protocol_owner(ctx, lab, owners),
                0 if (not code or not tcode or tcode == code) else 1,
                0 if complete(lab) else 1,
                # при прочих равных — запись без сомнения в номере (ocr_no_unsure):
                # справка и паспорт не зависят от порядка lab_results (F:prot-9)
                1 if lab.get("ocr_no_unsure") else 0,
                0 if lab.get("method") == "table" else 1,
                -len(subs))
    return sorted(cands, key=rank)[0]


def site_stage(ctx: ReportContext) -> str:
    """Стадия площадки для фильтра паспортов: пусто — фильтра нет (паспорта
    на все отходы I–IV).

    Обёртка правила ядра (sanitize_sources.site_stage — одно правило для
    ПНООЛР, ПЭК, инвентаризаций, паспортов и запроса ТУ, Х-24): «все» → без
    фильтра (""), иначе стадия ядра как есть. Ядро: extra.site_stage —
    решение пользователя; «строительство» только по явным признакам стройки
    — объект с РНС / «подлежит постановке на учёт» (construction_object;
    объект А: код объекта НВОС получен при строительстве), а без
    объекта на учёте и без учётных источников — и по явным строкам стройки
    проектного документа: источники/вещества или отходы ООС стадии
    «строительство»; действующий объект (код НВОС без РНС, учётные
    источники) — стадии нет, даже если в ООС реконструкции цеха есть строки
    «строительство» (ревью зоны P № 2: завод терял паспорта на ТБО и ртутные
    лампы). Нераспознанное значение extra.site_stage («стройка») — как «не
    задано» (стадия по данным базы) плюс пробел gaps (stage_value_doubt);
    раньше паспорта брали его как есть, и фильтр «стройка» не совпадал ни с
    одной строкой ООС. Противоречивые признаки (стройка только по отходам
    ООС, а ИЗАВ явно эксплуатации) и «реконструкция?» с кодом НВОС, не
    прошедшим проверку, — без фильтра; вопрос о противоречии — в gaps
    (stage_conflict_question; ревью Х-24, второй заход)."""
    from ecodoc.core import sanitize_sources as SS

    stage = SS.site_stage(ctx)
    return "" if stage == SS.STAGE_ALL else stage


def _other_stage_only(ctx: ReportContext, w: WasteFlow) -> str:
    """Отход есть в ООС только в ДРУГОЙ стадии (эксплуатация построенного
    здания при отчётности по стройке — ООС табл. 7.1 объекта А: смет
    уличный, смет гаража, светодиодные лампы) и протокола состава у него
    нет → паспорт не выпускается (СР-ПАСП № 11; план 2.2 О6). Возвращает
    название чужой стадии либо пусто."""
    stage = site_stage(ctx)
    if not stage:
        return ""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    code = norm_fkko(w.fkko_code or "")
    rows = [x for x in (extra.get("oos_wastes") or []) if isinstance(x, dict)
            and norm_fkko(x.get("fkko")) == code]
    if not rows or any(str(x.get("stage") or "").lower() == stage for x in rows):
        return ""
    # отход другой стадии, который пользователь решил добавить в перечень
    # (oos_wastes[].decision == "add"), не теряется — паспорт делается
    if any(str(x.get("decision") or "").lower() == "add" for x in rows):
        return ""
    if lab_result_for(ctx, w, kinds=_COMP_KINDS):
        return ""
    others = sorted({str(x.get("stage") or "").lower() for x in rows} - {""})
    return others[0] if others else "другая стадия"


def passport_targets(ctx: ReportContext) -> list[tuple[WasteFlow, int, str]]:
    """Отходы, на которые делается паспорт: [(отход, класс, причина пропуска)].
    Класс I–IV; причина пропуска непуста для отходов, которые в перечне ООС
    лежат только в другой стадии и протокола состава не имеют."""
    out = []
    for w in ctx.wastes:
        try:
            hazard = int(w.hazard_class)
        except (TypeError, ValueError):
            continue
        if not 1 <= hazard <= 4:
            continue
        other = _other_stage_only(ctx, w)
        skip = (f"отход стадии «{other}» (перечень ООС другой стадии, протокола "
                f"состава нет) — паспорт по стадии «{site_stage(ctx)}» не выпускается"
                if other else "")
        out.append((w, hazard, skip))
    return out


def gaps(ctx: ReportContext) -> list[str]:
    """Чего не хватает паспортам отходов I–IV класса."""
    from ecodoc.core import fkko as _fkko

    from ecodoc.core import sanitize_sources as SS

    out: list[str] = []
    # нераспознанное значение стадии площадки — не решение пользователя:
    # отбор паспортов по стадии ядра, о самом значении — пробел (Х-24)
    bad_stage = SS.stage_value_doubt(ctx)
    if bad_stage:
        out.append(bad_stage)
    # признаки стадии противоречат (стройка только по отходам ООС, выбросы —
    # эксплуатация): паспорта без фильтра стадии, вопрос — тот же, что в
    # пересчёте масс (ревью Х-24, второй заход)
    conflict = SS.stage_conflict_question(ctx)
    if conflict:
        out.append(conflict)
    made = 0
    for w, _hazard, skip in passport_targets(ctx):
        label = f"{_fkko.fmt(w.fkko_code)} {w.name or ''}".replace("  ", " ")
        if skip:
            out.append(f"{label}: {skip}")
            continue
        made += 1
        d = _details(ctx, w)
        for g in d.get("_gaps") or []:
            out.append(f"{label}: {g}")
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    if made:
        # молчаливые умолчания оформления (редакция формы по сегодняшней дате,
        # слово грифа по редакции формы) — пробелом после генерации:
        # remember_details записывает, чем они были выбраны
        # (passport_form_used / passport_approval_used); пока настройки не
        # заданы, пробел остаётся
        used_form = extra.get("passport_form_used") or {}
        used_word = extra.get("passport_approval_used") or {}
        if not isinstance(used_form, dict):
            used_form = {}
        if not isinstance(used_word, dict):
            used_word = {}
        for g in settings_gaps(extra):
            if g.startswith("редакция"):
                if str(used_form.get("source") or "") != "today":
                    continue
                codes = [c for c in (used_form.get("today_codes") or []) if c]
                if codes:
                    # часть паспортов — по дате утверждения, часть — по
                    # сегодняшней: какие именно (ЗА-47)
                    from ecodoc.core import fkko as _fk
                    g += ("; по сегодняшней дате — паспорта "
                          + ", ".join(_fk.fmt(c) for c in codes))
            elif g.startswith("слово грифа"):
                if str(used_word.get("source") or "") != "default":
                    continue
                # слово — по редакциям, которыми паспорта на самом деле
                # сформированы (у отходов с разной датой утверждения — разные)
                used = [f for f in str(used_form.get("form") or "").split(", ")
                        if f in (FORM_1026, FORM_286)]
                if used:
                    g = _approval_gap(used)
            out.append(g)
        # ФИО подписанта в карточке в родительном падеже (из «в лице …»
        # договора): приведено к именительному либо — когда падеж фамилии
        # однозначно не определяется — оставлено как в карточке (Х-11)
        # Подписант грифа — филиал / подразделение (extra.approver): то же
        # правило падежа для его ФИО (approver.head_fio — одно правило во всех
        # документах; слова о месте ввода — словами окна; ЗП-10)
        from ecodoc.core import approver as _approver
        if _approver.is_set(ctx):
            fio_gap = _approver.head_fio(ctx, "в грифе паспорта")[1]
        else:
            fio_gap = fio_case_gap(getattr(ctx.organization, "director_name", ""),
                                   "в грифе паспорта")
        if fio_gap:
            out.append(fio_gap)
        out += _approver.approver_gaps(ctx)
    return out


def _printed_waste(w: WasteFlow, hazard: int, d: dict) -> WasteFlow:
    """Отход, как он печатается в паспорте: при конфликте кодов и выборе
    пользователя «protocol» (waste_details[код].code_choice) — код и
    наименование по протоколу/каталогу ФККО (эталон объекта А: паспорт на
    7 23 101 01 39 4 при 7 23 102 02 39 4 в ООС), иначе — как в перечне."""
    from ecodoc.core import waste_refdata as R

    tcode = str(d.get("_code_conflict") or "")
    if tcode and str(d.get("code_choice") or "").strip().lower() == "protocol":
        return WasteFlow(fkko_code=tcode, name=R.catalog_name(tcode) or w.name,
                         hazard_class=hazard)
    return w


def generate(ctx: ReportContext, out_dir: str | Path,
             approved_date=None) -> list[Path]:
    """Сгенерировать по одному .docx-паспорту на каждый отход I–IV класса.

    approved_date — дата утверждения паспорта (по ней выбирается редакция
    формы, если не задана настройка extra['passport_form']); приоритет даты:
    аргумент → extra['waste_details'][код]['approved_date'] →
    ctx.extra['passport_approved_date'] → сегодня.

    Какие отходы (СР-ПАСП № 11): только отходы стадии площадки и/или с
    протоколом состава (passport_targets); отходы другой стадии из ООС —
    не выпускаются. Черновики (ЧЕРНОВИК_: состав не подтверждён, протокол
    другого лица, нерешённый конфликт кодов) пишутся в подпапку «черновики»
    и в счёт «сформировано» не идут; в возвращаемом списке сначала готовые
    паспорта, затем черновики (drafts() делит список).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    clean: list[Path] = []
    drafts: list[Path] = []
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}

    for w, hazard, skip in passport_targets(ctx):
        if skip:
            continue
        d = _details(ctx, w)
        # состав не подтверждён (распознан не полностью / его нет / протокол
        # чужой / конфликт кодов) — файл выпускается только как ЧЕРНОВИК_:
        # официальную форму с пометкой внутри принимали за готовый паспорт
        # (проверка объектов, объект Б № 5)
        reason = draft_reason(d)
        pw = _printed_waste(w, hazard, d)
        folder = out_dir / DRAFT_DIR if reason else out_dir
        folder.mkdir(parents=True, exist_ok=True)
        prefix = DRAFT_PREFIX if reason else ""
        path = folder / f"{prefix}Паспорт_{(pw.fkko_code or 'без кода').replace(' ', '')}.docx"
        # устаревшие файлы прошлых запусков по этому отходу (готовый, ставший
        # черновиком, и наоборот; паспорт под прежним кодом при code_choice)
        # убираются — иначе рядом с ЧЕРНОВИК_ лежал старый «готовый» (ревью
        # зоны P № 6)
        _remove_stale(out_dir, {pw.fkko_code, w.fkko_code}, keep=path)
        day = (_parse_date(approved_date) or _parse_date(d.get("approved_date"))
               or _parse_date(extra.get("passport_approved_date")))
        form = form_for(day, extra)
        _build(ctx.organization, pw, hazard, d, form, day, extra=extra).save(path)
        (drafts if reason else clean).append(path)
    return clean + drafts


DRAFT_PREFIX = "ЧЕРНОВИК_"
DRAFT_DIR = "черновики"
DRAFT_MARK = "ЧЕРНОВИК"


def draft_mark_text(reason: str) -> str:
    """Первая строка тела черновика: «ЧЕРНОВИК — не для утверждения:
    <причина>» (та же причина, что в имени файла/gaps: draft_reason)."""
    from ecodoc.core.docx_base import pct_comma
    # причина из базы может нести «распознано 51.5 %» — в документе запятая (Ф1)
    reason = pct_comma(str(reason or "").strip())
    return f"{DRAFT_MARK} — не для утверждения" + (f": {reason}" if reason else "")


def insert_draft_mark(doc, reason: str) -> None:
    """Видимая отметка черновика первой строкой тела .docx (жирным, красным;
    перед грифом и таблицами) — у паспорта и расчёта класса префикс
    ЧЕРНОВИК_ в имени файла не единственный признак (ревизия 28.10, М2)."""
    from docx.shared import RGBColor

    para = doc.add_paragraph("")
    doc.element.body.insert(0, para._p)
    run = para.add_run(draft_mark_text(reason))
    run.bold = True
    run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)


def _remove_stale(out_dir: Path, codes, keep: Path) -> list[Path]:
    """Удалить прежние «Паспорт_<код>.docx» / «черновики/ЧЕРНОВИК_Паспорт_
    <код>.docx» по кодам отхода, кроме файла keep (который сейчас пишется).
    Возвращает удалённые пути; занятый файл (открыт в Word) пропускается."""
    gone: list[Path] = []
    for code in {str(c or "").replace(" ", "") for c in codes if c}:
        for p in (out_dir / f"Паспорт_{code}.docx",
                  out_dir / DRAFT_DIR / f"{DRAFT_PREFIX}Паспорт_{code}.docx"):
            if p == keep or not p.is_file():
                continue
            try:
                p.unlink()
                gone.append(p)
            except OSError:
                pass
    return gone


def passport_index(ctx: ReportContext) -> dict[str, tuple[WasteFlow, dict]]:
    """{код в имени файла паспорта: (отход перечня, сведения _details)} — по
    отходам, на которые generate() делает паспорт. Код файла отличается от
    кода перечня при code_choice = «protocol» (Паспорт_72310101394 для
    7 23 102 02 39 4 в ООС); по d['_lab_no'] / d['_lab_src'] комплект (О8)
    берёт именно тот протокол, из которого взят состав, а не первую запись с
    таким кодом (ревью зоны P № 5)."""
    out: dict[str, tuple[WasteFlow, dict]] = {}
    for w, hazard, skip in passport_targets(ctx):
        if skip:
            continue
        d = _details(ctx, w)
        pw = _printed_waste(w, hazard, d)
        out[norm_fkko(pw.fkko_code or "")] = (w, d)
    return out


def drafts(paths: list[Path]) -> tuple[list[Path], list[Path]]:
    """(готовые паспорта, черновики) из списка generate()."""
    ready = [p for p in paths if not p.name.startswith(DRAFT_PREFIX)]
    return ready, [p for p in paths if p.name.startswith(DRAFT_PREFIX)]


def draft_reason(d: dict) -> str:
    """Почему паспорт по этим сведениям — только черновик: состав распознан
    не полностью (сумма вне 99–101 % или строка протокола с величиной,
    которой быть не может), состава нет вовсе, состав взят из протокола
    другого лица (В-006 п. 22: чужую серию не печатать как готовый
    документ) или протокола, чей заказчик не подтверждён (ЗА-20: сомнение
    «чей это протокол»), либо код протокола расходится с кодом проекта и
    выбор не сделан (В-006 п. 3). Сумма строк состава из протокола 99–101 %,
    но не 100 (_sum_mismatch, ПЛ-34: числа протокола без пересчёта) — тоже
    черновик; эта причина идёт первой и дополняется следующей по порядку
    («…— 100,26 %, не 100 %; наименования … не распознаны: «августа»»).
    Номер протокола, из которого взят состав или реквизиты, прочитан нечётко
    (_no_unsure: ocr_no_unsure записи, П4-7 / Х-279) — тоже черновик; эта
    причина дописывается последней к любой другой («…; номер протокола
    прочитан нечётко — сверьте с протоколом (OCR: № …)»)."""
    unsure = str(d.get("_no_unsure") or "").strip()

    def tail(text: str) -> str:
        # сомнение в номере протокола (П4-7) — последней причиной
        return "; ".join(x for x in (text, unsure) if x)

    if d.get("_comp_incomplete"):
        return tail(str(d.get("_comp_mark") or "").strip("[]") or "состав распознан не полностью")
    if not d.get("components"):
        return tail("нет состава")
    mismatch = str(d.get("_sum_mismatch") or "").strip()

    def why(text: str) -> str:
        # причина «сумма … не 100 %» (ПЛ-34) — первой, следующая — через «; »
        return tail("; ".join(x for x in (mismatch, text) if x))

    if d.get("_unknown_names"):
        # OCR-мусор вместо имени компонента («Лнножум», «Масоопа ОЛЕ ИЛаг») в
        # готовый документ не идёт (ревью зоны P № 1)
        return why("наименования компонентов не распознаны по словарю: "
                   + ", ".join(f"«{n}»" for n in d["_unknown_names"]))
    if d.get("_foreign_protocol") and d.get("_comp_kind") == "protocol":
        return why(f"состав по протоколу другого лица — {d['_foreign_protocol']}")
    if d.get("_customer_doubt") and d.get("_comp_kind") == "protocol":
        # «заказчик протокола № … не прочитан — чей это протокол (ООО «…»?),
        # проверьте» — та же строка, что в пробелах и отчёте приёма
        return why(str(d["_customer_doubt"]))
    if d.get("_code_conflict") and str(d.get("code_choice") or "").strip().lower() \
            not in ("protocol", "oos", "project"):
        return why("код в проекте отличается от кода в протоколе — выбор кода не сделан")
    return why("")


def remember_details(ctx: ReportContext, approved_date=None) -> int:
    """После генерации паспортов записать использованные сведения в
    extra.waste_details (только пустые поля): состав в %, происхождение,
    агрегатное состояние, адрес, протокол. Иначе «Оформить расчёт по
    паспорту» не видел паспорта, которые сама программа только что сделала
    (замечание эколога 07.09.2026). Возвращает число записей.

    approved_date — та же дата утверждения, что передавалась generate()
    (если передавалась): редакция формы в passport_form_used берётся по той
    же цепочке, что в generate (аргумент → waste_details[код].approved_date →
    extra.passport_approved_date → сегодня), иначе запись и пробел «по
    сегодняшней дате» противоречили документу (ревью S2 № 3). Сервер и CLI
    дату не передают ни туда, ни сюда."""
    import datetime as _d
    from ecodoc.core import waste_refdata as R
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    details = ctx.extra.get("waste_details")
    if details is None:
        details = ctx.extra["waste_details"] = {}
    elif not isinstance(details, dict):
        details = {}            # не словарь (правка руками) — в базе не затираем
    n = clean = 0
    forms: list[str] = []
    sources: list[str] = []
    today_codes: list[str] = []
    for w, _hazard, skip in passport_targets(ctx):
        if skip or not w.fkko_code:
            continue
        d = _details(ctx, w)
        # редакция формы этого паспорта — как её выбрал generate()
        day = (_parse_date(approved_date) or _parse_date(d.get("approved_date"))
               or _parse_date(ctx.extra.get("passport_approved_date")))
        forms.append(form_for(day, ctx.extra))
        sources.append(form_source(day, ctx.extra))
        if sources[-1] == "today":
            today_codes.append(norm_fkko(_printed_waste(w, _hazard, d).fkko_code or w.fkko_code))
        rec = details.get(w.fkko_code)
        if not isinstance(rec, dict):
            rec = {}
        comps = d.get("components") or []
        # программный состав (кэш) обновляется каждый раз — иначе в базе
        # остались бы «Прочие компоненты» прежних версий; ручной не трогаем
        own = str(rec.get("composition_source") or "manual") in _PROGRAM_SOURCES
        if comps and (not rec.get("components") or own):
            # состав протокола — в кэш числами протокола, как в документе
            # (ПЛ-34: без пересчёта к 100 при сумме 99–101 %)
            norm, _note = R.normalize_components(
                comps, rescale=d.get("_comp_kind") != "protocol")
            if norm:
                rec["components"] = [{"name": c.get("name", ""), "percent": c.get("percent", "")}
                                     for c in norm]
                rec["composition_source"] = d.get("_comp_kind") or "passport"
                if d.get("_comp_incomplete"):
                    rec["composition_note"] = d.get("_comp_mark", "")
                else:
                    rec.pop("composition_note", None)
        org_addr = str(getattr(ctx.organization, "address", "") or "").strip()
        # агрегатное состояние — под новым ключом aggregate_state (О11): запись
        # только со старым кириллическим ключом получает новый, старый не трогаем
        for key in ("origin", AGG_KEY, "site_address", "protocol"):
            if not d.get(key) or rec.get(key):
                continue
            if key == "site_address" and org_addr and str(d[key]).strip() == org_addr:
                # запасной юр. адрес не запоминаем: иначе при следующей
                # генерации он считался бы адресом площадки, и предупреждение
                # о юр. адресе пропадало (ревью Opus В6)
                continue
            rec[key] = d[key]
        if draft_reason(d):
            # ЧЕРНОВИК_ — не паспорт: инвентаризация не должна писать
            # «сформирован программой» о черновике
            rec.pop("passport_generated_at", None)
        else:
            rec["passport_generated_at"] = _d.date.today().isoformat()
            clean += 1
        details[w.fkko_code] = rec
        n += 1
    if clean:
        ctx.extra["passports_generated_at"] = _d.date.today().isoformat()
    if n:
        # чем выбраны редакция формы и слово грифа (настройка / дата / умолчание
        # по сегодняшней дате) — в базу: gaps() показывает пробел о молчаливом
        # умолчании только после генерации (В-006 п. 2, 20; ревизия 28.10 О3/О4).
        # Редакция — по датам утверждения паспортов (как в generate); разные
        # редакции у разных отходов перечисляются через запятую. Хоть у одного
        # паспорта редакция выбрана молча по сегодняшней дате — «today» и
        # пробел остаётся, коды таких паспортов — в today_codes, если часть
        # паспортов по дате (ЗА-47: прежде один паспорт с датой гасил пробел,
        # а 7 33 100 01 72 4 получал № 286 молча)
        extra = ctx.extra
        source = ("setting" if "setting" in sources
                  else "today" if "today" in sources else "date")
        used = {"form": ", ".join(dict.fromkeys(forms)), "source": source,
                "at": _d.date.today().isoformat()}
        if source == "today" and len(today_codes) < len(sources):
            used["today_codes"] = list(dict.fromkeys(today_codes))
        ctx.extra["passport_form_used"] = used
        # слово грифа у каждого паспорта — по его редакции (умолчание «по
        # редакции формы», ЗА-44), разные — через запятую
        words = [approval_word_for(f, extra) for f in forms]
        ctx.extra["passport_approval_used"] = {
            "word": ", ".join(dict.fromkeys(words)), "source": approval_source(extra)}
    return n


_MONTHS_GEN = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля",
               "августа", "сентября", "октября", "ноября", "декабря")


def _year_of(value) -> int | None:
    """Год грифа из настройки или базы → число 2000–2100: 2026, 2026.0,
    «2026», «2026 г.», «2026 год», «2026г», «в 2026 году» — первые четыре
    цифры, стоящие отдельной группой (Х-10: год в базах прежних версий записан
    строкой с «г.»). Не год — None: «26» (век не угадывается), «20265»,
    «двадцать шестой», два разных года («2026–2027»), прочие числа в строке
    («01.09.26», «2026 123»); дата с годом («01.09.2026») — её год."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, float) and value == int(value):
        value = int(value)
    if isinstance(value, int):
        return value if 2000 <= value <= 2100 else None
    groups = _re_mod.findall(r"\d+", str(value))
    years = {int(g) for g in groups if len(g) == 4 and 2000 <= int(g) <= 2100}
    if len(years) != 1 or any(len(g) > 2 and len(g) != 4 for g in groups):
        return None
    if any(len(g) == 4 and int(g) not in years for g in groups):
        return None
    return years.pop()


def date_line(day: _dt.date | None, year=None) -> str:
    """«28» февраля 2025 г. — как в подписанных паспортах; без даты — бланк
    с годом, если он известен (««__» ____ 2026 г.» — гриф эколога, СР-ПАСП
    № 16), иначе «20____ г.». Год — числом или как записан в базе («2026 г.»,
    «2026 год» — _year_of; прежде int(year) ронял генерацию ValueError, Х-10);
    не год («26», «двадцать шестой») — бланк «20____ г.»: ни исключения, ни
    подставленного года (пробел — settings_gaps)."""
    if not day:
        y = _year_of(year)
        if y:
            return f"«____» ________________ {y} г."
        return "«____» ________________ 20____ г."
    return f"«{day.day:02d}» {_MONTHS_GEN[day.month - 1]} {day.year} г."


# ─────────────── ФИО подписанта: родительный падеж → именительный (Х-11) ───────────────
# В карточку ФИО руководителя приходит из «в лице генерального директора
# Зверева Евгения Николаевича» договора — в родительном падеже. Общих
# помощников перевода в именительный в ядре нет (Organization.head_fio,
# org_guard.head_title_for падеж не трогают), все генераторы (паспорт, письмо
# ТУ, ПНООЛР, инвентаризация отходов, заявка НВОС) берут short_fio отсюда.
# Правило: падеж виден по отчеству (-ича; -овны/-евны/-ичны) или по слову
# перед ФИО («директора», «в лице»); фамилия переводится в именительный
# только там, где форма однозначна; неоднозначную не угадываем — остаётся
# как в базе, сомнение — fio_case_gap («проверьте падеж ФИО»).
#
# Форма на -а / -я (ревью ЗБ, Х-11): родительный падеж мужской фамилии на
# согласную («Мельника» ← Мельник) по виду совпадает с именительным падежом
# фамилии на -а / -я, которую в карточке не просклоняли («в лице директора
# Сорока Ивана Петровича» — частая запись договора) или которая не
# склоняется («Дюма»). Правило «гласная + согласная + а → без окончания»
# выдумывало фамилии: «Сорок», «Сковород», «Берез», «Щерб», «Данелий»,
# «Гамалей», «Дюм». Поэтому перевод — только по закрытым спискам суффиксов
# фамилий на согласную, у которых именительного падежа на -а / -я
# практически не бывает; всё прочее на -а / -я — как в базе + «проверьте».

_FIO_VOWELS = "аеёиоуыэюя"
# несклоняемые фамилии: -ых/-их (Черных, Долгих), -ко (Шевченко), на гласную
# -о/-е/-э/-у/-ю (Дурново, Гёте, Шоу, Камю), грузинские -швили/-дзе
_FIO_INDECL = _re_mod.compile(r"(?:ых|их|ко|швили|дзе|[оеэуюё])$")
_FIO_POSSESSIVE = _re_mod.compile(r"(?:ов|ев|ёв|ин|ын)$")
# Х-91 (ПЛ-225): формы, которые совпадают у фамилии-притяжательной и у
# фамилии другого типа, — не угадываются (как в карточке + «проверьте»):
# женский родительный «-овой/-евой» у фамилий-прилагательных («Яровой Ирины
# Анатольевны» — Яровая, а не «Ярова»; Боровая, Луговая, Полевая…) — основы
# прилагательных-фамилий на -овой/-евой; мужская фамилия-существительное на
# -ина («Щербина Ивана Петровича» — Щербина, не «Щербин»; Калина, Дубина…),
# совпадающая с родительным падежом фамилии на -ин. Закрытые списки: прочие
# -овой / -ина переводятся, как принято в Х-11 (Иванова, Кузьмин).
_FIO_ADJ_OV_STEMS = ("яров", "боров", "лугов", "садов", "берегов", "полев", "боев",
                     "дворов", "мостов")
_FIO_INA_NOUNS = ("щербина", "калина", "малина", "дубина", "рябина", "долина",
                  "кручина", "година", "старина", "вершина", "перина", "лучина",
                  "осина")
# организационно-правовая форма перед ФИО («ИП Сковорода Григорий Саввич»)
# — не фамилия (Х-91: было «ИП С.Г.»)
_FIO_OPF = frozenset(("ИП", "ООО", "ОАО", "ЗАО", "АО", "ПАО", "НАО", "ОДО", "ТОО", "ГУП",
                      "МУП", "ФГУП", "ГБУ", "ГКУ", "ГАУ", "МБУ", "МКУ", "МАУ", "ФГБУ",
                      "ФГКУ", "ФГАУ", "АНО", "НКО", "КФХ", "ТСЖ", "СПК", "ИЧП"))
# основа (именительный падеж) мужской фамилии на согласную, родительный
# которой — основа + «а»: славянские -ик (после согласной: Мельник, Беляник;
# «Заика» — нет), -ук/-чук/-юк (Гайдук, Ковальчук, Гнатюк), -ак/-як (Козак,
# Щербак, Поляк, Третьяк), немецкие -их (Дитрих, Генрих; русские -их/-ых не
# склоняются), армянские -ян, -ман/-сон/-зон/-берг/-бург/-штейн, -ер после
# согласной, кроме «д» и «ч» (Миллер, Вагнер, Вебер; «Бандера», «Кучера» —
# сами фамилии). Не в списке (не угадываются): -ок/-ек («Сорока», «Дейнека»),
# -од/-ед («Сковорода», «Лагода», «Беда»), -ез/-оз («Береза», «Лоза»), -он
# («Ворона»), -ан («Сметана»), -ар («Хмара»), -ах/-ух («Муха», «Черепаха»),
# -ет («Шеремета»), -ун («Фортуна»), стечение согласных («Щерба», «Правда»,
# «Кочерга», «Зайца», «Орла», «Шульца»)
_FIO_NOT_VOWEL = f"[^{_FIO_VOWELS}]"
_FIO_CONS_STEM = _re_mod.compile(
    rf"(?:{_FIO_NOT_VOWEL}ик|{_FIO_NOT_VOWEL}ук|юк|{_FIO_NOT_VOWEL}[ая]к|их|ян"
    r"|ман|сон|зон|берг|бург|штейн|штайн|[бгзйклмнптфхцш]ер)$")
_FIO_CONS_STEM_MIN = 5            # короче — не угадывается: «Лука», «Щука», «Жука», «Пака»
_FIO_GEN_MARKERS = ("директора", "лице", "предпринимателя")
# слово в именительном падеже, после которого «директора» — часть должности,
# а не признак падежа ФИО: «Заместитель генерального директора Петрова А.С.»,
# «И.о. директора Зверева Е.Н.» — ФИО в именительном (женщина), не «Петров»
_FIO_NOM_HEADS = ("заместитель", "зам", "врио", "ио", "исполняющий", "исполняющая",
                  "помощник", "представитель")


def _same_case(tail: str, like: str) -> str:
    return tail.upper() if like.isupper() and len(like) > 1 else tail


def _surname_part_nominative(part: str, gender: str) -> tuple[str, bool]:
    """Часть фамилии (у двойной — каждая) из родительного падежа в
    именительный → (форма, однозначно ли). gender: «m» / «f» (по отчеству),
    «» — пол не известен (падеж известен по слову «директора» / «в лице»).
    Неоднозначно (False, форма как в базе): мужские на -ого (-ый / -ой / -ий:
    «Белого» ← Белый, «Толстого» ← Толстой, «Трубецкого» ← Трубецкой при
    «Петровского» ← Петровский); на -а / -я вне закрытых списков
    (_FIO_CONS_STEM; -аря, -аля, -оя): и родительный падеж фамилии на
    согласную, и фамилия на -а / -я, которую в карточке не просклоняли
    («Сорока», «Сковорода», «Береза», «Зозуля», «Данелия», «Гамалея», «Дюма»),
    и беглая гласная («Зайца», «Орла», «Конька»); на -и («Заики» ← Заика, но
    «Верди» несклоняема) и -лы («Силы» ← Сила, но «Гасанлы» несклоняема);
    женские на -ой / -ей вне -овой/-евой/-иной и -ской/-цкой («Цой»,
    «Кочубей» не склоняются, «Толстой» ← Толстая)."""
    low = part.lower()
    n = len(low)
    if n < 3:
        return part, True
    male = gender != "f"                # «m» либо пол не известен
    if male and low.endswith("ого") and n > 4:
        return part, False
    if male and low.endswith("его") and n > 4:
        # мягкая / шипящая основа — всегда -ий («Горячего» ← Горячий, «Нижнего»
        # ← Нижний), после «ц» — -ый («Куцего» ← Куцый)
        stem = part[:-3]
        return stem + _same_case("ый" if stem[-1:].lower() == "ц" else "ий", part), True
    if _FIO_INDECL.search(low):
        return part, True
    last, prev = low[-1], low[-2]
    if low.endswith("ии"):
        return part[:-1] + _same_case("я", part), True          # Берии ← Берия
    if last == "ы":
        if prev == "л":
            return part, False                                  # Силы ← Сила / Гасанлы
        return part[:-1] + _same_case("а", part), True          # Сковороды ← Сковорода
    if last == "и":
        return part, False
    if last == "й" and prev in "ое":
        # -ой / -ей: у мужчины это именительный падеж (Толстой, Гордей) — в
        # родительном было бы -ого / -я; у женщины — родительный
        if gender == "m":
            return part, True
        if prev == "о" and low[:-2] in _FIO_ADJ_OV_STEMS:
            return part, False                                  # Яровой ← Яровая / Ярова
        if prev == "о" and _FIO_POSSESSIVE.search(low[:-2]):
            return part[:-2] + _same_case("а", part), True      # Ивановой ← Иванова
        if prev == "о" and low[:-2].endswith(("ск", "цк")) and n > 6:
            return part[:-2] + _same_case("ая", part), True     # Петровской ← Петровская
        return part, False                                      # Цой, Кочубей / Толстой ← Толстая
    if last == "а" and male:
        # у женщины фамилия на -а в родительном была бы на -ой / -ы — значит,
        # это мужская: в родительном (← на согласную) либо на -а, которую в
        # карточке не просклоняли; первое — только по закрытым спискам
        stem = low[:-1]
        if low in _FIO_INA_NOUNS:
            return part, False                                  # Щербина ← Щербина / Щербин
        if _FIO_POSSESSIVE.search(stem) or low.endswith("ича"):
            return part[:-1], True                              # Зверева ← Зверев, Кузьмича ← Кузьмич
        if low.endswith("еца") and n >= 5:
            return part[:-1], True                              # Кузнеца ← Кузнец, Швеца ← Швец
        if len(stem) >= _FIO_CONS_STEM_MIN and _FIO_CONS_STEM.search(stem):
            return part[:-1], True                              # Мельника ← Мельник, Дитриха ← Дитрих
        return part, False                                      # Сорока, Береза, Щерба, Дюма; Зайца, Орла
    if last == "я" and male:
        if low.endswith("оя"):
            return part[:-1] + _same_case("й", part), True      # Цоя ← Цой
        if n >= 6 and low.endswith(("аря", "аля")):
            return part[:-1] + _same_case("ь", part), True      # Бондаря ← Бондарь, Коваля ← Коваль
        # Зозуля, Данелия, Жвания, Гамалея, Кецбая — сами фамилии; Хмеля,
        # Лебедя, Гайдая, Соловья — родительный: по форме не различить
        return part, False
    # на согласную, -ь, -й, женские на -а/-я: менять нечего (у женщин фамилии
    # на согласную не склоняются: «Дитрих Елены Анатольевны»)
    return part, True


def _fio_parse(full) -> dict:
    """Разбор ФИО подписанта: {surname, initials, genitive, doubt, raw} —
    surname уже в именительном падеже, если он определяется однозначно;
    genitive — ФИО в базе в родительном падеже; doubt — именительный падеж
    фамилии однозначно не определяется (фамилия оставлена как в базе)."""
    import re as _re
    from ecodoc.core.sanitize_records import _initials

    s = str(full or "").strip()
    out = {"surname": "", "initials": "", "genitive": False, "doubt": False, "raw": s,
           "fallback": ""}
    if not s:
        return out
    # наименование организации в кавычках («ООО «Ромашка» Иванов И.И.») и
    # организационно-правовая форма («ИП Сковорода Григорий Саввич») — не ФИО
    # (Х-91: было «ИП С.Г.»)
    s_fio = _re.sub(r"[«\"“„][^«»\"“”„]*[»\"”“]", " ", s)
    tokens = [t for t in _re.findall(r"[А-Яа-яЁё][А-Яа-яЁё\-]*\.?", s_fio)
              if t.rstrip(".") not in _FIO_OPF]
    # «в лице генерального директора Зверева Е.Н.» — берём хвост с фамилией;
    # слово-признак — последнее из встретившихся («в лице индивидуального
    # предпринимателя Сковороды Г.С.»: после «лице» ещё должность — Х-91)
    low = [t.lower().rstrip(".") for t in tokens]
    by_marker = False
    markers = ("директора", "директор", "лице", "предприниматель", "предпринимателя")
    found = [(i, w) for i, w in enumerate(low) if w in markers]
    if found:
        at, marker = found[-1]
        head = low[:at]
        # «Заместитель генерального директора Петрова А.С.», «И.о. директора
        # Зверева Е.Н.»: должность в именительном падеже — и ФИО в нём же
        # (без «в лице» перед должностью); «директора» здесь падежа не даёт
        nominative_head = "лице" not in head and (
            any(w in _FIO_NOM_HEADS for w in head)
            or any(a == "и" and b == "о" for a, b in zip(head, head[1:])))
        tokens = tokens[at + 1:]
        by_marker = marker in _FIO_GEN_MARKERS and not nominative_head
    initials = [t for t in tokens if _re.fullmatch(r"[А-ЯЁ]\.", t)]
    words = [t for t in tokens if len(t.rstrip(".")) > 1]
    if not words:
        out["fallback"] = _initials(s)
        return out
    sur = words[0].rstrip(".")
    patr = words[2].lower().rstrip(".") if len(words) >= 3 else ""
    out["initials"] = "".join(w[0].upper() + "." for w in words[1:3] if w[0].isalpha()) \
        or "".join(initials[:2])
    gender = None
    if patr.endswith("ича"):
        gender = "m"
    elif patr.endswith(("овны", "евны", "ёвны", "ичны")):
        gender = "f"
    elif by_marker and len(words) < 3:
        gender = ""                     # падеж известен по слову перед ФИО, пол — нет
    if gender is not None:
        out["genitive"] = True
        parts = [_surname_part_nominative(p, gender) if p else (p, True) for p in sur.split("-")]
        if all(sure for _p, sure in parts):
            sur = "-".join(p for p, _sure in parts)
        else:
            out["doubt"] = True         # хоть одна часть неоднозначна — вся фамилия как в базе
    out["surname"] = sur[:1].upper() + sur[1:]
    return out


def short_fio(full: str) -> str:
    """«Зверев Евгений Николаевич» → «Зверев Е.Н.»; родительный падеж из
    реквизитов («Зверева Евгения Николаевича», «в лице генерального директора
    Зверева Е.Н.») приводится к именительному: падеж виден по отчеству («-ича»
    — мужское, «-овны/-евны/-ичны» — женское) или по слову перед ФИО
    («директора», «в лице»; «Заместитель … директора Петрова А.С.» — не
    признак). Мужские: -ова/-ева/-ина → без «а», -ича → «-ич» («Кузьмича
    Ильи Ильича» → «Кузьмич И.И.», Х-11), на согласную — по закрытому списку
    суффиксов («Мельника» → «Мельник», «Дитриха» → «Дитрих», «Ковальчука»,
    «Гринберга», «Кузнеца»; _FIO_CONS_STEM), -аря / -аля → «-ь», -оя → «-ой»,
    -его → «-ий», -ы → «-а»; женские: -овой/-евой/-иной → «-а», -ской →
    «-ская», на согласную не склоняются; несклоняемые (-ых/-их, -ко,
    -о/-е/-у) — как есть; двойные — по частям. Неоднозначное склонение не
    угадывается — фамилия остаётся как в базе, сомнение — fio_case_gap:
    «Толстого», «Трубецкого», «Цой» и всё прочее на -а / -я («Сорока Ивана
    Петровича» — фамилия Сорока, которую не просклоняли, а не «Сорок»;
    «Сковорода», «Береза», «Данелия», «Дюма», «Зайца», «Орла»), женские
    фамилии-прилагательные на -овой/-евой («Яровой Ирины Анатольевны» —
    Яровая, а не «Ярова»; _FIO_ADJ_OV_STEMS) и мужские фамилии-существительные
    на -ина («Щербина Ивана Петровича» — не «Щербин»; _FIO_INA_NOUNS) — Х-91.
    Организационно-правовая форма и наименование в кавычках фамилией не
    считаются («ИП Сковорода Григорий Саввич» → «Сковорода Г.С.», было «ИП
    С.Г.»). Именительный падеж и прочее — как есть (СР-ПАСП № 16)."""
    f = _fio_parse(full)
    if not f["surname"]:
        return f["fallback"]
    return f"{f['surname']} {f['initials']}".strip()


def fio_case_gap(full: str, where: str = "в грифе") -> str:
    """Пробел о падеже ФИО подписанта: ФИО в карточке в родительном падеже —
    «…приведено к «Зверев Е.Н.»; сверьте и впишите ФИО в карточку организации
    в именительном падеже» (не утвердительное «исправьте»: перевод идёт по
    форме слова, сверка — за человеком); падеж фамилии однозначно не
    определяется — «…оставлено как в карточке; проверьте падеж ФИО…» (Х-11:
    неоднозначное склонение не угадывается). Пусто — ФИО в именительном
    падеже / пусто."""
    f = _fio_parse(full)
    if not f["genitive"] or not f["surname"]:
        return ""
    short = f"{f['surname']} {f['initials']}".strip()
    head = f"ФИО руководителя в карточке — в родительном падеже («{f['raw']}»): "
    if f["doubt"]:
        return (head + f"именительный падеж фамилии однозначно не определяется — {where} "
                       f"оставлено как в карточке («{short}»); проверьте падеж ФИО и впишите "
                       f"его в карточку организации в именительном падеже")
    return (head + f"{where} приведено к «{short}»; сверьте и впишите ФИО в карточку "
                   f"организации в именительном падеже")


# ─────────────── V класс: справка о подтверждении биотестированием ───────────────
# (шаблон по комплекту эколога, объект А «5 класс»: акт приёмки проб на
# токсичность методом биотестирования № M.26-1-3, протоколы
# № M.26-N-ТОтх — Daphnia magna Straus / Chlorella vulgaris Beijer,
# МИ ПНД Ф Т 14.1:2:3:4.12-06 / 14.1:2:3:4.10-04, «не оказывает острое
# токсическое действие», класс V; протокол морфологии 100 %; СР-СОСТ D13,
# D20; план 1.3 п. 4, 2.2 О10). Эколог отдельной справки не пишет — подшивает
# лабораторный комплект; документ ЭкоДок собирает его реквизиты в одном листе.

V_CLASS_PREFIX = "V_класс_"
# типовые МИ биотестирования по тест-объектам (эталон лаборатории Л, объект А;
# печатаются, когда МИ в записи протокола не распознана, с пробелом в gaps)
BIOTEST_MI = (("daphnia", "ПНД Ф Т 14.1:2:3:4.12-06"),
              ("chlorella", "ПНД Ф Т 14.1:2:3:4.10-04"))
# формулировки результата по тест-объектам (протоколы M.26-N-ТОтх лаборатории Л:
# «48 часов | Не оказывает острое токсическое действие», «22 часа | Не
# оказывает токсическое действие») — для короткого вердикта парсера
BIOTEST_RESULT_OK = (("daphnia", "не оказывает острое токсическое действие"),
                     ("chlorella", "не оказывает токсическое действие"),
                     ("", "не оказывает токсическое действие"))
_BIO_RESULT_OK = BIOTEST_RESULT_OK[0][1]
_BIO_RESULT_BAD = "оказывает токсическое действие"
_V_WAY = ("биотестирование водной вытяжки отхода (ст. 14 Федерального закона "
          "от 24.06.1998 № 89-ФЗ; Критерии, утв. приказом Минприроды России "
          "от 31.03.2025 № 158, раздел III)")


def _file_customers(extra: dict) -> dict[str, set[str]]:
    """Файл-источник → ИНН заказчиков по записям протоколов состава из него:
    биотест того же файла принадлежит тому же заказчику (у записей -ТОтх
    заказчик не читается; В-006 п. 22 — чужую серию не печатать)."""
    from ecodoc.parsers.protocol_tables import src_file

    out: dict[str, set[str]] = {}
    for l in extra.get("lab_results") or []:
        if not isinstance(l, dict):
            continue
        inn = str(l.get("customer_inn") or "").strip()
        f = src_file(l.get("_src"))
        if inn and f:
            out.setdefault(f, set()).add(inn)
    return out


def _file_customer_label(extra: dict, lab: dict) -> str:
    """Заказчики составов файла-источника записи: «ООО «Посредник» (ИНН …);
    ООО «Другое лицо» (ИНН …)» (в сшивке посредника для другого лица заказчиком стоит
    и посредник, и сам заказчик); пусто — в файле заказчиков с ИНН нет."""
    from ecodoc.core import waste_refdata as R
    from ecodoc.parsers.protocol_tables import src_file

    if not isinstance(lab, dict):
        return ""
    f = src_file(lab.get("_src"))
    inns = sorted(_file_customers(extra).get(f, set())) if f else []
    labels: dict[str, str] = {}
    for l in extra.get("lab_results") or []:
        if (isinstance(l, dict) and src_file(l.get("_src")) == f
                and str(l.get("customer_inn") or "") in inns and l.get("customer")):
            labels.setdefault(str(l["customer_inn"]), R.customer_label(l))
    return "; ".join(labels.get(i) or f"ИНН {i}" for i in inns)


def biotest_record_for(ctx: ReportContext, w: WasteFlow) -> dict | None:
    """Протокол биотестирования отхода V класса: ручной ввод
    extra.waste_details[код].biotest ({number, date, lab, lab_attestation,
    conclusion}) главнее; иначе запись extra.lab_results вида «биотест»
    этого отхода (protocol_matches_waste). Среди записей первыми идут
    протоколы своего заказчика (по файлу-источнику: в нём составы с ИНН
    организации), затем с результатом, без сомнения в номере (ocr_no_unsure,
    F:prot-9), с классом V, табличные, с датой.
    Возвращает {number, date, lab, lab_attestation, test_organisms, medium,
    result, safe_dilution, hazard_class, sample_act, sample_id, sample_point,
    method_doc, conclusion, src, pages, foreign, doubt, by_file, manual,
    no_unsure, ref, morph_no_unsure} либо None (no_unsure / morph_no_unsure —
    номер протокола биотестирования / морфологии прочитан нечётко, П4-7:
    справка ЧЕРНОВИК_; ref — номер как прочитан с пометкой).

    Чей протокол — protocol_owner: заказчик самой записи (биотесты после
    ЗА-20 читают «для ООО …» с листа), без него — по файлу-источнику.
    foreign — другое лицо (кто), doubt — заказчик не подтверждён (текст
    сомнения, ЗА-20): справка о V классе по такому протоколу — ЧЕРНОВИК_;
    by_file — заказчик на листе не прочитан, протокол принят своим по
    файлу-источнику (owner_by_file_note; справка готовая, пометка — в
    v_class_gaps, ЗБ-69)."""
    from ecodoc.core.waste_refdata import protocol_matches_waste

    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    code = norm_fkko(w.fkko_code or "")
    details = extra.get("waste_details")
    if not isinstance(details, dict):
        details = {}
    d = {}
    for k, v in details.items():
        if (k == w.fkko_code or norm_fkko(k) == code) and isinstance(v, dict):
            d = v
            break
    bio = d.get("biotest") if isinstance(d.get("biotest"), dict) else None
    if bio and any(bio.get(k) for k in ("number", "date", "lab", "conclusion")):
        rec = {"number": str(bio.get("number") or "").strip(), "date": str(bio.get("date") or ""),
               "lab": str(bio.get("lab") or ""),
               "lab_attestation": str(bio.get("lab_attestation") or ""),
               "test_organisms": bio.get("test_organisms") or [],
               "medium": str(bio.get("medium") or ""),
               "result": str(bio.get("result") or ""), "safe_dilution": bio.get("safe_dilution"),
               "hazard_class": bio.get("hazard_class"),
               "sample_act": str(bio.get("sample_act") or ""),
               "sample_id": str(bio.get("sample_id") or ""),
               "sample_point": str(bio.get("sample_point") or ""),
               "method_doc": str(bio.get("method_doc") or ""),
               "conclusion": str(bio.get("conclusion") or ""),
               "src": "вкладка ОТХОДЫ (ручной ввод)", "pages": [],
               "foreign": bio.get("foreign") or "", "doubt": bio.get("doubt") or "",
               "result_doubt": bio.get("result_doubt") or "", "by_file": "", "manual": True,
               "no_unsure": bio.get("no_unsure") or "", "ref": "",
               "morph_no_unsure": _morph_no_unsure(ctx, w)}
        return rec
    owners = _file_customers(extra)
    cands = [l for l in extra.get("lab_results") or []
             if protocol_matches_waste(l, w.fkko_code, w.name, kinds=("биотест",))]
    if not cands:
        return None

    def owner(l: dict) -> int:
        return protocol_owner(ctx, l, owners)

    def rank(l: dict):
        res = str(l.get("result") or "")
        # при прочих равных — запись без сомнения в номере (ocr_no_unsure,
        # F:prot-9): справка о V классе не зависит от порядка lab_results
        return (owner(l), 0 if res else 1, 1 if l.get("ocr_no_unsure") else 0,
                0 if l.get("hazard_class") == 5 else 1,
                0 if l.get("method") == "table" else 1, 0 if l.get("date") else 1)
    lab = sorted(cands, key=rank)[0]
    foreign = doubt = by_file = ""
    who = owner(lab)
    if who == 2:
        # заказчик записи, иначе все заказчики составов того же файла (в
        # сшивке посредника для другого лица — и посредник, и само это лицо)
        foreign = foreign_label(ctx, lab)
    elif who == 1:
        doubt = protocol_doubt(ctx, lab)
    else:
        # заказчик на листе не прочитан, свой по файлу-источнику — справка
        # готовая, основание — в v_class_gaps (ЗБ-69)
        by_file = owner_by_file_note(ctx, lab, owners)
    act = str(lab.get("sample_act") or "").strip()
    act_date = str(lab.get("sample_act_date") or "").strip()
    if act and act_date and act_date not in act:
        act = f"{act} от {act_date}"
    return {"number": str(lab.get("protocol_no") or ""), "date": str(lab.get("date") or ""),
            "lab": str(lab.get("lab") or ""),
            "lab_attestation": str(lab.get("lab_attestation") or ""),
            "test_organisms": lab.get("test_organisms") or [],
            "medium": str(lab.get("medium") or ""),
            "result": str(lab.get("result") or ""),
            "safe_dilution": lab.get("safe_dilution"),
            "hazard_class": lab.get("hazard_class"),
            "sample_act": act, "sample_id": str(lab.get("sample_id") or ""),
            "sample_point": str(lab.get("sample_point") or ""),
            "method_doc": str(lab.get("method_doc") or ""),
            "conclusion": str(lab.get("conclusion") or ""),
            "src": str(lab.get("_src") or ""), "pages": list(lab.get("pages") or []),
            "foreign": foreign, "doubt": doubt, "by_file": by_file, "manual": False,
            # противоречие выводов двух чтений протокола (protocol_tables.
            # _dedupe_biotests, П4-R5, волна ЗП-5 зона PT) — справка ЧЕРНОВИК_
            "result_doubt": str(lab.get("result_doubt") or ""),
            # номер протокола биотестирования прочитан нечётко (ocr_no_unsure,
            # П4-7 / Х-279): справка — ЧЕРНОВИК_, номер как прочитан с пометкой
            "no_unsure": unsure_no_reason(lab, "протокол биотестирования"),
            "ref": protocol_ref(lab) if lab.get("ocr_no_unsure") else "",
            # то же у протокола морфологии, который печатается в справке
            "morph_no_unsure": _morph_no_unsure(ctx, w)}


def _bio_verdict(bio: dict) -> str:
    """«ok» — не оказывает (V подтверждён), «bad» — оказывает, «» — результат
    не распознан."""
    from .biotest import verdict
    return verdict(bio)


def _own_lab_results_ctx(ctx: ReportContext) -> ReportContext:
    """Копия контекста без протоколов другого лица (protocol_owner == 2:
    заказчик записи, без него — файла-источника): чужую серию (M «для
    другого лица» в площадке нашей организации) в справку о V классе не печатать
    (В-006 п. 22)."""
    import copy

    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    owners = _file_customers(extra)
    own = [l for l in extra.get("lab_results") or []
           if isinstance(l, dict) and protocol_owner(ctx, l, owners) != 2]
    if len(own) == len(extra.get("lab_results") or []):
        return ctx
    ctx2 = copy.copy(ctx)
    ctx2.extra = dict(extra)
    ctx2.extra["lab_results"] = own
    return ctx2


def _ref(lab: dict) -> str:
    """«№ N.26-9-Отх от ДД.ММ.ГГГГ» — номер и дата записи протокола
    (номер прочитан нечётко — как прочитан, с пометкой: protocol_ref, П4-7)."""
    return protocol_ref(lab)


def _morph_no_unsure(ctx: ReportContext, w: WasteFlow) -> str:
    """Причина черновика справки о V классе: протокол морфологии, который в
    справке печатается (_morphology_for: свой заказчик), — с сомнением в
    номере (ocr_no_unsure, П4-7); пусто — нет такого."""
    lab = _morphology_lab(ctx, w)
    if not lab or not lab.get("ocr_no_unsure") or protocol_owner(ctx, lab) != 0:
        return ""
    return unsure_no_reason(lab, "протокол морфологии")


def _morphology_lab(ctx: ReportContext, w: WasteFlow) -> dict | None:
    """Лучший протокол морфологии отхода среди протоколов не другого лица
    (свой или с неподтверждённым заказчиком)."""
    return lab_result_for(_own_lab_results_ctx(ctx), w, kinds=_COMP_KINDS)


def _morphology_for(ctx: ReportContext, w: WasteFlow) -> tuple[str, str]:
    """Протокол морфологии отхода V класса: («№ … от …», «компонент — 100 %»)
    либо («», «»); состав печатается только полный (99–101 %). Печатается
    только протокол своего заказчика: другого лица — нет (В-006 п. 22; в
    gaps — _foreign_morphology), с неподтверждённым заказчиком — тоже нет,
    сомнение в gaps (ЗА-20; _doubtful_morphology)."""
    from ecodoc.core import waste_refdata as R

    lab = _morphology_lab(ctx, w)
    if not lab or protocol_owner(ctx, lab) != 0:
        return "", ""
    ref = _ref(lab)
    comps, note = _morphology_comps(lab)
    # сумма строк протокола 99–101 %, но не 100 (ПЛ-34): ни пересчёта к 100,
    # ни печати — в справке только номер протокола, причина в gaps
    # (_morphology_mismatch)
    if (not comps or R.is_incomplete_note(note) or R.is_sum_mismatch_note(note)
            or protocol_rows(lab)[1]):
        return ref, ""
    return ref, "; ".join(f"{c.get('name')} — {_fmt_pct(c.get('percent'))} %"
                          for c in comps)


def _morphology_comps(lab: dict) -> tuple[list[dict], str]:
    """Состав протокола морфологии — числами протокола, без пересчёта к 100
    (normalize_components(rescale=False), ПЛ-34)."""
    from ecodoc.core import waste_refdata as R
    subs = [{"name": s.get("name", ""), "percent": s.get("value", s.get("percent", "")),
             "unit": s.get("unit", "")}
            for s in protocol_rows(lab)[0]]
    return R.normalize_components(subs, source=protocol_label(lab), rescale=False)


def _morphology_mismatch(ctx: ReportContext, w: WasteFlow) -> str:
    """Причина «сумма состава по протоколу № … — N %, не 100 %» для протокола
    морфологии отхода V класса (тот же протокол, что _morphology_for); пусто —
    сумма 100 % или протокола нет."""
    from ecodoc.core import waste_refdata as R
    lab = _morphology_lab(ctx, w)
    if not lab or protocol_owner(ctx, lab) != 0 or protocol_rows(lab)[1]:
        return ""
    comps, note = _morphology_comps(lab)
    if not comps or not R.is_sum_mismatch_note(note):
        return ""
    return sum_mismatch_reason(str(lab.get("protocol_no") or ""), comps)


def _doubtful_morphology(ctx: ReportContext, w: WasteFlow) -> str:
    """Сомнение о протоколе морфологии отхода V класса, заказчик которого не
    подтверждён (protocol_owner == 1): «протокол морфологии № … в справку не
    включён — заказчик протокола № … не прочитан — …»; пусто — такого нет."""
    lab = _morphology_lab(ctx, w)
    if not lab or protocol_owner(ctx, lab) != 1:
        return ""
    return (f"протокол морфологии {_ref(lab) or 'без номера'} в справку не включён — "
            f"{protocol_doubt(ctx, lab)}")


def _foreign_morphology(ctx: ReportContext, w: WasteFlow) -> str:
    """«№ M.26-7-Отх от ДД.ММ.ГГГГ (ООО «Другое лицо» (ИНН …))» — протокол
    морфологии этого отхода, выписанный на другое лицо (заказчик записи, без
    него — файла-источника); пусто — нет такого."""
    lab = lab_result_for(ctx, w, kinds=_COMP_KINDS)
    if not lab or protocol_owner(ctx, lab) != 2:
        return ""
    return f"{_ref(lab) or 'протокол'} ({foreign_label(ctx, lab)})".replace("()", "").strip()


def _bio_result_text(org: str, bio: dict, verdict: str) -> str:
    """Результат биотестирования по тест-объекту для таблицы справки:
    формулировка из записи протокола (result), если она полная; короткий
    вердикт парсера («не оказывает») разворачивается по эталону лаборатории Л:
    Daphnia magna (48 ч) — «не оказывает острое токсическое действие»,
    Chlorella vulgaris (22 ч) — «не оказывает токсическое действие» (без
    «острое» — так пишет протокол); «оказывает» — как в записи; не
    распознан — «—»."""
    res = str(bio.get("result") or "").strip()
    if verdict == "bad":
        return res or _BIO_RESULT_BAD
    if verdict != "ok":
        return "—"
    if "токсич" in res.lower():
        return res
    key = org.lower()
    return next((t for k, t in BIOTEST_RESULT_OK if k in key), BIOTEST_RESULT_OK[-1][1])


def _v_class_rows(ctx: ReportContext, w: WasteFlow, bio: dict) -> tuple[list, list, list[str]]:
    """Строки справки о V классе и пробелы: (rows, test_rows, gaps)."""
    from ecodoc.core import fkko as _fkko
    from ecodoc.core import waste_refdata as R

    gaps: list[str] = []
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    code = norm_fkko(w.fkko_code or "")
    # агрегатное состояние: waste_details (новый ключ aggregate_state, затем
    # старый кириллический) → справочник паспортов → по коду ФККО
    agg = ""
    wd = extra.get("waste_details")
    for k, v in (wd if isinstance(wd, dict) else {}).items():
        if norm_fkko(k) == code and isinstance(v, dict):
            agg = str(v.get("aggregate_state") or v.get(_AGG) or "").strip()
            break
    if not agg:
        p = _passport_record(extra, code)
        agg = str(p.get("aggregate_state") or "").strip() or aggregate_state(w.fkko_code)
    # номер прочитан нечётко (ocr_no_unsure) — как прочитан, с пометкой
    # (bio['ref'] = protocol_ref; справка ЧЕРНОВИК_, П4-7)
    proto = str(bio.get("ref") or "") or " ".join(
        x for x in (f"№ {bio['number']}" if bio.get("number") else "",
                    f"от {bio['date']}" if bio.get("date") else "") if x)
    if not bio.get("number"):
        gaps.append("номер протокола биотестирования не распознан")
    if not bio.get("date"):
        gaps.append("дата протокола биотестирования не распознана")
    if not bio.get("sample_act"):
        gaps.append("акт приёмки проб на биотестирование (№, дата) не распознан")
    if not bio.get("sample_id"):
        gaps.append("шифр пробы не распознан")
    if not bio.get("sample_point"):
        gaps.append("точка отбора проб не распознана")
    if not bio.get("lab_attestation"):
        gaps.append("аттестат аккредитации лаборатории не распознан")
    from .biotest import evidence_gap, organisms as protocol_organisms
    organisms = protocol_organisms(bio)
    verdict = _bio_verdict(bio)
    gap = evidence_gap(bio)
    if gap:
        gaps.extend(gap.split("; "))
    confirmed = verdict == "ok" and not v_class_draft_reason(bio)
    mis = [m.strip() for m in str(bio.get("method_doc") or "").split(";") if m.strip()]
    test_rows = []
    for org in organisms:
        typ = next((t for k, t in BIOTEST_MI if k in org.lower()), "")
        # МИ из записи протокола, относящаяся к этому тест-объекту
        mi = next((m for m in mis if typ and m.replace(" ", "") == typ.replace(" ", "")), "")
        if not mi and mis and len(organisms) == 1:
            mi = "; ".join(mis)         # один тест-объект — вся МИ записи его
        if not mi and mis and not typ:
            mi = "; ".join(mis)         # тест-объект вне эталона — МИ записи как есть
        if not mi:
            # МИ в протоколе не прочиталась — в теле «—» (значение только из
            # базы), типовая методика лаборатории Л — лишь подсказкой в gaps
            gaps.append(f"МИ биотестирования по {org} не распознана"
                        + (f" (обычно {typ})" if typ else "")
                        + " — сверьте с протоколом")
        result = _bio_result_text(org, bio, verdict)
        test_rows.append((org, mi or "—", result, "V" if confirmed else "—"))
    if not organisms:
        gaps.append("тест-объекты биотестирования не распознаны")
    dil = bio.get("safe_dilution")
    if dil in (1, 1.0, "1"):
        dil_text = "1 (водная вытяжка без разбавления)"
    elif dil not in (None, "", 0):
        dil_text = str(dil)
    else:
        dil_text = "—"
    morph_ref, morph_comp = _morphology_for(ctx, w)
    if not morph_ref:
        doubt = _doubtful_morphology(ctx, w)
        other = _foreign_morphology(ctx, w)
        if doubt:
            gaps.append(doubt)
        elif other:
            gaps.append(f"протокол морфологии своего заказчика не найден — есть только "
                        f"{other}; нужен протокол для "
                        f"{ctx.organization.short_name or ctx.organization.name}")
        else:
            gaps.append("протокол морфологии (состав 100 %) не найден")
    elif not morph_comp:
        mismatch = _morphology_mismatch(ctx, w)
        if mismatch:
            # ПЛ-34: сумма строк 99–101 %, но не 100 — не пересчитывается
            gaps.append(f"протокол морфологии: {mismatch} — в справке только номер "
                        f"протокола; сверьте с листом «Результат расчёта "
                        f"компонентного состава»")
        else:
            gaps.append(f"состав по протоколу морфологии {morph_ref} распознан не "
                        f"полностью — в справке только номер протокола")
    if morph_ref:
        # морфология напечатана, а её заказчик на листе не прочитан (своя по
        # файлу-источнику) — основание в пробелах (ЗБ-69)
        by_file = owner_by_file_note(ctx, _morphology_lab(ctx, w))
        if by_file:
            gaps.append(f"протокол морфологии: {by_file}")
    site = certificate_site(ctx)[1] or "—"
    conclusion = ("отход не оказывает острого токсического действия на "
                  "тест-объекты — V класс опасности подтверждён" if confirmed
                  else "V класс опасности не подтверждён. Требуется сверка с протоколом.")
    rows = [
        ("Наименование вида отходов по ФККО", w.name or "—"),
        ("Код вида отходов по ФККО", _fkko.fmt(w.fkko_code) or "—"),
        ("Агрегатное состояние и физическая форма", agg or "—"),
        ("Место образования отходов", site),
        ("Класс опасности по степени негативного воздействия на окружающую среду",
         "V" if confirmed else "—"),
        ("Способ подтверждения", _V_WAY),
        ("Акт приёмки проб на токсичность методом биотестирования",
         bio.get("sample_act") or "—"),
        ("Точка отбора проб", bio.get("sample_point") or "—"),
        ("Регистрационный номер (шифр) пробы", bio.get("sample_id") or "—"),
        ("Протокол биотестирования", proto or "—"),
        ("Испытательная лаборатория", bio.get("lab") or "—"),
        ("Уникальный номер записи об аккредитации (аттестат)",
         bio.get("lab_attestation") or "—"),
        ("Биотестируемая среда", bio.get("medium") or "—"),
        ("Кратность разбавления водной вытяжки, при которой вредное воздействие "
         "отсутствует", dil_text),
        ("Протокол определения состава (морфология)",
         (morph_ref + (f": {morph_comp}" if morph_comp else "")) if morph_ref else "—"),
        ("Вывод", conclusion),
    ]
    return rows, test_rows, gaps


def certificate_site(ctx: ReportContext):
    """Место образования для справок о составе и V классе, с проверкой источника."""
    obj, address, notes = SP.document_site(ctx)
    profile = SP.site_profile(ctx)
    if address == profile["address"]:
        address = SP.address_line(profile, style="passport")
    if SP.GAP_ADDRESS_SUBSTITUTED in notes:
        # Источник адреса виден и в отдельно переданной справке. Состав и
        # результат анализа подтверждаются самим протоколом, независимо от него.
        address = f"Место образования не указано. Подставлен юридический адрес организации — {address}"
        notes.remove(SP.GAP_ADDRESS_SUBSTITUTED)
    return obj, address, notes


def v_class_gaps(ctx: ReportContext) -> list[str]:
    """Чего не хватает справкам о V классе: отход V класса без протокола
    биотестирования (документ не выпускается), протокол другого лица,
    нераспознанные реквизиты, результат «оказывает»; причины черновика
    справки — номер протокола прочитан нечётко (П4-7), выводы листов
    протокола биотестирования расходятся (result_doubt — PROT-4)."""
    from ecodoc.core import fkko as _fkko

    out: list[str] = []
    for w in ctx.wastes:
        try:
            if int(w.hazard_class) != 5:
                continue
        except (TypeError, ValueError):
            continue
        for note in certificate_site(ctx)[2]:
            if note not in out:
                out.append(note)
        label = f"{_fkko.fmt(w.fkko_code)} {w.name or ''}".strip()
        bio = biotest_record_for(ctx, w)
        if not bio:
            out.append(f"{label}: V класс не подтверждён протоколом биотестирования "
                       f"— нужен акт приёмки проб на токсичность и протокол "
                       f"биотестирования (ТОтх) аккредитованной лаборатории")
            continue
        if bio.get("foreign"):
            out.append(f"{label}: протокол биотестирования № {bio.get('number') or '?'} "
                       f"выписан на другое лицо — {bio['foreign']}; нужен протокол для "
                       f"{ctx.organization.short_name or ctx.organization.name}")
        elif bio.get("doubt") and _bio_verdict(bio) != "bad":
            # заказчик биотеста не подтверждён ни записью, ни файлом (ЗА-20)
            out.append(f"{label}: {bio['doubt']} — справка выпущена как {DRAFT_PREFIX}")
        elif bio.get("by_file") and _bio_verdict(bio) != "bad":
            # заказчик биотеста на листе не прочитан, свой по файлу-источнику:
            # справка готовая, основание — здесь (ЗБ-69)
            out.append(f"{label}: протокол биотестирования: {bio['by_file']}")
        if _bio_verdict(bio) == "bad":
            out.append(f"{label}: по протоколу № {bio.get('number') or '?'} отход "
                       f"оказывает токсическое действие — V класс не подтверждён, "
                       f"справка не выпускается")
            continue
        for unsure in (bio.get("no_unsure"), bio.get("morph_no_unsure")):
            if unsure:
                # номер протокола прочитан нечётко (П4-7, Х-279)
                out.append(f"{label}: {unsure} — справка выпущена как {DRAFT_PREFIX}")
        if bio.get("result_doubt"):
            # выводы листов протокола биотестирования расходятся (П4-R5): та же
            # причина, что у черновика справки (v_class_draft_reason) — PROT-4
            out.append(f"{label}: выводы листов протокола биотестирования расходятся "
                       f"({bio['result_doubt']}) — справка выпущена как {DRAFT_PREFIX}")
        _rows, _tests, gaps = _v_class_rows(ctx, w, bio)
        for g in gaps:
            out.append(f"{label}: {g}" + (f" (протокол {bio['src']})"
                                          if bio.get("src") and "не распознан" in g else ""))
    return out


def generate_v_class(ctx: ReportContext, out_dir: str | Path) -> list[Path]:
    """Справка о подтверждении V класса по биотестированию — по одному .docx
    на отход V класса, у которого есть extra['waste_details'][код]['biotest']
    = {number, date, lab, lab_attestation, conclusion} или запись
    extra['lab_results'] с kind «биотест» (biotest_record_for). Паспорт на
    V класс не нужен (п. 1 Порядка), но отнесение к V классу подтверждается
    биотестированием (ст. 14 ФЗ-89, приказ МПР № 158); в ПОО пользователя
    это «акт приёмки проб на токсичность методом биотестирования» лаборатории
    с целью «подтверждение V класса опасности» и протокол биотестирования.

    Шаблон (эталон объекта А «5 класс»): акт приёмки проб (№, дата), точка
    отбора, шифр пробы, протокол (№, дата), лаборатория и аттестат, среда,
    таблица «тест-объект / МИ / результат / класс» (Daphnia magna —
    ПНД Ф Т 14.1:2:3:4.12-06, Chlorella vulgaris — ПНД Ф Т 14.1:2:3:4.10-04,
    «не оказывает острое токсическое действие», V), кратность разбавления,
    протокол морфологии (100 %), вывод. Без биотеста документ не делается
    (пробел в v_class_gaps); результат «оказывает» — не делается;
    неполный результат — только ЧЕРНОВИК_. Файлы подшивки листов
    лаборатории — режим «комплект паспорта» (О8)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Cm, Pt

    from ecodoc.core import docx_base

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    org = ctx.organization
    for w in ctx.wastes:
        try:
            if int(w.hazard_class) != 5:
                continue
        except (TypeError, ValueError):
            continue
        bio = biotest_record_for(ctx, w)
        if not bio:
            continue
        verdict = _bio_verdict(bio)
        if verdict == "bad":
            continue                    # V класс не подтверждён — справки нет
        rows, test_rows, _gaps = _v_class_rows(ctx, w, bio)
        # А4 (раньше Letter — Ф1), TNR 12 без интервала после абзаца
        doc = docx_base.new_document(margins=(2, 1.5, 2, 2), space_after=0)
        for text, bold in ((org.name or "—", True),
                           (" ".join(x for x in (f"ИНН {org.inn}" if org.inn else "",
                                                 f"ОГРН {org.ogrn}" if org.ogrn else "")
                                     if x), False)):
            if text:
                p = doc.add_paragraph()
                p.alignment = AL.CENTER
                p.add_run(text).bold = bold
        doc.add_paragraph()
        h = doc.add_paragraph()
        h.alignment = AL.CENTER
        h.add_run("СВЕДЕНИЯ О ПОДТВЕРЖДЕНИИ ОТНЕСЕНИЯ ОТХОДА К V КЛАССУ "
                  "ОПАСНОСТИ").bold = True
        h2 = doc.add_paragraph()
        h2.alignment = AL.CENTER
        h2.add_run("(по результатам биотестирования водной вытяжки из отхода)")
        doc.add_paragraph()
        t = doc.add_table(rows=len(rows), cols=2)
        t.style = "Table Grid"
        _fix_widths(t, (Cm(7.5), Cm(10)))
        for i, (k, v) in enumerate(rows):
            _set(t.cell(i, 0), k, AL.LEFT)
            _set(t.cell(i, 1), str(v), AL.LEFT)
        doc.add_paragraph()
        cap = doc.add_paragraph()
        cap.add_run("Результаты биотестирования").bold = True
        heads = ("Тест-объект", "Методика измерений (МИ)",
                 "Результат биотестирования", "Класс опасности")
        t2 = doc.add_table(rows=len(test_rows) + 1, cols=len(heads))
        t2.style = "Table Grid"
        _fix_widths(t2, (Cm(4.5), Cm(4.5), Cm(5.5), Cm(3.0)))
        for j, head in enumerate(heads):
            _set(t2.cell(0, j), head, AL.CENTER)
        for i, row in enumerate(test_rows, 1):
            for j, v in enumerate(row):
                _set(t2.cell(i, j), str(v), AL.CENTER if j != 0 else AL.LEFT)
        doc.add_paragraph()
        reason = "; ".join(filter(None, [v_class_draft_reason(bio), *certificate_site(ctx)[2]]))
        if not reason:
            doc.add_paragraph("Паспорт на отход V класса опасности не составляется. "
                              "Основанием служит протокол биотестирования.")
        doc.add_paragraph()
        doc.add_paragraph("Ответственный за обращение с отходами "
                          "_______________ /_________________/")
        doc.add_paragraph("Дата составления «____» ________________ 20____ г.")
        # без номера протокола ссылаться не на что — только ЧЕРНОВИК_;
        # биотест другого лица (foreign) — тоже ЧЕРНОВИК_ (В-006 п. 22, как
        # справка состава), с неподтверждённым заказчиком (doubt) — тоже
        # (ЗА-20); причина — первой строкой тела, как у паспорта (ЗА-45:
        # прежде только префикс имени) и в v_class_gaps.
        if reason:
            insert_draft_mark(doc, reason)
        prefix = DRAFT_PREFIX if reason else ""
        path = out_dir / (f"{prefix}{V_CLASS_PREFIX}"
                          f"{(w.fkko_code or 'без кода').replace(' ', '')}.docx")
        doc.save(path)
        paths.append(path)
    return paths


def v_class_draft_reason(bio: dict | None) -> str:
    """Почему справка о V классе — только ЧЕРНОВИК_ (то же условие, что у
    префикса в generate_v_class): номер протокола биотестирования не
    распознан; протокол выписан на другое лицо (В-006 п. 22); заказчик
    протокола не подтверждён (ЗА-20); номер протокола биотестирования или
    морфологии, напечатанного в справке, прочитан нечётко (ocr_no_unsure —
    П4-7, Х-279). Пусто — справка готовая."""
    bio = bio or {}
    why: list[str] = []
    if not str(bio.get("number") or "").strip():
        why.append("номер протокола биотестирования не распознан")
    elif bio.get("no_unsure"):
        why.append(str(bio["no_unsure"]))
    if bio.get("morph_no_unsure"):
        why.append(str(bio["morph_no_unsure"]))
    if bio.get("foreign"):
        why.append(f"протокол биотестирования выписан на другое лицо — {bio['foreign']}")
    elif bio.get("doubt"):
        why.append(str(bio["doubt"]))
    if bio.get("result_doubt"):
        # П4-R5 (ЗП-5, зона PT): листы протокола дали разные выводы
        why.append(f"выводы листов протокола биотестирования расходятся ({bio['result_doubt']})")
    from .biotest import evidence_gap
    gap = evidence_gap(bio)
    if gap:
        why.append(gap)
    return "; ".join(why)


def _build(org: Organization, w: WasteFlow, hazard: int, d: dict,
           form: str = FORM_1026, day: _dt.date | None = None,
           extra: dict | None = None):
    """Документ паспорта: А4, гриф, заголовок, таблица «Сведения об отходах»
    и таблица «Сведения о лице» на одном листе (без разрыва страницы — СР-ПАСП
    № 12, 14), код ФККО с пробелами (fkko.fmt — № 8). Лист «Основание…» с
    реквизитами протокола — по настройке extra['passport_basis_sheet']
    (True/False); без настройки — только когда листы протокола нечем подшить
    (у записи протокола нет файла-источника): эколог прикладывает сам
    протокол (режим «комплект паспорта», render/passport_bundle)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.enum.text import WD_BREAK
    from docx.shared import Cm, Pt

    from ecodoc.core import docx_base
    from ecodoc.core import fkko as _fkko

    extra = extra if isinstance(extra, dict) else {}
    # А4 (не Letter), поля 2/1,5/1,2/1,2 — одна обёртка (Ф1); интервал после
    # абзаца по умолчанию раздвигает шапку так, что таблица «Сведения об
    # отходах» перестаёт помещаться на лист — гасим его
    doc = docx_base.new_document(margins=(2, 1.5, 1.2, 1.2), space_after=0)

    reason = draft_reason(d)
    if reason:
        # черновик виден и внутри документа, не только по имени файла
        # (ревизия 28.10, М2: ЧЕРНОВИК_Паспорт_72310202394 печатал OCR-мусор
        # «Масоопа ОЛЕ ИЛаг» как обычный компонент без единой отметки)
        insert_draft_mark(doc, reason)
    _approval_block(doc, org, AL, Cm, Pt, form, day, extra=extra)

    for text, size in ((_TITLE, 13), (_TEXT["subtitle"][form], 12)):
        p = doc.add_paragraph()
        p.alignment = AL.CENTER
        p.paragraph_format.space_after = Pt(0)
        p.add_run(text).font.size = Pt(size)
    doc.add_paragraph().paragraph_format.space_after = Pt(0)

    comps = _sorted_components(d.get("components") or [])
    if d.get("_comp_mark") and (comps or d.get("_bad_rows")):
        # состав распознан не полностью: строки как есть + явная пометка
        # (замечание эколога 08.09.2026 — никаких «Прочих» до 100 %);
        # проценты пометки в документе — с запятой (Ф1); все строки протокола
        # невозможны — одна пометка, а не «протокол не приложен»
        from ecodoc.core.docx_base import pct_comma
        comps = comps + [{"name": pct_comma(d["_comp_mark"]), "percent": ""}]
    method = d.get("method") or _DEFAULT_METHOD
    basis = d.get("basis") or ""
    if basis and basis not in method:
        method = f"{method} ({basis})"

    # агрегатное состояние: ручной ввод (новый ключ aggregate_state, старый
    # кириллический читается) главнее, иначе — по 9–10 знакам кода;
    # плейсхолдеров «‹…›» в документе нет — чего не хватает, говорит gaps()
    agg = agg_state_of(d) or aggregate_state(w.fkko_code) or "—"
    from ecodoc.core.waste_refdata import origin_for
    origin = (str(d.get("origin") or "").strip()
              or origin_for(w.fkko_code, w.name)
              or "использование по назначению с утратой потребительских свойств")
    rows = [
        (_TEXT["name"][form], w.name or "—"),
        ("Код вида отходов по ФККО", _fkko.fmt(w.fkko_code) or "—"),
        (_TEXT["origin"][form], origin),
        ("__COMP__", comps),
        (_TEXT["method"][form], method),
        ("Агрегатное состояние и физическая форма", agg),
        (_L_HAZARD, _roman(hazard)),
    ]
    _info_table(doc, "Сведения об отходах", rows, AL, Cm)

    # обе таблицы на одном листе (эталон: 1 лист паспорта + подшитые листы
    # лаборатории) — между ними только пустой абзац, без разрыва страницы
    doc.add_paragraph().paragraph_format.space_after = Pt(0)
    _person_table(doc, org, d, AL, Cm, form)
    proto = d.get("protocol")
    show_basis = extra.get("passport_basis_sheet")
    if show_basis is None:
        show_basis = not str(d.get("_lab_src") or "").strip()
    if show_basis and isinstance(proto, dict) and any(proto.values()):
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        _protocol_table(doc, proto, comps, AL, Cm,
                        ref=str(d.get("_no_unsure_ref") or "") if d.get("_no_unsure") else "")
    return doc


def _protocol_table(doc, proto: dict, comps: list, AL, Cm, ref: str = ""):
    """Третий лист «Основание для определения состава»: реквизиты протокола
    КХА/морфологии и лаборатории. В типовой форме (№ 1026/№ 286) такой строки
    нет, но в принятых паспортах заказчика З протокол лаборатории подшит к
    паспорту — здесь его реквизиты, чтобы паспорт был проверяем без поиска
    бумажного протокола. ref — готовая строка «№ … от …» вместо номера и даты
    proto (номер прочитан нечётко — с пометкой, protocol_ref; П4-7)."""
    p = doc.add_paragraph()
    p.alignment = AL.CENTER
    p.add_run("Основание для определения химического и (или) компонентного "
              "состава отхода").bold = True
    rows = [("Протокол исследований (измерений)",
             ref or " ".join(x for x in (f"№ {proto.get('number')}" if proto.get("number") else "",
                                         f"от {proto.get('date')}" if proto.get("date") else "")
                             if x) or "—"),
            ("Испытательная лаборатория (центр)", proto.get("lab") or "—"),
            ("Уникальный номер записи об аккредитации (аттестат)",
             proto.get("lab_attestation") or "—"),
            ("Методика измерений", proto.get("method_doc") or "—")]
    t = doc.add_table(rows=len(rows), cols=2)
    t.style = "Table Grid"
    _fix_widths(t, (Cm(9.3), Cm(8.2)))
    for i, (k, v) in enumerate(rows):
        _set(t.cell(i, 0), k, AL.JUSTIFY)
        _set(t.cell(i, 1), str(v), AL.LEFT)
    if comps:
        from ecodoc.core.waste_refdata import components_total
        doc.add_paragraph()
        t2 = doc.add_table(rows=len(comps) + 2, cols=3)
        t2.style = "Table Grid"
        _fix_widths(t2, (Cm(1.5), Cm(11), Cm(5)))
        for j, h in enumerate(("№", "Наименование компонента (по протоколу)",
                               "Содержание, %")):
            _set(t2.cell(0, j), h, AL.CENTER)
        for i, c in enumerate(comps, 1):
            _set(t2.cell(i, 0), "" if c.get("percent") == "" else str(i), AL.CENTER)
            _set(t2.cell(i, 1), str(c.get("name", "")), AL.LEFT)
            _set(t2.cell(i, 2), _fmt_pct(c.get("percent", "")), AL.CENTER)
        _set(t2.cell(len(comps) + 1, 1), "Итого", AL.RIGHT)
        _set(t2.cell(len(comps) + 1, 2), _fmt_pct(components_total(comps)),
             AL.CENTER)


APPROVAL_WORDS = ("УТВЕРЖДАЮ", "УТВЕРЖДЕНО")
# слово грифа без настройки — по редакции формы (В-006 п. 20, умолчание «по
# редакции формы, настройка»; ЗА-44): № 1026 — «УТВЕРЖДЕНО», как паспорта
# эталона по этой форме (объект А, 2026: ИНВЕНТАРЬ_ЭТАЛОНОВ §1.7, §2.1;
# tests/etalon/passport.json), № 286 — «УТВЕРЖДАЮ» типовой формы. Принятые
# паспорта заказчика З 2025 по № 1026 — «УТВЕРЖДАЮ» с «М.П.» (ИНВЕНТАРЬ_ФОРМЫ
# §4.13): так печатается при настройке passport_approval_word = УТВЕРЖДАЮ;
# умолчание после генерации показывается пробелом (settings_gaps)
APPROVAL_BY_FORM = {FORM_1026: "УТВЕРЖДЕНО", FORM_286: "УТВЕРЖДАЮ"}


def _word_setting(extra: dict | None) -> str:
    word = str((extra or {}).get("passport_approval_word") or "").strip().upper() \
        if isinstance(extra, dict) else ""
    return word if word in APPROVAL_WORDS else ""


def approval_word_for(form: str, extra: dict | None = None) -> str:
    """Слово грифа паспорта редакции form: настройка
    extra['passport_approval_word'] главнее, без неё — APPROVAL_BY_FORM
    (№ 1026 — «УТВЕРЖДЕНО», № 286 — «УТВЕРЖДАЮ»)."""
    return _word_setting(extra) or APPROVAL_BY_FORM.get(str(form or ""), APPROVAL_WORDS[0])


def approval_word(extra: dict | None) -> str:
    """Слово грифа для редакции формы площадки (form_for(None, extra): настройка
    passport_form → дата passport_approved_date → сегодня): настройка
    extra['passport_approval_word'] («УТВЕРЖДЕНО» — паспорта эталона 2026;
    «УТВЕРЖДАЮ» — типовая форма и паспорта заказчика З 2025), без неё —
    по редакции формы (approval_word_for; В-006 п. 20, ЗА-44). У паспорта с
    своей датой утверждения редакция и слово — его (generate)."""
    extra = extra if isinstance(extra, dict) else {}
    return approval_word_for(form_for(None, extra), extra)


def approval_source(extra: dict | None) -> str:
    """Откуда слово грифа: «setting» (extra.passport_approval_word задано
    одним из APPROVAL_WORDS) или «default» (умолчание по редакции формы)."""
    return "setting" if _word_setting(extra) else "default"


def _seal_setting(extra: dict | None) -> bool | None:
    """Настройка строки печати extra['passport_seal_line']: True/False, «да»/
    «нет», 1/0; None — не задана (или не распознана)."""
    v = (extra or {}).get("passport_seal_line") if isinstance(extra, dict) else None
    if isinstance(v, bool):
        return v
    s = str(v if v is not None else "").strip().lower()
    if s in ("1", "true", "yes", "да", "печатать", "on"):
        return True
    if s in ("0", "false", "no", "нет", "не печатать", "off"):
        return False
    return None


def seal_line_for(form: str, extra: dict | None = None) -> bool:
    """Печатать ли под датой грифа строку печати («М.П.» — № 1026, «место
    печати» — № 286, обе «(при наличии)»): настройка
    extra['passport_seal_line'] главнее; без неё — по слову грифа:
    «УТВЕРЖДАЮ» — как в типовой форме (и в принятых паспортах заказчика З
    по № 1026), «УТВЕРЖДЕНО» — без строки печати, как паспорта эталона
    (tests/etalon/passport.json: seal_line = false; ЗА-48)."""
    s = _seal_setting(extra)
    if s is not None:
        return s
    return approval_word_for(form, extra) == APPROVAL_WORDS[0]


# место настроек паспорта в окне — словами окна (подписи полей там же с
# ключом: «Слово грифа · passport_approval_word»); номера вопросов
# пользователя в тексты для него не идут (М7-28, ЗП-9)
SETTINGS_PLACE = "Разработка → Отходы → Настройки паспортов площадки"
_WORD_FIELD = f"поле «Слово грифа · passport_approval_word» ({SETTINGS_PLACE})"


def _approval_gap(forms) -> str:
    """Пробел о слове грифа по умолчанию — для редакций, которыми паспорта
    сформированы (одна или обе)."""
    forms = [f for f in dict.fromkeys(str(x) for x in forms or []) if f in APPROVAL_BY_FORM] \
        or [FORM_286]
    if forms == [FORM_286]:
        return (f"слово грифа «{APPROVAL_BY_FORM[FORM_286]}» — умолчание по типовой форме "
                f"№ 286 (со строкой «место печати (при наличии)»); если паспорта "
                f"утверждаются грифом «{APPROVAL_BY_FORM[FORM_1026]}», задайте "
                f"{_WORD_FIELD}")
    if forms == [FORM_1026]:
        return (f"слово грифа «{APPROVAL_BY_FORM[FORM_1026]}» — умолчание по редакции формы "
                f"№ 1026 (как в паспортах эталона по этой форме, без строки «М.П.»); "
                f"типовая форма № 1026 — «{APPROVAL_WORDS[0]}» и «М.П.»: если нужно так, "
                f"выберите «{APPROVAL_WORDS[0]}» — {_WORD_FIELD}")
    return ("слово грифа — умолчание по редакции формы: "
            + ", ".join(f"№ {f} — «{APPROVAL_BY_FORM[f]}»" for f in forms)
            + f" (у «{APPROVAL_BY_FORM[FORM_1026]}» без строки «М.П.»); одно слово для всех "
              f"паспортов — {_WORD_FIELD}")


def settings_gaps(extra: dict | None) -> list[str]:
    """Пробелы настроек оформления паспорта, когда программа применяет
    умолчания молча: редакция формы по сегодняшней дате (нет passport_form и
    passport_approved_date — В-006 п. 2) и слово грифа по редакции формы
    (нет passport_approval_word — В-006 п. 20, умолчание «по редакции
    формы»; строка печати — вместе со словом, seal_line_for)."""
    extra = extra if isinstance(extra, dict) else {}
    out: list[str] = []
    if form_source(None, extra) == "today":
        form = form_for(None, extra)
        out.append(
            f"редакция типовой формы паспорта выбрана по сегодняшней дате — приказ "
            f"№ {form} (№ 286 от 15.05.2026 действует с 01.09.2026, до этого — № 1026): "
            f"задайте поле «Редакция типовой формы паспорта · passport_form» (1026/286) или "
            f"«Дата утверждения паспортов · passport_approved_date» ({SETTINGS_PLACE})")
    if approval_source(extra) == "default":
        out.append(_approval_gap([form_for(None, extra)]))
    year = extra.get("passport_year")
    if str(year if year is not None else "").strip() and _year_of(year) is None:
        out.append(f"год в грифе (настройка passport_year) записан как «{year}» — не год "
                   f"(четыре цифры 2000–2100): в бланке даты грифа год не напечатан "
                   f"(«20____ г.»), текущий год вместо него не подставлен; исправьте "
                   f"настройку")
    return out


def _approval_block(doc, org: Organization, AL, Cm, Pt, form: str = FORM_1026,
                    day: _dt.date | None = None, extra: dict | None = None):
    """Гриф в правом верхнем углу листа (СР-ПАСП № 5, 16): слово грифа —
    настройка, без неё по редакции формы (approval_word_for: № 1026 —
    «УТВЕРЖДЕНО», № 286 — «УТВЕРЖДАЮ»); для № 1026 «<должность> <сокр.
    наименование>» одной строкой («Генеральный директор ООО «Завод»»),
    для № 286 — шапка формы «Руководитель юридического лица…» и наименование
    строкой ниже; подпись — «_____ Фамилия И.О.»; дата — как в подписанных
    паспортах («28» февраля 2025 г.), без даты — бланк с годом (настройка
    passport_year; без настройки — текущий; настройка не год — «20____ г.»
    и пробел, Х-10); строка печати — по
    seal_line_for (с «УТВЕРЖДАЮ» — как в типовой форме, с «УТВЕРЖДЕНО» — нет,
    как у эталона; настройка passport_seal_line)."""
    extra = extra if isinstance(extra, dict) else {}
    short = org.short_name or org.name
    word = approval_word_for(form, extra)
    # подписант филиала / подразделения extra.approver (core/approver, В-015
    # п. 1 «б»): его должность построчно, как введена, ФИО — правилом падежа
    # approver.head_fio; без него —
    # руководитель юрлица из карточки, как раньше
    from types import SimpleNamespace

    from ecodoc.core import approver as _approver
    ap = _approver.approver(SimpleNamespace(extra=extra))
    if ap is not None:
        lines = [word] + (ap["lines"] or ["____________"]) + (
            [ap["basis_line"]] if ap["basis_line"] else [])
    elif form == FORM_286:
        lines = [word, _L_HEAD_286, short]
    elif org.is_individual:
        lines = [word, org.official_title, short]
    else:
        lines = [word, f"{org.official_title} {short}".strip()]
    for text in lines:
        p = doc.add_paragraph()
        p.alignment = AL.RIGHT
        p.paragraph_format.space_after = Pt(0)
        p.add_run(text).bold = True

    doc.add_paragraph()  # место для подписи и печати

    if ap is not None:
        # ФИО подписанта филиала — общим правилом падежа (approver.head_fio:
        # родительный падеж — краткая форма в именительном, пробел — gaps)
        fio = (_approver.head_fio(SimpleNamespace(extra=extra, organization=org),
                                  "в грифе паспорта")[0] if ap["fio"] else "")
    else:
        fio = short_fio(org.director_name) if org.director_name else ""
    p = doc.add_paragraph()
    p.alignment = AL.RIGHT
    p.paragraph_format.space_after = Pt(0)
    p.add_run(f"_______________ {fio}".rstrip()).bold = True
    p = doc.add_paragraph()
    p.alignment = AL.RIGHT
    p.paragraph_format.space_after = Pt(0)
    r = p.add_run("(подпись)                 (расшифровка)")
    r.font.size = Pt(9)

    year = None
    if not day:
        # год бланка: настройка passport_year — числом или строкой «2026 г.»
        # (в базах прежних версий так бывает; int() падал ValueError — генерация
        # паспортов обрывалась, ревью S3); настройки нет — текущий год;
        # настройка есть, но это не год («26», «двадцать шестой») — бланк
        # «20____ г.»: текущий год вместо введённого не подставляется (Х-10),
        # пробел — settings_gaps
        raw_year = extra.get("passport_year")
        if str(raw_year if raw_year is not None else "").strip():
            year = _year_of(raw_year)
        else:
            from ecodoc.core import refdata
            year = refdata.today().year        # «сегодня» программы, не системная дата
    tail = [(date_line(day, year), True)]
    if seal_line_for(form, extra):
        tail += [(_TEXT["seal"][form], False), ("(при наличии)", False)]
    for text, bold in tail:
        p = doc.add_paragraph()
        p.alignment = AL.RIGHT
        p.paragraph_format.space_after = Pt(0)
        run = p.add_run(text)
        run.bold = bold
        if not bold:
            run.font.size = Pt(10)
    doc.add_paragraph()


def _info_table(doc, caption: str, rows, AL, Cm):
    """Таблица «Сведения об отходах» (3 колонки: строка состава вложенная)."""
    # строк: обычные — по одной; состав — заголовок + компоненты, причём при
    # ПУСТОМ составе ниже подставляется строка-плейсхолдер (max(1, ...)),
    # иначе таблица окажется на строку короче и падает IndexError
    n = sum(1 + max(1, len(v)) if k == "__COMP__" else 1 for k, v in rows) + 1
    t = doc.add_table(rows=n, cols=3)
    t.style = "Table Grid"
    _fix_widths(t, (Cm(9.3), Cm(4.7), Cm(3.5)))

    head = t.rows[0]
    head.cells[0].merge(head.cells[2]).paragraphs[0].alignment = AL.CENTER
    head.cells[0].paragraphs[0].add_run(caption)

    i = 1
    for label, value in rows:
        if label == "__COMP__":
            first = i
            _set(t.cell(i, 0), _L_COMP, AL.JUSTIFY)
            _set(t.cell(i, 1), "Наименование компонента", AL.CENTER)
            _set(t.cell(i, 2), "Содержание, %", AL.CENTER)
            i += 1
            if not value:
                value = [{"name": _NO_COMP_ROW, "percent": ""}]
            for c in value:
                _set(t.cell(i, 1), str(c.get("name", "")), AL.LEFT)
                _set(t.cell(i, 2), _fmt_pct(c.get("percent", "")), AL.CENTER)
                i += 1
            t.cell(first, 0).merge(t.cell(i - 1, 0))
        else:
            _set(t.cell(i, 0), label, AL.JUSTIFY)
            cell = t.cell(i, 1).merge(t.cell(i, 2))
            _set(cell, str(value), AL.LEFT)
            i += 1
    return t


def _person_table(doc, org: Organization, d: dict, AL, Cm,
                  form: str = FORM_1026):
    # адрес(а) места образования: п. 6 Порядка № 286 допускает один паспорт
    # на несколько адресов (ТКО/ОИТ III–IV кл.) — список печатаем через «; »
    site = d.get("site_address") or org.address or "—"
    if isinstance(site, (list, tuple)):
        site = "; ".join(str(a) for a in site if a) or org.address or "—"

    if form == FORM_286:
        # одна строка «полное и (или) сокращенное наименования»
        name = org.name
        if org.short_name and not org.is_individual and org.short_name != org.name:
            name = f"{org.name} ({org.short_name})"
        rows = [(_TEXT["person"][form], name)]
    else:
        rows = [(_TEXT["person"][form], org.name),
                ("Сокращенное наименование юридического лица", org.short_name)]
        if org.is_individual:
            rows.pop(1)
    rows += [
        (_TEXT["inn"][form], org.inn),
        ("Код по Общероссийскому классификатору предприятий и организаций "
         "(ОКПО)", org.okpo),
        ("Код по Общероссийскому классификатору видов экономической "
         "деятельности (ОКВЭД)", org.okved),
        (_TEXT["location"][form], org.address),
        ("Почтовый адрес", d.get("postal_address") or getattr(org, "postal_address", "")
         or org.address),
        (_TEXT["site"][form], site),
    ]

    t = doc.add_table(rows=len(rows) + 1, cols=2)
    t.style = "Table Grid"
    _fix_widths(t, (Cm(9.3), Cm(8.2)))
    head = t.rows[0]
    head.cells[0].merge(head.cells[1]).paragraphs[0].alignment = AL.CENTER
    head.cells[0].paragraphs[0].add_run("Сведения о лице, которое образовало отходы")

    for i, (label, value) in enumerate(rows, start=1):
        _set(t.cell(i, 0), label, AL.JUSTIFY)
        _set(t.cell(i, 1), str(value or "—"), AL.LEFT)
    return t


def _set(cell, text: str, align):
    p = cell.paragraphs[0]
    p.alignment = align
    p.add_run(text)


def _fix_widths(table, widths):
    """Жёсткая ширина колонок: без неё Word/LibreOffice «схлопывают» подписи.

    Ширину надо проставить до объединения ячеек и продублировать в разметке
    таблицы (tblLayout fixed), иначе автоподбор её игнорирует.
    """
    from docx.oxml.ns import qn

    table.autofit = False
    layout = table._tbl.tblPr.makeelement(qn("w:tblLayout"), {})
    layout.set(qn("w:type"), "fixed")
    table._tbl.tblPr.append(layout)
    for row in table.rows:
        for cell, width in zip(row.cells, widths):
            cell.width = width
    for column, width in zip(table.columns, widths):
        column.width = width


def _bottom_border(cell):
    """Линия под ячейкой — для строки подписи в грифе «УТВЕРЖДАЮ»."""
    from docx.oxml.ns import qn

    tc_pr = cell._tc.get_or_add_tcPr()
    borders = tc_pr.makeelement(qn("w:tcBorders"), {})
    bottom = borders.makeelement(qn("w:bottom"), {})
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:color"), "000000")
    borders.append(bottom)
    tc_pr.append(borders)


def _sorted_components(comps: list) -> list:
    """Форма требует состав в порядке убывания содержания компонентов;
    строки без числа (пометки) — в конце."""
    def key(c):
        try:
            return (0, -float(str(c.get("percent", "")).replace(",", ".").strip()))
        except (TypeError, ValueError):
            return (1, 0.0)
    return sorted([c for c in comps if isinstance(c, dict)], key=key)


def _fmt_pct(v) -> str:
    """Проценты как в протоколе и паспорте эколога: без хвостовых нулей —
    «23,1», «100», «12,25» (СР-ПАСП № 15, СР-СОСТ D18)."""
    from ecodoc.core.waste_refdata import fmt_pct
    return fmt_pct(v, trim=True)


def _roman(hazard_class) -> str:
    return {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}.get(int(hazard_class),
                                                            str(hazard_class))
