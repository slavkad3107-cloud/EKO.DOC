"""Доменные модели ЭкоДок — общие для всех форм отчётности.

Это «единый источник правды»: парсеры заполняют эти объекты из приложенных
документов, генераторы превращают их в XML и печатные формы. Одни и те же
сущности (организация, объект НВОС, отход, выброс) переиспользуются всеми
четырьмя формами, поэтому модель живёт в core, а не внутри отчётов.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Optional


class Medium(str, Enum):
    AIR = "air"
    WATER = "water"
    WASTE = "waste"


class NormBand(str, Enum):
    """Норматив, в пределах которого учтена масса (определяет коэффициент платы)."""
    NORM = "norm"
    LIMIT = "limit"
    OVER = "over"






DEFAULT_DIRECTOR_POSITION = "Генеральный директор"
IP_TITLE = "Индивидуальный предприниматель"



_GENDIR_OPF = frozenset({"ООО", "АО", "ПАО", "ЗАО", "ОАО", "НАО"})
_OPF_FULL_RX = [
    (re.compile(r"^\s*общество\s+с\s+ограниченной\s+ответственностью\b", re.I), "ООО"),
    (re.compile(r"^\s*публичное\s+акционерное\s+общество\b", re.I), "ПАО"),
    (re.compile(r"^\s*непубличное\s+акционерное\s+общество\b", re.I), "НАО"),
    (re.compile(r"^\s*закрытое\s+акционерное\s+общество\b", re.I), "ЗАО"),
    (re.compile(r"^\s*открытое\s+акционерное\s+общество\b", re.I), "ОАО"),
    (re.compile(r"^\s*акционерное\s+общество\b", re.I), "АО"),
    (re.compile(r"^\s*индивидуальн\w*\s+предпринимател\w*\b", re.I), "ИП"),
    (re.compile(r"^\s*федеральное\s+государственное\s+унитарное\s+предприятие\b", re.I), "ФГУП"),
    (re.compile(r"^\s*государственное\s+унитарное\s+предприятие\b", re.I), "ГУП"),
    (re.compile(r"^\s*муниципальное\s+унитарное\s+предприятие\b", re.I), "МУП"),
]


_OPF_ABBR_RX = re.compile(
    r"^\s*(?P<opf>ООО|ПАО|НАО|ЗАО|ОАО|АО|ИП|ФГУП|ГУП|МУП|ГБУ|МБУ|СНТ|ТСЖ|АНО|ФГБУ|ГКУ)"
    r"(?=\s|[«\"“„]|$)", re.I)
_IP_PREFIX_RX = re.compile(r"^\s*(?:ИП|И\.\s?П\.|индивидуальн\w*\s+предпринимател\w*)\s*[«\"]?\s*",
                           re.I)


@dataclass
class Organization:
    """Природопользователь (юр. лицо или ИП)."""
    name: str = ""
    short_name: str = ""
    inn: str = ""
    kpp: str = ""
    ogrn: str = ""
    okpo: str = ""
    okved: str = ""
    address: str = ""
    oktmo: str = ""
    director_name: str = ""
    director_position: str = DEFAULT_DIRECTOR_POSITION
    phone: str = ""
    email: str = ""

    @property
    def legal_form(self) -> str:
        """ОПФ по наименованию (полному, затем краткому): «ООО», «АО», «ПАО»,
        «ИП», «ГУП»…; пусто — ОПФ в наименовании нет (голое имя, пустая
        карточка). Только по тексту наименования, ничего не угадывается."""
        for text in (self.name, self.short_name):
            s = str(text or "")
            if not s.strip():
                continue
            for rx, abbr in _OPF_FULL_RX:
                if rx.search(s):
                    return abbr
            m = _OPF_ABBR_RX.match(s)
            if m:
                return m.group("opf").upper()
        return ""

    @property
    def is_individual(self) -> bool:
        """ИП: ИНН из 12 знаков (у ЮЛ — 10) ИЛИ ОПФ «ИП» / «Индивидуальный
        предприниматель» в наименовании (ревизия 28.10.2026 волна 2, В4: у ИП
        с 10-значным ИНН в базе подпись выходила «Генеральный директор»)."""
        if len(re.sub(r"\D", "", str(self.inn or ""))) == 12:
            return True
        return self.legal_form == "ИП"

    @property
    def head_title(self) -> str:
        """Должность подписанта по данным, без выдумок: у ИП —
        «Индивидуальный предприниматель»; явно заданная должность
        (director_position не равно умолчанию датакласса) — как задана;
        иначе «Генеральный директор» только у хозяйственных обществ (ООО/АО/
        ПАО/ЗАО/ОАО/НАО по ОПФ наименования); у прочих ОПФ и без ОПФ — пусто,
        генераторы ставят пробел (gap), а не «Генеральный директор».

        Умолчание датакласса здесь — «не задано»: по одному значению не
        отличить «Генеральный директор» из ЕГРЮЛ у ГУП от подставленного
        формой. Когда должность записана по документу (ctx.provenance
        ['director_position']), её возвращает core/org_guard.head_title_for(ctx)
        — генераторы с ctx берут её."""
        if self.is_individual:
            return IP_TITLE
        pos = re.sub(r"\s+", " ", str(self.director_position or "")).strip()
        if pos and pos.lower() != DEFAULT_DIRECTOR_POSITION.lower():
            return pos
        if self.legal_form in _GENDIR_OPF:
            return DEFAULT_DIRECTOR_POSITION
        return ""

    @property
    def head_fio(self) -> str:
        """ФИО подписанта: director_name; у ИП без руководителя — из
        наименования без префикса «ИП» / «Индивидуальный предприниматель»
        (НДВ печатал дубль «Индивидуальный предприниматель / ИП Иванов И.И.»)."""
        fio = re.sub(r"\s+", " ", str(self.director_name or "")).strip()
        if fio or not self.is_individual:
            return fio
        for text in (self.name, self.short_name):
            s = _IP_PREFIX_RX.sub("", re.sub(r"\s+", " ", str(text or "")).strip())
            s = s.strip(" «»\"'")
            if s:
                return s
        return ""

    @property
    def official_title(self) -> str:
        """Должность подписанта (совместимость): head_title, а когда он пуст
        (ОПФ неизвестна, должность не задана) — director_position, как раньше.
        Новый код берёт head_title и сам решает, что печатать при пустом."""
        return self.head_title or self.director_position


@dataclass
class NVOSObject:
    """Объект, оказывающий негативное воздействие (ОНВ)."""
    code: str = ""
    name: str = ""
    category: str = ""
    address: str = ""
    oktmo: str = ""
    region_code: str = ""


    cadastral: str = ""
    permit_number: str = ""
    permit_date: str = ""
    permit_valid_until: str = ""
    developer: str = ""
    status: str = ""



    oks_name: str = ""
    erul: str = ""
    registry_date: str = ""
    criteria: str = ""
    issued_by: str = ""
    oktmo_source: str = ""


@dataclass
class Pollutant:
    """Загрязняющее вещество (выброс или сброс) за отчётный период.

    Массы разнесены по нормативным «корзинам» — от этого зависит коэффициент
    при расчёте платы. Единицы — тонны.
    """
    name: str = ""
    code: str = ""
    medium: Medium = Medium.AIR
    mass_norm: Decimal = Decimal("0")
    mass_limit: Decimal = Decimal("0")
    mass_over: Decimal = Decimal("0")

    k_ot: Optional[Decimal] = None
    is_flare: bool = False

    source: str = ""






    tech_normed: Optional[bool] = None





    ss_background: Optional[Decimal] = None
    ss_allowed_increase: Optional[Decimal] = None

    payment_object: str = ""
    payment_source: str = ""
    payment_point: str = ""
    payment_doc: str = ""
    payment_page: int = 0
    payment_site_id: str = ""
    payment_file: str = ""
    payment_page_hash: str = ""


@dataclass
class WasteFlow:
    """Движение отхода за период (для учёта по №1028 и расчёта платы за размещение).

    Все значения — тонны. Поля движения нужны форме «Учёт отходов»; поля
    размещения (placed_*) — Декларации НВОС.
    """
    fkko_code: str = ""
    name: str = ""
    hazard_class: int = 5

    accumulated_start: Decimal = Decimal("0")
    accumulated_start_nakopl: Decimal = Decimal("0")
    generated: Decimal = Decimal("0")
    received: Decimal = Decimal("0")
    processed: Decimal = Decimal("0")
    used: Decimal = Decimal("0")
    neutralized: Decimal = Decimal("0")
    transferred: Decimal = Decimal("0")
    transferred_processing: Decimal = Decimal("0")
    transferred_util: Decimal = Decimal("0")
    transferred_neutral: Decimal = Decimal("0")
    transferred_storage: Decimal = Decimal("0")
    transferred_burial: Decimal = Decimal("0")
    placed_norm: Decimal = Decimal("0")
    placed_over: Decimal = Decimal("0")



    placed_storage: Decimal = Decimal("0")
    placed_burial: Decimal = Decimal("0")
    accumulated_end: Decimal = Decimal("0")
    accumulated_end_nakopl: Decimal = Decimal("0")

    is_mining: bool = False


    industry: str = ""




    k_st: Optional[Decimal] = None




    waste_kind: str = ""


    origin: str = ""
    aggregate_state: str = ""
    composition: str = ""
    payment_object: str = ""
    payment_source: str = ""
    payment_oktmo: str = ""
    payment_doc: str = ""
    payment_page: int = 0
    payment_site_id: str = ""
    payment_file: str = ""
    payment_page_hash: str = ""


@dataclass
class WasteAct:
    """Справка-акт на отход — ПЕРВИЧНЫЙ ввод по отходам.

    Все отходные формы (журнал №1028, 2-ТП отходы, кадастр, раздел отходов
    декларации) СЧИТАЮТСЯ из списка актов агрегацией по ФККО (см.
    ecodoc/core/waste_agg.py). Один акт = одна передача/обращение с отходом.
    """
    name: str = ""
    fkko_code: str = ""
    hazard_class: int = 5
    mass: Decimal = Decimal("0")
    volume_m3: Decimal = Decimal("0")
    density: Decimal = Decimal("0")

    operation: str = ""
    carrier: str = ""
    carrier_license: str = ""
    receiver: str = ""
    receiver_inn: str = ""
    license: str = ""
    date: str = ""




    year: int = 0
    quarter: int = 0
    month: int = 0


    fkko_guess: bool = False


    volume_auto: bool = False


@dataclass
class ReportPeriod:
    year: int = 0

    quarter: Optional[int] = None


@dataclass
class ReportContext:
    """Полный набор входных данных для генерации любой формы.

    Парсеры наполняют этот объект из приложенных файлов; затем пользователь
    правит его вручную; затем форма рендерится.
    """
    organization: Organization = field(default_factory=Organization)
    objects: list[NVOSObject] = field(default_factory=list)
    period: ReportPeriod = field(default_factory=ReportPeriod)
    pollutants: list[Pollutant] = field(default_factory=list)

    waste_acts: list[WasteAct] = field(default_factory=list)
    wastes: list[WasteFlow] = field(default_factory=list)

    extra: dict = field(default_factory=dict)

    provenance: dict = field(default_factory=dict)


@dataclass
class Issue:
    """Результат валидации: предупреждение или ошибка перед выгрузкой."""
    level: str
    field: str
    message: str

    def __str__(self) -> str:
        mark = "✖" if self.level == "error" else "⚠"
        return f"{mark} [{self.field}] {self.message}"
