"""ЭКО.DOC."""
from __future__ import annotations

import re
from pathlib import Path

from openpyxl.utils import column_index_from_string, get_column_letter

from ecodoc.core import fkko
from ecodoc.core.models import Issue
from ecodoc.core.refdata import oktmo_ref
from ecodoc.core.money import D
from ecodoc.core.registry import register
from ecodoc.reports import _site
from ecodoc.core.waste_agg import norm_fkko
from ecodoc.render import xlsx
from ecodoc.reports.base import Report

from ecodoc.calendar.obligations import CADASTRE_REGIONS as _REGIONS


def _num(v) -> float:
    return float(D(v))


@register
class CadastreSPB(Report):
    code = "cadastre-spb"
    title = "Кадастр отходов (СПб)"
    has_xml = False

    def _merged(self) -> tuple[list, list[dict]]:
        """Строки Формы 3 — строка на вид отхода (код ФККО), как в 2-ТП
        (отходы) и отчёте ПЭК: записи одного кода сводятся core/waste_agg.
        merge_same_code. До ЗП-9 код двух записей печатался двумя строками
        (масса дубля удвоена молча)."""
        from ecodoc.core.waste_agg import merge_same_code
        return merge_same_code(self.ctx.wastes or [])

    def _single_object_reason(self) -> str:


        from ecodoc.core import nvos
        rows = _site.objects(self.ctx)
        if len(rows) < 2:
            return ""
        first = rows[0]
        others = [o.code or o.name or "без кода" for o in rows[1:]
                  if not first.code or nvos.normalize(o.code) != nvos.normalize(first.code)]
        if not others:
            return ""
        return (f"В Форме 1 указан только объект «{first.code or first.name or '—'}». "
                f"Остальные объекты ({', '.join(others)}) отдельно не отражены. "
                "До выпуска кадастра разделите данные по площадкам и сверьте массы отходов.")

    def draft_reasons(self) -> list[str]:
        """Почему сведения выходят только ЧЕРНОВИК_ (пусто — чистовик): код
        ФККО записан в перечне несколько раз с одинаковыми данными или с
        разными классами опасности, либо Форма 1 не охватывает все объекты."""
        from ecodoc.core.waste_agg import same_code_draft_reasons
        reasons = same_code_draft_reasons(self._merged()[1])
        if why := self._single_object_reason():
            reasons.append(why)
        return reasons

    def _out_path(self, out_path: Path) -> Path:
        """Путь файла: при draft_reasons — с префиксом ЧЕРНОВИК_ (уже стоящий
        не задваивается); вызывающий берёт возвращённый путь."""
        from ecodoc.core.waste_agg import DRAFT_PREFIX
        out_path = self._ensure_dir(out_path)
        if self.draft_reasons() and not out_path.name.startswith(DRAFT_PREFIX):
            out_path = out_path.with_name(DRAFT_PREFIX + out_path.name)
        return out_path

    def validate(self) -> list[Issue]:
        issues: list[Issue] = _site.issues(self.ctx, warn_skipped=True)
        if why := self._single_object_reason():
            issues.append(Issue("warning", "черновик", why))
        o = self.ctx.organization
        if not o.inn:
            issues.append(Issue("error", "ИНН", "не указан ИНН"))
        if not self.ctx.period.year:
            issues.append(Issue("error", "период", "не указан отчётный год"))
        if not self.ctx.wastes:
            issues.append(Issue("error", "отходы", "нет позиций отходов"))


        from ecodoc.core import waste_agg as _wa
        issues.extend(_wa.same_code_issues(self._merged()[1]))
        issues.extend(_wa.class_digit_issues(self.ctx.wastes))

        from ecodoc.core import org_guard
        title_gap = org_guard.head_title_gap(self.ctx)
        if title_gap:
            issues.append(Issue("warning", "должность руководителя",
                                title_gap + " — в Форме 1 «ФИО руководителя с указанием "
                                "должности» только ФИО"))


        from ecodoc.core import approver
        fio_gap = approver.head_fio(self.ctx, "в сведениях", card=True)[1]
        if fio_gap:
            issues.append(Issue("warning", "руководитель", fio_gap))
        if not self._extra_list("accumulation_sites"):


            from ecodoc.core import places
            issues.append(Issue("warning", "места накопления",
                                "нет данных о местах накопления отходов — Форма 2 уйдёт "
                                "в Комитет пустой; в принятых отчётах она заполнена "
                                "(описание места, вместимость т/м³, перечень отходов, "
                                "способ накопления): загрузите раздел ООС с перечнем мест "
                                "накопления (вкладка ЗАГРУЗКА) либо "
                                + places.json_place(
                                    "места накопления отходов",
                                    '"accumulation_sites": [{"description": "…", '
                                    '"capacity_t": "т", "wastes": [{"fkko": "код ФККО"}]}]')))
        from ecodoc.core.nvos import subject_code
        regions = {subject_code(ob.region_code) for ob in _site.objects(self.ctx) if ob.region_code}
        if regions and not (regions & _REGIONS):
            issues.append(Issue("warning", "регион",
                                "объекты вне СПб/ЛО — проверьте, требуется ли региональный "
                                f"кадастр (коды: {', '.join(sorted(regions))})"))




        ob = next(iter(_site.objects(self.ctx)), None)
        if ob is not None and subject_code(ob.region_code or "") in ("", "78"):
            district, how = self._district_info(ob)
            code = re.sub(r"\D", "", str(ob.oktmo or ""))
            stated = _district_name(ob.address or "")
            if how == "manual" and stated and stated.casefold() != district.casefold():
                issues.append(Issue("error", "район",
                                    f"введённый район «{district}» и район в адресе объекта "
                                    f"«{stated}» не совпадают. Сверьте адрес этой площадки"))
            elif not district:
                why = (f"по ОКТМО объекта {code} район не определяется — проверьте ОКТМО "
                       f"или добавьте" if code else "добавьте")
                issues.append(Issue("error", "район",
                                    "в п. 2.2 Формы 1 не определён район Санкт-Петербурга "
                                    "(бланк: адрес объекта «с указанием района "
                                    "Санкт-Петербурга»; по п. 27 Порядка сведения без "
                                    f"района считаются не представленными) — {why} "
                                    "«<Название> район» в адрес объекта"))
            elif how == "oktmo" and self._oktmo_unconfirmed(ob):



                issues.append(Issue("warning", "район",
                                    f"район {district} определён по ОКТМО {code}, "
                                    f"подобранному автоматически, — подтвердите ОКТМО "
                                    f"объекта"))
        year_next = (self.ctx.period.year + 1) if self.ctx.period.year else "след."
        issues.append(Issue("warning", "срок",
                            f"срок подачи — не позднее 31 марта {year_next} по каждому "
                            "обособленному подразделению (Распоряжение Комитета по "
                            "природопользованию СПб № 87-р в ред. № 28-р); готовить в "
                            "Подсистеме «Ведение регионального кадастра отходов» ГИС "
                            "СПб (oopp.kpoos.gov.spb.ru, подача с УКЭП) либо по типовым "
                            "формам — Excel на kadastr@kpoos.gov.spb.ru; для ЛО/иных "
                            "регионов — сверьте свой НПА"))
        return issues

    def render_xml(self, out_path: Path) -> Path:
        raise NotImplementedError("Кадастр СПб сдаётся подписанным Excel, XML нет")

    def render_print(self, out_path: Path) -> Path:
        out_path = self._out_path(out_path)
        wb = xlsx.new_workbook()
        self._form1(wb)
        self._form2(wb)
        self._form3(wb)
        self._form4(wb)
        self._form5(wb)
        from ecodoc.reports._print_layout import prepare
        prepare(wb, self.code)
        return xlsx.save(wb, out_path)


    def _form1(self, wb):
        ws = wb.create_sheet("Форма 1")
        o = self.ctx.organization
        ob = next(iter(_site.objects(self.ctx)), None)
        xlsx.widths(ws, {"A": 2, "B": 6, "C": 48, "D": 55})
        xlsx.cell(ws, "D1", "Форма 1", border=False, bold=True, align="right")
        xlsx.cell(ws, "C3", "Сведения об индивидуальном предпринимателе/юридическом лице",
                  border=False, bold=True, align="left")
        xlsx.cell(ws, "B5", "1", bold=True)
        xlsx.merge(ws, "C5:D5",
                   "Общие сведения об индивидуальном предпринимателе, юридическом лице",
                   bold=True, fill=True, align="left")




        from ecodoc.core import org_guard
        director = "\n".join(x for x in (org_guard.head_title_for(self.ctx), o.head_fio) if x)
        rows1 = [
            ("1.1", "ИНН", o.inn),
            ("1.2", "ОГРН/ОГРНИП", o.ogrn),
            ("1.3", "Полное наименование", o.name),
            ("1.4", "Краткое (сокращенное) наименование", o.short_name or o.name),
            ("1.5", "Код ОКПО", o.okpo),
            ("1.6", "Адрес регистрации индивидуального предпринимателя, юридического лица",
             o.address),
            ("1.7", "Почтовый адрес", o.address),
            ("1.8", "Телефон", o.phone),
            ("1.9", "Факс", "-"),
            ("1.10", "Электронная почта", o.email),
            ("1.11", "Адрес интернет-сайта", "-"),
            ("1.12", "ФИО руководителя с указанием должности", director),
            ("1.13", "Коды ОКВЭД (основной и вспомогательные)", o.okved),
            ("1.14", "Должность, ФИО, номер телефона, адрес электронной почты "
                     "ответственного за представление сведений в региональный кадастр",
             self._responsible()),
        ]
        r = 6
        for num, label, value in rows1:
            xlsx.cell(ws, f"B{r}", num)
            xlsx.cell(ws, f"C{r}", label, align="left")
            xlsx.cell(ws, f"D{r}", value or "", align="left")
            r += 1
        xlsx.cell(ws, f"B{r}", "2", bold=True)
        xlsx.merge(ws, f"C{r}:D{r}",
                   "Сведения об объекте, оказывающем негативное воздействие на окружающую среду",
                   bold=True, fill=True, align="left")
        r += 1
        rows2 = [
            ("2.1", "Код объекта, оказывающего негативное воздействие на окружающую среду",
             ob.code if ob else ""),


            ("2.2", "Адрес местонахождения объекта, оказывающего негативное воздействие "
                    "на окружающую среду", self._address_with_district(ob) if ob else ""),
            ("2.3", "Код ОКТМО объекта, оказывающего негативное воздействие на окружающую среду",
             (ob.oktmo if ob else "") or o.oktmo),
        ]
        for num, label, value in rows2:
            xlsx.cell(ws, f"B{r}", num)
            xlsx.cell(ws, f"C{r}", label, align="left")
            xlsx.cell(ws, f"D{r}", value or "", align="left")
            r += 1


    def _form2(self, wb):
        ws = wb.create_sheet("Форма 2")
        xlsx.widths(ws, {"A": 2, "B": 6, "C": 34, "D": 9, "E": 9, "F": 34, "G": 15,
                         "H": 9, "I": 20})
        xlsx.cell(ws, "I1", "Форма 2", border=False, bold=True, align="right")
        xlsx.cell(ws, "B3", "Сведения о местах накопления отходов",
                  border=False, bold=True, align="left")
        xlsx.merge(ws, "B5:B6", "№ п/п", bold=True, fill=True)
        xlsx.merge(ws, "C5:C6", "Краткое описание места накопления отходов", bold=True, fill=True)
        xlsx.merge(ws, "D5:E5", "Вместимость места накопления отходов", bold=True, fill=True)
        xlsx.cell(ws, "D6", "тонн", bold=True, fill=True, size=9)
        xlsx.cell(ws, "E6", "м3", bold=True, fill=True, size=9)
        xlsx.merge(ws, "F5:H5", "Перечень накапливаемых отходов", bold=True, fill=True)
        xlsx.cell(ws, "F6", "Наименование отхода по федеральному классификационному "
                            "каталогу отходов", bold=True, fill=True, size=9)
        xlsx.cell(ws, "G6", "Код отхода по федеральному классификационному каталогу отходов",
                  bold=True, fill=True, size=9)
        xlsx.cell(ws, "H6", "Класс опасности отхода", bold=True, fill=True, size=9)
        xlsx.merge(ws, "I5:I6", "Способ накопления (отдельно от других отходов/"
                                "в смеси с другими отходами)", bold=True, fill=True, size=9)
        for i, col in enumerate("BCDEFGHI"):
            xlsx.cell(ws, f"{col}7", i + 1, italic=True, size=9)
        sites = self._extra_list("accumulation_sites")
        r = 8
        if sites:




            for n, s in enumerate(sites, 1):
                wastes = s.get("wastes")
                wastes = ([w for w in wastes if isinstance(w, dict)]
                          if isinstance(wastes, list) else [])
                if not wastes:
                    wastes = [s]
                for i, w in enumerate(wastes):
                    xlsx.cell(ws, f"B{r}", n if i == 0 else "")
                    xlsx.cell(ws, f"C{r}", s.get("description", "") if i == 0 else "",
                              align="left")
                    xlsx.cell(ws, f"D{r}", s.get("capacity_t", "") if i == 0 else "")
                    xlsx.cell(ws, f"E{r}", s.get("capacity_m3", "") if i == 0 else "")
                    xlsx.cell(ws, f"F{r}", w.get("waste_name") or w.get("name", ""),
                              align="left")


                    xlsx.cell(ws, f"G{r}", fkko.fmt(w.get("fkko", "")))
                    xlsx.cell(ws, f"H{r}", _hazard(w.get("hazard_class", "")))
                    xlsx.cell(ws, f"I{r}", w.get("method", "отдельно от других отходов"),
                              align="left")
                    r += 1
        else:




            for col in "BCDEFGHI":
                xlsx.cell(ws, f"{col}8", "-")
        xlsx.heights(ws, {5: 30, 6: 40})


    def _form3(self, wb):
        ws = wb.create_sheet("Форма 3")
        xlsx.cell(ws, "V5", "Форма 3", border=False, bold=True, align="right")
        xlsx.cell(ws, "A7", "Сведения о движении отходов", border=False, bold=True, align="left")

        xlsx.merge(ws, "A9:A11", "№ п/п", bold=True, fill=True)
        xlsx.merge(ws, "B9:B11", "Наименование отхода по федеральному классификационному "
                                 "каталогу отходов", bold=True, fill=True, size=9)
        xlsx.merge(ws, "C9:C11", "Код отхода по федеральному классификационному "
                                 "каталогу отходов", bold=True, fill=True, size=9)
        xlsx.merge(ws, "D9:D11", "Класс опасности отхода", bold=True, fill=True, size=9)
        xlsx.merge(ws, "E9:E11", "Наличие отходов на начало отчетного года, тонн",
                   bold=True, fill=True, size=9)
        xlsx.merge(ws, "F9:F11", "Образовано отходов за отчетный год, тонн",
                   bold=True, fill=True, size=9)
        xlsx.merge(ws, "G9:J9", "Поступило отходов от других хозяйствующих субъектов, тонн",
                   bold=True, fill=True, size=9)
        xlsx.merge(ws, "K9:L9", "Обработано отходов, тонн", bold=True, fill=True, size=9)
        xlsx.merge(ws, "M9:N9", "Утилизировано отходов, тонн", bold=True, fill=True, size=9)
        xlsx.merge(ws, "O9:P9", "Обезврежено отходов, тонн", bold=True, fill=True, size=9)
        xlsx.merge(ws, "Q9:Q11", "Передано региональному оператору по обращению с ТКО, тонн",
                   bold=True, fill=True, size=9)
        xlsx.merge(ws, "R9:U9", "Передано отходов другим хозяйствующим субъектам "
                                "(за исключением регионального оператора по обращению с ТКО), тонн",
                   bold=True, fill=True, size=9)
        xlsx.merge(ws, "V9:V11", "Наличие отходов на конец отчетного года, тонн",
                   bold=True, fill=True, size=9)

        sub = {
            "G": "всего", "H": "из них из других субъектов РФ",
            "I": "наименование субъекта РФ", "J": "цель поступления отходов",
            "K": "всего", "L": "из них поступивших из других субъектов РФ",
            "M": "всего", "N": "из них поступивших из других субъектов РФ",
            "O": "всего", "P": "из них поступивших из других субъектов РФ",
            "R": "всего", "S": "из них в другие субъекты РФ",
            "T": "наименование субъекта РФ", "U": "цель передачи отходов",
        }
        for col, label in sub.items():
            xlsx.merge(ws, f"{col}10:{col}11", label, bold=True, fill=True, size=8)
        for i in range(22):
            xlsx.cell(ws, f"{get_column_letter(i+1)}12", i + 1, italic=True, size=9)


        receivers: dict[str, dict] = {}
        for rec in self._extra_list("waste_receivers"):
            receivers.setdefault(norm_fkko(rec.get("fkko")), rec)
        r = 13
        for n, w in enumerate(self._merged()[0], 1):
            tko = _tko_mass(w, receivers)
            recv = _num(D(w.transferred) - D(tko))
            rec = receivers.get(norm_fkko(getattr(w, "fkko_code", "")))




            if _num(w.transferred) > 0:
                region = _receiver_region(rec)
                out_of_spb = bool(region) and region != "Санкт-Петербург"
                to_other = recv if out_of_spb else 0.0
                region_name = region if out_of_spb else "-"
                purpose = ((rec.get("operation") or "").strip() if rec else "") or "-"
            else:
                to_other, region_name, purpose = 0.0, "", ""
            vals = {


                "A": n, "B": w.name, "C": fkko.fmt(w.fkko_code),
                "D": _hazard(w.hazard_class),
                "E": _num(w.accumulated_start), "F": _num(w.generated),
                "G": _num(w.received), "H": 0.0, "I": "", "J": "",
                "K": _num(w.processed), "L": 0.0, "M": _num(w.used), "N": 0.0,
                "O": _num(w.neutralized), "P": 0.0, "Q": tko,
                "R": recv, "S": to_other, "T": region_name, "U": purpose,
                "V": _num(w.accumulated_end),
            }
            for col, v in vals.items():
                xlsx.cell(ws, f"{col}{r}", v, align="left" if col in "BIJTU" else "center")
            r += 1
        xlsx.widths(ws, {"A": 5, "B": 30, "C": 15, "D": 8,
                         **{get_column_letter(i): 10 for i in range(5, 23)}})
        xlsx.heights(ws, {9: 40, 10: 40})


    def _form4(self, wb):
        ws = wb.create_sheet("Форма 4")
        last = get_column_letter(27)
        xlsx.cell(ws, f"{last}1", "Форма 4", border=False, bold=True, align="right")
        xlsx.cell(ws, "A3", "Сведения об объекте обработки, утилизации, обезвреживания отходов",
                  border=False, bold=True, align="left")






        singles = {
            1: "№, п/п",
            2: "Код объекта в государственном реестре объектов, оказывающих негативное "
               "воздействие на окружающую среду",
            3: "Адрес места нахождения объекта обработки, утилизации, обезвреживания отходов "
               "(с указанием района Санкт-Петербурга)",
            4: "Кадастровый номер земельного участка",
            5: "Категория земель (вид разрешенного использования земельного участка)",
            6: "ИНН, наименование (ФИО), адрес, телефон, факс, интернет-сайт юридического "
               "лица/индивидуального предпринимателя, эксплуатирующего объект обработки, "
               "утилизации, обезвреживания отходов",
            7: "Дата выдачи, номер лицензии на деятельность по сбору, использованию, "
               "обезвреживанию, транспортировке, размещению отходов I-IV классов опасности "
               "и наименование органа, выдавшего ее",
            8: "Применение технологии (промышленное, опытно-промышленное, опытное, иное)",
            9: "Наименование технологии",
            10: "Наименование и реквизиты технической документации на технику/технологию",
            11: "Основной вывод заключения государственной экологической экспертизы "
                "по проекту технической документации на технику/технологию и реквизиты "
                "(в случае проведения государственной экологической экспертизы)",
            12: "Назначение технологии (обработка, утилизация, обезвреживание отходов)",
            13: "Краткая характеристика технологического процесса обработки, утилизации "
                "и (или) обезвреживания отходов",
            19: "ИНН, наименование (ФИО), адрес, телефон, факс, интернет-сайт "
                "разработчика (собственника) технологии",
            20: "Наименование обрабатываемых, утилизируемых и (или) обезвреживаемых отходов",
            21: "Код по ФККО обрабатываемых, утилизируемых и (или) обезвреживаемых отходов",
            22: "Класс опасности",
            23: "Количество отходов, обработанных, утилизированных и (или) обезвреженных "
                "за отчетный год, тонн",
        }
        groups = {
            (14, 16): "Используемые установки (необходимое оборудование)",
            (17, 18): "Получение вторичной продукции (энергии)",
            (24, 27): "Образование вторичных отходов",
        }
        subs = {
            14: "Наименование",
            15: "Реквизиты технической документации (технические условия)",
            16: "Наличие положительного заключения государственной экологической экспертизы",
            17: "Наименование и код по Общероссийскому классификатору продукции по видам "
                "экономической деятельности (ОКПД) получаемой вторичной продукции "
                "(энергии), иное (в случае отсутствия кода по ОКПД)",
            18: "Производительность при получении вторичной продукции (энергии) "
                "(количество в год с указанием единицы измерения)",
            24: "Наименование",
            25: "Код по ФККО",
            26: "Класс опасности",
            27: "Образовано вторичных отходов за отчетный год, тонн",
        }
        for num, label in singles.items():
            col = get_column_letter(num)
            xlsx.merge(ws, f"{col}5:{col}8", label, bold=True, fill=True, size=8)
        for (c1, c2), label in groups.items():
            xlsx.merge(ws, f"{get_column_letter(c1)}5:{get_column_letter(c2)}5", label,
                       bold=True, fill=True, size=8)
        for num, label in subs.items():
            col = get_column_letter(num)
            xlsx.merge(ws, f"{col}6:{col}8", label, bold=True, fill=True, size=8)
        for i in range(27):
            col = get_column_letter(i + 1)
            xlsx.cell(ws, f"{col}9", i + 1, italic=True, size=9)
            ws.column_dimensions[col].width = 6 if i == 0 else 16
        objs = self._extra_list("treatment_objects")
        r = 10
        if objs:
            for n, obj in enumerate(objs, 1):
                xlsx.cell(ws, f"A{r}", n)
                for i in range(1, 27):
                    col = get_column_letter(i + 1)
                    xlsx.cell(ws, f"{col}{r}", obj.get(f"c{i+1}", ""), align="left", size=9)
                r += 1
        else:
            for i in range(27):
                xlsx.cell(ws, f"{get_column_letter(i+1)}10", "-")
        xlsx.heights(ws, {5: 45, 6: 75})


    def _form5(self, wb):
        ws = wb.create_sheet("Форма 5")
        o = self.ctx.organization
        year = self.ctx.period.year or ""
        xlsx.widths(ws, {"A": 10, "B": 12, "C": 12, "D": 8, "E": 10, "F": 12, "G": 10,
                         "H": 12, "I": 10})
        xlsx.cell(ws, "I1", "Форма 5", border=False, bold=True, align="right")
        for i, line in enumerate(["Председателю Комитета", "по природопользованию, охране",
                                  "окружающей среды и обеспечению",
                                  "экологической безопасности"]):
            xlsx.cell(ws, f"F{2+i}", line, border=False, align="left")
        xlsx.merge(ws, "A13:I13",
                   "Уведомление о представлении сведений в региональный кадастр отходов "
                   "производства и потребления в Санкт-Петербурге", border=False, bold=True)
        xlsx.merge(ws, "A15:I15",
                   f"     Направляю в Ваш адрес сведения в региональный кадастр отходов "
                   f"в Санкт-Петербурге за отчетный период {year} год.", border=False, align="left")
        xlsx.cell(ws, "A16", "     Уникальный идентификационный номер: ",
                  border=False, align="left")

        xlsx.merge(ws, "A18:I18", "УИН, либо штрих код2", border=False, italic=True,
                   size=9, align="left")
        xlsx.cell(ws, "A21", "     Достоверность представленных сведений подтверждаю.",
                  border=False, align="left")
        xlsx.merge(ws, "A23:I23",
                   "     Приложение: Сведения в региональный кадастр отходов "
                   "в Санкт-Петербурге на ______ л. в 1 экз.", border=False, align="left")
        xlsx.merge(ws, "A27:B27", "Руководитель", border=False, align="left")
        xlsx.merge(ws, "C27:E27", o.name or o.short_name, border=False, align="center")
        xlsx.cell(ws, "H27", o.director_name or "", border=False, align="center")
        xlsx.cell(ws, "C28", "(наименование организации)", border=False, italic=True, size=8)
        xlsx.cell(ws, "F28", "(подпись)", border=False, italic=True, size=8)
        xlsx.cell(ws, "H28", "(Ф.И.О.)", border=False, italic=True, size=8)
        xlsx.cell(ws, "B30", "М.П.", border=False)
        xlsx.cell(ws, "F30", "(дата)", border=False, italic=True, size=8)
        xlsx.cell(ws, "B31", "(при наличии).", border=False, italic=True, size=8)


        xlsx.cell(ws, "A34", "___________________", border=False, align="left")
        xlsx.cell(ws, "A35", "2 Не заполняется", border=False, size=9, align="left")


    def _district(self, ob) -> str:
        """Район Санкт-Петербурга объекта для п. 2.2 Формы 1 (пусто — не
        определён); источники — _district_info."""
        return self._district_info(ob)[0]

    def _district_info(self, ob) -> tuple[str, str]:
        """(район, откуда): «manual» | «address» | «oktmo_ref» | «oktmo»;
        («», «») — не определён.

        Источники по порядку: extra['district'] (ручное указание эколога),
        «<Название> район»/«р-н» в адресе объекта, запись справочника
        data/oktmo_ref.json с тем же ОКТМО, где в value назван район (напр.
        «Санкт-Петербург, Приморский р-н (Богатырский пр.)»), затем справочник
        районов data/spb_districts.json (Закон СПб от 25.07.2005 № 411-68: район
        → входящие в него муниципальные образования; ОКТМО СПб кодирует МО
        40 3xx 000, а не районы) — parsers.oktmo.spb_district_of: «40382000»
        (МО Народный) → «Невский» (ПЛ-35, P3-12). ОКТМО вне раздела 40 / пусто —
        район не определён. В базу район не пишется, адрес объекта не меняется."""
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        manual = str(e.get("district") or "").strip()
        if manual:
            return _known_district(_district_name(manual) or manual), "manual"
        found = _district_name(ob.address or "")
        if found:
            return _known_district(found), "address"
        code = str(ob.oktmo or "").strip()
        if code:
            for rec in oktmo_ref().values():
                if isinstance(rec, dict) and str(rec.get("oktmo") or "") == code:
                    found = _district_name(str(rec.get("value") or ""))
                    if found:
                        return found, "oktmo_ref"
            try:
                from ecodoc.parsers.oktmo import spb_district_of
                found = spb_district_of(code)
            except Exception:
                found = ""
            if found:
                return found, "oktmo"
        return "", ""

    def _oktmo_unconfirmed(self, ob) -> bool:
        """ОКТМО объекта подобран программой и не подтверждён: пометка
        extra.oktmo_auto этого объекта (ярлык intake._object_label) со status
        «picked» и тем же кодом (подтверждение в GUI ставит «confirmed»)."""
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        marks = e.get("oktmo_auto")
        if not isinstance(marks, list):
            return False
        try:
            from ecodoc.intake.intake import _object_label
            label = _object_label(ob)
        except Exception:
            label = (ob.code or ob.name or ob.address or "объект")[:80]
        code = re.sub(r"\D", "", str(ob.oktmo or ""))
        for m in marks:
            if not isinstance(m, dict) or m.get("object") != label:
                continue
            if m.get("status") != "picked" or m.get("source") == "user":
                return False
            mcode = re.sub(r"\D", "", str(m.get("oktmo") or ""))
            return not mcode or mcode == code
        return False

    def _address_with_district(self, ob) -> str:
        """Адрес объекта с районом в скобках, как в принятом отчёте
        («…стр.1 (Всеволожский р-н)»); если район уже назван в адресе —
        адрес как есть."""
        addr = ob.address or ""
        district = self._district(ob)
        if not district or _district_name(addr):
            return addr
        return f"{addr} ({district} район)"

    def _responsible(self) -> str:
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        if e.get("responsible"):
            return str(e["responsible"])
        o = self.ctx.organization
        parts = [p for p in ["Эколог", o.director_name, o.phone, o.email] if p]
        return ", ".join(parts)

    def _extra_list(self, key: str) -> list[dict]:
        e = self.ctx.extra if isinstance(self.ctx.extra, dict) else {}
        v = e.get(key, [])
        return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []






_RE_DISTRICT = re.compile(
    r"(?:(?<![А-Яа-яЁё])([А-ЯЁ][а-яё]+(?:ий|ый|ой))\s+(?:район|р-н)(?![А-Яа-яЁё]))"
    r"|(?:(?<![А-Яа-яЁё])(?:район|р-н)\s+([А-ЯЁ][а-яё]+(?:ий|ый|ой))(?![А-Яа-яЁё]))", re.I)


def _known_district(name: str) -> str:
    from ecodoc.parsers.oktmo import spb_districts
    return next((d for d in spb_districts() if d.casefold() == name.casefold()), "")


def _district_name(text: str) -> str:
    """Название района из текста адреса (без слова «район»); пусто — нет."""
    m = _RE_DISTRICT.search(text or "")
    if not m:
        return ""
    return (m.group(1) or m.group(2) or "").capitalize()


def _hazard(value) -> str:
    """Класс опасности для печати — римской цифрой (I…V), как в принятом
    Комитетом отчёте; уже римский/неизвестный текст — как есть."""
    return fkko.roman(value) or str(value or "")








_TKO_FALLBACK_PREFIXES = ("731", "7331000172")



_RE_LICENSE_REGION = re.compile(r"-(\d{2})/")
_REGION_BY_CODE = {"78": "Санкт-Петербург", "47": "Ленинградская область"}


def _is_regoperator(name: str) -> bool:
    """Приёмщик — региональный оператор по обращению с ТКО.

    Для СПб это АО «Невский экологический оператор»; общий признак — слова
    «региональный оператор» в наименовании. «УК по обращению с отходами в
    Ленинградской области» регоператором СПб не является — её передачи идут
    в гр.18 (так в принятом отчёте)."""
    low = (name or "").lower()
    return "невский эколог" in low or ("региональн" in low and "оператор" in low)


def _tko_mass(w, receivers: dict[str, dict]) -> float:
    """Масса, переданная региональному оператору ТКО (гр.17 Формы 3).

    Признак — ФАКТИЧЕСКИЙ приёмщик из extra['waste_receivers'] (так делит
    принятый Комитетом отчёт), а не код ФККО; лишь когда приёмщик неизвестен —
    резервно узкий список ТКО-подтипов, а не весь блок «7 3…»."""
    code = norm_fkko(getattr(w, "fkko_code", ""))
    rec = receivers.get(code)
    if rec is not None:
        return float(D(w.transferred)) if _is_regoperator(rec.get("receiver", "")) else 0.0
    if any(code.startswith(p) for p in _TKO_FALLBACK_PREFIXES):
        return float(D(w.transferred))
    return 0.0


def _receiver_region(rec: dict | None) -> str:
    """Субъект РФ приёмщика для гр.19-20 Формы 3.

    Первичный источник — адрес (и наименование: «…в Ленинградской области»),
    запасной — код региона в номере лицензии. Пусто — субъект неизвестен."""
    if not rec:
        return ""
    text = " ".join(str(rec.get(k) or "")
                    for k in ("address", "receiver_address", "receiver")).lower()
    if "ленинградск" in text:
        return "Ленинградская область"
    if "санкт-петербург" in text or "с.-петербург" in text or "спб" in text:
        return "Санкт-Петербург"
    m = _RE_LICENSE_REGION.search(str(rec.get("license") or ""))
    return _REGION_BY_CODE.get(m.group(1), "") if m else ""
