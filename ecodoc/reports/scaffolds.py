"""Каркасы форм отчётности, ещё не реализованных полностью.

Зарегистрированы, чтобы карта модулей и календарь подачи были полными.
"""
from __future__ import annotations

from ecodoc.core.models import Issue
from ecodoc.core.registry import register
from ecodoc.reports.base import NotImplementedReport









class _Dev(NotImplementedReport):
    domain = "development"
    has_xml = False
    devdoc = False

    def validate(self) -> list[Issue]:
        if getattr(self, "devdoc", False):
            return [Issue("warning", "форма",
                          f"«{self.title}» генерируется как .docx отдельной командой "
                          f"`ecodoc devdoc {self.code}` (или кнопкой «Сгенерировать (.docx)» "
                          f"в GUI), не через обычный generate.")]
        return super().validate()


@register
class NVOSApplication(_Dev):
    code = "nvos-application"
    title = ("Заявка о постановке объекта НВОС на государственный учёт "
             "(приказ МПР № 633 от 20.11.2025, с 01.03.2026)")
    devdoc = True


@register
class PNOOLR(_Dev):
    code = "pnoolr"
    title = "ПНООЛР — проект нормативов образования отходов и лимитов"
    devdoc = True


@register
class HazardClassCalc(_Dev):
    code = "hazard-class"
    title = ("Расчёт класса опасности отхода (пр. МПР № 158) — калькулятор во "
             "вкладке «Сервис», там же кнопка «Оформить расчёт (.docx)»")
    implemented = False


@register
class NMUPlan(_Dev):
    code = "nmu"
    title = ("План мероприятий по снижению выбросов в периоды НМУ "
             "(пр. МПР № 662 и № 651 от 11.2025, № 811 утратил силу) — .docx")
    devdoc = True


@register
class PLARN(_Dev):
    code = "plarn"
    devdoc = True
    title = ("ПЛАРН — план предупреждения и ликвидации разливов нефти и "
             "нефтепродуктов (ПП РФ № 2451)")


@register
class DVOS(_Dev):
    code = "dvos"



    domain = "reporting"
    devdoc = True
    title = ("ДВОС — декларация о воздействии на окружающую среду, II категория "
             "(форма — приказ Минприроды № 117 от 19.03.2025)")


@register
class WWDeclaration(_Dev):
    code = "ww-declaration"


    domain = "reporting"
    devdoc = True
    title = ("Декларация о составе и свойствах сточных вод (приложение № 1(1) к Правилам "
             "холодного водоснабжения и водоотведения, ПП РФ от 29.07.2013 № 644)")


@register
class AirInventory(_Dev):
    code = "air-inventory"
    title = "Инвентаризация источников выбросов (пр. МПР № 871)"
    devdoc = True


@register
class WasteInventory(_Dev):
    code = "waste-inventory"
    title = "Инвентаризация отходов (перечень по объекту)"
    devdoc = True


@register
class WastePassportDoc(_Dev):
    code = "waste-passport"
    title = "Паспорта отходов I–IV класса (пр. МПР № 286, с 01.09.2026)"
    devdoc = True


@register
class PEKProgram(_Dev):
    code = "pek-program"
    title = "Программа ПЭК (разработка, пр. МПР № 109) — .docx"
    devdoc = True


@register
class TUWaste(_Dev):
    code = "tu-waste"
    devdoc = True
    title = "ТУ / письма о технических условиях (грунты, отходы строительства)"


@register
class OOSVolume(_Dev):
    code = "oos"
    devdoc = True
    title = ("Раздел ООС — перечень мероприятий по охране окружающей среды "
             "(ПП РФ № 87, п. 25)")


@register
class NDVVolume(_Dev):
    code = "ndv"




    title = ("Том НДВ — черновик из инвентаризации (без расчёта рассеивания); "
             "полный том — во вкладке «УПРЗА»: выгрузка источников → расчёт в "
             "«Экологе» → загрузка результатов → том .docx")
    devdoc = True
    implemented = False


@register
class NDSVolume(_Dev):
    code = "nds"
    title = "Том НДС — сборка во вкладке «УПРЗА» (кнопка «Собрать том»)"
    implemented = False


