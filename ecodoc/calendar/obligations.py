"""Каталог экологических обязанностей предприятия.

Каждая обязанность знает: к кому применяется (предикат по профилю), когда
исполняется (сроки) и на каком основании. Данные декларативные — добавление
новой обязанности не требует правки движка.

ВНИМАНИЕ: сроки и применимость основаны на действующих НПА (ФЗ-7, приказы
Минприроды). Сверяйте перед сезоном — даты и пороги периодически меняются;
для кадастра отходов срок региональный.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ecodoc.core.applicability import FZ89_ST18






from ecodoc.core.ww_norms import DEADLINE as WW_DEADLINE
from ecodoc.core.ww_norms import MANDATORY_M3_DAY as WW_MANDATORY_M3_DAY


@dataclass
class OrgProfile:
    """Профиль природопользователя — вход для расчёта обязанностей."""
    categories: set[str] = field(default_factory=set)
    has_air: bool = False
    has_water: bool = False
    has_waste: bool = False
    has_hazardous_waste: bool = False
    is_msp: bool = False
    region_codes: set[str] = field(default_factory=set)



    discharges_to_water_body: bool = False
    needs_szz: bool = False
    is_rop: bool = False



    sewer_avg_m3_day: float = 0.0


    ww_declaration_excluded: bool = False

    has_registered_object: bool = False

    def cat_in(self, *allowed: str) -> bool:
        return bool(self.categories & set(allowed))


@dataclass
class Obligation:
    code: str
    title: str
    domain: str
    kind: str
    periodicity: str
    basis: str
    applies: Callable[[OrgProfile], bool]
    where: str = "ЛКПП РПН"
    coverage: str = ""
    due: list[tuple[int, int]] = field(default_factory=list)




    shift: str = "forward"

    years: tuple[int, ...] = ()

    penalty: str = ""


    due_year_offset: int = 1



    optional: bool = False






CADASTRE_REGIONS = {"78", "47", "40", "41", "46"}



def _I_III(p: OrgProfile) -> bool: return p.cat_in("I", "II", "III")
def _I_II(p: OrgProfile) -> bool: return p.cat_in("I", "II")
def _any_object(p: OrgProfile) -> bool: return bool(p.categories)


OBLIGATIONS: list[Obligation] = [

    Obligation(
        "2tp-air", "2-ТП (воздух)", "reporting", "periodic", "год",
        "Приказ Росстата № 661 от 08.11.2018 (ОКУД 0609012); ст. 67 ФЗ-7",
        lambda p: p.has_air and _I_III(p),
        coverage="за предыдущий год", due=[(1, 22)]),
    Obligation(
        "2tp-water", "2-ТП (водхоз)", "reporting", "periodic", "год",
        "Приказ Росстата № 445 от 02.10.2024 (ОКУД 0609060); сдают "
        "водопользователи — при заборе воды из водного объекта или сбросе в него",
        lambda p: p.discharges_to_water_body,
        where="территориальное Бассейновое водное управление (Модуль респондента / ГИС ЦП «Вода»)",
        coverage="за предыдущий год", due=[(1, 22)]),
    Obligation(
        "waste-report-iii",
        "Сведения об отходах объекта III категории (раздел 4 отчёта ПЭК)",
        "reporting", "periodic", "год",




        f"{FZ89_ST18['iii']} ст. 18 ФЗ-89: в составе отчёта ПЭК (Приказ № 173 ред. 12.05.2025), "
        "срок 25 марта; региональный надзор — тот же отчёт ПЭК в орган субъекта РФ",
        lambda p: p.cat_in("III"),
        coverage="за предыдущий год; сдаётся вместе с отчётом ПЭК (25 марта)",
        due=[(3, 25)]),
    Obligation(
        "2tp-waste", "2-ТП (отходы)", "reporting", "periodic", "год",
        "Приказ Росстата № 614 от 06.11.2025 (заменил № 627; ОКУД 0609013)",
        lambda p: p.has_waste,
        coverage="за предыдущий год", due=[(2, 1)]),
    Obligation(
        "declaration-nvos", "Декларация о плате за НВОС", "reporting",
        "periodic", "год",
        "ст. 16.4 ФЗ-7; форма за 2025 г. — Приказ Минприроды № 1043 от 10.12.2020 "
        "(ред. № 241 от 29.04.2025); за 2026 г. и далее — Приказ № 182 от "
        "01.04.2026 (с 01.09.2026; срок с выходного переносится на рабочий день)",
        _I_III,
        coverage="за предыдущий год", due=[(3, 10)]),
    Obligation(
        "pek-report", "Отчёт об организации и о результатах ПЭК", "reporting",
        "periodic", "год",
        "ст. 67 ФЗ-7; форма — Приказ Минприроды № 173 от 15.03.2024 (ред. № 262 "
        "от 12.05.2025); сроки/программа — Приказ № 109 от 18.02.2022",
        _I_III, coverage="за предыдущий год", due=[(3, 25)]),
    Obligation(
        "cadastre", "Региональный кадастр отходов", "reporting", "periodic",
        "год",
        "СПб: Распоряжение Комитета по природопользованию № 87-р от 26.04.2023 "
        "(ред. № 28-р от 14.02.2025); ЛО/иные регионы — свой НПА",
        lambda p: p.has_waste and bool(p.region_codes & CADASTRE_REGIONS),
        where="подсистема «Ведение регионального кадастра отходов» ГИС СПб (УКЭП) "
              "или kadastr@kpoos.gov.spb.ru",
        coverage="за предыдущий год; СПб — не позднее 31 марта по каждому "
                 "обособленному подразделению (ЛО/иные регионы — сверить срок)",
        due=[(3, 31)]),
    Obligation(
        "nvos-payment", "Внесение платы за НВОС (за прошлый год)", "reporting",
        "periodic", "год", "п. 3 ст. 16.4 ФЗ-7 — не позднее 1 марта года, "
        "следующего за отчётным (от этого срока МСП не освобождены)",
        _I_III, where="платёж в бюджет",
        coverage="доплата за предыдущий год с учётом авансов", due=[(3, 1)]),
    Obligation(
        "nvos-advance", "Авансовый платёж за НВОС", "reporting", "periodic",
        "квартал", "ст. 16.4 ФЗ-7",
        lambda p: _I_III(p) and not p.is_msp,
        where="платёж в бюджет",
        coverage="за 1/2/3 кв. текущего года (МСП авансы не платят)",
        due=[(4, 20), (7, 20), (10, 20)]),








    Obligation(
        "4-oos", "4-ОС — затраты на охрану окружающей среды", "reporting",
        "periodic", "год",
        "форма № 4-ОС (годовая, ОКУД 0609030), приказ Росстата от 13.07.2026 № 382 "
        "(за 2025 г. — № 346)",
        _any_object,
        where="территориальный орган Росстата",
        coverage="за предыдущий год — при текущих затратах на охрану окружающей среды и (или) "
                 "оплате услуг природоохранного назначения более 100 тыс. руб. в год, независимо "
                 "от категории объекта (п. 4 Указаний); перечень форм, обязательных для "
                 "конкретного респондента, — по ИНН/ОКПО на websbor.rosstat.gov.ru/online/info",
        due=[(1, 25)]),









    Obligation(
        "ww-declaration", "Декларация о составе и свойствах сточных вод (абонент ЦСВ)",
        "reporting", "periodic", "год",
        "пп. 124–127 Правил холодного водоснабжения и водоотведения, утв. ПП РФ от "
        "29.07.2013 № 644 (ред. от 28.11.2023); форма — приложение № 1(1) (введено ПП № 728 "
        f"от 22.05.2020); обязательна при {WW_MANDATORY_M3_DAY} м³/сут и более, иначе — по "
        "желанию абонента",
        lambda p: not p.ww_declaration_excluded and p.sewer_avg_m3_day >= WW_MANDATORY_M3_DAY,
        where="организация водопроводно-канализационного хозяйства (водоканал) по договору "
              "водоотведения",
        coverage="на следующий календарный год; срок действия не менее 1 года; подача позднее "
                 "1 ноября — основание отказа (п. 130)",
        due=[WW_DEADLINE], shift="back", due_year_offset=-1,
        penalty="Без декларации плата за негативное воздействие на работу централизованной "
                "системы водоотведения начисляется с коэффициентом 2 (п. 123(2) Правил № 644); "
                "по заявленным в декларации значениям водоканал считает плату (пп. 119, 123, 195)."),









    Obligation(
        "nvos-category-correction",
        "Заявление о корректировке категории объекта НВОС (новые критерии с 01.09.2026)",
        "reporting", "periodic", "разово",
        "пп. 44–45 Правил создания и ведения государственного реестра объектов, оказывающих "
        "негативное воздействие на окружающую среду, утв. ПП РФ от 07.05.2022 № 830; критерии "
        "категорий — ПП РФ от 29.05.2026 № 636 (с 01.09.2026, взамен ПП РФ от 31.12.2020 № 2398)",
        lambda p: p.has_registered_object,
        where="территориальный орган Росприроднадзора или орган субъекта РФ (по компетенции, "
              "как постановка на учёт)",
        coverage="по объекту на учёте, если по новым критериям его категория изменилась: "
                 "заявление о корректировке — в течение 3 месяцев со дня вступления изменений "
                 "в силу (01.09.2026); подача — право заявителя (п. 44)",
        due=[(12, 1)], years=(2026,), shift="none", optional=True,
        penalty="Не подано — орган направит уведомление о необходимости корректировки "
                "категории и по истечении 3 месяцев с его даты скорректирует сведения в реестре "
                "сам (п. 45 Правил № 830)."),







    Obligation(
        "waste-accounting", "Учёт в области обращения с отходами (данные учёта)",
        "reporting", "periodic", "месяц",
        "Приказ Минприроды № 1028 от 08.12.2020 (ред. № 825 от 13.12.2023), п. 11; "
        "с 01.09.2026 — Приказ № 227 от 16.04.2026, п. 13",
        lambda p: p.has_waste, where="ведётся и хранится на предприятии",
        coverage="обобщение за предыдущий месяц (по итогам квартала — также за "
                 "квартал, в январе — за год; с 01.09.2026 в июле — за полугодие) "
                 "не позднее последнего дня следующего месяца",
        due=[(1, 31), (2, 28), (3, 31), (4, 30), (5, 31), (6, 30),
             (7, 31), (8, 31), (9, 30), (10, 31), (11, 30), (12, 31)]),




    Obligation(
        "rop-declaration", "Декларация о количестве выпущенных товаров и упаковки",
        "reporting", "periodic", "год",
        "ст. 24.2 ФЗ-89; ПП РФ о порядке декларирования (РОП)",
        lambda p: p.is_rop, where="ЛКПП РПН (раздел РОП)",
        coverage="за предыдущий год", due=[(4, 15)]),
    Obligation(
        "rop-report", "Отчётность о выполнении нормативов утилизации",
        "reporting", "periodic", "год", "ст. 24.2 ФЗ-89",
        lambda p: p.is_rop, where="ЛКПП РПН (раздел РОП)",
        coverage="за предыдущий год", due=[(4, 15)]),
    Obligation(
        "rop-fee", "Экологический сбор", "reporting", "periodic", "год",
        "ст. 24.5 ФЗ-89 — при невыполнении нормативов утилизации",
        lambda p: p.is_rop, where="платёж в бюджет",
        coverage="за предыдущий год", due=[(4, 15)]),


    Obligation(
        "nvos-registration", "Постановка объекта на учёт НВОС (актуализация)",
        "development", "possession", "по наличию", "ст. 69.2 ФЗ-7",
        _any_object),
    Obligation(
        "waste-passport", "Паспорта отходов I–IV класса", "development",
        "possession", "по наличию",





        "ст. 14 ФЗ-89; приказ Минприроды России от 15.05.2026 № 286 "
        "(с 01.09.2026; до неё — № 1026): переоформление не позднее 30 "
        "календарных дней при реорганизации, смене наименования/адреса ЮЛ "
        "или адреса места образования отходов (п. 9–10 Порядка); изменения "
        "в паспорт не вносятся — только переоформление (п. 11)",
        lambda p: p.has_hazardous_waste, where="разработка + хранение"),
    Obligation(
        "pek-program", "Программа ПЭК", "development", "possession",
        "по наличию", "ст. 67 ФЗ-7; Приказ Минприроды №109",
        _I_III, where="разработка + хранение"),
    Obligation(
        "ndv-project", "Проект нормативов допустимых выбросов (НДВ)",
        "development", "possession", "по наличию", "ст. 22 ФЗ-7",
        lambda p: _I_II(p) and p.has_air, where="разработка (расчёт рассеивания)"),
    Obligation(
        "nds-project", "Проект нормативов допустимых сбросов (НДС)",
        "development", "possession", "по наличию", "ст. 22 ФЗ-7",



        lambda p: _I_II(p) and p.discharges_to_water_body, where="разработка"),
    Obligation(
        "szz-project", "Проект санитарно-защитной зоны (СЗЗ)", "development",
        "possession", "по наличию", "СанПиН 2.2.1/2.1.1.1200-03; ПП РФ №222",



        lambda p: p.needs_szz, where="разработка (рассеивание+физфакторы)"),
    Obligation(
        "nool", "Нормативы образования отходов и лимиты (НООЛР)", "development",
        "possession", "по наличию", "ст. 18 ФЗ-89",
        _I_II, where="разработка"),
    Obligation(
        "ker", "Комплексное экологическое разрешение (КЭР)", "development",
        "possession", "по наличию", "ст. 31.1 ФЗ-7",
        lambda p: p.cat_in("I")),
    Obligation(
        "dvos", "Декларация о воздействии на окружающую среду (ДВОС)",
        "development", "possession", "по наличию", "ст. 31.2 ФЗ-7",
        lambda p: p.cat_in("II")),
]
