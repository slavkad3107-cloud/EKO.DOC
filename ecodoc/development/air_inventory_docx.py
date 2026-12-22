"""Текстовая часть отчёта об инвентаризации выбросов (.docx).

Структура — рекомендуемый образец содержания отчёта (приложение 4 к Порядку,
утв. приказом Минприроды России от 19.11.2021 № 871) и реальные отчёты того
же разработчика (ООО «Альянс Консалтинг»): ООО «ПРОТЕЛЮКС» (завод, 2023) и
стройплощадка — условный объект А (2026, эталон проверки на
объектах):

  титул (гриф «УТВЕРЖДЕНО» справа, «ДЛЯ строительной площадки …», объект как
  в выписке НВОС, адрес с кадастром, «объект ОНВ», город и год) → сведения о
  разработчике (8 строк профиля) и исполнители → содержание → введение
  (основания, определения ИЗАВ по п. 5 Порядка, состав ОНВ, период, приказ,
  итоги: число ИЗАВ и ЗВ с разбивкой твёрдые/газообразные, таблица 1) →
  разделы 1–7 → пункт об аттестате лаборатории → приложения (для
  стройплощадки — 3, приказ о проведении инвентаризации генерируется).

Правило: значение из базы, либо типовой текст эколога, либо пробел в
gaps(); «[требуется: …]» в теле документа только при draft=True. Типовые
тексты (формулировки Порядка, определения) в черновике помечены курсивом
«[типовой текст]», в чистовике — без пометок.
"""
from __future__ import annotations

import re
from pathlib import Path

from ecodoc.core import refdata
from ecodoc.core.models import ReportContext
from ecodoc.core import site_profile as SP
from ecodoc.development import air_inventory as inv

TYPICAL = "[типовой текст]"

DOC_TITLE = ("ОТЧЕТ ПО ИНВЕНТАРИЗАЦИИ СТАЦИОНАРНЫХ ИСТОЧНИКОВ И ВЫБРОСОВ ВРЕДНЫХ "
             "(ЗАГРЯЗНЯЮЩИХ) ВЕЩЕСТВ В АТМОСФЕРНЫЙ ВОЗДУХ")

# ── типовые тексты (из Порядка № 871 и реальных отчётов) ─────────────────
INTRO_BASIS = [
    "Федеральный закон от 10.01.2002 № 7-ФЗ «Об охране окружающей среды»",
    "Федеральный закон от 04.05.1999 № 96-ФЗ «Об охране атмосферного воздуха»",
    "Федеральный закон от 30.03.1999 № 52-ФЗ «О санитарно-эпидемиологическом "
    "благополучии населения»",
    inv.NPA,
    "СанПиН 2.2.1/2.1.1.1200-03 «Санитарно-защитные зоны и санитарная "
    "классификация предприятий, сооружений и иных объектов»",
    # полное наименование национального стандарта РФ (утв. приказом
    # Росстандарта от 08.10.2019 № 888-ст; https://legalacts.ru/doc/
    # gost-r-58577-2019-pravila-ustanovlenija-normativov-dopustimykh-vybrosov-zagrjaznjaiushchikh/,
    # сверено 26.11.2026)
    "ГОСТ Р 58577-2019 «Правила установления нормативов допустимых выбросов "
    "загрязняющих веществ проектируемыми и действующими хозяйствующими субъектами "
    "и методы определения этих нормативов»",
    "Методическое пособие по расчету, нормированию и контролю выбросов "
    "загрязняющих веществ в атмосферный воздух (дополненное и переработанное). "
    "— СПб, НИИ Атмосфера, 2012",
    # реквизиты СанПиН — одно место (refdata.SANPIN_HYGIENE)
    refdata.SANPIN_HYGIENE["full"],
    # № 1316-р от 08.07.2015 утратило силу: действующий перечень — № 2909-р
    # (проверка на объекте Б, топ-20 № 19; тот же список — в ndv_project.py)
    "Распоряжение Правительства РФ от 20.10.2023 № 2909-р «Об утверждении "
    "перечня загрязняющих веществ, в отношении которых применяются меры "
    "государственного регулирования в области охраны окружающей среды» "
    "(взамен распоряжения от 08.07.2015 № 1316-р)",
    "Перечень методик расчета выбросов вредных (загрязняющих) веществ в "
    "атмосферный воздух стационарными источниками, утв. распоряжением "
    "Минприроды России от 14.12.2020 № 35-р",
]

INTRO_PURPOSE = (
    "При инвентаризации выбросов выявлены и учтены все стационарные ИЗАВ, "
    "установлены их характеристики, а также определены количественные и "
    "качественные показатели выбросов из всех стационарных источников выбросов, "
    "которые постоянно или временно эксплуатируются (функционируют) или находятся "
    "на объекте, оказывающем негативное воздействие на окружающую среду, "
    "систематизированы и задокументированы полученные данные."
)

# п. 5 Порядка № 871 — дословно (эталон, введение)
INTRO_DEFINITIONS = [
    "В качестве стационарных ИЗАВ при проведении инвентаризации выбросов учитываются:",
    "ИЗАВ, из которых загрязняющие вещества поступают в атмосферный воздух через "
    "специальные устройства отвода выбросов, например, установки очистки газа, "
    "трубы, вентиляционные шахты, газоходы, воздуховоды, факельные устройства "
    "(далее — организованные ИЗАВ);",
    "ИЗАВ, из которых загрязняющие вещества поступают в атмосферный воздух в "
    "составе ненаправленных потоков газа, в том числе места загрузки, выгрузки "
    "или хранения сырья, материалов, продукции и иных веществ, негерметичности "
    "(неплотности) технологического оборудования, из которых вещества поступают "
    "в атмосферный воздух, размещенные на территории объекта ОНВ или в "
    "санитарно-защитной зоне отходы, имеющие непосредственный контакт с "
    "атмосферным воздухом, например, пылящие поверхности хвостохранилищ, "
    "карьеров (далее — неорганизованные ИЗАВ);",
    "ИЗАВ, из которых загрязняющие вещества поступают в атмосферный воздух из "
    "установленного отверстия (далее — точечные ИЗАВ, вид организованных ИЗАВ);",
    "ИЗАВ, из которых загрязняющие вещества поступают в атмосферный воздух с "
    "установленной ограниченной поверхности или площади (далее — площадные "
    "ИЗАВ, вид неорганизованных ИЗАВ).",
]

WORKS_DONE = [
    "определение сооружений, технических устройств, оборудования, "
    "технологических и иных процессов, являющихся источниками образования и "
    "выделения загрязняющих веществ, и выявление всех ИЗАВ, из которых "
    "непосредственно в атмосферный воздух поступает поток газа, содержащий "
    "загрязняющие вещества;",
    "систематизация сведений о пространственном размещении ИЗАВ на объекте ОНВ;",
    "установление типов (организованный, неорганизованный), видов (точечный, "
    "линейный, площадной), наименований (труба, вентшахта, аэрационный фонарь, "
    "дефлектор, свеча и другие) и геометрических характеристик ИЗАВ (длина, "
    "ширина, высота, при наличии устья — вид и размеры устья источника);",
    "определение координат стационарных ИЗАВ;",
    "определение показателей выбросов, в том числе установление качественного "
    "и количественного состава выбросов с учётом всех загрязняющих веществ, "
    "которые могут образоваться, выделиться и поступить в атмосферный воздух "
    "(перечень ЗВ и их концентрации), а также показателей отходящих газов "
    "(скорость, температура, давление, влажность, плотность, объёмный расход и "
    "мощность выброса);",
    "документирование результатов инвентаризации выбросов.",
]

# п. 29 Порядка № 871 — полный перечень случаев (эталон, разд. 2)
CALC_METHODS_WHEN = (
    "Расчётные методы с использованием результатов измерений отдельных "
    "характеристик источника выбросов, расхода сырья или топлива, а также "
    "загруженности, продолжительности работы оборудования применяются для "
    "инвентаризации выбросов:"
)
CALC_METHODS_CASES = [
    "от неорганизованных ИЗАВ;",
    "от топливосжигающих установок мощностью не более 50 МВт;",
    "при выполнении работ по механической обработке материалов, сварочных и "
    "окрасочных работ;",
    "от инфраструктуры транспортных объектов, дизельных установок, "
    "бензоэлектростанций, бензопил и подобного оборудования;",
    "от источников открытого хранения топлива, сырья, веществ, материалов, "
    "отходов, открытых поверхностей испарения;",
    "карьеров добычи полезных ископаемых и открытых участков обработки "
    "полезных ископаемых;",
    "от оборудования и технологических процессов, расположенных на открытом "
    "воздухе или в производственных помещениях, не оборудованных "
    "вентиляционными установками.",
]
CALC_METHODS_NOTE = [
    "Применяемые методики по расчету выбросов достаточно апробированы на практике "
    "и позволяют определять выбросы в атмосферу с погрешностью, не превышающей "
    "точность определения с помощью инструментальных методов.",
    "Не снижая точности определения выбросов, применение расчетных методик в "
    "этих случаях позволяет оптимизировать расходование средств предприятиями "
    "на атмосфероохранную деятельность и охрану окружающей среды в целом.",
]

MAP_REQUIREMENTS = [
    "На карте-схеме с соблюдением принятого масштаба отображаются:",
    "все сооружения, здания, корпуса, установки на объекте ОНВ, границы его "
    "территории, ИЗАВ с указанием их номеров;",
    "границы санитарно-защитной зоны, ближайшей жилой застройки, зон с особыми "
    "условиями использования земельных участков, в том числе размещения "
    "объектов образовательного и медицинского назначения, спортивных сооружений "
    "открытого типа, организаций отдыха детей и их оздоровления, зон "
    "рекреационного назначения и для ведения дачного хозяйства и садоводства;",
    "масштаб, направления сторон света и принятая система координат.",
]

GOU_DEFINITION = [
    "Установка очистки газа (газоочистная установка, ГОУ) — сооружение, "
    "оборудование, аппаратура, используемые для очистки и (или) обезвреживания "
    "выбросов вредных (загрязняющих) веществ в атмосферный воздух (Федеральный "
    "закон от 04.05.1999 № 96-ФЗ «Об охране атмосферного воздуха»).",
    "В качестве ГОУ не рассматриваются установки и устройства очистки газа, "
    "являющиеся неотъемлемой частью технологического оборудования и (или) не "
    "осуществляющие выбросы вредных (загрязняющих) веществ непосредственно в "
    "атмосферный воздух.",
]

SZZ_SHORT = "для строительной площадки не требуется"
SZZ_CONSTRUCTION = ("Размер санитарно-защитной зоны (СЗЗ) определяется в соответствии с "
                    f"СанПиН 2.2.1/2.1.1.1200-03 (новая редакция); {SZZ_SHORT}.")

ORDER_PREAMBLE = (
    "Во исполнение Федерального закона от 10.01.2002 № 7-ФЗ «Об охране окружающей "
    "среды», Федерального закона от 04.05.1999 № 96-ФЗ «Об охране атмосферного "
    "воздуха», приказа Минприроды России от 19.11.2021 № 871 «Об утверждении Порядка "
    "проведения инвентаризации стационарных источников и выбросов загрязняющих "
    "веществ в атмосферный воздух, корректировки ее данных, документирования и "
    "хранения данных, полученных в результате проведения таких инвентаризации и "
    "корректировки»"
)
ORDER_TITLE = ("О проведении инвентаризации выбросов и назначении должностного лица, "
               "ответственного за проведение инвентаризации выбросов")


def _req(text: str) -> str:
    return f"[требуется: {text}]"


def _raw(value) -> str:
    """Сырой параметр источника (высота, диаметр, скорость и объём ГВС) в
    тексте: как записан, с запятой и без экспоненты (ПЛ-226)."""
    from ecodoc.core.docx_base import num
    return num(value, raw=True, empty="")


def _city(ctx: ReportContext) -> str:
    """Город для титула: air_inventory.city → город из адреса объекта
    (Санкт-Петербург/Москва/Севастополь или «г. Имя»), иначе из адреса
    организации. Название улицы или набережной первым словом адреса — больше
    не город (СР-ИНВ № 10)."""
    c = inv.cfg(ctx).get("city")
    if c:
        return str(c)
    for addr in (SP.document_site(ctx)[1], ctx.organization.address):
        addr = str(addr or "")
        for name in ("Санкт-Петербург", "Москва", "Севастополь"):
            if name.lower() in addr.lower():
                return name
        m = re.search(r"(?:^|[\s,])(?:г\.|город)\s*([А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?)", addr)
        if m:
            return m.group(1)
    return ""


def _short_fio(full: str) -> str:
    """«Зверев Евгений Николаевич» → «Зверев Е.Н.»; «Зверев Е.Н.» — как есть.
    Общее правило подписи документов — waste_passport.short_fio: однозначный
    родительный падеж карточки («Зверева Евгения Николаевича») → «Зверев
    Е.Н.», неоднозначный («Петровского Ивана Петровича») — как в карточке,
    просьба вписать ФИО в именительном падеже — в air_inventory.gaps
    (waste_passport.fio_case_gap). Прежний разбор — запасной."""
    try:
        from ecodoc.development.waste_passport import short_fio
        found = short_fio(full)
        if found:
            return found
    except Exception:                      # pragma: no cover
        pass
    parts = [p for p in re.split(r"\s+", str(full or "").strip()) if p]
    if len(parts) >= 2 and all(len(p) > 1 and "." not in p for p in parts[1:]):
        return parts[0] + " " + "".join(p[0].upper() + "." for p in parts[1:3])
    return " ".join(parts)


def _obj_address(ctx: ReportContext) -> str:
    """Адрес объекта с кадастровым номером (как на титуле эталона)."""
    obj, addr, issues = SP.document_site(ctx)
    if obj is None and SP.GAP_ADDRESS_SUBSTITUTED in issues:
        # Юридический адрес в реквизитах организации не доказывает
        # расположение производства. Не утверждаем это на титуле.
        return ""
    cad = str(obj.cadastral or "") if obj else ""
    if cad and cad not in addr:
        addr = (addr + ", " if addr else "") + f"кадастровый номер: {cad}"
    return addr


def _site_title(ctx: ReportContext) -> str:
    """«Строительство объекта бытового обслуживания г. Санкт-Петербург, …,
    кадастровый номер: …» — объект как в выписке + адрес."""
    obj = SP.document_site(ctx)[0]
    name = str(obj.name if obj else "")
    addr = _obj_address(ctx)
    return " ".join(x for x in (name, addr) if x)


class _Doc:
    """Тонкая обёртка над python-docx: заголовки, абзацы, таблицы с нумерацией граф."""

    def __init__(self, draft: bool = False):
        from ecodoc.core import docx_base
        # А4 (не Letter), TNR 12, поля 2,5/1,5/2/2 — одна обёртка (Ф1)
        self.doc = docx_base.new_document(margins=(2.5, 1.5, 2, 2))
        self.draft = draft

    def h(self, text: str, level: int = 1):
        p = self.doc.add_paragraph()
        r = p.add_run(text)
        r.bold = True
        from docx.shared import Pt
        r.font.size = Pt(14 if level == 1 else 12)
        return p

    def p(self, text: str = "", *, italic: bool = False, bold: bool = False,
          center: bool = False, right: bool = False):
        from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
        para = self.doc.add_paragraph()
        if center:
            para.alignment = AL.CENTER
        elif right:
            para.alignment = AL.RIGHT
        r = para.add_run(text)
        r.italic, r.bold = italic, bold
        return para

    def typical(self, text: str):
        """Типовой текст; в черновике помечен — чтобы юзер видел, что это не
        его данные; в чистовике — без пометки."""
        para = self.doc.add_paragraph()
        para.add_run(text)
        if self.draft:
            para.add_run(f" {TYPICAL}").italic = True
        return para

    def bullets(self, items: list[str]):
        for it in items:
            self.doc.add_paragraph(f"– {it}")

    def section(self, landscape: bool):
        """Новая секция (с новой страницы): альбомная для широких таблиц
        (4.1.1 — 18 граф, 4.2.1 — 26 граф, как в эталоне), затем снова
        книжная А4; поля наследуются (В13)."""
        from ecodoc.core import docx_base
        return docx_base.add_section(self.doc, landscape)

    def table(self, header: list[str], rows: list[list[str]], title: str | None = None,
              totals: list[list[str]] | None = None, numbered: bool = True,
              font_pt: int = 8, note: str | list[str] = ""):
        """Таблица с шапкой и строкой номеров граф. `note` — подпись под
        таблицей (констатация «Нестационарность … отсутствует» — под
        таблицей, как в эталоне, а не в её ячейке; СР-ИНВ № 25): при пустых
        строках заглушка «—»/«[требуется]» тогда не печатается. Список —
        несколько подписей, каждая своим абзацем (ЗБ-26: расшифровка типа
        ИЗАВ и пояснение об общем прямоугольнике под табл. 4.2.1)."""
        notes = [n for n in ([note] if isinstance(note, str) else list(note)) if n]
        note = notes[0] if notes else ""
        from docx.shared import Pt
        if title:
            self.p(title, bold=True)
        t = self.doc.add_table(rows=1, cols=len(header))
        t.style = "Table Grid"
        for i, text in enumerate(header):
            t.rows[0].cells[i].text = text
        if numbered:  # строка номеров граф «1 2 … n» — как в бланках № 871
            cells = t.add_row().cells
            for i in range(len(header)):
                cells[i].text = str(i + 1)
        body = rows or ([] if note else
                        [[_req("данные не заведены") if self.draft else "—"] + [""] * (len(header) - 1)])
        for r in list(body) + list(totals or []):
            cells = t.add_row().cells
            vals = [str(x) for x in r[:len(header)]]
            if len(header) > 1 and vals[0] and not any(vals[1:]) and len(vals[0]) > 12:
                # групповая строка («Загрязняющие вещества – твердые:», объект,
                # площадка, констатация нестационарности) — одной ячейкой
                cells[0].merge(cells[len(header) - 1])
                cells[0].text = vals[0]
                continue
            for i, text in enumerate(vals):
                cells[i].text = text
        for row in t.rows:
            for c in row.cells:
                for para in c.paragraphs:
                    for run in para.runs:
                        run.font.size = Pt(font_pt)
        for text in notes:
            self.p(text)
        self.doc.add_paragraph()
        return t

    def kv_table(self, pairs: list[tuple[str, str]]):
        t = self.doc.add_table(rows=0, cols=2)
        t.style = "Table Grid"
        for k, v in pairs:
            cells = t.add_row().cells
            cells[0].text, cells[1].text = str(k), str(v)
        self.doc.add_paragraph()

    def page_break(self):
        self.doc.add_page_break()

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(path)
        return path


def _v(value, need: str, draft: bool, typical: str = "") -> str:
    """Значение из базы; пусто → типовой текст (если задан), в черновике —
    «[требуется: …]», в чистовике — пусто."""
    if value not in (None, ""):
        return str(value)
    if typical:
        return typical
    return _req(need) if draft else ""


def _processes(srcs: list[dict]) -> str:
    """Перечень процессов-источников из имён ИЗАВ: «работа строительной
    техники, работа автотехники, сварочный пост, укладка асфальта»."""
    names = []
    for s in srcs:
        n = str(s.get("name") or "").strip()
        if n and n.lower() not in [x.lower() for x in names]:
            names.append(n[0].lower() + n[1:] if n[:2].upper() != n[:2] else n)
    return ", ".join(names)


def _machinery_block(d: _Doc, ctx: ReportContext, table_no: str, with_izav: bool):
    """Таблица техники (2.1 или 5.1) + «не являются источниками» + итог по
    категориям. Печатается только при наличии данных (без пустых таблиц).

    Три состояния признака «источник выбросов» (ПЛ-22): в таблице — только
    техника-источник (emits is True), в перечне «не являющееся источником» —
    только emits is False; техника с неопределённым признаком не печатается
    ни там, ни там — после таблицы одна констатация о составе исходных данных
    (inv.machinery_note: «Для оборудования … тип привода в проекте
    организации строительства не указан.»), в черновике — с «[требуется: …]»."""
    rows = inv.rows_machinery(ctx)
    if not rows:
        return False
    mach = inv.machinery(ctx)
    if mach and all(m["from_oos"] for m in mach):
        d.p("Перечень техники — по данным раздела ООС (распечатки расчёта выбросов от "
            "техники); график работы техники (месяцы, дни, часы) в проекте не приведён.")
    d.table(inv.MACH_HEADER, rows, title=f"Таблица {table_no}. {inv.MACH_TITLE}", font_pt=8)
    if with_izav and inv.rows_machinery_izav(ctx):
        d.table(inv.MACH_IZAV_HEADER, inv.rows_machinery_izav(ctx),
                title="Распределение машин и механизмов по источникам выбросов", font_pt=8)
    for line in inv.machinery_note(ctx, draft=d.draft):
        d.p(line)
    non = inv.non_source_machinery(ctx)
    if non:
        d.p("Кроме того, на строительной площадке используется оборудование, не "
            "являющееся источником выброса загрязняющих веществ: "
            + "; ".join(f"{m['name']}" + (f" {m['brand']}" if m["brand"] else "")
                        + (f" ({m['count']} шт.)" if m["count"] else "") for m in non) + ".")
    counts: dict[str, int] = {}
    for m in inv.machinery(ctx):
        cat = m["category"].lower()
        key = ("строительной техники" if "строит" in cat else
               "автомобильной техники" if "авто" in cat else
               "оборудования" if "оборуд" in cat else "")
        if key:
            counts[key] = counts.get(key, 0) + int(inv._num(m["count"]) or 1)
    if counts:
        d.p("Для выполнения строительных работ всего задействовано: "
            + ", ".join(f"{k} – {v} ед." for k, v in counts.items()) + ".")
    return True


def build(ctx: ReportContext, out_path: str | Path, draft: bool = False) -> Path:
    """Собрать .docx отчёта по образцу приложения 4 к Порядку № 871."""
    out_path = Path(out_path)
    org, c = ctx.organization, inv.cfg(ctx)
    obj = SP.document_site(ctx)[0]
    build_stage = inv.is_construction(ctx)
    srcs = inv.sources(ctx)
    subs = inv.substance_totals(ctx)
    # три состояния типа ИЗАВ (inv.source_org — одно правило с 2-ТП, Х-47):
    # источник, тип которого не определён, организованным не считается
    n_org = sum(1 for s in srcs if s["org"] is True)
    n_unorg = sum(1 for s in srcs if s["org"] is False)
    n_untyped = len(srcs) - n_org - n_unorg
    n_solid, n_gas = inv.solid_split(ctx)
    tenants = inv.tenants(ctx)
    gou = inv.gou_list(ctx)
    has_gou = inv.has_gou(ctx)
    year = ctx.period.year or "____"
    unit = inv.period_unit(ctx)
    per = inv.construction_period(ctx)
    dev = inv.developer(ctx)
    execs = inv.executors(ctx)
    # перечень приложений и ссылки на них — по стадии и по данным (В13:
    # «Сертификаты соответствия программ расчёта» только при программах)
    appendices = inv.appendices(ctx)
    refs = inv.app_refs(ctx)
    app_calc = refs["calc"]
    app_order = refs["order"]
    progs = inv.programs(ctx)
    # реквизиты организации по стражу (К1): чужие / заглушки → прочерк + gap;
    # должность и ФИО подписанта — по данным (В4: ИП ≠ «Генеральный директор»)
    rq = inv.requisite_view(ctx)
    head_pos, head_fio = rq["head_title"], rq["head_fio"]
    is_ip = bool(getattr(org, "is_individual", False))
    org_short = rq["short_name"] or rq["name"]
    site_title = _site_title(ctx)
    mism = inv.mass_mismatch(ctx)
    t36 = inv.rows_t36(ctx, draft=draft)
    # разделы без данных в чистовике не печатаются — ни пустых заголовков,
    # ни утверждений из отсутствия данных (В3); в черновике — с «[требуется]»
    show = {
        "1.2.1": bool(c.get("production")) or build_stage or draft or bool(inv.rows_machinery(ctx)),
        "1.2.2": (bool(c.get("materials")) if build_stage else bool(c.get("materials")) or draft),
        # has_gou=true без описания — раздел остаётся: заголовок + констатация
        # «не представлены», не молчание (ревью волны 2 A3 № 1); None — нет
        "1.2.3": bool(gou) or has_gou is not None or draft,
        "1.4": bool(c.get("surroundings")) or draft,
        "1.5": bool(c.get("szz")) or build_stage or draft,
        "4.3": bool(t36) or has_gou is not None or draft,
    }
    d = _Doc(draft)

    def dash(value: str, need: str) -> str:
        """Реквизит: значение, в черновике «[требуется: …]», в чистовике
        прочерк (К1: пустые/неподтверждённые реквизиты — прочерк + gap)."""
        return str(value) if value not in (None, "") else (_req(need) if draft else "—")

    # ── Титульный лист (эталон: гриф справа, «ДЛЯ строительной площадки») ──
    d.p("УТВЕРЖДЕНО", bold=True, right=True)
    signer = inv.grif_signer(ctx)
    if signer["approver"]:
        # подписант филиала / подразделения (extra.approver, core/approver):
        # должность построчно, как введена, ФИО — как введено; руководитель
        # юрлица в грифе не подставляется (он — в реквизитах разд. 1.1)
        for line in signer["lines"] or [dash("", f"должность подписанта ({inv.APPROVER_WORDS})")]:
            d.p(line, right=True)
        if signer["basis_line"]:
            d.p(signer["basis_line"], right=True)
        d.p(f"____________ {signer['fio'] or dash('', f'ФИО подписанта ({inv.APPROVER_WORDS})')}",
            right=True)
    else:
        d.p(dash(head_pos, "должность руководителя"), right=True)
        if not is_ip:            # у ИП подписант — он сам: наименование не дублируется
            d.p(org_short or _v("", "организация", draft), right=True)
        d.p(f"____________ {_short_fio(head_fio) if head_fio else dash('', 'ФИО руководителя')}",
            right=True)
    d.p(f"«___» __________ {year} г.", right=True)
    for _ in range(4):
        d.p()
    d.p(DOC_TITLE, bold=True, center=True)
    d.p("ДЛЯ", center=True)
    if build_stage:
        d.p("строительной площадки", center=True)
    d.p(org_short or _v("", "наименование хозяйствующего субъекта", draft), bold=True, center=True)
    # объект, адрес и код — только при наличии (ревью зоны A № 7: у ИП /
    # котельной / объекта без выписки, где objects[] пуст, чистовик печатал
    # «»  и «по адресу:» без адреса); в черновике — с «[требуется: …]»
    obj_name = str(obj.name) if obj and obj.name else ""
    if obj_name or draft:
        d.p(f"«{(obj_name or _req('наименование объекта (как в выписке НВОС)')).upper()}»",
            bold=True, center=True)
    obj_addr = _obj_address(ctx)
    if obj_addr or draft:
        d.p("по адресу:", center=True)
        d.p(obj_addr or _req("адрес объекта ОНВ"), center=True)
    if obj and obj.code:
        d.p(f"объект ОНВ (код {obj.code})", center=True)
    elif draft:
        d.p("объект ОНВ " + _req("код объекта по выписке из реестра ОНВ"), center=True)
    for _ in range(4):
        d.p()
    d.p(f"{_city(ctx)} {year}".strip(), center=True)
    d.page_break()

    # ── Сведения о разработчике и список исполнителей (п. 2; эталон 8 строк) ──
    d.h("СВЕДЕНИЯ О РАЗРАБОТЧИКЕ И СПИСОК ИСПОЛНИТЕЛЕЙ")
    d.p("Работы выполнены:")
    # пустые реквизиты разработчика — одно правило с проектом НДВ
    # (inv.developer_cells): «—» в чистовике, «[требуется: …]» в черновике
    dv = inv.developer_cells(dev, draft, sep=": ")
    d.kv_table([
        ("Наименование организации:", dv["name"]),
        ("Юридический адрес:", dv["address"]),
        ("Почтовый адрес:", dv["postal"]),
        ("Руководитель:", dv["director"]),
        ("Фактический адрес площадки:", _v(_obj_address(ctx), "адрес площадки", draft)),
        ("Коды статистической отчетности:", dv["codes"]),
        ("ОКВЭД:", dv["okved"]),
        ("Исполнители проекта:", "; ".join(
            " ".join(x for x in (str(e.get("position") or ""), str(e.get("name") or "")) if x)
            + (f", конт. тел. {e['phone']}" if e.get("phone") else "")
            for e in execs) or _v("", "должность, ФИО и телефон исполнителей", draft)),
    ])
    if execs:
        for e in execs:
            d.p(f"Подпись исполнителя _____________ {e.get('name', '')}")
    d.page_break()

    # ── Содержание (п. 3) ──────────────────────────────────────────────
    d.h("СОДЕРЖАНИЕ")
    d.p("СВЕДЕНИЯ О РАЗРАБОТЧИКЕ И СПИСОК ИСПОЛНИТЕЛЕЙ")
    d.p("ВВЕДЕНИЕ")
    for num, title in inv.SECTIONS:
        d.p(f"{num}. {title}")
        for snum, stitle in inv.SUBSECTIONS.get(num, []):
            if not show.get(snum, True):
                continue        # раздел без данных не печатается (В3; у
            d.p(f"    {snum}. {stitle}")   # стройплощадки раздела о сырье нет — эталон)
    d.p(inv.LAB_SECTION)
    d.p("Приложения")
    for a in appendices:
        d.p(f"    {a}")
    d.page_break()

    # ── Введение ────────────────────────────────────────────────────────
    d.h("ВВЕДЕНИЕ")
    site_q = (f"«{site_title}» " if site_title else
              f"«{_req('объект и адрес')}» " if draft else "")
    if build_stage:
        d.p(f"Данная работа посвящена инвентаризации стационарных источников и "
            f"выбросов вредных (загрязняющих) веществ в атмосферный воздух для "
            f"строительной площадки {site_q}"
            f"{org_short or _v('', 'организация', draft)}.")
    else:
        addr = _obj_address(ctx) or (_req("адрес") if draft else "")
        d.p(f"Данный отчёт содержит инвентаризацию стационарных источников и "
            f"выбросов вредных (загрязняющих) веществ в атмосферный воздух объекта "
            f"ОНВ {org_short or _v('', 'организация', draft)}"
            + (f", расположенного по адресу: {addr}" if addr else "") + ".")
    d.p("Разработка отчёта проведена во исполнение и в соответствии со следующими "
        "директивными и нормативными документами:")
    for i, b in enumerate(INTRO_BASIS, start=1):
        d.p(f"{i}. {b};")
    d.typical(INTRO_PURPOSE)
    d.typical(INTRO_DEFINITIONS[0])
    d.bullets(INTRO_DEFINITIONS[1:])
    objects = inv.document_objects(ctx)
    if objects:
        if len(objects) == 1:
            d.p("В состав ОНВ входит одна промплощадка:")
            d.p(("площадка строительства: " if build_stage else "площадка: ")
                + f"«{site_title}».")
        else:
            d.p(f"В карточке площадки указано объектов: {len(objects)}. "
                + "; ".join(f"{o.name or 'площадка'} — "
                            f"{_obj_address(ctx) if o is obj else o.address}" for o in objects) + ".")
    elif draft:
        d.p(_req("перечень площадок объекта ОНВ"))
    if build_stage:
        if per["start"]:
            d.p(f"Инвентаризация стационарных источников и выбросов вредных (загрязняющих) "
                f"веществ в атмосферный воздух для рассматриваемого объекта проведена за "
                f"период с {per['start']} и до окончания строительных работ на объекте.")
        elif draft:
            d.p(_req("дата начала периода инвентаризации (начало работ по выписке НВОС / РНС)"))
        if app_order:
            d.p("Приказ о проведении инвентаризации выбросов и назначении должностного "
                "лица, ответственного за проведение инвентаризации выбросов, представлен "
                f"в Приложении {app_order}.")
    elif c.get("date"):
        d.p(f"Инвентаризация стационарных источников и выбросов вредных (загрязняющих) "
            f"веществ в атмосферный воздух для рассматриваемого объекта проведена "
            f"{c['date']}.")
    elif draft:
        d.p(_req("месяц и год проведения инвентаризации"))
    okved_name = ""
    nv = (ctx.extra or {}).get("nvos_extract")
    if isinstance(nv, dict):
        okved_name = str(nv.get("okved_name") or "")
    activity = (f"является {okved_name.lower()}" if okved_name
                else "являются строительные работы")
    if build_stage or okved_name:
        d.p(f"Основным видом деятельности предприятия {activity}.")
    if srcs:
        d.p("Основными процессами, во время которых в атмосферу выделяются загрязняющие "
            f"вещества, являются: {_processes(srcs)}.")
        # срок в скобках — только срок строительства по проекту/вводу
        # (extra.construction); срок по РНС называется своим именем (В13)
        months_txt = (f" ({per['months']} месяцев)" if per["months_src"] == "construction" else
                      f" (срок действия разрешения на строительство — {per['months']} месяцев)"
                      if per["months_src"] == "permit" else "") if per["months"] else ""
        head = (f"На период строительства{months_txt} на объекте по данным проекта определены:"
                if build_stage else "По итогам инвентаризации на объекте определены:")
        d.p(head)
        kinds = (f"{n_unorg} неорганизованных" if not n_org and n_unorg else
                 f"{n_org} организованных и {n_unorg} неорганизованных" if n_org or n_unorg
                 else "")
        if n_untyped:
            # источник без типа — ни в организованных, ни в неорганизованных:
            # документ называет его, а не относит по умолчанию (Х-47)
            nums = ", ".join(s["number"] or "—" for s in srcs if s["org"] is None)
            kinds = "; ".join(x for x in (
                kinds, f"тип {'источника' if n_untyped == 1 else 'источников'} № {nums} "
                       + (_req("организованный / неорганизованный") if draft
                          else "в исходных данных не указан")) if x)
        d.p(f"{year} г.: {len(srcs)} {'стационарных ' if n_org else ''}источников "
            f"загрязнения атмосферного воздуха ({kinds}), выбрасывающих {len(subs)} "
            f"загрязняющих веществ (из них {n_solid} – твердых, {n_gas} – жидких/газообразных).")
    elif draft:
        d.p(_req("источники выбросов — загрузите ООС/НДВ или заполните вкладку ВЫБРОСЫ"))
    if gou:
        d.p(f"Газоочистных установок на предприятии: {len(gou)}.")
    elif has_gou is False:
        d.p("Газоочистных установок на предприятии нет.")
    elif draft:
        d.p(_req(inv.GOU_NEED if has_gou else "есть ли ГОУ"))
    d.p(f"В результате {'строительных работ' if build_stage else 'производственной деятельности'} "
        f"в атмосферу выделяются {len(subs)} ЗВ:")
    d.table(inv.t1_header(ctx), inv.rows_t1(ctx, ru=True, draft=draft),
            totals=inv.totals_t1(ctx, ru=True),
            title="Таблица 1. Полный перечень загрязняющих веществ, выбрасываемых в атмосферу")
    g_tot = sum(r["g_s"] for r in subs)
    t_tot = sum(r["t_year"] for r in subs)
    if subs:
        d.p(f"Выброс загрязняющих веществ в атмосферу составляет {inv.fmt_ru(g_tot, 7)} г/с "
            f"и {inv.fmt_ru(t_tot, 7)} {unit}.")
    d.page_break()

    # ── Раздел 1 ────────────────────────────────────────────────────────
    d.h(f"1. {inv.SECTIONS[0][1]}")
    d.h("1.1. Реквизиты объекта ОНВ", 2)
    extra = ctx.extra if isinstance(ctx.extra, dict) else {}
    szz_text = str(c.get("szz") or (SZZ_SHORT if build_stage else ""))
    resp = inv.responsible(ctx)
    postal = str(extra.get("postal_address") or rq["address"] or "")
    okved = rq["okved"] + (f" {okved_name}" if okved_name and rq["okved"] else "")
    full_name = (f"{rq['name']} ({rq['short_name']})"
                 if rq["name"] and rq["short_name"] and rq["short_name"] != rq["name"]
                 else rq["name"] or rq["short_name"])
    head_row = ": ".join(x for x in (head_pos, _short_fio(head_fio) if head_fio else "") if x)
    d.kv_table([
        ("Наименование организации:", dash(full_name, "полное наименование")),
        ("Юридический адрес:", dash(rq["address"], "юридический адрес")),
        ("Почтовый адрес:", dash(postal, "почтовый адрес")),
        ("Руководитель: должность, ФИО:", dash(head_row if head_fio else "", "руководитель")),
        ("Адрес нахождения ОНВ (фактический адрес):", _v(_obj_address(ctx), "адрес объекта", draft)),
        ("ИНН:", dash(rq["inn"], "ИНН")),
        ("КПП:", "—" if is_ip and not rq["kpp"] else dash(rq["kpp"], "КПП")),
        ("ОГРН:", dash(rq["ogrn"], "ОГРН/ОГРНИП (п. 35 «а» Порядка № 871)")),
        ("ОКПО:", dash(rq["okpo"], "ОКПО")),
        ("ОКТМО (площадки):", dash((obj.oktmo if obj else "") or rq["oktmo"], "ОКТМО площадки")),
        ("ОКВЭД:", dash(okved, "ОКВЭД")),
        ("Наименование производственной площадки (Объекта):", _v(obj.name if obj else "", "наименование объекта", draft)),
        ("Регламентированный размер СЗЗ:", _v(szz_text, "размер СЗЗ (п. 35 «д»)", draft)),
        ("Адрес местонахождения производственной площадки:", _v(_obj_address(ctx), "адрес площадки", draft)),
        ("Основной вид деятельности предприятия:", _v(okved, "основной вид деятельности", draft)),
        # только из базы (inv.responsible: pek.responsible / air_inventory.
        # responsible / руководитель при явном responsible_is_director) — то же
        # лицо, что и в приказе приложения; иначе пусто + gap (ревью № 6)
        ("Должностные лица, ответственные за проведение инвентаризации выбросов:",
         _v(resp, "ответственное лицо (п. 35 «е») — extra.pek.responsible", draft)),
        ("Свидетельство ОНВ:", _v(
            (f"Код объекта, оказывающего негативное воздействие на окружающую среду: {obj.code}"
             + (f" ({obj.category}-я категория негативного воздействия на окружающую среду)" if obj.category else "")
             + (f"; выписка из реестра от {obj.registry_date}" if obj.registry_date else ""))
            if obj and obj.code else "", "код и категория объекта НВОС", draft)),
        # только по данным (ЗБ-31): перечень — как записан; «Отсутствуют» — при
        # явном tenants=false; нет данных — прочерк / «[требуется]» + gap
        ("Арендаторы:", tenants["text"] or ("Отсутствуют" if tenants["absent"]
                                            else dash("", inv.TENANTS_NEED))),
    ])
    d.h("1.2. Краткое описание видов деятельности на объекте ОНВ", 2)
    if show["1.2.1"]:
        d.h("1.2.1. Краткая характеристика технологии производства и технологического оборудования объекта ОНВ", 2)
        if obj and build_stage:
            d.p(f"Рассматриваемая площадка расположена по адресу: {_obj_address(ctx)}."
                + (f" Общая площадь участка: {extra.get('site_area_m2') or (extra.get('permit_extract') or {}).get('area_m2')} кв. м."
                   if (extra.get('site_area_m2') or (extra.get('permit_extract') or {}).get('area_m2')) else ""))
        if c.get("production"):
            for para in str(c["production"]).split("\n"):
                if para.strip():
                    d.p(para.strip())
        elif build_stage:
            d.p(f"Основным видом деятельности предприятия {activity}.")
            if srcs:
                d.p("Основными процессами, во время которых в атмосферу выделяются загрязняющие "
                    f"вещества, являются: {_processes(srcs)}.")
            # срок и даты — из согласованных данных (В13: не «8 месяцев (с
            # 02.03.2026)» из срока РНС и даты выписки)
            for line in inv.construction_period_text(ctx):
                d.p(line)
            if draft:
                d.p(_req("этапы работ по ПОС/календарному плану с месяцами и описание "
                         "технологии по этапам (п. 35 «б» Порядка № 871)"))
        elif draft:
            d.p(_req("описание технологии производства, оборудования, режима работы, численности, "
                     "объёмов выпуска (п. 35 «б» Порядка № 871); источник — раздел ООС/ПМООС, "
                     "технологический регламент"))
        # арендаторы — только по данным (ЗБ-31): без них чистовик ничего не
        # утверждает (раньше «… отсутствуют» из умолчания, а перечень печатался
        # строчными буквами: «ооо «ромашка»»)
        if tenants["text"]:
            d.p("Арендаторы и субарендаторы на территории объекта: "
                f"{tenants['text'].rstrip('. ')}.")
        elif tenants["absent"]:
            d.p("Арендаторы и субарендаторы на территории объекта отсутствуют.")
        elif draft:
            d.p(_req(inv.TENANTS_NEED))
        if inv.rows_machinery(ctx):
            d.p("Для выполнения работ на объекте задействованы машины, механизмы и "
                "оборудование, являющиеся источниками загрязнения атмосферы:")
            _machinery_block(d, ctx, "2.1", with_izav=True)
        elif inv.undetermined_machinery(ctx):
            # техники-источника нет, а признак части техники не определён —
            # констатация о составе исходных данных, не молчание (ПЛ-22)
            for line in inv.machinery_note(ctx, draft=draft):
                d.p(line)
        if srcs and build_stage:
            d.p("С учётом основных технологических этапов выделяются следующие источники "
                "загрязнения атмосферы:")
            d.p(f"{len(srcs)} {'неорганизованных ' if n_unorg == len(srcs) else ''}источников загрязнения "
                f"атмосферного воздуха, выбрасывающих {len(subs)} загрязняющих веществ "
                f"(из них {n_solid} – твердых, {n_gas} – жидких/газообразных).")
    if show["1.2.2"]:
        d.h("1.2.2. Сведения о сырье, материалах, топливе и выпускаемой продукции", 2)
        d.p(_v(c.get("materials"), "перечень сырья, материалов, топлива с годовым расходом "
                                   "и выпускаемая продукция", draft))
    if show["1.2.3"]:
        d.h("1.2.3. Сведения о количестве, характеристиках и эффективности ГОУ", 2)
        for t in GOU_DEFINITION:
            d.typical(t)
        if gou:
            for g in gou:
                # эффективность — по единым ключам (refdata.gou_efficiency: eff_design/
                # kpd_design/eff_project, eff_actual/kpd_actual/kpd/eff_fact — В8);
                # нет ни одной — в черновике «[требуется]», в чистовике без
                # «эффективность очистки  %.» (gap)
                eff = refdata.gou_efficiency(g)
                parts = ([f"проектная {eff['design']} %"] if eff["design"] else []) + \
                        ([f"фактическая {eff['actual']} %"] if eff["actual"] else [])
                tail = (f", эффективность очистки: {', '.join(parts)}." if parts else
                        f", эффективность очистки {_req('проектная и фактическая, %')}." if draft else ".")
                d.p(f"– {g.get('name') or _v('', 'тип, марка ГОУ', draft)}: ИЗАВ № {g.get('izav', '—')}{tail}")
        elif has_gou is False:
            d.p("Установок очистки газа (ГОУ) на предприятии нет.")
        elif has_gou:
            # база утверждает «ГОУ есть», описания нет: ни «нет», ни молчания —
            # констатация о составе исходных данных + gap (ревью волны 2 № 1)
            d.p(_req(inv.GOU_NEED) if draft else inv.GOU_NOT_GIVEN)
        elif draft:
            d.p(_req("сведения о ГОУ: наличие, тип, марка, № в реестре, КПД проектный и фактический"))
    # 1.2.4 и 1.3 — только по данным (В7): текст из базы; false — формулировка
    # эталона («ранее не разрабатывались», «проводится впервые»); нет данных —
    # нейтральная констатация о составе исходных данных + gap
    d.h("1.2.4. Мероприятия по охране атмосферного воздуха", 2)
    measures = c.get("measures")
    if isinstance(measures, str) and measures.strip() and \
            measures.strip().lower() not in ("нет", "не разрабатывались", "false"):
        d.p(measures.strip())
    elif measures is False or (isinstance(measures, str) and measures.strip()):
        d.p("Мероприятия по охране атмосферного воздуха ранее не разрабатывались.")
    else:
        d.p(_req("мероприятия по охране атмосферного воздуха — extra.air_inventory.measures "
                 "(текст либо false, если ранее не разрабатывались)") if draft else
            "Сведения о ранее разработанных мероприятиях по охране атмосферного воздуха в "
            "исходных данных не представлены.")
    d.h("1.3. Сведения о результатах предыдущей инвентаризации", 2)
    previous = c.get("previous")
    if isinstance(previous, str) and previous.strip() and \
            previous.strip().lower() not in ("нет", "впервые", "не проводилась", "false"):
        d.p(previous.strip())
    elif previous is False or (isinstance(previous, str) and previous.strip()):
        d.p("Инвентаризация стационарных источников и выбросов вредных (загрязняющих) "
            "веществ в атмосферный воздух для объекта НВОС "
            + ("строительная площадка " if build_stage else "") + str(org_short or "")
            + (f" «{site_title}»" if site_title else "") + " проводится впервые.")
    else:
        d.p(_req("сведения о предыдущей инвентаризации — extra.air_inventory.previous "
                 "(текст либо false, если инвентаризация проводится впервые)") if draft else
            "Сведения о результатах предыдущей инвентаризации выбросов в исходных данных "
            "не представлены.")
    if show["1.4"]:
        d.h("1.4. Краткая характеристика прилегающей к объекту ОНВ местности", 2)
        d.p(_v(c.get("surroundings"), "характер местности (селитебная/промышленная зона), соседние "
                                      "участки по сторонам света, расстояние до ближайшей жилой "
                                      "застройки и зон с особыми условиями (п. 35 «г» Порядка № 871)",
               draft))
    if show["1.5"]:
        d.h("1.5. Размеры и границы санитарно-защитной зоны объекта ОНВ", 2)
        d.p(_v(c.get("szz"), "класс по СанПиН 2.2.1/2.1.1.1200-03, ориентировочный размер СЗЗ, "
                             "реквизиты решения об установлении СЗЗ (п. 35 «д»)", draft,
               typical=SZZ_CONSTRUCTION if build_stage else ""))
    d.page_break()

    # ── Раздел 2 ────────────────────────────────────────────────────────
    d.h(f"2. {inv.SECTIONS[1][1]}")
    d.p("При проведении инвентаризации выбросов проведены следующие работы:")
    d.bullets(WORKS_DONE)
    d.p("При инвентаризации использовались следующие нормативно-методические документы:")
    d.bullets(INTRO_BASIS[:2] + INTRO_BASIS[3:5] + INTRO_BASIS[6:7] + INTRO_BASIS[8:])
    d.typical(CALC_METHODS_WHEN)
    d.bullets(CALC_METHODS_CASES)
    for t in CALC_METHODS_NOTE:
        d.typical(t)
    methods = list(c.get("methods") or [])
    if not methods:
        seen = set()
        for s in srcs:
            m = inv.method_for(s, build_stage)
            if m and m not in seen:
                seen.add(m)
                methods.append(m)
    if methods:
        d.p("Перечень использованных методик расчётного определения выбросов:")
        d.bullets([str(m) for m in methods])
    elif draft:
        d.p(_req("перечень методик расчёта по источникам из распоряжения № 35-р"))
    if progs:
        # сертификаты программ — своё приложение (certs), не копия аттестата
        # лаборатории (lab_attest): ревью волны 2 A3 № 3
        d.p("Расчёт выбросов выполнен с использованием программ: " + "; ".join(progs) + "."
            + (f" Сертификаты соответствия программ — Приложение {refs['certs']}."
               if refs.get("certs") else ""))
    measured = [s["number"] for s in srcs if s["measured"]]
    d.p("Инвентаризация проведена "
        + ("расчётным и инструментальным методом." if measured else "расчётным методом."))
    if c.get("measurement_methods"):
        d.p("Методики выполнения измерений:")
        d.bullets([str(m) for m in c["measurement_methods"]])
    d.page_break()

    # ── Раздел 3 ────────────────────────────────────────────────────────
    d.h(f"3. {inv.SECTIONS[2][1]}")
    d.typical(MAP_REQUIREMENTS[0])
    d.bullets(MAP_REQUIREMENTS[1:])
    d.typical(f"Для объектов ОНВ, на которых функционирует {len(srcs) or '…'} ИЗАВ, при "
              "необходимости также составляется ситуационный план, схематично отображающий "
              "положение объекта ОНВ (п. 16 Порядка).")
    if c.get("map"):
        d.p(f"Схема расположения ИЗАВ представлена: {c['map']} "
            f"({inv.APP_REF['map'][build_stage]}).")
    elif build_stage:
        d.p(f"Схема расположения ИЗАВ представлена в {inv.APP_REF['map'][True]} — "
            "стройгенплан с нанесёнными источниками выбросов.")
    elif draft:
        d.p(_req("карта-схема территории объекта ОНВ с ИЗАВ, СЗЗ и жилой застройкой — "
                 "вложите файл и укажите путь в air_inventory.map (п. 37 Порядка)"))
    d.page_break()

    # ── Раздел 4 ────────────────────────────────────────────────────────
    d.h(f"4. {inv.SECTIONS[3][1]}")
    d.h("4.1. Источники выделения загрязняющих веществ", 2)
    if c.get("emitters_text"):
        d.p(str(c["emitters_text"]))
    elif srcs:
        d.p("Основными процессами и источниками выделения загрязняющих веществ на объекте "
            + ("будут:" if build_stage else "являются:"))
        d.bullets([s["name"] or f"ИЗАВ № {s['number']}" for s in srcs])
    elif draft:
        d.p(_req("описание источников выделения по цехам/участкам"))
    d.section(landscape=True)         # табл. 4.1.1 (18 граф) и 4.2.1 (26) — альбомные (В13)
    d.table(inv.T31_HEADER, inv.rows_t31(ctx, ru=True, draft=draft),
            title="Таблица № 4.1.1 Источники выделения загрязняющих веществ", font_pt=7)
    d.h("4.2. Источники выбросов загрязняющих веществ", 2)
    for s in srcs:
        d.p(f"ИЗА №{s['number'] or '—'} – {s['name'] or _v('', 'наименование', draft)}")
        # тип — только определённый (Х-47): у источника без типа чистовик его не
        # называет (раньше — «Организованный источник» по умолчанию)
        kind_text = ("Организованный источник. " if s["org"] is True else
                     "Неорганизованный источник. " if s["org"] is False else
                     _req("тип источника — организованный или неорганизованный") + " " if draft
                     else "")
        d.p(f"{kind_text}В атмосферный воздух выделяются: "
            f"{', '.join(p['name'] or p['code'] for p in s['pollutants']) or _v('', 'вещества', draft)}."
            # параметры — как записаны, но с запятой и без экспоненты (ПЛ-226:
            # float из разбора печатался «5e-05», «0.15»)
            + (f" Высота выброса — {_raw(s['height'])} м, диаметр — {_raw(s['diameter'])} м. "
               f"Скорость выхода ГВС {_raw(s['speed'])} м/с, объём ГВС — {_raw(s['volume'])} м³/с."
               if s["org"] is not False and s["height"] and s["diameter"] and s["speed"] and s["volume"]
               else ""))
    d.p("Все источники выбросов загрязняющих веществ для рассматриваемой "
        f"{'строительной площадки' if build_stage else 'промплощадки'} представлены в таблице 4.2.1.")
    # «Тип ИЗАВ» (графа 2) — кодом, как в эталоне; расшифровка — под таблицей;
    # там же — пояснение, когда несколько площадных ИЗАВ заданы одним общим
    # прямоугольником (ЗБ-26: одинаковые координаты и ширина без пояснения
    # читаются как ошибка)
    d.table(inv.T32_HEADER, inv.rows_t32(ctx, ru=True, draft=draft, groups=True),
            title="Таблица № 4.2.1 Источники выбросов загрязняющих веществ", font_pt=6,
            note=[inv.izav_type_legend(srcs)] + inv.shared_geometry_notes(srcs))
    d.section(landscape=False)
    if show["4.3"]:
        d.h("4.3. Результаты обследования ГОУ и условий их эксплуатации", 2)
        if t36:
            d.table(inv.T36_HEADER, t36,
                    title="Таблица № 4.3.1 Результаты обследования ГОУ и условий их эксплуатации",
                    font_pt=7)
        elif has_gou is False:
            d.p("Таблица № 4.3.1 Результаты обследования ГОУ и условий их эксплуатации", bold=True)
            d.p("Газоочистные установки (ГОУ) отсутствуют.")
        elif has_gou:
            d.p("Таблица № 4.3.1 Результаты обследования ГОУ и условий их эксплуатации", bold=True)
            d.p(_req(inv.GOU_NEED) if draft else inv.GOU_NOT_GIVEN)
        elif draft:
            d.p(_req("сведения о ГОУ для табл. 4.3.1 или air_inventory.has_gou=false"))
    d.h("4.4. Суммарные выбросы по объекту ОНВ", 2)
    if mism:
        # две несовместимые таблицы в одном отчёте не печатаем (объект А,
        # топ-15 № 8): заголовок таблицы с пометкой, причина и что сделать —
        # в теле черновика (М3), а не только в gaps
        reason = inv.MISMATCH_NOTE + " (" + ", ".join(m["code"] for m in mism) + ")"
        d.p("Таблица № 4.4.1 Суммарные выбросы ЗВ в атмосферный воздух "
            f"({unit}), их очистка и утилизация (в целом по объекту ОНВ) — не выпущена", bold=True)
        d.p(f"[ЧЕРНОВИК: таблица 4.4.1 не выпущена — {reason}: "
            + "; ".join(f"{m['code']} — по источникам {inv.fmt_ru(m['t_src'])} {unit}, во вкладке "
                        f"ВЫБРОСЫ {inv.fmt_ru(m['t_base'])} {unit}" for m in mism)
            + ". Приведите вкладку ВЫБРОСЫ к сумме по источникам отчётной стадии (ОЧИСТКА "
              "базы пересчитывает массы от источников) или исправьте источники, затем "
              "сформируйте отчёт заново]")
    else:
        rows37, tot37 = inv.rows_t37(ctx, ru=True)
        d.table(inv.T37_HEADER, rows37, totals=tot37,
                title="Таблица № 4.4.1 Суммарные выбросы ЗВ в атмосферный воздух "
                      f"({unit}), их очистка и утилизация (в целом по объекту ОНВ)", font_pt=7)
    if c.get("mobile"):
        d.table(inv.T38_HEADER, [[str(x) for x in r] for r in c["mobile"]],
                title="Таблица № 4.5.1 (табл. 3.8 Порядка) Выбросы от передвижных ИЗАВ", font_pt=7)
    d.page_break()

    # ── Раздел 5 ────────────────────────────────────────────────────────
    d.h(f"5. {inv.SECTIONS[4][1]}")
    d.p(f"Результаты расчета выбросов ЗВ (расчетный метод) представлены в Приложении {app_calc}.")
    by_method: dict[str, list[str]] = {}
    for s in srcs:
        m = inv.method_for(s, build_stage)
        if m and not s["measured"]:
            by_method.setdefault(m, []).append(s["number"])
    for m, nums in by_method.items():
        d.p(f"Расчёт выбросов от источников № {', '.join(nums)} выполнен в соответствии с «{m}».")
    if not by_method and draft:
        d.p(_req("по каждому расчётному источнику — методика из перечня № 35-р и исходные "
                 "данные (расход топлива/сырья, время работы)"))
    if build_stage and inv.rows_machinery(ctx):
        d.p("Расчет выбросов загрязняющих веществ производился согласно данным о "
            "потребности в основных строительных машинах и механизмах.")
        d.p("Потребность в основных строительных машинах и механизмах определена на "
            "основании физических объёмов работ и эксплуатационной производительности "
            "машин и приведена в таблице 5.1.")
        _machinery_block(d, ctx, "5.1", with_izav=False)
    if c.get("calc_text"):
        d.p(str(c["calc_text"]))
    d.page_break()

    # ── Раздел 6 ────────────────────────────────────────────────────────
    d.h(f"6. {inv.SECTIONS[5][1]}")
    if measured:
        # ссылки — по фактическому перечню приложений: протоколы (у стройки
        # такого приложения нет) и копия аттестата лаборатории (lab_attest, не
        # сертификаты программ; ревью волны 2 A3 № 3); нет приложения — нет ссылки
        links = ([f"протоколы измерений — Приложение {refs['protocols']}"]
                 if refs.get("protocols") else []) + \
                ([f"аттестат аккредитации лаборатории — Приложение {refs['lab_attest']}"]
                 if refs.get("lab_attest") else [])
        tail = ", ".join(links)
        d.p(f"Инструментальные измерения показателей выбросов загрязняющих веществ "
            f"выполнены для источников № {', '.join(measured)}."
            + (f" {tail[0].upper()}{tail[1:]}." if tail else ""))
        d.table(inv.T21_HEADER, inv.rows_t21(ctx, draft=draft), title=inv.T21_TITLE, font_pt=6)
    else:
        d.p("Инструментальные измерения показателей выбросов загрязняющих веществ для "
            "рассматриваемого объекта не проводились.")
    d.page_break()

    # ── Раздел 7 ────────────────────────────────────────────────────────
    d.h(f"7. {inv.SECTIONS[6][1]}")
    # без нестационарности — таблицы с одной шапкой, констатация «отсутствует»
    # подписью под таблицей, как в эталоне (СР-ИНВ № 25, В13)
    ns = inv.nonstationary_rows(ctx)
    notes = inv.nonstationary_notes(ctx)
    for key, header, title in (("11", inv.T11_HEADER, inv.T11_TITLE), ("12", inv.T12_HEADER, inv.T12_TITLE),
                               ("13", inv.T13_HEADER, inv.T13_TITLE)):
        d.table(header, [] if notes.get(key) else ns[key],
                title=f"Таблица 7.{key[1]} – " + title.split(". ", 1)[1], font_pt=7,
                note=notes.get(key, ""))

    # ── Аттестат лаборатории (п. 10 приложения 4) ──────────────────────
    d.h(inv.LAB_SECTION)
    labs = inv.labs(ctx)
    if measured and labs:
        for l in labs:
            d.p(f"Привлечена аккредитованная лаборатория {l.get('name', '')}"
                + (f" (аттестат аккредитации {l['attestation']})" if l.get("attestation") else "")
                # номер — копии аттестата лаборатории (lab_attest), не сертификатов
                # программ (ревью волны 2 A3 № 3)
                + (f"; копия аттестата — Приложение {refs['lab_attest']}." if refs.get("lab_attest") else "."))
    elif measured:
        # измерения были, лаборатория не записана: чистовик не утверждает «не
        # привлекались» — констатация о составе исходных данных + gap
        d.p(_req("лаборатория, выполнившая измерения, и реквизиты аттестата аккредитации") if draft else
            "Сведения о привлечённой аккредитованной лаборатории (наименование, аттестат "
            "аккредитации) в исходных данных не представлены.")
    else:
        d.p("Аналитические лаборатории не привлекались.")
    d.page_break()

    # ── Приложения ─────────────────────────────────────────────────────
    d.h("ПРИЛОЖЕНИЯ")
    for a in appendices:
        d.p(a + (f" — {_req('вложить')}" if draft and not (app_order and a.startswith(f"Приложение {app_order}.")) else ""))
    if app_order:
        d.page_break()
        d.p(f"ПРИЛОЖЕНИЕ №{app_order}", bold=True, center=True)
        _order_body(d, ctx, draft)
    if draft:
        problems = inv.gaps(ctx)
        if problems:
            d.page_break()
            d.h("Чего не хватает для полного отчёта (служебный лист, удалить перед выдачей)", 2)
            for t in problems:
                d.p(f"– {t}")
    return d.save(out_path)


# ── приказ о проведении инвентаризации (приложение 3; образец — приказ эталона) ──

def order_fields(ctx: ReportContext) -> dict:
    """Реквизиты приказа: номер/дата (extra.air_inventory.order_no/order_date —
    не выдумываются), город, ответственный, срок проведения."""
    c = inv.cfg(ctx)
    per = inv.construction_period(ctx)
    if inv.is_construction(ctx):
        term = (f"с {per['start']} и до окончания строительных работ на объекте"
                if per["start"] else "")
    else:
        term = str(c.get("order_period") or "")
    return {"no": str(c.get("order_no") or ""), "date": str(c.get("order_date") or ""),
            "city": _city(ctx), "responsible": inv.responsible(ctx), "term": term}


def _order_body(d: _Doc, ctx: ReportContext, draft: bool) -> None:
    """Текст приказа (структура — приказ № N из эталона стройплощадки,
    объект А: бланк организации, дата и город, заголовок, преамбула,
    «ПРИКАЗЫВАЮ», ответственный, обязанности, срок, подпись, ознакомление)."""
    org = ctx.organization
    f = order_fields(ctx)
    build_stage = inv.is_construction(ctx)
    # бланк — только подтверждённые реквизиты (К1: чужой КПП/ОГРН/e-mail из
    # документа другого лица на бланк не идут); подписант — по данным (В4)
    rq = inv.requisite_view(ctx)
    is_ip = bool(getattr(org, "is_individual", False))
    d.p((rq["name"] or rq["short_name"] or "").upper(), bold=True, center=True)
    reqs = [f"ИНН {rq['inn']}" if rq["inn"] else "", f"КПП {rq['kpp']}" if rq["kpp"] else ""]
    if any(reqs):
        d.p("/".join(x for x in reqs if x), center=True)
    if rq["ogrn"]:
        d.p(f"{'ОГРНИП' if is_ip else 'ОГРН'} {rq['ogrn']}", center=True)
    if rq["address"]:
        d.p(rq["address"], center=True)
    if rq["email"]:
        d.p(f"e-mail: {rq['email']}", center=True)
    d.p()
    d.p(f"ПРИКАЗ № {f['no'] or '______'}", bold=True, center=True)
    d.p(f"{f['date'] or '«___» __________ 20__ г.'}" + "          " + (f"г. {f['city']}" if f["city"] else ""))
    d.p(ORDER_TITLE, bold=True)
    d.p(ORDER_PREAMBLE)
    d.p("ПРИКАЗЫВАЮ:", bold=True)
    site = _site_title(ctx)
    where = (f"на объекте капитального строительства «{site}»" if build_stage and site
             else f"на объекте ОНВ «{site}»" if site else "")
    resp = f["responsible"] or _v("", "ФИО ответственного за проведение инвентаризации (ответственный "
                                      "эколог по договору или приказу — вкладка ЗАГРУЗКА)", draft) \
        or "________________"
    # «Иванов И.И.» + точка предложения → без «И.И..»
    d.p(f"1. Назначить лицом, ответственным за проведение инвентаризации выбросов "
        f"{where + ' ' if where else ''}{resp.rstrip('.')}.")
    d.p("2. Ответственному лицу обеспечить проведение инвентаризации выбросов согласно "
        "установленному настоящим приказом сроку и в соответствии с действующим "
        "природоохранным законодательством Российской Федерации.")
    d.p(f"3. Сроки проведения инвентаризации выбросов: "
        f"{f['term'] or _v('', 'срок проведения инвентаризации (период по приказу — ' + inv.INV_DATA_WORDS + ')', draft) or 'с «___» ________ по «___» ________ 20__ г.'}.")
    # пункта «Контроль … оставляю за собой» в приказе эталона нет — не выдумываем
    d.p()
    sg = inv.grif_signer(ctx)
    if sg["approver"]:
        # приказ подписывает подписант филиала / подразделения (extra.approver)
        d.p(f"{' '.join(sg['lines'])}   ____________   {sg['fio'] or '________________'}".strip())
    else:
        signer = " ".join(x for x in (rq["head_title"], "" if is_ip else (rq["short_name"] or rq["name"]))
                          if x)
        d.p(f"{signer}   ____________   "
            f"{_short_fio(rq['head_fio']) if rq['head_fio'] else '________________'}")
    d.p()
    d.p(f"С приказом ознакомлен: ____________   {f['responsible'] or ''}")


def build_order(ctx: ReportContext, out_path: str | Path, draft: bool = False) -> Path:
    """Приказ о проведении инвентаризации выбросов — отдельный .docx
    (приложение 3 отчёта стройплощадки; у действующего предприятия — просто
    документ рядом с отчётом)."""
    d = _Doc(draft)
    _order_body(d, ctx, draft)
    return d.save(Path(out_path))
