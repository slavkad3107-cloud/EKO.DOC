"""Сборка томов НДВ / НДС / СЗЗ.

Идея автоматизации: сам расчёт рассеивания делает специализированное ПО
(«Эколог»/УПРЗА «Эколог», «Эколог-Шум» для физфакторов) — его ЭкоДок не
заменяет. Но ~70% объёма тома — это типовой текст и таблицы, которые собираются
автоматически:

  • титул, аннотация, сведения о предприятии, разделы-обоснования, выводы —
    генерируются из ReportContext по шаблону;
  • таблицы параметров источников и результаты рассеивания — ИМПОРТИРУЮТСЯ из
    выгрузки «Эколога» (Excel/RTF) одной функцией ingest_*;
  • протоколы КХА/биотестирования и карты изолиний — подгружаются как исходники
    и попадают в приложения (parsers.text_extract уже умеет их читать).

Так инвентаризация источников и реквизиты вводятся ОДИН раз (в ЭкоДок),
выгружаются для «Эколога», а его результаты возвращаются и вшиваются в готовый
том без ручного переписывания таблиц.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ecodoc.core.models import ReportContext
from ecodoc.core.sanitize_records import org_display


@dataclass
class VolumeSources:
    """Исходники, приходящие извне ЭкоДок."""

    sources_table: list[list] = field(default_factory=list)
    sources_header: list[str] = field(default_factory=list)

    dispersion_table: list[list] = field(default_factory=list)
    dispersion_header: list[str] = field(default_factory=list)

    points_table: list[list] = field(default_factory=list)
    points_header: list[str] = field(default_factory=list)

    contrib_table: list[list] = field(default_factory=list)
    contrib_header: list[str] = field(default_factory=list)

    appendices: list[str] = field(default_factory=list)

    nds_inputs: list[tuple[str, list[str], list[list]]] = field(default_factory=list)





_SHEET_KINDS = (
    ("points", ("расчетн", "точк")),
    ("contrib", ("вклад",)),
    ("sources", ("источник",)),
    ("dispersion", ("концентрац",)),
    ("dispersion", ("результат",)),
)

_CONC_WORDS = ("без фона", "без учета фона", "с фоном", "с учетом фона", "пдк",
               "концентрац", "cмакс", "смакс", "cmax", "сmax")


_AXIS_RX = {"x": re.compile(r"(?<![a-zа-я])[xх]\d?(?![a-zа-я0-9])"),
            "y": re.compile(r"(?<![a-zа-я])[yу]\d?(?![a-zа-я0-9])")}


_SOURCE_PARAM_WORDS = ("диаметр", "скорост", "температур", "объем", "изав", "ширин", "гвс")
_AXIS2_RX = re.compile(r"(?<![a-zа-я])[xхyу]2(?![a-zа-я0-9])")


def _low(value) -> str:
    return str(value or "").lower().replace("ё", "е")


def _sheet_kind(title: str, header: list[str]) -> str | None:
    """Тип листа выгрузки «Эколога» по названию и шапке.

    «Расчётные точки» (перечень точек — таблица 3.4) — только лист без граф
    концентраций и вещества, у которого есть графы X и Y либо так назван сам
    лист. Графа «Расчетная точка» есть и в длинной выгрузке результатов
    («Код, Вещество, Расчетная точка, Критерий, Без учета фона…, С учетом
    фона…»): раньше такой лист уходил в «точки» по словам шапки — результаты в
    том не попадали, таблица 3.4 заполнялась их строками, том оставался
    черновиком «выгрузка не загружена» (ревизия ЗБ-42). Лист с графой точки
    и графой концентрации — результаты, как бы он ни назывался («Лист1»).

    ПЛ-19 (P4-41, Х-84 п. 5): лист с графами X и Y без граф концентрации и
    вещества — перечень точек при любом названии («Точки», «РТ», «Лист1»):
    раньше без слова «расчётные» он не распознавался, уходил в слот
    результатов рассеивания, и том выходил чистовиком с перечнем точек под
    заголовком таблицы 3.5. Листы источников и вкладов узнаются по названию
    раньше (у них тоже бывают координаты)."""
    name = _low(title)
    head = [_low(h) for h in header]
    text = name + " " + " ".join(head)
    conc = any(w in h for h in head for w in _CONC_WORDS)
    substance = any("веществ" in h for h in head)
    xy = all(any(rx.search(h) for h in head) for rx in _AXIS_RX.values())
    named_points = "расчетн" in name and "точк" in name
    source_like = (any(w in h for h in head for w in _SOURCE_PARAM_WORDS)
                   or any(_AXIS2_RX.search(h) for h in head))
    points_by_head = xy and not conc and not substance and not source_like
    for kind, words in _SHEET_KINDS:
        if not all(w in text for w in words):
            continue
        if kind == "points" and (conc or substance or not (xy or named_points)):
            continue
        if kind == "dispersion" and points_by_head:
            return "points"
        return kind
    if conc and any("точк" in h or re.fullmatch(r"рт\b.*", h) for h in head):
        return "dispersion"
    if points_by_head:
        return "points"
    return None


def looks_like_results(header: list[str]) -> bool:
    """Шапка похожа на результаты расчёта рассеивания: есть графа кода /
    вещества и графа концентрации (слова — ndv_project.is_results_header)."""
    from ecodoc.development import ndv_project
    return ndv_project.is_results_header(header)


def ingest_ecolog_workbook(path: str | Path, src: "VolumeSources",
                           default: str = "dispersion", *, water: bool = False) -> list[str]:
    """Разобрать многолистовую книгу «Эколога» по типам листов в VolumeSources.

    Почему: результаты рассеивания «Эколог» выгружает одной книгой — точки,
    вклады, концентрации на разных листах. Лист, тип которого не распознан,
    идёт в `default`, если этот слот ещё пуст. Возвращает заметки по листам.

    ПЛ-19 (P4-41): в слот результатов рассеивания (default="dispersion")
    нераспознанный лист идёт, только если его шапка похожа на результаты
    (графа кода / вещества и графа концентрации — looks_like_results); иначе
    заметка «тип не распознан (нет граф вещества и концентрации) — не
    использован», слот пуст, том НДВ «по умолчанию» — черновик. Слоты
    sources / points / contrib (отдельные файлы) — как раньше.
    """
    from openpyxl import load_workbook

    notes = []
    wb = load_workbook(path, data_only=True)
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        header = [str(c) if c is not None else "" for c in rows[0]]
        body = [[("" if c is None else c) for c in r] for r in rows[1:]
                if any(c not in (None, "") for c in r)]
        if water:

            body = [[("" if c is None else c) for c in r] for r in rows[1:]]
            src.nds_inputs.append((f"{Path(path).name} · {ws.title}", header, body))
            notes.append(f"лист «{ws.title}» передан на проверку данных выпуска")
            continue
        kind = _sheet_kind(ws.title, header)
        if kind is None:
            if getattr(src, default + "_table"):
                notes.append(f"лист «{ws.title}»: тип не распознан, пропущен")
                continue
            if default == "dispersion" and not looks_like_results(header):
                notes.append(f"лист «{ws.title}»: тип не распознан (нет граф вещества и "
                             "концентрации) — не использован")
                continue
            kind = default
        setattr(src, kind + "_header", header)
        setattr(src, kind + "_table", body)
        notes.append(f"лист «{ws.title}» → {kind}: строк {len(body)}")
    return notes


def ingest_excel(path: str | Path, sheet: str | None = None,
                 header_row: int = 1) -> tuple[list[str], list[list]]:
    """Прочитать выгрузку «Эколога» (Excel) в (заголовок, строки).

    «Эколог» умеет экспортировать таблицы источников и результаты в Excel —
    эта функция превращает их в данные для тома.
    """
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return [], []
    header = [str(c) if c is not None else "" for c in rows[header_row - 1]]
    body = [[("" if c is None else c) for c in r] for r in rows[header_row:]]
    return header, body


def collect_appendices(paths: list[str | Path]) -> list[str]:
    """Зафиксировать приложения-исходники (КХА, биотестирование, карты).

    Извлечение текста — через parsers.text_extract (для проверки/реестра);
    в том они идут как приложения по списку.
    """
    return [str(Path(p).name) for p in paths]


_TYPES = {
    "ndv": ("ТОМ НОРМАТИВОВ ДОПУСТИМЫХ ВЫБРОСОВ (НДВ)",
            "выбросов загрязняющих веществ в атмосферный воздух"),
    "nds": ("ТОМ НОРМАТИВОВ ДОПУСТИМЫХ СБРОСОВ (НДС)",
            "сбросов загрязняющих веществ в водные объекты"),
    "szz": ("ПРОЕКТ САНИТАРНО-ЗАЩИТНОЙ ЗОНЫ (СЗЗ)",
            "обоснования размера санитарно-защитной зоны"),
}








KARKAS_REASON = "каркас: содержательный том не формируется"
_KARKAS = {


    "nds": {
        "label": "НДС",
        "aim": "в целях установления нормативов допустимых сбросов загрязняющих веществ "
               "в водные объекты",
        "annotation": "[требуется: сведения о расчёте нормативов допустимых сбросов "
                      "(методика, исходные данные, программа) — расчёт программой не выполняется]",
        "h3": "3. Характеристика выпусков сточных вод",
        "e3": "[требуется: сведения о выпусках сточных вод]",
        "h4": "4. Результаты расчёта нормативов допустимых сбросов",
        "e4": "[требуется: результаты расчёта нормативов допустимых сбросов по выпускам]",
        "h5": "5. Предлагаемые нормативы допустимых сбросов",
        "e5": "[требуется: предлагаемые нормативы допустимых сбросов по выпускам и веществам "
              "с обоснованием]",
        "e7": "[требуется: выводы по результатам расчёта нормативов допустимых сбросов]",
        "e_app": "[требуется: протоколы КХА сточных и природных вод, исходные данные расчёта]",
    },
    "szz": {
        "label": "проект СЗЗ",
        "aim": "в целях обоснования размера санитарно-защитной зоны",
        "annotation": "[требуется: сведения о расчётах рассеивания загрязняющих веществ и "
                      "уровней физического воздействия, обосновывающих размер санитарно-защитной "
                      "зоны, — расчёты программой не выполняются]",
        "h3": "3. Характеристика источников воздействия",
        "e3": "[требуется: таблица источников выбросов (инвентаризация или выгрузка УПРЗА)]",
        "h4": "4. Результаты расчётов рассеивания и уровней физического воздействия",
        "e4": "[требуется: результаты расчётов рассеивания и физических факторов на границе "
              "санитарно-защитной зоны и в жилой зоне]",
        "h5": "5. Предлагаемый размер санитарно-защитной зоны",
        "e5": "[требуется: предлагаемый размер санитарно-защитной зоны и его обоснование]",
        "e7": "[требуется: выводы по результатам расчётов, обосновывающих размер "
              "санитарно-защитной зоны]",
        "e_app": "[требуется: протоколы измерений, карты изолиний, расчёты физических факторов]",
    },
}


def karkas_mark(vtype: str) -> str:
    """Первая строка каркаса НДС / СЗЗ (служебная пометка черновика, ПЛ-17)."""
    label = _KARKAS.get(vtype, {}).get("label", vtype)
    return (f"ЧЕРНОВИК — каркас: содержательный том {label} программой не формируется; "
            "ниже — только реквизиты и загруженные таблицы")


def gaps(vtype: str, ctx: ReportContext, src: VolumeSources | None = None) -> list[str]:
    """Чего не хватает тому. Для НДВ — полный перечень по Методике № 581."""
    if vtype == "ndv":
        from ecodoc.development import ndv_project
        return ndv_project.gaps(ctx, _ndv_inputs(src or VolumeSources()))
    if vtype == "nds":
        from . import nds_source
        return nds_source.prepare(ctx, src)[2]
    out = []
    if not (src and src.sources_table):
        out.append("нет таблицы источников")
    if not (src and src.dispersion_table):
        out.append("нет результатов расчёта/обоснования")
    return out


def _ndv_inputs(src: VolumeSources):
    from ecodoc.development.ndv_project import NdvInputs
    return NdvInputs(sources_header=src.sources_header, sources_table=src.sources_table,
                     dispersion_header=src.dispersion_header,
                     dispersion_table=src.dispersion_table,
                     points_header=src.points_header, points_table=src.points_table,
                     contrib_header=src.contrib_header, contrib_table=src.contrib_table,
                     appendices=list(src.appendices))


def upraza_snapshot(src: VolumeSources, file_name: str | list[str] = "", sha1: str = "",
                    loaded_at: str = "", ctx: ReportContext | None = None) -> dict | None:
    """Блок для extra.ndv.uprza из выгрузки УПРЗА этого вызова (ПЛ-18, P3-19):
    {loaded_at, files, sha1, dispersion_results, calc_points, contrib {header,
    rows}, sources — пары [№ ИЗАВ, код вещества] отчётной стадии ctx на момент
    загрузки}; None — записей результатов нет (выгрузка не разобрана).
    Ключ базы — extra.ndv.uprza (ndv_project.UPRZA_KEY): extra.ndv.upraza уже
    занят сведениями о программе УПРЗА (п. 3.3.1). Без ctx набор источников не
    записывается (sources: None) — устаревание выгрузки тогда не проверяется;
    с ctx без источников — записан пустым, и появление источников делает
    выгрузку устаревшей."""
    from ecodoc.development import ndv_project
    files = [file_name] if isinstance(file_name, str) else list(file_name or [])
    return ndv_project.uprza_block(_ndv_inputs(src), files, ctx=ctx,
                                   loaded_at=loaded_at or None, sha1=sha1 or None)


def store_results(vtype: str, ctx: ReportContext, src: VolumeSources,
                  files: list[str] | None = None, *, loaded_at: str | None = None,
                  sha1: str | None = None) -> dict:
    """Положить результаты расчёта из выгрузки этого вызова в базу (в памяти:
    ctx.extra['ndv']['uprza']; сохраняет базу вызывающий — workspace.
    save_context, не во время приёма). НДВ — ndv_project.store_uprza; НДС и
    СЗЗ (каркасы) — ничего. Ответ: {saved, records, substances, points, note}."""
    if vtype != "ndv":
        return {"saved": False, "records": 0, "substances": 0, "points": 0,
                "note": "результаты расчёта каркаса НДС / СЗЗ в базу не записываются"}
    from ecodoc.development import ndv_project
    return ndv_project.store_uprza(ctx, _ndv_inputs(src), files, loaded_at=loaded_at, sha1=sha1)


def draft_reasons(vtype: str, ctx: ReportContext, src: VolumeSources | None = None,
                  draft: bool | None = None) -> list[str]:
    """Почему build(vtype, …, draft=draft) соберёт том черновиком (пусто —
    чистовик либо черновик только по явному draft=True). НДВ: без явного
    указания — нет результатов расчёта рассеивания (ndv_project.
    upraza_reasons, ЗБ-42), всегда — устаревшая сохранённая выгрузка УПРЗА
    (ПЛ-18, P3-19) и страж реквизитов организации; НДС и СЗЗ
    — каркасы: всегда черновик (ПЛ-17) с причиной KARKAS_REASON (и
    причинами стража реквизитов, если он их нашёл), при любом draft."""
    from ecodoc.development import ndv_project
    if vtype != "ndv":
        if vtype not in _KARKAS:
            return []
        return [KARKAS_REASON] + ndv_project.draft_reasons(ctx)
    return ndv_project.build_draft_reasons(ctx, _ndv_inputs(src or VolumeSources()), draft)


def is_draft(path: str | Path) -> bool:
    """Собранный том — черновик, по фактическому имени файла: build() сам
    ставит префикс ЧЕРНОВИК_, когда тело — черновик (имя, переданное уже с
    префиксом, build() не меняет — тогда спрашивайте draft_reasons())."""
    from ecodoc.development.ndv_project import DRAFT_PREFIX
    return Path(path).name.startswith(DRAFT_PREFIX)


def build(vtype: str, ctx: ReportContext, src: VolumeSources,
          out_path: str | Path, draft: bool | None = None) -> Path:
    """Собрать том заданного типа (ndv|nds|szz) в .docx.

    НДВ собирается полноценным проектом (ndv_project — структура реального
    проекта по Методике № 581); НДС и СЗЗ — каркасом, и только черновиком
    (ПЛ-17, умолчание (а) вопроса В-035): файл ЧЕРНОВИК_<имя> при любом
    draft, первая строка — karkas_mark(vtype), реквизиты (чужие — прочерком,
    страж ndv_project.org_problems) и загруженные таблицы; содержательных
    утверждений нет — на их месте «[требуется: …]» по смыслу раздела.

    draft (только НДВ): None — «по умолчанию» (ЗБ-42, К7): без результатов
    расчёта рассеивания (выгрузка УПРЗА не загружена и в базе их нет) том
    выходит черновиком — ЧЕРНОВИК_<имя>, «[требуется: выгрузка … УПРЗА …]» в
    таблицах 3.5/3.6, служебный лист с причиной; с результатами — чистовиком
    (если все они размещены по расчётным точкам таблицы 3.4 — иначе черновик
    с перечнем потерянных точек, ndv_project.unplaced_gap).
    True / False — явное решение вызывающего (страж реквизитов и устаревшая
    сохранённая выгрузка УПРЗА — ПЛ-18 — делают том черновиком и при False).
    Возвращается фактический путь; причины —
    draft_reasons(), признак — is_draft(путь).
    """
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    from ecodoc.core import docx_base

    if vtype not in _TYPES:
        raise ValueError(f"Тип тома: {list(_TYPES)}")
    if vtype == "ndv":
        from ecodoc.development import ndv_project
        return ndv_project.build(ctx, _ndv_inputs(src), out_path, draft=draft)
    from docx.shared import RGBColor

    from ecodoc.development import ndv_project
    title, _subject = _TYPES[vtype]
    kk = _KARKAS[vtype]
    if vtype == "nds":
        from . import nds_source
        outlets, calculation, issues = nds_source.prepare(ctx, src)
    org = ctx.organization


    blocked = ndv_project.blocked_fields(ndv_project.org_problems(ctx))

    def val(attr: str) -> str:
        return ndv_project.org_value(ctx, attr, blocked)

    doc = docx_base.new_document()


    mark = doc.add_paragraph("")
    run = mark.add_run(karkas_mark(vtype))
    run.bold = True
    run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)


    h = doc.add_paragraph(title)
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    h.runs[0].bold = True
    p = doc.add_paragraph(f"для {org_display(org)}")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    from ecodoc.core import applicability
    for ob in applicability.report_objects(ctx):
        po = doc.add_paragraph(f"объект НВОС {ob.code} — {ob.name}")
        po.alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_page_break()

    _h(doc, "1. Аннотация")
    inn = val("inn")
    doc.add_paragraph(
        f"Настоящий том разработан {kk['aim']} для {org_display(org)}"
        + (f" (ИНН {inn})" if inn != "—" else "") + ".")
    if vtype == "nds" and calculation:
        doc.add_paragraph("Только арифметическая сверка исходных величин по водотокам. "
                          "Требуются гидрологическое обоснование и проверка специалиста.")
    else:
        doc.add_paragraph(kk["annotation"])

    _h(doc, "2. Общие сведения о предприятии")

    ids = (("ИНН", inn) if getattr(org, "is_individual", False)
           else ("ИНН/КПП", f"{inn}/{val('kpp')}"))
    for k, v in [("Наименование", org.name), ids,
                 ("ОГРН" + ("ИП" if getattr(org, "is_individual", False) else ""), val("ogrn")),
                 ("Адрес", val("address")),
                 ("ОКТМО", val("oktmo")), ("ОКВЭД", val("okved"))]:
        doc.add_paragraph(f"{k}: {v or '—'}")

    _h(doc, kk["h3"])
    if vtype == "nds":
        _table(doc, nds_source.CARD_HEADER, outlets, empty=kk["e3"])
        for note in nds_source.describe(ctx, outlets):
            doc.add_paragraph(note)
        _h(doc, kk["h4"])
        if calculation:
            doc.add_paragraph("Проверочный расчёт по п. 21 Методики, утверждённой приказом "
                              "Минприроды России от 29.12.2020 № 1118, формула 2. "
                              "Максимальный часовой расход (м³/ч) × допустимая концентрация "
                              "(г/м³) = масса за час (г/ч). Исходные данные указаны специалистом. "
                              "Программа не определяет допустимую концентрацию или условия в створе.")
        _table(doc, ["Выпуск и водоток", "Вещество", "Расчёт, г/ч", "Основание и источник"],
               calculation, empty=kk["e4"])
        for note in issues:
            if note not in ("нет таблицы источников", "нет результатов расчёта/обоснования"):
                doc.add_paragraph(note)
    else:
        _table(doc, src.sources_header, src.sources_table, empty=kk["e3"])
        _h(doc, kk["h4"])
        _table(doc, src.dispersion_header, src.dispersion_table, empty=kk["e4"])

    _h(doc, kk["h5"])
    doc.add_paragraph(kk["e5"])

    _h(doc, "6. Мероприятия по снижению воздействия")
    doc.add_paragraph("[требуется: перечень мероприятий — при превышении нормативов]")

    _h(doc, "7. Выводы")
    doc.add_paragraph(kk["e7"])

    _h(doc, "Приложения (исходники)")
    if src.appendices:
        for i, a in enumerate(src.appendices, 1):
            doc.add_paragraph(f"Приложение {i}. {a}")
    else:
        doc.add_paragraph(kk["e_app"])




    out_path = Path(out_path)
    prefix = ndv_project.DRAFT_PREFIX
    if not out_path.name.startswith(prefix):
        twin = out_path
        out_path = out_path.with_name(prefix + out_path.name)
        if twin.is_file():
            try:
                twin.unlink()
            except OSError:
                pass
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_path)
    return out_path


def _h(doc, text: str):
    p = doc.add_paragraph(text)
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.keep_together = True
    p.runs[0].bold = True


def _table(doc, header, rows, empty: str):
    """Таблица выгрузки «Эколога» в каркасе НДС / СЗЗ. Число ячейки — как в
    документе: запятая, без экспоненты и без хвоста двоичного представления
    (core.num.doc_text; Х-86, ПЛ-226: str() печатал «0.0012» с точкой и
    «9e-07»); число, пришедшее строкой («12.5» — объём выпуска из базы,
    gui/server._discharge_rows; текстовая ячейка выгрузки), — тоже с запятой
    (ревью ЗП-2 NUM № 3); текст (номер ИЗАВ «0001», код «0301», дата) — как
    есть."""
    from ecodoc.core import num

    if not rows:
        doc.add_paragraph(empty)
        return
    ncol = max(len(header) if header else 0, max(len(r) for r in rows))
    t = doc.add_table(rows=0, cols=ncol)
    t.style = "Table Grid"
    from docx.oxml import OxmlElement
    if header:
        head = t.add_row()
        props = head._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        props.append(OxmlElement("w:tblHeader"))
        cells = head.cells
        for i, c in enumerate(header[:ncol]):
            cells[i].text = str(c)
            cells[i].paragraphs[0].paragraph_format.keep_with_next = True
            cells[i].paragraphs[0].runs and setattr(cells[i].paragraphs[0].runs[0], "bold", True)
    for r in rows:
        row = t.add_row()
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        cells = row.cells
        for i, c in enumerate(r[:ncol]):
            cells[i].text = num.doc_text(c)
