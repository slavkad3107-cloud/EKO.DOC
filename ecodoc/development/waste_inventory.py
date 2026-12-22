"""Инвентаризация отходов: отчёт по объекту (.docx) + перечень (.xlsx).
Служебный лист перечня «Чего не хватает» — только в черновике (GAPS_SHEET);
пробелы чистовика — в ответе окну (generate_all: gaps). Записи-дубли одного
кода ФККО массу не удваивают (collect по waste_agg.merge_same_code), пробел
«объедините записи» — same_code_gaps.

Первый документ контура «Разработка» по новой схеме: из него потом растут
ПНООЛР, журнал 1028, 2-ТП и кадастр — поэтому он идёт первым.

Официальной формы отчёта об инвентаризации отходов нет (это внутренний
документ природопользователя: ст. 11, 18 ФЗ-89; приказ Минприроды № 157 от
31.03.2025 касается инвентаризации ОБЪЕКТОВ РАЗМЕЩЕНИЯ, а не отходов).
Структура взята из практики (пример Profiz «Инвентаризация отходов
производства и потребления», 2020) и разделов ПНООЛР по приказу № 1021
от 07.12.2020 — там же графы таблиц «Сведения об отходах» (наименование,
код, класс, происхождение, агрегатное состояние, состав) и «Сведения о
хозяйственной деятельности» (сырьё → операция → продукция → отход →
обращение). Образцы и ссылки — Формы/Разработка/ИНВЕНТАРИЗАЦИЯ ОТХОДОВ/
ИСТОЧНИК.txt. № 1021 утратил силу с 01.09.2026 (приказ № 228, core/
forms_norms): структура прежняя, перечень НПА и вывод о нормативах — по дате
отчёта (report_date); таблица раздела 2 до 01.09.2026 ссылается на блок-схемы
п. 17 № 1021, после — без ссылки на МУ (ЗП-8); пункты ст. 18 ФЗ-89 — core/
applicability.FZ89_ST18; приказы учёта и паспортизации — на дату отчёта.

Данные берём из того, что уже собрано программой:
  * справки-акты (`ctx.waste_acts`) — что реально образуется и куда сдаётся,
    факт за отчётный год, объёмы и плотности;
  * движение (`ctx.wastes`) — массы за отчётный период, происхождение,
    агрегатное состояние (если заполнены);
  * паспорта (`ctx.extra['waste_passports']`) — класс опасности, состав,
    происхождение;
  * нормативы проекта (`ctx.extra['oos_wastes']`) — норматив образования
    т/год из ООС/ПНООЛР;
  * лабораторные протоколы (`ctx.extra['lab_results']`) — чем подтверждён класс.

Отсутствующее не выдумываем и плейсхолдеров в документ не ставим: там, где
данных нет, стоит нейтральная формулировка («—», «не указан», «принимается по
исходным данным предприятия»), а в gaps() — конкретно, чего не хватает и откуда
это взять. Агрегатное состояние — по 9–10 знакам кода ФККО
(waste_passport.aggregate_state), источник образования без данных — типовая
формулировка по группе ФККО (в gaps — «уточните процесс»).
"""
from __future__ import annotations

import datetime as _dt
import re
from collections import OrderedDict
from decimal import Decimal
from pathlib import Path

from ecodoc.core.models import IP_TITLE, ReportContext
from ecodoc.core import site_profile as SP
from ecodoc.render import xlsx

TITLE = "Инвентаризация отходов"
DOC_TITLE = "ОТЧЁТ ОБ ИНВЕНТАРИЗАЦИИ ОТХОДОВ ПРОИЗВОДСТВА И ПОТРЕБЛЕНИЯ"
NA = "—"                      # пустая ячейка таблицы
NOT_SET = "не указан"         # пустое поле в тексте
# гриф титула (волна C, З2): как у эколога — «УТВЕРЖДЕНО» (эталоны ПЭК и
# отчёта по инвентаризации того же разработчика, tests/etalon/
# waste_inventory.json); extra.waste_inventory.approval_word = «УТВЕРЖДАЮ»
APPROVAL_WORDS = ("УТВЕРЖДЕНО", "УТВЕРЖДАЮ")
DRAFT_PREFIX = "ЧЕРНОВИК_"
# реквизиты карточки, которые печатаются (страж core/org_guard решает, что
# скрыть: «чужое», блокирующее расхождение, заглушка — прочерк + gap)
_REQ_FIELDS = ("name", "short_name", "inn", "kpp", "ogrn", "okpo", "okved",
               "address", "director_name", "phone", "email")


def _today() -> _dt.date:
    """«Сегодня» программы (core/refdata.today) — год грифа и титула, дата
    отчёта по умолчанию: одно на все документы, тесты закрепляют его
    подменой; системная date.today() в обход него не берётся."""
    from ecodoc.core import refdata
    return refdata.today()

# Типовое происхождение по группам ФККО (первые знаки кода). Это подсказка
# для эколога (в gaps — «уточните процесс»): реальный процесс знает только
# предприятие. Формулировки — как в принятых ПНООЛР/паспортах
# («использование по назначению с утратой потребительских свойств» и т.п.).
ORIGIN_BY_PREFIX: list[tuple[str, str]] = [
    ("471", "замена отработанных ртутьсодержащих ламп (освещение помещений)"),
    ("48", "списание оргтехники, электрооборудования, аккумуляторов"),
    ("402", "износ спецодежды и текстильных изделий"),
    ("404", "использование деревянной тары и изделий из древесины с утратой "
            "потребительских свойств"),
    ("405", "использование бумажной и картонной упаковки"),
    ("43", "использование изделий из полимеров и упаковки с утратой "
           "потребительских свойств"),
    ("451", "использование изделий из стекла с утратой потребительских свойств"),
    ("46", "ремонт и обслуживание оборудования, списание металлических изделий"),
    ("406", "замена масел при обслуживании техники"),
    ("723", "очистка сточных вод (осадок очистных сооружений)"),
    ("729", "очистка сточных вод (осадок очистных сооружений)"),
    ("731", "жизнедеятельность персонала (отходы из жилищ)"),
    ("732", "жизнедеятельность персонала (выгребные ямы)"),
    ("733", "жизнедеятельность персонала, уборка помещений и территории"),
    ("81", "земляные и подготовительные работы"),
    ("82", "строительные, ремонтные и демонтажные работы"),
    ("83", "ремонт и разборка дорожных покрытий"),
    ("89", "строительные и ремонтные работы"),
    ("343", "строительные и ремонтные работы (бой строительных материалов)"),
    ("919", "обслуживание техники, ликвидация проливов нефтепродуктов"),
    ("921", "замена автомобильных шин при эксплуатации транспорта"),
    ("92", "эксплуатация и обслуживание автотранспорта"),
    ("4", "использование продукции по назначению с утратой потребительских "
          "свойств"),
    ("7", "жизнедеятельность персонала и обслуживание объекта"),
    ("9", "обслуживание оборудования и транспорта"),
]


def _num(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        d = Decimal(str(value).replace(",", "."))
    except Exception:
        return None
    return float(d) if d else None


def fmt_num(value, digits: int = 3) -> str:
    """Число для документа: 1.9 → «1,9», 179.2 → «179,2», None/0 → «—»
    (core/docx_base.num — одна обёртка оформления, Ф1: запятая, не больше
    digits знаков, значащие цифры не теряются)."""
    from ecodoc.core import docx_base
    return docx_base.num(value, digits, zero="—")


def _year(ctx: ReportContext) -> int:
    return int(ctx.period.year or 0)


def typical_origin(fkko: str) -> str:
    """Типовое происхождение по группе ФККО (пусто — если нет подсказки)."""
    code = (fkko or "").replace(" ", "")
    for prefix, text in ORIGIN_BY_PREFIX:
        if code.startswith(prefix):
            return text
    return ""


# ── процесс образования из ООС: процесс, а не пересказ наименования ─────────
# (ПЛ-26, сверка P2-12). Графу «источник (процесс)» таблицы отходов ООС
# пишет только ИИ-разбор (ai/analyzer, поле source_process); в табл. 7.5 ООС
# объекта А такой графы нет вовсе (ООС, лист таблицы отходов), и модель вернула
# в поле наименование отхода с искажениями: «Отходы пленки полиэтилена и
# издеев из него незагрязненные», «Отходы штукатурки затвердевший
# малооопасные», «Бумажная и картонная упаковка отходы упаковочной бумаги
# незагрязненные» (снимок ЭКОДОК-12). Такой текст — не процесс: строка идёт
# дальше, к справочнику по коду ФККО (waste_refdata.origin_for), как у отхода
# без данных ООС. Голое слово стадии («эксплуатация» у строк табл. 7.1 в
# фикстуре -7, «образуется в процессе эксплуатации» в -12) — тоже не процесс:
# стадия печатается отдельной пометкой, когда она различает строки перечня.
_STAGE_ONLY_RX = re.compile(
    r"^(?:\s*\b(?:образу\w*|в|во|при|ходе|процесс\w*|период\w*|стади\w*|на|"
    r"эксплуатац\w*|строительств\w*|объект\w*)\b)+\s*$")


def _plain(text) -> str:
    """Текст для сравнения: строчные, ё → е, без знаков и лишних пробелов."""
    s = str(text or "").lower().replace("ё", "е")
    return re.sub(r"\s+", " ", re.sub(r"[^0-9a-zа-я]+", " ", s)).strip()


def _stems5(text) -> list[str]:
    """Основы слов (первые 5 букв слов длиннее 3) — по порядку в тексте."""
    return [w[:5] for w in _plain(text).split() if len(w) > 3]


def process_repeats_name(proc, *names) -> bool:
    """Текст «процесса образования» — повтор наименования отхода (пересказ
    модели), а не процесс (ПЛ-26). Повтор — если после нормализации (_plain)
    по отношению к любому из names (наименование строки, каталога ФККО по
    коду, строки ООС):
      * совпадает; является началом наименования (обрезанный повтор, ≥ 12
        знаков) или совпадает с ним в первых 40 знаках; содержит наименование
        целиком («Бумажная и картонная упаковка отходы упаковочной бумаги
        незагрязненные» ⊃ «отходы упаковочной бумаги незагрязненные»);
      * близок посимвольно (difflib ≥ 0,9; от 0,75 — если текст начинается
        как отход, см. ниже: «…затвердевший малооопасные» — 0,965);
      * ≥ 60 % слов наименования есть в тексте (как waste_refdata.
        _names_alike), и текст начинается как отход — с первого слова
        наименования или со слова-признака отхода (protocol_tables.
        _WASTE_OBJECT_RX); у процесса первым стоит действие — «подметание
        территории гаража, автостоянки» при наименовании «Смет с территории
        гаража, автостоянки малоопасный» (ООС -6: difflib ровно 0,75, общих
        слов 60 %) повтором не считается, как и действие, по которому назван
        отход: «Корчевание пней» при «Отходы корчевания пней» (ООС
        объекта Б), «зачистка резервуаров» при «Шлам от зачистки
        резервуаров» — слово из середины наименования началом «как отход» не
        считается;
      * начинается со слова-признака отхода («Отходы», «Лом», «Мусор»,
        «Осадок», «Грунт», «Тара»…) и не меньше половины его основ — основы
        наименования (и таких основ хотя бы две: «Металлообработка» при «Лом
        черных металлов» — не повтор).
    Голое слово стадии (_STAGE_ONLY_RX) — тоже не процесс (True)."""
    import difflib

    p = _plain(proc)
    if not p:
        return False
    if _STAGE_ONLY_RX.match(p):
        return True
    try:
        from ecodoc.core.waste_refdata import _words
    except Exception:                                   # pragma: no cover
        def _words(s):
            return {w for w in _plain(s).split() if len(w) > 3}
    try:
        from ecodoc.parsers.protocol_tables import _WASTE_OBJECT_RX as waste_rx
    except Exception:                                   # pragma: no cover
        waste_rx = None
    waste_start = bool(waste_rx is not None and waste_rx.match(p))
    pw, ps = _words(p), _stems5(p)
    for name in names:
        n = _plain(name)
        if len(n) < 8:
            continue
        if p == n or (len(p) >= 12 and (n.startswith(p) or p[:40] == n[:40])) \
                or (len(n) >= 12 and n in p):
            return True
        n_stems = _stems5(n)
        ns = set(n_stems)
        # текст начинается как отход: со слова-признака или с ПЕРВОГО слова
        # наименования (не любого: «Корчевание пней» при «Отходы корчевания
        # пней», «зачистка резервуаров» при «Шлам от зачистки резервуаров» —
        # действие, по которому назван отход, а не его пересказ; ревью W1 № 2)
        like_name = waste_start or bool(ps and n_stems and ps[0] == n_stems[0])
        ratio = difflib.SequenceMatcher(None, p, n).ratio()
        if ratio >= 0.9 or (ratio >= 0.75 and like_name):
            return True
        nw = _words(n)
        common = nw & pw
        if nw and common and len(common) / len(nw) >= 0.6 \
                and (len(common) >= 2 or pw <= nw) and like_name:
            return True
        if waste_start:
            shared = set(ps) & ns
            if len(shared) >= 2 and 2 * len(shared) >= len(set(ps)):
                return True
    return False


def _origin_key(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower().replace("ё", "е")


def origin_is_program_cache(ctx: ReportContext, code: str, text, names=()) -> bool:
    """Происхождение в waste_details[код].origin записано самой программой, а
    не введено вручную (ревью W1 № 1, ПЛ-26): waste_passport.remember_details
    после выпуска паспортов кладёт туда то, что напечатал паспорт, —
    запись справочника паспортов (extra.waste_passports, первая по коду, в т. ч.
    строка ООС/ПНООЛР), происхождение движения отхода (WasteFlow.origin) либо
    формулировку waste_refdata.origin_for по коду и наименованию (с эталоном
    ORIGIN_EXACT); прежние версии — типовые формулировки справочника
    (waste_refdata.is_program_origin). Такой текст инвентаризация не считает
    ручным вводом: графа «процесс» идёт своей цепочкой (паспорт → процесс ООС →
    справочник), и её текст не зависит от того, выпущены ли уже паспорта.
    Признака «введено вручную» в базе нет, поэтому сверка по тексту: ручной
    ввод, дословно совпавший с формулировкой программы, тоже считается кэшем —
    при процессе ООС печатается процесс (он выше справочника), без него —
    тот же текст справочника."""
    from ecodoc.core import waste_refdata as R
    from ecodoc.core.waste_agg import norm_fkko

    key = _origin_key(text)
    if not key:
        return False
    code = norm_fkko(code or "")
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    flows = [w for w in ctx.wastes if code and norm_fkko(w.fkko_code) == code]
    all_names = list(dict.fromkeys([str(n) for n in names if n]
                                   + [str(w.name) for w in flows if w.name] + [""]))
    known: set[str] = set()
    for n in all_names:
        try:
            if R.is_program_origin(text, code, n):
                return True
            known.add(_origin_key(R.origin_for(code, n)))
        except Exception:                               # pragma: no cover
            continue
    for p in extra.get("waste_passports") or []:
        if code and isinstance(p, dict) and norm_fkko(str(p.get("fkko") or "")) == code:
            known.add(_origin_key(p.get("origin")))
    known.update(_origin_key(getattr(w, "origin", "")) for w in flows)
    known.discard("")
    return key in known


def main_object(ctx: ReportContext):
    """Площадка документа, включая единственный объект с неполной карточкой."""
    return SP.document_site(ctx)[0]


def site_address(ctx: ReportContext) -> str:
    return SP.document_site(ctx)[1]


def object_address(ctx: ReportContext, cadastral: bool = True) -> str:
    """Адрес для титула и раздела 1. Юридический адрес помечается в doc_gaps."""
    profile = SP.site_profile(ctx)
    address = site_address(ctx)
    if address != profile["address"]:
        # Сохраняем исходную запись, в том числе название промзоны без дома.
        return f"{address} (по карточке объекта, проверьте формат адреса)"
    if profile["substituted"]:
        return f"не указан (подставлен юридический адрес организации — {address})"
    return SP.address_line(profile, cadastral=cadastral)


def site_stage(ctx: ReportContext) -> str:
    """Стадия площадки для документа: «строительство» | «эксплуатация» | «*»
    («все» — решение пользователя) | "" (не выбрана: действующий объект без
    признаков стройки — завод с ООС реконструкции цеха, котельная).

    Правило ядра (sanitize_sources.site_stage: extra.site_stage, РНС /
    «подлежит постановке на учёт», явные источники стройки) и паспортов
    (waste_passport.site_stage): площадка без объекта на учёте и без учётных
    источников, у которой ООС перечисляет отходы стадии «строительство», —
    стройка (иначе ООС стройки без карточки объекта получал бы нормативы
    эксплуатации)."""
    try:
        from ecodoc.core import sanitize_sources as ss
    except Exception:
        return ""
    try:
        st = ss.site_stage(ctx)
    except Exception:
        st = ""
    if st:
        return st
    try:
        from ecodoc.development.waste_passport import site_stage as passport_stage
        return ss.norm_stage(passport_stage(ctx))
    except Exception:
        return ""


def oos_stage(ctx: ReportContext) -> str:
    """Стадия строк таблиц отходов ООС/ПНООЛР, которые дают норматив, объём,
    цель накопления и получателя (замечание ревью W1 № 1): у стройплощадки —
    «строительство»; иначе (эксплуатация, стадия не выбрана, «все») —
    «эксплуатация»: строительная стадия (реконструкция цеха) у площадки без
    признаков стройки не подходит, а норматив печатается в т/год."""
    from ecodoc.core import sanitize_sources as ss
    return ss.STAGE_BUILD if site_stage(ctx) == ss.STAGE_BUILD else ss.STAGE_OPER


def _stage_of(value) -> str:
    """Стадия строки ООС/МВНО к одному слову («строительство» /
    «эксплуатация»); пусто — стадии нет."""
    try:
        from ecodoc.core import sanitize_sources as ss
        return ss.norm_stage(value)
    except Exception:
        return str(value or "").strip().lower()


def is_construction(ctx: ReportContext) -> bool:
    """Площадка отчитывается по стадии «строительство» (site_stage — правило
    ядра, как у программы ПЭК, плюс ООС стройки без объекта на учёте, как у
    паспортов): титул «для строительной площадки», норматив «т/период» — та
    же стадия, по которой collect() выбирает строки ООС."""
    try:
        from ecodoc.core import sanitize_sources as ss
        return site_stage(ctx) == ss.STAGE_BUILD
    except Exception:
        return False


def mass_unit(ctx: ReportContext) -> str:
    """«т/период» у стройплощадки (ООС даёт массу за период строительства,
    план 1.13), иначе «т/год»."""
    return "т/период" if is_construction(ctx) else "т/год"


def protocol_owners(extra: dict) -> dict:
    """Файл-источник протокола → ИНН заказчиков составов из него (как у
    паспортов: waste_passport._file_customers). Публичная — её берут чекер
    и protocol_owner(…, owners); прежнее частное имя _protocol_owners —
    синоним."""
    try:
        from ecodoc.development.waste_passport import _file_customers
        return _file_customers(extra)
    except Exception:
        return {}


_protocol_owners = protocol_owners          # прежнее имя (синоним)


def protocol_owner(lab: dict, org, owners: dict | None = None) -> int:
    """Чей протокол — как у паспортов этапа 2 (В-006 п. 22): 0 — своего
    заказчика, 1 — не определить, 2 — другого лица. Сначала заказчик самой
    записи (waste_refdata.customer_rank: ИНН, иначе наименование); у записи
    без заказчика (биотест «-ТОтх», где заказчик не читается) — по файлу:
    чей состав в том же файле-источнике."""
    from ecodoc.core.waste_refdata import customer_rank
    rank = customer_rank(lab, org)
    if rank != 1:
        return rank
    try:
        from ecodoc.parsers.protocol_tables import src_file
        f = src_file(lab.get("_src"))
    except Exception:
        f = ""
    inns = (owners or {}).get(f, set()) if f else set()
    our = re.sub(r"\D", "", str(getattr(org, "inn", "") or ""))
    if inns and our:
        return 0 if our in inns else 2
    return 1


def _foreign_who(lab: dict, extra: dict, owners: dict) -> str:
    """«ООО «Другое лицо» (ИНН NNNNNNNNNN)» — заказчик чужого протокола: из
    самой записи, иначе заказчики составов того же файла."""
    from ecodoc.core.waste_refdata import customer_label
    who = customer_label(lab)
    if who:
        return who
    try:
        from ecodoc.parsers.protocol_tables import src_file
        f = src_file(lab.get("_src"))
    except Exception:
        return ""
    inns = sorted(owners.get(f, set()))
    labels: dict[str, str] = {}
    for x in extra.get("lab_results") or []:
        if (isinstance(x, dict) and src_file(x.get("_src")) == f
                and str(x.get("customer_inn") or "") in inns and x.get("customer")):
            labels.setdefault(str(x["customer_inn"]), customer_label(x))
    return "; ".join(labels.get(i) or f"ИНН {i}" for i in inns)


def _oos_by_code(ctx: ReportContext) -> "OrderedDict[str, list[dict]]":
    """Строки таблиц отходов ООС/ПНООЛР по коду ФККО в порядке выбора: стадии
    площадки (oos_stage) → без стадии → другой стадии; внутри — как в базе."""
    from ecodoc.core.waste_agg import norm_fkko
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    items = [x for x in (extra.get("oos_wastes") or []) if isinstance(x, dict)]
    if not items:
        return OrderedDict()
    pref = oos_stage(ctx)

    def rank(x: dict) -> int:
        st = _stage_of(x.get("stage"))
        return 0 if st == pref else (1 if not st else 2)

    out: "OrderedDict[str, list[dict]]" = OrderedDict()
    for ow in sorted(items, key=rank):
        code = norm_fkko(ow.get("fkko", ""))
        if code:
            out.setdefault(code, []).append(ow)
    return out


def oos_chosen(ctx: ReportContext) -> dict[str, dict]:
    """{код ФККО: строка таблицы отходов ООС/ПНООЛР, давшая норматив} — то
    же правило, что у collect(): строка стадии площадки, иначе без стадии,
    иначе другой стадии (запасная); первая с массой. Для документов, которые
    берут из той же строки объём, страницу и цели (ПНООЛР)."""
    out: dict[str, dict] = {}
    for code, items in _oos_by_code(ctx).items():
        chosen = next((x for x in items if _num(x.get("mass_t")) is not None), None)
        if chosen is not None:
            out[code] = chosen
    return out


def _doc_stages(ctx: ReportContext, rows: list[dict]) -> set[str]:
    """Стадии строк ООС в перечне документа (стадия строки — та, что дала
    норматив, иначе процесс): по тому же правилу, что pek_program.rows_waste
    (перечень документа, document_rows) — у выбранной стадии площадки строка,
    у которой в ООС есть только другие стадии и нет факта, в документ не
    входит; стадия не выбрана или «все» — входят все."""
    try:
        from ecodoc.core import sanitize_sources as ss
        stage = ss.site_stage(ctx)
        if stage == ss.STAGE_ALL:
            stage = ""
    except Exception:
        stage = ""
    by_code = _oos_by_code(ctx) if stage else {}
    out: set[str] = set()
    for r in rows:
        st = _stage_of(r.get("norm_stage") or r.get("origin_stage") or "")
        if not st:
            continue
        if stage:
            own = {_stage_of(x.get("stage")) for x in by_code.get(r.get("fkko") or "", [])} - {""}
            has_fact = bool(r.get("fact_years")) or bool(r.get("operations")) \
                or (r.get("generated") or 0) > 0
            if own and stage not in own and not has_fact:
                continue
        out.add(st)
    return out


def _merge_notes(ctx: ReportContext) -> tuple[list, list[dict]]:
    """Записи движения перечня (ctx.wastes) по общему правилу форм
    waste_agg.merge_same_code: (строки — по одной на код, сведения о повторах).
    Запись не по модели WasteFlow (нет граф движения) — перечень как есть,
    без сведений: документ не падает."""
    from ecodoc.core.waste_agg import merge_same_code
    wastes = list(ctx.wastes or [])
    try:
        return merge_same_code(wastes)
    except (AttributeError, TypeError, ArithmeticError, ValueError):
        return wastes, []


def _merged_wastes(ctx: ReportContext) -> list:
    """Строки движения для числовых граф collect (_merge_notes)."""
    return list(_merge_notes(ctx)[0])


def same_code_gaps(ctx: ReportContext) -> list[str]:
    """Пробелы о записях одного кода ФККО в перечне отходов — те же слова,
    что причины ЧЕРНОВИК_ форм отчётности (waste_agg.same_code_draft_reasons):
    записи-дубли с движением («код … записан в перечне дважды с одинаковыми
    данными — объедините записи (вкладка ОТХОДЫ)») и разные классы опасности
    в записях кода. Дубли без движения (все графы 0) — не пробел. Для
    документов разработки, которые печатают отходы по перечню (collect):
    инвентаризация, письмо ТУ, программа ПЭК, ПНООЛР, ДВОС, заявка НВОС."""
    from ecodoc.core.waste_agg import same_code_draft_reasons
    return list(dict.fromkeys(same_code_draft_reasons(_merge_notes(ctx)[1])))


def collect(ctx: ReportContext) -> list[dict]:
    """Свести перечень отходов объекта из всех источников.

    Ключи строки (старые сохранены — их читают ПЭК/ДВОС/ООС/таблички):
      fkko, name, hazard, generated, transferred, operations, receivers,
      composition, passport, protocols;
    новые: agg (агрегатное состояние), origin, origin_typical (True — из
      справочника, надо уточнить), norm_t (норматив из ООС/ПНООЛР),
      fact_year (т по актам за отчётный год; акт без года — акт отчётного
      периода, как в движении отходов waste_agg._in_period — ЗБ-3),
      fact_years {год: т} (только акты с годом), fact_undated (т по актам
      без года — уже в fact_year, в fact_years не входит),
      volume_m3, density, licenses, has_biotest, has_kha;
    волна C (З2, И5, И6, И4, И7):
      norm_m3 / norm_density / norm_stage / norm_src — объём, плотность, стадия
        («строительство» / «эксплуатация» / "" — без стадии) и документ-источник
        той же строки ООС, что дала норматив (oos_chosen: стадии площадки, иначе
        без стадии, иначе другой стадии — запасная); norm_m3_calc — объём
        пересчитан «по плотности ООС» (в ООС его нет);
      oos_handling / oos_receiver / oos_license — цель накопления, получатель и
        лицензия из таблицы и сносок ООС (receivers/licenses — по-прежнему
        только акты: их читают ТУ и ПНООЛР);
      protocols — без протоколов другого заказчика (В-006 п. 22); номер записи
        с сомнением (ocr_no_unsure) — как прочитан, с пометкой «[номер
        протокола прочитан нечётко — сверьте с протоколом]» (waste_passport.
        protocol_ref), биотест с расхождением выводов листов (result_doubt) —
        без результата, с пометкой; такие свои записи — в protocols_unsure
        [{label, reason, foreign, bio}] (причина черновика, unsure_reasons —
        PROT-1, F:prot-3),
        protocols_foreign [{number, label, customer}] — протоколы другого лица
        для строки пробела (номер с сомнением — без номера, label «протокол
        состава от <дата> (номер прочитан нечётко)»; черновиком документ не
        делают), protocol_code_conflicts
        {подпись протокола: код в протоколе} (код протокола другой, та же
        подгруппа ФККО и основа имени — показывать, не решать: В-006 п. 3);
      composition_plain — состав без служебной пометки неполноты,
        composition_mark — сама пометка («[состав распознан не полностью: …]»);
        composition_incomplete — состав в чистовик не идёт (прочерк): распознан
        не полностью либо (ПЛ-34) сумма строк протокола 99–101 %, но не 100 —
        тогда composition_sum_mismatch (причина waste_passport.sum_mismatch_reason)
        и composition_src (файл и лист протокола).
    Агрегатное состояние из ручных реквизитов — новый ключ aggregate_state и
    старый кириллический (waste_passport.agg_state_of; ЗА-49: базы прежних
    версий до генерации паспорта давали состояние по ФККО вместо ручного).
    ПЛ-26 (P2-12): origin_src — «оос» (процесс из таблицы отходов ООС) /
      «фкко» (справочник по коду); origin_stage — стадия строки ООС, давшей
      процесс. Процесс ООС, повторяющий наименование отхода, не берётся
      (process_repeats_name), пометка «(стадия: …)» — только при строках
      разных стадий в перечне: текст графы не зависит от того, выпущены ли
      уже паспорта (waste_details[код].origin). Происхождение, которое туда
      записала сама программа (паспорт: origin_for / справочник паспортов —
      origin_is_program_cache), ручным вводом не считается (ревью W1 № 1).
    """
    from ecodoc.core.waste_agg import act_in_period, act_period, norm_fkko, report_period
    from ecodoc.core.waste_refdata import catalog_name, origin_for
    from ecodoc.development.waste_passport import agg_state_of, aggregate_state

    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    rows: "OrderedDict[str, dict]" = OrderedDict()
    from ecodoc.intake.classify import PROJECT_KINDS
    # запись из ООС/ПНООЛР (_kind проектный) — сведения об отходе, но не
    # паспорт: «Паспорт: есть» по строке ООС (сводка проверки объектов, Е13)
    passports = {norm_fkko(p.get("fkko", "")): p
                 for p in extra.get("waste_passports", [])
                 if isinstance(p, dict)
                 and str(p.get("_kind") or "").lower() not in PROJECT_KINDS}
    year = _year(ctx)
    quarter = report_period(ctx)[1]          # ПЛ-221: тот же период, что у движения

    def slot(code: str, name: str) -> dict:
        key = code or (name or "").lower()
        return rows.setdefault(key, {
            "fkko": code, "name": name, "hazard": 0, "generated": 0.0,
            "transferred": 0.0, "operations": [], "receivers": [],
            "composition": "", "passport": False, "protocols": [],
            "agg": "", "origin": "", "origin_typical": False,
            "norm_t": None, "fact_year": 0.0, "fact_years": {}, "fact_undated": 0.0,
            "volume_m3": 0.0, "density": None, "licenses": [],
            "has_biotest": False, "has_kha": False,
            "norm_m3": None, "norm_density": None, "norm_m3_calc": False,
            "norm_stage": None, "norm_src": "", "oos_handling": "", "oos_receiver": "",
            "oos_license": "", "protocols_foreign": [],
            "protocol_code_conflicts": {}, "composition_plain": "",
            "protocols_unsure": []})

    # записи движения перечня: описательные признаки (наименование, класс,
    # происхождение, агрегатное состояние, состав) — по ВСЕМ записям кода
    # (первое непустое: признак, заданный только во второй записи, не
    # теряется); числовые графы — по строкам общего правила форм
    # waste_agg.merge_same_code (ЗП-10): записи-дубли одного кода (все графы
    # движения и признаки совпадают) — без удвоения, разные записи — сумма;
    # записи без кода — дубли с тем же наименованием так же (X9-6). Причины
    # «объедините записи» — same_code_gaps (gaps / doc_gaps / ТУ)
    for w in ctx.wastes:
        code = norm_fkko(w.fkko_code)
        r = slot(code, w.name or "")
        r["name"] = r["name"] or w.name or ""
        r["hazard"] = r["hazard"] or int(w.hazard_class or 0)
        r["origin"] = r["origin"] or (w.origin or "").strip()
        r["agg"] = r["agg"] or (w.aggregate_state or "").strip()
        if w.composition and not r["composition"]:
            r["composition"] = w.composition.strip()
    for w in _merged_wastes(ctx):
        r = slot(norm_fkko(w.fkko_code), w.name or "")
        r["generated"] += _num(w.generated) or 0.0
        r["transferred"] += _num(w.transferred) or 0.0

    # акт с другим кодом той же группы ФККО и тем же наименованием, что у
    # проектного отхода (ООС), — та же строка «норматив/факт», не второй
    # отход (объект А: 8 11 111 12 49 5 по акту ↔ 8 11 100 01 49 5 по ООС);
    # код акта остаётся пометкой act_fkko / code_note (план 2.1 П5)
    from ecodoc.core.waste_agg import act_code_map, carrier_duplicates, carrier_rule
    remap = act_code_map(ctx)
    # Х-204: акт без вида обращения, совпадающий по коду, массе и периоду с
    # актом полигона (возможно, акт перевозчика), — не второй факт: тот же
    # отбор, что у движения (aggregate_acts), иначе факт по актам перечня
    # (программа ПЭК, ТУ, инвентаризация) удваивался бы при верном движении
    carrier = carrier_duplicates(ctx.waste_acts) if carrier_rule(ctx) != "sum" else {}
    for a in ctx.waste_acts:
        if id(a) in carrier:
            continue
        code = norm_fkko(a.fkko_code)
        act_code = code
        code = remap.get(code, code)
        r = slot(code, a.name or "")
        if act_code != code:
            r["act_fkko"] = act_code
            r["code_note"] = ("код в акте отличается от кода в проекте — сверьте код "
                              "в акте и в проекте")
        r["name"] = r["name"] or a.name or ""
        r["hazard"] = r["hazard"] or int(a.hazard_class or 0)
        if a.operation and a.operation not in r["operations"]:
            r["operations"].append(a.operation)
        if a.receiver and a.receiver not in r["receivers"]:
            r["receivers"].append(a.receiver)
        if a.license and a.license not in r["licenses"]:
            r["licenses"].append(a.license)
        ay = act_period(a)[0]
        m = _num(a.mass) or 0.0
        if ay:
            r["fact_years"][ay] = r["fact_years"].get(ay, 0.0) + m
        # факт периода — ТЕМ ЖЕ отбором, что движение отходов (core/waste_agg.
        # act_in_period = _in_period → WasteFlow.generated, строка 4.2 отчёта
        # ПЭК, журнал, 2-ТП): годовой период — акты своего года и акт без года
        # как акт отчётного периода (ЗБ-3: акт 350 т «2 кв. 2026» и акт 3,5 т
        # без даты того же кода — 353,5 т и здесь, и в движении); квартальный
        # (ctx.period.quarter) — только акты этого квартала, акт без даты и
        # квартала — нет (ПЛ-221, Х-67 п. 2: было — факт за год при движении за
        # квартал). В разбивку по годам (fact_years) акт без года не идёт — год
        # не известен; его масса отдельно в fact_undated. Без отчётного года
        # факт по актам не считается вовсе (как раньше) — берётся движение
        if year and m and act_in_period(a, year, quarter):
            r["fact_year"] = round(r["fact_year"] + m, 9)
            if not ay:
                r["fact_undated"] = round(r["fact_undated"] + m, 9)
        r["volume_m3"] += _num(a.volume_m3) or 0.0
        if r["density"] is None and _num(a.density):
            r["density"] = _num(a.density)

    for code, p in passports.items():
        r = slot(code, p.get("name", ""))
        r["passport"] = True
        r["hazard"] = r["hazard"] or int(p.get("hazard_class") or 0)
        r["origin"] = r["origin"] or str(p.get("origin") or "").strip()
        r["agg"] = r["agg"] or str(p.get("aggregate_state") or "").strip()
        comps = [c for c in (p.get("components") or []) if isinstance(c, dict)]
        if comps and not r["composition"]:
            r["composition"] = _composition_text(comps, r.setdefault("composition_skipped", {}))
            # насыпная плотность среди строк состава (скан паспорта, ИИ, ООС) —
            # свойство отхода, не компонент: в состав не идёт; в графу
            # плотности — только если та пуста (ниже, после актов и ООС)
            _passport_density(r, comps)

    # ручные реквизиты отхода (вкладка ОТХОДЫ) — главнее ИИ-разбора; паспорт,
    # который сформировала сама программа (passport_generated_at), считается
    # (замечание эколога 08.09.2026) — с пометкой «нужен утверждённый»
    details = extra.get("waste_details") or {}
    generated_all = str(extra.get("passports_generated_at") or "").strip()
    drafts: set[str] = set()
    if isinstance(details, dict):
        for code, d in details.items():
            if not isinstance(d, dict):
                continue
            r = rows.get(norm_fkko(code))
            if r is None:
                continue
            # происхождение, которое записала сама программа при выпуске
            # паспортов (remember_details), — кэш, а не ручной ввод: иначе
            # графа менялась бы после паспортов (процесс ООС → справочник по
            # коду; ревью W1 № 1, ПЛ-26). Такое значение не применяется —
            # строка проходит свою цепочку (паспорт → процесс ООС → справочник)
            if d.get("origin") and not origin_is_program_cache(
                    ctx, r["fkko"] or norm_fkko(code), d["origin"], (r["name"],)):
                r["origin"] = str(d["origin"]).strip()
            # новый ключ aggregate_state, затем старый «агрегатное состояние и
            # физическая форма» (ЗА-49: база прежней версии до генерации
            # паспорта давала «Прочие дисперсные системы» по ФККО вместо ручного)
            agg = agg_state_of(d)
            if agg:
                r["agg"] = agg
            gen = str(d.get("passport_generated_at") or "").strip()
            if gen:
                r["passport_generated"] = gen
            else:
                # запись есть, даты паспорта нет — программа выпустила только
                # ЧЕРНОВИК_ (waste_passport.remember_details), это не паспорт
                drafts.add(norm_fkko(code))
    if generated_all:
        for r in rows.values():
            if r["hazard"] in (1, 2, 3, 4) and not r["passport"] and r["fkko"] \
                    and r["fkko"] not in drafts:
                r.setdefault("passport_generated", generated_all)

    # нормативы образования из таблиц ООС/ПНООЛР — строки стадии площадки
    # главнее (oos_stage: стройка — «строительство», иначе «эксплуатация»;
    # замечание ревью W1 № 1: раньше строительные шли первыми при любой
    # стадии — завод с ООС реконструкции получал норматив, получателя и
    # лицензию стройки в графе «т/год»), затем строки без стадии; строка
    # другой стадии — только если других у отхода нет (запасная, как в ПНООЛР:
    # gap о стадии — в doc_gaps). Процесс образования — из графы ООС
    # «источник (процесс)».
    for code, items in _oos_by_code(ctx).items():
        r = rows.get(code)
        if r is None:
            continue
        chosen = next((x for x in items if _num(x.get("mass_t")) is not None), None)
        if chosen is not None:
            r["norm_t"] = _num(chosen.get("mass_t"))
            # объём и плотность — той же строки ООС, что и норматив (И5):
            # стадии не смешиваются (ТКО: 0,898 т / 7,92 м³ стройки, не 11 м³
            # эксплуатации)
            r["norm_stage"] = _stage_of(chosen.get("stage"))
            r["norm_src"] = re.sub(r"\s+", " ", str(chosen.get("src") or "")).strip()
            if _num(chosen.get("volume_m3")):
                r["norm_m3"] = _num(chosen.get("volume_m3"))
            if _num(chosen.get("density")):
                r["norm_density"] = _num(chosen.get("density"))
        # цель накопления, получатель и лицензия из таблицы и сносок ООС
        # (И6, З10) — той же стадии, что норматив (строка норматива первой)
        lead = chosen if chosen is not None else items[0]
        same = [lead] + [x for x in items if x is not lead
                         and _stage_of(x.get("stage")) == _stage_of(lead.get("stage"))]
        for key, src in (("oos_handling", "handling"), ("oos_receiver", "receiver"),
                         ("oos_license", "license")):
            for ow in same:
                val = re.sub(r"\s+", " ", str(ow.get(src) or "")).strip()
                if val:
                    r[key] = val
                    break
        for ow in items:
            if not r["volume_m3"] and _num(ow.get("volume_m3")):
                r["volume_m3"] = _num(ow.get("volume_m3")) or 0.0
            if r["density"] is None and _num(ow.get("density")):
                r["density"] = _num(ow.get("density"))
        # процесс образования (ПЛ-26) — из строк ООС той же стадии, что дала
        # норматив (стадии не смешиваются, как объём и получатель), и только
        # настоящий процесс: пересказ наименования отхода от модели и голое
        # слово стадии отбрасываются (process_repeats_name) — строка идёт к
        # справочнику по коду ФККО ниже. Порядок источников прежний: ручной
        # ввод → паспорт → сведения паспорта → процесс ООС → справочник →
        # типовой. Пометка «(стадия: …)» — только когда в перечне строки
        # разных стадий (ниже, после сбора всех строк)
        if not r["origin"]:
            names = (r["name"], catalog_name(code))
            for ow in same:
                proc = re.sub(r"\s+", " ", str(ow.get("source_process") or ow.get("process")
                                               or ow.get("source") or "")).strip()
                if not proc or process_repeats_name(
                        proc, *names, ow.get("name"), ow.get("doc_name")):
                    continue
                r["origin"], r["origin_src"] = proc, "оос"
                r["origin_stage"] = str(ow.get("stage") or "").strip()
                break

    # состав — теми же сведениями, что идут в паспорт (протокол состава:
    # таблица > ИИ-строки; паспорт; ООС), с пометкой неполноты
    if ctx.wastes:
        from ecodoc.development import waste_passport as wp
        for w in ctx.wastes:
            code = norm_fkko(w.fkko_code)
            r = rows.get(code or (w.name or "").lower())
            if r is None or r["composition"]:
                continue
            try:
                d = wp._details(ctx, w)
            except Exception:
                continue
            comps = d.get("components") or []
            skipped = r.setdefault("composition_skipped", {})
            if comps and skipped.get(SHARE_OVER_100) and \
                    str(d.get("_comp_kind") or "") not in ("protocol", "manual"):
                # М9-69 (замечание ревьюера ЗП-10): состав паспорта уже разобран
                # выше и отброшен (доля больше 100 %) — тот же паспорт,
                # пересчитанный к 100 % (normalize_components), даёт числа,
                # которых в паспорте нет («Добавка 0,03%» вместо «250»), и
                # противоречит справке notes: графа — прочерк, причина — gaps
                continue
            if comps:
                # пометка неполноты хранится в базе с точкой («распознано
                # 51.5 %») — в графе документа проценты с запятой (Ф1)
                from ecodoc.core.docx_base import pct_comma
                # справка notes описывает то, что стоит в графе: отброшенные
                # строки паспорта сменяются строками источника, который
                # графу заполняет (протокол, ручной ввод)
                skipped.pop(SHARE_OVER_100, None)
                r["composition_plain"] = _composition_text(comps, skipped)
                r["composition_mark"] = pct_comma(d["_comp_mark"]) if d.get("_comp_mark") else ""
                # ПЛ-34 (ревью B8): состав протокола лаборатории с суммой
                # 99–101 %, но не 100, — числами протокола без пересчёта
                # (паспорт и справка — ЧЕРНОВИК_); в перечне и ПНООЛР — как
                # неполный: в чистовике графа «Состав» — прочерк, в черновике —
                # числа протокола с пометкой, причина — в gaps
                mismatch = "" if d.get("_comp_incomplete") else \
                    str(d.get("_sum_mismatch") or "").strip()
                if mismatch:
                    r["composition_sum_mismatch"] = mismatch
                    r["composition_src"] = str(d.get("_lab_src") or "").strip()
                    r["composition_mark"] = (f"[{mismatch}: числа как в протоколе, "
                                             f"без пересчёта к 100 %]")
                r["composition"] = r["composition_plain"] + (
                    f" {r['composition_mark']}" if r["composition_mark"] else "")
                r["composition_incomplete"] = bool(d.get("_comp_incomplete")) or bool(mismatch)

    # протокол/биотест привязывается к отходу так же, как в паспорте
    # (waste_refdata.protocol_matches_waste: код ФККО протокола либо
    # наименование целиком/по основе слов); пустой объект или обобщённое
    # «Отходы» не совпадает ни с чем — раньше один биотест «Объект: Отходы»
    # приписывался всем строкам V класса (ревью Opus В7)
    # Протокол другого заказчика (сшивка лаборатории Л с протоколами «для
    # другого юрлица» в площадке организации П) в документ не идёт и класс не подтверждает —
    # только пометка в gaps (В-006 п. 22, СР-ЗАЯВ И7; как у паспортов).
    from ecodoc.core.waste_refdata import protocol_code_conflict, protocol_matches_waste
    from ecodoc.development.waste_passport import protocol_ref
    from ecodoc.parsers.protocol_tables import is_biotest_kind
    owners = protocol_owners(extra)
    foreign_seen: dict[int, set] = {}
    for lab in extra.get("lab_results", []):
        if not isinstance(lab, dict):
            continue
        kind = str(lab.get("kind") or "")
        bio_kind = is_biotest_kind(kind)
        kinds = ("биотест", "токсик") if bio_kind else None
        owner = None
        for r in rows.values():
            if protocol_matches_waste(lab, r["fkko"], r["name"] or "", kinds=kinds):
                if owner is None:
                    owner = protocol_owner(lab, ctx.organization, owners)
                if owner == 2:
                    # протокол другого лица документ не печатает — только
                    # строка пробела о чужих протоколах (В-006 п. 22). Номер с
                    # сомнением (ocr_no_unsure) в ней сырым не печатается:
                    # «протокол состава от 01.03.2025 (номер прочитан
                    # нечётко)»; черновиком документ такая запись не делает —
                    # снять сомнение в чужом протоколе пользователь не может, а
                    # документ его не использует
                    no, flabel = _foreign_entry(lab, bio_kind)
                    # повтор — по сырому номеру и дате протокола (М7-43): два
                    # разных чужих протокола одной даты с сомнением в номере —
                    # две записи с одной подписью, а не одна
                    fkey = (("n", no) if no else
                            ("u", str(lab.get("protocol_no_raw") or lab.get("protocol_no")
                                      or "").strip(), str(lab.get("date") or "").strip(), flabel))
                    seen = foreign_seen.setdefault(id(r), set())
                    if (no or flabel) and fkey not in seen:
                        seen.add(fkey)
                        r["protocols_foreign"].append(
                            {"number": no, "label": flabel,
                             "customer": _foreign_who(lab, extra, owners)})
                    if bio_kind and (no or flabel):
                        # чужой биотест уже назван строкой пробела о чужих
                        # протоколах — строка lab_gaps «… выписано на …» о нём
                        # же в gaps не повторяется (PROT7-1)
                        r["foreign_biotest"] = True
                    continue
                # «биотест № N.26-1-ТОтх от ДД.ММ.ГГГГ: не оказывает» вместо
                # голого «биотест» (записи из protocol_tables.biotest_records);
                # номер с сомнением (ocr_no_unsure, П4-7 → PROT-1) — как прочитан,
                # с пометкой «[номер протокола прочитан нечётко — сверьте с
                # протоколом]» (waste_passport.protocol_ref), документ — ЧЕРНОВИК_
                label = kind
                ref = protocol_ref(lab)
                if ref:
                    label += f" {ref}"
                if "био" in kind.lower() and lab.get("result_doubt"):
                    # выводы листов протокола расходятся (protocol_tables.
                    # _dedupe_biotests, П4-R5): результат не печатается как
                    # подтверждение — пометка и ЧЕРНОВИК_ (F:prot-3)
                    label += f" [{_RESULT_DOUBT_MARK}]"
                elif lab.get("result") and "био" in kind.lower():
                    label += f": {lab['result']}"
                if label and label not in r["protocols"]:
                    r["protocols"].append(label)
                _note_unsure(r, lab, label, foreign=False, bio=bio_kind)
                # код протокола другой, но той же подгруппы и с той же основой
                # имени (осадок: ООС 7 23 102 02 39 4 ↔ протокол 7 23 101 01 39 4)
                tcode = protocol_code_conflict(lab, r["fkko"], r["name"] or "")
                if tcode and label:
                    r["protocol_code_conflicts"].setdefault(label, tcode)
                low = kind.lower()
                if "био" in low:
                    r["has_biotest"] = True
                if "кха" in low or "хим" in low:
                    r["has_kha"] = True

    # «(стадия: …)» у процесса из ООС — только когда в перечне документа строки
    # разных стадий (ПЛ-26 б): у площадки одной стадии процесс печатается без
    # пометки, как в эталоне (служебные пометки — только в черновике)
    if len(_doc_stages(ctx, list(rows.values()))) > 1:
        for r in rows.values():
            st = r.get("origin_stage") or ""
            if r.get("origin_src") == "оос" and st and st.lower() not in r["origin"].lower():
                r["origin"] += f" (стадия: {st})"

    for r in rows.values():
        # класс опасности из последней цифры кода, если иначе неизвестен
        if not r["hazard"] and len(r["fkko"]) == 11 and r["fkko"][-1].isdigit():
            r["hazard"] = int(r["fkko"][-1])
        if not r["agg"]:
            r["agg"] = aggregate_state(r["fkko"])
        if not r["origin"]:
            # формулировка справочника по коду ФККО (как в паспорте:
            # waste_refdata.origin_for) — это не пробел; типовая по группе с
            # пометкой «уточните» — только у позиции без кода
            t = origin_for(r["fkko"], r["name"]) if r["fkko"] else ""
            if t:
                r["origin"], r["origin_src"] = t, "фкко"
            else:
                t = typical_origin(r["fkko"]) or origin_for("", r["name"])
                if t:
                    r["origin"], r["origin_typical"] = t, True
        # плотность из пары т + м³ актов, если не задана явно
        if r["density"] is None and r["volume_m3"] and r["transferred"]:
            d = r["transferred"] / r["volume_m3"]
            if 0.05 <= d <= 8:
                r["density"] = round(d, 3)
        # насыпная плотность из строки состава паспорта — только в пустую графу
        # (акты, ООС и пара т + м³ главнее), с источником
        if r["density"] is None and r.get("passport_density") is not None:
            r["density"], r["density_src"] = r["passport_density"], "паспорт отхода"
        # норматив в м³: объёма в ООС нет, плотность ООС есть — пересчёт с
        # пометкой «по плотности ООС» (план 1.13, И5); нет ни того ни другого —
        # м³ не подсчитывается (прочерк, gap)
        if r["norm_m3"] is None and r["norm_t"] and r["norm_density"]:
            r["norm_m3"] = round(r["norm_t"] / r["norm_density"], 3)
            r["norm_m3_calc"] = True
        if not r["composition_plain"]:
            r["composition_plain"] = r["composition"]
    return list(rows.values())


# пометка у протокола биотестирования, выводы листов которого расходятся
# (protocol_tables._dedupe_biotests: result_doubt, П4-R5) — только в ЧЕРНОВИК_
_RESULT_DOUBT_MARK = "выводы листов протокола расходятся — сверьте с протоколом"


def _protocol_what(kind: str, bio: bool, foreign: bool) -> str:
    """«протокол биотестирования» / «протокол морфологии» / «протокол состава»
    (+ «другого лица») — чей протокол в причине черновика."""
    low = str(kind or "").lower()
    what = ("протокол биотестирования" if bio else
            "протокол морфологии" if "морф" in low else "протокол состава")
    return what + (" другого лица" if foreign else "")


def _foreign_entry(lab: dict, bio: bool) -> tuple[str, str]:
    """(номер, подпись) протокола другого лица для строки пробела о чужих
    протоколах. Номер без сомнения — («55501.26-1-Отх», ""). Номер с сомнением
    (ocr_no_unsure) сырым не печатается: ("", «протокол состава от 01.03.2025
    (номер прочитан нечётко)»), без даты — ("", «протокол состава без
    прочитанного номера»)."""
    what = _protocol_what(lab.get("kind"), bio, False)
    if lab.get("ocr_no_unsure"):
        date = str(lab.get("date") or "").strip()
        return "", (f"{what} от {date} (номер прочитан нечётко)" if date
                    else f"{what} без прочитанного номера")
    return str(lab.get("protocol_no") or "").strip(), ""


def _protocols_word(n: int) -> str:
    """«протокол» / «протокола» / «протоколов» — после числа n."""
    if n % 10 == 1 and n % 100 != 11:
        return "протокол"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "протокола"
    return "протоколов"


def _many_label(label: str, n: int) -> str:
    """Подпись n одинаково подписанных чужих протоколов (одна дата, номера с
    сомнением): «протокол состава от 01.03.2025 (номер прочитан нечётко)» ×2 →
    «2 протокола состава от 01.03.2025 (номера прочитаны нечётко)»."""
    if n <= 1 or not label.startswith("протокол "):
        return label
    rest = (label[len("протокол "):]
            .replace("(номер прочитан нечётко)", "(номера прочитаны нечётко)")
            .replace("без прочитанного номера", "без прочитанных номеров"))
    return f"{n} {_protocols_word(n)} {rest}"


def _foreign_list(foreign: list[dict]) -> str:
    """«протокол № 55501.26-1-Отх выписан» / «протоколы № 55501.26-1-Отх,
    55502.26-1-ТОтх выписаны» / «протокол состава от 01.03.2025 (номер
    прочитан нечётко) выписан» / «2 протокола состава от 01.03.2025 (номера
    прочитаны нечётко) выписаны» — перечень чужих протоколов строки пробела
    (номер с сомнением — подписью без номера). Число — по числу протоколов
    (номеров и подписей), а не по признаку «есть номер» (PROT7-8)."""
    numbers = [x["number"] for x in foreign if x.get("number")]
    counts: "OrderedDict[str, int]" = OrderedDict()
    for x in foreign:
        if not x.get("number") and x.get("label"):
            counts[x["label"]] = counts.get(x["label"], 0) + 1
    parts = ([("протоколы № " if len(numbers) > 1 else "протокол № ") + ", ".join(numbers)]
             if numbers else [])
    parts += [_many_label(lb, k) for lb, k in counts.items()]
    n = len(numbers) + sum(counts.values())
    return ", ".join(parts) + (" выписаны" if n > 1 else " выписан")


def _note_unsure(r: dict, lab: dict, label: str, *, foreign: bool, bio: bool) -> None:
    """Запись своего протокола, напечатанная документом (графа «Протоколы»),
    с сомнением в номере (ocr_no_unsure — П4-7, PROT-1) или с расхождением
    выводов листов биотеста (result_doubt — П4-R5, F:prot-3): в
    r['protocols_unsure'] {label, reason, foreign, bio} — причина черновика
    (unsure_reasons). Признак — флаг записи, а не буква в номере (сомнение и
    в номере цифрами). Протокол другого лица документ не печатает и сюда не
    попадает (collect: строка пробела без сырого номера — _foreign_entry)."""
    from ecodoc.development.waste_passport import unsure_no_reason
    why = []
    if lab.get("ocr_no_unsure"):
        why.append(unsure_no_reason(lab, _protocol_what(lab.get("kind"), bio, foreign)))
    if bio and not foreign and lab.get("result_doubt"):
        no = str(lab.get("protocol_no") or "").strip()
        why.append(f"{_protocol_what(lab.get('kind'), bio, foreign)}"
                   + (f" № {no}" if no and not lab.get("ocr_no_unsure") else "")
                   + f": выводы листов протокола расходятся ({lab['result_doubt']})")
    for reason in why:
        if reason and all(x["reason"] != reason for x in r["protocols_unsure"]):
            r["protocols_unsure"].append({"label": label, "reason": reason,
                                          "foreign": foreign, "bio": bio})


def unsure_reasons(rows: list[dict], *, only=None) -> list[str]:
    """Причины черновика документа по протоколам, номер которых прочитан
    нечётко (ocr_no_unsure) или выводы листов которых расходятся (result_doubt):
    «<отход>: протокол состава: номер протокола прочитан нечётко — сверьте с
    протоколом (OCR: № …; акт приёмки проб — № …)». only(r, x) → bool —
    фильтр «документ печатает этот протокол» (ПНООЛР — только биотесты
    отходов V класса и пробелы); без него — все (инвентаризация печатает все
    свои протоколы в графе «Протоколы»). PROT-1: номер с сомнением в чистовик
    не уходит — документ выпускается ЧЕРНОВИК_. Протокол другого лица здесь
    не учитывается: документ его не печатает, а в строке пробела номер с
    сомнением заменён подписью без номера (collect, _foreign_entry)."""
    out: list[str] = []
    for r in rows:
        for x in r.get("protocols_unsure") or []:
            if only is not None and not only(r, x):
                continue
            line = f"{_label(r)}: {x['reason']}"
            if line not in out:
                out.append(line)
    return out


def _not_component(c) -> bool:
    """Строка состава паспорта / ООС — не компонент: насыпная плотность
    (waste_refdata.is_density_row: «Насыпная плотность 1500 кг/м3», «…, кг/м3»,
    «т/м3 (насыпная)») или единица среды (is_foreign_unit: мг/л, мг/м³, доли
    ПДК). То же правило, что у normalize_components, но без его пересчёта к
    100 %: числа паспорта печатаются как есть."""
    from ecodoc.core.waste_refdata import is_density_row, is_foreign_unit
    return isinstance(c, dict) and (is_density_row(c) or is_foreign_unit(c.get("unit")))


#: причина, по которой строка состава не печатается в графе «Состав»: доля
#: компонента больше 100 % — число не доля в процентах (единица другая или
#: прочитана неверно); строка — в composition_skipped и справке notes
SHARE_OVER_100 = "доля больше 100 % — проверьте единицу"


def _share_value(num) -> float | None:
    """Число доли компонента (comp_number) как float; не число — None."""
    if num is None or isinstance(num, bool):
        return None
    m = re.search(r"-?\d+(?:[.,]\d+)?", re.sub(r"(?<=\d)[\s ]+(?=\d{3}(?!\d))", "", str(num)))
    return float(m.group(0).replace(",", ".")) if m else None


def _composition_text(comps: list, skipped: dict | None = None) -> str:
    """«Компонент 23,1%; …» — проценты как в паспорте (запятая, без хвостовых
    нулей; Ф1: в графе «Состав» были «23.10%», «100.00%»). Число компонента —
    общий помощник waste_refdata.comp_number (percent, при пустом percent —
    value с единицей массовой доли; ЗП-10: {percent: '', value: '95', unit:
    '%'} — «95%», как в паспорте). Строки плотности (в том числе без единицы —
    waste_refdata.density_row_shown) и единиц среды (_not_component) — не
    компоненты: в графу «Состав» не идут. Доля больше 100 % в графу не идёт
    («N%» напечатать нельзя): строка — в skipped[SHARE_OVER_100] («Добавка
    250»), справка — notes."""
    from ecodoc.core.waste_refdata import comp_number, fmt_pct
    parts: list[str] = []
    for c in comps:
        if not isinstance(c, dict) or not str(c.get("name") or "").strip() or _not_component(c):
            continue
        name = str(c.get("name") or "").strip()
        num = comp_number(c)
        has = num is not None and not (isinstance(num, str) and not num.strip())
        val = _share_value(num) if has else None
        if val is not None and val > 100:
            if skipped is not None:
                item = f"{name} {fmt_pct(num, trim=True)}"
                group = skipped.setdefault(SHARE_OVER_100, [])
                if item not in group:
                    group.append(item)
            continue
        parts.append(f"{name} {fmt_pct(num, trim=True)}%" if val else name)
    return "; ".join(parts)


def _density_t_m3(c: dict) -> float | None:
    """Насыпная плотность строки состава (is_density_row) в т/м³ — общее
    правило waste_refdata.density_t_m3 (волна ЗП-10, шов PROT9-2 — правка зоны
    PT): кг/м³ ÷ 1000, т/м³, кг/дм³ и г/см³ — как есть; без единицы плотности
    (не прочитана, «%» от ИИ) — только правдоподобное число, пометку
    «единица не указана — проверьте» к нему пишет _passport_density. Число
    вне 0,05–8 т/м³ — None: не выдумывается."""
    from ecodoc.core.waste_refdata import density_t_m3
    return density_t_m3(c)[0]


def _passport_density(r: dict, comps: list) -> None:
    """Строки состава паспорта / ООС, которые не компоненты (_not_component):
    r['composition_skipped'] {«единицы плотности» / «единицы среды»: [«имя
    (единица)»]} — для справки «не компоненты состава (единицы плотности): …»
    (notes); r['passport_density'] — насыпная плотность в т/м³ (первая
    пересчитанная), в графу плотности она идёт только если та пуста (collect,
    после актов и ООС); r['passport_density_note'] — пометка к ней, когда
    единица плотности в строке не указана («единица не указана — проверьте»,
    waste_refdata.density_t_m3): notes печатает её у плотности (ЗП-10, PT)."""
    from ecodoc.core.waste_refdata import density_row_shown, density_t_m3
    skipped = r.setdefault("composition_skipped", {})
    for c in comps:
        if not _not_component(c):
            continue
        dens = density_row_shown(c)
        shown = dens or str(c.get("unit") or "").strip()
        name = str(c.get("name") or "").strip()
        item = f"{name} ({shown})" if shown else name
        group = skipped.setdefault("единицы плотности" if dens else "единицы среды", [])
        if item and item not in group:
            group.append(item)
        if dens and r.get("passport_density") is None:
            rho, note = density_t_m3(c)
            if rho is not None:
                r["passport_density"] = rho
                if note:
                    r["passport_density_note"] = note


def _site_dir_of(ctx: ReportContext, site_dir=None):
    """Папка площадки: явный аргумент → extra.site_dir → по имени организации
    и площадки (extra.site_name) в рабочем пространстве. None — если не найти.
    Логика — общая workspace.site_dir_of (ею же пользуется страж реквизитов
    core/org_guard, волна B)."""
    from ecodoc.core import workspace
    return workspace.site_dir_of(ctx, site_dir)


def stale_oos_files(ctx: ReportContext, site_dir=None) -> list[str]:
    """ООС/ПНООЛР в реестре источников площадки, из которых нет
    extra.oos_wastes: разобраны прежней версией программы — нормативы
    не сняты, нужно «Переразобрать» или загрузить заново."""
    d = _site_dir_of(ctx, site_dir)
    if d is None:
        return []
    try:
        from ecodoc.intake import classify, sources
        docs = sources.load(d)["docs"].values()
    except Exception:
        return []
    out: list[str] = []
    for rec in docs:
        file = str(rec.get("file") or "")
        kind = str(rec.get("doc_type") or "") or classify.classify_name(file).kind
        if kind in ("oos", "pnoolr") and file and file not in out:
            out.append(file)
    return out


def gaps(ctx: ReportContext, rows: list[dict] | None = None,
         site_dir=None) -> list[str]:
    """Чего не хватает для полноценной инвентаризации.

    Замечание эколога 08.09.2026: «не описаны подразделения/процессы» —
    не пробел (раздел 2 заполняется из ООС, происхождения позиций и
    справочника ФККО); пробел — только позиция без кода. Паспорт,
    сформированный программой, считается («нужен утверждённый»). Состав —
    те же сведения, что в паспорте. Если ООС в реестре источников есть, а
    oos_wastes нет — документ разобран прежней версией."""
    rows = rows if rows is not None else collect(ctx)
    out = []
    org = ctx.organization
    if not rows:
        out.append("перечень пуст: загрузите справки-акты или заполните отходы вручную")
    # записи одного кода ФККО в перечне: дубли с движением и разные классы —
    # теми же словами, что причины ЧЕРНОВИК_ форм (ЗП-10)
    out += same_code_gaps(ctx)
    if not _year(ctx):
        out.append("не указан отчётный год (Отчётность → год) — факт образования "
                   "считается по актам за год")
    if not main_object(ctx):
        out.append("не задан объект НВОС (код формата NN-NNNN-NNNNNN-Б) — титул "
                   "и раздел 1 без объекта")
    if not (org.name or org.short_name):
        out.append("не указано наименование организации")
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    if not any(isinstance(x, dict) and x.get("fkko")
               for x in (extra.get("oos_wastes") or [])):
        stale = stale_oos_files(ctx, site_dir)
        if stale:
            for f in stale:
                out.append(f"ООС «{f}» разобран прежней версией программы — "
                           f"переразберите (ЗАГРУЗКА → Переразобрать) или "
                           f"загрузите заново: нормативы образования и процессы "
                           f"раздела 2 берутся из его таблиц отходов")
        else:
            out.append("нет нормативов образования отходов из проектной документации "
                       "— загрузите раздел ООС или ПНООЛР (графа «норматив, т/год» "
                       "заполняется из их таблиц отходов)")
    any_m3 = any(r.get("norm_m3") is not None for r in rows)
    if not any_m3 and any(r.get("norm_t") is not None for r in rows):
        out.append("в проектной документации нет ни объёмов (м³), ни плотностей отходов — "
                   "норматив в м³ не подсчитан, графа «Норматив, м³» и итоги в м³ — прочерк")
    for r in rows:
        label = r["name"] or r["fkko"] or "отход"
        if not r["fkko"]:
            out.append(f"{label}: не указан код ФККО")
        if not r["hazard"]:
            out.append(f"{label}: не определён класс опасности")
        if not r["passport"] and r["hazard"] in (1, 2, 3, 4):
            if r.get("passport_generated"):
                out.append(f"{label}: паспорт сформирован программой "
                           f"({r['passport_generated']}), нужен утверждённый — "
                           f"подпишите и загрузите скан паспорта")
            else:
                out.append(f"{label}: нет паспорта отхода (нужен для I–IV класса)")
        if r["hazard"] == 5 and not r["has_biotest"]:
            out.append(f"{label}: V класс не подтверждён протоколом биотестирования")
        if not r["composition"] and (r.get("composition_skipped") or {}).get(SHARE_OVER_100):
            # М9-69: все строки состава паспорта отброшены (доля > 100 %)
            out.append(f"{label}: состав паспорта не напечатан — {SHARE_OVER_100}: "
                       f"{', '.join(r['composition_skipped'][SHARE_OVER_100])} (сверьте с "
                       f"паспортом; при необходимости введите состав вручную, вкладка ОТХОДЫ)")
        elif not r["composition"]:
            out.append(f"{label}: не указан состав (из паспорта или протокола КХА)")
        elif r.get("composition_sum_mismatch"):
            # ПЛ-34 (ревью B8): сумма строк протокола не 100 % — числа не
            # пересчитываются; где сверить и как исправить
            src = str(r.get("composition_src") or "").strip()
            out.append(f"{label}: {r['composition_sum_mismatch']} — числа протокола к 100 % "
                       f"не пересчитываются; сверьте с листом «Результат расчёта "
                       f"компонентного состава»{f' ({src})' if src else ''}; при "
                       f"расхождении введите состав вручную (вкладка ОТХОДЫ)")
        elif r.get("composition_incomplete"):
            # сама пометка (сколько распознано, какой протокол и лист) — здесь,
            # а не «см. пометку в графе»: в чистовике пометки в графе нет
            mark = str(r.get("composition_mark") or "").strip().strip("[]").strip()
            out.append(f"{label}: {mark or 'состав распознан не полностью — проверьте протокол'}")
        if r["origin_typical"] and not r["fkko"]:
            out.append(f"{label}: источник образования взят типовой — уточните "
                       f"процесс/подразделение (у позиции нет кода ФККО)")
        # строка ПНООЛР (pnoolr.rows) с данными только года разработки НООЛР и
        # позже (№ 228, п. 11: late_years — справки-акты, late_flow — данные
        # учёта): акты есть, но в расчёт не идут — общий пробел «нет …
        # фактической массы по актам» им противоречит; один пробел о п. 11
        # даёт сам ПНООЛР
        late = r.get("late_years") or r.get("late_flow")
        if r["norm_t"] is None and not r["generated"] and not r["fact_year"] and not late:
            out.append(f"{label}: нет ни норматива образования (ООС/ПНООЛР), "
                       f"ни фактической массы по актам")
        oos_rec = str(r.get("oos_receiver") or "").strip()
        if not r["receivers"]:
            if oos_rec:
                # проектная стадия: получатель известен по ООС, передачи ещё не
                # было (СР-ЗАЯВ И6) — это не «нет справок-актов»
                out.append(f"{label}: получатель по проекту (ООС) — {oos_rec}, "
                           f"справок-актов о передаче ещё нет")
            else:
                # цель накопления по проекту без получателя — в документе без
                # «передачи» (handling_text): у завода может быть свой объект
                # размещения (замечание ревью W1 № 2)
                aim = op_text(r.get("oos_handling"))
                tail = ""
                if aim and not _is_transfer_aim(aim):
                    tail = (f"; цель накопления по проектной документации — «{aim}»: "
                            + ("уточните, собственный ли объект размещения отходов или "
                               "передача другому лицу (получатель, лицензия, договор)"
                               if re.search(r"размещ|захорон|хранен", aim.lower()) else
                               "уточните, передаётся ли отход другому лицу (получатель, "
                               "лицензия, договор) или обращение ведётся своими силами"))
                out.append(f"{label}: не указан получатель отхода — нет справок-актов "
                           f"с приёмщиком (вкладка ОТХОДЫ → акты){tail}")
        if (r["receivers"] or oos_rec) and not (r["licenses"] or r.get("oos_license")):
            out.append(f"{label}: нет реквизитов лицензии получателя "
                       f"({'; '.join(receivers_of(r))[:60]}) — укажите в акте")
        from ecodoc.core import fkko as _fk
        if r.get("act_fkko"):
            out.append(f"{label}: код в справке-акте {_fk.fmt(r['act_fkko'])} отличается "
                       f"от кода в проекте {_fk.fmt(r['fkko'])} — масса акта учтена по "
                       f"проектному отходу; сверьте код в акте и в проекте")
        fact = r["fact_year"] or r["generated"]
        if r["norm_t"] and fact and fact > r["norm_t"] + 1e-9:
            src = "по справкам-актам" if r["fact_year"] else "по данным учёта движения"
            out.append(f"{label}: фактически {src} {fmt_num(fact)} т — больше норматива "
                       f"образования {fmt_num(r['norm_t'])} т по проектной документации; "
                       f"уточните проект или акты")
        if r["norm_t"] is not None and r.get("norm_m3") is None:
            # по строке — только когда у других отходов м³ есть (пропуск в
            # таблице); проект совсем без объёмов (ПНООЛР завода в т/год) —
            # одним пунктом ниже, без десятков одинаковых строк
            if any_m3:
                out.append(f"{label}: в проектной документации нет ни объёма (м³), ни "
                           f"плотности — норматив в м³ не подсчитан")
        elif r.get("norm_m3_calc"):
            out.append(f"{label}: объём в проектной документации не указан — пересчитан "
                       f"по плотности ООС ({fmt_num(r.get('norm_density'))} т/м³)")
        for plabel, tcode in (r.get("protocol_code_conflicts") or {}).items():
            out.append(f"{label}: код в протоколе ({plabel}) {_fk.fmt(tcode)} ≠ код в "
                       f"проекте {_fk.fmt(r['fkko'])} — протокол привязан по "
                       f"наименованию; выберите верный код (в проекте или в протоколе)")
        foreign = r.get("protocols_foreign") or []
        if foreign:
            # у биотеста без заказчика — все заказчики того же файла через «; »:
            # каждое лицо — один раз («Лицо 1; Лицо 2; Лицо 1» → два)
            whos = "; ".join(dict.fromkeys(
                part.strip() for x in foreign for part in str(x.get("customer") or "").split("; ")
                if part.strip()))
            listed = _foreign_list(foreign)
            many = listed.endswith("выписаны")
            out.append(f"{label}: {listed} на другое лицо" + (f" ({whos})" if whos else "")
                       + (" — в документ не включены, класс и состав по ним не подтверждаются"
                          if many else " — в документ не включён, класс и состав по нему "
                                       "не подтверждаются"))
    # правила протоколов — та же логика, что при загрузке; строка «V класс —
    # биотестирование … выписано на …» об отходе, чей чужой биотест уже назван
    # строкой пробела о чужих протоколах (protocols_foreign), не повторяется:
    # чужой протокол в перечне пробелов — один раз (PROT7-1)
    from ecodoc.core import fkko as _fk
    from ecodoc.intake.crosscheck import lab_gaps
    named = set()
    for r in rows:
        if r.get("foreign_biotest"):
            nm = r.get("name") or "отход"
            named.add(f"{nm} ({_fk.fmt(r['fkko'])})" if r.get("fkko") else nm)
    for line in lab_gaps(ctx):
        head, sep, tail = line.partition(": V класс — ")
        if sep and head in named and " выписано на " in tail:
            continue
        out.append(line)
    return out


# ──────────────────────────────────────────────────────────────────────────
# передача отходов и места накопления (волна C, З2: разделы 5–6) — только то,
# что есть в базе: сноски ООС, договоры (extra.waste_contracts), акты, МВНО
# (extra.accumulation_sites); ничего не дописывается
# ──────────────────────────────────────────────────────────────────────────
def _digits(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


def _same_org(a, b) -> bool:
    a, b = str(a or "").strip(), str(b or "").strip()
    if not a or not b:
        return False
    if a.lower() == b.lower():
        return True
    try:
        from ecodoc.core.sanitize_records import same_org_name
        return bool(same_org_name(a, b))
    except Exception:
        return False


def receivers_of(r: dict) -> list[str]:
    """Получатели отхода: по проекту (ООС) и по справкам-актам, без дублей."""
    out: list[str] = []
    for name in [r.get("oos_receiver")] + list(r.get("receivers") or []):
        name = re.sub(r"\s+", " ", str(name or "")).strip()
        if name and not any(_same_org(name, x) for x in out):
            out.append(name)
    return out


def fmt_license(text) -> str:
    """Лицензия как в источнике; номер без знака («1303 от 15 февраля 2021» из
    сноски ООС) — с «№»."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if s and s[0].isdigit() and "№" not in s:
        return "№ " + s
    return s


def licenses_of(r: dict) -> list[str]:
    """Лицензии получателей: из справок-актов и из сносок ООС, без дублей."""
    out: list[str] = []
    for x in list(r.get("licenses") or []) + [r.get("oos_license")]:
        s = fmt_license(x)
        if s and _digits(s) not in {_digits(y) for y in out}:
            out.append(s)
    return out


def _contracts(ctx: ReportContext) -> list[dict]:
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    return [c for c in extra.get("waste_contracts") or [] if isinstance(c, dict)]


def our_contracts(ctx: ReportContext) -> list[dict]:
    """Договоры на обращение с отходами, где заказчик — наша организация:
    без пометки foreign_customer (договор перевозчика с приёмщиком — не наш),
    при ИНН заказчика — свой ИНН."""
    inn = _digits(ctx.organization.inn)
    out = []
    for c in _contracts(ctx):
        if c.get("foreign_customer"):
            continue
        cinn = _digits(c.get("customer_inn"))
        if cinn and inn and cinn != inn:
            continue
        out.append(c)
    return out


def foreign_contracts(ctx: ReportContext) -> list[dict]:
    return [c for c in _contracts(ctx) if c.get("foreign_customer")]


def contract_label(c: dict) -> str:
    """«№ N-ТКО от ДД.ММ.ГГГГ» — как записано в базе."""
    s = str(c.get("contract") or "").strip()
    if s:
        return s
    no, date = str(c.get("number") or "").strip(), str(c.get("date") or "").strip()
    return (f"№ {no}" + (f" от {date}" if date else "")) if no else ""


def contracts_of(r: dict, contracts: list[dict]) -> list[str]:
    """Наши договоры с получателями этого отхода (по наименованию контрагента)."""
    recs = receivers_of(r)
    out: list[str] = []
    for c in contracts:
        who = c.get("counterparty") or c.get("receiver")
        if any(_same_org(who, x) for x in recs):
            lab = contract_label(c)
            if lab and lab not in out:
                out.append(lab)
    return out


def _sites_split(ctx: ReportContext) -> tuple[list[dict], list[dict]]:
    """(МВНО документа, МВНО другой стадии) из extra.accumulation_sites:
    стадия площадки выбрана — её места и места без стадии; «все» — все;
    не выбрана (действующий объект без признаков стройки) — без мест стадии
    «строительство» (замечание ревью W1 № 1: завод с ООС реконструкции
    печатал контейнер «на период реконструкции»)."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    sites = [s for s in extra.get("accumulation_sites") or [] if isinstance(s, dict)]
    try:
        from ecodoc.core import sanitize_sources as ss
        stage = site_stage(ctx)
        if stage == ss.STAGE_ALL:
            return sites, []
        if stage:
            keep = [s for s in sites if _stage_of(s.get("stage")) in ("", stage)]
        else:
            keep = [s for s in sites if _stage_of(s.get("stage")) != ss.STAGE_BUILD]
    except Exception:
        return sites, []
    kept = {id(s) for s in keep}
    return keep, [s for s in sites if id(s) not in kept]


def accumulation_sites(ctx: ReportContext) -> list[dict]:
    """МВНО из базы (extra.accumulation_sites) для документа: у стройплощадки
    — стадии строительства или без стадии, у эксплуатации — эксплуатации или
    без стадии; стадия не выбрана — без мест стадии «строительство»
    (_sites_split)."""
    return _sites_split(ctx)[0]


def site_has(s: dict, r: dict) -> bool:
    """МВНО s привязано к отходу r (по коду ФККО, у записи без кода — по
    наименованию)."""
    from ecodoc.core.waste_agg import norm_fkko
    for w in s.get("wastes") or []:
        if not isinstance(w, dict):
            continue
        code = norm_fkko(w.get("fkko"))
        if code and r.get("fkko") and code == r["fkko"]:
            return True
        name = str(w.get("name") or "").strip().lower()
        if not code and name and name == str(r.get("name") or "").strip().lower():
            return True
    return False


# ── реквизиты, подписант, гриф (К1, В4) ─────────────────────────────────────
def _cfg(ctx: ReportContext) -> dict:
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    cfg = extra.get("waste_inventory")
    return cfg if isinstance(cfg, dict) else {}


def _mark(text: str, draft: bool) -> str:
    from ecodoc.core import docx_base
    return docx_base.mark(text, draft)


def requisites(ctx: ReportContext) -> dict:
    """Карточка организации глазами стража core/org_guard (К1), одна выборка
    requisites_problems на документ: view — значения для печати («чужое»,
    блокирующее расхождение с выпиской НВОС / карточкой реквизитов, заглушка
    «[Ф.И.О.]» → пусто: документ печатает прочерк, gaps — почему);
    наименование печатается всегда (как в отчёте ПЭК — без него титул
    нечитаем, а документ и так ЧЕРНОВИК_); blocked — причины, по которым
    чистовик не выпускается (is_ready_for_clean False); gaps — строки как у
    org_guard.requisite_gaps. Сбой стража генератор не роняет и в «проблем
    нет» не превращает (ЗБ-55): блокирующая запись check='error'
    (org_guard.checked_problems) — документ только ЧЕРНОВИК_, причина в gaps.

    Правило прочерка — то же, что у программы ПЭК (ПЛ-217, Х-87 п. 2):
    не печатается поле с БЛОКИРУЮЩЕЙ записью тех же org_guard.checked_problems
    (pek_program.blocked_fields: «чужое», расхождение с выпиской НВОС /
    карточкой реквизитов и «не сверено» в режиме org_guard.unverified_mode =
    «draft» — тогда запись check='unverified' блокирует чистовик), плюс «чужое»
    и заглушка вместо значения. Раньше «не сверенное» поле в черновике
    печаталось как есть (программа ПЭК, отчёт ПЭК, НДВ, 2-ТП ставили прочерк).
    hidden_kind {поле: «чужое» / «расходится» / «не сверено» / «заглушка»},
    hidden_label / hidden_value — для строки gaps «реквизиты организации в
    документе не напечатаны (прочерк): ИНН — не сверено с выпиской / документом
    организации (в карточке …)»."""
    org = ctx.organization
    from ecodoc.core import org_guard
    probs = org_guard.checked_problems(ctx)
    try:
        from ecodoc.development.pek_program import blocked_fields
        blocking = set(blocked_fields(probs))
    except Exception:                                   # pragma: no cover
        blocking = {str(p.get("field") or "") for p in probs if p.get("blocking")}
    view = {f: re.sub(r"\s+", " ", str(getattr(org, f, "") or "")).strip() for f in _REQ_FIELDS}
    hidden: dict[str, str] = {}
    kinds: dict[str, str] = {}
    labels: dict[str, str] = {}
    values: dict[str, str] = {}
    for p in probs:
        f, sev = p.get("field"), p.get("severity")
        placeholder = sev == "пусто" and p.get("check") == "placeholder"
        hide = sev == "чужое" or placeholder or (p.get("blocking") and f in blocking)
        if hide and f in view and f != "name" and view[f]:
            hidden[f] = str(p.get("reason") or "")
            kinds[f] = ("заглушка" if placeholder else "не сверено"
                        if p.get("check") == "unverified" else str(sev or ""))
            labels[f] = str(p.get("label") or f)
            values[f] = view[f]
            view[f] = ""
    blocked = [f"{p['label']} {p['value']}: {p['reason']}".replace("  ", " ")
               for p in probs if p.get("blocking")]
    lines = []
    reminders = []
    for p in probs:
        head = f"{p['label']} {p['value']}".strip() if p["severity"] != "пусто" else p["label"]
        line = f"реквизиты организации: {head} — {p['severity']}: {p['reason']}"
        # напоминание «не сверено», не блокирующее чистовик (org_guard.
        # is_reminder, режим по умолчанию), — канал notes, а не «чего не
        # хватает»; в режиме unverified='draft' запись блокирующая — строка gaps
        (reminders if org_guard.is_reminder(p) else lines).append(line)
    dash = _hidden_requisites_gap(kinds, labels, values)
    if dash:
        lines.append(dash)
    return {"view": view, "hidden": hidden, "blocked": blocked, "gaps": lines,
            "notes": list(dict.fromkeys(reminders)),
            "hidden_kind": kinds, "hidden_label": labels, "hidden_value": values}


# формулировки — как у инвентаризации выбросов (air_inventory._HIDDEN_WORDS,
# ПЛ-215): одна строка пробела на все поля, напечатанные прочерком
_HIDDEN_WORDS = {"чужое": "чужое значение (документ другого лица)",
                 "расходится": "расходится с выпиской НВОС / карточкой реквизитов",
                 "не сверено": "не сверено с выпиской / документом организации",
                 "заглушка": "заглушка вместо значения"}


def _hidden_requisites_gap(kinds: dict, labels: dict, values: dict) -> str:
    """«реквизиты организации в документе не напечатаны (прочерк): ИНН — не
    сверено с выпиской / документом организации (в карточке 7813675404) — …»;
    пусто — всё печатается как в карточке."""
    parts = []
    for field, kind in kinds.items():
        value = values.get(field, "")
        parts.append(f"{labels.get(field) or field} — {_HIDDEN_WORDS.get(kind, kind)}"
                     + (f" (в карточке {value})" if value and kind != "заглушка" else ""))
    if not parts:
        return ""
    return ("реквизиты организации в документе не напечатаны (прочерк): " + "; ".join(parts)
            + " — подтвердите значения документом организации (выписка НВОС с реквизитами "
              "заявителя, карточка реквизитов, выписка ЕГРЮЛ) либо исправьте карточку организации")


def head_title(ctx: ReportContext) -> str:
    """Должность подписанта по данным (org_guard.head_title_for): ИП —
    «Индивидуальный предприниматель», «Генеральный директор» — только у
    хозяйственного общества или по документу; пусто — не известна."""
    try:
        from ecodoc.core import org_guard
        return str(org_guard.head_title_for(ctx) or "")
    except Exception:
        return str(getattr(ctx.organization, "head_title", "") or "")


_GEN_PATRONYMIC = re.compile(r"(?:ича|овны|евны|ёвны|ичны)$", re.I)


def genitive_fio(fio: str) -> bool:
    """ФИО в родительном падеже («Зверева Евгения Николаевича» — из «в лице
    генерального директора …» договора): отчество на -ича / -овны / -евны."""
    words = re.findall(r"[А-Яа-яЁё][А-Яа-яЁё\-]+", str(fio or ""))
    return len(words) >= 3 and bool(_GEN_PATRONYMIC.search(words[2]))


def _fio_raw(ctx: ReportContext, req: dict) -> str:
    """ФИО руководителя для печати: карточка без скрытого стражем значения; у
    ИП без руководителя — из наименования (Organization.head_fio)."""
    import copy
    org = ctx.organization
    fio = req["view"].get("director_name", "")
    if not fio and getattr(org, "is_individual", False):
        o = copy.copy(org)
        o.director_name = ""
        fio = str(getattr(o, "head_fio", "") or "").strip()
    return fio


def signer_fio(ctx: ReportContext, req: dict | None = None) -> str:
    """«Зверев Е.Н.» — как в грифах эталона; родительный падеж из договора
    приводится к именительному (waste_passport.short_fio). Пусто — ФИО нет."""
    req = req if req is not None else requisites(ctx)
    fio = _fio_raw(ctx, req)
    if not fio:
        return ""
    try:
        from ecodoc.development.waste_passport import short_fio
        return short_fio(fio) or fio
    except Exception:
        return fio


def org_short_name(ctx: ReportContext, req: dict | None = None) -> str:
    """Сокращённое наименование всегда с ОПФ («ООО «Завод»», СР-ЗАЯВ З8):
    из краткого (sanitize_records.short_name_with_opf), без него — из полного.
    req (requisites): краткое, скрытое стражем («чужое» — из документа другого
    лица), не берётся — только из полного наименования (гриф и введение не
    печатают то, что раздел 1 заменил прочерком)."""
    org = ctx.organization
    hidden = bool(req and "short_name" in (req.get("hidden") or {}))
    try:
        if org.short_name and not hidden:
            from ecodoc.core.sanitize_records import short_name_with_opf
            s = short_name_with_opf(org.name, org.short_name, org.inn)
            if s:
                return s
        if org.name:
            from ecodoc.core.waste_refdata import short_org_name
            s = short_org_name(org.name)
            if s:
                return s
    except Exception:
        pass
    return str((org.short_name if not hidden else "") or org.name or "").strip()


def approval_word(ctx: ReportContext) -> str:
    w = str(_cfg(ctx).get("approval_word") or "").strip().upper()
    return w if w in APPROVAL_WORDS else APPROVAL_WORDS[0]


# место ввода данных площадки без своего поля в окне (подписант грифа,
# ответственный за ПЭК) — словами окна (H-R6, ЗП-9); одна константа для всех
# генераторов — core.places (ЗП-10)
from ecodoc.core.places import JSON_PLACE  # noqa: E402
APPROVER_PLACE = f"данные площадки, {JSON_PLACE}"
# где печатается ФИО подписанта — для пробела о падеже (approver.head_fio)
SIGN_WHERE = "в грифе и подписи"


def approval_lines(ctx: ReportContext, *, word: str = "УТВЕРЖДАЮ", year=None,
                   draft: bool = False, req: dict | None = None) -> list[str]:
    """Строки грифа справа: слово, должность по данным (head_title_for; у ИП
    — «Индивидуальный предприниматель» без дубля наименования; неизвестна —
    «Руководитель»), организация с ОПФ, подпись «Фамилия И.О.», дата, М.П.
    Подписант филиала / подразделения extra.approver (core/approver, В-015
    п. 1 «б») — его должность построчно, как введена, и ФИО по общему
    правилу падежа approver.head_fio (родительный падеж — краткая форма в
    именительном «Петров И.С.», пробел — doc_gaps; ЗП-10); руководитель
    юрлица тогда в грифе не печатается (он — в общих сведениях)."""
    from ecodoc.core import approver as _approver
    org = ctx.organization
    ip = bool(getattr(org, "is_individual", False))
    ap = _approver.approver(ctx)
    if ap is not None:
        sign = "____________"
        lines = [word] + (ap["lines"] or [_mark(f"должность подписанта грифа ({APPROVER_PLACE})",
                                                draft) or sign])
        if ap["basis_line"]:
            lines.append(ap["basis_line"])
        ap_fio = _approver.head_fio(ctx, SIGN_WHERE)[0] if ap["fio"] else ""
        lines.append(f"{sign} {ap_fio}" if ap_fio else (
            f"{sign} {_mark(f'ФИО подписанта грифа ({APPROVER_PLACE})', True)}" if draft
            else sign))
        lines.append(f"«___» __________ {year or _today().year} г.")
        lines.append("М.П.")
        return lines
    req = req if req is not None else requisites(ctx)
    title = head_title(ctx)
    fio = signer_fio(ctx, req)
    lines = [word]
    if ip:
        lines.append(title or IP_TITLE)
    else:
        lines.append(title or _mark("должность руководителя", draft) or "Руководитель")
        name = org_short_name(ctx, req)
        if name:
            lines.append(name)
    sign = "____________"
    lines.append(f"{sign} {fio}" if fio else (f"{sign} {_mark('ФИО руководителя', True)}"
                                             if draft else sign))
    lines.append(f"«___» __________ {year or _today().year} г.")
    lines.append("М.П. (при наличии)" if ip else "М.П.")
    return lines


def responsible(ctx: ReportContext) -> tuple[str, str]:
    """(подпись, ФИО/должность): extra.waste_responsible — «Ответственный за
    обращение с отходами»; иначе ответственный по ПЭК (pek.responsible —
    исполнитель по договору) под своим названием; пусто — не указан."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    w = extra.get("waste_responsible")
    if isinstance(w, dict):
        w = " ".join(str(w.get(k) or "") for k in ("position", "name"))
    w = re.sub(r"\s+", " ", str(w or "")).strip()
    if w:
        return "Ответственный за обращение с отходами", w
    pek = extra.get("pek") if isinstance(extra.get("pek"), dict) else {}
    p = pek.get("responsible")
    if isinstance(p, dict):
        p = " ".join(str(p.get(k) or "") for k in ("position", "name"))
    p = re.sub(r"\s+", " ", str(p or "")).strip()
    if p:
        return "Ответственный за производственный экологический контроль", p
    return "Ответственный за обращение с отходами", ""


def document_rows(ctx: ReportContext) -> list[dict]:
    """Перечень документа — отходы стадии площадки, как раздел IV программы
    ПЭК (СР-ЗАЯВ И1): строки ООС другой стадии без факта не входят
    (pek_program.rows_waste поверх collect); без стадии — весь collect()."""
    try:
        from ecodoc.development.pek_program import rows_waste
        return list(rows_waste(ctx))
    except Exception:
        return collect(ctx)


# H-R6 (ЗП-9): место ввода — словами окна, не ключом базы. Стадия площадки —
# поле «Стадия площадки» настроек паспортов (те же слова, что у
# sanitize_sources.SITE_STAGE_FIELD); подписанта грифа своего поля в окне нет
# — данные площадки в «Расширенно: все поля в формате JSON» вкладки ОБЪЕКТ
STAGE_FIELD = "поле «Стадия площадки»: Разработка → Отходы → Настройки паспортов площадки"
_ASK_STAGE = f"уточните стадию площадки ({STAGE_FIELD})"


def stage_gaps(ctx: ReportContext, rows: list[dict]) -> list[str]:
    """Стадия строк ООС и мест накопления (замечание ревью W1 № 1) — показать,
    не решать (В-006 п. 3):
      * норматив отхода — из строки другой стадии (у отхода в ООС других нет):
        «норматив взят из таблицы … стадии «…», а документ составлен в …» —
        как в ПНООЛР, одним пунктом на стадию со списком отходов;
      * стадия не выбрана или «все», а у отхода строки двух стадий — что взята
        «эксплуатация» и почему (одним пунктом);
      * МВНО стройки у площадки без выбранной стадии в документ не вошли;
        у выбранной стадии нет ни одного своего МВНО — каких стадий описаны."""
    from ecodoc.core import sanitize_sources as ss
    stage, pref, unit = site_stage(ctx), oos_stage(ctx), mass_unit(ctx)
    undecided = stage in ("", ss.STAGE_ALL)
    out: list[str] = []
    by_code = _oos_by_code(ctx)
    both: list[dict] = []
    foreign: "OrderedDict[str, list[dict]]" = OrderedDict()
    for r in rows:
        st = str(r.get("norm_stage") or "")
        if r.get("norm_t") is not None and st and st != pref:
            foreign.setdefault(st, []).append(r)
        elif st == pref and any(_stage_of(x.get("stage")) not in ("", pref)
                                and _num(x.get("mass_t")) is not None
                                for x in by_code.get(r.get("fkko") or "", [])):
            both.append(r)
    # норматив из строки другой стадии (запасная) — одним пунктом на стадию
    for st, rs in foreign.items():
        what = ("масса за период строительства" if st == ss.STAGE_BUILD
                else f"масса стадии «{st}»")
        out.append(f"норматив образования взят из таблицы проектной документации стадии "
                   f"«{st}» ({what}) — строки стадии «{pref}» с массой у отхода нет, а "
                   f"документ составлен в {unit}; уточните норматив"
                   + (f" или стадию площадки ({STAGE_FIELD})" if undecided else "")
                   + ": " + "; ".join(_label(r) for r in rs))
    if undecided and both:
        head = ("стадия площадки не выбрана (действующий объект без признаков стройки)"
                if not stage else "стадия площадки — «все» (строительство и эксплуатация)")
        out.append(f"{head}: в проектной документации у отхода строки двух стадий — "
                   f"норматив, объём, цель накопления и получатель взяты по стадии «{pref}» "
                   f"({unit}), строки стадии «{ss.STAGE_BUILD}» не использованы — "
                   + "; ".join(_label(r) for r in both)
                   + (f"; если идёт строительство (реконструкция), {_ASK_STAGE}"
                      if not stage else ""))
    keep, off = _sites_split(ctx)
    if off:
        nums = ", ".join(f"№ {s.get('number')}" if s.get("number") else "без номера" for s in off)
        offst = ", ".join(f"«{x}»" for x in sorted({_stage_of(s.get("stage")) for s in off} - {""}))
        if not stage:
            out.append(f"места накопления стадии {offst or '«строительство»'} по проектной "
                       f"документации (МВНО {nums}) в документ не включены: стадия площадки "
                       f"не выбрана (действующий объект без признаков стройки) — если идёт "
                       f"строительство (реконструкция), {_ASK_STAGE}")
        elif not keep:
            out.append(f"места накопления в проектной документации описаны только для стадии "
                       f"{offst} (МВНО {nums}) — для стадии площадки «{stage}» не описаны: "
                       f"раздел «Места накопления отходов» не печатается; заполните МВНО "
                       f"площадки вручную или {_ASK_STAGE}")
    return out


def doc_gaps(ctx: ReportContext, rows: list[dict] | None = None, site_dir=None,
             req: dict | None = None) -> list[str]:
    """Пробелы документа инвентаризации целиком: gaps() по отходам + реквизиты
    (org_guard), подписант, объект, места накопления, договоры, ответственный.
    Это ответ generate_all, лист «Чего не хватает» черновика и приложение
    черновика (в чистовике — только ответ окну);
    gaps() (его берут ПНООЛР и ООС) — без документной части."""
    rows = rows if rows is not None else document_rows(ctx)
    req = req if req is not None else requisites(ctx)
    out = list(gaps(ctx, rows, site_dir=site_dir))
    out.extend(SP.document_site(ctx)[2])
    org = ctx.organization
    o = main_object(ctx)
    out += req["gaps"]
    if req["blocked"]:
        out.append("чистовик не выпускается (файлы с префиксом ЧЕРНОВИК_): реквизиты "
                   "организации не подтверждены — " + "; ".join(req["blocked"]))
    # протокол с сомнением в номере / с расхождением выводов листов — документ
    # только ЧЕРНОВИК_ (PROT-1, F:prot-3); причина — здесь и первой строкой тела
    for why in unsure_reasons(rows):
        out.append(f"{why} — документ выпущен как {DRAFT_PREFIX}")
    if not getattr(org, "is_individual", False) and not head_title(ctx):
        out.append("не определена должность руководителя (ОПФ в наименовании не "
                   "распознана, должность в карточке не задана) — в грифе и подписи "
                   "«Руководитель»; укажите должность в карточке организации")
    raw = req["view"].get("director_name", "")
    if raw and genitive_fio(raw):
        out.append(f"ФИО руководителя в карточке — в родительном падеже («{raw}»): в "
                   f"грифе и подписи приведено к «{signer_fio(ctx, req)}»; исправьте "
                   f"в карточке организации")
    partial = [_label(r) for r in rows if r.get("composition_incomplete")
               and not r.get("composition_sum_mismatch")]
    if partial:
        out.append("состав, распознанный не полностью, в чистовике не печатается (графа "
                   "«Состав» — прочерк; в черновике — распознанные строки с пометкой): "
                   + "; ".join(partial))
    # ПЛ-34 (ревью B8): сумма состава по протоколу не 100 % — тоже не в чистовик
    mism = [_label(r) for r in rows if r.get("composition_sum_mismatch")]
    if mism:
        out.append("состав по протоколу с суммой не 100 % в чистовике не печатается "
                   "(графа «Состав» — прочерк; в черновике — числа протокола с "
                   "пометкой): " + "; ".join(mism))
    if o is not None and not o.code:
        out.append(f"у объекта «{o.name or 'без наименования'}» нет кода НВОС — на "
                   "титуле и в разделе 1 код не печатается (выписка из реестра объектов "
                   "НВОС)")
    if o is not None and not object_address(ctx, cadastral=False):
        out.append("не указан адрес объекта (площадки) — юридический адрес организации "
                   "вместо него не подставляется")
    if o is not None and is_construction(ctx) and not o.cadastral:
        out.append("не указан кадастровый номер земельного участка (разрешение на "
                   "строительство, п. 4.1.1) — в адресе площадки его нет")
    out += stage_gaps(ctx, rows)
    out += mu_gaps(ctx)
    from ecodoc.core import approver as _approver
    out += _approver.approver_gaps(ctx)
    if _approver.is_set(ctx):
        # ФИО подписанта филиала в родительном падеже — гриф и подпись печатают
        # краткую форму, пробел — словами approver (место ввода словами окна)
        case_gap = _approver.head_fio(ctx, SIGN_WHERE)[1]
        if case_gap:
            out.append(case_gap)
    sites, off = _sites_split(ctx)
    if not sites and not off:
        out.append("не описаны места накопления отходов (МВНО) — раздел «Места "
                   "накопления отходов» не печатается; загрузите раздел ООС/ПНООЛР с "
                   "описанием МВНО или заполните их вручную")
    elif sites:
        for n, s in enumerate(sites, start=1):
            num = str(s.get("number") or n)
            what = str(s.get("kind") or "").strip()
            if not (s.get("capacity_m3") or s.get("volume_m3")):
                out.append(f"МВНО № {num}{f' ({what})' if what else ''}: ёмкость в "
                           f"проектной документации не указана")
            desc_raw = s.get("description") or s.get("name")
            if quote_truncated(desc_raw):
                where = str(s.get("src") or "проектная документация") + (
                    f", стр. {s['page']}" if s.get("page") else "")
                out.append(f"МВНО № {num}: описание в базе обрезано при разборе («…"
                           f"{quote_text(desc_raw)[-30:]}») — в документе приведено до "
                           f"последнего целого предложения; полный текст — {where}")
            if not [w for w in s.get("wastes") or [] if isinstance(w, dict)]:
                txt = str(s.get("wastes_text") or "").strip()
                out.append(f"МВНО № {num}: отходы по ФККО к месту накопления не привязаны"
                           + (f" (в описании — «{txt}»)" if txt else ""))
        loose = [r for r in rows if not any(site_has(s, r) for s in sites)]
        if loose:
            out.append("место накопления по проектной документации не указано для: "
                       + "; ".join(_label(r) for r in loose) + " — уточните МВНО")
    for c in foreign_contracts(ctx):
        out.append(f"договор {contract_label(c) or 'без номера'} "
                   f"({c.get('counterparty') or c.get('receiver') or '—'}): "
                   f"{c.get('foreign_customer')} — в разделе «Передача отходов» не указан")
    if not responsible(ctx)[1]:
        out.append("не указан ответственный за обращение с отходами (по приказу о назначении "
                   "или ответственный по программе ПЭК) — в подписи пустая строка для подписи "
                   "от руки")
    return list(dict.fromkeys(out))


def notes(ctx: ReportContext, rows: list[dict] | None = None,
          req: dict | None = None) -> list[str]:
    """Неблокирующие справки документа — отдельный канал ответа 'notes' (не
    «чего не хватает» и не в документ; черновиком документ не делают), как у
    заявки НВОС, плана НМУ и письма ТУ:
      * напоминания стража «не сверено» (org_guard.is_reminder — режим по
        умолчанию; в режиме unverified='draft' такая запись блокирующая и
        остаётся строкой doc_gaps);
      * строки состава паспорта / ООС, которые не компоненты (насыпная
        плотность, единицы среды): в графу «Состав» не включены; плотность —
        в графе плотности, если та была пуста."""
    rows = rows if rows is not None else document_rows(ctx)
    req = req if req is not None else requisites(ctx)
    out = list(req.get("notes") or [])
    for r in rows:
        skipped = r.get("composition_skipped") or {}
        for kind, items in skipped.items():
            if not items:
                continue
            if kind == SHARE_OVER_100:
                # доля компонента больше 100 % — в графу «Состав» не напечатана
                out.append(f"{_label(r)}: в графу «Состав» не включены строки состава — "
                           f"{kind}: {', '.join(items)}")
                continue
            line = (f"{_label(r)}: в графу «Состав» не включены строки паспорта — не "
                    f"компоненты состава ({kind}): {', '.join(items)}")
            if kind == "единицы плотности" and r.get("density_src") == "паспорт отхода":
                line += (f"; насыпная плотность {fmt_num(r['density'])} т/м³ — в графе "
                         f"«Плотность, т/м³» перечня (по паспорту отхода)")
                if r.get("passport_density_note"):
                    # единица плотности в строке паспорта не указана — число
                    # принято за т/м³ (кг/м³ ÷ 1000) по величине (ЗП-10, PT)
                    line += f"; {r['passport_density_note']}"
            out.append(line)
    return list(dict.fromkeys(out))


def _label(r: dict) -> str:
    """Название строки для текста: наименование, иначе код с пробелами."""
    from ecodoc.core import fkko
    return (r.get("name") or (fkko.fmt(r["fkko"]) if r.get("fkko") else "")
            or "отход без наименования")


# ──────────────────────────────────────────────────────────────────────────
# общие помощники .docx для документов контура «Отходы» (инвентаризация,
# ПНООЛР, ТУ): один стиль — Times New Roman 12, «Table Grid», поля 2/3 см
# ──────────────────────────────────────────────────────────────────────────
def docx_new(landscape: bool = False):
    """Документ А4 (раньше — Letter 21,59 × 27,94 python-docx по умолчанию:
    инвентаризация отходов, ПНООЛР и ТУ выходили не на А4 — Ф1), поля
    2,5/1,5/2/2 см, Times New Roman 12 и для кириллицы, Heading 1–3 чёрные
    жирные 14/13/12 — всё через core/docx_base.new_document."""
    from ecodoc.core import docx_base
    return docx_base.new_document(margins=(2.5, 1.5, 2, 2), landscape=landscape)


def docx_heading(doc, text: str, level: int = 1):
    return doc.add_heading(text, level=level)


def docx_para(doc, text: str, bold: bool = False, italic: bool = False,
              align: str = "", size: int | None = None):
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Pt

    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold, run.italic = bold, italic
    if size:
        run.font.size = Pt(size)
    if align == "center":
        p.alignment = AL.CENTER
    elif align == "right":
        p.alignment = AL.RIGHT
    elif align == "justify":
        p.alignment = AL.JUSTIFY
    return p


def docx_table(doc, header: list[str], rows: list[list], widths_cm: list | None = None,
               font_size: int = 10, empty_text: str = "данные отсутствуют"):
    """Таблица «Table Grid» с жирной шапкой; пустая — одной строкой-пометкой."""
    from docx.shared import Cm, Pt

    table = doc.add_table(rows=1, cols=len(header))
    table.style = "Table Grid"

    def _fill(cell, text, bold=False):
        cell.text = ""
        run = cell.paragraphs[0].add_run(str(text))
        run.bold = bold
        run.font.size = Pt(font_size)

    for i, text in enumerate(header):
        _fill(table.rows[0].cells[i], text, bold=True)
    for r in rows:
        cells = table.add_row().cells
        for i, text in enumerate(r):
            _fill(cells[i], "—" if text in (None, "") else text)
    if not rows:
        cells = table.add_row().cells
        merged = cells[0].merge(cells[-1]) if len(cells) > 1 else cells[0]
        _fill(merged, empty_text)
    if widths_cm:
        table.autofit = False
        for row in table.rows:
            for cell, w in zip(row.cells, widths_cm):
                cell.width = Cm(w)
    doc.add_paragraph()
    return table


def docx_bullets(doc, items: list[str]):
    for it in items:
        doc.add_paragraph(it, style="List Bullet")


def docx_approval(doc, ctx: ReportContext, year: int | None = None):
    """Гриф «УТВЕРЖДАЮ» справа (ПНООЛР): должность по данным (head_title_for —
    у ИП «Индивидуальный предприниматель», «Генеральный директор» только у
    хозяйственного общества или по документу, иначе «Руководитель»),
    организация с ОПФ, подпись «Фамилия И.О.» (родительный падеж договора →
    именительный), дата, М.П. Чужое/заглушка из карточки не печатается
    (страж core/org_guard). Раньше: «Генеральный директор» по умолчанию формы
    у ГУП/ИП и «__________ Зверева Евгения Николаевича» (СР-ЗАЯВ И3, В4)."""
    for i, line in enumerate(approval_lines(ctx, word="УТВЕРЖДАЮ", year=year)):
        docx_para(doc, line, bold=(i == 0), align="right")


def _org_rows(ctx: ReportContext) -> list[list[str]]:
    org = ctx.organization
    o = main_object(ctx)
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    rows = [
        ["Полное наименование", org.name or org.short_name or NA],
        ["Сокращённое наименование", org.short_name or NA],
        ["ИНН / КПП", f"{org.inn or NA} / {org.kpp or NA}"],
        ["ОГРН / ОГРНИП", org.ogrn or NA],
        ["ОКПО", org.okpo or NA],
        ["ОКВЭД (основной)", org.okved or NA],
        ["Юридический адрес", org.address or NA],
        ["Руководитель", " ".join(x for x in (org.official_title, org.director_name) if x)
         or NA],
        ["Телефон / e-mail", ", ".join(x for x in (org.phone, org.email) if x) or NA],
        ["Объект НВОС (код)", o.code if o else NA],
        ["Наименование объекта", (o.name if o else "") or extra.get("site_name") or NA],
        ["Категория объекта", (o.category if o else "") or NA],
        ["Адрес объекта", object_address(ctx, cadastral=False) or NA],
    ]
    return rows


def _by_class(rows: list[dict]) -> list[list[str]]:
    out = []
    for cls in (1, 2, 3, 4, 5):
        rs = [r for r in rows if r["hazard"] == cls]
        if not rs:
            continue
        out.append([f"{_roman(cls)} класс", str(len(rs)),
                    fmt_num(sum(r["norm_t"] or 0 for r in rs) or None),
                    fmt_num(sum(r["fact_year"] or 0 for r in rs) or None),
                    fmt_num(sum(r["generated"] or 0 for r in rs) or None)])
    unknown = [r for r in rows if r["hazard"] not in (1, 2, 3, 4, 5)]
    if unknown:
        out.append(["класс не определён", str(len(unknown)), "—", "—",
                    fmt_num(sum(r["generated"] or 0 for r in unknown) or None)])
    out.append(["ИТОГО", str(len(rows)),
                fmt_num(sum(r["norm_t"] or 0 for r in rows) or None),
                fmt_num(sum(r["fact_year"] or 0 for r in rows) or None),
                fmt_num(sum(r["generated"] or 0 for r in rows) or None)])
    return out


def _roman(cls) -> str:
    from ecodoc.core import fkko
    return fkko.roman(cls) or "—"


def _fmt_code(code: str) -> str:
    from ecodoc.core import fkko
    return fkko.fmt(code) if code else NA


_ACC = {"утилизация": "утилизацию", "обработка": "обработку",
        "обезвреживание": "обезвреживание", "размещение": "размещение",
        "хранение": "хранение", "захоронение": "захоронение",
        "переработка": "переработку", "рекультивация": "рекультивацию",
        "использование": "использование"}
# составная цель: «обработка/утилизация» (oos_tables), «размещение/утилизация»
# (акт), «обработка, утилизация», «обработка и утилизация»
_OP_SEP = re.compile(r"(\s*[/,]\s*|\s+и\s+)")


def _op_parts(text) -> list[str]:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return [p.strip() for i, p in enumerate(_OP_SEP.split(s)) if i % 2 == 0 and p.strip()]


def op_accusative(op: str) -> str:
    """«утилизация» → «утилизацию» (для «передача на …»); составная цель —
    по частям: «обработка/утилизация» → «обработку/утилизацию»,
    «размещение/утилизация» → «размещение/утилизацию» (замечание ревью W1
    № 2: было «передача на обработка/утилизация»). Незнакомое слово — как
    есть."""
    s = re.sub(r"\s+", " ", str(op or "")).strip()
    return "".join(p if i % 2 else _ACC.get(p.strip().lower(), p)
                   for i, p in enumerate(_OP_SEP.split(s)))


def op_text(text) -> str:
    """Цель накопления / операция для документа: пробелы схлопнуты; известная
    операция («Утилизация», «Обработка/Утилизация») — строчными, «Передача …»
    — со строчной; прочее («ТКО, региональный оператор») — как в источнике."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    parts = _op_parts(s)
    if parts and all(p.lower() in _ACC for p in parts):
        return s.lower()
    if s.lower().startswith("передач"):
        return s[:1].lower() + s[1:]
    return s


def _is_transfer_aim(text) -> bool:
    """Цель сама называет передачу («передача на рекультивацию»)."""
    return str(text or "").strip().lower().startswith("передач")


def _origin_text(r: dict) -> str:
    """Источник образования для таблиц: типовой (у позиции без кода) — с
    пометкой, пустой — «—»; формулировка справочника ФККО/ООС — как есть."""
    if not r.get("origin"):
        return NA
    return r["origin"] + (" (типовой процесс — уточните)" if r.get("origin_typical") else "")


def _handling(r: dict) -> str:
    ops = ", ".join(op_accusative(o) for o in r["operations"]) if r["operations"] else ""
    rec = "; ".join(r["receivers"]) if r["receivers"] else ""
    if ops and rec:
        return f"передача на {ops}: {rec}"
    if ops:
        return f"передача на {ops} специализированной организации по договору"
    if rec:
        return f"передача по договору: {rec}"
    return "накопление, передача лицензированной организации по договору"


# ── помощники документа инвентаризации (волна C; _handling/_origin_text выше
# остаются как были — их печатает ПНООЛР) ───────────────────────────────────
def handling_text(r: dict) -> str:
    """«передача на обработку: АО «Региональный оператор»» — цель
    накопления по проекту (ООС), иначе операция по актам; получатели по ООС и
    актам; операция акта, отличная от проектной, — в скобках. Ничего нет —
    «—» (раньше «накопление, передача лицензированной организации по
    договору» у отхода без единого сведения — СР-ЗАЯВ И6).

    «Передача …» — только когда получатель известен (сноска ООС или
    справка-акт) или цель сама называет передачу (замечание ревью W1 № 2):
    без получателя цель печатается как в источнике — «размещение (по
    проектной документации)», «размещение/утилизация (по акту)» — у завода
    может быть собственный объект размещения (gap «не указан получатель …
    уточните, собственный ли объект»). Составная цель склоняется по частям
    («передача на обработку/утилизацию»)."""
    op = op_text(r.get("oos_handling"))
    acts = [op_text(o) for o in r.get("operations") or [] if str(o or "").strip()]
    recs = receivers_of(r)
    other: list[str] = []
    if op:
        other = [o for o in acts if o.lower() != op.lower()]
        if _is_transfer_aim(op):
            text = op
        elif recs:
            text = "передача на " + op_accusative(op)
        else:
            text = op + " (по проектной документации)"
    elif acts:
        text = ("передача на " + ", ".join(op_accusative(o) for o in acts) if recs
                else ", ".join(acts) + " (по акту)")
    else:
        text = "передача" if recs else ""
    if recs:
        text += ": " + "; ".join(recs)
    if other:
        text += f" (по акту — {', '.join(other)})"
    return text or NA


def origin_text(r: dict, draft: bool = False) -> str:
    """Источник образования для документа: формулировка ООС/справочника ФККО
    как есть; типовая по группе (у позиции без кода) — только в черновике с
    пометкой «уточните», в чистовике прочерк (gap остаётся)."""
    if not r.get("origin"):
        return NA
    if r.get("origin_typical"):
        return r["origin"] + " (типовой процесс — уточните)" if draft else NA
    return r["origin"]


def composition_text(r: dict, draft: bool = False) -> str:
    """Состав для документа и перечня: в черновике — с пометкой неполноты
    («[состав распознан не полностью: …]»); в чистовике без служебной
    пометки, а распознанный не полностью (сумма не 100 %) — не печатается
    (gap «состав распознан не полностью» остаётся); так же состав протокола с
    суммой 99–101 %, но не 100 (ПЛ-34, composition_sum_mismatch). Пусто —
    состава нет."""
    if draft:
        return str(r.get("composition") or "")
    if r.get("composition_incomplete"):
        return ""
    return str(r.get("composition_plain") or r.get("composition") or "")


_QDOT = re.compile(r"(?<![\d.])(\d+)\.(\d+)(?![\d.\-/])")


def quote_text(text) -> str:
    """Цитата из проектной документации в документ: «6.0 м3» → «6,0 м3»
    (даты и номера протоколов не трогаются)."""
    return _QDOT.sub(r"\1,\2", re.sub(r"\s+", " ", str(text or "")).strip())


_QUOTE_END = re.compile(r"[.!?…;»\")]$")
_SENTENCE_END = re.compile(r"[.!?…](?=\s+[А-ЯЁA-Z«\"])")
# разбор ООС режет описание МВНО на 300 знаках (parsers/oos_tables, ИИ-путь
# analyzer): «…по договору со специализированной/лицензир» (ООС стр. 63)
_PARSER_CUT = 300


def quote_truncated(text) -> bool:
    """Цитата обрезана при разборе: длина — у предела разбора (300 знаков) и
    в конце нет знака конца фразы. Запись короче (введённая вручную без
    точки) обрезанной не считается."""
    s = quote_text(text)
    return bool(s) and len(s) >= _PARSER_CUT - 5 and not _QUOTE_END.search(s)


def site_description(s: dict) -> str:
    """Назначение и устройство МВНО — цитата из проектной документации (6.0 →
    6,0), с прописной буквы, без точки в конце; обрезанная при разборе —
    до последнего целого предложения (оборванное слово в документ не идёт,
    gap в doc_gaps), а если целого предложения нет — с многоточием."""
    text = quote_text(s.get("description") or s.get("name"))
    if not text:
        return ""
    if quote_truncated(text):
        ends = [m.end() for m in _SENTENCE_END.finditer(text)]
        text = text[:ends[-1]] if ends else text + "…"
    text = text.rstrip(".").strip()
    return text[:1].upper() + text[1:]


_SURFACES = [
    (re.compile(r"асфальтобетонн\w*\s+площадк", re.I), "асфальтобетонная площадка"),
    (re.compile(r"площадк\w*\s+с\s+тв[её]рд\w*\s+покрыти", re.I), "площадка с твердым покрытием"),
    (re.compile(r"бетонн\w*\s+площадк", re.I), "бетонная площадка"),
    (re.compile(r"тв[её]рд\w*\s+покрыти", re.I), "твердое покрытие"),
]


def site_surface(s: dict) -> str:
    """Покрытие места накопления — только если оно названо в описании МВНО."""
    desc = " ".join(str(s.get(k) or "") for k in ("surface", "cover", "description", "name"))
    if s.get("surface") or s.get("cover"):
        return quote_text(s.get("surface") or s.get("cover"))
    for rx, label in _SURFACES:
        if rx.search(desc):
            return label
    return ""


def _dec(v) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v).replace(",", "."))
    except Exception:
        return None


def _dsum(values) -> Decimal:
    return sum((d for d in (_dec(v) for v in values) if d is not None), Decimal(0))


def plural(n: int, forms: tuple[str, str, str]) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


_VID = ("вид", "вида", "видов")
# сноска к неполному итогу м³ (сводка .docx и перечень .xlsx)
M3_FOOTNOTE = "* Без отходов, для которых в проектной документации нет ни объёма, ни плотности: "


def class_totals(rows: list[dict]) -> list[dict]:
    """Итоги по классам и ИТОГО (как ООС табл. 7.5: всегда пара т / м³):
    {label, n, norm_t, norm_m3, m3_missing [строки без м³], m3_calc, fact,
    generated}. Суммы — Decimal (184,548 т / 124,37 м³ без хвостов float)."""
    def agg(rs: list[dict], label: str) -> dict:
        with_t = [r for r in rs if r.get("norm_t") is not None]
        with_m3 = [r for r in rs if r.get("norm_m3") is not None]
        return {"label": label, "n": len(rs),
                "norm_t": _dsum(r["norm_t"] for r in with_t) if with_t else None,
                "norm_m3": _dsum(r["norm_m3"] for r in with_m3) if with_m3 else None,
                "m3_missing": [r for r in with_t if r.get("norm_m3") is None],
                "m3_calc": any(r.get("norm_m3_calc") for r in rs),
                "fact": _dsum(r.get("fact_year") for r in rs) or None,
                "generated": _dsum(r.get("generated") for r in rs) or None}
    out = []
    for cls in (1, 2, 3, 4, 5):
        rs = [r for r in rows if r["hazard"] == cls]
        if rs:
            out.append(agg(rs, f"{_roman(cls)} класс"))
    unknown = [r for r in rows if r["hazard"] not in (1, 2, 3, 4, 5)]
    if unknown:
        out.append(agg(unknown, "класс не определён"))
    out.append(agg(rows, "ИТОГО"))
    return out


def _object_code_line(o) -> str:
    """«объект НВОС: код NN-NNNN-NNNNNN-П, III категория» — код и категория
    только при наличии (никаких «(код )», СР-ЗАЯВ И3)."""
    if o is None:
        return ""
    code, cat = str(o.code or "").strip(), str(o.category or "").strip()
    if code:
        return f"объект НВОС: код {code}" + (f", {cat} категория" if cat else "")
    if cat:
        return f"категория объекта НВОС: {cat}"
    return ""


def _extract_for(ctx: ReportContext, o) -> dict:
    """Выписка из реестра объектов НВОС по коду объекта (extra.nvos_extracts /
    nvos_extract), пусто — нет."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    code = str(getattr(o, "code", "") or "").strip() if o else ""
    by_code = extra.get("nvos_extracts") if isinstance(extra.get("nvos_extracts"), dict) else {}
    rec = by_code.get(code) if code else None
    if isinstance(rec, dict):
        return rec
    lead = extra.get("nvos_extract")
    if isinstance(lead, dict) and code and code in (lead.get("codes") or []):
        return lead
    return {}


def okved_text(ctx: ReportContext, okved: str) -> str:
    """«41.20 Строительство жилых и нежилых зданий» — расшифровка из выписки
    НВОС, если код тот же; иначе код как есть."""
    okved = str(okved or "").strip()
    if not okved:
        return ""
    ext = _extract_for(ctx, main_object(ctx))
    if ext and str(ext.get("okved") or "").strip() == okved and ext.get("okved_name"):
        return f"{okved} {str(ext['okved_name']).strip()}"
    return okved


def _departments(ctx: ReportContext) -> list[dict]:
    """Подразделения/процессы из extra.departments: [{name, process, wastes:[fkko]}]."""
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    src = extra.get("departments") or extra.get("waste_sources") or []
    return [d for d in src if isinstance(d, dict) and d.get("name")]


def _sec_title(doc, ctx: ReportContext, draft: bool, req: dict) -> None:
    """Титул как у эталонов (ПЭК, отчёт по инвентаризации того же разработчика;
    СР-ЗАЯВ И3): гриф справа, название, организация, «для строительной
    площадки», объект прописными, «по адресу: … кадастровый номер: …», код и
    категория объекта — только при наличии (никаких «(код )»), год."""
    org = ctx.organization
    o = main_object(ctx)
    for i, line in enumerate(approval_lines(ctx, word=approval_word(ctx),
                                            year=_today().year,
                                            draft=draft, req=req)):
        docx_para(doc, line, bold=(i == 0), align="right")
    for _ in range(4):
        doc.add_paragraph()
    docx_para(doc, DOC_TITLE, bold=True, align="center", size=16)
    docx_para(doc, org.name or org.short_name or _mark("наименование организации", draft),
              bold=True, align="center", size=14)
    if is_construction(ctx):
        docx_para(doc, "для строительной площадки", align="center")
    name = str(o.name or "").strip() if o else ""
    if name:
        docx_para(doc, name.upper(), bold=True, align="center")
    elif draft:
        docx_para(doc, _mark("наименование объекта (как в выписке из реестра НВОС)", True),
                  align="center")
    addr = object_address(ctx)
    if addr:
        docx_para(doc, f"по адресу: {addr}", align="center")
    elif draft:
        docx_para(doc, "по адресу: " + _mark("адрес объекта", True), align="center")
    code_line = _object_code_line(o)
    if code_line:
        docx_para(doc, code_line, align="center")
    elif draft:
        docx_para(doc, "объект НВОС: " + _mark("код объекта по выписке из реестра объектов "
                                                 "НВОС", True), align="center")
    docx_para(doc, f"по состоянию на {_year(ctx) or _today().year} год", align="center")
    for _ in range(8):
        doc.add_paragraph()
    docx_para(doc, f"{_today().year} г.", align="center")
    doc.add_page_break()


def _sec_intro(doc, ctx: ReportContext, rows: list[dict], req: dict | None = None) -> None:
    from ecodoc.core import docx_base
    year = _year(ctx)
    o = main_object(ctx)
    docx_base.heading(doc, "Введение", 1)
    details = []
    if o and o.code:
        details.append(f"код объекта НВОС {o.code}")
    if o and o.category:
        details.append(f"{o.category} категория")
    addr = object_address(ctx)
    if addr:
        details.append(f"адрес: {addr}")
    obj = f"на объекте «{o.name}»" if o and o.name else "на объекте"
    docx_para(doc, (
        f"Инвентаризация отходов производства и потребления проведена "
        f"{org_short_name(ctx, req) or 'организацией'} {obj}"
        + (f" ({', '.join(details)})" if details else "")
        + f" по состоянию на {str(year) + ' год' if year else 'текущий период'}."),
        align="justify")
    docx_para(doc, (
        "Цель инвентаризации — установить полный перечень видов отходов, "
        "образующихся в результате хозяйственной деятельности, их количество, "
        "источники (процессы) образования, классы опасности и способы "
        "обращения — как основу для учёта отходов, паспортизации, разработки "
        "нормативов образования и представления отчётности."), align="justify")
    docx_para(doc, "Основание и нормативная база:", bold=True)
    # методические указания ПНООЛР по дате отчёта (ПЛ-27): с 01.09.2026 —
    # реквизиты № 228 из forms_norms.NORMS['pnoolr'] (title, акт, reg — без
    # служебной скобки «(с 01.09.2026; до неё — …)», ЗП-8 N-pnoolr228-7), до —
    # № 1021, как было (пп. 17–18 — структура сведений, слова верны)
    mu_line = (_mu_228_line() if mu_1021_lapsed(ctx) else
               "Методические указания по разработке проектов нормативов образования "
               "отходов и лимитов на их размещение (приказ Минприроды России от "
               "07.12.2020 № 1021) — структура сведений об отходах и о хозяйственной "
               "деятельности;")
    day = report_date(ctx)
    docx_bullets(doc, [
        "Федеральный закон от 24.06.1998 № 89-ФЗ «Об отходах производства и "
        "потребления» — ст. 11 (требования при эксплуатации объектов), ст. 14 "
        "(отнесение отходов к классам опасности, паспорта), ст. 18 (нормативы "
        "образования отходов и лимиты), ст. 19 (учёт отходов);",
        "Федеральный классификационный каталог отходов (приказ Росприроднадзора "
        "от 22.05.2017 № 242, с изменениями);",
        "Критерии отнесения отходов к I–V классам опасности (приказ Минприроды "
        "России от 31.03.2025 № 158);",
        f"Порядок учёта в области обращения с отходами ({_accounting_npa(day)});",
        mu_line,
        f"Типовая форма паспорта отходов I–IV классов опасности ({_passport_act(day)}).",
    ])
    haz = sum(1 for r in rows if r["hazard"] in (1, 2, 3, 4))
    v5 = sum(1 for r in rows if r["hazard"] == 5)
    docx_para(doc, (
        f"Всего по результатам инвентаризации выявлено {len(rows)} "
        f"{plural(len(rows), _VID)} отходов; из них I–IV классов опасности — {haz}, "
        f"V класса — {v5}."), align="justify")


# ── методические указания ПНООЛР: № 1021 утратил силу с 01.09.2026 (ПЛ-27,
# P6-10, шаг 1; ЗП-8: таблица раздела 2 — по блок-схемам п. 17 № 1021, не
# по прил. 2, после смены — без ссылки; текста № 228 в «Формах» нет — номера его приложений не
# подставляются), меняются перечень НПА и вывод «разработать нормативы … по
# приказу …»; ссылка на приложение № 1021 — пробел «сверьте с приказом № 228».
# Реквизиты — строкой core/forms_norms.NORMS['pnoolr'], граница — его
# switch_date (своих констант нет).
def _pnoolr_norm() -> dict:
    try:
        from ecodoc.core.forms_norms import NORMS
        n = NORMS.get("pnoolr")
        return n if isinstance(n, dict) else {}
    except Exception:
        return {}


def _parse_date(value) -> _dt.date | None:
    s = str(value or "").strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return _dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def report_date(ctx: ReportContext) -> _dt.date:
    """Дата отчёта, по которой выбираются действующие НПА: extra.
    waste_inventory.date (ДД.ММ.ГГГГ или ГГГГ-ММ-ДД), иначе «сегодня»
    программы (refdata.today) — документ составляется по НПА, действующим на
    дату составления."""
    cfg = _cfg(ctx)
    return _parse_date(cfg.get("date") or cfg.get("approval_date")) or _today()


def mu_1021_lapsed(ctx: ReportContext) -> bool:
    """Дата отчёта не раньше switch_date ПНООЛР (forms_norms: 01.09.2026) —
    приказ № 1021 утратил силу, действует № 228."""
    switch = _parse_date(_pnoolr_norm().get("switch_date"))
    return bool(switch and _pnoolr_norm().get("npa") and report_date(ctx) >= switch)


def _mu_npa() -> str:
    """Строка forms_norms.NORMS['pnoolr']['npa'] как есть («приказ Минприроды
    России от 16.04.2026 № 228 (с 01.09.2026; до неё — …) — методические
    указания …»)."""
    return re.sub(r"\s+", " ", str(_pnoolr_norm().get("npa") or "")).strip()


def _mu_act() -> str:
    """Реквизиты действующего приказа из той же строки: «приказ Минприроды
    России от 16.04.2026 № 228»; пусто — строка не распознана."""
    m = re.match(r"(приказ\b.*?№\s*\d+)", _mu_npa())
    return m.group(1) if m else ""


def _mu_no() -> str:
    m = re.search(r"№\s*(\d+)", _mu_act())
    return f"№ {m.group(1)}" if m else ""


def _mu_switch_text() -> str:
    d = _parse_date(_pnoolr_norm().get("switch_date"))
    return d.strftime("%d.%m.%Y") if d else ""


def mu_gaps(ctx: ReportContext) -> list[str]:
    """Пробелы о методических указаниях ПНООЛР в документе. Раньше — «ссылка
    на приложение 2 к приказу № 1021 … — сверьте с приказом № 228»; с ЗП-8
    (N-pnoolr228-8) таблица раздела 2 до 01.09.2026 ссылается на блок-схемы
    п. 17 № 1021, после — без ссылки на МУ (в № 228 такого раздела нет):
    сверять нечего — пусто."""
    return []


def _mu_228_line() -> str:
    """Строка перечня НПА о Методических указаниях № 228 — из ключей
    forms_norms.NORMS['pnoolr'] (title, акт из строки npa, reg)."""
    n = _pnoolr_norm()
    title = re.sub(r"\s+", " ", str(n.get("title") or "")).strip()
    act, reg = _mu_act(), re.sub(r"\s+", " ", str(n.get("reg") or "")).strip()
    if not (title and act):
        mu = _mu_npa()
        return mu[:1].upper() + mu[1:] + ";"
    return f"{title} ({act}" + (f", {reg}" if reg else "") + ");"


def _act_on(kind: str, day: _dt.date) -> str:
    """Акт, сменившийся 01.09.2026 (паспортизация № 1026 → № 286, учёт
    № 1028 → № 227), действовавший на дату отчёта — oos_structure.act_on
    (реестр НПА одним местом), без названия в кавычках и служебных скобок."""
    from ecodoc.development.oos_structure import act_on
    return act_on(kind, day).split(" «", 1)[0].strip()


def _accounting_npa(day: _dt.date | None = None) -> str:
    """Порядок учёта отходов на дату отчёта: до 01.09.2026 — приказ № 1028, с
    01.09.2026 — № 227 (oos_structure.act_on; без хвоста «(с 01.09.2026 — …)»:
    отчёт 2025 г. не ссылается на приказ 2026 г.). Без даты — сегодня."""
    fallback = "приказ Минприроды России от 08.12.2020 № 1028, с изменениями"
    try:
        return _act_on("accounting", day or _today()) or fallback
    except Exception:
        return fallback


def _passport_act(day: _dt.date | None = None) -> str:
    """Типовая форма паспорта отходов на дату отчёта: до 01.09.2026 — приказ
    № 1026, с 01.09.2026 — № 286 (oos_structure.act_on)."""
    try:
        return _act_on("passport", day or _today())
    except Exception:
        return "приказ Минприроды России от 15.05.2026 № 286"


def _passport_no(day: _dt.date | None = None) -> str:
    m = re.search(r"№\s*\d+", _passport_act(day))
    return m.group(0) if m else ""


def _category_note(cat: str) -> str:
    """Что категория значит для нормативов и отчётности. Пункты ст. 18 ФЗ-89 —
    core/applicability.FZ89_ST18 (ред. от 23.03.2026; так с 01.01.2020,
    № 450-ФЗ): разрабатывают только I–II (п. 2); III — отчётность об отходах
    в составе отчёта о ПЭК (п. 5; раньше в тексте был несуществующий «п. 7»);
    IV — не требуется (п. 6; раньше «пп. 2, 5» — пункт III категории)."""
    from ecodoc.core.applicability import FZ89_ST18 as st
    if cat in ("I", "II"):
        return (f"Объект {cat} категории: нормативы образования отходов и лимиты на их "
                "размещение устанавливаются в составе комплексного экологического "
                "разрешения (I) / декларации о воздействии (II) — ст. 18 ФЗ-89.")
    if cat == "III":
        return ("Объект III категории: нормативы образования отходов и лимиты на их "
                f"размещение не разрабатываются (пп. {st['develop'][3:]}, {st['iii'][3:]} "
                "ст. 18 ФЗ-89); сведения об образовании, утилизации, обезвреживании и "
                "размещении отходов представляются в составе отчёта об организации и о "
                "результатах производственного экологического контроля "
                f"({st['iii']} ст. 18 ФЗ-89).")
    if cat == "IV":
        return ("Объект IV категории: нормативы образования отходов и лимиты на их "
                f"размещение не разрабатываются (пп. {st['develop'][3:]}, {st['iv'][3:]} "
                "ст. 18 ФЗ-89).")
    return ""


def _org_table(ctx: ReportContext, req: dict) -> list[list[str]]:
    """Раздел 1: реквизиты по стражу (чужое/заглушка — прочерк), должность по
    данным, объект с кадастровым номером, РНС и выписка — только что есть."""
    org = ctx.organization
    v = req["view"]
    o = main_object(ctx)
    ip = bool(getattr(org, "is_individual", False))
    short = org_short_name(ctx) if "short_name" not in req["hidden"] else ""
    rows = [["Полное наименование", v["name"] or v["short_name"] or NA],
            ["Сокращённое наименование", short or NA]]
    if ip:
        rows += [["ИНН", v["inn"] or NA], ["ОГРНИП", v["ogrn"] or NA]]
    else:
        rows += [["ИНН / КПП", f"{v['inn'] or NA} / {v['kpp'] or NA}"],
                 ["ОГРН", v["ogrn"] or NA]]
    fio = _fio_raw(ctx, req)
    if fio and genitive_fio(fio):
        fio = signer_fio(ctx, req)
    rows += [["ОКПО", v["okpo"] or NA],
             ["ОКВЭД (основной)", okved_text(ctx, v["okved"]) or NA],
             ["Юридический адрес", v["address"] or NA],
             ["Руководитель", " ".join(x for x in (head_title(ctx), fio) if x) or NA],
             ["Телефон / e-mail", ", ".join(x for x in (v["phone"], v["email"]) if x) or NA],
             ["Объект НВОС (код)", (o.code if o else "") or NA],
             ["Наименование объекта", (o.name if o else "") or NA],
             ["Категория объекта", (o.category if o else "") or NA],
             ["Адрес объекта", object_address(ctx, cadastral=False) or NA]]
    if o and o.cadastral:
        rows.append(["Кадастровый номер земельного участка", o.cadastral])
    if o and o.permit_number:
        rows.append(["Разрешение на строительство",
                     f"№ {o.permit_number}" + (f" от {o.permit_date}" if o.permit_date else "")
                     + (f", действует до {o.permit_valid_until}" if o.permit_valid_until else "")])
    ext = _extract_for(ctx, o)
    if ext.get("number"):
        rows.append(["Выписка из реестра объектов НВОС",
                     f"№ {ext['number']}" + (f" от {ext['date']}" if ext.get("date") else "")
                     + (f", {ext['authority']}" if ext.get("authority") else "")])
    return rows


def _sec_general(doc, ctx: ReportContext, title: str = "1. Общие сведения об организации "
                 "и объекте", req: dict | None = None) -> None:
    from ecodoc.core import docx_base
    req = req if req is not None else requisites(ctx)
    docx_base.heading(doc, title, 1)
    docx_table(doc, ["Показатель", "Сведения"], _org_table(ctx, req), widths_cm=[6, 11],
               font_size=11)
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    prof = extra.get("profile") or {}
    notes = []
    if prof.get("is_msp"):
        notes.append("Организация относится к субъектам малого и среднего "
                     "предпринимательства.")
    o = main_object(ctx)
    note = _category_note((o.category if o else "") or "")
    if note:
        notes.append(note)
    for n in notes:
        docx_para(doc, n, align="justify")


def _sec_sources(doc, ctx: ReportContext, rows: list[dict],
                 title: str = "2. Источники образования отходов (характеристика "
                              "хозяйственной деятельности)",
                 draft: bool = False, req: dict | None = None) -> None:
    from ecodoc.core import docx_base
    docx_base.heading(doc, title, 1)
    req = req if req is not None else requisites(ctx)
    o = main_object(ctx)
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    prof = extra.get("profile") or {}
    build = is_construction(ctx)
    mode = []
    if prof.get("staff"):
        mode.append(f"численность персонала — {prof['staff']} чел.")
    if prof.get("work_mode"):
        mode.append(f"режим работы — {prof['work_mode']}")
    if prof.get("area_m2"):
        mode.append(f"площадь территории — {prof['area_m2']} м²")
    obj = ""
    if o and o.name:
        obj = f"Объект: {o.name}"
        if build and o.permit_number:
            obj += (f" (строительная площадка; разрешение на строительство № "
                    f"{o.permit_number}" + (f" от {o.permit_date}" if o.permit_date else "") + ")")
        obj += ". "
    # объект — только из карточки объекта: имя площадки в программе
    # (extra.site_name, «Проверка — объект А») — не наименование объекта
    docx_para(doc, (
        f"Основной вид деятельности по ОКВЭД: {okved_text(ctx, req['view']['okved']) or NOT_SET}. "
        + obj
        + ("; ".join(mode).capitalize() + "." if mode else
           "Режим работы, численность персонала, площадь территории и помещений "
           "принимаются по исходным данным предприятия.")), align="justify")
    deps = _departments(ctx)
    # графы таблицы — блоки п. 17 № 1021 (сырьё — операции — продукция —
    # отходы — обращение), а не прил. 2 («Сведения об образуемых отходах»);
    # в № 228 такого раздела нет — после 01.09.2026 без ссылки на МУ
    # (проверяющий ЗП-8, N-pnoolr228-8)
    docx_para(doc, "Подразделения (участки) и технологические процессы, в "
                   "результате которых образуются отходы"
              + ("" if mu_1021_lapsed(ctx) else
                 " (по составу блок-схем п. 17 Методических указаний, утв. приказом № 1021)")
              + ":", align="justify")
    table_rows = []
    if deps:
        for d in deps:
            codes = {str(c).replace(" ", "") for c in (d.get("wastes") or [])}
            names = [r["name"] for r in rows if r["fkko"] in codes] or [NA]
            table_rows.append([d.get("name", ""), d.get("materials", "") or NA,
                               d.get("process", "") or NA,
                               d.get("product", "") or NA, "; ".join(names),
                               d.get("handling", "") or NA])
    else:
        # стройплощадка (стадия «строительство»): подразделение — строительная
        # площадка, продукция — СМР по объекту (СР-ЗАЯВ И10); у завода без
        # описания подразделений — прочерк, процесс — из ООС / справочника ФККО
        dep = "Строительная площадка" if build else NA
        prod = "строительно-монтажные работы по объекту" if build else NA
        for r in rows:
            table_rows.append([dep, NA, origin_text(r, draft), prod, _label(r),
                               handling_text(r)])
    docx_table(doc, ["Подразделение / участок", "Используемое сырьё, материалы",
                     "Производственная операция (процесс)",
                     "Производимая продукция (услуги, работы)",
                     "Образующиеся отходы", "Операции по обращению с отходами"],
               table_rows, widths_cm=[3, 3, 4, 3, 5, 5], font_size=9)


def _m3_cell(r: dict) -> str:
    if r.get("norm_m3") is None:
        return NA
    return fmt_num(r["norm_m3"]) + (" (по плотности ООС)" if r.get("norm_m3_calc") else "")


def _list_notes(rows: list[dict], unit: str) -> list[str]:
    """Примечания под перечнем — нейтрально, как в разделе IV программы ПЭК
    (К6): код акта ≠ код проекта, факт выше норматива (СР-ЗАЯВ И2)."""
    from ecodoc.core import fkko
    out = []
    for r in rows:
        code = fkko.fmt(r["fkko"]) if r["fkko"] else _label(r)
        if r.get("act_fkko"):
            out.append(f"{code}: масса по акту учтена по проектному отходу; по акту код "
                       f"{fkko.fmt(r['act_fkko'])}")
        fact = r["fact_year"] or r["generated"]
        if r["norm_t"] and fact and fact > r["norm_t"] + 1e-9:
            what = ("фактически образовалось (передано) по актам" if r["fact_year"]
                    else "фактически образовалось по данным учёта движения отходов")
            out.append(f"{code}: {what} {fmt_num(fact)} т при нормативе образования "
                       f"{fmt_num(r['norm_t'])} {unit} — превышение норматива подлежит "
                       f"уточнению по проектной документации и "
                       f"{'актам' if r['fact_year'] else 'данным учёта'}")
    return out


def _sec_list(doc, ctx: ReportContext, rows: list[dict],
              title: str = "3. Перечень отходов, образующихся на объекте",
              draft: bool = False) -> None:
    from ecodoc.core import docx_base
    year = _year(ctx)
    unit = mass_unit(ctx)
    docx_base.heading(doc, title, 1)
    docx_para(doc, (
        "Наименования и коды — по ФККО; класс опасности — по паспорту отхода "
        "(I–IV) или по подтверждению V класса; агрегатное состояние и "
        "физическая форма — по 9–10 знакам кода ФККО; норматив образования (т и м³), "
        "цель накопления и получатель — по проектной документации (ООС/ПНООЛР), "
        "фактическое образование и получатели — по справкам-актам за отчётный год."),
        align="justify")
    table_rows = []
    for i, r in enumerate(rows, start=1):
        table_rows.append([
            str(i), r["name"] or NA, _fmt_code(r["fkko"]), _roman(r["hazard"]),
            r["agg"] or NA, origin_text(r, draft),
            fmt_num(r["norm_t"]) if r["norm_t"] is not None else NA,
            _m3_cell(r),
            fmt_num(r["fact_year"]) if r["fact_year"] else
            (fmt_num(r["generated"]) if r["generated"] else NA),
            handling_text(r), "; ".join(licenses_of(r)) or NA])
    docx_table(doc, ["№", "Наименование отхода по ФККО", "Код ФККО", "Класс",
                     "Агрегатное состояние и физическая форма",
                     "Источник образования (процесс)",
                     f"Норматив образования, {unit}", "Норматив, м³",
                     f"Фактически образовано{(' за ' + str(year) + ' г.') if year else ''}, т",
                     "Способ обращения, получатель", "Лицензия получателя"],
               table_rows, widths_cm=[0.8, 4.2, 2.3, 1.1, 2.5, 3.4, 1.8, 1.7, 1.8, 3.8, 2.3],
               font_size=8)
    for nt in _list_notes(rows, unit):
        docx_para(doc, f"Примечание. {nt}.", italic=True, size=10, align="justify")
    # факт по годам — если акты разнесены по годам, эколог видит динамику;
    # акты без года учтены в факте отчётного года (collect, ЗБ-3) — их масса
    # отдельной графой «без даты», иначе разбивка по годам расходилась бы с
    # графой «Фактически образовано» перечня (350 т против 353,5 т)
    years = sorted({y for r in rows for y in r["fact_years"]})
    if years:
        undated = any(r.get("fact_undated") for r in rows if r["fact_years"])
        docx_para(doc, "Фактическое образование отходов по годам (по "
                       "справкам-актам), т:", bold=True)
        yrows = []
        for r in rows:
            if not r["fact_years"]:
                continue
            yrows.append([_label(r), _fmt_code(r["fkko"])]
                         + [fmt_num(r["fact_years"].get(y)) if r["fact_years"].get(y) else "—"
                            for y in years]
                         + ([fmt_num(r["fact_undated"]) if r.get("fact_undated") else "—"]
                            if undated else []))
        docx_table(doc, ["Отход", "Код ФККО"] + [str(y) for y in years]
                   + ([f"без даты (учтено в {year} г.)" if year else "без даты"]
                      if undated else []), yrows, font_size=9)


def _sec_summary(doc, ctx: ReportContext, rows: list[dict],
                 title: str = "4. Сводные данные по классам опасности") -> None:
    """Итоги по классам — всегда пара т / м³, как в ООС табл. 7.5 и у эколога
    (IV: 4,981 т / 11,695 м³; V: 179,567 / 112,675; всего 184,548 / 124,37 —
    СР-ЗАЯВ И5, план 1.13); м³ отходов без объёма и плотности в сумму не
    входят — со звёздочкой и примечанием."""
    from ecodoc.core import docx_base
    year = _year(ctx)
    unit = mass_unit(ctx)
    docx_base.heading(doc, title, 1)
    table, missing, calc, starred = [], [], False, False
    for t in class_totals(rows):
        m3 = fmt_num(t["norm_m3"]) if t["norm_m3"] is not None else NA
        if t["m3_missing"] and t["norm_m3"] is not None:
            m3 += "*"
            starred = True
        if t["label"] != "ИТОГО":
            missing += t["m3_missing"]
        calc = calc or t["m3_calc"]
        table.append([t["label"], str(t["n"]),
                      fmt_num(t["norm_t"]) if t["norm_t"] is not None else NA, m3,
                      fmt_num(t["fact"]), fmt_num(t["generated"])])
    docx_table(doc, ["Класс опасности", "Видов отходов",
                     f"Норматив образования, {unit}", "Норматив образования, м³",
                     f"Факт{(' за ' + str(year) + ' г.') if year else ''}, т",
                     "Образовано за период (движение), т"],
               table, widths_cm=[3.4, 2.0, 3.0, 3.0, 2.8, 2.8], font_size=10)
    if missing and starred:
        # сноска — только к итогу со звёздочкой (сумма м³ неполная); проект
        # совсем без объёмов — прочерки без сноски (один gap)
        docx_para(doc, M3_FOOTNOTE + "; ".join(_label(r) for r in missing)
                  + ".", italic=True, size=10, align="justify")
    if calc:
        docx_para(doc, "Объём части отходов в проектной документации не указан и "
                       "пересчитан по плотности ООС (см. раздел перечня).",
                  italic=True, size=10, align="justify")


def _src_words(srcs: list[str]) -> str:
    """«разделом ООС проектной документации» / «ПНООЛР» / «проектной документацией»."""
    joined = " ".join(srcs).upper()
    if "ООС" in joined:
        return "Разделом ООС проектной документации"
    if "ПНООЛР" in joined:
        return "Проектом нормативов образования отходов (ПНООЛР)"
    return "Проектной документацией"


def _project_src_dative(srcs: list[str]) -> str:
    """«…по проектной документации (таблица отходов раздела ООС и примечания к
    ней)» — по документу, из которого сняты цели накопления и получатели
    (oos_wastes.src); имя графы не называется: у разных проектов оно разное."""
    joined = " ".join(str(s or "") for s in srcs).upper()
    if "ООС" in joined:
        return "проектной документации (таблица отходов раздела ООС и примечания к ней)"
    if "ПНООЛР" in joined:
        return ("проекту нормативов образования отходов и лимитов на их размещение "
                "(таблица отходов)")
    return "проектной документации (таблица отходов и примечания к ней)"


def _sec_storage(doc, ctx: ReportContext, rows: list[dict],
                 title: str = "5. Места накопления отходов", draft: bool = False) -> None:
    """Раздел 5 (СР-ЗАЯВ И9; ООС стр. 63): МВНО из extra.accumulation_sites —
    номер, назначение и устройство (цитата ООС), отходы, ёмкость, покрытие;
    только то, что есть в описании. Без МВНО раздел печатается лишь в
    черновике."""
    from ecodoc.core import docx_base, fkko
    docx_base.heading(doc, title, 1)
    sites = accumulation_sites(ctx)
    if not sites:
        docx_para(doc, _mark("места накопления отходов (МВНО): номер, назначение, "
                             "ёмкость, покрытие — из раздела ООС/ПНООЛР или вручную", True))
        return
    srcs = [str(s.get("src") or "") for s in sites if s.get("src")]
    pages = sorted({str(s.get("page")) for s in sites if s.get("page")})
    lead = (_src_words(srcs) + (f" (стр. {', '.join(pages)})" if pages else "")
            if srcs else "На объекте")
    docx_para(doc, f"{lead} предусмотрены места временного накопления отходов (МВНО) — "
                   f"{len(sites)}:", align="justify")
    table = []
    for n, s in enumerate(sites, start=1):
        bound = [w for w in s.get("wastes") or [] if isinstance(w, dict) and w.get("name")]
        what = "; ".join(f"{w['name']}" + (f" ({fkko.fmt(w['fkko'])})" if w.get("fkko") else "")
                         for w in bound) or quote_text(s.get("wastes_text")) or NA
        cap = s.get("capacity_m3") or s.get("volume_m3")
        desc = site_description(s)
        table.append([str(s.get("number") or n), desc or quote_text(s.get("kind")) or NA, what,
                      fmt_num(cap) if _num(cap) else NA, site_surface(s) or NA])
    docx_table(doc, ["№ МВНО", "Назначение и устройство (по проектной документации)",
                     "Отходы", "Ёмкость, м³", "Покрытие площадки"],
               table, widths_cm=[1.4, 7.0, 4.4, 1.6, 2.6], font_size=9)


def _has_transfer(ctx: ReportContext, rows: list[dict]) -> bool:
    """Раздел «Передача отходов» в чистовике — только при получателе (сноска
    ООС, акт), договоре организации или справке-акте; одной цели накопления
    из ООС («размещение» — у завода может быть свой объект) мало (замечание
    ревью W1 № 2: раздел из строк «размещение | — | — | —»)."""
    return bool(any(receivers_of(r) for r in rows) or our_contracts(ctx) or ctx.waste_acts)


def _transfer_row(r: dict, contracts: list[dict]) -> bool:
    """Строка таблицы раздела «Передача отходов»: есть получатель, операция
    по акту, наш договор с получателем или цель ООС сама называет передачу."""
    return bool(receivers_of(r) or r.get("operations") or contracts_of(r, contracts)
                or _is_transfer_aim(r.get("oos_handling")))


def _sec_transfer(doc, ctx: ReportContext, rows: list[dict],
                  title: str = "6. Передача отходов (получатели, лицензии, договоры)",
                  draft: bool = False) -> None:
    """Раздел 6 (СР-ЗАЯВ И6, И9): по каждому отходу — цель накопления по
    проекту, получатель и лицензия (сноски ООС, акты), наш договор с
    получателем; ниже — договоры организации и фактическая передача по
    справкам-актам. Договор, где наша организация не сторона (перевозчик ↔
    приёмщик), не печатается — только gap."""
    from ecodoc.core import docx_base, fkko
    from ecodoc.core.waste_agg import period_label
    docx_base.heading(doc, title, 1)
    if not _has_transfer(ctx, rows):
        docx_para(doc, _mark("получатели отходов, лицензии и договоры — сноски таблицы "
                             "отходов ООС, договоры, справки-акты", True))
        return
    contracts = our_contracts(ctx)
    # в таблицу — отходы со сведениями о передаче (получатель, акт, договор);
    # у остальных только цель накопления по проекту — они перечислены ниже,
    # «передача» им не приписывается (замечание ревью W1 № 2)
    moved = [r for r in rows if _transfer_row(r, contracts)]
    rest = [r for r in rows if not _transfer_row(r, contracts)]
    srcs = []
    proj = [r.get("norm_src") or "" for r in moved if r.get("oos_handling") or r.get("oos_receiver")]
    if proj:
        srcs.append(_project_src_dative(proj))
    if contracts:
        srcs.append("договорам организации")
    if ctx.waste_acts:
        srcs.append("справкам-актам")
    docx_para(doc, "Сведения о передаче отходов — по " + ", ".join(srcs) + ":"
              if srcs else "Сведения о передаче отходов:", align="justify")
    table = []
    for i, r in enumerate(moved, start=1):
        op = op_text(r.get("oos_handling"))
        acts = [op_text(o) for o in r.get("operations") or [] if str(o or "").strip()]
        if op:
            other = [o for o in acts if o.lower() != op.lower()]
            op_cell = op + (f"; по акту — {', '.join(other)}" if other else "")
        else:
            op_cell = (", ".join(acts) + " (по акту)") if acts else NA
        table.append([str(i), _label(r), _fmt_code(r["fkko"]), op_cell,
                      "; ".join(receivers_of(r)) or NA, "; ".join(licenses_of(r)) or NA,
                      "; ".join(contracts_of(r, contracts)) or NA])
    if table:
        docx_table(doc, ["№", "Отход", "Код ФККО", "Операция по обращению",
                         "Получатель", "Лицензия получателя", "Договор"],
                   table, widths_cm=[0.7, 4.3, 2.2, 2.2, 3.2, 2.6, 1.8], font_size=8)
    if rest:
        docx_para(doc, "Получатель по проектной документации и справкам-актам не указан для: "
                  + "; ".join(_label(r) + (f" (цель накопления по проектной документации — "
                                           f"{op_text(r.get('oos_handling'))})"
                                           if r.get("oos_handling") else "")
                              for r in rest) + ".", italic=True, size=10, align="justify")
    if contracts:
        docx_para(doc, "Договоры организации на обращение с отходами:", bold=True)
        docx_table(doc, ["Контрагент", "Роль", "Договор", "Срок действия", "Лицензия"],
                   [[str(c.get("counterparty") or c.get("receiver") or NA),
                     str(c.get("role") or NA), contract_label(c) or NA,
                     str(c.get("term") or NA), fmt_license(c.get("license")) or NA]
                    for c in contracts],
                   widths_cm=[4.0, 3.0, 4.2, 3.0, 2.8], font_size=9)
    if ctx.waste_acts:
        docx_para(doc, "Фактическая передача отходов по справкам-актам:", bold=True)
        docx_table(doc, ["Период", "Отход (код по акту)", "Масса, т", "Операция по акту",
                         "Перевозчик", "Получатель", "Лицензия получателя"],
                   [[period_label(a),
                     (a.name or NA) + (f" ({fkko.fmt(a.fkko_code)})" if a.fkko_code else ""),
                     fmt_num(a.mass), a.operation or NA, a.carrier or NA, a.receiver or NA,
                     fmt_license(a.license) or NA] for a in ctx.waste_acts],
                   widths_cm=[2.0, 4.6, 1.4, 2.2, 2.2, 2.4, 2.2], font_size=8)


def _sec_documents(doc, ctx: ReportContext, rows: list[dict], title: str | None = None,
                   draft: bool = False) -> None:
    from ecodoc.core import docx_base
    docx_base.heading(doc, title or "5. Подтверждающие документы по видам отходов", 1)
    docx_para(doc, (
        "Паспорт обязателен для отходов I–IV классов (ст. 14 ФЗ-89); для V "
        "класса — подтверждение отнесения (протокол биотестирования / "
        "расчёт по критериям приказа № 158). Состав — из паспорта или "
        "протокола КХА."), align="justify")
    table_rows = []
    for i, r in enumerate(rows, start=1):
        need_pass = r["hazard"] in (1, 2, 3, 4)
        if need_pass:
            # проверка объектов, объект А: «НЕТ — требуется» у 9 отходов, на которые
            # программа сама выпустила паспорта (ПНООЛР того же прогона
            # писал обратное) — формулировка теперь общая с ПНООЛР
            if r["passport"]:
                pas = "есть"
            elif r.get("passport_generated"):
                pas = (f"сформирован программой ({r['passport_generated']}), "
                       "нужен утверждённый")
            else:
                pas = "НЕТ — требуется"
        else:
            pas = "не требуется (V класс)" if r["hazard"] == 5 else "класс не определён"
        # протоколы своего заказчика (чужая серия собрана в protocols_foreign и
        # не печатается — В-006 п. 22); код протокола ≠ код проекта — рядом
        # с номером (И4: показать, не решать)
        from ecodoc.core import fkko as _fk
        conflicts = r.get("protocol_code_conflicts") or {}
        prot = ", ".join(p + (f" (код в протоколе {_fk.fmt(conflicts[p])})" if p in conflicts
                              else "") for p in r.get("protocols") or []) or "нет"
        if r["hazard"] == 5 and not r.get("has_biotest"):
            prot += "; биотестирование — требуется"
        lic = "; ".join(licenses_of(r)) or NA
        # состав: в чистовике без служебной пометки неполноты, а распознанный не
        # полностью (сумма не 100 %) не печатается вовсе — только в черновике с
        # пометкой (gap «состав распознан не полностью» остаётся)
        comp = composition_text(r, draft) or NA
        table_rows.append([str(i), _label(r), _roman(r["hazard"]), pas, prot, comp, lic])
    docx_table(doc, ["№", "Отход", "Класс", "Паспорт отхода", "Протоколы",
                     "Состав, %", "Лицензия получателя"],
               table_rows, widths_cm=[0.8, 4.5, 1.2, 2.5, 3, 5.5, 3.5], font_size=8)


def _sec_conclusions(doc, ctx: ReportContext, rows: list[dict],
                     title: str = "8. Выводы и рекомендации", draft: bool = False) -> None:
    """Выводы — только из данных: итоги (т/м³, факт), паспорта (утвердить
    сформированные программой / оформить), V класс, превышение норматива,
    расхождения кодов, категория (III — п. 5 ст. 18 ФЗ-89, IV — п. 6;
    applicability.FZ89_ST18). Без «не реже одного раза в 5 лет» — такой
    периодичности в НПА нет. Приказы учёта и паспортизации — действовавшие на
    дату отчёта (report_date)."""
    from ecodoc.core import docx_base, fkko
    from ecodoc.core.applicability import FZ89_ST18 as st18
    docx_base.heading(doc, title, 1)
    day = report_date(ctx)
    year = _year(ctx)
    unit = mass_unit(ctx)
    o = main_object(ctx)
    cat = (o.category if o else "") or ""
    total = class_totals(rows)[-1] if rows else None
    head = (f"По результатам инвентаризации на объекте образуется {len(rows)} "
            f"{plural(len(rows), _VID)} отходов")
    facts = []
    if total and total["norm_t"] is not None:
        facts.append(f"норматив образования по проектной документации — "
                     f"{fmt_num(total['norm_t'])} {unit}"
                     + (f" ({fmt_num(total['norm_m3'])} м³)"
                        if total["norm_m3"] is not None and not total["m3_missing"] else ""))
    if total and total["fact"]:
        facts.append(f"фактическое образование{(' за ' + str(year) + ' г.') if year else ''} — "
                     f"{fmt_num(total['fact'])} т (по справкам-актам)")
    if total and total["generated"] and total["generated"] != total["fact"]:
        facts.append(f"по учёту движения отходов — {fmt_num(total['generated'])} т")
    items = [head + ("; " + "; ".join(facts) if facts else "") + ".",
             "Перечень отходов подлежит внесению в журнал учёта отходов (порядок учёта: "
             f"{_accounting_npa(day)}) и использованию при заполнении формы 2-ТП (отходы), "
             "декларации о плате за НВОС и регионального кадастра отходов."]
    gen = [_label(r) for r in rows if r["hazard"] in (1, 2, 3, 4) and not r["passport"]
           and r.get("passport_generated")]
    no_pass = [_label(r) for r in rows if r["hazard"] in (1, 2, 3, 4) and not r["passport"]
               and not r.get("passport_generated")]
    if gen:
        items.append("Утвердить паспорта отходов, сформированные программой: "
                     + "; ".join(gen) + ".")
    if no_pass:
        items.append("Оформить паспорта отходов I–IV классов"
                     + (f" (приказ {_passport_no(day)})" if _passport_no(day) else "") + ": "
                     + "; ".join(no_pass) + ".")
    no_bio = [_label(r) for r in rows if r["hazard"] == 5 and not r.get("has_biotest")]
    if no_bio:
        items.append("Подтвердить V класс опасности протоколами биотестирования: "
                     + "; ".join(no_bio) + ".")
    over = [r for r in rows if r["norm_t"] and (r["fact_year"] or r["generated"])
            and (r["fact_year"] or r["generated"]) > r["norm_t"] + 1e-9]
    if over:
        items.append("Уточнить превышение фактического образования над нормативом по "
                     "проектной документации: " + "; ".join(
                         f"{_label(r)} — {fmt_num(r['fact_year'] or r['generated'])} т при "
                         f"нормативе {fmt_num(r['norm_t'])} {unit}" for r in over) + ".")
    codes = [f"{_label(r)} — в акте {fkko.fmt(r['act_fkko'])}, в проекте {fkko.fmt(r['fkko'])}"
             for r in rows if r.get("act_fkko")]
    codes += [f"{_label(r)} — в протоколе {fkko.fmt(t)}, в проекте {fkko.fmt(r['fkko'])}"
              for r in rows for t in dict.fromkeys((r.get("protocol_code_conflicts") or {}).values())]
    if codes:
        items.append("Устранить расхождение кодов ФККО одного отхода в документах: "
                     + "; ".join(codes) + ".")
    no_norm = [_label(r) for r in rows if r["norm_t"] is None]
    if cat in ("I", "II"):
        # ПЛ-27: после отмены № 1021 — действующий приказ строкой forms_norms
        act = _mu_act() if mu_1021_lapsed(ctx) else ""
        act = re.sub(r"^приказ\b", "приказу", act) if act else "приказу № 1021"
        items.append("Разработать (актуализировать) нормативы образования отходов и "
                     f"лимиты на их размещение по {act} (объект "
                     f"{cat} категории)." + (
                         " Нормативы отсутствуют для: " + "; ".join(no_norm) + "."
                         if no_norm else ""))
    elif cat == "III":
        items.append("Объект III категории — нормативы образования отходов и лимиты не "
                     "разрабатываются; сведения об отходах представляются в составе "
                     f"отчёта о производственном экологическом контроле ({st18['iii']} "
                     "ст. 18 ФЗ-89).")
    elif cat == "IV":
        items.append("Объект IV категории — нормативы образования отходов и лимиты не "
                     f"разрабатываются (пп. {st18['develop'][3:]}, {st18['iv'][3:]} ст. 18 "
                     "ФЗ-89).")
    elif draft:
        items.append(_mark("категория объекта НВОС (выписка из реестра) — от неё зависят "
                           "нормативы и отчётность", True))
    items.append("Обеспечить накопление отходов не более 11 месяцев (ст. 1 ФЗ-89) "
                 "в оборудованных местах, передачу — только лицензированным "
                 "организациям с оформлением актов.")
    items.append("Актуализировать инвентаризацию при изменении технологии и появлении "
                 "новых видов отходов (рекомендуется — ежегодно при подготовке "
                 "отчётности).")
    for it in items:
        docx_para(doc, "• " + it, align="justify")


def _sec_signatures(doc, ctx: ReportContext, draft: bool, req: dict) -> None:
    """Подписи в конце документа: подписант грифа (core/approver.signer) —
    при заданном extra.approver его должность и ФИО, как введены (одно лицо
    в грифе и в подписи; руководитель юрлица с ним не смешивается); без
    него — руководитель юрлица, как раньше. Пустое ФИО — пометка в черновике
    (пробел — approver_gaps), в чистовике — строка для подписи от руки."""
    from ecodoc.core import approver as _approver
    org = ctx.organization
    ip = bool(getattr(org, "is_individual", False))
    title = head_title(ctx) or (IP_TITLE if ip else "Руководитель")
    s = _approver.signer(ctx, [title], signer_fio(ctx, req))
    fio = s["fio"]
    if s["approver"]:
        title = " ".join(s["lines"]) or (_mark("должность подписанта", True) if draft
                                         else "____________")
        what = "ФИО подписанта"
        # ФИО подписанта филиала — тем же правилом падежа, что в грифе
        # (approver.head_fio; ЗП-10)
        fio = _approver.head_fio(ctx, SIGN_WHERE)[0] if fio else ""
    else:
        what = "ФИО руководителя"
    blank = "________________"
    doc.add_paragraph()
    docx_para(doc, f"{title}\t\t_____________\t"
                   f"{fio or (_mark(what, True) if draft else blank)}")
    label, who = responsible(ctx)
    docx_para(doc, f"{label}\t_____________\t"
                   f"{who or (_mark('ответственный за обращение с отходами', True) if draft else blank)}")


def _sec_gaps(doc, ctx: ReportContext, rows: list[dict], problems: list[str] | None = None) -> None:
    problems = problems if problems is not None else gaps(ctx, rows)
    docx_heading(doc, "Приложение. Что дозаполнить (пометки программы)", 1)
    if not problems:
        docx_para(doc, "Замечаний нет — перечень заполнен.")
        return
    docx_para(doc, "Сведения, которых нет в базе программы, в тексте отмечены "
                   "«—» или нейтральной формулировкой; ниже — полный список, "
                   "что дозаполнить и откуда взять:", italic=True)
    for g in problems:
        docx_para(doc, "• " + g, size=10)


# ──────────────────────────────────────────────────────────────────────────
# генераторы: черновик/чистовик, ЧЕРНОВИК_ в имени, разделы по данным
# ──────────────────────────────────────────────────────────────────────────
def draft_state(ctx: ReportContext, draft: bool | None = None,
                req: dict | None = None, rows: list[dict] | None = None) -> tuple[bool, str]:
    """(черновик?, причина). Чистовик не выпускается при «чужих» или
    расходящихся с выпиской НВОС / карточкой реквизитах (org_guard.
    is_ready_for_clean False, К1) и при протоколе, номер которого прочитан
    нечётко (ocr_no_unsure) или выводы листов которого расходятся
    (result_doubt), в перечне документа (unsure_reasons — PROT-1: номер с
    сомнением печатается только в ЧЕРНОВИК_ с пометкой) — даже при
    draft=False; иначе флаг draft / extra.waste_inventory.draft (по
    умолчанию чистовик). rows — перечень документа (по умолчанию
    document_rows). Причин несколько — через «; », страж реквизитов первым."""
    from ecodoc.core import docx_base
    req = req if req is not None else requisites(ctx)
    rows = rows if rows is not None else document_rows(ctx)
    reasons: list[str] = []
    if req["blocked"]:
        reasons.append("реквизиты организации не подтверждены — " + "; ".join(req["blocked"]))
    reasons += unsure_reasons(rows)
    # записи-дубли одного кода с движением — то же правило, что у форм
    # отчётности (ЧЕРНОВИК_ «объедините записи»; ЗП-10): дубль в перечне не
    # удваивает массу (collect), но чистовик по такому перечню не выходит
    reasons += same_code_gaps(ctx)
    # Один код и один источник адреса — в строках видны и подстановка
    # юридического адреса, и непроверенный формат из карточки. Неоднозначный
    # выбор площадки или источника адреса требует отдельного подтверждения.
    _, address, site_notes = SP.document_site(ctx)
    if site_notes:
        profile = SP.site_profile(ctx)
        if (len(SP.distinct_codes(ctx)) != 1 or not address or profile["borrowed"]
                or profile["manual"] or SP.GAP_ADDRESS_REJECTED in site_notes
                or (ctx.extra or {}).get("site_address_order") in SP.ADDRESS_ORDERS):
            reasons += site_notes
    if reasons:
        return True, "; ".join(reasons)
    if docx_base.draft_flag(ctx, "waste_inventory", draft):
        return True, "выпущен черновиком по запросу"
    return False, ""


def _final_path(path: Path, draft: bool) -> Path:
    """Имя файла по статусу (как docx_base.devdoc): черновик — ЧЕРНОВИК_<имя>;
    двойник с другим статусом от прошлого запуска убирается, чтобы рядом не
    лежал устаревший чистовик/черновик."""
    path = Path(path)
    base = path.name[len(DRAFT_PREFIX):] if path.name.startswith(DRAFT_PREFIX) else path.name
    final = path.with_name((DRAFT_PREFIX + base) if draft else base)
    twin = path.with_name(base if draft else DRAFT_PREFIX + base)
    if twin.is_file():
        try:
            twin.unlink()
        except OSError:                          # открыт в Word/Excel — оставить
            pass
    final.parent.mkdir(parents=True, exist_ok=True)
    return final


def sections(ctx: ReportContext, rows: list[dict], draft: bool = False) -> list[tuple[str, str]]:
    """Разделы документа по порядку (ключ, заголовок с номером). «Места
    накопления» и «Передача отходов» — между сводкой и подтверждающими
    документами (СР-ЗАЯВ И9); раздел без данных в чистовике не печатается
    (нет пустых разделов у завода без МВНО/актов), номера идут подряд."""
    items = [("general", "Общие сведения об организации и объекте"),
             ("sources", "Источники образования отходов (характеристика хозяйственной "
                         "деятельности)"),
             ("list", "Перечень отходов, образующихся на объекте"),
             ("summary", "Сводные данные по классам опасности")]
    if accumulation_sites(ctx) or draft:
        items.append(("storage", "Места накопления отходов"))
    if _has_transfer(ctx, rows) or draft:
        items.append(("transfer", "Передача отходов (получатели, лицензии, договоры)"))
    items += [("documents", "Подтверждающие документы по видам отходов"),
              ("conclusions", "Выводы и рекомендации")]
    return [("intro", "Введение")] + [(k, f"{i}. {t}") for i, (k, t) in enumerate(items, start=1)]


def _build_docx(ctx: ReportContext, out_path, draft: bool, rows: list[dict], req: dict,
                problems: list[str], reason: str = "") -> Path:
    from ecodoc.core import docx_base
    path = _final_path(Path(out_path), draft)
    doc = docx_new()
    _sec_title(doc, ctx, draft, req)
    plan = sections(ctx, rows, draft)
    docx_base.heading(doc, "Содержание", 1)
    for _key, title in plan:
        docx_para(doc, title)
    if draft:
        docx_para(doc, "Приложение. Что дозаполнить")
    doc.add_page_break()
    for key, title in plan:
        if key == "intro":
            _sec_intro(doc, ctx, rows, req)
        elif key == "general":
            _sec_general(doc, ctx, title, req)
        elif key == "sources":
            _sec_sources(doc, ctx, rows, title, draft, req)
        elif key == "list":
            docx_base.add_section(doc, landscape=True)       # 11 граф — альбомный лист
            _sec_list(doc, ctx, rows, title, draft)
            docx_base.add_section(doc, landscape=False)
        elif key == "summary":
            _sec_summary(doc, ctx, rows, title)
        elif key == "storage":
            _sec_storage(doc, ctx, rows, title, draft)
        elif key == "transfer":
            _sec_transfer(doc, ctx, rows, title, draft)
        elif key == "documents":
            _sec_documents(doc, ctx, rows, title, draft)
        elif key == "conclusions":
            _sec_conclusions(doc, ctx, rows, title, draft)
    _sec_signatures(doc, ctx, draft, req)
    if draft:
        _sec_gaps(doc, ctx, rows, problems)
    else:
        docx_base.strip_marks(doc, False)             # страховка: пометки — только в черновике
    doc.save(path)
    if draft:
        docx_base.stamp_draft(path, reason)
    return path


def generate_docx(ctx: ReportContext, out_path: str | Path,
                  draft: bool | None = None) -> Path:
    """Отчёт об инвентаризации отходов (.docx). draft=None →
    extra['waste_inventory']['draft'] (по умолчанию чистовик): пометки
    «[требуется: …]» и «Приложение. Что дозаполнить» — только в черновике;
    черновик — файл ЧЕРНОВИК_<имя> с первой строкой «ЧЕРНОВИК — не для
    утверждения: …». Реквизиты организации «чужие»/расходятся с выпиской —
    всегда черновик (org_guard, К1). Возвращает фактический путь."""
    req = requisites(ctx)
    rows = document_rows(ctx)
    flag, reason = draft_state(ctx, draft, req, rows)
    problems = doc_gaps(ctx, rows, req=req) if flag else []
    return _build_docx(ctx, out_path, flag, rows, req, problems, reason)


def _xlsx_num(v):
    if v in (None, ""):
        return None
    d = _dec(v)
    if d is None:
        return None
    return int(d) if d == d.to_integral_value() else float(d)


#: служебный лист перечня с пробелами — только в черновике; то же имя, что у
#: инвентаризации выбросов (air_inventory.GAPS_SHEET)
GAPS_SHEET = "Чего не хватает"


def _build_xlsx(ctx: ReportContext, out_path, draft: bool, rows: list[dict], req: dict,
                problems: list[str], reason: str = "") -> Path:
    """Перечень (.xlsx): Титул, Перечень отходов (раскладка формы 2: ФККО с
    пробелами, класс римской, т / м³ числами, плотность формулой =т/м³,
    итоги по классам), Места накопления, Передача отходов; в черновике — ещё
    служебный лист «Чего не хватает» (GAPS_SHEET: problems)."""
    from ecodoc.core import docx_base, fkko
    path = _final_path(Path(out_path), draft)
    org = ctx.organization
    o = main_object(ctx)
    v = req["view"]
    unit = mass_unit(ctx)
    year = _year(ctx)
    ip = bool(getattr(org, "is_individual", False))
    wb = xlsx.new_workbook()

    ws = wb.create_sheet("Титул")
    r0 = 1
    if draft:
        xlsx.merge(ws, "A1:F1", docx_base.draft_mark_text(reason), bold=True, align="left")
        r0 = 2
    xlsx.merge(ws, f"A{r0}:F{r0}", TITLE.upper(), bold=True, align="center")
    xlsx.merge(ws, f"A{r0 + 1}:F{r0 + 1}",
               "по объекту НВОС" + (f" за {year} год" if year else ""), align="center")
    fio = _fio_raw(ctx, req)
    if fio and genitive_fio(fio):
        fio = signer_fio(ctx, req)
    info = [("Организация", v["name"] or v["short_name"]),
            ("Сокращённое наименование", org_short_name(ctx) if "short_name" not in req["hidden"] else ""),
            ("ИНН", v["inn"])] + ([] if ip else [("КПП", v["kpp"])]) + [
            ("ОГРНИП" if ip else "ОГРН", v["ogrn"]), ("Юридический адрес", v["address"]),
            ("Руководитель", " ".join(x for x in (head_title(ctx), fio) if x)),
            ("Объект НВОС (код)", o.code if o else ""), ("Категория объекта", o.category if o else ""),
            ("Наименование объекта", o.name if o else ""), ("Адрес объекта", object_address(ctx)),
            ("Единица норматива", unit)]
    for i, (label, value) in enumerate(info, start=r0 + 3):
        xlsx.cell(ws, f"A{i}", label, bold=True)
        xlsx.merge(ws, f"B{i}:F{i}", value or "—", align="left")
    xlsx.widths(ws, {"A": 28, "B": 24, "C": 18, "D": 18, "E": 18, "F": 18})

    ws2 = wb.create_sheet("Перечень отходов")
    head = ["№", "Код ФККО", "Наименование отхода", "Класс опасности",
            f"Норматив образования, {unit}", "Норматив, м³", "Плотность, т/м³",
            "Объём — откуда", f"Факт за {year} г., т (по актам)" if year else "Факт за год, т",
            "Образовано за период (движение), т", "Передано, т", "Агрегатное состояние",
            "Источник образования", "Способ обращения", "Получатель", "Лицензия получателя",
            "Договор", "МВНО", "Состав (из паспорта/КХА)", "Паспорт", "Протоколы"]
    xlsx.header_row(ws2, 1, head)
    xlsx.widths(ws2, {"A": 5, "B": 18, "C": 42, "D": 9, "E": 13, "F": 11, "G": 11, "H": 16,
                      "I": 13, "J": 13, "K": 11, "L": 22, "M": 30, "N": 26, "O": 26, "P": 22,
                      "Q": 22, "R": 9, "S": 34, "T": 12, "U": 30})
    contracts = our_contracts(ctx)
    sites = accumulation_sites(ctx)
    row = 1
    for i, r in enumerate(rows, start=1):
        row = i + 1
        t, m3 = _xlsx_num(r["norm_t"]), _xlsx_num(r.get("norm_m3"))
        dens = f"=E{row}/F{row}" if (t and m3) else _xlsx_num(r.get("norm_density"))
        how = "по плотности ООС" if r.get("norm_m3_calc") else ("по ООС" if m3 is not None else "")
        if dens is None and r.get("density_src") == "паспорт отхода":
            # графа пуста — насыпная плотность из строки состава паспорта
            # (в состав она не идёт), источник — в графе «откуда»
            dens = _xlsx_num(r.get("density"))
            how = how or "плотность — по паспорту отхода"
        pas = ("есть" if r["passport"] else
               ("сформирован программой" if r.get("passport_generated") else "нет")) \
            if r["hazard"] in (1, 2, 3, 4) else "не требуется"
        xlsx.data_row(ws2, row, [
            i, fkko.fmt(r["fkko"]) if r["fkko"] else "—", r["name"] or "—",
            _roman(r["hazard"]), t, m3, dens, how,
            _xlsx_num(r["fact_year"]) or None, _xlsx_num(r["generated"]) or None,
            _xlsx_num(r["transferred"]) or None, r["agg"] or "—", origin_text(r, draft),
            handling_text(r), "; ".join(receivers_of(r)) or "—",
            "; ".join(licenses_of(r)) or "—", "; ".join(contracts_of(r, contracts)) or "—",
            ", ".join(f"№ {s.get('number') or n}" for n, s in enumerate(sites, start=1)
                      if site_has(s, r)) or "—",
            # состав и источник — по тем же правилам, что в .docx: служебные
            # пометки («[состав распознан не полностью…]», «типовой процесс —
            # уточните») — только в черновике
            composition_text(r, draft) or "—", pas, ", ".join(r["protocols"]) or "нет"])
        if isinstance(dens, str):
            # плотность = т / м³ формулой, 2 знака (план 1.13, ТАБЛИЦЫ §1, §2.3)
            ws2.cell(row=row, column=7).number_format = "0.00"
    row += 2
    # итоги м³ — как в сводке .docx (замечание ревью W1 № 3): сумма без отходов,
    # у которых нет ни объёма, ни плотности, — «*» в подписи, «неполно — без: …»
    # в графе «Объём — откуда» и сноска под итогами; м³ у группы нет совсем —
    # ячейка пуста (число не выдумывается), в той же графе — почему
    missing: list[dict] = []
    starred = False
    for tot in class_totals(rows):
        label = tot["label"] if tot["label"] == "ИТОГО" else f"Итого {tot['label']}а опасности" \
            if tot["label"].endswith("класс") else f"Итого: {tot['label']}"
        part = bool(tot["m3_missing"]) and tot["norm_m3"] is not None
        note = None
        if part:
            note = "м³ неполно — без: " + "; ".join(_label(r) for r in tot["m3_missing"])
            starred = True
        elif tot["m3_missing"]:
            note = "м³ нет — в проектной документации нет ни объёма, ни плотности"
        if tot["label"] != "ИТОГО":
            missing += tot["m3_missing"]
        xlsx.data_row(ws2, row, [None, None, f"{label} ({tot['n']} {plural(tot['n'], _VID)})"
                                 + ("*" if part else ""), None,
                                 _xlsx_num(tot["norm_t"]), _xlsx_num(tot["norm_m3"]), None, note,
                                 _xlsx_num(tot["fact"]), _xlsx_num(tot["generated"])])
        row += 1
    if missing and starred:
        xlsx.data_row(ws2, row + 1, [None, None, M3_FOOTNOTE
                                     + "; ".join(_label(r) for r in missing) + "."])

    ws3 = wb.create_sheet("Места накопления")
    xlsx.header_row(ws3, 1, ["№ МВНО", "Назначение и устройство (по проектной документации)",
                             "Отходы", "Ёмкость, м³", "Покрытие площадки", "Источник"])
    xlsx.widths(ws3, {"A": 9, "B": 70, "C": 50, "D": 12, "E": 26, "F": 26})
    for n, s in enumerate(sites, start=2):
        bound = [w for w in s.get("wastes") or [] if isinstance(w, dict) and w.get("name")]
        what = "; ".join(f"{w['name']}" + (f" ({fkko.fmt(w['fkko'])})" if w.get("fkko") else "")
                         for w in bound) or quote_text(s.get("wastes_text")) or "—"
        src = str(s.get("src") or "") + (f", стр. {s['page']}" if s.get("page") else "")
        xlsx.data_row(ws3, n, [str(s.get("number") or n - 1),
                               site_description(s) or quote_text(s.get("kind")) or "—", what,
                               _xlsx_num(s.get("capacity_m3") or s.get("volume_m3")),
                               site_surface(s) or "—", src or "—"])

    ws4 = wb.create_sheet("Передача отходов")
    xlsx.header_row(ws4, 1, ["№", "Код ФККО", "Отход", "Операция по проекту (ООС)",
                             "Операция по актам", "Получатель", "Лицензия получателя",
                             "Договор", "Передано по актам, т"])
    xlsx.widths(ws4, {"A": 5, "B": 18, "C": 42, "D": 22, "E": 22, "F": 30, "G": 26,
                      "H": 26, "I": 14})
    n4 = 1
    for i, r in enumerate(rows, start=1):
        n4 = i + 1
        xlsx.data_row(ws4, n4, [i, fkko.fmt(r["fkko"]) if r["fkko"] else "—", r["name"] or "—",
                                op_text(r.get("oos_handling")) or "—",
                                ", ".join(r["operations"]) or "—",
                                "; ".join(receivers_of(r)) or "—", "; ".join(licenses_of(r)) or "—",
                                "; ".join(contracts_of(r, contracts)) or "—",
                                _xlsx_num(r["fact_year"]) or None])
    if contracts:
        n4 += 2
        xlsx.header_row(ws4, n4, ["", "Договор", "Контрагент", "Роль", "Срок действия",
                                  "Лицензия", "", "", ""])
        for c in contracts:
            n4 += 1
            xlsx.data_row(ws4, n4, [None, contract_label(c) or "—",
                                    str(c.get("counterparty") or c.get("receiver") or "—"),
                                    str(c.get("role") or "—"), str(c.get("term") or "—"),
                                    fmt_license(c.get("license")) or "—"])

    # служебный лист «Чего не хватает» — только в черновике (как у
    # инвентаризации выбросов, air_inventory.GAPS_SHEET; ЗП-10): в чистовик
    # служебные пометки не идут, в том числе «замечаний нет»; пробелы
    # чистовика — в ответе окну (generate_all: gaps)
    if draft:
        ws5 = wb.create_sheet(GAPS_SHEET)
        xlsx.header_row(ws5, 1, ["Замечание"])
        xlsx.widths(ws5, {"A": 110})
        for i, text in enumerate(problems or ["замечаний нет — перечень заполнен"], start=2):
            xlsx.data_row(ws5, i, [text])
    return xlsx.save(wb, path)


def generate_xlsx(ctx: ReportContext, out_path: str | Path,
                  draft: bool | None = None) -> Path:
    """Перечень отходов (.xlsx); при неподтверждённых реквизитах или флаге
    черновика (draft; None — extra.waste_inventory.draft) — ЧЕРНОВИК_<имя>.
    Возвращает фактический путь."""
    req = requisites(ctx)
    rows = document_rows(ctx)
    flag, reason = draft_state(ctx, draft, req, rows)
    return _build_xlsx(ctx, out_path, flag, rows, req, doc_gaps(ctx, rows, req=req), reason)


def generate(ctx: ReportContext, out_path: str | Path,
             draft: bool | None = None) -> Path:
    """Документ инвентаризации: .docx — отчёт, .xlsx — перечень (по расширению)."""
    out = Path(out_path)
    if out.suffix.lower() == ".xlsx":
        return generate_xlsx(ctx, out, draft=draft)
    return generate_docx(ctx, out, draft=draft)


def generate_all(ctx: ReportContext, out_dir: str | Path, stem: str = "",
                 site_dir=None, draft: bool | None = None) -> dict:
    """Отчёт .docx + перечень .xlsx одним статусом; ответ API {path, files,
    gaps, notes, draft, status, draft_reasons} (gaps — doc_gaps: по отходам и
    по документу; notes — неблокирующие справки notes(); files — фактические
    пути, при черновике с ЧЕРНОВИК_)."""
    out_dir = Path(out_dir)
    stem = stem or f"инвентаризация_отходов{('_' + str(ctx.period.year)) if ctx.period.year else ''}"
    req = requisites(ctx)
    rows = document_rows(ctx)
    flag, reason = draft_state(ctx, draft, req, rows)
    problems = doc_gaps(ctx, rows, site_dir=site_dir, req=req)
    docx_path = _build_docx(ctx, out_dir / f"{stem}.docx", flag, rows, req, problems, reason)
    xlsx_path = _build_xlsx(ctx, out_dir / f"{stem}.xlsx", flag, rows, req, problems, reason)
    return {"path": str(docx_path), "files": [str(docx_path), str(xlsx_path)],
            "gaps": problems, "notes": notes(ctx, rows, req), "draft": flag,
            "status": f"черновик: {reason}" if flag else "чистовик",
            "draft_reasons": [reason] if flag else []}
