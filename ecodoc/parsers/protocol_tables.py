"""Детерминированный извлекатель таблиц состава отхода из протоколов
(КХА / морфологический анализ) — без ИИ.

Замечание эколога (08.09.2026): ИИ-разбор текста протокола лаборатории Л
(для лаборатории-посредника П) терял строки таблицы «Результаты исследований» — из 10
компонентов ТБО в базу попали 7 с чужими величинами, а normalize_components
дописывал «Прочие компоненты (неидентифицированные)» до 100 %. В паспорте
такие строки недопустимы: состав надо распознавать полностью, а если не
удалось — явно об этом писать.

Что делает модуль:
  * PDF с текстовым слоем — `page.find_tables()` PyMuPDF (≥ 1.23), таблица
    берётся, если в шапке есть «компонент|наименование|показател|вещество»
    и «содержание|%|масс|мг/кг|г/кг|доля|результат»;
  * PDF-скан / картинка — повторный OCR ТОЛЬКО страниц-кандидатов (в тексте
    страницы есть слова шапки) с координатами слов (`image_to_data`), слова
    собираются в физические строки по вертикали — так строка таблицы
    остаётся строкой, даже если Tesseract разнёс колонки по разным блокам;
    затем строки разбираются регулярным выражением
    «[№] наименование [ед.] число [± погрешность] [методика]»;
  * .docx — таблицы python-docx (контекст — абзацы перед таблицей);
  * .xlsx — листы openpyxl (контекст — ячейки над шапкой);
  * на той же странице (или предыдущей) ищутся наименование отхода
    («Наименование вида отхода: …»), код ФККО (11 цифр с пробелами), номер
    и дата протокола, лаборатория, аттестат, методика.

Результат — записи вида extra.lab_results:
    {kind: "состав/КХА", protocol_no, date, lab, lab_attestation, object,
     fkko, method: "table", method_doc, substances: [{name, value, unit}],
     _src: "файл (лист N)", page: N, total_pct: 61.4, incomplete: bool,
     note: "распознано 61.4 % (7 строк) — проверьте протокол № … лист N"}
Сумма компонентов 99–101 % — состав полный; иначе `incomplete: true` и
никаких «Прочих» не дописывается: паспорт/справка печатают состав как есть с
пометкой, а в gaps попадает конкретная строка с файлом и листом.

`kind` содержит и «состав», и «КХА»: по «состав» его находит отбор протокола
состава (waste_refdata.protocol_matches_waste), по «КХА» — проверка
протоколов IV/V класса (intake/crosscheck.lab_gaps).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from ecodoc.core.waste_agg import norm_fkko

METHOD = "table"
KIND = "состав/КХА"
KIND_BIOTEST = "биотест"
COMPLETE_MIN, COMPLETE_MAX = 99.0, 101.0
OCR_MIN_WIDTH = 2000            # px; уже — растягиваем перед OCR

# проверка объектов 19.09.2026 (объект В: 1 полный состав из 12 протоколов,
# объект Б: 4 из 22). Что изменено в этом модуле:
#   * скан: таблица ищется по линиям сетки (grid_tables), каждая ячейка
#     распознаётся ОТДЕЛЬНО (psm 7), числовые — с белым списком цифр;
#   * две колонки «% | мг/кг»: колонка % главнее, потерянная OCR запятая
#     восстанавливается по мг/кг (% = мг/кг ÷ 10 000), при сумме ≠ 100 %
#     подбирается единственный вариант чтения, дающий 100 (см. _resolve_total);
#   * имена компонентов — по словарю waste_refdata.COMPONENT_NAMES, мусор
#     («аы nag», «онн», «р Итеюо») отбрасывается, «Итого» — строка суммы;
#   * реквизиты: номер протокола по маске лаборатории (NNNNN.NN-N-Отх /
#     -ТОтх), «№ 158», «№ 1028» из ссылок на приказы не берутся; ФККО
#     только по каталогу (core/fkko.check) — «00000000188» из ИНН не код;
#   * биотесты (…-ТОтх): своя запись kind «биотест» с результатом,
#     кратностью разведения и выводом о V классе;
#   * текстовый PDF: таблица берётся только со страницы протокола
#     (шапка протокола / «Результат расчёта…» на этой или предыдущей),
#     таблицы ООС/ПОС/ИЭИ в состав не попадают.
#
# Кэш Tesseract (ECODOC_TESS_CACHE=<папка>) — только для прогонов на реальных
# сканах при разработке: результат распознавания картинки хранится по
# хэшу её байтов, повторный разбор того же PDF не ждёт OCR.
_TESS_CACHE_DIR = os.environ.get("ECODOC_TESS_CACHE") or ""

# шапка таблицы состава
_H_NAME = re.compile(r"компонент|наименован|показател|веществ", re.I)
_H_VALUE = re.compile(r"содержан|%|масс|мг/кг|г/кг|дол[яи]\b|результат", re.I)
_H_UNIT = re.compile(r"единиц|ед\.?\s*изм|^\s*ед\.?\s*$", re.I)
_H_NO = re.compile(r"^\s*(№|n|no|п/п|№\s*п/п)\s*(п/п)?\s*$", re.I)
_UNIT_RX = re.compile(r"(мг/кг|г/кг|мас\.?\s*%|%|доли\s*ед\w*|д\.\s*ед\.?)", re.I)
_FKKO_RX = re.compile(r"(?<![\d.,])(\d[  ]?\d{2}[  ]?\d{3}[  ]?\d{2}"
                      r"[  ]?\d{2}[  ]?\d)(?![\d.,])")
_NUM = r"[<>]?\s*\d+(?:[.,]\d+)?"
# строка таблицы в тексте (OCR / текстовый слой без таблицы):
#   [№] Наименование [| % |] 26,100 [± 0,026] [М-27-2023]
# После номера строки может стоять несколько разделителей с пробелами —
# «| 1 — |Материалы штукатурные 100,00 + 0,10 M-27-2023», «| 1 — [stom чёрных
# металлов (железо) 100,00 + 0,10» (Tesseract, листы 17/20 пакета серии M,
# объект А: один разделитель — и протоколы -6/-7 «не найдены»; К4)
# единица строки таблицы, которая не единица состава: плотность (кг/м3, т/м3,
# г/см3, кг/дм3), концентрация среды (мг/м3, г/м3, мг/дм3, мг/л), кратность
# ПДК («доли ПДК», «д. ПДК», «раз(а)»). Цифра степени — часть единицы, а
# величина — следующее число («Плотность г/см3 1,5» — не 3 и не «г/см»);
# такие строки отбираются правилами waste_refdata (_record, PROT6-7)
_ROW_OTHER_UNIT = (r"(?i:(?<![а-яёa-z])(?:(?:кг|т)\s*/\s*(?:м\s*[3³]|дм\s*[3³]|куб\.?\s*м)(?![0-9a-zа-я])"
                   r"|г\s*/\s*см\s*[3³](?![0-9a-zа-я])"
                   r"|(?:мкг|мг|г)\s*/\s*(?:н?м\s*[3³]|дм\s*[3³]|л)(?![0-9a-zа-я])"
                   r"|доли\s*ПДК|д\.\s*ПДК|раза?(?![а-яёa-z])))")
_ROW_RX = re.compile(
    r"^\s*[|\[\]]?\s*(?:(?P<idx>\d{1,2})\s*[.)|\]:]?\s+)?(?:[-–—|\[\]]\s*)*"
    r"(?P<name>[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё\s(),./\-–—+«»\"']*?)"
    r"\s*[|\[\]:\-–—]*\s*(?P<unit>мг/кг|г/кг|мас\.?\s*%|%|" + _ROW_OTHER_UNIT + r")?\s*[|\[\]:\-–—]*\s*"
    r"(?P<val>[<>]?\s*\d+(?:[.,]\d+)?)"
    r"(?:\s*[±+#*]\s*(?P<err>\d+(?:[.,]\d+)?))?"
    r"(?:\s*[|\[\]]*\s*(?P<val2>\d+(?:[.,]\d+)?))?"
    r"(?P<rest>.*)$")
_ZONE_START = re.compile(r"результаты\s+(исслед|измер|компонент)|наименование\s+определ"
                         r"|показател[яи]\s*\(компонент|наименование\s+компонент", re.I)
_ZONE_END = re.compile(r"^\W*(примечани|информаци[яи]\s+о\s+сносках|сотрудник|"
                       r"конец\s+протокола|конец\s+результата|в\s+соответствии\s+с\s+ми)",
                       re.I)
# «Конец протокола» / «Конец результата расчёта…» — протокол на листе кончился:
# зона результатов после них заново не открывается, даже пустая (ревью ЗП-3,
# B12: иначе строки СЛЕДУЮЩЕГО протокола того же листа уходили в первый —
# его номер и ФККО получали чужой состав). Прочие подписи конца зоны
# («Сотрудник…», «Примечания», «Информация о сносках», «В соответствии с МИ»)
# — «мягкие»: FineReader ставит их и перед таблицей (ЗП3-3)
_ZONE_END_HARD = re.compile(r"^\W*конец\s+(протокола|результата)", re.I)
# строка «Протокол … №» — шапка протокола (номер мог не прочитаться)
_PROTO_NO_LINE = re.compile(r"протокол\w*[^№]{0,80}(?:№|(?<![а-яa-z])N[eo°](?![а-яa-z]))", re.I)
_NOT_ROW = re.compile(r"наименован|показател|результат|погрешност|неопределенност|"
                      r"^\W*(итого|всего|сумма|начало|окончани)|примечани|методик|шифр|дата|фкко|"
                      r"аккредит|росс\s*ru|документац|приказ|санитарн|правила|"
                      r"состав\s*\(содержан|морфологическ|химическ\w+\s+состав|"
                      r"^\W*(отклонени|полученные|применяемые|знак|пнд\s*ф|гост|"
                      r"фр\.|ми\s|м-\d)|[«»\"]|кадастр|кад\.?\s*зем|(?<![а-яё])адрес", re.I)
_OK_REST = re.compile(r"^\W*(протокол|акт|расч[её]т|ми\b|м-\d|пнд|мвИ|гост|фр\.?\s*\d|"
                      r"ру[\s\-]?\d)", re.I)
# дата за номером: «17 августа 2026», «10 | августа 2026» (OCR-разделитель), «17.08.2026»
_DATE_PAT = r"\d{1,2}\s*[|\-–]?\s*[а-яё]+\s+\d{4}|\d{2}\.\d{2}\.\d{4}"
_MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6,
           "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11,
           "декабр": 12}
_PROTOCOL_HEAD = re.compile(r"протокол\s+иссле|протокол\s+испыт|протокол\s+№|"
                            r"протокол\s+измер|протокол\s+токсиколог|"
                            r"результат\w*\s+расч[её]та\s+компонент", re.I)
# страница протокола лаборатории (а не таблица ООС/ПОС/ИЭИ с похожей шапкой)
_LAB_PAGE = re.compile(r"аккредитац|испытательн\w+\s+(центр|лаборатор)|"
                       r"акт\w*\s+при[её]мки\s+проб|шифр\)?\s+пробы", re.I)
# номер протокола по маске лаборатории: «55501.26-1-Отх», «55502 .26 -1 -ТОтх»,
# OCR: «5550126-8-Отх», «55503.26-1-Orx», «55504 .26 -1 -TOrx»
_PROTO_MASK = re.compile(
    r"(?<!\d)(?P<a>\d{4,5})\s*[.,„‚']?\s*(?P<b>\d{2})\s*[-–]\s*(?P<c>\d{1,2})"
    r"(?:\s*[-–]\s*(?P<d>\d{1,2}))?\s*[-–]\s*(?P<suf>[ТT]?\s*[ОOоo0]\s*[тrтTгr]\s*[хxХX])(?![а-яa-z]{3})")
# акт приёмки проб по маске лаборатории «№ 55501.26-6 от 6 августа 2026 г.»: номер акта =
# номер протокола без суффикса (на каждом листе пакетов трёх объектов); когда
# OCR разорвал шапку («№ -Отх от 17 2026 г.» / «55501 .26 -6 августа»),
# номер протокола состава восстанавливается по акту (пачка 6-H). Акт на
# несколько проб («55502.26-1-4») — не восстанавливается.
_ACT_NO_RX = re.compile(
    r"акт\w*\s+пр[ия][её]мки\s+проб\W{0,10}(?:№|no|ne|n[°o]?)?\s*"
    r"(?P<a>\d{4,5})\s*[.,„‚']?\s*(?P<b>\d{2})\s*[-–]\s*(?P<c>\d{1,2})(?!\s*[-–]\s*\d)", re.I)
# значение поля-подписи, прочитанное вместо наименования отхода («Состав
# материалов», «Фактический адрес», «Определение количественного состава
# отхода», «Объект № 1») — не наименование: берётся имя по коду ФККО
_FIELD_LABEL_RX = re.compile(
    r"(?i)^\W*(состав\w*\s+матер|фактическ\w+\s+адрес|опре[дл]елени\w+\s+количеств|"
    r"цель\s+отбора|объект\w*\s+(исследован|№|n)|сведени\w*\s+о\s+заказчик|"
    r"наименование\s+(в[ил]\w+|опре)|код\s+по\s+фкко|акт\w*\s+пр[ия][её]мки|"
    r"дата\s+поступлен|регистрац|агрегатн\w+\s+состоян|контактн\w+\s+данн|"
    r"место\s+образован|нормативн|даты?\s+осуществлен|результат\w*\s+(исслед|измер|расч)|"
    r"примечани|физическ\w+\s+форм|тип\s+пробы|маркировк|проба\s+отобран|"
    r"условия\s+транспорт|меры,?\s+гарант)")
# перед «№ …» — не номер протокола: ссылка на приказ/ГОСТ/СП (в пределах 80
# знаков), акт приёмки/отбора проб, договор, шифр пробы (вплотную)
_NOT_PROTO_BEFORE = re.compile(r"(?:(?:приказ|постановлен|гост|аттестат|(?<![а-я])сп|пнд)[^№]{0,80}"
                               r"|(?:акт\w*\s+при[её]мки|акт\w*\s+отбора|договор|заявк|шифр|"
                               r"проб\w*|точк\w*|поме[щшт]\w*|(?<![а-яё])пом\.?|офис\w*|оф\.)\W{0,12})$", re.I)
# «помещение №№ 2-Н-17 - 2-Н-23» (адрес лаборатории Л на листе реквизитов) давало
# «протокол № 2-Н-17» (объекты проверки, объект А, пачка 6-H) — часть адреса, не номер
_BIO_HEAD = re.compile(r"протокол\s+токсиколог|биотестирован|токсичност\w+\s+методом", re.I)
_LABEL_STOP = re.compile(r"(даты?\s+(осу\w{1,4}еств|поступл|отбор)|лабораторн|регистрац|агрегатн|"
                         r"тип\s+пробы|шифр|результат|цель\s+отбор|акт\s+при[её]мки|"
                         r"код\s+(по\s+)?фкко|состав\s+материал|нормативн|"
                         r"физическ\w+\s+форм)", re.I)


# ──────────────────────────── публичный вход ────────────────────────────

def extract(path: str | Path | None, doc=None, ocr: bool = True) -> list[dict]:
    """Записи состава из файла `path` (pdf/docx/xlsx/картинка). `doc` —
    ExtractedDoc того же файла (его постраничный текст нужен для сканов:
    по нему выбираются страницы-кандидаты и берётся контекст; для документа
    из кэша текстов без исходника разбираются только строки текста).
    Ошибки библиотек не рушат приём — возвращается пустой список."""
    p = Path(path) if path else None
    name = p.name if p is not None else Path(getattr(doc, "path", "документ")).name
    # скан, распознанный FineReader'ом (П15): searchable PDF с настоящими
    # таблицами — читаем его, а не картинку; так же для jpg/png/tif (ревизия
    # В12: фото протокола — как скан PDF, а не Tesseract по картинке). Записи
    # подписываются именем исходника, а не файла кэша OCR (<sha256>.pdf)
    ocr_pdf = getattr(doc, "ocr_path", None) if doc is not None else None
    if ocr_pdf and Path(ocr_pdf).is_file() and p is not None \
            and p.suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"):
        try:
            return _resign(from_pdf(Path(ocr_pdf), doc=doc, ocr=ocr), Path(ocr_pdf).name, name)
        except Exception:
            return []
    try:
        if p is not None and p.is_file():
            suf = p.suffix.lower()
            if suf == ".pdf":
                return from_pdf(p, doc=doc, ocr=ocr)
            if suf == ".docx":
                return from_docx(p)
            if suf in (".xlsx", ".xlsm"):
                return from_xlsx(p)
            if suf in (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp") and ocr:
                return from_image(p, name, page=1)
        if doc is not None:
            pages = list(getattr(doc, "pages", None) or [getattr(doc, "text", "") or ""])
            return from_text_pages(pages, name)
    except Exception:
        return []
    return []


def _resign(obj, old: str, new: str):
    """Заменить имя файла кэша OCR (old) именем исходника (new) во всех
    строках записей (_src «<sha256>.pdf (лист 2)», пометки) — на месте."""
    if not old or old == new:
        return obj
    if isinstance(obj, str):
        return obj.replace(old, new)
    if isinstance(obj, list):
        for i, v in enumerate(obj):
            obj[i] = _resign(v, old, new)
        return obj
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            obj[k] = _resign(v, old, new)
        return obj
    return obj


def from_pdf(path: str | Path, doc=None, ocr: bool = True) -> list[dict]:
    import fitz

    p = Path(path)
    name = p.name
    doc_pages = list(getattr(doc, "pages", None) or []) if doc is not None else []
    out: list[dict] = []
    prev_text = ""            # контекст реквизитов (только шапка того же протокола)
    last_text = ""            # текст предыдущего листа как есть (для гейта протокола)
    page_texts: list[str] = []
    with fitz.open(p) as pdf:
        for i, page in enumerate(pdf, 1):
            text = page.get_text("text") or ""
            has_text = len(text.strip()) >= 40
            page_text = text if has_text else (doc_pages[i - 1] if i <= len(doc_pages) else "")
            recs: list[dict] = []
            before = len(out)
            if has_text:
                # текстовый PDF: только страница протокола (шапка протокола /
                # «Результат расчёта…» здесь или на предыдущем листе) — иначе
                # таблицы ООС/ПОС/ИЭИ с «наименованием» и «%» шли в состав
                if page_is_protocol(page_text, last_text):
                    tables = []
                    try:
                        tables = [t.extract() for t in page.find_tables().tables]
                    except Exception:
                        tables = []
                    for cells in tables:
                        subs, unit_default, hint, unnamed = parse_table(cells)
                        if subs:
                            recs.append(_record(subs, page_text, prev_text, name, i,
                                                unit_default, hint, unnamed))
                    if not recs:
                        subs, unit_default, hint, unnamed = parse_rows(page_text.split("\n"))
                        if subs:
                            recs.append(_record(subs, page_text, prev_text, name, i,
                                                unit_default, hint, unnamed))
                        else:
                            rec = _header_only_record(page_text, prev_text, name, i, unnamed)
                            if rec is not None:
                                recs.append(rec)
            elif ocr and (not doc_pages or _candidate(page_text)
                          or (not page_text.strip())):
                try:
                    rec, page_text = _scan_page(page, page_text, prev_text, name, i,
                                                need_context=not doc_pages)
                except Exception:
                    rec = None
                if rec is None and _candidate(page_text) and page_is_protocol(page_text, last_text):
                    rec = _header_only_record(page_text, prev_text, name, i)
                if rec is not None:
                    recs.append(rec)
            page_texts.append(page_text)
            _absorb(out, recs, page_text)
            # контекст (номер протокола, отход, ФККО) берётся с предыдущего
            # листа, только если тот — шапка/акт этого же протокола, а не
            # таблица другого отхода
            prev_text = "" if (recs or len(out) != before) else page_text
            last_text = page_text
    fix_ocr_series_numbers(out, page_texts)     # «55501.26-Ю-Отх» → «-10-» (ЗП3-3)
    out = _dedupe(out)
    _fill_from_pages(out, page_texts)
    _object_from_act(out, page_texts)           # имя отхода с листа акта приёмки проб (Х-286)
    _mark_junk(out)
    out.extend(biotest_records(page_texts, name))
    mark_series_act_clash(out)                  # серия номера ≠ серия акта (F:prot-5)
    return out


def _fill_from_pages(recs: list[dict], page_texts: list[str]) -> None:
    """Запись без ФККО/наименования отхода: взять их с соседнего листа того
    же протокола (лист «Результат расчёта компонентного состава» с «Код по
    ФККО» идёт следом за листом протокола; объекты проверки, объект А: состав
    штукатурки (протокол № N-6) не привязывался к 8 24 911 11 20 4)."""
    for rec in recs:
        no = rec.get("protocol_no") or ""
        page = int(rec.get("page") or 0)
        if no and not (rec.get("fkko") and _clean_object(rec.get("object"))):
            for j in (page + 1, page - 1, page + 2):
                if not 1 <= j <= len(page_texts):
                    continue
                t = norm_text(page_texts[j - 1] or "")
                pno, _d = _protocol_no(t)
                if not pno or not rec_has_no(rec, pno):
                    continue
                if not rec.get("fkko"):
                    rec["fkko"] = find_fkko(t)
                if not _clean_object(rec.get("object")):
                    rec["object"] = _waste_name(t) or rec.get("object") or ""
                if rec.get("fkko") and _clean_object(rec.get("object")):
                    break
        _object_from_code(rec)
        _code_from_name(rec)


def _code_from_name(rec: dict) -> None:
    """Записи состава без кода ФККО, у которой наименование отхода — дословно
    наименование каталога с одним кодом (лист 32 пакета лаборатории Л объекта В:
    «Лом железобетонных изделий, отходы железобетона в кусковой форме», кода
    на листе протокола нет): код — из каталога, с пометкой (Х-286). Только у
    записи с номером протокола: лист без номера с куском таблицы (лист 23 того
    же пакета — первый лист протокола -8 с 2,9 %) кодом не «узаконивается» —
    его по-прежнему отбраковывает junk_reason. Биотесты берут код по каталогу
    сами (_biotest_record)."""
    if (rec.get("fkko") or is_biotest_kind(rec.get("kind")) or not norm_protocol_no(rec.get("protocol_no"))
            or not _clean_object(rec.get("object"))):
        return
    code = catalog_code_for_name(rec.get("object"))
    if not code:
        return
    rec["fkko"] = code
    rec["fkko_from"] = "каталог по наименованию"
    rec["note"] = "; ".join(x for x in (
        str(rec.get("note") or ""),
        f"кода ФККО на листе нет — код {code} взят из каталога по наименованию отхода, сверьте") if x)


_ACT_HEAD_RX = re.compile(r"(?m)^\W*акт\w*\s+пр[ия][её]мки\s+проб\W*$", re.I)


def _object_from_act(recs: list[dict], page_texts: list[str]) -> None:
    """Запасной путь (Х-286): у записи состава нет ни наименования отхода, ни
    кода ФККО, но есть акт приёмки проб того же номера («№ 55501.26-11 от
    14.08.2026» у протокола 55501.26-11-Отх) — наименование берётся с листа
    этого акта в том же файле («АКТ приёмки проб № 55501.26-11 …
    Наименование вида отхода*: …»): дословно наименование каталога, а при
    OCR-искажении слова («от мзды» вместо «отходы») — наименование каталога,
    однозначно ближайшее по буквам (≥ 0,9); код ФККО — по этому наименованию
    из каталога. Пометка «наименование отхода взято из акта приёмки проб
    № … — сверьте». Акт на несколько проб и акт с другим номером — не
    берутся."""
    for rec in recs:
        if (is_biotest_kind(rec.get("kind")) or rec.get("rejected") or rec.get("fkko")
                or _clean_object(rec.get("object"))):
            continue
        act = _act_key(rec.get("sample_act"))
        if not act[1] or act != protocol_key(rec.get("protocol_no")) or rec.get("ocr_no_unsure"):
            continue
        page = int(rec.get("page") or 0)
        order = sorted(range(1, len(page_texts) + 1), key=lambda j: (abs(j - page), j))
        for j in order:
            t = norm_text(page_texts[j - 1] or "")
            if j == page or not _ACT_HEAD_RX.search(t) or _ZONE_START.search(t):
                continue
            mm = _ACT_NO_RX.search(t)
            if not mm or (mm.group("a"), mm.group("c")) != act:
                continue
            name, code, raw = _waste_name(t), "", ""
            if name:
                code = catalog_code_for_name(name)
                if not code:
                    fz = _catalog_name_fuzzy(name)
                    if fz[0]:
                        raw, name, code = name, fz[0], fz[1]
            else:
                for lab in _KIND_NAME_LABEL_RX.finditer(t):
                    for ln in _head_value_lines(t, lab):
                        fz = _catalog_name_fuzzy(ln) if len(ln) >= 12 else ("", "", 0.0)
                        if fz[0]:
                            raw, name, code = ln, fz[0], fz[1]
                            break
                    if name:
                        break
            if not name:
                break                               # лист акта найден, имени на нём нет
            act_no = _act_no_text(rec.get("sample_act"))
            rec["object"] = name
            if raw:
                rec["object_raw"] = raw
            if code:
                rec["fkko"] = code
                rec["fkko_from"] = "каталог по наименованию"
            rec["note"] = "; ".join(x for x in (
                str(rec.get("note") or ""),
                f"наименование отхода взято из акта приёмки проб № {act_no} (лист {j})"
                + (f", на листе прочитано «{raw[:80]}»" if raw else "")
                + (f", код ФККО {code} — по наименованию из каталога" if code else "")
                + " — сверьте") if x)
            break


def _clean_object(name) -> bool:
    """Наименование отхода прочитано чисто: начинается с буквы, без OCR-мусора
    и не подпись поля протокола («Состав материалов», «Фактический адрес»)."""
    s = str(name or "").strip()
    return (bool(re.match(r"^[А-ЯЁ][а-яё]{2,}", s)) and not _junk(s)
            and not _FIELD_LABEL_RX.match(s))


def _object_from_code(rec: dict) -> None:
    """ФККО на листе есть, а наименование отхода пустое, с OCR-мусором («о ‚ "
    аао eae тходы штукатурки…») или подпись поля («Состав материалов») —
    наименование по каталогу для этого кода (не подбор: код прочитан с листа
    и проверен каталогом). Чистое наименование, которое дословно совпадает
    с ДРУГИМ кодом каталога (объекты проверки, объект А: лист «Результат расчёта»
    протокола № N-8 — код бумаги 4 05 182 01 60 5, а имя прочитано с
    соседнего листа плёнки), — конфликт: в object имя по коду, прочитанное
    имя — в object_raw, пометка в note (код проверен каталогом, имя — нет)."""
    from ecodoc.core import fkko as _fkko
    code = norm_fkko(rec.get("fkko") or "")
    if len(code) != 11:
        return
    chk = _fkko.check(code)
    if not (chk.ok and chk.name):
        return
    obj = str(rec.get("object") or "").strip()
    if not _clean_object(obj):
        rec["object"] = chk.name
        return
    if names_match(obj, chk.name):
        return
    other_code, other_name = catalog_waste_in(obj)
    if not other_code and not _WASTE_ANY_RX.search(_no_yo(obj)) and not re.search(r"\d", obj):
        from ecodoc.core.waste_refdata import has_ocr_signs
        if _looks_like_form_label(obj) or has_ocr_signs(obj):
            # на листе вместо наименования отхода прочитана строка формы без
            # единого слова-признака отхода («Нанменование опрелеляемого» —
            # OCR подписи графы; объекты проверки, объект А, лист 21) либо имя с
            # OCR-мусором: код прочитан и проверен каталогом — имя по коду,
            # прочитанное — в object_raw
            rec["object_raw"] = obj
            rec["object"] = chk.name
            rec["note"] = "; ".join(x for x in (
                str(rec.get("note") or ""),
                f"наименование отхода на листе не прочитано («{obj[:60]}») — взято по коду "
                f"ФККО {code} из каталога") if x)
            return
        # чисто прочитанное наименование вне списка слов-признаков и каталога
        # («Макулатура», «Навоз», «Антифриз отработанный» — протокол другой
        # лаборатории, общий случай; ревью C3 28.10): остаётся как прочитано,
        # имя по коду — честной пометкой, без «не прочитано»
        rec["note"] = "; ".join(x for x in (
            str(rec.get("note") or ""),
            f"на листе наименование «{obj[:80]}», по коду ФККО {code} в каталоге — "
            f"«{chk.name[:80]}»") if x)
        return
    if other_code and other_code != code:
        rec["object_raw"] = obj
        rec["object"] = chk.name
        rec["note"] = "; ".join(x for x in (
            str(rec.get("note") or ""),
            f"наименование на листе «{obj[:80]}» — это код {other_code}, а код по ФККО на "
            f"листе {code} ({chk.name[:80]}): взято наименование по коду — проверьте протокол"
        ) if x)


def page_is_protocol(text: str, prev_text: str = "") -> bool:
    """Страница (или предыдущая) — лист протокола лаборатории: шапка
    «Протокол исследований № …» / «Результат расчёта компонентного состава»
    либо признаки лаборатории (аккредитация, акт приёмки проб, шифр пробы)."""
    for t in (text, prev_text):
        t = norm_text(t or "")
        if _PROTOCOL_HEAD.search(t) or _LAB_PAGE.search(t):
            return True
    return False


HEADER_ONLY_REASON = "таблица состава на листе не прочитана"


def _header_only_record(text: str, prev_text: str, src_name: str, page: int,
                        unnamed: int = 0) -> dict | None:
    """Лист протокола состава, на котором шапка (номер по маске лаборатории
    на самом листе — не по акту приёмки проб) и зона результатов / «Код по
    ФККО» прочитаны, а строк таблицы — ни одной (OCR разрушил таблицу: пакет
    серии M, лист 26 плёнки -9 после исключения строки дат и лист 15 «Результат
    расчёта» кровли -5; ревью C3 28.10) → запись без компонентов. Её
    отбракует junk_reason (HEADER_ONLY_REASON): в базу она не идёт, но в
    отчёте приёма есть строка «▸ … не принято: …» с номером, датой и кодом,
    а повторный OCR (reocr_pages_wanted/apply_reocr) перечитывает её листы —
    протокол не исчезает молча (инвариант «принято + отклонено = пришло»).
    Биотесты и листы без зоны результатов — None."""
    t = norm_text(text or "")
    if not t or _BIO_START.search(t) or _BIO_SIGNS.search(t):
        return None
    if not (_ZONE_START.search(t) or re.search(r"код\s+по\s+фкко", t, re.I)):
        return None
    no, _d = _protocol_no(t)
    if not no or not is_lab_mask_no(no) or no.endswith("-ТОтх"):
        return None
    rec = _record([], t, prev_text, src_name, page, "", "", unnamed)
    if not same_protocol_no(rec.get("protocol_no"), no):
        return None
    rec["header_only"] = True
    return rec


def _page_image(page):
    from io import BytesIO

    from PIL import Image

    return Image.open(BytesIO(page.get_pixmap(dpi=300).tobytes("png")))


def _scan_page(page, page_text: str, prev_text: str, name: str, i: int,
               need_context: bool) -> tuple[dict | None, str]:
    """Лист скана → лучшая запись состава (сетка таблицы, иначе строки OCR)
    и текст листа для контекста. Строки всего листа (дорогой OCR) читаются,
    когда контекста нет (need_context) или сетка не дала полного состава."""
    img = _page_image(page)
    cands: list[tuple] = []
    if not page_text.strip() or _candidate(page_text):
        for cells in grid_tables(img):
            subs, unit_default, hint, unnamed = parse_table(cells, deep=True)
            if subs:
                cands.append((subs, unit_default, hint, unnamed, "grid"))
    best = max(cands, key=lambda c: _rank_subs(c[0], c[3])) if cands else None
    complete = best is not None and is_complete(total_percent(best[0]))
    rows_text: list[str] = []
    if need_context or not complete:
        rows_text = _ocr_rows_image(img)
        if rows_text and _candidate("\n".join(rows_text)):
            subs, unit_default, hint, unnamed = parse_rows(rows_text)
            if subs:
                cands.append((subs, unit_default, hint, unnamed, "rows"))
                best = max(cands, key=lambda c: _rank_subs(c[0], c[3]))
    ctx_text = page_text
    if rows_text:
        ctx_text = (page_text + "\n" if page_text.strip() else "") + "\n".join(rows_text)
    if best is None:
        return None, ctx_text
    subs, unit_default, hint, unnamed, how = best
    rec = _record(subs, ctx_text, prev_text, name, i, unit_default, hint, unnamed)
    rec["ocr"] = how
    return rec, ctx_text


def _rank_subs(subs: list[dict], unnamed: int = 0) -> tuple:
    """Полный состав > неполный; ближе к 100 % > дальше; больше строк с
    именами > меньше; меньше строк без имени > больше."""
    total = total_percent(subs)
    return (1 if is_complete(total) else 0, -abs(100.0 - min(total, 200.0)),
            len(subs), -int(unnamed or 0))


def from_image(path, src_name: str = "", page: int = 1) -> list[dict]:
    """Картинка (jpg/png) или PIL.Image → записи состава через OCR слов."""
    from PIL import Image

    img = path if hasattr(path, "size") else Image.open(path)
    name = src_name or (Path(path).name if not hasattr(path, "size") else "скан")
    rows_text = _ocr_rows_image(img)
    subs, unit_default, hint, unnamed = parse_rows(rows_text)
    if not subs:
        return []
    rec = _record(subs, "\n".join(rows_text), "", name, page, unit_default, hint, unnamed)
    _object_from_code(rec)
    return _mark_junk([rec])


def from_docx(path: str | Path) -> list[dict]:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    p = Path(path)
    d = Document(str(p))
    out: list[dict] = []
    own: list[bool] = []            # номер записи найден в тексте над её таблицей
    buf: list[str] = []
    seg: list[str] = []             # весь текст после предыдущей таблицы состава
    prev = ""
    k = 0
    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            buf.append(Paragraph(child, d).text)
        elif tag == "tbl":
            k += 1
            table = Table(child, d)
            cells = [[c.text for c in row.cells] for row in table.rows]
            subs, unit_default, hint, unnamed = parse_table(cells)
            ctx_text = "\n".join(buf)
            seg.append(ctx_text)
            if subs:
                rec = _record(subs, ctx_text, prev, p.name, k, unit_default, hint, unnamed)
                own_text = "\n".join(seg)
                own_info = context_info(own_text) if own_text.strip() else {}
                own_no = own_info.get("protocol_no") or ""
                if (rec.get("protocol_no") and not own_no and out
                        and same_protocol_no(out[-1].get("protocol_no"), rec["protocol_no"])):
                    # номер — только над ПРЕДЫДУЩЕЙ таблицей, и он уже у предыдущей
                    # записи: чей это протокол, не известно — без номера, сомнение
                    # (ПЛ-7, P8-60 шаг 2). Над таблицей назван другой отход — код
                    # ФККО предыдущего протокола ему тоже не переносится
                    _unnumber(rec, f"номер № {rec['protocol_no']} напечатан над предыдущей "
                                   f"таблицей и принадлежит её протоколу")
                    if (own_info.get("object") and not own_info.get("fkko")
                            and not names_match(own_info["object"], out[-1].get("object") or "")):
                        rec["fkko"] = ""
                out.append(rec)
                own.append(bool(own_no))
                seg = []
            else:
                # таблица-«шапка» протокола (реквизиты) — тоже контекст
                ctx_text += "\n" + "\n".join("\t".join(r) for r in cells)
                seg.append("\n".join("\t".join(r) for r in cells))
            prev = ctx_text
            buf = []
    _number_after_table(out, own, "\n".join(buf))
    out = _dedupe(out)
    for rec in out:
        _object_from_code(rec)
    return _mark_junk(out)


def _unnumber(rec: dict, why: str) -> None:
    """Номер протокола у записи не подтверждён раскладкой документа — запись
    остаётся без номера (и без даты того номера), неполной, с пометкой
    UNNUMBERED_NOTE и причиной: номер молча не выдаётся (ПЛ-7, P8-60 шаг 2)."""
    rec["protocol_no"] = ""
    rec["date"] = ""
    rec.pop("series", None)
    rec.pop("no_from_act", None)
    rec["incomplete"] = True
    rec["note"] = "; ".join(x for x in (str(rec.get("note") or ""),
                                        f"{UNNUMBERED_NOTE} ({why})") if x)


def _number_after_table(out: list[dict], own: list[bool], tail: str) -> None:
    """Раскладка docx «номер протокола после таблицы» (колонтитул/подпись листа
    под таблицей): над первой таблицей номера нет, а после последней стоит
    номер, которого нет ни у одной записи. Тогда номер, найденный над таблицей
    k, — скорее подпись таблицы k−1: ни одна запись номер молча не получает —
    все остаются без номера с сомнением (UNNUMBERED_NOTE), документ — черновик."""
    if not out or own[0] or not (tail or "").strip():
        return
    tail_no = context_info(tail).get("protocol_no")
    if not tail_no or any(same_protocol_no(tail_no, r.get("protocol_no")) for r in out):
        return
    why = ("в документе номер протокола напечатан после таблицы состава — "
           "чей это номер, не ясно")
    for rec in out:
        if rec.get("protocol_no"):
            why_rec = f"{why}: над таблицей стоит № {rec['protocol_no']}"
        else:
            why_rec = why
        _unnumber(rec, why_rec)


def from_xlsx(path: str | Path) -> list[dict]:
    import openpyxl

    p = Path(path)
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    out: list[dict] = []
    try:
        for k, ws in enumerate(wb.worksheets, 1):
            rows = [["" if c is None else str(c) for c in row]
                    for row in ws.iter_rows(values_only=True)]
            rows = [r for r in rows if any(x.strip() for x in r)]
            if not rows:
                continue
            h = _header_index(rows)
            above = "\n".join("\t".join(x for x in r if x.strip()) for r in rows[:h or 0])
            subs, unit_default, hint, unnamed = parse_table(rows)
            if subs:
                out.append(_record(subs, above or "\n".join("\t".join(r) for r in rows),
                                   "", p.name, k, unit_default, hint, unnamed))
    finally:
        wb.close()
    out = _dedupe(out)
    for rec in out:
        _object_from_code(rec)
    return _mark_junk(out)


def from_text_pages(pages: list[str], src_name: str) -> list[dict]:
    """Только текст (кэш текстов, OCR без картинки): строки регэкспом.
    Как и в from_pdf, состав берётся только со страницы протокола
    лаборатории (page_is_protocol) — таблицы ООС/ПОС/ИЭИ с «наименованием»
    и «%» (ТЭП, вентустановки, нормы накопления) в состав не попадают
    (проверка объектов: 25 из 43 записей lab_results были не протоколами)."""
    out: list[dict] = []
    prev = ""
    for i, text in enumerate(pages, 1):
        text = text or ""
        recs = []
        if _candidate(text) and page_is_protocol(text, prev):
            subs, unit_default, hint, unnamed = parse_rows(text.split("\n"))
            if subs:
                recs.append(_record(subs, text, prev, src_name, i, unit_default, hint,
                                    unnamed))
            else:
                rec = _header_only_record(text, prev, src_name, i, unnamed)
                if rec is not None:
                    recs.append(rec)
        _absorb(out, recs, text)
        prev = "" if recs else text
    fix_ocr_series_numbers(out, [p or "" for p in pages])     # ЗП3-3
    out = _dedupe(out)
    _fill_from_pages(out, [p or "" for p in pages])
    _object_from_act(out, [p or "" for p in pages])           # Х-286
    _mark_junk(out)
    out.extend(biotest_records([p or "" for p in pages], src_name))
    mark_series_act_clash(out)                                # F:prot-5
    return out


# ──────────────────────────── разбор таблиц ────────────────────────────

def _cell(x) -> str:
    return re.sub(r"\s+", " ", norm_text(x)).strip()


def _header_index(rows: list[list], deep: bool = False) -> int | None:
    """Индекс строки-шапки (в первых 6 строках; для таблицы, снятой с сетки
    скана, — по всему листу: над таблицей идут строки формы). Шапка может
    быть двухэтажной — тогда возвращается последняя её строка."""
    best = None
    for i, row in enumerate(rows if deep else rows[:6]):
        cells = [_cell(c) for c in row]
        joined = " ".join(dict.fromkeys(cells))       # объединённые ячейки — один раз
        if _H_NAME.search(joined) and (_H_VALUE.search(joined) or _H_UNIT.search(joined)):
            best = i
            # двухэтажная шапка: следующая строка без чисел и тоже «шапочная»
            nxt = rows[i + 1] if i + 1 < len(rows) else None
            if nxt is not None:
                ncells = [_cell(c) for c in nxt]
                # строка-подзаголовок, объединённая на всю ширину
                # («Морфологический состав (содержание каждого … компонента …):»
                # в протоколах лаборатории Л из docx — все непустые ячейки одинаковы), —
                # не второй этаж шапки, а подсказка о методе (СР-СОСТ D3):
                # второй этаж — это разные подписи по колонкам («%» | «мг/кг»)
                # второй этаж — разные подписи по колонкам («%» | «мг/кг») либо
                # одинаковые КОРОТКИЕ подписи единиц/величин («мг/кг» | «мг/кг»,
                # «%» | «%» — ревью C1 № 1); не этаж — одна длинная ячейка
                distinct = set(c for c in ncells if c)
                headish = any(_H_VALUE.search(c) or _H_UNIT.search(c) or _H_NAME.search(c)
                              for c in ncells)
                if distinct and not any(re.search(r"\d", c) for c in distinct) and headish and (
                        len(distinct) >= 2
                        or all(len(c) <= 12 and (_H_VALUE.search(c) or _H_UNIT.search(c))
                               for c in distinct)):
                    best = i + 1
            break
    return best


_MG_HEAD = re.compile(r"мг\s*/?\s*кг|mg\s*/?\s*kg|(?<![а-я])м\s*[гr]\s*[/\\|]\s*к?[гr]|"
                      r"m[il1]\s*/\s*[кk]?[гrp]|(?<![а-яa-z])[мm][гrl]\b", re.I)
_PCT_HEAD = re.compile(r"%|проц|масс")


def _digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _has_sep(s) -> bool:
    return bool(re.search(r"\d\s*[.,]\s*\d", str(s or "")))


def _shifted_digits(d: str) -> list[float]:
    """«261» → 26.1, 2.61; «45» → 4.5; «920» → 92.0, 9.2 — варианты чтения
    числа с потерянной OCR запятой (только в пределах 0–100 %)."""
    out: list[float] = []
    if d and d.isdigit():
        for k in (1, 2):
            if len(d) > k:
                v = int(d) / (10 ** k)
                if 0 < v <= 100:
                    out.append(round(v, 4))
    return out


def pair_value(raw_pct, raw_mg) -> tuple[float | None, str, list[float], bool]:
    """Две колонки «% | мг/кг» (лист «Результат расчёта…» лаборатории Л) →
    (значение, единица, запасные варианты значения, сомнение).

    Колонка % главнее. Запятая, потерянная OCR («69» при «69 000 мг/кг»),
    восстанавливается по мг/кг: % = мг/кг ÷ 10 000, если цифры % —
    начало цифр мг/кг. Расхождение колонок — сомнение, варианты (по мг/кг,
    по сдвигу запятой) остаются для подбора суммы 100 % (_resolve_total)."""
    p = _parse_num(raw_pct)
    m = _parse_num(raw_mg)
    dp, dm = _digits(raw_pct), _digits(raw_mg)
    sep = _has_sep(raw_pct)
    alts: list[float] = []

    def _shifted(d: str) -> list[float]:
        # «261» → 26.1, 2.61; «45» → 4.5
        out = []
        if d and d.isdigit():
            for k in (1, 2):
                if len(d) > k:
                    v = int(d) / (10 ** k)
                    if 0 < v <= 100:
                        out.append(round(v, 4))
        return out

    if p is not None and m is not None:
        if m >= 100 and abs(m - p * 10_000) <= max(1.0, 0.0051 * p * 10_000):
            return p, "%", [], False                       # колонки согласованы
        if not sep and m >= 1000 and dp and dm.startswith(dp) and p > 100:
            return round(m / 10_000, 4), "%", [], False    # запятая потеряна
        if not sep and m >= 1000 and dp and dm.startswith(dp):
            return round(m / 10_000, 4), "%", [p] if p <= 100 else [], True
        if sep and 0 < p <= 100:
            if m >= 1000:
                alts.append(round(m / 10_000, 4))
            return p, "%", alts, True
        if m >= 1000:
            alts = [v for v in _shifted(dp) if abs(v - m / 10_000) > 1e-9]
            return round(m / 10_000, 4), "%", alts, True
        return p, "%" if p <= 100 else "мг/кг", _shifted(dp), True
    if p is not None:
        if sep or p <= 100:
            return p, "%", ([] if sep else _shifted(dp)), not sep and p > 0
        return p, "мг/кг", [], False                        # > 100 без запятой — мг/кг
    if m is not None and m >= 100:
        return round(m / 10_000, 4), "%", [], True
    return None, "", [], False


def parse_table(rows: list[list], deep: bool = False) -> tuple[list[dict], str, str, int]:
    """Таблица (список строк-ячеек) → (компоненты, единица по умолчанию,
    подсказка о методе, число строк с величиной, но без наименования).
    Пусто — если это не таблица состава. deep — шапку искать по всему листу
    (таблица снята с сетки скана вместе со строками формы над ней)."""
    if not rows:
        return [], "", "", 0
    h = _header_index(rows, deep=deep)
    if h is None:
        return [], "", "", 0
    # объединённая (двухэтажная) шапка — текст обоих этажей по колонкам
    ncols = max(len(r) for r in rows)
    head = [""] * ncols
    for r in rows[max(0, h - 1):h + 1]:
        for j, c in enumerate(r):
            head[j] = (head[j] + " " + _cell(c)).strip()
    body = rows[h + 1:]
    # объединённые по горизонтали ячейки python-docx повторяет в каждой
    # колонке («Результат измерения ± …» ×3): колонка, дословно повторяющая
    # предыдущую и в шапке, и во всех строках, — та же колонка (СР-СОСТ D3)
    rows = [list(r) + [""] * (ncols - len(r)) for r in rows]
    body = rows[h + 1:]
    drop: set[int] = set()
    for j in range(1, ncols):
        for k in range(j - 1, -1, -1):
            if k in drop:
                continue
            if head[j] and head[j] == head[k] and all(
                    _cell(r[j]) == _cell(r[k]) for r in body):
                drop.add(j)
            break
    if drop:
        keep_idx = [j for j in range(ncols) if j not in drop]
        head = [head[j] for j in keep_idx]
        body = [[r[j] for j in keep_idx] for r in body]
        ncols = len(keep_idx)
    name_col = next((j for j, c in enumerate(head)
                     if _H_NAME.search(c) and not _H_NO.match(c)), None)
    if name_col is None:
        return [], "", "", 0
    # графа методики измерений («Наименование (шифр) МИ») — построчно в
    # sub["mi"] и в method_doc записи (СР-СОСТ D3, D5)
    mi_col = next((j for j, c in enumerate(head)
                   if j != name_col and re.search(r"методик|\(ми\)|\bми\b", c, re.I)), None)

    def _numeric_share(j: int) -> float:
        vals = [_cell(r[j]) if j < len(r) else "" for r in body]
        vals = [v for v in vals if v]
        if not vals:
            return 0.0
        return sum(1 for v in vals if _parse_num(v) is not None) / len(vals)

    unit_col = next((j for j, c in enumerate(head)
                     if j != name_col and _H_UNIT.search(c) and _numeric_share(j) < 0.5),
                    None)
    # колонка величины: явная «%» главнее «мг/кг» (проверка объектов: бралась
    # колонка мг/кг, и в паспорт шло «69 %»); иначе «результат/содержание»
    cands = [j for j in range(ncols) if j not in (name_col, unit_col)
             and not _H_NO.match(head[j]) and not _aux_col(head[j])]
    pct_cols = [j for j in cands if _PCT_HEAD.search(head[j]) and not _MG_HEAD.search(head[j])]
    mg_cols = [j for j in cands if _MG_HEAD.search(head[j])]
    value_col = value_col2 = None
    if pct_cols:
        value_col = pct_cols[0]
        value_col2 = mg_cols[0] if mg_cols else None
    elif mg_cols and len(mg_cols) >= 2:
        # шапка «Содержание … % | мг/кг» прочитана без «%»: левая — %
        value_col, value_col2 = mg_cols[0], mg_cols[1]
    else:
        value_col = next((j for j in cands
                          if re.search(r"результат|содержан|значени|массов|концентрац", head[j], re.I)),
                         None)
        if value_col is None:
            value_col = next((j for j in cands if _H_VALUE.search(head[j])), None)
        if value_col is None:
            # шапка не читается — колонка, где больше всего чисел (не «№ п/п»)
            counts = {j: _numeric_share(j) for j in cands}
            if counts and max(counts.values()) > 0:
                value_col = max(counts, key=lambda j: (counts[j], -j))
        if value_col is not None:
            value_col2 = mg_cols[0] if mg_cols and mg_cols[0] != value_col else None
    if value_col is None:
        return [], "", "", 0
    # соседняя числовая колонка без единицы в шапке: по величинам — какая из
    # двух %, какая мг/кг (одна ≤ 100, другая ≥ 1000)
    if value_col2 is None:
        nxt = [j for j in cands if j != value_col and _numeric_share(j) >= 0.5]
        if nxt:
            j2 = nxt[0]
            v1 = [_parse_num(_cell(r[value_col])) for r in body if value_col < len(r)]
            v2 = [_parse_num(_cell(r[j2])) for r in body if j2 < len(r)]
            v1 = [v for v in v1 if v is not None]
            v2 = [v for v in v2 if v is not None]
            if v1 and v2:
                big1 = sum(1 for v in v1 if v >= 1000) / len(v1)
                big2 = sum(1 for v in v2 if v >= 1000) / len(v2)
                if big2 >= 0.5 and big1 < 0.5:
                    value_col2 = j2
                elif big1 >= 0.5 and big2 < 0.5:
                    value_col, value_col2 = j2, value_col
    m = _UNIT_RX.search(head[value_col])
    unit_default = _norm_unit(m.group(1)) if m else ("%" if value_col2 is not None else "")
    no_col = next((j for j, c in enumerate(head) if j != name_col and _H_NO.match(c)), None)
    subs: list[dict] = []
    hint = ""
    unnamed = 0
    for row in body:
        cells = [_cell(c) for c in row] + [""] * (ncols - len(row))
        filled = [c for c in cells if c]
        if not filled:
            continue
        name = cells[name_col]
        raw = cells[value_col]
        raw2 = cells[value_col2] if value_col2 is not None else ""
        if len(set(filled)) == 1 and not _parse_num(filled[0]):
            # подзаголовок таблицы («Морфологический состав …»)
            hint = hint or filled[0]
            continue
        if _is_total(name) or (not name and _is_total(" ".join(filled))):
            break                                       # «Итого» — конец состава
        # ячейка наименования — реквизит листа (дата «10 августа 2626 г.»,
        # адрес «…, участок 51»): не строка состава и не потерянное имя (ПЛ-7)
        idx = cells[no_col] if no_col is not None else ""
        bare = (_parse_num(raw) is not None and not re.search(r"[±+#*%]|мг|г/кг", raw)
                and not raw2)
        if name and requisite_row(name, idx, bare, " ".join(filled)):
            continue
        if not name or _NOT_ROW.search(name) or _junk_name(name):
            if _parse_num(raw) is not None or _parse_num(raw2) is not None:
                unnamed += 1            # величина есть, наименование потеряно
            continue
        if value_col2 is not None:
            val, unit, alts, doubt = pair_value(raw, raw2)
            if val is None:
                continue
        else:
            val = _parse_num(raw)
            unit = ""
            if unit_col is not None:
                unit = _norm_unit(cells[unit_col])
                if not unit and _aside_row({"unit": cells[unit_col]}):
                    # графа «Ед. изм.»: плотность, концентрация среды, кратность
                    # ПДК — единица как прочитана, строку отберёт _record (PROT6-7)
                    unit = re.sub(r"\s+", " ", cells[unit_col]).strip()
            if not unit:
                mu = _UNIT_RX.search(raw)
                unit = _norm_unit(mu.group(1)) if mu else unit_default
            if val is None:
                continue
            alts, doubt = ([], False)
            if unit in ("%", "") and not _has_sep(raw) and 0 < val <= 100:
                doubt = True
                alts = [v for v in (int(_digits(raw)) / 10.0,) if 0 < v <= 100
                        and _digits(raw).isdigit()] if _digits(raw) else []
            elif unit == "%" and not _has_sep(raw) and val > 100:
                # «186 %» — потерянная запятая (18,6): варианты для подбора 100 %
                doubt, alts = True, _shifted_digits(_digits(raw))
        sub = _named_sub(name, val, unit)
        if alts:
            sub["alts"] = alts
        if doubt:
            sub["doubt"] = True
        if mi_col is not None and cells[mi_col]:
            mi = re.sub(r"\s+", " ", cells[mi_col]).strip(" ;,")
            if re.search(r"[A-Za-zА-Яа-я]-?\d|ПНД|ГОСТ|ФР\.|М-\d", mi):
                sub["mi"] = _norm_mi(mi)
        subs.append(sub)
    subs = _resolve_total(subs)
    return subs, unit_default, hint, unnamed


def _norm_mi(s: str) -> str:
    """Шифр методики: «M-27-2023» (латинская M из OCR) → «М-27-2023», пробелы
    схлопнуты."""
    s = re.sub(r"\s+", " ", str(s or "")).strip(" ;,")
    return re.sub(r"^M(?=-\d)", "М", s)


def _named_sub(name: str, val, unit: str) -> dict:
    """Компонент с именем по словарю (waste_refdata.clean_component_name):
    OCR-разрывы «Пл лиэтилентереф г адат» → «Полиэтилентерефталат», сырое
    имя остаётся в raw_name (СР-СОСТ D2). Имя без словарного двойника —
    как прочитано."""
    from ecodoc.core.waste_refdata import alias_component, clean_component_name
    raw = _clean_name(name)
    # искажение, уже виденное в протоколах («Лнножум» → «Линолеум», «Macoona
    # ОЛЕ ИЛаг» → «Массовая доля влаги»; К4), — раньше подбора по сходству и
    # только для строк таблиц; иначе словарное имя по сходству / как прочитано
    fixed = alias_component(raw) or clean_component_name(raw) or raw
    sub = {"name": fixed, "value": val, "unit": unit}
    if fixed != raw:
        sub["raw_name"] = raw
    return sub


def _aux_col(head: str) -> bool:
    """Служебная колонка (отдельная погрешность, источник, методика, шифр);
    «Результат измерения ± значение неопределенности» — колонка величины."""
    return bool(re.search(r"погрешн|неопредел|источник|методик|шифр|норматив|пдк|допустим", head, re.I)) \
        and not re.search(r"результат|содержан|значени|массов|концентрац", head, re.I)


def _is_total(name: str) -> bool:
    from ecodoc.core.waste_refdata import is_total_row
    return is_total_row(name)


def _junk_name(name: str) -> bool:
    """Строка таблицы без наименования компонента: OCR-мусор («аы nag»,
    «онн»), «Итого», а также строка без единого кириллического слова из
    4+ букв после замены латинских двойников («ADA Rs 6,0» в протоколе
    осадка № N-2 давала 106 % — проверка объектов, объект А). Имя,
    похожее на словарное (COMPONENT_NAMES: «Bymara» → «Бумага»), — не мусор."""
    from ecodoc.core.waste_refdata import (_name_key, canonical_component,
                                           is_junk_component_name)
    if is_junk_component_name(name):
        return True
    if canonical_component(name):
        return False
    if _looks_like_form_label(name):
        # подпись поля формы, прочитанная как строка таблицы («Сост ав
        # материалов 1001» — «Морф лом черн мет.docx», объект А)
        return True
    return not re.search(r"[а-яё]{4,}", _name_key(name))


def _aside_row(s) -> bool:
    """Строка результатов, которая не компонент состава: плотность отхода
    (waste_refdata.is_density_row), концентрация среды или кратность ПДК
    (waste_refdata.is_foreign_unit — мг/м³, мг/дм³, мг/л, «доли ПДК», «раз»),
    водородный показатель при любой единице строки (waste_refdata.is_ph_row:
    «Водородный показатель (рН)» с пустой единицей или с «%» таблицы)."""
    from ecodoc.core import waste_refdata as R
    return isinstance(s, dict) and (R.is_density_row(s) or R.is_foreign_unit(s.get("unit"))
                                    or R.is_ph_row(s))


def _explicit_mass_row(s) -> bool:
    """Строка с явной единицей массовой доли (waste_refdata.is_composition_unit:
    %, мг/кг, г/кг, доли) либо без единицы, но с заполненным полем percent
    (ИИ-запись). Строки в стороне (_aside_row) — нет."""
    from ecodoc.core import waste_refdata as R
    if not isinstance(s, dict) or _aside_row(s):
        return False
    u = str(s.get("unit") or "").strip()
    if u:
        return R.is_composition_unit(u)
    p = s.get("percent")
    return p is not None and not (isinstance(p, str) and not p.strip())


def _medium_row(s) -> bool:
    """Строка в единицах среды (концентрация мг/дм³, мг/л…; водородный
    показатель) — не плотность и не кратность ПДК."""
    from ecodoc.core import waste_refdata as R
    if not isinstance(s, dict) or R.is_density_row(s):
        return False
    u = str(s.get("unit") or "")
    return R.is_ph_row(s) or (R.is_foreign_unit(u) and not R.is_ratio_unit(u))


def _resolve_total(subs: list[dict]) -> list[dict]:
    """Сумма компонентов ≠ 100 % при сомнительных строках (у которых есть
    запасные варианты чтения): если РОВНО ОДИН набор вариантов даёт
    99,5–100,5 % — применить его (в записи остаётся пометка restored);
    иначе всё как прочитано. Служебные ключи alts/doubt убираются."""
    if not subs:
        return subs
    # строки плотности, концентраций среды и кратности ПДК сумму не составляют
    aside = {i for i, s in enumerate(subs) if _aside_row(s)}
    total = sum(s["value"] / (10_000.0 if s.get("unit") == "мг/кг" else 1.0)
                for i, s in enumerate(subs) if i not in aside)
    doubtful = [i for i, s in enumerate(subs) if s.get("alts") and i not in aside]
    if not is_complete(round(total, 2)) and doubtful and len(doubtful) <= 10:
        import itertools
        options = []
        for i in doubtful:
            options.append([subs[i]["value"]] + [v for v in subs[i]["alts"] if v != subs[i]["value"]])
        fixed = sum(subs[i]["value"] / (10_000.0 if subs[i].get("unit") == "мг/кг" else 1.0)
                    for i in range(len(subs)) if i not in doubtful and i not in aside)
        hits = []
        for combo in itertools.product(*options):
            if len(hits) > 1:
                break
            t = fixed + sum(combo)
            if 99.5 <= t <= 100.5 and any(v != subs[i]["value"] for i, v in zip(doubtful, combo)):
                hits.append(combo)
        if len(hits) == 1:
            for i, v in zip(doubtful, hits[0]):
                if v != subs[i]["value"]:
                    subs[i]["value"] = v
                    subs[i]["unit"] = "%"
                    subs[i]["restored"] = True
    for s in subs:
        s.pop("alts", None)
        s.pop("doubt", None)
    return subs


# ── строка реквизитов внутри зоны таблицы — не строка состава ──────────────
# ПЛ-7 (P2-1 шаг 1, P6-1, P8-60 шаг 1; волна ЗП-1): лист «Результат расчёта
# компонентного состава» ТБО, протокол № M-1 (объект А, FineReader, лист 3) —
# графа «Источник информации» строки 5 «Протокол № M-1-Отх от / 10
# августа 2626 г.» (OCR: 2626 вместо 2026) давала компонент «августа» 2626
# мг/кг (0,26 % в паспорте и справке ТБО); пакет серии K (объект Б,
# снимок -6) — строка места отбора «<город>, Муниципальный округ <имя>,
# ул. <имя>, участок 51» — компонент «…, участок» 51 %
# в шести протоколах (№ K-4: 51 + Штукатурка 100 = 151 %). Такие
# строки пропускаются, счётчик строк без наименования не растёт (это не
# потерянное наименование, а реквизит листа) — поэтому правило не в _junk_name.
_MONTH_FORMS = frozenset(
    [st + end for st in ("январ", "феврал", "апрел", "ма", "июн", "июл", "сентябр",
                         "октябр", "ноябр", "декабр")
     for end in ("ь", "й", "я", "е", "ю", "ем")]
    + [st + end for st in ("март", "август") for end in ("", "а", "е", "у", "ом")])
# «ю» FineReader читает двумя знаками: «31 инэля 2025» (лист 8 пакета серии M)
_OCR_YU = ("нэ", "но", "іо", "ио", "ю")
# полная строка-дата: «10 августа 2626 г.», «10 | августа 2026», «августа 2026 г.»
_DATE_LINE_RX = re.compile(
    r"^\W*(?:(?P<d>\d{1,2})\s*[|.\-–]?\s*)?(?P<mon>[A-Za-zА-Яа-яЁёІі]+)\s*[|,]?\s*"
    r"\d{4}\s*(?:г(?:од\w*)?\.?)?\W*$")


def _subst1(a: str, b: str) -> bool:
    """Слова одной длины, различающиеся не больше чем одной буквой (одна
    OCR-замена: «авгусга» — «августа», «охруг» — «округ»)."""
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) <= 1


def _ocr_key(s: str) -> str:
    """Строчные, латинские двойники OCR → кириллица, ё → е (знаки остаются)."""
    from ecodoc.core.waste_refdata import _OCR_HOMOGLYPHS
    return str(s or "").translate(_OCR_HOMOGLYPHS).lower().replace("ё", "е")


def _month_word(word: str) -> bool:
    """Наименование — целиком название месяца в любом падеже («августа»,
    «мая», «марте»), с допуском одной OCR-замены буквы у слов от 6 букв
    («авгусга») и чтения «ю» двумя знаками («инэля»). Слово, где месяц стоит
    внутри («Мартеновский шлак», «Майка»), — не месяц."""
    w = re.sub(r"[\s.,|:;]+", "", _ocr_key(word))
    if not w or not re.fullmatch(r"[а-яіѕ]+", w):
        return False
    variants = {w} | {w.replace(x, "ю") for x in _OCR_YU if x in w}
    for v in variants:
        if v in _MONTH_FORMS:
            return True
        if len(v) >= 6 and any(len(f) >= 6 and _subst1(v, f) for f in _MONTH_FORMS):
            return True
    return False


_PLACE_WORDS = ("санкт-петербург", "петербург", "москва", "город", "область", "район",
                "округ", "поселок", "деревня")
# «край» — место только как субъект РФ: прилагательное + «край» («Краснодарский
# край», «Пермского края», «в Хабаровском крае»); «Срезка края рулона» —
# кромка изделия, не адрес
_KRAI_RX = re.compile(r"[а-яіѕ]+(?:ск|цк)(?:ий|ого|ому|ом)\s+кра(?:й|я|ю|е)(?![а-яіѕ])")
# «Республика Татарстан», «Республики Карелия» (ревью ЗП-7: адрес другого
# региона начинается с субъекта РФ, а не с «г.»/«обл.»)
_PLACE_STEMS = ("муниципальн", "республик")
# ведущие части адреса, которые сами — ни имя отхода, ни место: почтовый
# индекс и страна («190000, г. …», «Россия, г. …», «РФ, … обл., …»)
_ADDR_LEAD_RX = re.compile(r"^\s*(?:\d{6}|россия|рф|российская\s+федерация)\s*\.?\s*$")
_PLACE_ABBR = ("г", "обл", "пос", "дер")
_ADDR_ABBR = ("ул", "пр", "наб", "пер", "уч", "д", "лит", "корп", "просп", "пр-т")
_ADDR_STEMS = ("улиц", "проспект", "набережн", "шоссе", "переул", "участок", "участк",
               "литер", "корпус", "кадастр", "дом")


def _word_is(tok: str, words, stems) -> bool:
    for w in words:
        if tok == w or (len(w) >= 5 and _subst1(tok, w)):
            return True
    for st in stems:
        if tok.startswith(st) or (len(st) >= 5 and len(tok) >= len(st)
                                  and _subst1(tok[:len(st)], st)):
            return True
    return False


def _address_name(name: str) -> bool:
    """Наименование — адрес места отбора/объекта: в одной части (между
    запятыми) есть слово места (Санкт-Петербург, Москва, «г.», город,
    область/обл., район, округ, муниципальн…, посёлок, деревня), в другой —
    слово адресной части (ул., улица, пр., проспект, наб., шоссе, пер.,
    участок/уч., дом/д., лит., корп., кадастров…). Слова места и адреса — с
    допуском одной OCR-замены буквы («охруг», «муницинальный»). «Бумага,
    картон», «Песок, гравий», «Грунт участка» — не адрес."""
    parts = [p for p in _ocr_key(name).split(",") if p.strip()]
    if len(parts) < 2:
        return False
    place, addr = set(), set()
    for i, part in enumerate(parts):
        has_place, has_addr = _place_addr_words(part)
        if has_place:
            place.add(i)
        if has_addr:
            addr.add(i)
    return any(i != j for i in place for j in addr)


def _place_addr_words(part: str) -> tuple[bool, bool]:
    """В части наименования (уже _ocr_key) есть (слово места, слово адресной
    части) — правила _address_name."""
    has_place = bool(_KRAI_RX.search(part))
    has_addr = False
    for m in re.finditer(r"([а-яіѕ]+(?:-[а-яіѕ]+)*)(\.?)", part):
        tok, dot = m.group(1), m.group(2)
        if _word_is(tok, _PLACE_WORDS, _PLACE_STEMS) or (dot and tok in _PLACE_ABBR):
            has_place = True
        if _word_is(tok, (), _ADDR_STEMS) or (dot and tok in _ADDR_ABBR) \
                or tok in ("улица", "шоссе"):
            has_addr = True
    return has_place, has_addr


def _drop_addr_lead(parts: list) -> list:
    """Части наименования без ведущих почтового индекса и страны («190000»,
    «Россия», «РФ», «Российская Федерация»): первая содержательная часть
    адреса — следующая за ними."""
    i = 0
    while i < len(parts) and (not str(parts[i]).strip() or _ADDR_LEAD_RX.match(str(parts[i]))):
        i += 1
    return list(parts[i:])


# голый номер дома во второй части адреса: «5», «5а», «5/2», «5 к. 1», «5
# корп. 2», «5 лит. А», «5 стр. 3» (по написанию как прочитано, без замены
# OCR-двойников: «6» не «б»)
_BARE_HOUSE_RX = re.compile(r"^\s*\d+[а-яё]?(?:/\d+)?(?:\s*(?:к|корп|лит|стр)\.?\s*\w+)?\s*$")


def _is_street(part: str) -> bool:
    """Часть наименования (уже _ocr_key) называет улицу: ул./улица, пр./
    проспект, наб./набережная, пер./переулок, шоссе, бульвар, проезд."""
    for m in re.finditer(r"([а-яіѕ]+(?:-[а-яіѕ]+)*)(\.?)", part):
        tok, dot = m.group(1), m.group(2)
        if (_word_is(tok, (), ("улиц", "проспект", "набережн", "шоссе", "переул", "бульвар", "проезд"))
                or (dot and tok in ("ул", "пр", "наб", "пер", "просп", "пр-т"))):
            return True
    return False


def _street_house(name: str) -> bool:
    """Чистый адрес без города: первая часть — улица («ул. Ленина», «улица
    Ленина», «пр. Мира»), а в одной из следующих частей — дом/участок с
    номером («д. 5», «дом 5», «уч. 3») либо, сразу за улицей, голый номер
    дома («ул. Ленина, 5», «Проспект Мира, 5а», «пр. Мира, 5/2»). Ведущие
    индекс и страна — не первая часть (_drop_addr_lead)."""
    raw = [p.strip() for p in str(name or "").lower().replace("ё", "е").split(",")]
    keys = _ocr_key(name).split(",")
    i = 0
    while i < len(keys) and (not keys[i].strip() or _ADDR_LEAD_RX.match(keys[i])
                             or _ADDR_LEAD_RX.match(raw[i])):
        i += 1
    pairs = [(k, r) for k, r in zip(keys[i:], raw[i:]) if k.strip()]
    if len(pairs) < 2 or not _place_addr_words(pairs[0][0])[1]:
        return False
    if any(_place_addr_words(k)[1] and re.search(r"\d", r) for k, r in pairs[1:]):
        return True
    return _is_street(pairs[0][0]) and bool(_BARE_HOUSE_RX.match(pairs[1][1]))


def requisite_row(name: str, idx: str = "", bare_value: bool = False, line: str = "") -> str:
    """Строка зоны таблицы — реквизит листа, а не строка состава; пусто —
    строка состава. «дата» — наименование целиком месяц и перед ним число
    1–31 (графа №) либо вся строка — дата «ДД <месяц> ГГГГ [г.]»; «адрес» —
    наименование-адрес (_address_name), а величина — голое число строки
    (без единицы и без «±»: «…, участок 51»)."""
    if _month_word(name):
        try:
            day = int(str(idx or "").strip(" .)|"))
        except ValueError:
            day = 0
        if 1 <= day <= 31:
            return "дата"
    for text in (line, name):
        m = _DATE_LINE_RX.match(text or "")
        if m and _month_word(m.group("mon")) and (not m.group("d") or 1 <= int(m.group("d")) <= 31):
            return "дата"
    if bare_value and _address_name(name):
        return "адрес"
    return ""


# строка зоны результатов, где OCR потерял наименование: «289000 |Протокол …»,
# «- 28,9 ± 2,0» — величина (с погрешностью/единицей) без слов перед ней
_UNNAMED_RX = re.compile(
    r"^\W{0,3}(?P<val>\d+(?:[.,]\d+)?)\s*(?:[±+#*]\s*\d+(?:[.,]\d+)?|%|мг/кг|г/кг|\|)")


def parse_rows(lines: list[str]) -> tuple[list[dict], str, str, int]:
    """Строки текста (OCR / текстовый слой) → (компоненты, единица по
    умолчанию, подсказка о методе, число строк с величиной без наименования).
    Разбираются только строки в зоне результатов: от шапки таблицы до
    примечаний/подписи.

    Зона закрылась «мягкой» подписью («Сотрудник…», «Примечания»,
    «Информация о сносках», «В соответствии с МИ»), не дав ни одной строки
    состава, — разбор ищет следующую шапку таблицы на том же листе (ЗП3-3):
    текстовый слой FineReader'а пакета лаборатории Л серии K (объект В, листы 18,
    27, 29) кладёт подпись «Результаты исследований (измерений)» /
    «Результаты компонентного состава отхода» в начало листа, следом —
    «Сотрудник, ответственный…», «Примечания», «Информация о сносках», и лишь
    потом саму таблицу («Наименование определяемого показателя (компонента)»
    и строки); раньше первая же подпись конца зоны обрывала разбор —
    «таблица состава на листе не прочитана» при прочитанных строках.
    Заново зона не открывается после «Конец протокола» / «Конец результата»
    и после шапки ДРУГОГО протокола (номер, которого не было в строках до
    закрытия зоны, или «Протокол … №» без прочитанного номера): таблица
    следующего протокола листа — не состав этого (ревью ЗП-3, B12)."""
    subs: list[dict] = []
    in_zone = False
    reopen = False              # зона закрылась «мягкой» подписью без строк состава
    before: list[str] = []      # строки до закрытия зоны: номер «своего» протокола
    unit_default = ""
    hint = ""
    unnamed = 0
    zone_text: list[str] = []
    for raw in _reassemble([norm_text(x) for x in lines]):
        line = raw.strip()
        if not line:
            continue
        if not in_zone:
            if reopen and _other_protocol_line(line, before):
                break                   # дальше — другой протокол листа
            if _ZONE_START.search(line):
                in_zone = True
                zone_text.append(line)
            if not reopen:
                before.append(line)
            continue
        if _ZONE_END.search(line):
            if subs or _ZONE_END_HARD.search(line):
                break
            in_zone = False             # пустая зона: таблица может идти ниже
            reopen = True
            continue
        if not reopen:
            before.append(line)
        zone_text.append(line)
        if re.search(r"морфологическ\w+\s+состав|химическ\w+\s+состав", line, re.I) \
                and not hint:
            hint = line
        m = _ROW_RX.match(line)
        if not m:
            um = _UNNAMED_RX.match(line)
            if um and not re.match(r"^\s*(19|20)\d{2}\b", line):
                unnamed += 1
            continue
        name = _clean_name(m.group("name"))
        # строка-дата («10 августа 2626 г.» в графе «Источник информации») и
        # строка-адрес («…, участок 51») — реквизит, не состав и не потерянное
        # наименование (ПЛ-7: P2-1, P8-60)
        bare = not (m.group("unit") or m.group("err") or m.group("val2")
                    or re.search(r"\d", m.group("rest") or ""))
        if requisite_row(name, m.group("idx") or "", bare, line):
            continue
        if _is_total(name):
            break                                   # «Итого» (и OCR «р Итеюо») — конец
        if (len(name) < 3 or _NOT_ROW.search(name) or len(name.split()) > 8
                or not re.search(r"[а-яёa-z]{3,}", name, re.I) or _junk_name(name)):
            if m.group("err") or m.group("unit") or m.group("val2"):
                unnamed += 1
            continue
        rest = (m.group("rest") or "").strip()
        if re.match(r"^[-–]\s*\d", rest):          # «М-27-2023»: число — часть шифра
            continue
        if re.match(r"^:\d", rest):
            continue        # «кад.зем.уч. NN:NN:NNNNNNN:NNNN» — кадастровый номер / время, не величина
        if re.match(r"^\(\s*\d", rest) or re.match(r"^\d{2,3}[-–]\d{2}[-–]\d{2}", rest):
            continue                                # «Иванова Мария 8(900)000-00-00» — телефон
        rest_words = re.findall(r"[А-Яа-яЁёA-Za-z]{4,}", rest)
        if rest_words and not _OK_REST.search(rest):
            continue
        val = _parse_num(m.group("val"))
        if val is None:
            continue
        if re.match(r"^\s*(19|20)\d{2}\s*$", m.group("val")) and not m.group("unit"):
            continue                                # год, а не содержание
        unit = _norm_unit(m.group("unit") or "")
        if m.group("unit") and not unit:
            # плотность / концентрация среды / кратность ПДК — единица как
            # прочитана (её узнают waste_refdata.is_density_unit / is_foreign_unit)
            unit = re.sub(r"\s+", " ", m.group("unit")).strip()
        raw2 = m.group("val2") or ""
        sub = _named_sub(name, val, unit)
        mi_m = re.search(rf"({_MI_CODE})", rest, re.I)
        if mi_m:
            sub["mi"] = _norm_mi(mi_m.group(1).strip(" .-"))
        if unit == "%" and not raw2 and not _has_sep(m.group("val")) and val > 100:
            # «% 186 + 13», «% [ 920 + 009» — запятая потеряна OCR (18,6; 92,0):
            # варианты сдвига для подбора суммы 100 % (_resolve_total)
            alts = _shifted_digits(_digits(m.group("val")))
            if alts:
                sub["alts"], sub["doubt"] = alts, True
        if raw2 and not unit:
            # две величины рядом: «26,1 | 261000» = % и мг/кг; «69 | 69000» —
            # запятая потеряна, восстанавливается по мг/кг
            v, u, alts, doubt = pair_value(m.group("val"), raw2)
            if v is not None:
                sub.update(value=v, unit=u)
                if alts:
                    sub["alts"] = alts
                if doubt:
                    sub["doubt"] = True
        subs.append(sub)
    zone = " ".join(zone_text).lower()
    if "мг/кг" in zone and "%" not in zone:
        unit_default = "мг/кг"
    elif "%" in zone or "масс" in zone or all(s["value"] <= 100 for s in subs if not _aside_row(s)):
        unit_default = "%"
    for s in subs:
        if not s["unit"]:
            # без явной единицы: содержание > 100 процентами быть не может —
            # это мг/кг (лист «Результат расчёта…» с потерянной шапкой)
            s["unit"] = "мг/кг" if (unit_default != "мг/кг" and s["value"] > 100) \
                else (unit_default or "%")
    subs = _resolve_total(subs)
    return subs, unit_default, hint, unnamed


def _other_protocol_line(line: str, before: list[str]) -> bool:
    """Строка листа после закрытой без строк состава зоны результатов —
    шапка другого протокола: номер протокола, которого нет в строках до
    закрытия зоны (`before`), или «Протокол … №» без прочитанного номера.
    Тот же номер (колонтитул «Протокол № … Стр. 2») — не другой протокол."""
    no = _protocol_no(line)[0]
    if not no:
        if not _PROTO_NO_LINE.search(line):
            return False
        # номер не по маске и без 3 цифр подряд («№ 45/24»): тот же, если
        # стоит в строке «протокол …» до закрытия зоны
        tok = re.search(r"(?:№|N[eo°])\s*([^\s,;]*\d[^\s,;]*)", line)
        t = tok.group(1).lower() if tok else ""
        return not (len(t) >= 2 and any(
            "протокол" in p.lower() and t in re.sub(r"\s+", "", p).lower() for p in before))
    for prev in before:
        pno = _protocol_no(prev)[0]
        if pno and same_protocol_no(no, pno):
            return False
    return True


_IDX_LINE = re.compile(r"^\s*\d{1,2}\s*[.)]?\s*$")
_VAL_LINE = re.compile(rf"^\s*{_NUM}\s*(?:[±+#*]\s*\d+(?:[.,]\d+)?)?\s*$")
# шифр методики измерений в графе МИ: «М-27-2023», «ПНД Ф 16.1:2.2:2.3:3.58-08»,
# «ГОСТ Р 58486-2019», «ФР.1.31.2008.04398», «РД 52.18.191-2018» (тот же
# набор, что waste_refdata._MI_MORPH / _MI_KHA)
_MI_CODE = (r"[МM]-\d+-\d{4}|ПНД\s*Ф\s*[\d.:\-]*\d|ГОСТ\s*(?:Р\s*)?[\d.\-]*\d|"
            r"ФР\.\s*[\d.]*\d|РД\s*52[\d.\-]*\d")
_MI_LINE = re.compile(rf"^\s*(?P<mi>{_MI_CODE})", re.I)
# продолжение шифра на следующей строке: «(изд. 6» / «2017 г.)»
_MI_TAIL = re.compile(r"^\s*(?:\(?\s*изд\.?[^)]*\)?|\d{4}\s*г\.?\s*\)?)\s*$", re.I)


def _reassemble(lines: list[str]) -> list[str]:
    """Текстовый слой PDF без линий таблицы: ячейки строки идут отдельными
    строками («1» / «Бумага» / «%» / «26,100 ± 0,026») — собрать их в одну.
    Шифр методики, идущий сразу за строкой величины («М-27-2023», «ПНД Ф
    16.1:2.2:2.3:3.58-08 (изд. 6» / «2017 г.)»), — графа МИ той же строки
    таблицы: присоединяется только сам шифр, продолжение («(изд. 6», «2017
    г.)») в шифр не входит и строкой состава не считается (ПЛ-8, P2-11:
    осадок, протокол № M-2, лист 5 — у влаги и нефтепродуктов ПНД Ф терялись)."""
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        # наименование, перенесённое на следующую строку («Гидроизоляция на
        # основе стекловолокна и» / «синтетического каучука 97,9 …»):
        # строка без цифр, оканчивающаяся союзом/предлогом/запятой, и
        # продолжение со строчной буквы — одна строка таблицы
        if (i + 1 < n and not re.search(r"\d", line) and len(line.split()) >= 2
                and re.search(r"(\s(и|на|из|с|в|по|для|от|или)|,)\s*$", line.strip(), re.I)
                and re.match(r"^\s*[а-яё]", lines[i + 1])):
            out.append(line.strip() + " " + lines[i + 1].strip())
            i += 2
            continue
        if _IDX_LINE.match(line) and i + 1 < n and not _VAL_LINE.match(lines[i + 1]):
            group = [line.strip()]
            j = i + 1
            while j < n and j - i <= 4:
                group.append(lines[j].strip())
                if _VAL_LINE.match(lines[j]):
                    break
                j += 1
            if _VAL_LINE.match(group[-1]) and len(group) >= 3:
                mi = _MI_LINE.match(lines[j + 1]) if j + 1 < n else None
                if mi:
                    group.append(mi.group("mi").strip(" .-"))
                    j += 1
                    k = 0
                    while k < 2 and j + 1 < n and _MI_TAIL.match(lines[j + 1]):
                        j += 1                      # «(изд. 6» / «2017 г.)»
                        k += 1
                out.append(" | ".join(group))
                i = j + 1
                continue
        out.append(line)
        i += 1
    return out


def _candidate(text: str) -> bool:
    return bool(text and _H_NAME.search(text) and _H_VALUE.search(text)
                and _ZONE_START.search(text))


def _parse_num(s) -> float | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    t = str(s).strip().replace(" ", "").replace(" ", "")
    if not t:
        return None
    if t.startswith("<") or t.lower().startswith("менее"):
        return 0.0
    # OCR-мусор перед числом («_ 79000», «‚ 82000», «: 68») — не значение
    t = re.sub(r"^[^\d<>]{1,3}(?=\d)", "", t)
    m = re.match(r"^[<>]?(\d+(?:[.,]\d+)?)", t)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


def _norm_unit(u: str) -> str:
    u = (u or "").lower().replace(" ", "")
    if "мг/кг" in u:
        return "мг/кг"
    if "г/кг" in u:
        return "г/кг"
    if "%" in u:
        return "%"
    if "пдк" in u or "одк" in u or "обув" in u:
        return ""               # «доли ПДК», «д. ПДК» — кратность, не доли единицы (PROT6-7)
    if "дол" in u or "д.ед" in u:
        return "доли"
    from ecodoc.core.waste_refdata import is_unit_fraction
    if is_unit_fraction(u):     # «д.е.» — то же правило, что detect_unit (T9-4)
        return "доли"
    return ""


def _clean_name(s: str) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip(" -–—|[]:;,.")
    return s


# ──────────────────────────── контекст протокола ────────────────────────────

def norm_text(s: str) -> str:
    """Мягкие/неразрывные дефисы и пробелы из текстового слоя PDF → обычные."""
    return (str(s or "").replace("\xad", "-").replace("‑", "-").replace("‐", "-")
            .replace("−", "-").replace("\xa0", " "))


def context_info(text: str, prev_text: str = "") -> dict:
    """Реквизиты протокола и отхода из текста страницы (и предыдущей):
    номер/дата/серия протокола, лаборатория и аттестат (по маске РОСС
    RU.0001.NNXXNN с OCR-правкой по маске, без справочника лабораторий;
    имя, прочитанное с латиницей-двойником, — ещё и в lab_raw),
    заказчик протокола (customer, customer_inn — «для ООО «…» (…ИНН …)»),
    акт приёмки проб, шифр пробы, даты работ (СР-СОСТ D1, D5, D12)."""
    info = {"protocol_no": "", "date": "", "lab": "", "lab_attestation": "",
            "object": "", "fkko": "", "method_doc": "", "customer": "",
            "customer_inn": "", "sample_act": "", "sample_act_date": "",
            "sample_id": "", "work_start": "", "work_end": "", "sample_place": ""}
    att_raw = ""
    place_seen = False
    for src, primary in ((norm_text(text), True), (norm_text(prev_text), False)):
        if not src:
            continue
        if not info["sample_place"] and not place_seen:
            # место отбора — со своего листа; с предыдущего, только если на
            # своём графы нет вовсе (ПЛ-9, P5-9 шаг 1)
            place, doubt = _sample_place(src)
            info["sample_place"] = place
            if doubt:
                place_seen = True
                info["sample_place_doubt"] = SAMPLE_PLACE_DOUBT
            elif place:
                info.pop("sample_place_doubt", None)
        if not info["protocol_no"]:
            no, date = _protocol_no(src)
            if no:
                info["protocol_no"], info["date"] = no, date
        elif not info["date"]:
            no, date = _protocol_no(src)
            if date and protocol_key(no) == protocol_key(info["protocol_no"]):
                info["date"] = date
        if not info["object"]:
            obj = _waste_name(src)
            if obj and (primary or len(obj) > 8):
                info["object"] = obj
        if not info["fkko"]:
            info["fkko"] = find_fkko(src)
        if not info["lab"]:
            raw_lab = _lab_raw(src)
            info["lab"] = _fix_lab(raw_lab) if raw_lab else ""
            if raw_lab and raw_lab != info["lab"]:
                # имя прочитано с латиницей-двойником — прочитанное хранится
                # (canonize_labs_majority: такое чтение уступает кириллице)
                info["lab_raw"] = raw_lab
        if not att_raw:
            m = _ATT_RX.search(src)
            if m:
                att_raw = m.group(0)
        if not info["method_doc"]:
            m = re.search(r"([МM]-\d+-\d{4}|ПНД\s*Ф\s*[\d.:\-]+|ФР\.\s*1\.\d+\.\d+\.\d+)", src)
            if m:
                info["method_doc"] = _norm_mi(m.group(1))
        if not info["customer"]:
            info["customer"], info["customer_inn"] = _customer(src)
        if not info["sample_act"]:
            act, act_date = _sample_act(src)
            if act:
                info["sample_act"], info["sample_act_date"] = act, act_date
        if not info["sample_id"]:
            info["sample_id"] = _sample_id(src)
        if not info["work_start"]:
            info["work_start"], info["work_end"] = _work_dates(src)
        if primary and not info["object"]:
            continue
    if not info["protocol_no"]:
        # шапка разорвана OCR — номер по акту приёмки проб того же листа
        no = _no_from_act(norm_text(text))
        if no:
            info["protocol_no"], info["no_from_act"] = no, True
    elif not is_lab_mask_no(info["protocol_no"]):
        # номер не по маске лаборатории, а усечённый OCR («№ 55501.26-1 ГОтх» —
        # «11-Отх» прочитано «1 ГОтх»; лист 33 «Результат расчёта» пакета
        # лаборатории Л объекта В), и акт приёмки проб того же листа называет номер,
        # который его продолжает («55501.26-11»): номер — по акту, дата — за
        # номером той же серии на листе (Х-286). Иначе лист уходил к
        # протоколу -1 (тот же ключ «55501-1») чужим чтением состава
        act_no = _no_from_act(norm_text(text))
        if act_no and _act_continues(info["protocol_no"], act_no):
            info["protocol_no"], info["no_from_act"] = act_no, True
            info["date"] = info["date"] or _date_after_series(norm_text(text), protocol_series(act_no))
    # аттестат — как прочитан (правка OCR только по маске); лаборатория по
    # номеру аттестата не подставляется: справочника лабораторий в программе
    # нет, имя, которого OCR на листе не прочитал, остаётся пустым
    info["lab_attestation"] = norm_attestation(att_raw, info["lab"])
    series = protocol_series(info["protocol_no"])
    if series:
        info["series"] = series
    return info


# аттестат аккредитации: «РОСС RU.0001.NNXXNN» (лаборатория Л), «РОСС
# RU.0001.NNNNNN»; OCR: «RU 0001.NNAYNN», «RU.0001.NN АУNN», «RU.0001.NNАУNС», «RU
# 0001NN», «RU.0001.NN» (обрезан), «RU 0001 NNАVNN» (СР-СОСТ D12).
# Хвост после «0001» — только по маске (волна ЗП-10, PROT9-1): NN + две
# заглавные буквы + одна-две цифры (OCR: «О/С» на месте цифры), NNNNNN или
# обрезанные цифры; строчные буквы хвостом не бывают. Иначе обрезанный номер
# склеивался со следующим словом шапки («…21 от 12.05» → «…21ОТ12», «…21\n
# ПРОТОКОЛ» → «…21ПР0Т») и выглядел полным. Ревью ЗП-10:
#   * буквы XX, за которыми идёт дата («…21 ДО 12.05.2020», «…21 ПО 12 мая»),
#     — не буквы хвоста; заглавное «ОТ» перед датой или отдельным словом — тоже;
#   * NN, пробел, XX — только если за буквами цифры номера («…21 АБ 12»), а не
#     следующее слово («…21 ИЛ ООО»);
#   * цифры хвоста не продолжаются датой («…5100 12.05.2016», «…21 2016 г.»);
#     NNNNNN — либо слитно, либо с разделителем в обоих местах;
#   * перевод строки (узкая ячейка шапки, текстовый слой FineReader): в начале
#     номера («РОСС\nRU.0001», «RU.\n0001») — один; перед хвостом и внутри него
#     — только если хвост полный по маске («…0001.\n21АБ12», «…21 АБ\n12»):
#     обрезанный кусок за переводом строки не берётся.
_ATT_H = r"[ \t•·]?"
_ATT_HN = r"(?:[ \t\r]*\n[ \t]*|[ \t•·]?)"
_ATT_MONTH = r"(?:январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр)"
# дата впереди: «12.05», «12/05», «12 мая»
_ATT_DATE_AHEAD = r"\d{1,2}(?:[./]\d|[ \t]+" + _ATT_MONTH + ")"
_ATT_XX = (r"(?![ОO][ТT](?:[ \t•·]|\d{1,2}[./]\d|(?![\dОСOC])))"
           r"(?![А-ЯA-Z]{2}\s*" + _ATT_DATE_AHEAD + r")[А-ЯA-Z]{2}")
# цифры после букв: хотя бы одна настоящая цифра («5С», «12»; не «ОО», «ОС»)
_ATT_D2 = r"(?=[ОСOC]?\d)[\dОСOC]{2}"
_ATT_D12 = r"(?=[ОСOC]?\d)[\dОСOC]{1,2}"
_ATT_STOP_A = r"(?![\dА-Яа-яЁёA-Za-z])(?![./]\d)"
_ATT_STOP_N = r"(?!\d)(?![./]\d)"


def _att_full(sep: str) -> str:
    """Полный хвост по маске: NNXXNN (разделитель между кусками — sep) или
    NNNNNN (слитно либо с разделителем в обоих местах)."""
    return (r"\d{2}" + sep + _ATT_XX + sep + _ATT_D2 + _ATT_STOP_A
            + r"|\d{2}(?:[ \t•·]\d{2}[ \t•·]\d{2}|\d{4})" + _ATT_STOP_N)


_ATT_FULL_TAIL = _att_full(_ATT_HN)
# полный хвост; обрезанный «NNXX[N]» — только слитно (буквы за NN без
# разделителя); обрезанные цифры
_ATT_TAIL = (_ATT_FULL_TAIL
             + r"|\d{2}" + _ATT_XX + r"(?:" + _ATT_H + _ATT_D12 + r")?" + _ATT_STOP_A
             + r"|\d{1,6}" + _ATT_STOP_N)
_ATT_TAIL_RX = re.compile(r"(?:[. \t•·\r]*\n[. \t•·]*(?P<full>" + _ATT_FULL_TAIL + r")"
                          r"|[. \t•·]*(?P<tail>" + _ATT_TAIL + "))")
_ATT_RX = re.compile(r"(?:Р[ОO]СС|POCC)[ \t\r]*\n?[ \t]*(?:[A-ZА-Я]{2})?[. \t\r]*\n?[. \t]*0001"
                     r"(?:[. \t•·\r]*\n[. \t•·]*(?:" + _ATT_FULL_TAIL + r")|[. \t•·]*(?:" + _ATT_TAIL + "))?"
                     # современная маска Росаккредитации «RA.RU.NNXXNN» и
                     # «RA.RU.NNNNNN» (протоколы других лабораторий) — ревью C1 № 8
                     r"|R[AА]\s?[.,]?\s?R[UВ]\s?[.,]?\s?(?:\d{2}\s?[А-ЯA-Z]{2}\s?\d{2}|\d{6})(?!\d)")
_ATT_RA_RX = re.compile(r"R[AА]\W{0,3}R[UВ]")
_ATT_TAIL_LAT = str.maketrans({"A": "А", "Y": "У", "B": "В", "C": "С", "E": "Е", "H": "Н",
                               "K": "К", "M": "М", "O": "О", "P": "Р", "T": "Т", "X": "Х",
                               "V": "У"})


def norm_attestation(raw: str, lab: str = "") -> str:
    """Аттестат по маске «№ РОСС RU.0001.<6 знаков>» (NNXXNN или NNNNNN).
    OCR-мусор правится: латиница в буквах → кириллица, «О/С» на местах цифр →
    «0», пробелы и точки внутри хвоста убираются. Номер ничем не дописывается
    и не заменяется: справочника аттестатов в программе нет, обрезанный или
    отличающийся хвост остаётся как прочитан («№ РОСС RU.0001.NN») — такой
    номер не проходит waste_refdata.attestation_complete, и потребитель
    печатает пометку «аттестат прочитан не полностью» (waste_passport). lab —
    для совместимости вызовов, на результат не влияет. Пусто — аттестата нет.
    Хвост после «0001» берётся по той же маске, что в _ATT_RX (_ATT_TAIL):
    слова за номером («от 12.05.2016», «выдан», следующая строка шапки) в него
    не попадают; без хвоста («РОСС RU.0001 от …») — пусто (волна ЗП-10)."""
    raw_s = str(raw or "").replace("\xa0", " ")
    s = re.sub(r"\s+", " ", raw_s).strip()
    if not s:
        return ""
    ra = _ATT_RA_RX.search(s)
    if ra:
        # «RA.RU.NNXXNN»: хвост NNXXNN (буквы — кириллица, OCR-латиница
        # правится) или NNNNNN; иное написание — как прочитано
        tail = re.sub(r"[^\dА-ЯA-Zа-яa-z]", "", s[ra.end():])[:6]
        chars = list(tail.translate(_ATT_TAIL_LAT).upper())
        for i, ch in enumerate(chars):
            if i in (0, 1, 4, 5) and ch in "ОС":
                chars[i] = "0"
        tail = "".join(chars)
        return "№ RA.RU." + tail if tail else ""
    m = re.search(r"0001", raw_s)
    tm = _ATT_TAIL_RX.match(raw_s, m.end()) if m else None
    tail = re.sub(r"[^\dА-ЯA-Z]", "", tm.group("full") or tm.group("tail")) if tm else ""
    tail = tail.translate(_ATT_TAIL_LAT).upper()
    # аттестат по маске «РОСС RU.0001.NNXXNN»: OCR-мусор правится по маске —
    # цифровые позиции NNXXNN / NNNNNN: «О» → «0», «С» → «0» (OCR «…NNXXNС» →
    # «…NNXXN0»); для одной лаборатории берётся самый полный номер её записей
    # (waste_refdata.best_attestation); обрезанный номер без полного двойника
    # остаётся как прочитан и идёт с пометкой «прочитан не полностью»
    chars = list(tail[:6])
    for i, ch in enumerate(chars):
        if i in (0, 1, 4, 5) and ch in "ОС":
            chars[i] = "0"
    tail = "".join(chars)
    return "№ РОСС RU.0001." + tail if tail else ""


# заказчик протокола: «ООО "Посредник" (…ИНН 7800000001…) для ООО "АЛЬФАСТРОЙ"
# (190000, …, ИНН 7800000002, ОГРН …)» — наша организация стоит после «для»;
# OCR: «для OOO», «ana ООО», «ддя ООО», «HHH/AHH 7800000002». Без «для» —
# первая организация после «Сведения о заказчике» (СР-СОСТ D1).
_CUSTOMER_FOR_RX = re.compile(
    r"(?:для|ana|ддя|дл[яa]|aля|fla)\s+(?P<name>(?:ООО|OOO|000|ОАО|ЗАО|ПАО|АО|AO|ИП|МУП|ГУП|ФГУП|ФБУЗ)"
    r"\s*[\"«“”„'][^\"«»“”„'\n]{2,60}[\"»“”„'])", re.I)
_CUSTOMER_ANY_RX = re.compile(
    r"сведени\w*\s+о\s+заказчик\w*\W{0,80}(?P<name>(?:ООО|OOO|000|ОАО|ЗАО|ПАО|АО|AO|ИП|МУП|ГУП|ФГУП|ФБУЗ)"
    r"\s*[\"«“”„'][^\"«»“”„'\n]{2,60}[\"»“”„'])", re.I | re.S)
_INN_NEAR_RX = re.compile(r"(?:ИНН|HHH|AHH|ИHH|ИНH|WINE|AНН)\W{0,6}(\d[\d ]{8,13}\d)")


def _customer(text: str) -> tuple[str, str]:
    """(заказчик протокола, его ИНН) из блока «Сведения о заказчике»."""
    from ecodoc.core.sanitize_records import normalize_org_name
    m = _CUSTOMER_FOR_RX.search(text) or _CUSTOMER_ANY_RX.search(text)
    if not m:
        return "", ""
    name = re.sub(r"\s+", " ", m.group("name")).strip()
    name = re.sub(r"^(?:OOO|000)\b", "ООО", name)
    name = re.sub(r"^AO\b", "АО", name)
    name = normalize_org_name(name)
    inn = ""
    tail = text[m.end():m.end() + 260]
    # ИНН заказчика — только в скобочном блоке сразу за именем («для ООО
    # «АЛЬФАСТРОЙ» (190000, …, ИНН 7800000002, ОГРН …)») либо до следующей
    # организации / слов лаборатории; без ИНН на листе — пусто, а не ИНН
    # лаборатории (ревью C1 № 10)
    stop = re.search(r"(?:ООО|OOO|ОАО|ЗАО|ПАО|АО|ИП|МУП|ГУП|ФГУП|ФБУЗ|ФГБУ)\s*[\"«“]|"
                     r"лаборатор|испытательн|аттестат|(?<![А-Яа-я])И[ЦЛ](?![А-Яа-я])", tail, re.I)
    if stop:
        tail = tail[:stop.start()]
    if tail.lstrip().startswith("("):
        close = tail.find(")")
        if close > 0:
            tail = tail[:close + 1]
    for im in _INN_NEAR_RX.finditer(tail):
        digits = re.sub(r"\D", "", im.group(1))
        if len(digits) in (10, 12):
            inn = digits
            break
    if not inn:
        im = re.search(r"(?<!\d)(\d{10})(?!\d)", tail)
        if im and re.search(r"ОГРН|OFPH|OT\s*PH|OГРН", tail):
            inn = im.group(1)
    return name, inn


def _sample_id(text: str) -> str:
    """«Регистрационный номер (шифр) пробы: 57701 -1» → «57701-1»."""
    m = re.search(r"(?:шифр\)?\s*пробы|пробы:)\W{0,12}(?P<id>\d{4,5}\s*[-–]\s*\d{1,2}\s*[тt]?)(?![\d.])",
                  text, re.I)
    if not m:
        return ""
    return re.sub(r"\s+", "", m.group("id")).replace("–", "-")


def _work_dates(text: str) -> tuple[str, str]:
    """Даты осуществления лабораторной деятельности: «начало 31 июля 2026 г.
    окончание 3 августа 2026 г.» → («31.07.2026», «03.08.2026»)."""
    ms = re.search(r"начало\W{0,6}(?P<d>" + _DATE_PAT + ")", text, re.I)
    me = re.search(r"окончани\w*\W{0,6}(?P<d>" + _DATE_PAT + ")", text, re.I)
    return (_norm_date(ms.group("d")) if ms else "", _norm_date(me.group("d")) if me else "")


# ── место отбора проб (ПЛ-9, P5-9 шаг 1; волна ЗП-1) ────────────────────────
# Бланк лаборатории Л: протокол состава — «Место образования/ накопления отходов*:»,
# протокол биотестирования — «Фактический адрес отбора проб/проведения
# измерений*:». OCR («Месю», «Metro», «огхолов*:», «отхолов*;») читает бланк
# двумя раскладками: (а) подпись и значение рядом, хвост подписи вклинивается
# между строками значения; (б) подписи столбцом, значения блоком ниже — там
# значение стоит между строкой контактов заказчика (ФИО и телефон) и строкой
# цели («Определение количественного состава…», «Исследование проб для
# подтверждения … класса»). Ничего не подставляется: графы нет — пусто;
# порядок блока не восстановлен — пусто и сомнение.
# части подписи и их OCR-формы (кэш площадок объектов А, Б и В):
# «накопления» — «накопйления», «наконления», «иакопления»,
# «накоплен ня» (не «Накопительная площадка» — это значение); «отходов» —
# «отхолов», «огхолов» (мн. ч.: «отхода*:» — подпись «Наименование вида отхода»,
# конец значения); «проведения» — «провеления», «провелення», «проведенми»;
# конец подписи — «*:», «*;», «*:;», «“:» (звёздочка прочитана кавычкой)
_PL_ACCUM = r"[нhи]ак[оa][пнй]?[а-яё]{0,3}?е[нh]\s?[ниh][яеe]"
_PL_WASTES = r"о[тгr]х\w{1,3}[вb]"
_PL_CONDUCT = r"пров[её][дл]\w*"
_PL_MEASURE = r"измер\w*"
_PL_END = r"\s*[)*“”\"'’]*\s*[:;]*"
_PLACE_LABEL = re.compile(
    r"(?:(?<![А-Яа-яЁёA-Za-z])[А-Яа-яЁёA-Za-z]{4,6}\s+образовани[яе]\s*/"
    r"|фактическ\w*\s+адрес\w*\s+отбор\w*(?:\s+проб\w*\s*/?\s*(?:" + _PL_CONDUCT
    + r"(?:\s+" + _PL_MEASURE + r")?)?)?)"
    r"(?:\s*" + _PL_ACCUM + r")?(?:\s*о[тгr]х\w{2,4})?\s*(?:[“”]\s*[:;]|\*)?\s*[:;]?", re.I)
# хвост подписи, вклинившийся в начало строки значения: «накопления», «отходов*:»,
# «огхолов*;», «иакопления отхолов“:»; у биотеста — «проб/проведения измерений*:»
# целиком или по частям («проб/провеления» ⏎ «измерений*:»), «проб/ MROBENCH ES»
# (латинский мусор OCR вместо «проведения»)
_PLACE_TAIL = re.compile(
    r"^\s*(?:" + _PL_ACCUM + r"\s*)?(?:" + _PL_WASTES + _PL_END + r"\s*)?"
    r"(?:проб\w*\s*/\s*(?:" + _PL_CONDUCT + r"|[A-Za-z]{3,}(?:\s+[A-Za-z]{1,3})?)?\s*|"
    + _PL_CONDUCT + r"\s*)?(?:" + _PL_MEASURE + _PL_END + r")?\s*", re.I)
# хвост подписи внутри строки значения («…по алдресу: проб/провеления измерений*:
# г. Санкт-…», «Санкт-иакопления отхолов“: Петербург») — только полные формы
_PLACE_TAIL_MID = re.compile(
    r"\s*(?:проб\w*\s*/\s*" + _PL_CONDUCT + r"(?:\s+" + _PL_MEASURE + r")?"
    r"|(?<![А-Яа-яЁё])" + _PL_CONDUCT + r"\s+" + _PL_MEASURE
    + r"|" + _PL_ACCUM + r"\s+" + _PL_WASTES + r")" + _PL_END + r"\s*", re.I)
# значение графы — место: слово площадки/адреса (иначе это не значение графы,
# а соседний текст листа — шапка лаборатории, подпись другой графы)
_SAMPLE_PLACE_WORDS = re.compile(
    r"площа\w*|адрес|санкт|петербург|москв|област|район|(?<![а-яё])ул\.|улиц|набережн|"
    r"(?<![а-яё])кад\.|кадастр|участ\w*|шоссе|проспект|(?<![а-яё])г\.\s*[А-ЯЁ]|город|"
    r"пос[её]л\w*|деревн|промзон|территор", re.I)
# строка контактов заказчика: ФИО и телефон («Иванова Мария 8(900)…»)
_CONTACT_RX = re.compile(
    r"(?m)^[^\n\d]*[А-ЯЁA-Z][а-яёa-z]{2,}\s+[А-ЯЁA-Z][а-яёa-z]{2,}[^\n\d]{0,12}"
    r"(?:8|\+7)\s*\(\s*\d{3}\s*\)\s*\d{3}[-\s]?\d{1,2}\S?[-\s]?\d{2}[^\n]*$")
# подпись «Наименование вида отхода*:» и её OCR-формы («Наименование Buia»,
# «Наименование Buna отхола*:», «НЕПМЕ"ОВПНПЕ вила» ⏎ … ⏎ «отхола*:»)
_KIND_LABEL = (r"наим\w*\s+(?:\S{1,3}\s+)?[вb][a-zа-яё]{2,4}\b"
               r"|(?<![а-яёa-z])(?:ви[дл]а|[вb][иu][дл1i][аa])(?:\s+о[тгr]х\w*|\s*$)")
# следующая подпись бланка — конец значения
_PLACE_STOP = re.compile(
    r"цел\w*\s+отбор|" + _KIND_LABEL + r"|акт\w*\s+пр[ия][её]мки|дата\s+поступлени|"
    r"код\s+(?:по|no)\s+фкко|состав\s+матер|определени\w*\s+количеств|исследовани\w*\s+проб|"
    r"регистрац|даты?\s+осу\w*|объект\w*\s+исслед|нормативн|сведени\w*\s+о\s+заказчик|"
    r"контактн\w*\s+данн|биотестируем|^\W*\S+\s*\*\s*[:;]|"
    # «Цель отбора проб/ проведения исследований» с искажённым первым словом
    # («Leas отбора проб/ провеления исслелований»), склеенная со строкой значения
    r"(?:(?<![A-Za-zА-Яа-яЁё])[A-Za-zА-Яа-яЁё]{2,6}\s+)?отбор\w*\s+(?:проб\w*\s*/|исслед)", re.I)
_PHONE_RX = re.compile(r"\d\s*\(\s*\d{3}\s*\)\s*\d{3}[-\s]?\d{2}[-\s]?\d{2}")
# телефон, искажённый OCR («5(900 pO0-0O-00», «8(90 0)000-00-00») — строка контактов
_PHONE_LOOSE = re.compile(r"\d\s*\(\s*\d{2}")
# реквизиты заказчика — строка над подписью не начало значения места
_CUSTOMER_ROW = re.compile(r"инн|огрн|юридическ|юрилическ|заказчик|для\s+ооо", re.I)
# строка цели (OCR: «Опрел‹лсние», «Onpencienne», «ОП!Ё‹‘ТЁЛСШС количественного…»,
# «Определение количественного стлана от хота»)
_PURPOSE_RX = re.compile(r"количеств\w*\s+\S{3,9}\s+от|определени\w*\s+количеств|"
                         r"проб\w*\s+для\s+подтвержд", re.I)
SAMPLE_PLACE_DOUBT = ("место отбора проб на листе не прочитано (графа есть, значение по "
                      "порядку бланка не восстановлено) — сверьте с протоколом")


def _join_place(lines: list[str]) -> str:
    out = ""
    for ln in lines:
        ln = re.sub(r"\s+", " ", ln).strip()
        if not ln:
            continue
        out = (out + ln) if out.endswith("-") else (out + " " + ln).strip()
    return out.strip(" ,;_|")


def _place_mid(part: str) -> str:
    """Хвост подписи внутри строки значения — только полные формы («проб/
    провеления измерений*:»); на месте вырезанного после переноса
    («Санкт-⟨хвост⟩Петербург») пробел не ставится; знаки OCR в начале строки
    («^: Петербург», отдельно стоящая кавычка «“ А Строительная…») — не
    значение (открывающая кавычка значения стоит вплотную к слову)."""
    part = _PLACE_TAIL_MID.sub(
        lambda m: "" if m.string[:m.start()].endswith("-") else " ", part)
    return re.sub(r"^(?:[\s^:;*|_~]|[“”\"](?=\s))+", "", part)


def _place_line(ln: str) -> str:
    """Строка значения без хвоста подписи: в начале строки — любые его части,
    внутри — полные формы (_place_mid)."""
    return _place_mid(_PLACE_TAIL.sub("", ln, count=1))


def _place_junk(part: str) -> bool:
    """Строка без кириллицы и цифр («rn aye ih», «ee», «—») — OCR-мусор, не
    строка значения."""
    return not re.search(r"[А-Яа-яЁё0-9]", part)


def _place_done(lines: list[str]) -> bool:
    """Значение кончилось: строка кончается точкой (не первая — «…по адресу:
    г.») или закрывающей кавычкой при открытой раньше («…5329)"»)."""
    last = lines[-1].rstrip()
    if re.search(r"\.\s*$", last) and len(lines) >= 2:
        return True
    return bool(re.search(r"[\"»”“]\s*[.)]?$", last)
                and len(re.findall(r"[\"«»“”]", " ".join(lines))) >= 2)


def _sample_place(text: str) -> tuple[str, bool]:
    """Текст графы «Место образования/ накопления отходов*:» (протокол
    состава) или «Фактический адрес отбора проб/проведения измерений*:»
    (биотест) как на листе, без подписи → (значение, сомнение). Графы на
    листе нет — ("", False); графа есть, а значение по раскладке бланка не
    найдено — ("", True). Ни адрес площадки из базы, ни адрес заказчика
    («Сведения о заказчике»: юридический адрес) не подставляются."""
    text = norm_text(text or "")
    m = _PLACE_LABEL.search(text)
    if not m:
        return "", False
    # (а) подпись и значение рядом: строки значения до следующей подписи; хвост
    # подписи («отходов*:», «накопления огхолов*;», «проб/провеления измерений*:»)
    # выбрасывается в начале и внутри строки; OCR-мусор без букв не дописывается;
    # конец — точка, закрывающая кавычка или следующая подпись (со строки, где
    # она склеена со значением, берётся часть до подписи)
    got: list[str] = []
    for ln in text[m.end():].split("\n")[:8]:
        head = _PLACE_TAIL.sub("", ln, count=1)
        st = _PLACE_STOP.search(head)
        part = _place_mid(head[:st.start()] if st else head)
        if not part.strip():
            if st:
                break
            continue
        if _PHONE_RX.search(part) or _PHONE_LOOSE.search(part):
            break
        if st:
            # часть до подписи — значение, только если похожа на место (адрес,
            # кадастровый номер), а не на искажённое начало подписи («НЕПМЕ"ОВПНПЕ вила»)
            if _SAMPLE_PLACE_WORDS.search(part) or re.search(r"\d{2}:\d{2}:\d{5,}", part):
                got.append(part)
            break
        if _place_junk(part):
            continue
        got.append(part)
        if _place_done(got):
            break
    # начало значения строкой выше подписи, оборванное переносом: «Строительная
    # площадка … по адресу: Санкт-» ⏎ «Место образования/ накопления отхолов*;
    # Петербург, …» — только если подпись с начала строки, а строка над ней —
    # место (не реквизиты и не контакты заказчика)
    ls = text.rfind("\n", 0, m.start()) + 1
    if got and not text[ls:m.start()].strip():
        prev = next((x for x in reversed(text[:ls].split("\n")) if x.strip()), "")
        if (prev.rstrip().endswith("-") and _SAMPLE_PLACE_WORDS.search(prev)
                and not (_PLACE_STOP.search(prev) or _PHONE_LOOSE.search(prev)
                         or _CUSTOMER_ROW.search(prev) or _PLACE_LABEL.search(prev))):
            got.insert(0, prev)
    value = _join_place(got)
    if _place_ok(value):
        return value[:400], False
    # (б) подписи столбцом, значения блоком ниже — значение стоит на том же
    # месте по порядку, что подпись в столбце: за строкой контактов заказчика
    # и до значения следующей подписи. Следующая подпись — «Цель отбора»
    # (лист протокола, биотест): до строки цели; «Наименование вида отхода»
    # (лист «Результат расчёта»): абзац до пустой строки. Иначе — не гадаем.
    rest = text[m.end():]
    nxt = next((ln for ln in (_PLACE_TAIL.sub("", x, count=1) for x in rest.split("\n"))
                if ln.strip()), "")
    ph = _CONTACT_RX.search(rest)
    if not ph:
        return "", True
    after = rest[ph.end():]
    if re.search(r"цел\w*\s+отбор", nxt, re.I):
        pu = _PURPOSE_RX.search(after)
        if not pu:
            return "", True
        # строка цели целиком («Исследование проб для подтверждения…»): её
        # первое слово перед совпадением — не хвост значения места
        ls = after.rfind("\n", 0, pu.start()) + 1
        if len(re.findall(r"[А-Яа-яЁёA-Za-z]{2,}", after[ls:pu.start()])) <= 1:
            after = after[:ls]
        else:
            after = after[:pu.start()]
    elif not re.search(_KIND_LABEL, nxt, re.I):
        return "", True
    # значение — первый абзац: до пустой строки либо до строки, которой
    # значение кончается точкой («…NN:NN:NNNNNNN:NNNN.») или закрывающей
    # кавычкой; дальше OCR-мусор и значения других граф (FineReader пустых
    # строк не ставит)
    block: list[str] = []
    for ln in after.split("\n"):
        if not ln.strip():
            if block:
                break
            continue
        if not block and len(ln.strip()) < 25 and not _SAMPLE_PLACE_WORDS.search(ln):
            continue                    # обрывок OCR перед значением («ннн ннна ее»)
        ln = _place_line(ln)
        if block and _place_junk(ln):
            continue                    # «rn aye ih» внутри блока
        block.append(ln)
        if re.search(r"\.\s*$", ln) or len(block) >= 4 or _place_done(block):
            break
    value = _join_place(block)
    if not _place_ok(value) or _PLACE_STOP.search(value):
        return "", True
    return value[:400], False


def _place_ok(value: str) -> bool:
    """Похоже на значение графы места: ≥ 10 кириллических букв, слово
    площадки/адреса, не оборвано на переносе («…по адресу: Санкт-»)."""
    return (len(re.findall(r"[А-Яа-яЁё]", value)) >= 10 and bool(_SAMPLE_PLACE_WORDS.search(value))
            and not value.rstrip().endswith("-"))


def protocol_series(no) -> str:
    """Серия (регистрационный номер договора/заявки) протокола по маске
    лаборатории: «55501.26-1-Отх» → «55501.26», «55502.26-2-ТОтх» → «55502.26»;
    у номеров других лабораторий — пусто. По серии различаются комплекты для
    разных заказчиков (серии N — организация А, серии M — организация Б)."""
    s = norm_protocol_no(no)
    m = re.match(r"^(\d{4,5})\.(\d{2})-", s)
    return f"{m.group(1)}.{m.group(2)}" if m else ""


def _act_continues(no, act_no) -> bool:
    """Номер act_no (по акту приёмки проб того же листа) — полный вариант
    усечённого OCR номера no: та же заявка, номер пробы no — начало номера
    пробы act_no и короче его («55501.26-1» → «55501.26-11-Отх»)."""
    kn, ka = protocol_key(no), protocol_key(act_no)
    return bool(kn[0] and kn[0] == ka[0] and kn[1] and ka[1] and kn[1] != ka[1]
                and ka[1].startswith(kn[1]) and "-" not in ka[1])


def _date_after_series(text: str, series: str) -> str:
    """Дата протокола за номером той же серии на листе («Протокол № 55501.26-1
    ГОтх от 24 августа 2026 г.» в графе «Источник информации»): номер — с
    OCR-шумом в номере пробы и суффиксе, не после «акт приёмки проб»; дата —
    самая частая из найденных. Пусто — если ни одной."""
    from collections import Counter
    m = re.match(r"^(\d{4,5})\.(\d{2})$", series or "")
    if not m:
        return ""
    found: Counter = Counter()
    for mm in re.finditer(r"(?:№|No|Ne)\s*(?P<a>\d{4,5})\s*[.,„‚']?\s*(?P<b>\d{2})(?![\d])[^\n]{0,16}?"
                          r"\s(?:от|oт)\s+(?P<date>" + _DATE_PAT + ")", text):
        if (mm.group("a"), mm.group("b")) != (m.group(1), m.group(2)):
            continue
        if _NOT_PROTO_BEFORE.search(text[max(0, mm.start() - 60):mm.start()]):
            continue                            # «акт приёмки проб № 55501 .26 -11 от …»
        d = _norm_date(mm.group("date"))
        if d:
            found[d] += 1
    return found.most_common(1)[0][0] if found else ""


def _no_from_act(text: str) -> str:
    """«Акт приёмки проб: № 55501.26-6 от …» на листе протокола СОСТАВА (есть
    зона результатов / морфологический состав, нет шапки биотеста) →
    «55501.26-6-Отх»; иначе пусто."""
    if not text or _BIO_HEAD.search(text) or not (
            _ZONE_START.search(text) or re.search(r"морфологическ\w+\s+состав", text, re.I)):
        return ""
    m = _ACT_NO_RX.search(text)
    if not m:
        return ""
    return f"{m.group('a')}.{m.group('b')}-{m.group('c')}-Отх"


_ATT_HOMOGLYPHS = str.maketrans({"A": "А", "Y": "У", "B": "В", "C": "С", "E": "Е",
                                 "H": "Н", "K": "К", "M": "М", "O": "О", "P": "Р",
                                 "T": "Т", "X": "Х"})


def find_fkko(text: str) -> str:
    """Код ФККО на странице: 11 цифр по маске каталога, проверенные
    core/fkko.check (структура + каталог). «00000000188» (хвост ИНН с
    переносом) кодом не считается; предпочтение — коду после слов
    «код по ФККО»."""
    from ecodoc.core import fkko as _fkko

    src = norm_text(text)
    cands: list[str] = []
    m = re.search(r"(?:код\w*\s+(?:по\s+)?[фo]кк[оo0]|фкко)\W{0,20}([\d  ]{11,25})", src, re.I)
    if m:
        cands.append(m.group(1))
    cands += [mm.group(1) for mm in _FKKO_RX.finditer(src)]
    seen: set[str] = set()
    for c in cands:
        code = norm_fkko(c)
        if len(code) != 11 or code in seen:
            continue
        seen.add(code)
        chk = _fkko.check(code)
        if chk.ok:
            return code
    return ""


def _protocol_no(text: str) -> tuple[str, str]:
    """Номер и дата протокола. Сначала — маска лаборатории (NNNNN.NN-N-Отх /
    -ТОтх; OCR-варианты «5550126-8-Отх», «55503.26-1-Orx»), не после слов
    «акт приёмки проб», «приказ», «ГОСТ»; затем прежний поиск «№ …» после
    слова «протокол». Дата — только стоящая сразу за номером («от 17 августа
    2026 г.»), иначе пусто: дата акта приёмки проб — не дата протокола."""
    best = None
    for mm in _PROTO_MASK.finditer(text):
        before = text[max(0, mm.start() - 60):mm.start()]
        if _NOT_PROTO_BEFORE.search(before):
            continue
        no = _mask_no(mm)
        after = text[mm.end():mm.end() + 60]
        dm = re.match(r"\W{0,4}(?:от|oт|ot)?\s*(?P<date>" + _DATE_PAT + ")", after, re.I)
        date = _norm_date(dm.group("date")) if dm else ""
        weight = (2 if re.search(r"протокол", before, re.I) else 1) + (1 if date else 0)
        if best is None or weight > best[0]:
            best = (weight, no, date)
    if best is not None:
        return best[1], best[2]
    m = _PROTOCOL_HEAD.search(text)
    windows = []
    if m:
        windows.append(text[m.start():m.start() + 400])
    # «протокол исследований (измерений) № 77701.25-1-Отх от 19 декабря 2025 г.»
    windows.append(text)
    for win in windows:
        # номер другой лаборатории: «1234/56», «12345-67/89», «125/Б-24»,
        # «ПР-45» — цифры, «/», дефисы и короткие буквенные части; за
        # номером — «от <дата>» (ревью Opus К3: «/» обрезал номер до «1234»)
        for mm in re.finditer(r"(?:№|No|Ne|N[°o])\s*(?P<no>(?:\d(?:[\d .]*\d)?|[А-ЯA-Z]{1,4}(?=\s*[-–/]\s*\d))"
                              r"(?:\s*[-–/]\s*(?:\d+(?:\.\d+)?|[А-Яа-яA-Za-z]{1,6}(?![а-яa-z])))*)"
                              r"\s*(?:от\s+(?P<date>" + _DATE_PAT + r"))?",
                              win):
            before = win[:mm.start()]
            if not (m or "протокол" in before.lower()[-120:]):
                continue
            if _NOT_PROTO_BEFORE.search(before[-60:]):
                continue                       # «приказ … № 158», «акт приёмки проб № …»
            no = mm.group("no")
            tail = win[mm.end("no"):]
            # номер, разорванный переносом строки OCR: «№ 77701» / «.25 -1 -Отх»
            cont = re.match(r"\s*\n\s*([.\-–]\s*\d[\d .\-–]*(?:[А-Яа-яA-Za-z]{1,6})?)", tail)
            if cont:
                no += cont.group(1)
            no = norm_protocol_no(no)
            # «№ 1» посреди текста — не номер; «№ 5-Отх», «№ 20002.25-1-Отх» — номер
            if _fallback_no_ok(no):
                return no, _norm_date(mm.group("date") or "")
    return "", ""


def _fallback_no_ok(no: str) -> bool:
    """Номер, найденный запасным поиском «№ …», похож на номер протокола:
    маска лаборатории, либо ≥ 3 цифр подряд («1234/56», «125/Б-24»), либо
    буквенный префикс с ≥ 2 цифрами («ПР-45»), либо «5-Отх». Номер
    помещения «2-Н-17» из адреса лаборатории (лаборатория Л, лист реквизитов) — нет
    (СР-СОСТ D3)."""
    if not no:
        return False
    if is_lab_mask_no(no) or re.search(r"\d{3,}", no):
        return True
    if re.match(r"^[А-ЯA-Z]{1,4}-\d{2,}", no):
        return True
    if re.match(r"^\d{1,2}-Т?Отх$", no, re.I):
        return True
    return False


def _mask_no(mm) -> str:
    suf = re.sub(r"\s+", "", mm.group("suf"))
    suf = "ТОтх" if suf[0] in "ТT" else "Отх"
    no = f"{mm.group('a')}.{mm.group('b')}-{mm.group('c')}"
    if mm.group("d"):
        no += f"-{mm.group('d')}"
    return f"{no}-{suf}"


def protocol_key(no) -> tuple[str, str]:
    """Ключ для сопоставления номеров в разном написании: («55501», «1») для
    «55501.26-1-Отх», «55501 .26 -1», «5550126-1-Отх» и ИИ-варианта «55501-1»."""
    s = norm_protocol_no(no).lower()
    if not s:
        return ("", "")
    m = re.match(r"^(\d{5})\.?(\d{2})?-(\d{1,2})(?:-(\d{1,2}))?(?:-|$)", s)
    if m:
        return (m.group(1), m.group(3) + (f"-{m.group(4)}" if m.group(4) else ""))
    return (s, "")


def norm_protocol_no(s: str) -> str:
    """«55501 .26 -1 -Отх» → «55501.26-1-Отх»; OCR-суффиксы «-Orx», «-TOrx»
    → «-Отх», «-ТОтх»; «5550126-8-Отх» (потеряна точка) → «55501.26-8-Отх»."""
    s = re.sub(r"\s+", "", str(s or ""))
    s = s.replace("–", "-").strip("-.,")
    s = re.sub(r"-[ТT][ОOоo0][тrтTг][хxХX]$", "-ТОтх", s)
    s = re.sub(r"-[ОOоo0][тrтTг][хxХX]$", "-Отх", s)       # «-Огх», «-Orx» (OCR)
    # «-Oix» (FineReader, «Морф лом черн мет.pdf» лист 3, объект А):
    # средняя буква суффикса прочитана любой буквой — суффикс по маске
    # NNNNN.NN-N-<О><1–2 буквы><х>
    s = re.sub(r"^(\d{4,5}\.\d{2}-\d{1,2}(?:-\d{1,2})?)-([ТT])?[ОOоo0][A-Za-zА-Яа-я]{1,2}[хxХX]$",
               lambda m: m.group(1) + ("-ТОтх" if m.group(2) else "-Отх"), s)
    s = re.sub(r"^(\d{5})(\d{2})-", r"\1.\2-", s)
    return s


# ЗП3-3 (объект В, пакет лаборатории Л серии K, лист 30 «Результат расчёта»):
# FineReader прочитал «№ 55501.26-10-Отх» как «55501.26-Ю-Отх» — «10» слилось
# в «Ю». Номер пробы N в серии лаборатории «<заявка>.<год>-<N>-(Т)Отх» — 1–2
# цифры; буква-двойник цифры на месте N — ошибка OCR, а не другой номер: такой
# номер равен цифровому (same_protocol_no), а запись с ним получает цифры
# (fix_ocr_series_numbers) — иначе неверный номер уходил в паспорт, V класс,
# запрос ТУ и инвентаризацию, а ИИ-запись с верным номером отклонялась как
# «состав чужого протокола».
_OCR_DIGIT_TWINS = {"Ю": "10", "О": "0", "о": "0", "O": "0", "o": "0", "З": "3",
                    "б": "6", "I": "1", "l": "1", "|": "1", "В": "8", "S": "5"}
_TWIN_NO_RX = re.compile(r"^(?P<head>\d{4,5}\.\d{2})-(?P<n>[0-9ЮОоOoЗбIl|ВS]{1,2})"
                         r"(?P<tail>(?:-\d{1,2})?-Т?Отх)$")
OCR_NO_FIXED = "номер исправлен: OCR"


def ocr_series_digits(no) -> tuple[str, str]:
    """(номер цифрами, прочитанный номер пробы) для номера серии лаборатории,
    где номер пробы N прочитан с OCR-двойником цифры (Ю→10, О/о→0, З→3,
    б→6, I/l/|→1, В→8, S→5): «55501.26-Ю-Отх» → («55501.26-10-Отх», «Ю»).
    Номер без двойников, не по маске серии или с N вне 1–99 — ("", "")."""
    m = _TWIN_NO_RX.match(norm_protocol_no(no))
    if not m or m.group("n").isdigit():
        return "", ""
    raw = m.group("n")
    digits = "".join(_OCR_DIGIT_TWINS.get(ch, ch) for ch in raw)
    if not digits.isdigit() or not 1 <= len(digits) <= 2 or int(digits) < 1:
        return "", ""
    return f"{m.group('head')}-{digits}{m.group('tail')}", raw


def _act_key(act) -> tuple[str, str]:
    """Ключ (заявка, проба) номера акта приёмки проб записи («№ 55501.26-10 от
    14.08.2026» → («55501», «10»)); акт на несколько проб («55502.26-1-4») и
    пустой — ("", "")."""
    s = re.sub(r"^\W*(?:№|no|n)?\s*", "", str(act or ""), flags=re.I)
    s = re.split(r"\s+(?:от|oт)\s+", s, maxsplit=1)[0]
    k = protocol_key(s)
    return k if k[1].isdigit() else ("", "")


def _act_no_text(act) -> str:
    """Номер акта приёмки проб без «№» и даты: «№ 55501.26-11 от 14.08.2026» →
    «55501.26-11»."""
    s = re.sub(r"^\W*(?:№|no|n)?\s*", "", str(act or ""), flags=re.I)
    return re.split(r"\s+(?:от|oт)\s+", s, maxsplit=1)[0].strip()


def _scrub_raw_no(rec: dict) -> None:
    """После исправления номера (или пометки ocr_no_unsure): строка о
    неполноте — по текущему номеру (incomplete_note), прочитанный номер с
    OCR-двойником в прочих пометках — заменён номером записи (у записи с
    сомнением — серией без номера пробы)."""
    raw = str(rec.get("protocol_no_raw") or "")
    if rec.get("incomplete") and str(rec.get("note") or "").strip():
        _refresh_note(rec)
    if raw and raw in str(rec.get("note") or ""):
        repl = _no_label(dict(rec, protocol_no=raw) if rec.get("ocr_no_unsure") else rec)
        rec["note"] = str(rec["note"]).replace(raw, repl)


def _mark_act_clash(rec: dict) -> bool:
    """CR-1 (Х-237 × Х-239): номер серии лаборатории прочитан цифрами
    («55501.26-10-Отх»), а акт приёмки проб этой же записи (тот же лист, та же
    заявка) называет другой номер пробы (№ 55501.26-11) — чей это протокол, не
    ясно: номер как прочитан (догадки нет), в protocol_no_raw, сомнение
    ocr_no_unsure и пометка «… номер не ясен — проверьте протокол». Иначе
    запись -10 с актом -11 без сомнения вливалась в протокол -10 соседнего
    листа (same_protocol, merge_into). Акт на несколько проб, номер по акту
    (no_from_act), биотест — не трогаются. Акт — только со своего листа
    (_own_act): акт, взятый разбором с предыдущего листа, — акт другого
    протокола, не повод для сомнения. True — запись помечена."""
    no = norm_protocol_no(rec.get("protocol_no"))
    if (not is_lab_mask_no(no) or rec.get("no_from_act") or rec.get("ocr_no_unsure")
            or is_biotest_kind(rec.get("kind"))):
        return False
    key, act = protocol_key(no), _act_key(_own_act(rec))
    if not (key[1] and act[1] and act[0] == key[0] and act != key):
        return False
    rec["protocol_no_raw"] = no
    rec["ocr_no_unsure"] = True
    _scrub_raw_no(rec)
    page = rec.get("page") if isinstance(rec.get("page"), int) else 0
    where = f"на листе {page}" if page else "на листе"
    rec["note"] = "; ".join(x for x in (
        str(rec.get("note") or ""),
        f"номер пробы {where} прочитан как «{key[1]}», акт приёмки проб — "
        f"{_act_no_text(rec.get('sample_act'))}: номер не ясен — проверьте протокол") if x)
    return True


# чтение повторного OCR, у которого акт приёмки проб взят разбором с
# ПРЕДЫДУЩЕГО листа (на своём листе акта нет): служебная пометка reocr_pages →
# apply_reocr, в базу не попадает (apply_reocr её снимает)
_ACT_NOT_OWN = "_act_not_own"


def _own_act(rec: dict) -> str:
    """Акт приёмки проб записи со своего листа: у чтения reocr_pages с актом
    предыдущего листа (_ACT_NOT_OWN) — пусто."""
    if not isinstance(rec, dict) or rec.get(_ACT_NOT_OWN):
        return ""
    return str(rec.get("sample_act") or "")


def _act_clashes(no, act) -> bool:
    """Номер серии лаборатории no и акт приёмки проб act одной заявки
    называют разные номера пробы (акт одной пробы; акт на несколько проб и
    пустой — не противоречат)."""
    key, ak = protocol_key(no), _act_key(act)
    return bool(key[1] and ak[1] and ak[0] == key[0] and ak != key)


SERIES_ACT_CLASH_NOTE = "серия номера на листе не совпадает с актом приёмки проб"


def _digit_lost(a: str, b: str) -> bool:
    """Строка цифр a — это b с одной потерянной цифрой (или наоборот):
    «5501» ↔ «55501». Замена цифры («55501» ↔ «55601») — не потеря: так
    отличаются соседние заявки одной лаборатории."""
    if not (a.isdigit() and b.isdigit()) or abs(len(a) - len(b)) != 1:
        return False
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def _series_act_clash(rec: dict, pool: list) -> str:
    """Серия номера протокола записи расходится с серией акта приёмки проб
    этой же записи на одну потерянную/лишнюю цифру номера заявки («5501.26»
    при акте № 55501.26-1-3), а в pool (записи файла или базы) есть протоколы
    серии акта: номер акта её подтверждает. Возвращает номер акта без «№» и
    даты либо "".

    Серию подтверждают только ПРИНЯТЫЕ записи pool: отклонённые (шапка без
    строк header_only, мусор) и записи с сомнением в номере — нет. Если в
    pool есть принятая запись серии САМОГО номера (кроме этой), у которой
    акт ПРОЧИТАН и его серия равна серии её номера, — сбой OCR в акте, а не
    в номере: сомнения нет (биотест № 55501.26-2-ТОтх с актом, прочитанным
    «5501.26-1-3», при протоколе 55501.26-1-ТОтх файла с актом 55501.26-1-3).
    Запись без акта серию номера не подтверждает: сбой OCR повторяется по
    листам, и номер «5501.26-3-ТОтх» без прочитанного акта — такой же
    сомнительный, как «5501.26-2-ТОтх» (ревью ЗП-7)."""
    no = norm_protocol_no(rec.get("protocol_no"))
    act_no = _act_no_text(rec.get("sample_act"))
    ms = re.match(r"^(\d{4,5})\.(\d{2})-", no)
    ma = re.match(r"^(\d{4,5})\.(\d{2})-", act_no)
    if not (ms and ma) or ms.group(2) != ma.group(2) or not _digit_lost(ms.group(1), ma.group(1)):
        return ""
    series = f"{ma.group(1)}.{ma.group(2)}"
    own_series = f"{ms.group(1)}.{ms.group(2)}"

    def accepted(x) -> bool:
        return (isinstance(x, dict) and x is not rec and not x.get("rejected")
                and not x.get("header_only") and not x.get("ocr_no_unsure")
                and is_lab_mask_no(x.get("protocol_no")))

    def own_series_sure(x) -> bool:
        if protocol_series(x.get("protocol_no")) != own_series:
            return False
        xa = re.match(r"^(\d{4,5}\.\d{2})-", _act_no_text(x.get("sample_act")))
        return bool(xa) and xa.group(1) == own_series

    pool = [x for x in pool or [] if accepted(x)]
    if any(own_series_sure(x) for x in pool):
        return ""
    if not any(protocol_series(x.get("protocol_no")) == series for x in pool):
        return ""
    return act_no


def mark_series_act_clash(recs: list, pool: list | None = None) -> int:
    """F:prot-5: у записей разбора (состав и биотест) номер серии лаборатории,
    серия которого расходится с серией акта приёмки проб этой же записи на
    одну потерянную/лишнюю цифру номера заявки, при протоколах серии акта в
    pool (по умолчанию — те же recs: файл; merge_into передаёт базу), — номер
    не ясен: ocr_no_unsure, protocol_no_raw (номер как прочитан, не
    исправляется — догадки нет), пометка «серия номера на листе не совпадает с
    актом приёмки проб № …: номер не ясен — проверьте протокол». Биотест с
    потерянной цифрой серии («5501.26-3-ТОтх» при акте № 55501.26-1-3 и
    протоколах 55501.26-1/-2-ТОтх того же файла) иначе печатался в чистовой
    инвентаризации. Записи с сомнением, номером по акту
    (no_from_act) и не по маске лаборатории не трогаются. Возвращает число
    помеченных записей (изменяет на месте)."""
    pool = list(recs or []) if pool is None else list(pool)
    n = 0
    for rec in recs or []:
        if (not isinstance(rec, dict) or rec.get("ocr_no_unsure") or rec.get("no_from_act")
                or rec.get("method") != METHOD or not is_lab_mask_no(rec.get("protocol_no"))):
            continue
        act_no = _series_act_clash(rec, pool)
        if not act_no:
            continue
        rec["protocol_no_raw"] = norm_protocol_no(rec.get("protocol_no"))
        rec["ocr_no_unsure"] = True
        # «номер не ясен» — общий признак пометки сомнения: повторный OCR, снявший
        # сомнение (_resolve_unsure_no), убирает её вместе с сомнением
        note = f"{SERIES_ACT_CLASH_NOTE} № {act_no}: {_NO_UNSURE_NOTE} — проверьте протокол"
        if note not in str(rec.get("note") or ""):
            rec["note"] = "; ".join(x for x in (str(rec.get("note") or ""), note) if x)
        n += 1
    return n


def fix_ocr_series_numbers(recs: list[dict], page_texts: list[str] | None = None,
                           only: list[dict] | None = None, act_clash: bool = False) -> int:
    """Записи одного файла с номером серии лаборатории, где номер пробы
    прочитан с OCR-двойником цифры («55501.26-Ю-Отх»), — номер цифрами
    («55501.26-10-Отх»), прочитанный — в protocol_no_raw, пометка «номер
    исправлен: OCR «Ю» → «10»» со свидетелями. Исправляется, только когда у
    прочих записей той же серии в файле номер пробы — цифры, либо номер
    подтверждает свидетель: акт приёмки проб этой же записи (тот же лист)
    или шапка соседнего листа той же серии (±2 листа: лист протокола
    «№ 55501.26-10-Отх» рядом с листом «Результат расчёта»). Акт этой же
    записи с другим номером пробы — расхождение: номер не меняется (догадки
    нет), прочитанный номер — в protocol_no_raw, запись помечается
    ocr_no_unsure (same_protocol не сливает её с цифровым двойником), в note
    сомнение. Сырого номера с OCR-двойником в note нет ни в одной пометке
    (Х-238, Х-239): note печатается в пометку неполного состава справки и
    паспорта, а прочитанный номер хранится в protocol_no_raw.
    act_clash — номер цифрами, у которого акт этой же записи называет другой
    номер пробы, — тоже сомнение (_mark_act_clash, CR-1). Только для чтений
    одного листа (apply_reocr: акт и номер — с одного листа FineReader'а);
    при разборе файла акт берётся и из окна соседнего текста (Word-копия
    пакета лаборатории Л: у листа 24 № -2 — акт -3 следующего протокола), там
    правило дало бы ложные сомнения.
    only — исправлять только эти записи (прочие в recs — свидетели:
    apply_reocr, Х-237). Возвращает число исправленных записей (изменяет на
    месте)."""
    pages = list(page_texts or [])
    fixed = 0
    targets = recs if only is None else only
    pool = list(recs or []) + [r for r in (only or []) if not any(r is x for x in recs or [])]
    for rec in targets or []:
        if not isinstance(rec, dict) or rec.get("ocr_no_unsure"):
            continue
        new, raw = ocr_series_digits(rec.get("protocol_no"))
        if not new:
            if act_clash:
                _mark_act_clash(rec)    # номер цифрами, акт — другой номер пробы (CR-1)
            continue
        key, series, me = protocol_key(new), protocol_series(new), src_file(rec.get("_src"))
        page = rec.get("page") if isinstance(rec.get("page"), int) else 0
        peers = [r for r in pool if r is not rec and isinstance(r, dict)
                 and src_file(r.get("_src")) == me and is_lab_mask_no(r.get("protocol_no"))
                 and protocol_series(r.get("protocol_no")) == series]
        witness: list[str] = []
        act = _act_key(rec.get("sample_act"))
        if act[1] and act[0] == key[0]:
            if act != key:
                # Х-239: номер пробы на листе и в акте расходятся — чей это
                # протокол, не ясно: номер как прочитан, запись отдельная
                rec["protocol_no_raw"] = norm_protocol_no(rec.get("protocol_no"))
                rec["ocr_no_unsure"] = True
                _scrub_raw_no(rec)
                where = f"на листе {page}" if page else "на листе"
                rec["note"] = "; ".join(x for x in (
                    str(rec.get("note") or ""),
                    f"номер пробы {where} прочитан нечётко (OCR), акт приёмки проб — "
                    f"{_act_no_text(rec.get('sample_act'))}: номер не ясен — проверьте протокол") if x)
                continue
            witness.append(f"акт приёмки проб {rec.get('sample_act')}")
        for r in peers:
            rp = r.get("page")
            if (isinstance(rp, int) and page and abs(rp - page) <= 2
                    and protocol_key(r.get("protocol_no")) == key):
                witness.append(f"лист {rp} № {norm_protocol_no(r.get('protocol_no'))}")
        for j in (page - 1, page + 1, page - 2, page + 2):
            if not page or not 1 <= j <= len(pages) or any(f"лист {j} " in w for w in witness):
                continue
            pno, _d = _protocol_no(norm_text(pages[j - 1] or ""))
            if is_lab_mask_no(pno) and protocol_key(pno) == key:
                witness.append(f"лист {j} № {pno}")
        far_same = [r for r in peers if protocol_key(r.get("protocol_no")) == key
                    and not (isinstance(r.get("page"), int) and page and abs(r["page"] - page) <= 2)]
        if not witness and (not peers or far_same):
            # нет ни цифровых номеров серии в файле, ни свидетеля — либо тот же
            # номер стоит у далёкого листа (другой протокол?): номер как прочитан
            continue
        digits = new.split("-")[1] if new.count("-") >= 2 else new
        rec["protocol_no_raw"] = norm_protocol_no(rec.get("protocol_no"))
        rec["protocol_no"] = new
        # прочитанный номер — только в protocol_no_raw: note уходит в docx
        # (пометка неполного состава), «55501.26-Ю-Отх» там быть не должно (Х-238)
        _scrub_raw_no(rec)
        rec["note"] = "; ".join(x for x in (
            str(rec.get("note") or ""),
            f"{OCR_NO_FIXED} «{raw}» → «{digits}»"
            + (f" (подтверждают: {', '.join(witness)})" if witness else "")) if x)
        fixed += 1
    return fixed


def _norm_date(s: str) -> str:
    s = re.sub(r"\s*[|\-–]\s*", " ", (s or "").strip())   # «10 | августа» → «10 августа»
    if not s:
        return ""
    if re.match(r"^\d{2}\.\d{2}\.\d{4}$", s):
        return s
    m = re.match(r"^(\d{1,2})\s+([а-яёa-z]+)\s+(\d{4})$", s.lower())
    if not m:
        return ""
    mon = next((n for k, n in _MONTHS.items() if m.group(2).startswith(k)), 0)
    if not mon:
        # OCR-искажение месяца («амукта», «ввгуста») — ближайшее название,
        # иначе дата не берётся вовсе (лучше пусто, чем мусор в документе)
        import difflib
        best = max(_MONTHS_FULL, key=lambda mm: difflib.SequenceMatcher(
            None, m.group(2), mm).ratio())
        if difflib.SequenceMatcher(None, m.group(2), best).ratio() < 0.6:
            return ""
        mon = _MONTHS_FULL.index(best) + 1
    return f"{int(m.group(1)):02d}.{mon:02d}.{m.group(3)}"


_MONTHS_FULL = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля",
                "августа", "сентября", "октября", "ноября", "декабря")


def _junk(line: str) -> bool:
    """Строка OCR-мусора: букв кириллицы меньше 60 % значимых символов."""
    s = re.sub(r"\s+", "", line)
    if not s:
        return True
    cyr = len(re.findall(r"[а-яёА-ЯЁ]", s))
    return cyr / len(s) < 0.6


# вместо наименования отхода прочитано название лаборатории: текстовый слой
# FineReader'а листа 29 пакета лаборатории Л (объект В) ставит «Испытательный Центр
# ООО "<имя лаборатории>"» сразу за подписью «Наименование вида отхода*:» (ревью ЗП-3, B12)
_LAB_NAME_RX = re.compile(r"^\W*(?:испытательн\w*\s+(?:центр|лаборатори)|(?:ИЦ|ИЛ|ИЛЦ)\s+"
                          r"(?:ООО|АО|ЗАО|ФБУЗ|ФГБУ)\b)", re.I)


def _waste_name(text: str) -> str:
    # «вила»/«отхола» — типичные ошибки OCR («д» → «л»)
    for rx in (r"наименование\s+в[ил]\w{1,2}\s+(?:отх\w{2,4}[\s*:;]*)?"
               r"(?P<n>[А-ЯЁ][^\n]*(?:\n[^\n]+){0,2})",
               r"код\s+по\s+фкко[^\n]*\n(?P<n>[^\n]+)",
               r"(?:^|\n)\s*отход\w*\s*:\s*(?P<n>[А-Яа-яЁё][^\n]{7,})"):
        m = re.search(rx, text, re.I)
        if not m:
            continue
        lines = m.group("n").split("\n")
        keep = [lines[0]]
        for extra in lines[1:]:
            # продолжение наименования: не подпись поля, не мусор OCR,
            # начинается со строчной буквы или скобки
            if (_LABEL_STOP.search(extra) or _junk(extra)
                    or not re.match(r"^\s*[а-яёa-z(]", extra) or ":" in extra):
                break
            keep.append(extra)
        n = " ".join(keep)
        cut = _LABEL_STOP.search(n)
        if cut:
            n = n[:cut.start()]
        n = re.sub(r"\s+", " ", n).strip(" :;*—-|")
        n = re.sub(r"^(отход\w*\s*:\s*)", "", n, flags=re.I)
        if _FIELD_LABEL_RX.match(n) or _LAB_NAME_RX.match(n):
            # вместо имени прочитана подпись соседнего поля («Фактический
            # адрес», «Состав материалов») — имя ищем в следующих строках
            n = _name_after_label(text[m.end("n"):m.end("n") + 400])
            if not n:
                continue
        if len(n) >= 8 and re.search(r"[а-яё]{3,}", n, re.I) and not _junk(n):
            return n[:200]
    return _catalog_name_after_label(text) or _research_object(text)


# подпись объекта исследований у протокола без подписи «Наименование вида
# отхода» (протокол КХА воды, протокол другой лаборатории): «Объект
# исследований: …», «Объект испытаний: …», «Наименование объекта испытаний
# (исследований): …», «Наименование пробы: …» (волна ЗП-10, SEAM9-2: без неё
# табличный протокол сточной воды получал пустой объект и отказ «протокол
# измерений среды» вместо признака сточной воды). Двоеточие обязательно —
# иначе подпись не отличить от упоминания в тексте («сведения об объекте
# исследований приведены…»)
_RESEARCH_OBJECT_RX = re.compile(
    r"(?:(?:наименование\s+)?объект\w*\s+(?:исследовани|испытани)\w*|наименование\s+проб\w*)"
    r"[ \t*]*[:;][ \t*]*(?P<n>[А-ЯЁA-Zа-яё][^\n]*)", re.I)


def _research_object(text: str) -> str:
    """Объект исследований из подписи «Объект исследований/испытаний: …»,
    «Наименование объекта испытаний: …», «Наименование пробы: …» — как
    прочитан (до подписи следующего поля), только если он называет среду
    (_object_signs: воздух, почва, вода, физфакторы, территория) или сточную
    воду (_ww_field_sign: «Сточная вода, выпуск № 3»). Подпись нужна для
    признака среды / сточной воды, а не как наименование отхода (ревью ЗП-10):
    у протокола отхода за ней стоит название пробы («Проба отхода № 1»,
    «Образец отхода (проба 1)», «отходы, проба № 3»), и оно вставало бы
    вместо наименования по каталогу ФККО, а лист без кода и без наименования
    отхода принимался бы вместо отказа «состав не к чему привязать». Пусто —
    подписи нет или за ней подпись другого поля, имя лаборатории, OCR-мусор,
    слишком короткое значение («Отходы»), не среда."""
    for m in _RESEARCH_OBJECT_RX.finditer(text or ""):
        n = m.group("n")
        cut = _LABEL_STOP.search(n)
        if cut:
            n = n[:cut.start()]
        n = re.sub(r"\s+", " ", n).strip(" :;*—-|")
        if not n or _FIELD_LABEL_RX.match(n) or _LAB_NAME_RX.match(n):
            continue
        if len(n) >= 8 and re.search(r"[а-яё]{3,}", n, re.I) and not _junk(n):
            if _object_signs(n)[1] or _ww_field_sign(n):
                return n[:200]
    return ""


# подпись поля «Наименование вида отхода*:» (OCR: «вила», «отхола»)
_KIND_NAME_LABEL_RX = re.compile(r"наименование\s+в[ил]\w{1,2}\s+отх\w{2,4}", re.I)
# граница блока значений шапки протокола/акта: таблица результатов, конец документа
_HEAD_BLOCK_END_RX = re.compile(r"результат\w*\s+(?:исслед|измер|компонент)|морфологическ|"
                                r"конец\s+(?:протокола|акта|результата)|агрегатн\w+\s+состоян", re.I)


def _head_value_lines(text: str, label) -> list[str]:
    """Строки блока значений после подписи `label` (до таблицы результатов /
    конца документа, ≤ 2500 знаков) — для раскладки FineReader'а «сначала
    все подписи полей, затем все значения» (лист 32 пакета лаборатории Л объекта В:
    за «Наименование вида отхода*:» идут подписи «Даты осуществления…»,
    «Регистрационный номер…», а наименование — ниже, среди значений)."""
    tail = text[label.end():label.end() + 2500]
    stop = _HEAD_BLOCK_END_RX.search(tail)
    if stop:
        tail = tail[:stop.start()]
    return [re.sub(r"\s+", " ", x).strip(" :;*—-|_") for x in tail.split("\n")]


def _catalog_name_after_label(text: str) -> str:
    """Наименование отхода в блоке значений после подписи «Наименование вида
    отхода*:», когда сразу за подписью стоит другая подпись (Х-286): строка
    (или строка с продолжением на следующей), которая сама — дословное
    наименование каталога ФККО (после нормализации регистра/пунктуации/«ё»;
    каталожное имя занимает ≥ 80 % строки — имя, а не упоминание внутри
    фразы). Ничего не подбирается по похожести; нет такой строки — пусто."""
    for lab in _KIND_NAME_LABEL_RX.finditer(text):
        lines = [x for x in _head_value_lines(text, lab) if x]
        for i, ln in enumerate(lines):
            for cand in (ln, f"{ln} {lines[i + 1]}" if i + 1 < len(lines) else ""):
                if len(cand) < 12:
                    continue
                code, name = catalog_waste_in(cand)
                if code and len(norm_name(name)) >= 0.8 * len(norm_name(cand)):
                    return name
    return ""


_CATALOG_BY_NAME: dict[str, set[str]] | None = None


def catalog_code_for_name(name) -> str:
    """Код ФККО для наименования, которое дословно (после нормализации) —
    наименование каталога и в каталоге одно (один код на это имя); иначе
    пусто."""
    global _CATALOG_BY_NAME
    if _CATALOG_BY_NAME is None:
        idx: dict[str, set[str]] = {}
        for nkey, code, _n in _catalog_names():
            idx.setdefault(nkey, set()).add(code)
        _CATALOG_BY_NAME = idx
    codes = _CATALOG_BY_NAME.get(norm_name(name)) or set()
    return next(iter(codes)) if len(codes) == 1 else ""


def _catalog_name_fuzzy(line: str) -> tuple[str, str, float]:
    """(имя каталога, код, сходство) для строки с OCR-искажением одного-двух
    слов («Лом железобетонных изделий, от мзды железобетона в кусковой форме»):
    сходство по буквам (difflib) ≥ 0,9 и лучшее имя однозначно (следующее по
    сходству — другого кода — хуже не меньше чем на 0,05); иначе пусто."""
    import difflib
    key = norm_name(line)
    if len(key) < 12:
        return "", "", 0.0
    words = {w for w in key.split() if len(w) > 3}
    scored: list[tuple[float, str, str]] = []
    for nkey, code, name in _catalog_names():
        if len(words & {w for w in nkey.split() if len(w) > 3}) < 2:
            continue
        if abs(len(nkey) - len(key)) > 0.2 * len(key):
            continue
        scored.append((difflib.SequenceMatcher(None, key, nkey).ratio(), code, name))
    if not scored:
        return "", "", 0.0
    scored.sort(key=lambda x: -x[0])
    best = scored[0]
    rival = next((s for s in scored[1:] if s[1] != best[1]), None)
    if best[0] < 0.9 or (rival is not None and rival[0] > best[0] - 0.05):
        return "", "", 0.0
    return best[2], best[1], best[0]


# подписи граф протокола, которые OCR читает с искажениями («Нанменование
# опрелеляемого показателя») — такие строки не наименование отхода
_FORM_LABELS = ("наименование определяемого показателя компонента",
                "наименование определяемого", "наименование вида отхода",
                "результат измерения значение неопределенности",
                "наименование шифр методики измерения", "единицы измерения",
                "содержание показателя компонента", "источник информации",
                "нормативно методическая документация", "состав материалов",
                "код по фкко", "акт приемки проб", "дата поступления проб")


def _looks_like_form_label(line: str) -> bool:
    """Строка — подпись графы/поля протокола с OCR-искажениями (сходство с
    известной подписью ≥ 0,8 по буквам без пробелов)."""
    import difflib
    from ecodoc.core.waste_refdata import _name_key
    key = _name_key(line).replace(" ", "")
    if len(key) < 8:
        return False
    for lab in _FORM_LABELS:
        lk = lab.replace(" ", "")
        if difflib.SequenceMatcher(None, key, lk).ratio() >= 0.8 or (
                len(key) >= 12 and lk.startswith(key)):
            return True
    return False


def _name_after_label(tail: str) -> str:
    """Первая из ближайших строк, похожая на наименование отхода (с заглавной
    буквы, ≥ 8 знаков, не подпись поля, не мусор); пусто — если нет."""
    for extra in [x.strip(" :;*—-|") for x in tail.split("\n")][:6]:
        extra = re.sub(r"\s+", " ", extra)
        if (len(extra) >= 8 and re.match(r"^[А-ЯЁ][а-яё]{2,}", extra)
                and not _FIELD_LABEL_RX.match(extra) and not _junk(extra)
                and not _LABEL_STOP.search(extra) and ":" not in extra
                and not _looks_like_form_label(extra)
                and (len(extra.split()) >= 2 or catalog_waste_in(extra)[0])):
            return extra
    return ""


def _lab(text: str) -> str:
    """Имя лаборатории листа (_lab_raw) с правкой латиницы-двойника (_fix_lab)."""
    raw = _lab_raw(text)
    return _fix_lab(raw) if raw else ""


# имя лаборатории (волна ЗП-10, PROT9-8): одна ОПФ для всех мест _lab_raw —
# коммерческие, государственные и муниципальные учреждения (длинные — раньше
# коротких: «ФГБУН» прежде «ФГБУ», «ОАО» прежде «АО»); между ОПФ и кавычками —
# одно-два слова вида организации («ООО НПП «…»», «ФГБУ ГЦАС «…»»); между
# словами «лаборатория/центр» и ОПФ — «филиала»; ИП — с ФИО без кавычек
# («ИЛ ИП Петрова А.А.», «… ИП Петров Петр Петрович»). Имя в кавычках — до
# 120 знаков. Имя берётся как прочитано, без справочника
_LAB_OPF = (r"(?<![А-ЯЁа-яёA-Za-z])(?:ФГБУН|ФГБУ|ФГУП|ФГКУ|ФГУ|ФБУЗ|ФБУН|ФБУ|ГБУЗ|ГБУ|ГАУ|ГУП|"
            r"МУП|МБУ|МКУ|АНО|ООО|ЗАО|ОАО|ПАО|НАО|АО)(?![А-ЯЁа-яёA-Za-z])")
_LAB_KIND_WORDS = r"(?:(?:НПП|НПО|НПФ|НПЦ|НИЦ|НИИ|ГЦАС)\s+){0,2}"
_LAB_QUOTED = r"[«\"“][^»\"”\n]{2,120}[»\"”]"
_LAB_FIO = (r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s+"
            r"(?:[А-ЯЁ]\.\s?[А-ЯЁ]\.?|[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+)")
_LAB_ORG = (r"(?:" + _LAB_OPF + r"\s*" + _LAB_KIND_WORDS + _LAB_QUOTED
            + r"|(?<![А-ЯЁа-яё])ИП\s+" + _LAB_FIO + r")")
_LAB_PREFIXES = (
    r"(?<![А-ЯЁа-яё])(?i:ИЛЦ|ИЦ|ИЛ)(?![А-ЯЁа-яё])",
    r"(?<![А-ЯЁа-яё])(?i:испытательн\w*\s+(?:лабораторн\w*\s+)?(?:центр\w*|лаборатори\w*))",
    # «Лаборатория ФБУ «…»», «Аналитическая лаборатория АО «…»» — подпись
    # шапки с начала строки; «начальник лаборатории ООО «…»» в подписях —
    # не она (имя берётся из шапки)
    r"(?m:^)[ \t\W]{0,3}(?i:(?:аналитическ\w*\s+)?лаборатория)",
)
_LAB_RAW_RXS = tuple(re.compile(r"(" + p + r"\s+(?i:филиал\w*\s+)?" + _LAB_ORG + r")")
                     for p in _LAB_PREFIXES)


def _lab_raw(text: str) -> str:
    """Имя лаборатории листа как прочитано (кавычки «»); пусто — не найдено.
    Подписи: «ИЦ/ИЛ/ИЛЦ», «Испытательная лаборатория/Испытательный
    (лабораторный) центр», «(Аналитическая) лаборатория» — перед ОПФ с именем
    в кавычках или ИП с ФИО (_LAB_ORG). Организация без слов лаборатории
    («Заказчик: ООО «Завод»») лабораторией не становится."""
    for rx in _LAB_RAW_RXS:
        m = rx.search(text)
        if m:
            s = re.sub(r"\s+", " ", m.group(1)).strip()
            s = s.replace('"', "«", 1).replace('"', "»", 1) if s.count('"') == 2 else s
            return s
    # шапка протокола другой лаборатории: «Общество с ограниченной
    # ответственностью «Лаборатория Л» / (ООО «Лаборатория Л») / … / ИСПЫТАТЕЛЬНАЯ
    # ЛАБОРАТОРИЯ / Адрес места осуществления деятельности …» — название
    # организации стоит ДО слов «Испытательная лаборатория» (ревью C1 № 8)
    for m in re.finditer(r"(?m)^\W*испытательн\w+\s+(?:лаборатори\w+|центр)\W*$", text, re.I):
        back = text[max(0, m.start() - 400):m.start()]
        orgs = list(re.finditer(_LAB_OPF + r"\s*" + _LAB_KIND_WORDS + _LAB_QUOTED, back))
        if orgs:
            s = re.sub(r"\s+", " ", orgs[-1].group(0)).strip()
            s = s.replace('"', "«", 1).replace('"', "»", 1) if s.count('"') == 2 else s
            return ("ИЛ " if "лаборатор" in m.group(0).lower() else "ИЦ ") + s
    return ""


# латинские двойники кириллицы (одинаковые по начертанию буквы), которые OCR
# ставит в кириллическое имя лаборатории
_LAB_LAT_TWINS = "ABCEHKMOPTXYaceopxy"
_LAB_LAT2CYR = str.maketrans(_LAB_LAT_TWINS, "АВСЕНКМОРТХУасеорху")


def _fix_lab_word(m) -> str:
    w = m.group(0)
    if not re.search(r"[A-Za-z]", w):
        return w
    if re.search(r"[А-Яа-яЁё]", w) or all(ch in _LAB_LAT_TWINS for ch in w):
        return w.translate(_LAB_LAT2CYR)
    return w


def _fix_lab(s: str) -> str:
    """OCR-латиница в имени лаборатории в кавычках («ИЛ ООО «TEXHOПPOM»») —
    посимвольно в кириллицу, только буквы-двойники (A, B, C, E, H, K, M, O,
    P, T, X, Y и строчные a, c, e, o, p, x, y) и только в слове, где есть
    кириллица или которое целиком из двойников: «TEXHOПPOM» → «ТЕХНОПРОМ»,
    «TACC» → «ТАСС». Слово латиницей с другими буквами («EcoLab») остаётся
    как написано. Имя ни по какому справочнику не подбирается: что прочитано,
    то и остаётся."""
    def repl(m):
        inner = m.group(1)
        if not re.search(r"[A-Za-z]", inner):
            return m.group(0)
        return "«" + re.sub(r"[A-Za-zА-Яа-яЁё]+", _fix_lab_word, inner) + "»"
    return re.sub(r"«([^»]{2,120})»", repl, s)


# ──────────────────────────── записи и полнота ────────────────────────────

def total_percent(substances: list[dict]) -> float:
    """Сумма компонентов в % (мг/кг ÷ 10 000, г/кг ÷ 10, доли × 100);
    без единицы — по величине суммы (> 150 → мг/кг), как в
    waste_refdata.detect_unit. Величина — поле value, при пустом value —
    percent (_sub_value). Строки, которые в состав не идут, сумму не
    составляют (то же правило, что у waste_refdata.normalize_components):
    плотность отхода («Насыпная плотность 1500 кг/м3» — не 1500 %,
    waste_refdata.is_density_row), концентрации среды и кратность ПДК
    (waste_refdata.is_foreign_unit: мг/м³, мг/дм³, «доли ПДК», «раз»)."""
    from ecodoc.core import waste_refdata as R

    subs = [s for s in (substances or []) if isinstance(s, dict) and not _aside_row(s)]
    unit_fallback = R.detect_unit([{"unit": "", "percent": _sub_value(s)}
                                   for s in subs if not s.get("unit")]) if subs else "%"
    # строки, подписанные долями, — доли только при величинах долей (ревью
    # ЗП-10, T9-4: «массовая доля» при числах 62,5 / 30 / 7,5 — проценты)
    frac = R.fraction_unit([R.parse_value(_sub_value(s)) for s in subs
                            if _norm_unit(str(s.get("unit") or "")) == "доли"])
    total = 0.0
    for s in subs:
        v = R.parse_value(_sub_value(s))
        if v is None:
            continue
        unit = _norm_unit(str(s.get("unit") or "")) or unit_fallback
        if unit == "доли":
            unit = frac
        total += v / R._DIV.get(unit, 1.0)
    return round(total, 2)


def is_complete(total: float) -> bool:
    return COMPLETE_MIN <= total <= COMPLETE_MAX


def _fmt_num(v) -> str:
    """852352000.0 → «852352000», 85235.2 → «85235,2» (как в протоколе)."""
    f = float(v)
    if f.is_integer():
        return str(int(f))
    return f"{round(f, 2):g}".replace(".", ",")


def impossible_value(sub: dict, unit_hint: str = "") -> str:
    """Причина, по которой величина строки не может быть содержанием
    компонента; пусто — величина возможна. В пересчёте на проценты
    (г/кг ÷ 10, мг/кг ÷ 10 000, доли × 100) больше COMPLETE_MAX (101 %).
    Строка без единицы судится по unit_hint — единице таблицы (шапка графы
    величины, иначе большинство соседних строк; _table_unit): «| Бетон (бой)
    | | 2010 |» при соседях «%» — это 2010 %, невозможно (ревью ZA-P № 1:
    такая строка оставалась в составе и as_components, а total_percent
    считал её как мг/кг). Без единицы и без подсказки (единица таблицы
    неизвестна совсем) — только больше 1 010 000: не может быть даже мг/кг,
    а меньшее («2010» в графе без единицы) может быть и мг/кг — не судим,
    запись остаётся неполной по сумме.
    ЗА-19 (К4): лист 9 пакета серии M — «| 1 |Кирпич (бой) 852352000 |»,
    OCR склеил «35,2» и «352000» в одно число, и запись шла в базу с
    852352000 мг/кг = 85 235 % («распознано 85242,1 %»), а снимок -7
    печатал это в паспорт. Такая строка — не величина, а сомнение
    (split_impossible → rows_bad записи).
    Строка плотности отхода («Насыпная плотность | кг/м3 | 1500», «кг/м³
    (насыпная)», «1500 кг/м3» в величине — waste_refdata.is_density_row),
    концентрации среды и кратности ПДК (единица мг/л, мг/м³, «доли ПДК») —
    не содержание компонента: невозможной не считается (пусто), в состав её
    не пускает normalize_components (пометка «не компоненты состава
    (единицы плотности)» / «единицы среды»)."""
    if not isinstance(sub, dict):
        return ""
    from ecodoc.core import waste_refdata as R
    if _aside_row(sub):
        return ""
    v = _parse_num(sub.get("value"))
    if v is None:
        return ""
    unit = _norm_unit(str(sub.get("unit") or ""))
    by_table = False
    if not unit and unit_hint:
        unit = _norm_unit(str(unit_hint))
        by_table = bool(unit)
    if not unit:
        if v <= R._DIV["мг/кг"] * COMPLETE_MAX / 100.0:
            return ""
        pct = v / R._DIV["мг/кг"]
    else:
        pct = v / R._DIV.get(unit, 1.0)
    if pct <= COMPLETE_MAX:
        return ""
    shown = _fmt_num(v) + (f" {unit}" if unit else "")
    if unit == "%":
        why = f"{shown} — больше 100 % быть не может"
    else:
        why = f"{shown} — это {_fmt_num(pct)} %, больше 100 % быть не может"
    if by_table:
        why += " (единица строки не прочитана, принята по таблице)"
    return why


def split_impossible(subs: list, unit_hint: str = "") -> tuple[list[dict], list[dict]]:
    """Строки состава → (годные, с невозможной величиной — impossible_value;
    unit_hint — единица таблицы для строк без единицы, см. _table_unit).
    У невозможной строки: name, value, unit как прочитано, reason — причина,
    alts — варианты чтения с потерянной запятой в пределах 100 % («186» →
    18,6 / 1,86), если они есть (подсказка для проверки, не значение)."""
    from ecodoc.core import waste_refdata as R
    good: list[dict] = []
    bad: list[dict] = []
    # строки, подписанные долями (своей единицей или единицей таблицы), — доли
    # только при величинах долей (waste_refdata.fraction_unit, ревью ЗП-10
    # T9-4); иначе это проценты, и «62,5 массовая доля» — не «6250 %»
    hint_u = _norm_unit(str(unit_hint or ""))

    def _frac_row(s) -> bool:
        own = _norm_unit(str(s.get("unit") or ""))
        return own == "доли" or (not own and hint_u == "доли")

    frac = R.fraction_unit([_parse_num(s.get("value")) for s in subs or []
                            if isinstance(s, dict) and _frac_row(s)])
    for s in subs or []:
        if not isinstance(s, dict):
            why = ""
        elif frac == "%" and _frac_row(s):
            why = impossible_value(dict(s, unit="%"), unit_hint)
        else:
            why = impossible_value(s, unit_hint)
        if not why:
            good.append(s)
            continue
        b = {"name": s.get("name"), "value": s.get("value"), "unit": s.get("unit") or "",
             "reason": why}
        if s.get("raw_name"):
            b["raw_name"] = s["raw_name"]
        v = _parse_num(s.get("value"))
        unit = _norm_unit(str(s.get("unit") or "")) or _norm_unit(str(unit_hint or ""))
        if v is not None and float(v).is_integer() and unit in ("%", ""):
            alts = _shifted_digits(_digits(str(int(v))))
            if alts:
                b["alts"] = alts
        bad.append(b)
    return good, bad


def _table_unit(subs: list, unit_default: str = "") -> str:
    """Единица таблицы для строк без единицы (impossible_value): единица по
    умолчанию (из шапки графы величины — parse_table/parse_rows), иначе
    единица большинства строк, у которых она прочитана (графа «Ед. изм.» с
    одной пустой ячейкой); пусто — единица неизвестна совсем (все строки без
    единицы либо поровну разных): «2010» тогда может быть и мг/кг, и
    потерянной запятой — не судим."""
    u = _norm_unit(str(unit_default or ""))
    if u:
        return u
    counts: dict[str, int] = {}
    for s in subs or []:
        if isinstance(s, dict):
            su = _norm_unit(str(s.get("unit") or ""))
            if su:
                counts[su] = counts.get(su, 0) + 1
    if not counts:
        return ""
    top = max(counts.values())
    best = [k for k, n in counts.items() if n == top]
    return best[0] if len(best) == 1 else ""


def _bad_rows_label(rec: dict) -> str:
    """«ещё 1 строка с величиной, которой быть не может: «Кирпич (бой)» —
    852352000 мг/кг — это 85235,2 %, больше 100 % быть не может»; пусто —
    таких строк нет."""
    bad = [(b, None) for b in (rec.get("rows_bad") or []) if isinstance(b, dict)]
    for r in rec.get("readings") or []:                 # другое чтение того же протокола
        if isinstance(r, dict):
            bad += [(b, r.get("page")) for b in (r.get("rows_bad") or []) if isinstance(b, dict)]
    if not bad:
        return ""
    parts = []
    for b, page in bad:
        s = f"«{b.get('name') or '?'}» — {b.get('reason') or _fmt_num(b.get('value') or 0)}"
        alts = [a for a in (b.get("alts") or []) if isinstance(a, (int, float))]
        if alts:
            s += " (возможно, потеряна запятая: " + " или ".join(_fmt_num(a) for a in alts) + ")"
        if page:
            s += f" (лист {page})"
        parts.append(s)
    return (f"ещё {_plural(len(bad), 'строка', 'строки', 'строк')} с величиной, "
            f"которой быть не может: " + "; ".join(parts))


# причина отказа записи отхода (ФККО/наименование есть), все строки которой —
# концентрации или кратность ПДК, без строк массовой доли (_record, junk_reason)
CONC_ONLY_REASON = "состав в единицах"


def _row_label(s: dict) -> str:
    """«Насыпная плотность (1500 кг/м3)» — строка результатов для пометки."""
    from ecodoc.core import waste_refdata as R
    dens = R.density_label(s)
    if dens:
        # плотность без единицы — с величиной: «Насыпная плотность 1,5
        # (единица не указана)» (волна ЗП-10, PROT9-2)
        return dens
    name = str(s.get("name") or "?").strip()
    shown = str(s.get("unit") or "").strip()
    return f"{name} ({shown})" if shown else name


def _aside_unit(s: dict) -> str:
    """Единица строки в стороне для пометки: у водородного показателя без
    единицы среды — «ед. pH», у строки без единицы — «без единицы»."""
    from ecodoc.core import waste_refdata as R
    u = str(s.get("unit") or "").strip()
    if R.is_ph_row(s) and not R.is_foreign_unit(u):
        return "ед. pH"
    return u or "без единицы"


def _medium_units(rows: list) -> list[str]:
    return sorted({_aside_unit(s) for s in rows})


def _blank_rows_complete(rows: list) -> bool:
    """Строки без единицы вместе дают состав 99–101 % — массовая доля."""
    vals = [_parse_num(_sub_value(s)) for s in rows]
    return bool(rows) and all(v is not None for v in vals) and is_complete(round(sum(vals), 2))


def split_medium_rows(subs: list, waste_known: bool) -> tuple[list[dict], list[dict], str]:
    """Одно правило отделения строк, которые не компоненты состава, для
    табличного (_record) и ИИ-пути (ai_lab_junk_reason): (строки массовой
    доли, строки в стороне, пометка для note).

    В стороне — строки плотности отхода (waste_refdata.is_density_row),
    концентраций среды (мг/дм³, мг/л, мг/м³…), кратности ПДК («доли ПДК»,
    «раз») и водородного показателя (pH при любой единице): в состав не идут и
    сумму не составляют. Рядом со строками среды массовая доля — только
    строки с явной единицей состава (%, мг/кг, г/кг, доли — _explicit_mass_row);
    строки без единицы — массовая доля, только когда рядом есть строка с
    явной единицей состава, строки в стороне — одни pH/плотность без единицы
    среды или сами строки без единицы дают 99–101 %; иначе (и строки другой
    единицы — «мгО2/дм3», «°С») они тоже в стороне. Без строк среды разбивки
    нет — всё, кроме плотности, как прочитано. Пометка перечисляет строки в
    стороне («не компоненты состава (единицы плотности): Насыпная плотность
    (1500 кг/м3)»; «2 строки в единицах мг/дм3 — не массовая доля, в состав
    не включены»), чтобы строки не пропадали из видимого учёта (принято +
    отложено = прочитано). waste_known — 11-значный код ФККО или
    наименование отхода у записи: без них запись, у которой строк среды
    столько, что это протокол среды (waste_refdata.foreign_units_reason), —
    отказ вызывающего, а не пометка: строки среды в пометку не пишутся."""
    from ecodoc.core import waste_refdata as R
    rows = [s for s in (subs or []) if isinstance(s, dict)]
    aside_ids = {id(s) for s in rows if _aside_row(s)}
    if not aside_ids:
        return rows, [], ""
    rest = [s for s in rows if id(s) not in aside_ids]
    medium_aside = [s for s in rows if id(s) in aside_ids and not R.is_density_row(s)]
    if medium_aside and rest:
        explicit = {id(s) for s in rest if _explicit_mass_row(s)}
        blank = [s for s in rest if not str(s.get("unit") or "").strip() and id(s) not in explicit]
        conc_unit = any(R.is_foreign_unit(s.get("unit")) for s in medium_aside)
        blank_ok = bool(explicit) or not conc_unit or _blank_rows_complete(blank)
        keep = explicit | ({id(s) for s in blank} if blank_ok else set())
        aside_ids |= {id(s) for s in rest if id(s) not in keep}
    aside = [s for s in rows if id(s) in aside_ids]
    mass = [s for s in rows if id(s) not in aside_ids]
    dens = [s for s in aside if R.is_density_row(s)]
    medium = [s for s in aside if not R.is_density_row(s)]
    parts = []
    if medium and (waste_known or not R.foreign_units_reason(rows, waste_known=False)):
        units = _medium_units(medium)
        named = [u for u in units if u != "без единицы"]
        what = " — кратность ПДК," if named and all(R.is_ratio_unit(u) for u in units) else " —"
        shown = " и ".join(x for x in ((f"в единицах {', '.join(named)}" if named else ""),
                                       ("без единицы" if len(named) < len(units) else "")) if x)
        parts.append(f"{_plural(len(medium), 'строка', 'строки', 'строк')} {shown}"
                     f"{what} не массовая доля, в состав не включены")
    if dens:
        parts.append("не компоненты состава (единицы плотности): "
                     + ", ".join(_row_label(s) for s in dens))
    return mass, aside, "; ".join(parts)


def _conc_only_label(aside: list) -> str:
    """«концентрации (мг/дм3)» / «кратности ПДК (доли ПДК)» — для причины
    CONC_ONLY_REASON записи отхода, все строки которой в единицах среды."""
    from ecodoc.core import waste_refdata as R
    units = _medium_units([s for s in aside if not R.is_density_row(s)])
    what = "кратности ПДК" if units and all(R.is_ratio_unit(u) for u in units) else "концентрации"
    return f"{what} ({', '.join(units)})"


def conc_only_reason(label: str) -> str:
    """Текст отказа записи отхода, все строки которой — концентрации или
    кратность ПДК (один для табличного и ИИ-пути)."""
    return (f"{CONC_ONLY_REASON} {label}, а не массовая доля компонентов — "
            f"в % без плотности не пересчитывается, проверьте протокол")


def _record(subs: list[dict], text: str, prev_text: str, src_name: str, page: int,
            unit_default: str, hint: str, unnamed: int = 0) -> dict:
    info = context_info(text, prev_text)
    # строки плотности, концентраций среды и кратности ПДК (единица строки
    # кг/м3, мг/м3, мг/дм3, «доли ПДК»…) — не компоненты состава: в substances
    # не идут, сумму не составляют, учтены в rows_other (принято + отложено =
    # прочитано). Если таких строк столько, что это протокол среды (правило
    # waste_refdata.foreign_units_reason — то же, что у ИИ-записи), то:
    #   * отход на листе не назван (нет 11-значного ФККО и наименования
    #     отхода) — протокол среды, запись в отказ (junk_reason, units_medium);
    #   * отход назван, а строки массовой доли есть — протокол отхода с
    #     водной вытяжкой / концентрациями: запись принимается, строки
    #     концентраций — в rows_other, пометка в note (ревью ЗП-7: протокол КХА
    #     отхода с ФККО и строками мг/дм3 терялся целиком с причиной «протокол
    #     измерений среды»);
    #   * отход назван, а все строки — концентрации/кратность — отказ с
    #     причиной «состав в единицах концентрации, а не массовая доля»
    #     (units_conc_only): в % без плотности не пересчитывается.
    # Строки в стороне (плотность, концентрации, кратность) у принятой записи
    # перечислены в note (split_medium_rows — то же правило, что у ИИ-записи):
    # иначе они пропадали из видимого учёта
    from ecodoc.core import waste_refdata as R
    waste_known = len(norm_fkko(info.get("fkko") or "")) == 11 or _object_signs(info.get("object") or "")[0]
    subs, other, conc_note = split_medium_rows(subs, waste_known)
    medium = R.foreign_units_reason(subs + other, waste_known=waste_known) if other else ""
    conc_only = ""
    if medium and waste_known:
        if not subs:
            conc_only = _conc_only_label(other)
            conc_note = ""
        medium = ""
    elif medium:
        conc_note = ""
    # строка с невозможной величиной (> 100 %) — не в состав, а в rows_bad
    # (сомнение в note; запись неполная, пока строка не перечитана); строка
    # без единицы судится по единице таблицы — шапка графы, иначе большинство
    # соседних строк (ревью ZA-P № 1: «Бетон (бой) | | 2010» при соседях «%»)
    subs, bad = split_impossible(subs, _table_unit(subs, unit_default))
    total = total_percent(subs)
    # методики — из графы МИ построчно (М-27-2023; ПНД Ф …), иначе из текста
    mis = list(dict.fromkeys(str(s.get("mi") or "") for s in subs if s.get("mi")))
    method_doc = "; ".join(mis) if mis else info["method_doc"]
    rec = {"kind": KIND, "protocol_no": info["protocol_no"], "date": info["date"],
           "lab": info["lab"], "lab_attestation": info["lab_attestation"],
           "object": info["object"], "fkko": info["fkko"], "method": METHOD,
           "method_doc": method_doc, "substances": subs,
           "unit": unit_default, "_src": f"{src_name} (лист {page})", "page": page,
           "total_pct": total, "incomplete": not is_complete(total) or bool(bad), "note": ""}
    for k in ("customer", "customer_inn", "sample_act", "sample_act_date", "sample_id",
              "work_start", "work_end", "series", "sample_place", "lab_raw"):
        if info.get(k):
            rec[k] = info[k]
    if hint:
        rec["analysis"] = hint
    if unnamed:
        rec["rows_unnamed"] = int(unnamed)
    if bad:
        rec["rows_bad"] = bad
    if other:
        rec["rows_other"] = [{"name": s.get("name"), "value": s.get("value"), "unit": s.get("unit") or ""}
                             for s in other]
    if medium:
        rec["units_medium"] = medium
    if conc_only:
        rec["units_conc_only"] = conc_only
    if wastewater_medium(rec):
        # КХА сточной воды: junk_reason даёт признак WASTEWATER_KIND, приём —
        # кандидаты декларации о составе сточных вод (строки — в rows_other)
        rec["wastewater"] = True
    if rec["incomplete"]:
        rec["note"] = incomplete_note(rec)
    if conc_note:
        rec["note"] = "; ".join(x for x in (rec["note"], conc_note) if x)
    if info.get("no_from_act"):
        rec["no_from_act"] = True
        rec["note"] = "; ".join(x for x in (
            rec["note"], f"номер протокола восстановлен по акту приёмки проб "
                         f"(№ {info['protocol_no'][:-4]}) — шапка листа не прочитана, проверьте") if x)
    if info.get("sample_place_doubt") and not info.get("sample_place"):
        rec["note"] = "; ".join(x for x in (rec["note"], info["sample_place_doubt"]) if x)
    return rec


def _fill_sample_place(keep: dict, donor: dict) -> None:
    """Место отбора из второго чтения того же протокола; сомнение «место
    отбора не прочитано» снимается, когда значение нашлось (ПЛ-9)."""
    if not keep.get("sample_place") and donor.get("sample_place"):
        keep["sample_place"] = donor["sample_place"]
    if keep.get("sample_place") and SAMPLE_PLACE_DOUBT in str(keep.get("note") or ""):
        keep["note"] = "; ".join(x.strip() for x in str(keep["note"]).split(";")
                                 if x.strip() and x.strip() != SAMPLE_PLACE_DOUBT)


# ── мусор среди табличных записей (пачка 6-H) ──────────────────────────────
# проверка объектов, базы ЭКОДОК-4: в lab_results попадали таблицы, которые не
# протоколы состава отхода — оглавление тома ИГИ («испытательной лаборатории»
# + «%»), таблица гамма-съёмки ИЭИ с «Протокол № 1234/23», сводная таблица
# морфологии трёх проб ИЭИ (300 %), договор подрядчика, протокол измерений
# атмосферного воздуха (объект «точка отбора на границе земельного участка»),
# лист реквизитов лаборатории Л с «№ 2-Н-17» из адреса. Запись помечается rejected
# (причина) и в базу не идёт; в отчёте приёма строка «▸ … — не принято: …»
# (инвариант dex В6: принято + отклонено = пришло, молчаливых отбраковок нет).
_MEDIUM_STRONG = (
    r"атмосферн\w*\s+воздух|воздух\w*\s+(рабочей|жилой|на\s+границе)|\bпочв|"
    r"грунтов\w+\s+вод|сточн\w+\s+вод|природн\w+\s+вод|питьев\w+\s+вод|донн\w+\s+отлож|"
    r"точк\w*\s+(отбора|измерен|контрол)|на\s+границе\s+(земельн|участк|сзз|санитарн)|"
    r"расч[её]тн\w+\s+точк|уровн\w+\s+(шума|звука|вибрац)|плотност\w+\s+потока|"
    r"радиац|гамма-|излучени")
# объект «территория», «земельный участок», «территория рассматриваемого
# земельного участка» — протокол почвы/среды (объект Б-8: протоколы почвы
# № P-1, № P-2, № P-3, Х-283). Признак слабый: «Смет с территории…», «Мусор
# от уборки территории», «Растительные отходы при уборке территории» — отходы
# (слово-признак отхода в начале или в имени)
_MEDIUM_TERRITORY = r"территори|земельн\w*\s+участ|изыскани"   # Х-300 (в): «участок изысканий»
_MEDIUM_OBJECT_RX = re.compile(r"(?i)" + _MEDIUM_STRONG + "|" + _MEDIUM_TERRITORY)
_MEDIUM_STRONG_RX = re.compile(r"(?i)" + _MEDIUM_STRONG)
_WASTE_WORDS = (
    r"отход(?!ящ)|лом\b|мусор|осадок|осадк|шлам|тара|бой\b|смес[ьи]|зол[аы]|шлак|грунт(?!ов\w*\s+вод)|"
    r"\bил\b|опилк|стружк|обтирочн|песок|покрышк|шин[аы]|ламп|аккумулятор|масл|фильтр|"
    r"упаков|издели|остатк|обрез|обрезк|пыль|смет|электрод|огарк|провод|кабел|стекл|бумаг|"
    r"картон|пластик|пластмасс|полиэтилен|полимер|древес|пн[еи]й|сучь|ветв|кирпич|бетон|"
    r"железобетон|штукатур|линолеум|кровел|рубероид|теплоизол|гидроизол|почвообраз|"
    r"спецодежд|одежд|обув|ткан|текстил|резин|керамик|черепиц|асфальт|гипс|минеральн|"
    r"волокн|утеплит|пенопласт|пенополистирол|металл|сталь|чугун|алюмин|медн|свинц|"
    r"ртут|нефтепродукт|нефтесодерж|краск|лакокрас|растворител|щебен|гравий|"
    r"строительн\w*\s+(мусор|отход|материал)")
# наименование отхода начинается со слова-признака («Отходы…», «Лом…», «Осадок
# (шлам)…», «Грунт…») — такой объект считается отходом, даже если дальше в
# имени стоит среда («…нефтесодержащих сточных вод»: это отход, а не вода)
_WASTE_OBJECT_RX = re.compile(r"(?i)^\W*(?:" + _WASTE_WORDS + ")")
# слово-признак отхода где угодно в имени («Строительный мусор», «Спецодежда
# из натуральных волокон») — тоже отход, если имя не назвало среду
_WASTE_ANY_RX = re.compile(r"(?i)(?:" + _WASTE_WORDS + ")")
# объект исследований — явно не наименование отхода: подпись оглавления тома,
# договора, ведомости (ревью пачки 6: по списку слов-признаков отбраковывать
# НЕЛЬЗЯ — «Макулатура», «Навоз», «Антифриз», «Катализатор отработанный»,
# «Проба № 1» в протоколе другой лаборатории законны и в список не входят)
_NOT_WASTE_OBJECT_RX = re.compile(
    r"(?i)содержани[ея]|оглавлени|разраб\.?|н\.?\s*контр|транспортирован|услуг|"
    r"договор|перечень|ведомост|стоимост|смет[аы]\b|график|реквизит|заказчик|"
    r"исполнител|подпис|утвержда|согласован|пояснительн|раздел\s+\d|(?<![а-яё])том\s+\d")


def _no_yo(s) -> str:
    """Строка для регэкспов признаков отхода/среды: «ё» → «е» (значение записи
    не меняется). Одно правило для _WASTE_OBJECT_RX, _WASTE_ANY_RX,
    _NOT_WASTE_OBJECT_RX и _MEDIUM_OBJECT_RX: «Смёт с территории предприятия
    малоопасный» — тот же отход, что «Смет …» (Х-283)."""
    return str(s or "").replace("ё", "е").replace("Ё", "Е")


def _object_signs(obj) -> tuple[bool, bool, bool]:
    """(waste_head, medium, waste_like) для объекта исследований записи:
    waste_head — имя начинается со слова-признака отхода, содержит
    каталожное наименование или называет отход очистки сточных вод (осадок,
    ил, шлам, песок… перед словами о сточной воде); medium — объект называет среду (воздух, почва,
    вода, физфакторы, территория/земельный участок) и не начинается как
    отход; «территория»/«земельный участок» — среда, только если в имени нет
    ни одного слова-признака отхода; waste_like — отход по началу или по
    слову-признаку в имени, не среда."""
    o = _no_yo(obj).strip()
    if not o:
        return False, False, False
    waste_head = bool(_WASTE_OBJECT_RX.match(o)) or bool(catalog_waste_in(o)[0])
    if not waste_head:
        # отход очистки сточных вод назван не первым словом: «Обезвоженный
        # осадок очистки ливневых сточных вод», «Всплывающие нефтепродукты …
        # (сточных вод)» — имя отхода (осадок, ил, шлам, песок…) стоит перед
        # словами о воде; это отход, а не среда
        water = _WW_WATER_RX.search(o)
        waste_head = bool(water) and bool(_WW_WASTE_NOUN_RX.search(o[:water.start()]))
    medium = (not waste_head and bool(_MEDIUM_OBJECT_RX.search(o))
              and (bool(_MEDIUM_STRONG_RX.search(o)) or not _WASTE_ANY_RX.search(o)))
    waste_like = waste_head or (not medium and bool(_WASTE_ANY_RX.search(o)))
    return waste_head, medium, waste_like


def junk_reason(rec: dict) -> str:
    """Причина, по которой табличная запись СОСТАВА — не протокол состава
    отхода; пусто — запись годная. Биотесты не проверяются.

    Правила (общий случай не ломать — отбраковка только явного мусора):
      1. нет ни одного компонента;
      2. без ФККО, а объект исследований — среда (воздух, почва, вода, шум,
         радиация), и имя не начинается со слова-признака отхода;
      3. без ФККО и без наименования отхода, и номер — не по маске лаборатории
         (протокол по маске с нечитаемым полем отхода остаётся — неполный);
      4. без ФККО, объект назван, но это подпись оглавления/договора/
         ведомости (_NOT_WASTE_OBJECT_RX) — при любом номере; либо номера
         протокола нет вовсе, а в имени нет ни слова-признака отхода, ни
         каталожного наименования. Протокол ЛЮБОЙ лаборатории с номером и
         объектом вне списка слов («Макулатура», «Навоз», «Антифриз»,
         «Катализатор отработанный», «Проба № 1») — НЕ мусор (ревью пачки 6:
         общий случай завода/ИП/котельной не ломать);
      5. без ФККО и без номера протокола, состав неполный и мал (< 10 %,
         ≤ 3 строк) — лист реквизитов/договора, не таблица состава.
    Протокол любой лаборатории с номером и отходом в объекте (даже 1 строка
    2,5 % без ФККО) — НЕ мусор: остаётся неполной записью с пометкой."""
    if is_biotest_kind(rec.get("kind")):
        return ""
    if wastewater_medium(rec):
        # протокол КХА сточной воды (_record ставит wastewater) — признак для
        # приёма (декларация о составе сточных вод), состав отхода не берётся
        return WASTEWATER_KIND
    if rec.get("units_medium"):
        # строки таблицы — концентрации среды / кратность ПДК (мг/м³, мг/дм³,
        # «доли ПДК»), а не состав: протокол измерений среды (_record)
        return f"{AI_MEDIUM_REASON} — {rec['units_medium']}"
    if rec.get("units_conc_only") and not rec.get("substances"):
        # отход назван (ФККО/наименование), но все строки — концентрации или
        # кратность (мг/дм³, «доли ПДК»): массовой доли компонентов нет (_record)
        return conc_only_reason(rec["units_conc_only"])
    subs = [s for s in (rec.get("substances") or []) if isinstance(s, dict)]
    obj = str(rec.get("object") or "").strip()
    fkko = norm_fkko(rec.get("fkko") or "")
    no = str(rec.get("protocol_no") or "")
    try:
        total = float(rec.get("total_pct") or 0.0)
    except (TypeError, ValueError):
        total = 0.0
    has_fkko = len(fkko) == 11
    lab_no = is_lab_mask_no(no)
    waste_head, medium, waste_like = _object_signs(obj)
    if not subs:
        if rec.get("header_only"):
            # шапка протокола и зона результатов есть, строк — ни одной (OCR):
            # реквизиты в причине, чтобы они не пропали из отчёта приёма
            head = ", ".join(x for x in (
                f"дата {rec.get('date')}" if rec.get("date") else "",
                f"ФККО {fkko}" if has_fkko else "",
                f"отход «{obj[:60]}»" if obj else "") if x)
            return (f"{HEADER_ONLY_REASON}: шапка протокола прочитана"
                    f"{' (' + head + ')' if head else ''}, строк состава — ни одной, "
                    f"нужен повторный OCR листа")
        return "в таблице нет ни одного компонента"
    if medium and not has_fkko:
        return (f"протокол не о составе отхода — объект исследований «{obj[:60]}» "
                f"(воздух/почва/вода/физфакторы)")
    if not has_fkko and not lab_no and not obj:
        return "на листе нет ни кода ФККО, ни наименования отхода — состав не к чему привязать"
    if not has_fkko and obj and not waste_like and _NOT_WASTE_OBJECT_RX.search(_no_yo(obj)):
        return (f"на листе нет кода ФККО, а объект «{obj[:60]}» не похож на "
                f"наименование отхода (оглавление/договор/ведомость) — состав не к чему привязать")
    if not has_fkko and not no and obj and not waste_like:
        return (f"на листе нет ни кода ФККО, ни номера протокола, а объект «{obj[:60]}» "
                f"не похож на наименование отхода — состав не к чему привязать")
    n_rows = len(subs) + len([b for b in (rec.get("rows_bad") or []) if isinstance(b, dict)])
    if not has_fkko and not no and rec.get("incomplete") and total < 10.0 and n_rows <= 3:
        return (f"таблица без реквизитов протокола лаборатории (номера нет), "
                f"распознано {total:.1f} % в {len(subs)} строк. — не состав отхода")
    return ""


def _mark_junk(recs: list[dict]) -> list[dict]:
    """Пометить мусорные записи состава: rejected = причина, note «не
    принято: …», incomplete = True (строка отчёта приёма печатает note
    только у неполных записей; в базу запись не идёт — merge_into)."""
    for rec in recs:
        reason = junk_reason(rec)
        if reason:
            rec["rejected"] = reason
            rec["incomplete"] = True
            # сомнение «чей это протокол» (номер не выдан молча — _unnumber)
            # остаётся рядом с причиной отказа
            keep = [x.strip() for x in str(rec.get("note") or "").split(";")
                    if UNNUMBERED_NOTE in x]
            rec["note"] = "; ".join([f"не принято: {reason}"] + keep)
    return recs


def _plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} {one}"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} {few}"
    return f"{n} {many}"


def incomplete_note(rec: dict) -> str:
    """«распознано 61.4 % (7 строк) — проверьте протокол № … (файл, лист N)»;
    если часть строк прочитана без наименования (OCR) или с величиной,
    которой быть не может (rows_bad, ЗА-19) — и об этом."""
    n = len(rec.get("substances") or [])
    # номер пробы прочитан нечётко (Х-239): сырой номер с OCR-двойником в
    # note не пишется — note уходит в пометку неполного состава docx
    no = _no_label(rec, "без номера")
    rows = _plural(n, "строка", "строки", "строк")
    unnamed = int(rec.get("rows_unnamed") or 0)
    if unnamed:
        rows += (f", ещё {_plural(unnamed, 'строка', 'строки', 'строк')} "
                 f"с величиной без наименования")
    bad = _bad_rows_label(rec)
    if bad:
        rows += ", " + bad
    return (f"распознано {rec.get('total_pct', 0):.1f} % ({rows}) — проверьте "
            f"протокол № {no} ({src_file(rec.get('_src'))}, лист {rec.get('page') or '?'})")


def _refresh_note(rec: dict) -> None:
    """Пересобрать note: строка о неполноте — по текущему составу, прочие
    пометки (номер по акту, конфликт имени и кода) сохраняются."""
    extras = [x.strip() for x in str(rec.get("note") or "").split(";")
              if x.strip() and not x.strip().startswith("распознано")]
    parts = ([incomplete_note(rec)] if rec.get("incomplete") else []) + extras
    rec["note"] = "; ".join(parts)


def _absorb(out: list[dict], recs: list[dict], page_text: str) -> None:
    """Продолжение таблицы на следующей странице (нет своей шапки протокола
    и наименования отхода) — дописать к предыдущей записи."""
    for rec in recs:
        prev = out[-1] if out else None
        if (prev is not None and not rec.get("protocol_no") and not rec.get("object")
                and not _PROTOCOL_HEAD.search(page_text or "")
                and prev.get("page") == rec["page"] - 1):
            prev["substances"] = list(prev["substances"]) + list(rec["substances"])
            if rec.get("rows_bad"):
                prev["rows_bad"] = list(prev.get("rows_bad") or []) + list(rec["rows_bad"])
            prev["total_pct"] = total_percent(prev["substances"])
            prev["incomplete"] = not is_complete(prev["total_pct"]) or bool(prev.get("rows_bad"))
            prev["_src"] = f"{src_file(prev['_src'])} (листы {prev['page']}–{rec['page']})"
            if prev["substances"]:
                prev.pop("header_only", None)   # таблица продолжилась на следующем листе
            _refresh_note(prev)
            continue
        out.append(rec)


def _dedupe(recs: list[dict]) -> list[dict]:
    """Одна запись на протокол: если таблица одного и того же протокола
    встретилась дважды (лист протокола и лист «Результат расчёта»), остаётся
    более полная, реквизиты (ФККО/наименование) дополняются из второй."""
    out: list[dict] = []
    for rec in recs:
        dup = next((x for x in out if same_protocol(x, rec)), None)
        if dup is None:
            out.append(rec)
            continue
        keep, drop = (dup, rec) if _better(dup) >= _better(rec) else (rec, dup)
        keep_had_no = bool(norm_protocol_no(keep.get("protocol_no")))
        # наименование отхода у записи с кодом ФККО, но без имени, не берётся
        # с другого листа без кода (ЗП3-3: лист протокола с частью таблицы
        # стал записью после перезапуска зоны разбора, его имя с OCR-мусором
        # «…и и юляци.юных…» вытесняло имя соседнего листа, _fill_from_pages,
        # и каталог по коду, _object_from_code); у листа с кодом и именем —
        # как прежде
        own_code_no_name = bool(keep.get("fkko")) and not keep.get("object") and not drop.get("fkko")
        for k in ("fkko", "object", "protocol_no", "date", "lab", "lab_attestation",
                  "method_doc", "customer", "customer_inn", "sample_act", "sample_act_date",
                  "sample_id", "work_start", "work_end", "series"):
            if k == "object" and own_code_no_name:
                continue
            if not keep.get(k) and drop.get(k):
                keep[k] = drop[k]
        _carry_no_doubt(keep, drop, keep_had_no)
        if (keep.get("no_from_act") and not drop.get("no_from_act")
                and is_lab_mask_no(drop.get("protocol_no"))
                and same_protocol_no(keep.get("protocol_no"), drop.get("protocol_no"))):
            # номер, восстановленный по акту приёмки проб, подтверждён шапкой
            # другого листа того же протокола — сомнение «шапка не прочитана»
            # снимается (ЗП3-3: свидетель — шапка соседнего листа)
            keep.pop("no_from_act", None)
            keep["protocol_no"] = norm_protocol_no(drop["protocol_no"])
            keep["note"] = "; ".join(x.strip() for x in str(keep.get("note") or "").split(";")
                                     if x.strip() and not x.strip().startswith(
                                         "номер протокола восстановлен по акту"))
        _fill_sample_place(keep, drop)
        # второе чтение того же протокола (лист «Результат расчёта…») не
        # пропадает: его строки — в readings (объединение чтений при повторном
        # OCR, apply_reocr), невозможные величины — в сомнение (ЗА-19: строймусор
        # -3, лист 8 — 2 строки 41 %, лист 9 — «Текстиль 6,9» и «Кирпич 852352000»)
        if drop.get("substances") or drop.get("rows_bad") or drop.get("readings"):
            reading = {"page": drop.get("page"), "substances": list(drop.get("substances") or []),
                       "rows_bad": list(drop.get("rows_bad") or [])}
            if _calc_sheet_like(drop):
                reading["sheet"] = CALC_SHEET
            keep.setdefault("readings", []).extend([reading] + list(drop.get("readings") or []))
        # сумма 99–101, но не 100,00: значения согласуются со вторым чтением
        # того же протокола, если ровно один набор даёт 100 (ПЛ-7, P2-1 шаг 3)
        _reconcile_readings(keep)
        _refresh_note(keep)
        if keep is rec:
            out[out.index(dup)] = rec
    # безномерная запись рядом с номерным протоколом того же отхода, которую
    # не слили (лист далеко, шифр пробы другой) — сомнение, не молчание
    for rec in out:
        if norm_protocol_no(rec.get("protocol_no")):
            continue
        twin = next((x for x in out if x is not rec and norm_protocol_no(x.get("protocol_no"))
                     and match_waste(x, rec.get("fkko"), rec.get("object") or "")), None)
        if twin is not None and UNNUMBERED_NOTE not in str(rec.get("note") or ""):
            rec["note"] = "; ".join(x for x in (
                str(rec.get("note") or ""),
                f"{UNNUMBERED_NOTE} (в файле есть № {_no_label(twin)} того же отхода)") if x)
    return out


def _no_label(rec: dict, empty: str = "") -> str:
    """Номер протокола записи для пометки (note уходит в docx): у записи с
    сомнением в номере (ocr_no_unsure, Х-239) — серия без номера пробы, сырого
    номера с OCR-двойником («55501.26-Ю-Отх») в пометке нет."""
    no = str(rec.get("protocol_no") or "")
    if rec.get("ocr_no_unsure"):
        return f"{protocol_series(no) or 'серии'} (номер пробы прочитан нечётко)"
    return no or empty


_NO_UNSURE_NOTE = "номер не ясен"


def _carry_no_doubt(keep: dict, drop: dict, keep_had_no: bool = True) -> None:
    """_dedupe слил два листа одного протокола: keep взял номер у drop (у keep
    своего номера не было — лист «Результат расчёта» без шапки, состав полнее)
    либо номера равны. Сомнение в номере (ocr_no_unsure, protocol_no_raw, пометка
    «… номер не ясен — проверьте протокол») и пометка об исправлении номера
    («номер исправлен: OCR …», только если номер взят у drop) переходят в keep
    (ревью Х-239: иначе keep получал «55501.26-Ю-Отх» без флага, и по правилу
    «Ю» ≡ «10» merge_into вливал его в протокол -10, сомнение пропадало)."""
    kno, dno = norm_protocol_no(keep.get("protocol_no")), norm_protocol_no(drop.get("protocol_no"))
    if keep is drop or not dno or kno.lower() != dno.lower():
        return
    took = not keep_had_no                       # номер записи — с листа drop
    if drop.get("ocr_no_unsure"):
        keep["ocr_no_unsure"] = True
    if (took or drop.get("ocr_no_unsure")) and drop.get("protocol_no_raw") and not keep.get("protocol_no_raw"):
        keep["protocol_no_raw"] = drop["protocol_no_raw"]
    own = [x.strip() for x in str(keep.get("note") or "").split(";") if x.strip()]
    for part in (x.strip() for x in str(drop.get("note") or "").split(";")):
        if not part or part in own:
            continue
        if ((drop.get("ocr_no_unsure") and _NO_UNSURE_NOTE in part)
                or (took and part.startswith(OCR_NO_FIXED))):
            own.append(part)
    keep["note"] = "; ".join(own)
    if keep.get("ocr_no_unsure"):
        _scrub_raw_no(keep)


def _better(a: dict) -> tuple:
    """Оценка записи: полная > неполная; среди равных по полноте — состав из
    таблицы протокола > состав, дописанный из ИИ-разбора (substances_from,
    ПЛ-40: детерминированный разбор главнее ИИ — полная таблица того же
    протокола из другого файла заменяет ИИ-состав, а не отбрасывается как
    дубль при равной сумме); больше распознанных процентов > меньше, больше
    строк > меньше (реквизиты — ФККО, номер — всё равно дополняются из
    отброшенной записи)."""
    return (0 if a.get("incomplete") else 1,
            0 if a.get("substances_from") else 1,
            min(float(a.get("total_pct") or 0.0), 100.0),
            len(a.get("substances") or []))


CALC_SHEET = "Результат расчёта"
RECONCILED_MARK = "значения согласованы с"


def _calc_sheet_like(rec: dict) -> bool:
    """Запись прочитана с листа «Результат расчёта компонентного состава»
    лаборатории Л: у строк нет графы МИ (там «Источник информации») и нет
    подзаголовка «Морфологический/химический состав…» листа протокола."""
    subs = [s for s in (rec.get("substances") or []) if isinstance(s, dict)]
    return bool(subs) and not rec.get("analysis") and not any(s.get("mi") for s in subs)


def _reconcile_readings(rec: dict) -> str:
    """ПЛ-7 (P2-1 шаг 3): у записи сумма 99–101 %, но не 100,00 (± 0,005), а у
    того же протокола есть второе чтение (readings: лист протокола и лист
    «Результат расчёта…») — по каждой строке собираются варианты значения из
    всех чтений (ключ — словарное имя, как в union_composition), перебираются
    наборы (не больше 10 строк с вариантами); набор принимается, только если
    РОВНО ОДИН даёт 100,00 ± 0,005. Изменённые строки получают restored =
    "readings", в note — «значения согласованы с листом «Результат расчёта»
    (лист 6): «Прочее (неклассифицируемые материалы)» 69,56 → 69,5». Нет
    наборов или их больше одного — запись не меняется (документ выйдет
    черновиком с причиной — waste_refdata.SUM_MISMATCH_MARK). Строки не
    дописываются; записи с суммой вне 99–101 не трогаются (там apply_reocr).
    Возвращает текст пометки (пусто — ничего не изменено)."""
    import itertools
    from ecodoc.core import waste_refdata as R
    try:
        total = float(rec.get("total_pct") or 0.0)
    except (TypeError, ValueError):
        return ""
    if not is_complete(total) or abs(total - 100.0) <= 0.005:
        return ""
    readings = [r for r in (rec.get("readings") or [])
                if isinstance(r, dict) and r.get("substances")]
    subs = [s for s in (rec.get("substances") or []) if isinstance(s, dict)]
    if not readings or not subs:
        return ""

    def key(s) -> str:
        raw = str(s.get("name") or "").strip()
        canon = R.canonical_component(raw) or R.alias_component(raw)
        return R._name_key(canon or raw)

    def pct(s) -> float | None:
        v = R.parse_value(_sub_value(s))        # число из percent при пустом value
        if v is None:
            return None
        unit = _norm_unit(str(s.get("unit") or "")) or "%"
        v = v / R._DIV.get(unit, 1.0)
        return v if 0 < v <= 100 else None

    own = [pct(s) for s in subs]
    if any(v is None for v in own):
        return ""
    keys = [key(s) for s in subs]
    options: list[list[tuple[float, object]]] = [[(v, None)] for v in own]
    for rd in readings:
        for s in rd.get("substances") or []:
            if not isinstance(s, dict):
                continue
            k, v = key(s), pct(s)
            if not k or v is None or keys.count(k) != 1:
                continue
            i = keys.index(k)
            if all(abs(v - x) > 1e-6 for x, _ in options[i]):
                options[i].append((v, rd))
    varied = [i for i, o in enumerate(options) if len(o) > 1]
    if not varied or len(varied) > 10:
        return ""
    fixed = sum(own[i] for i in range(len(subs)) if i not in varied)
    hits = []
    for combo in itertools.product(*(options[i] for i in varied)):
        if abs(fixed + sum(v for v, _ in combo) - 100.0) <= 0.005:
            hits.append(combo)
            if len(hits) > 1:
                return ""
    if len(hits) != 1:
        return ""
    changes, pages, calc = [], [], True
    for i, (v, rd) in zip(varied, hits[0]):
        if rd is None:
            continue
        s = subs[i]
        changes.append(f"«{s.get('name')}» {_fmt_num(own[i])} → {_fmt_num(v)}")
        s["value"], s["unit"], s["restored"] = round(v, 4), "%", "readings"
        if rd.get("page") and rd["page"] not in pages:
            pages.append(rd["page"])
        calc = calc and rd.get("sheet") == CALC_SHEET
    if not changes:
        return ""
    where = (f"листом «{CALC_SHEET}»" if calc else "другим чтением того же протокола")
    if pages:
        where += " (" + ("лист " if len(pages) == 1 else "листы ") \
            + ", ".join(str(p) for p in pages) + ")"
    mark = f"{RECONCILED_MARK} {where}: " + ", ".join(changes)
    rec["total_pct"] = total_percent(subs)
    rec["incomplete"] = not is_complete(rec["total_pct"]) or bool(rec.get("rows_bad"))
    rec["reconciled"] = mark
    rec["note"] = "; ".join(x for x in (str(rec.get("note") or ""), mark) if x)
    return mark


# ──────────────────────────── биотесты ────────────────────────────
#
# проверка объектов 19.09.2026 (объект В: 8 протоколов NNNNN.NN-N-ТОтх,
# объект Б: 13, объект А: 3 + 3): протоколы токсикологических
# исследований ИИ читал как «биотест» без результата, кратности и связи с
# отходом, с датой акта приёмки проб вместо даты протокола; документы писали
# «биотестирование требуется». Здесь протокол собирается из листов скана
# детерминированно: шапка «ПРОТОКОЛ ТОКСИКОЛОГИЧЕСКИХ…» с номером
# NNNNN.NN-N-ТОтх → лист «РЕЗУЛЬТАТЫ БИОТЕСТИРОВАНИЯ» → примечания с выводом
# о классе и «Конец протокола».

_BIO_START = re.compile(r"протокол\s+токсиколог", re.I)
_BIO_SIGNS = re.compile(r"биотестируем|тест-организм|daphnia|chlorella|биотестирован", re.I)
_BIO_END = re.compile(r"конец\s+протокола", re.I)
_BIO_HEAD_PAGE = re.compile(r"биотестируем\w+\s+сред", re.I)
_COMP_PAGE = re.compile(r"протокол\s+иссле|результат\w*\s+расч[её]та|акт\w*\s+при[её]мки\s+проб\s*\n"
                        r"|^\W*акт\w*\s+при[её]мки", re.I | re.M)
_BIO_NO_EFFECT = re.compile(r"(?<![а-яa-z])(?:не|he|ne|нe)\s*оказыва\w*", re.I)
_BIO_EFFECT = re.compile(r"(?<![а-яa-z])оказыва\w*\s+(?:острое\s+)?токсическ", re.I)
_BIO_CLASS = re.compile(r"относится\s+к\W{0,6}(?P<cls>I{1,3}|IV|V|У|[1-5])\W{0,3}класс", re.I)
_BIO_DILUTION = re.compile(r"(?:ТКР|БКР|кратност\w*\s+разбавлен\w*)\W{0,25}(?:=|составля\w*|равн\w*)?"
                           r"\W{0,6}(?P<n>\d+(?:[.,]\d+)?)", re.I)
_BIO_ORGANISMS = (("Daphnia magna Straus", r"daphnia|дафни"),
                  ("Chlorella vulgaris Beijer", r"chlorella|хлорелл"),
                  ("Paramecium caudatum", r"paramecium|парамец|инфузори"),
                  ("Scenedesmus quadricauda", r"scenedesmus|сценедесм"))


def biotest_records(pages: list[str], src_name: str) -> list[dict]:
    """Протоколы биотестирования (токсикологических исследований) из
    постраничного текста документа → записи extra.lab_results вида
    {kind: "биотест", protocol_no, date, lab, lab_attestation, object, fkko,
     method: "table", method_doc, test_organisms, medium, result
     («не оказывает» / «оказывает» / ""), safe_dilution (кратность
     разбавления без вредного воздействия: 1 — сама вытяжка), hazard_class
     (вывод протокола о классе, обычно 5), sample_act, sample_act_date,
     _src, page, pages}.
    ФККО в таких протоколах нет — код берётся по каталогу, только если
    наименование отхода совпало с каталожным дословно."""
    groups: list[dict] = []
    cur: dict | None = None
    for i, raw in enumerate(pages, 1):
        text = norm_text(raw or "")
        if not text.strip():
            continue
        no = _bio_no(text)
        # продолжение открытого протокола: лист без номера либо с тем же
        # номером в подвале («Протокол № … составлен … Лист 2 из 3»)
        cont = cur is not None and (not no or not cur["no"] or same_protocol_no(no, cur["no"])) \
            and not _BIO_START.search(text) and not _BIO_HEAD_PAGE.search(text)
        if cont and _COMP_PAGE.search(text) and not _BIO_SIGNS.search(text):
            cur = None                      # лист другого протокола / акт
            continue
        if cont:
            cur["pages"].append(i)
            cur["texts"].append(text)
            cur["no"] = cur["no"] or no
            if _BIO_END.search(text):
                cur = None
            continue
        # первый лист протокола: шапка «ПРОТОКОЛ ТОКСИКОЛОГИЧЕСКИХ…», либо
        # номер -ТОтх с признаками биотеста, либо (шапка не распозналась)
        # поле «Биотестируемая среда» первого листа
        if (_BIO_START.search(text) or (no and _BIO_SIGNS.search(text))
                or (_BIO_HEAD_PAGE.search(text) and _BIO_SIGNS.search(text))):
            cur = {"pages": [i], "texts": [text], "no": no,
                   "head": bool(_BIO_START.search(text) or _BIO_HEAD_PAGE.search(text))}
            groups.append(cur)
            if _BIO_END.search(text):
                cur = None
            continue
        cur = None
    out: list[dict] = []
    heads: list[bool] = []
    for g in groups:
        rec = _biotest_record("\n".join(g["texts"]), g["pages"], src_name)
        if rec is not None:
            out.append(rec)
            heads.append(g["head"])
    out = _merge_bio_page_twins(out, heads)
    return _dedupe_biotests(out)


def _bio_digit_twin(main_no, twin_no) -> bool:
    """Номер twin_no — тот же номер серии лаборатории main_no с одной другой
    цифрой номера заявки (OCR: «55504.26-11-ТОтх» → «55004.26-11-ТОтх»): год,
    номер пробы и суффикс те же, длина заявки та же, различие — ровно в одной
    цифре."""
    rx = r"^(\d{4,5})\.(\d{2})-(\d{1,2}(?:-\d{1,2})?)-(Т?Отх)$"
    ma, mb = re.match(rx, norm_protocol_no(main_no)), re.match(rx, norm_protocol_no(twin_no))
    if not (ma and mb) or ma.group(2, 3, 4) != mb.group(2, 3, 4):
        return False
    a, b = ma.group(1), mb.group(1)
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1


_BIO_RESULT_FIELDS = ("result", "safe_dilution", "hazard_class", "medium", "method_doc")
_BIO_CLASH_FIELDS = (("result", "результат"), ("safe_dilution", "кратность разбавления"),
                     ("hazard_class", "класс опасности"))


def _bio_value(v) -> str:
    s = re.sub(r"\s+", " ", str(v)).strip().lower()
    try:
        return f"{float(s.replace(',', '.')):g}"
    except ValueError:
        return s


def _bio_result_clash(main: dict, twin: dict) -> str:
    """Вывод листов-двойника, отличный от уже прочитанного вывода основной
    записи: «результат «оказывает», у основной записи «не оказывает»»; пусто —
    противоречия нет (у одной из записей поле пустое либо значения равны)."""
    parts = []
    for k, label in _BIO_CLASH_FIELDS:
        a, b = main.get(k), twin.get(k)
        if a in (None, "") or b in (None, "") or _bio_value(a) == _bio_value(b):
            continue
        parts.append(f"{label} «{b}», у № {norm_protocol_no(main.get('protocol_no'))} — «{a}»")
    return ", ".join(parts)


def _merge_bio_page_twins(recs: list[dict], heads: list[bool]) -> list[dict]:
    """Листы результата протокола биотестирования, у которых номер на
    колонтитуле прочитан с другой цифрой заявки (Х-285, объект Б:
    протокол 55504.26-11-ТОтх — шапка на листе 100, результат на листах
    101–102 с колонтитулом «№ 55004.26-11 -ТОтх»), — продолжение того
    протокола, а не отдельный протокол: результат, кратность, класс и прочие
    пустые поля результата переходят в основную запись, двойник не заводится,
    в note основной — «листы 101–102: продолжение протокола, номер на
    колонтитуле прочитан как …». Сливается, только когда у двойника нет своей
    шапки («ПРОТОКОЛ ТОКСИКОЛОГИЧЕСКИХ…», «Биотестируемая среда»), объекта и
    лаборатории, его листы идут сразу за листами основной записи и номер
    отличается одной цифрой заявки при том же номере пробы и суффиксе
    (_bio_digit_twin). Запись с сомнением в номере (ocr_no_unsure, Х-239) — не
    сливается. Вывод двойника (результат, кратность, класс), отличный от уже
    прочитанного вывода основной записи, — не продолжение, а возможно другой
    протокол (у лаборатории Л заявки 55501/55502/55503/55504 одного заказчика
    отличаются одной цифрой): двойник остаётся отдельной записью с пометкой о
    сомнении в номере, его вывод не теряется (ревью Х-285)."""
    out: list[dict] = []
    for rec, head in zip(recs, heads):
        main = out[-1] if out else None
        pages = [p for p in rec.get("pages") or [] if isinstance(p, int)]
        mpages = [p for p in (main or {}).get("pages") or [] if isinstance(p, int)]
        if (main is not None and not head and pages and mpages and pages[0] == mpages[-1] + 1
                and not str(rec.get("object") or "").strip() and not str(rec.get("lab") or "").strip()
                and not rec.get("ocr_no_unsure") and not main.get("ocr_no_unsure")
                and _bio_digit_twin(main.get("protocol_no"), rec.get("protocol_no"))):
            clash = _bio_result_clash(main, rec)
            if clash:
                span = f"лист {pages[0]}" if len(pages) == 1 else f"листы {pages[0]}–{pages[-1]}"
                rec["note"] = "; ".join(x for x in (
                    str(rec.get("note") or ""),
                    f"{span}: номер на колонтитуле {norm_protocol_no(rec.get('protocol_no'))} отличается "
                    f"одной цифрой заявки от № {norm_protocol_no(main.get('protocol_no'))} на соседнем "
                    f"листе {mpages[-1]}, но вывод другой ({clash}) — проверьте протокол") if x)
                out.append(rec)
                continue
            for k in _BIO_RESULT_FIELDS:
                if main.get(k) in (None, "") and rec.get(k) not in (None, ""):
                    main[k] = rec[k]
            orgs = list(main.get("test_organisms") or [])
            main["test_organisms"] = orgs + [o for o in rec.get("test_organisms") or [] if o not in orgs]
            main["pages"] = sorted(set(mpages) | set(pages))
            p0, p1 = main["pages"][0], main["pages"][-1]
            main["_src"] = f"{src_file(main['_src'])} ({'лист ' + str(p0) if p0 == p1 else f'листы {p0}–{p1}'})"
            notes = [x.strip() for x in str(main.get("note") or "").split(";") if x.strip()]
            if main.get("result"):
                notes = [x for x in notes if not x.startswith("результат биотестирования не распознан")]
            span = f"лист {pages[0]}" if len(pages) == 1 else f"листы {pages[0]}–{pages[-1]}"
            notes.append(f"{span}: продолжение протокола, номер на колонтитуле прочитан как "
                         f"{norm_protocol_no(rec.get('protocol_no'))}")
            main["note"] = "; ".join(notes)
            continue
        out.append(rec)
    return out


def _bio_no(text: str, with_date: bool = False):
    """Номер протокола биотестирования (суффикс -ТОтх) на листе: не после
    «акт приёмки проб»; сначала шапка «ПРОТОКОЛ … №», затем подвал
    «Протокол № … составлен». with_date — вернуть (номер, дата за номером)."""
    best: tuple[int, str, str] | None = None
    bio_page = _BIO_SIGNS.search(text) is not None
    for mm in _PROTO_MASK.finditer(text):
        no = _mask_no(mm)
        before = text[max(0, mm.start() - 60):mm.start()]
        after = text[mm.end():mm.end() + 60]
        if not no.endswith("ТОтх"):
            # подвал листа биотеста «Протокол № 55502.26-3-Отх составлен …»
            # (OCR потерял «Т» суффикса): на листе с признаками биотеста
            # это номер того же протокола
            if not (bio_page and re.search(r"протокол", before, re.I)
                    and re.search(r"составлен", after, re.I)):
                continue
            no = no[:-len("Отх")] + "ТОтх"
        if _NOT_PROTO_BEFORE.search(before):
            continue
        # дата — только «от <дата>» сразу за номером; даты работ («начало
        # 4 августа 2026 г.») и акта приёмки — не дата протокола (СР-СОСТ D14)
        dm = re.match(r"\W{0,4}(?:от|oт|ot)\s*(?P<date>" + _DATE_PAT + ")", after, re.I)
        date = _norm_date(dm.group("date")) if dm else ""
        weight = (2 if re.search(r"протокол", before, re.I) else 1) + (1 if date else 0)
        if best is None or weight > best[0]:
            best = (weight, no, date)
    if with_date:
        return (best[1], best[2]) if best else ("", "")
    return best[1] if best else ""


def _biotest_record(text: str, pages: list[int], src_name: str) -> dict | None:
    no, date = _bio_no(text, with_date=True)
    if not no:
        return None
    info = context_info(text)
    if not date and info["protocol_no"] and same_protocol_no(info["protocol_no"], no):
        date = info["date"]
    act, act_date = _sample_act(text)
    obj = info["object"]
    fkko, cat_name = catalog_waste_in(text)
    if cat_name or not obj or _junk(obj):
        obj = cat_name or obj           # дословное каталожное имя главнее OCR-строки
    organisms = [name for name, rx in _BIO_ORGANISMS if re.search(rx, text, re.I)]
    medium = ""
    mm = re.search(r"биотестируем\w+\s+сред\w*\W{0,6}([а-яё]+\s+вытяжк\w*)", text, re.I)
    if mm:
        medium = mm.group(1).lower()
    elif re.search(r"водн\w+\s+вытяжк", text, re.I):
        medium = "водная вытяжка"        # подпись поля и значение OCR разнёс по листу
    result, dilution = _bio_result(text)
    cls = _bio_class(text, result)
    method_doc = ""
    md = re.search(r"(ПНД\s*Ф\s*Т\s*[\d.:\-]+)", text, re.I)
    if md:
        method_doc = re.sub(r"\s+", " ", md.group(1))
    span = (f"лист {pages[0]}" if len(pages) == 1
            else f"листы {pages[0]}–{pages[-1]}")
    rec = {"kind": KIND_BIOTEST, "protocol_no": no, "date": date, "lab": info["lab"],
           "lab_attestation": info["lab_attestation"], "object": obj, "fkko": fkko,
           "method": METHOD, "method_doc": method_doc, "test_organisms": organisms,
           "medium": medium, "result": result, "safe_dilution": dilution,
           "hazard_class": cls, "sample_act": act, "sample_act_date": act_date,
           "substances": [], "_src": f"{src_name} ({span})", "page": pages[0],
           "pages": list(pages), "note": ""}
    # заказчик биотеста — с листа, как у протокола состава («Сведения о
    # заказчике: … для ООО «АЛЬФАСТРОЙ» (… ИНН 7800000002 …)», лист 32 пакета
    # серии M): без него все биотесты шли рангом 1 «заказчик не прочитан», и
    # чужая серия N «для организации А» не отличалась от своей (ЗА-20, К1)
    for k in ("customer", "customer_inn", "sample_place", "lab_raw"):
        if info.get(k):
            rec[k] = info[k]
    if not result:
        rec["note"] = (f"результат биотестирования не распознан — проверьте протокол "
                       f"№ {no} ({src_name}, {span})")
    if info.get("sample_place_doubt") and not info.get("sample_place"):
        # графа «Фактический адрес отбора проб» есть, значение не восстановлено
        rec["note"] = "; ".join(x for x in (rec["note"], info["sample_place_doubt"]) if x)
    return rec


_BIO_CLASS_ROW = re.compile(
    r"класс\w*\s+опасност\w*(?:\s+отход\w*)?[^\n]{0,20}\n(?:[^\n]*\n){0,3}?[^\n]*?"
    r"(?:не|he|ne|нe)\s*оказыва\w*[^\n]{0,60}?(?<![А-ЯA-Za-zа-я])(?P<cls>V|У|IV|III|II|I)(?![А-ЯA-Za-zа-я])", re.I)
_BIO_PURPOSE_V = re.compile(r"подтвержден\w+\s+(?:V|У|5)\s*класс", re.I)


def _bio_class(text: str, result: str) -> int | None:
    """Класс опасности по протоколу биотестирования (СР-СОСТ D14): (1) вывод
    «…проба отхода относится к V (У) классу опасности»; (2) графа «Класс
    опасности» таблицы результатов рядом с «Не оказывает … действие»; (3)
    цель «Исследование проб для подтверждения V класса опасности» при
    результате «не оказывает» (при разбавлении 1 — V класс по ПНД Ф Т
    14.1:2:3:4.12-06/4.10-04). Класс V — только при результате «не
    оказывает»; при токсическом действии явный вывод протокола берётся как
    есть, а «V» из цели/таблицы не подставляется."""
    cls = None
    mc = _BIO_CLASS.search(text)
    if mc:
        tok = mc.group("cls").upper()
        cls = int(tok) if tok.isdigit() else {"I": 1, "II": 2, "III": 3, "IV": 4,
                                              "V": 5, "У": 5}.get(tok)
    if cls is None and result == "не оказывает":
        mr = _BIO_CLASS_ROW.search(text)
        if mr:
            tok = mr.group("cls").upper()
            cls = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "У": 5}.get(tok)
        elif _BIO_PURPOSE_V.search(text):
            cls = 5
    if cls == 5 and result and result != "не оказывает":
        return None
    return cls


def _sample_act(text: str) -> tuple[str, str]:
    """«Акт приёмки проб: № 55502.26-1-4 от 6 августа 2026 г.» → («№ 55502.26-1-4
    от 06.08.2026», «06.08.2026»)."""
    m = re.search(r"акт\w*\s+при[её]мки\s+проб\W{0,8}(?:№|no|ne|n)?\s*"
                  r"(?P<no>\d[\d .,\-–]*\d)\s*(?:от|oт)\s*"
                  r"(?P<date>" + _DATE_PAT + ")", text, re.I)
    if not m:
        # OCR разнёс подпись поля и значение: номер акта на несколько проб
        # «№55502.26-1-4 от 6 августа 2026 г.» (без суффикса протокола)
        m = re.search(r"(?:№|no|ne)\s*(?P<no>\d{5}\s*[.,„‚']?\s*\d{2}\s*[-–]\s*\d{1,2}"
                      r"\s*[-–]\s*\d{1,2})(?![\s\-–]*[ТT]?[ОO][тrT][хxX])\s*(?:от|oт)\s*"
                      r"(?P<date>" + _DATE_PAT + ")", text, re.I)
    if not m:
        dm = re.search(r"дата\s+поступлени\w+\s+проб\W{0,12}(?P<date>" + _DATE_PAT + ")",
                       text, re.I)
        return ("", _norm_date(dm.group("date"))) if dm else ("", "")
    no = norm_protocol_no(m.group("no"))
    date = _norm_date(m.group("date"))
    return (f"№ {no}" + (f" от {date}" if date else "")), date


def _bio_result(text: str) -> tuple[str, int | float | None]:
    """(«не оказывает» | «оказывает» | "", кратность разбавления без
    вредного воздействия). Итог — по строкам «Не оказывает (острое)
    токсическое действие» раздела «РЕЗУЛЬТАТЫ БИОТЕСТИРОВАНИЯ» (обе
    методики), при токсичности — величина ТКР/БКР из текста."""
    # итоговые строки («48 часов — Не оказывает острое токсическое действие»,
    # «22 часа — Не оказывает токсическое действие») ищутся по всему тексту:
    # OCR может поставить заголовок «РЕЗУЛЬТАТЫ БИОТЕСТИРОВАНИЯ» после них,
    # а слово «действие» — через строку («…токсическое\n48 часов\nдействие»)
    concl = [x for x in re.finditer(r"(?:не|he|ne|нe)?\s*оказыва\w*\s+(?:острое\s+)?"
                                    r"токсическ\w*(?:\s+\S{1,12}){0,4}?\s+действ", text, re.I)]
    if concl:
        toxic = [c for c in concl if not re.match(r"^\s*(не|he|ne|нe)\b", c.group(0), re.I)]
        if not toxic:
            return "не оказывает", 1
        md = _BIO_DILUTION.search(text)
        return "оказывает", (_parse_num(md.group("n")) if md else None)
    # нет итоговых строк (лист результатов не распознан): по строке «1 (без
    # разбавления) … не оказывает»
    if re.search(r"без\s+разбавлен\w*\)?[^\n]{0,20}(?:не|he|ne|нe)\s*оказыва", text, re.I):
        return "не оказывает", 1
    if _BIO_NO_EFFECT.search(text) and not _BIO_EFFECT.search(text):
        return "не оказывает", 1
    return "", None


_BIO_NO_RESULT = "результат биотестирования не распознан"


def _span_label(pages) -> str:
    """«лист 5» / «листы 100–103» (диапазон от первого до последнего листа —
    как в _src записи биотеста)."""
    pp = sorted({int(p) for p in (pages or []) if isinstance(p, int) and p})
    if not pp:
        return "лист ?"
    return f"лист {pp[0]}" if len(pp) == 1 else f"листы {pp[0]}–{pp[-1]}"


def _dedupe_biotests(recs: list[dict]) -> list[dict]:
    """Один протокол — одна запись: листы, попавшие в разные группы,
    сливаются (реквизиты дополняются, диапазон листов расширяется).

    Пометки обеих записей сохраняются без повторов (П4-6: прежде при
    результате note обнулялся — пропадали «листы 101–102: продолжение
    протокола…» _merge_bio_page_twins и сомнение заказчика); снимается только
    устаревшая «результат биотестирования не распознан» (результат есть) и
    сомнение о месте отбора, если место прочитано. Вывод второй записи, не
    совпадающий с выводом первой (результат, кратность, класс — _bio_result_clash),
    не теряется молча (П4-R5): «лист 9: результат «оказывает», у листа 5 — «не
    оказывает» — проверьте протокол» в note и в result_doubt (справка о V
    классе по такой записи — только черновик)."""
    out: list[dict] = []
    for rec in recs:
        dup = next((x for x in out if same_protocol_no(x["protocol_no"], rec["protocol_no"])), None)
        if dup is None:
            out.append(rec)
            continue
        clash = [(label, dup.get(k), rec.get(k)) for k, label in _BIO_CLASH_FIELDS
                 if _bio_result_clash({k: dup.get(k)}, {k: rec.get(k)})]
        dup_span = _span_label(dup.get("pages") or [dup.get("page")])
        rec_span = _span_label(rec.get("pages") or [rec.get("page")])
        for k in ("date", "object", "fkko", "lab", "lab_attestation", "result",
                  "safe_dilution", "hazard_class", "sample_act", "sample_act_date",
                  "method_doc", "medium", "sample_place"):
            if not dup.get(k) and rec.get(k):
                dup[k] = rec[k]
        dup["pages"] = sorted(set(dup["pages"]) | set(rec["pages"]))
        span = _span_label(dup["pages"])
        dup["_src"] = f"{src_file(dup['_src'])} ({span})"
        # сомнение о месте отбора остаётся, пока места нет ни в одном чтении (ПЛ-9)
        place_doubt = (not dup.get("sample_place")
                       and SAMPLE_PLACE_DOUBT in f"{dup.get('note') or ''} {rec.get('note') or ''}")
        parts: list[str] = []
        for part in (x.strip() for x in f"{dup.get('note') or ''};{rec.get('note') or ''}".split(";")):
            if not part or part == SAMPLE_PLACE_DOUBT:
                continue
            if part.startswith(_BIO_NO_RESULT):
                if dup.get("result") or any(x.startswith(_BIO_NO_RESULT) for x in parts):
                    continue
                part = re.sub(r"\((.*?), лист[ыа]? [\d–]+\)$", lambda m: f"({m.group(1)}, {span})", part)
            if part not in parts:
                parts.append(part)
        if clash:
            doubt = (f"{rec_span}: "
                     + ", ".join(f"{label} «{b}», у {dup_span.replace('лист ', 'листа ', 1).replace('листы ', 'листов ', 1)}"
                                 f" — «{a}»" for label, a, b in clash)
                     + " — проверьте протокол")
            if doubt not in parts:
                parts.append(doubt)
            dup["result_doubt"] = "; ".join(x for x in (str(dup.get("result_doubt") or ""), doubt) if x)
        if place_doubt:
            parts.append(SAMPLE_PLACE_DOUBT)
        dup["note"] = "; ".join(parts)
    return out


_CATALOG_NAMES: list[tuple[str, str, str]] | None = None


def _catalog_names() -> list[tuple[str, str, str]]:
    """[(нормализованное имя, код, имя каталога)] — длинные имена первыми."""
    global _CATALOG_NAMES
    if _CATALOG_NAMES is None:
        from ecodoc.core import fkko as _fkko
        items = []
        for code, rec in _fkko.codes().items():
            name = str(rec.get("name") or "")
            key = norm_name(name)
            if len(code) == 11 and code[-1] != "0" and len(key) >= 12:
                items.append((key, code, name))
        items.sort(key=lambda x: -len(x[0]))
        _CATALOG_NAMES = items
    return _CATALOG_NAMES


def catalog_waste_in(text: str) -> tuple[str, str]:
    """Наименование отхода по каталогу ФККО, встретившееся в тексте дословно
    (после нормализации регистра/пунктуации/переносов), и его код. Ничего не
    подбирается по похожести: нет дословного совпадения — («», «")."""
    key = norm_name(text)
    if len(key) < 12:
        return "", ""
    for nkey, code, name in _catalog_names():
        if nkey in key:
            return code, name
    return "", ""


# ──────────────────────────── сопоставление ────────────────────────────

_STOP = {"отходы", "отход", "прочие", "прочая", "прочий", "изделия", "изделий",
         "или", "для", "при", "менее", "более", "виде", "иных", "иные",
         "незагрязненные", "незагрязненный", "незагрязненная", "утратившие",
         "утративший", "утратившая", "потребительские", "свойства", "форме",
         "количестве"}


def norm_name(s: str) -> str:
    """Нижний регистр, ё→е, без скобок и пунктуации, один пробел."""
    s = str(s or "").lower().replace("ё", "е")
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-zа-я0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _words(s: str) -> set[str]:
    return {w for w in norm_name(s).split() if len(w) > 3 and w not in _STOP}


def names_match(a: str, b: str) -> bool:
    """Одно и то же наименование отхода: первые 40 символов нормализованных
    строк совпадают либо пересечение слов длиннее 3 букв ≥ 70 %."""
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb or len(na) < 8 or len(nb) < 8:
        return False
    if na[:40] == nb[:40]:
        return True
    wa, wb = _words(na), _words(nb)
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.7


def match_waste(rec: dict, fkko, name: str = "") -> bool:
    """Запись протокола — про этот отход: по коду ФККО, иначе по наименованию."""
    if not isinstance(rec, dict):
        return False
    code = norm_fkko(fkko or "")
    rcode = norm_fkko(rec.get("fkko") or "")
    if code and rcode:
        return code == rcode
    target = " ".join(str(rec.get(k) or "") for k in ("object", "waste", "name"))
    if code and len(code) == 11 and code in re.sub(r"\D", "", target):
        return True
    return names_match(target, name)


def is_lab_mask_no(no) -> bool:
    """Номер в написании по маске лаборатории («55501.26-1-Отх», «55502.26-2-ТОтх»):
    распознан по маске лаборатории, а не запасным поиском «№ …»."""
    return bool(re.fullmatch(r"\d{4,5}\.\d{2}-\d{1,2}(?:-\d{1,2})?-Т?Отх",
                             norm_protocol_no(no)))


def _loose_no(s: str) -> str:
    """Номер без разницы в разделителях и регистре: «1234/56» ≡ «1234-56» ≡
    «1234 / 56» (ИИ пишет «/» как «-»), «125/Б-24» ≡ «125/б-24»."""
    return re.sub(r"[/.\-–]+", "-", norm_protocol_no(s).lower()).strip("-")


def same_protocol_no(a, b) -> bool:
    """Один и тот же номер протокола в разном написании: «55501 .26 -1 -Отх»,
    «5550126-1-Отх», ИИ-варианты «55501-1», «55502.26-2-Отх» (потерянная «Т»
    суффикса биотеста) — по ключу (заявка, проба); номера других лабораторий
    («1234/56», «12345-67/89», «125/Б-24») — без разницы в разделителях и
    регистре; иначе точное сравнение."""
    na, nb = norm_protocol_no(a), norm_protocol_no(b)
    if not na or not nb:
        return False
    if na.lower() == nb.lower():
        return True
    ka, kb = protocol_key(na), protocol_key(nb)
    if ka[1] and kb[1]:
        return ka == kb
    # номер пробы с OCR-двойником цифры (ЗП3-3): «55501.26-Ю-Отх» ≡
    # «55501.26-10-Отх», но ≢ «55501.26-11-Отх» и ≢ «55501.26-1-Отх»
    fa, fb = ocr_series_digits(na)[0], ocr_series_digits(nb)[0]
    if fa or fb:
        na2, nb2 = fa or na, fb or nb
        kfa, kfb = protocol_key(na2), protocol_key(nb2)
        if kfa[1] and kfb[1]:
            return kfa == kfb
        if not (kfa[1] or kfb[1]):                  # заявка из 4 цифр: «1320.26-Ю-Отх»
            return _loose_no(na2) == _loose_no(nb2)
        return False
    if ka[1] or kb[1]:
        return False
    return _loose_no(na) == _loose_no(nb)


def rec_has_no(rec: dict, no) -> bool:
    """У записи номер протокола `no` (same_protocol_no). Запись с сомнением в
    номере (ocr_no_unsure: номер пробы прочитан с OCR-двойником, а акт
    приёмки проб того же листа называет другой номер — Х-239) по OCR-правилу
    «Ю» ≡ «10» ни с кем не совпадает: только тот же номер в том же написании
    (после нормализации) — иначе её лист сливался с протоколом -10 и сомнение
    пропадало."""
    lno = norm_protocol_no((rec or {}).get("protocol_no"))
    if (rec or {}).get("ocr_no_unsure"):
        return bool(lno) and lno.lower() == norm_protocol_no(no).lower()
    return same_protocol_no(lno, no)


def same_protocol(a: dict, b: dict) -> bool:
    """Та же таблица того же документа: номер протокола, иначе ФККО/имя."""
    if src_file(a.get("_src")) != src_file(b.get("_src")):
        return False
    na, nb = norm_protocol_no(a.get("protocol_no")), norm_protocol_no(b.get("protocol_no"))
    if na and nb:
        if a.get("ocr_no_unsure") or b.get("ocr_no_unsure"):
            return _unsure_same(a, b, na, nb)          # Х-239: не по OCR-правилу
        return same_protocol_no(na, nb)
    if na or nb:
        # лист того же протокола, где шапка не прочиталась (номера нет): тот
        # же отход по ФККО/наименованию, совместимые даты (равны либо одна
        # пустая) И признаки того же протокола — соседний лист (|page − page|
        # ≤ 2) либо общий шифр пробы / акт приёмки — одна запись на протокол
        # (дедуп по (номер, дата)); иначе это может быть ДРУГОЙ протокол того же
        # отхода (две точки отбора в один день) — обе записи остаются, у
        # безномерной — сомнение (ревью C1 № 9)
        da, db = str(a.get("date") or ""), str(b.get("date") or "")
        if da and db and da != db:
            return False
        if a.get("ocr_no_unsure") or b.get("ocr_no_unsure"):
            # номер пробы с сомнением (Х-239): безномерный лист с актом приёмки
            # проб другого номера — лист другого протокола (акт той же записи
            # и есть причина сомнения), не сливать
            ka, kb = _act_key(a.get("sample_act")), _act_key(b.get("sample_act"))
            if ka[1] and kb[1] and ka != kb:
                return False
        if not _same_sheet_neighbours(a, b):
            return False
        if not match_waste(a, b.get("fkko"), b.get("object") or ""):
            return False
        fa, fb = norm_fkko(a.get("fkko") or ""), norm_fkko(b.get("fkko") or "")
        return bool((fa and fb and fa == fb) or (a.get("object") and b.get("object")))
    return match_waste(a, b.get("fkko"), b.get("object") or "")


def _rec_pages(rec: dict) -> set[int]:
    """Листы записи: page, pages и листы прочих чтений того же протокола
    (readings, _dedupe)."""
    pp = [rec.get("page")] + list(rec.get("pages") or []) + [
        r.get("page") for r in rec.get("readings") or [] if isinstance(r, dict)]
    return {p for p in pp if isinstance(p, int) and p}


def _unsure_same(a: dict, b: dict, na: str, nb: str) -> bool:
    """Обе записи с номером, у одной сомнение в номере (ocr_no_unsure). Тот же
    протокол — только тот же номер в том же написании (не по OCR-правилу «Ю» ≡
    «10», Х-239) и акты приёмки проб не противоречат: оба названы — равны. Номер
    цифрами с сомнением (CR-1: собственный акт называет другой номер пробы,
    «55501.26-10-Отх» при акте № 55501.26-11) совпадает в написании с настоящим
    протоколом -10 соседнего листа — без акта у второй записи это тот же
    протокол, только если это тот же лист (повторное чтение листа); иначе
    запись с сомнением вливалась в протокол -10 (merge_into, _dedupe).

    Номера в разном написании — тот же протокол, только если одна запись —
    прочтение другой (_raw_twin: повторный приём файла после снятия
    сомнения FineReader'ом)."""
    if na.lower() != nb.lower():
        return _raw_twin(a, b, na, nb)
    ka, kb = _act_key(a.get("sample_act")), _act_key(b.get("sample_act"))
    if ka[1] and kb[1]:
        return ka == kb
    if ocr_series_digits(na)[0]:
        return True              # «55501.26-Ю-Отх» — так пишутся только чтения с двойником
    return bool(_rec_pages(a) & _rec_pages(b))


def _raw_twin(a: dict, b: dict, na: str, nb: str) -> bool:
    """Ревью ЗП-5 (CR-1 при повторном приёме): записи одного файла (src_file
    проверен в same_protocol) с номерами в разном написании — одно и то же
    чтение листа, если ВСЁ сразу: прочитанный номер одной (protocol_no_raw)
    без учёта регистра равен номеру другой либо прочитанные номера обеих
    равны; у записей общий лист (_rec_pages); акты приёмки проб не
    противоречат (оба названы — равны). Так прежняя запись «55501.26-Ю-Отх» с
    сомнением (приём без FineReader'а) и запись № -11, у которой сомнение
    снято повторным OCR (protocol_no_raw «55501.26-Ю-Отх», тот же лист 30, акт
    -11), — один протокол: повторный приём заменяет прежнюю запись (merge_into),
    в базе одна запись листа; иначе у листа оставались обе, и «Ю» с неполным
    составом шла в документы. Без общего листа (лист 29 «-10» с прочитанным
    «Ю» и лист 30 «Ю») или с актами разных проб — разные протоколы."""
    ra = norm_protocol_no(a.get("protocol_no_raw")).lower()
    rb = norm_protocol_no(b.get("protocol_no_raw")).lower()
    if not ((ra and ra == nb.lower()) or (rb and rb == na.lower()) or (ra and ra == rb)):
        return False
    if not _rec_pages(a) & _rec_pages(b):
        return False
    ka, kb = _act_key(a.get("sample_act")), _act_key(b.get("sample_act"))
    return not (ka[1] and kb[1] and ka != kb)


def _same_sheet_reading(a: dict, b: dict) -> bool:
    """Записи — чтения одного листа: общий лист (_rec_pages) либо один и тот
    же акт приёмки проб, названный у обеих (_act_key). Для удаления прежних
    чтений в merge_into (М6-9): чтение другого листа с тем же написанием
    номера — не двойник."""
    if _rec_pages(a) & _rec_pages(b):
        return True
    ka, kb = _act_key(a.get("sample_act")), _act_key(b.get("sample_act"))
    return bool(ka[1] and kb[1] and ka == kb)


def _same_sheet_neighbours(a: dict, b: dict) -> bool:
    """Записи с соседних листов одного файла (|page − page| ≤ 2) либо с общим
    шифром пробы / актом приёмки проб — листы одного протокола."""
    pa, pb = a.get("page"), b.get("page")
    if isinstance(pa, int) and isinstance(pb, int) and abs(pa - pb) <= 2:
        return True
    for k in ("sample_id", "sample_act"):
        va, vb = str(a.get(k) or "").strip(), str(b.get(k) or "").strip()
        if va and vb and va == vb:
            return True
    return False


UNNUMBERED_NOTE = "лист без номера протокола — проверьте, чей это протокол"


def src_file(label) -> str:
    return str(label or "").split(" (лист")[0].strip()


def is_composition_kind(kind) -> bool:
    k = str(kind or "").lower()
    return any(x in k for x in ("кха", "хим", "морф", "состав", "компонент"))


def is_biotest_kind(kind) -> bool:
    k = str(kind or "").lower()
    return "биотест" in k or "токсик" in k


def _same_kind(a: dict, b: dict) -> bool:
    """Записи одного рода: обе — состав либо обе — биотест."""
    ba, bb = is_biotest_kind(a.get("kind")), is_biotest_kind(b.get("kind"))
    return ba == bb


def find_for_waste(labs: list, fkko, name: str = "") -> dict | None:
    """Лучшая табличная запись состава для отхода: полная > неполная,
    больше компонентов > меньше."""
    cands = [l for l in labs or [] if isinstance(l, dict) and l.get("method") == METHOD
             and l.get("substances") and match_waste(l, fkko, name)]
    if not cands:
        return None
    return sorted(cands, key=lambda l: (bool(l.get("incomplete")),
                                        -len(l.get("substances") or [])))[0]


# ──────────────────────────── слияние в контекст ────────────────────────────

# Q-4 (решение пользователя, умолчание (б)): повторный приём листа, давший
# запись с сомнением в номере (ocr_no_unsure), не вытесняет из базы запись того
# же листа без сомнения, не худшую по составу (_better) — новая уходит в отказ с
# причиной. False — прежнее правило «последний приём главнее»
REINTAKE_KEEPS_SURE_READING = True


def _better_reading_kept(labs: list, rec: dict, bio: bool) -> dict | None:
    """Запись базы того же протокола (same_protocol), которая остаётся вместо
    rec (REINTAKE_KEEPS_SURE_READING): у rec сомнение в номере, у неё — нет, и
    • номер у неё в другом написании (сомнение снято повторным OCR: «-11» при
      прочитанном «Ю»), и она не хуже по _better (полный состав, сумма, строки);
    • либо номер в том же написании, и она СТРОГО лучше по _better (полнее
      состав: 100 % против 60 %) — умолчание В-075 «оставлять прежнюю лучшую
      запись». При равенстве тот же номер с новым сомнением — новое сведение о
      номере, такая запись заменяет прежнюю, как раньше.
    Иначе None."""
    if not REINTAKE_KEEPS_SURE_READING or not rec.get("ocr_no_unsure"):
        return None
    rno = norm_protocol_no(rec.get("protocol_no")).lower()
    for old in labs:
        if not isinstance(old, dict) or old.get("ocr_no_unsure"):
            continue
        kind_ok = is_biotest_kind(old.get("kind")) if bio else is_composition_kind(old.get("kind"))
        if not (kind_ok and same_protocol(old, rec)):
            continue
        if norm_protocol_no(old.get("protocol_no")).lower() == rno:
            if _better(old) > _better(rec):
                return old
            continue
        if _better(old) >= _better(rec):
            return old
    return None


def _kept_reason(rec: dict, kept: dict) -> str:
    """Причина отказа записи с сомнением в номере, когда в базе остаётся
    прежнее чтение того же листа (_better_reading_kept)."""
    page = rec.get("page") if isinstance(rec.get("page"), int) else 0
    where = f"номер пробы на листе{f' {page}' if page else ''} прочитан нечётко"
    kno = str(kept.get("protocol_no") or "")
    if norm_protocol_no(kno).lower() == norm_protocol_no(rec.get("protocol_no")).lower():
        pct = _pct_text(kept.get("total_pct"))
        return (f"{where} — в базе остаётся прежнее чтение того же листа № {kno}: прежнее чтение "
                f"полнее ({pct + ' %, ' if pct else ''}без сомнения в номере)")
    return (f"{where} — в базе остаётся запись того же листа № {kno} без сомнения в номере"
            + ("" if kept.get("incomplete") else " и с полным составом"))


def _pct_text(v) -> str:
    """Сумма состава для текста причины: 100.0 → «100», 60.5 → «60,5»; пусто —
    не число."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ""
    return _fmt_num(round(f, 2))


def merge_into(ctx, records: list[dict]) -> dict:
    """Записать табличные записи в extra.lab_results. Табличный результат
    главнее ИИ-строк того же документа: ИИ-записи состава с тем же номером
    протокола / отходом удаляются (их дата, лаборатория, аттестат
    дописываются в табличную запись, если у неё этого нет); повторный разбор
    того же листа заменяет прежнюю табличную запись.

    Пачка 6-H: (1) записи с rejected (мусор, см. junk_reason) в базу не идут —
    считаются в result["rejected"]; (2) тот же протокол лаборатории (номер по
    маске лаборатории) из ДРУГОГО файла (пакет .pdf и его .docx, отдельный
    «Морф …» того же протокола) — одна запись: остаётся более полная
    (_better), вторая не добавляется / убирается с пометкой в note и
    result["dupes"]. Ключи rejected/dupes появляются в ответе, только когда они
    непустые (прежний ответ {"added", "replaced"} сохраняется).

    Волна ЗП-6: (3) запись с сомнением в номере, у которой в базе есть то же
    чтение листа без сомнения и не хуже по составу (сомнение было снято
    повторным OCR), прежнюю не вытесняет — отказ с причиной
    (_better_reading_kept, выключатель REINTAKE_KEEPS_SURE_READING); (4) после
    слияния — сверка серии номера с серией акта приёмки проб по всей базе
    (mark_series_act_clash)."""
    if not records:
        return {"added": 0, "replaced": 0}
    if not isinstance(ctx.extra, dict):
        ctx.extra = {}
    labs = ctx.extra.setdefault("lab_results", [])
    _store_headers(ctx, records)                    # Х-301: шапки без строк — служебно
    added = replaced = rejected = 0
    dupes: list[tuple[str, str]] = []
    for rec in records:
        if rec.get("rejected"):
            rejected += 1
            continue
        # запись ранга 1 (customer_rank): заказчик на листе не прочитан, без
        # ИНН лишь похож, либо его ИНН прочитан, а в карточке организации ИНН
        # нет, — чей это протокол, неизвестно: canonize_customer кладёт в
        # customer_doubt текст waste_refdata.customer_doubt (ЗА-20, К1), здесь
        # он дописывается в note (строка «▸» отчёта приёма читает оба); ранг
        # 0/2 и пустая карточка организации (сравнивать не с чем) — сомнения нет
        canonize_customer(rec, ctx)
        if rec.get("customer_doubt"):
            # в note (уходит в docx) — без сырого номера и служебной пометки
            # о нечётком номере (customer_doubt marked=False, волна ЗП-10,
            # М9-26); customer_doubt записи (строка «▸» отчёта приёма,
            # пробелы справки состава) — как прочитан, с пометкой
            from ecodoc.core.waste_refdata import customer_doubt
            note_doubt = (customer_doubt(rec, getattr(ctx, "organization", None), marked=False)
                          or rec["customer_doubt"])
            if note_doubt not in str(rec.get("note") or ""):
                rec["note"] = "; ".join(x for x in (str(rec.get("note") or ""), note_doubt) if x)
        keep: list = []
        bio = is_biotest_kind(rec.get("kind"))
        twin = _cross_file_twin(labs, rec)
        if twin is not None:
            if _better(twin) >= _better(rec):
                # уже есть запись не хуже — новая не добавляется (в отчёте приёма
                # строка «▸ …» с пометкой; в базе одна запись на протокол)
                rec["rejected"] = (f"дубль протокола № {twin.get('protocol_no')} из файла "
                                   f"«{src_file(twin.get('_src'))}» — в базе остаётся более полная запись")
                rec["incomplete"] = True
                rec["note"] = f"не принято: {rec['rejected']}"
                for k in ("fkko", "object", "date", "lab", "lab_attestation", "method_doc"):
                    if not twin.get(k) and rec.get(k):
                        twin[k] = rec[k]
                dupes.append((str(rec.get("_src") or ""), str(twin.get("_src") or "")))
                continue
            # новая полнее — прежняя из другого файла уходит
            for k in ("fkko", "object", "date", "lab", "lab_attestation", "method_doc"):
                if not rec.get(k) and twin.get(k):
                    rec[k] = twin[k]
            why = ("состав из таблицы протокола главнее состава, дописанного из ИИ-разбора"
                   if twin.get("substances_from") and not rec.get("substances_from")
                   else "более полная запись")
            rec["note"] = "; ".join(x for x in (
                str(rec.get("note") or ""),
                f"тот же протокол в файле «{src_file(twin.get('_src'))}» — взята эта, {why}") if x)
            dupes.append((str(twin.get("_src") or ""), str(rec.get("_src") or "")))
            labs[:] = [x for x in labs if x is not twin]
            replaced += 1
        better_old = _better_reading_kept(labs, rec, bio)
        if better_old is not None:
            # Q-4 / В-075: повторный приём листа без FineReader'а дал запись с
            # сомнением в номере, а в базе то же чтение листа без сомнения и не
            # хуже по составу (тот же номер в том же написании — строго полнее)
            # — в базе остаётся прежняя, новая — в отказ с причиной
            rec["rejected"] = _kept_reason(rec, better_old)
            rec["incomplete"] = True
            rec["note"] = f"не принято: {rec['rejected']}"
            rejected += 1
            # М6-9: прежние худшие чтения того же листа (старый двойник «Ю» с
            # сомнением из приёма до снятия сомнения) уходят из базы — в ней
            # одна запись листа, оставленная. «Того же листа» проверяется
            # явно (правило _raw_twin): общий лист с новым чтением либо один и
            # тот же акт приёмки проб, названный у обеих записей; запись
            # ДРУГОГО листа с тем же написанием номера («Ю» без акта на соседнем
            # листе) — другой протокол и остаётся в базе
            twins = [old for old in labs if isinstance(old, dict) and old is not better_old
                     and (is_biotest_kind(old.get("kind")) if bio else is_composition_kind(old.get("kind")))
                     and same_protocol(old, rec) and _better(old) < _better(better_old)
                     and _same_sheet_reading(old, rec)]
            if twins:
                labs[:] = [x for x in labs if not any(x is t for t in twins)]
                replaced += len(twins)
            continue
        for old in labs:
            old_kind_ok = (is_biotest_kind(old.get("kind")) if bio
                          else is_composition_kind(old.get("kind")))
            if not (isinstance(old, dict) and old_kind_ok and same_protocol(old, rec)):
                keep.append(old)
                continue
            replaced += 1
            for k in ("date", "lab", "lab_attestation", "object", "fkko"):
                if not rec.get(k) and old.get(k):
                    if k == "date":
                        d = ai_date_for_record(rec, old.get("date"))
                        if d:
                            rec["date"] = d
                        continue
                    rec[k] = old[k]
            # имя лаборатории из OCR с латиницей («ALFH») — взять из ИИ-записи
            if old.get("lab") and re.search(r"[A-Za-z]", str(rec.get("lab") or "")):
                rec["lab"] = old["lab"]
            if old.get("method") != METHOD and not rec.get("method_doc") and old.get("method"):
                rec["method_doc"] = str(old["method"])
        labs[:] = keep
        if rec.get("incomplete") and not rec.get("note"):
            rec["note"] = incomplete_note(rec)
        labs.append(rec)
        added += 1
    # серия номера ≠ серия акта приёмки проб (F:prot-5): протоколы серии акта
    # бывают в другом файле (пакет протоколов и отдельный «Биотест …pdf») —
    # сверка по всей базе, при любом порядке приёма файлов
    mark_series_act_clash(labs)
    canonize_customers_majority(labs)
    # OCR-варианты имени одной лаборатории (один полный аттестат) — в самом
    # частом написании документов: справочника лабораторий в программе нет
    canonize_labs_majority(labs)
    out = {"added": added, "replaced": replaced}
    if rejected:
        out["rejected"] = rejected
    if dupes:
        out["dupes"] = dupes
    return out


LAB_HEADERS_KEY = "lab_headers"


def _store_headers(ctx, records: list[dict]) -> None:
    """Х-301: шапки протоколов, отклонённые за отсутствие строк состава
    (header_only: номер, дата, код ФККО прочитаны, таблица — нет), — в
    СЛУЖЕБНЫЙ ключ ctx.extra['lab_headers'] = [{protocol_no, date, fkko, page,
    src}] (объект Б-9: лист 57 лаборатории-посредника П — № K-19-Отх от 03.08.2026,
    40518301605; без этого шапка терялась, и ИИ-запись того же протокола
    принималась с датой окончания исследований 20.07.2026). Читает только
    analyzer._lab_item_verdict (header_for); генераторы перебирают lab_results
    и этот ключ не видят. Повторный приём файла перезаписывает шапки этого
    файла (по src), шапки других файлов не трогаются.

    Шапка без даты и без 11-значного кода ФККО не сохраняется: взять из неё
    нечего (дату и код ИИ-записи она не даёт). Шапка листа, который относится
    к протоколу биотестирования того же файла (лист входит в листы записи
    биотеста этой пачки или базы), — тоже: это лист биотеста, прочитанный как
    шапка состава с номером без «Т» суффикса («55501.26-3-Отх» на листе
    протокола биотестирования 55501.26-3-ТОтх)."""
    files = {src_file(r.get("_src")) for r in records or [] if isinstance(r, dict)} - {""}
    if not files:
        return
    old = ctx.extra.get(LAB_HEADERS_KEY)
    heads = [h for h in (old if isinstance(old, list) else []) if isinstance(h, dict) and h.get("src") not in files]
    bio_pages: dict[str, set[int]] = {}
    for r in list(records or []) + list(ctx.extra.get("lab_results") or []):
        if isinstance(r, dict) and is_biotest_kind(r.get("kind")) and src_file(r.get("_src")) in files:
            bio_pages.setdefault(src_file(r.get("_src")), set()).update(_rec_pages(r))
    for r in records or []:
        if not (isinstance(r, dict) and r.get("header_only") and r.get("rejected")):
            continue
        no = norm_protocol_no(r.get("protocol_no"))
        if not no:
            continue                    # шапка без номера ни к чему не привяжется
        date, fkko = str(r.get("date") or "").strip(), norm_fkko(r.get("fkko") or "")
        if not date and len(fkko) != 11:
            continue                    # ни даты, ни кода — взять из шапки нечего
        if r.get("page") in bio_pages.get(src_file(r.get("_src")), set()):
            continue                    # лист протокола биотестирования
        h = {"protocol_no": no, "date": date, "fkko": fkko,
             "page": r.get("page"), "src": src_file(r.get("_src"))}
        if r.get("ocr_no_unsure"):
            h["ocr_no_unsure"] = True
        if h not in heads:
            heads.append(h)
    if heads or isinstance(old, list):
        ctx.extra[LAB_HEADERS_KEY] = heads


def header_for(ctx, src: str, protocol_no) -> dict | None:
    """Шапка протокола (ctx.extra['lab_headers'], _store_headers) того же
    файла src с тем же номером (rec_has_no: «55503-19» ≡ «55503.26-19-Отх»):
    {protocol_no, date, fkko, page, src} (копия) или None. Х-301: для
    analyzer._lab_item_verdict — дата и код ИИ-записи по шапке."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    file, pno = src_file(src), norm_protocol_no(protocol_no)
    if not pno:
        return None
    for h in extra.get(LAB_HEADERS_KEY) or []:
        if isinstance(h, dict) and h.get("src") == file and rec_has_no(h, pno):
            return dict(h)
    return None


def canonize_substances(subs: list) -> list:
    """Имена компонентов ИИ-записи — по словарю (clean_component_name), сырое
    имя в raw_name; изменяет на месте и возвращает список."""
    from ecodoc.core.waste_refdata import alias_component, clean_component_name
    for s in subs or []:
        if not isinstance(s, dict):
            continue
        raw = str(s.get("name") or "").strip()
        if not raw:
            continue
        fixed = alias_component(raw) or clean_component_name(raw) or raw
        if fixed != raw:
            s["raw_name"] = raw
            s["name"] = fixed
    return subs


def _has_bio_result(item: dict) -> bool:
    """У ИИ-записи есть результат биотестирования: вывод «(не) оказывает …
    токсическое действие», кратность разбавления либо среда «водная вытяжка»."""
    res = str(item.get("result") or "")
    if re.search(r"оказыва|токсич|безопасн\w*\s+кратност", res, re.I):
        return True
    if item.get("safe_dilution") not in (None, "", 0):
        return True
    return bool(re.search(r"вытяжк", str(item.get("medium") or ""), re.I))


def _composition_unit(s: dict) -> bool:
    """Единица состава у ИИ-строки: «%», «мг/кг», «г/кг» (или нет единицы,
    но есть поле percent)."""
    u = _norm_unit(str(s.get("unit") or ""))
    if u in ("%", "мг/кг", "г/кг"):
        return True
    return not u and "percent" in s


AI_MEDIUM_REASON = "протокол измерений среды, не отхода"
# признак (не отказ) протокола КХА сточной воды: ai_lab_junk_reason /
# ai_lab_other_kind_reason / junk_reason возвращают ровно эту строку, приём
# (analyzer) по ней кладёт запись в кандидаты результатов декларации о
# составе сточных вод, а не в отказ «протокол измерений среды». Состав
# отходов из такой записи не берётся. Текст читаемый: где признак не
# распознан, он остаётся понятной причиной в отчёте приёма
WASTEWATER_KIND = ("протокол КХА сточной воды — не состав отхода: результаты для "
                   "декларации о составе сточных вод")
# поля, где объект исследований называет сточную воду (в том числе
# производственную, ливневую, поверхностную сточную) или выпуск: «сточная
# вода, выпуск № 1», «Ливневые воды», «выпуск № 2» (_ww_field_sign)
_WASTEWATER_FIELDS = ("object", "medium", "title", "kind")
# место отбора называет сточную воду только словами «сточная вода» («выпуск № 1»
# в месте отбора бывает и у протокола отхода очистных сооружений)
_WASTEWATER_PLACE_RX = re.compile(r"(?i)сточн\w*\s+вод")
# слова о сточной воде (без «выпуска») и «выпуск № N» по отдельности
_WW_WATER_RX = re.compile(r"(?i)сточн\w*\s+вод|(?:ливнев|дождев)\w*\s+(?:сточн\w*\s+)?вод")
_WW_OUTLET_RX = re.compile(r"(?i)(?<![а-яё])выпуск\w*\s*(?:№|n|n\.|no)?\s*\d")
# природная вода — признак сильный (где угодно в поле): природная,
# поверхностная, подземная вода, створ, фоновая точка, «выше/ниже выпуска»
_NATURAL_WATER_STRONG_RX = re.compile(
    r"(?i)(?:природн|поверхностн|подземн|грунтов|питьев|морск|речн)\w*\s+вод|"
    r"(?<![а-яё])створ\w*|(?<![а-яё])фонов\w*|(?:выше|ниже)\s+(?:[^\s,;]+\s+){0,3}?выпуск")
# водный объект — признак слабый: только если назван раньше слов о сточной
# воде («Вода р. Река, ниже …»), а не после них («сточная вода, выпуск № 1 в
# р. Река» — сточная вода)
_NATURAL_WATER_WEAK_RX = re.compile(
    r"(?-i:(?<![А-ЯЁа-яё])р\.\s*[А-ЯЁ])|(?i:(?<![а-яё])(?:река|реки|реке|реку|рекой|ручей|ручья|"
    r"озеро|озера|озере|водохранилищ[а-яё]*)(?![а-яё]))")
# наименование отхода очистки сточных вод перед словами о воде: «Обезвоженный
# осадок очистки ливневых сточных вод», «Песок из песколовок …», «Всплывающие
# нефтепродукты … (сточных вод)» — отход, а не вода, даже без признака
# _object_signs в начале имени. Слово «отход(ы)» перед словами о воде — тоже
# отход («Жидкие отходы очистки сточных вод», волна ЗП-10, PROT9-7); после них
# («Сточные воды участка мойки отходов») — сточная вода. «Отходящие (сточные
# воды, газы)» — причастие, не слово «отход» (и в _WASTE_WORDS)
_WW_WASTE_NOUN_RX = re.compile(
    r"(?i)(?<![а-яё])(?:осад(?:ок|ки|ка|ков|ком)|ил(?:ы|а|ов)?|илов\w*|шлам\w*|пес(?:ок|ка|ком)|"
    r"отброс\w*|всплывающ\w*|уловленн\w*|кек\w*|нефтешлам\w*|отход(?!ящ)\w*)(?![а-яё])")


def _ww_field_sign(v: str) -> bool:
    """Поле записи называет сточную воду: «сточная вода», «ливневые воды»,
    «выпуск № 1». Не признак: природная вода (сильные слова где угодно, если
    не названа сначала сточная вода; водный объект — если назван раньше),
    наименование отхода очистки сточных вод перед словами о воде."""
    v = _no_yo(v).strip()
    water, outlet = _WW_WATER_RX.search(v), _WW_OUTLET_RX.search(v)
    if not (water or outlet):
        return False
    first = min(m.start() for m in (water, outlet) if m)
    strong = _NATURAL_WATER_STRONG_RX.search(v)
    if strong and (not water or strong.start() < water.start()):
        return False
    weak = _NATURAL_WATER_WEAK_RX.search(v)
    if weak and weak.start() < first:
        return False
    noun = _WW_WASTE_NOUN_RX.search(v)
    return not (noun and noun.start() < first)


def _ww_rows(rec: dict) -> tuple[list, list]:
    """(строки массовой доли, строки в единицах среды) записи: состав и
    отложенные строки (rows_other табличной записи)."""
    rows = [s for s in list(rec.get("substances") or []) + list(rec.get("rows_other") or [])
            if isinstance(s, dict)]
    return [s for s in rows if _explicit_mass_row(s)], [s for s in rows if _medium_row(s)]


def wastewater_medium(rec) -> bool:
    """Запись (ИИ или табличная) — протокол КХА сточной воды: объект
    исследований (или вид среды, заголовок, вид протокола) называет сточную
    воду — сточную, производственную, ливневую сточную — или выпуск
    («Объект: сточная вода, выпуск № 1»); место отбора («очистные сооружения
    сточных вод») — признак только вместе со строками в единицах среды
    (мг/дм³, мг/л, pH) и без строк массовой доли.

    Не сточная вода:
      * биотест; запись с 11-значным кодом ФККО;
      * морфологический (компонентный) состав по виду записи; строки
        массовой доли (%, мг/кг, г/кг, доли) — не меньше строк среды, либо
        их сумма 99–101 % (протокол состава отхода, у которого место
        образования — очистные сооружения сточных вод);
      * объект назван как отход («Осадок очистных сооружений … сточных вод»,
        «Обезвоженный осадок очистки ливневых сточных вод» — отход, а не вода);
      * природная вода («Природная вода, р. Река, 500 м ниже выпуска № 1»,
        «фоновый створ выше выпуска № 2») и водная вытяжка из отхода."""
    if not isinstance(rec, dict) or is_biotest_kind(rec.get("kind")):
        return False
    if len(norm_fkko(rec.get("fkko") or "")) == 11:
        return False
    if re.search(r"(?i)морф|компонент", str(rec.get("kind") or "")):
        return False
    mass, medium = _ww_rows(rec)
    if mass and (len(mass) >= len(medium) or is_complete(round(total_percent(mass), 2))):
        return False
    obj = _no_yo(rec.get("object")).strip()
    if obj and _object_signs(obj)[0]:
        return False
    for k in _WASTEWATER_FIELDS:
        v = _no_yo(rec.get(k)).strip()
        if v and _ww_field_sign(v) and not (k != "object" and _object_signs(v)[0]):
            return True
    if not medium or mass:
        return False
    for k in ("sample_place", "place"):
        v = _no_yo(rec.get(k)).strip()
        if (v and _WASTEWATER_PLACE_RX.search(v) and _ww_field_sign(v)
                and not _object_signs(v)[0]):
            return True
    return False
# поля ИИ-записи с наименованием отхода и поля, где ИИ называет предмет
# измерений (ЗП3-4)
_AI_WASTE_NAME_KEYS = ("object", "waste_name", "waste", "name")
_AI_MEDIUM_FIELDS = ("object", "note", "title", "method", "place", "sample_place", "medium")
_AI_MEDIUM_RX = re.compile(
    r"(?i)атмосферн\w*\s+воздух\w*|(?<![а-яё])шум(?:а|ов|ы|ом)?(?![а-яё])|вибрац\w*|"
    r"(?-i:(?<![А-ЯЁA-Zа-яёa-z])ЭМИ(?![А-ЯЁA-Zа-яёa-z]))|измерени\w*\s+концентраци\w*")


# номер серии лаборатории по маске в любом написании ИИ/OCR: «55501.26-10-Отх»,
# «55501-10», «55501.26-10», «55501.26-Ю-Отх», «55501-Ю», «5550.26-10-Отх»
_SERIES_ANY_RX = re.compile(r"^(?:\d{5}|\d{4,5}\.\d{2})-[0-9ЮОоOoЗбIl|ВS]{1,2}(?:-\d{1,2})?"
                            r"(?:-Т?Отх)?$", re.I)


def series_like_no(no) -> bool:
    """Номер — номер серии лаборатории в полном или коротком написании
    (маска «NNNNN.NN-N-Отх», ключ «заявка-проба» «55501-10», OCR-двойник
    номера пробы «55501.26-Ю-Отх»)."""
    n = norm_protocol_no(no)
    return bool(n) and (is_lab_mask_no(n) or bool(protocol_key(n)[1])
                        or bool(ocr_series_digits(n)[0]) or bool(_SERIES_ANY_RX.match(n)))


def ai_lab_empty_reason(item: dict) -> str:
    """Причина отказа ИИ-записи состава (состав/КХА/хим), в которой нет ни
    состава, ни кода ФККО, ни наименования отхода, а номер — не номер серии
    лаборатории (ЗП3-4: «012-3/45,22» — номер протокола измерений воздуха,
    упомянутый в санэпидзаключении ООС объекта В). Номер серии лаборатории в
    любом написании («55501.26-10-Отх», «55501-10», «55501.26-Ю-Отх» —
    шапка протокола без прочитанной таблицы) не режется: он сливается с
    табличной записью того же файла. Пусто — запись не пустая.

    analyzer вызывает проверку ПОСЛЕ номера в написании лаборатории и
    реквизитов с листов чанка (_lab_item_from_pages): шапка протокола другой
    лаборатории («125/Б-24») к этому времени получает код ФККО и отход с
    листа (ревью ЗП-3, B12); ai_lab_junk_reason(item) без empty_check=False
    проверяет то же сразу — для вызовов без листов.

    Объект-среда («территория», «земельный участок», «почва», «атмосферный
    воздух» — _MEDIUM_OBJECT_RX, не начинается как отход) наименованием
    отхода не считается (Х-283: протоколы почвы № P-1, № P-3 ИИ
    записывал как «хим» с объектом «территория»). Объект — только адрес
    (_address_only: «Санкт-Петербург, муниципальный округ …, улица …,
    участок 7» без слова-признака отхода) — тоже не наименование отхода:
    протокол шума/воздуха из приложений тома ООС, где ИИ положил в object
    адрес площадки (Х-311). По списку слов-признаков отхода здесь НЕ
    отбраковывается: «Макулатура», «Навоз», «Проба № 1» законны."""
    if not isinstance(item, dict) or not is_composition_kind(item.get("kind")):
        return ""
    if _real_subs(item):
        return ""
    if len(norm_fkko(item.get("fkko") or "")) == 11:
        return ""
    names = [str(item.get(k) or "").strip() for k in _AI_WASTE_NAME_KEYS]
    if [n for n in names if n and not _object_signs(n)[1] and not _address_only(n)]:
        return ""
    no = norm_protocol_no(item.get("protocol_no"))
    if series_like_no(no):
        return ""
    return _no_waste_reason(no, names)


def _address_only(name) -> bool:
    """Наименование — только адрес (место площадки/отбора), а не отход:
    ПЕРВАЯ часть (до первой запятой, точки с запятой или скобки) сама —
    место или адрес («Санкт-Петербург, муниципальный округ …», «г. Тверь, …»,
    «Московская область, …», «ул. Ленина, д. 5»); во всём наименовании —
    место и адресная часть (_address_name) либо улица и дом без города
    (_street_house); имя не начинается как отход (_object_signs head) и
    слова-признака отхода в нём нет (_WASTE_ANY_RX). Первая часть без слов
    места и адреса — имя отхода или пробы («Макулатура, г. Пермь, ул. Мира,
    д. 1», «Проба № 1, г. Уфа, …», «Ветошь, …»): не адрес, запись не
    отклоняется. «Отходы от уборки территории, г. …, ул. …, д. 7» — отход с
    адресом, не адрес. Почтовый индекс и страна в начале («190000, г. …»,
    «Россия, г. …», «РФ, Московская обл., …») — не первая часть: первая —
    следующая за ними (_drop_addr_lead); субъект РФ («Республика …»,
    «Краснодарский край», «… автономный округ») — слово места (ревью ЗП-7)."""
    n = str(name or "").strip()
    if not n:
        return False
    parts = _drop_addr_lead(re.split(r"[,;(]", _ocr_key(n)))
    first = parts[0] if parts else ""
    if not any(_place_addr_words(first)):
        return False
    if not (_address_name(n) or _street_house(n)):
        return False
    if _object_signs(n)[0]:
        return False
    return not _WASTE_ANY_RX.search(_no_yo(n))


def _no_waste_reason(no: str, names: list) -> str:
    """Причина «в записи нет ни состава, ни отхода» с пояснением, чем назван
    объект: среда или адрес."""
    shown = [n for n in names if n]
    why = ""
    if shown:
        what = "адрес, не отход" if _address_only(shown[0]) else "среда, не отход"
        why = f"; объект «{shown[0][:60]}» — {what}"
    return (f"в записи нет ни состава, ни отхода (ФККО/наименование) — "
            f"не протокол состава отхода (№ {no or '—'}{why})")


def _sub_value(s: dict):
    """Величина строки состава ИИ-записи: поле value, а при пустом value
    (None или пустая строка) — поле percent. s.get("value", s.get("percent"))
    брал None из value, когда число лежало в percent (запись «Бетон», value
    None, percent 78.4 считалась нечисловой)."""
    v = s.get("value")
    if v is None or (isinstance(v, str) and not v.strip()):
        v = s.get("percent")
    return v


def _real_subs(item: dict) -> list[dict]:
    """Строки состава ИИ-записи, в которых что-то есть (наименование или
    величина): «[{name: '', value: '', unit: ''}]» — пустая заготовка ИИ, не
    состав (Раздел ПД №8_ООС1.pdf, листы 146–152, объект Б-8)."""
    out = []
    for s in item.get("substances") or []:
        if not isinstance(s, dict):
            continue
        v = _sub_value(s)
        if str(s.get("name") or "").strip() or str("" if v is None else v).strip():
            out.append(s)
    return out


SUMMARY_REASON = ("не протокол состава отхода: нет номера, лаборатории, даты и ни одного "
                  "числового показателя — сводка изысканий/обследования")


def ai_lab_summary_reason(item: dict) -> str:
    """Х-300 (в): ИИ-запись состава (состав/КХА/хим), у которой одновременно
    нет номера протокола, лаборатории и даты, нет кода ФККО (11 знаков) и
    наименования отхода (объект пуст или среда — «участок изысканий»), а ни
    одна строка состава не разбирается числом («не выявлены», «не
    обнаружены»), — не протокол: сводка изысканий/обследования из раздела ООС
    (объект В-10: «хим» без номера, ПХБ/пестициды/бактерии «не выявлены»,
    листы ООС 23–27). Пустая запись (строк нет) — дело ai_lab_empty_reason.
    Запись с номером, лабораторией или датой, с кодом, с объектом-не-средой
    («Навоз», «Макулатура», «Проба № 1») или хотя бы с одним числом («Бетон
    78,4 %») — не трогается. Пусто — не сводка."""
    if not isinstance(item, dict) or not is_composition_kind(item.get("kind")):
        return ""
    if norm_protocol_no(item.get("protocol_no")):
        return ""
    if str(item.get("lab") or "").strip() or str(item.get("date") or "").strip():
        return ""
    if len(norm_fkko(item.get("fkko") or "")) == 11:
        return ""
    for k in _AI_WASTE_NAME_KEYS:
        n = str(item.get(k) or "").strip()
        if n:
            head, medium, _like = _object_signs(n)
            if head or not medium:
                return ""
    subs = _real_subs(item)
    if not subs:
        return ""
    if any(_parse_num(_sub_value(s)) is not None for s in subs):
        return ""
    return SUMMARY_REASON


_BARE_SERIES_RX = re.compile(r"^(?P<series>\d{4,5}\.\d{2})(?:-Т?Отх)?$")
_ACT_LIKE_NO_RX = re.compile(r"^(?P<series>\d{4,5}\.\d{2})-\d{1,2}-\d{1,2}$")
# название документа «Акт приёмки проб» / «АКТ ОТБОРА ПРОБ № …» / «Акт отбора и
# приёмки проб» — в НАЧАЛЕ поля; ссылка «(проба отобрана) по акту отбора проб
# № 15» в середине — не название (ревью ЗП-5)
_ACT_DOC_RX = re.compile(r"(?i)^\W*акт\w*\s+(?:при[её]м\w*|отбор\w*)(?:\s+и\s+(?:при[её]м\w*|отбор\w*))?"
                         r"(?:\s*-\s*передач\w*)?\s+проб\w*")
_ACT_DOC_FIELDS = ("object", "title")


def _bio_evidence(item: dict) -> bool:
    """У ИИ-записи биотеста есть данные протокола: результат («(не)
    оказывает …», кратность, водная вытяжка — _has_bio_result, либо любой
    текст в result), класс опасности или тест-организмы. У акта приёмки/отбора
    проб ничего этого нет (объект А-17, № 55502.26)."""
    if _has_bio_result(item):
        return True
    if re.search(r"[0-9A-Za-zА-Яа-яЁё]", str(item.get("result") or "")):
        return True
    if re.search(r"[0-9IVXivxА-Яа-яЁё]", str(item.get("hazard_class") or "")):
        return True
    orgs = item.get("test_organisms")
    if isinstance(orgs, (list, tuple, set)):
        return any(str(o or "").strip() for o in orgs)
    return bool(str(orgs or "").strip())


def ai_biotest_act_reason(ctx, item: dict, src: str = "") -> str:
    """Х-300 (а): ИИ-«биотест», который на деле — акт приёмки/отбора проб
    (объект А-17: № 55502.26 из скана «Акт отб_биотест_пол, карт метал.pdf»
    — это АКТ ПРИЁМКИ ПРОБ № 55502.26-1-3). Только запись БЕЗ данных протокола
    биотестирования (_bio_evidence: нет результата, кратности, класса
    опасности, тест-организмов) — запись с результатом остаётся протоколом,
    какой бы номер и ссылку на акт она ни несла (ревью ЗП-5: биотест
    лаборатории Р «проба отобрана по акту отбора проб № 15», «55502.26-ТОтх» с
    результатом). Признаки акта:
      * номер — голая серия лаборатории без номера пробы («55502.26»,
        «55502.26-ТОтх») либо номер акта на несколько проб («55502.26-1-3»,
        без суффикса протокола), и в базе (ctx.extra.lab_results — табличные
        записи всех файлов, ИИ-записи) уже есть протоколы этой серии с
        номером пробы и суффиксом (-N-ТОтх / -N-Отх);
      * либо объект (или заголовок title) записи — название документа «Акт
        приёмки проб» / «Акт отбора проб» (в начале поля; ссылка «по акту
        отбора проб № …» — не признак).
    Номер протокола другого вида без признаков акта (лаборатория Р:
    № 123456-78/22, № 4т1234-56/23 — без -ТОтх и без результата) — не трогается. Пусто — не
    акт. src — файл ИИ-записи (для сигнатуры вызова из analyzer; серия ищется
    по всей базе: акт и протоколы часто в разных файлах)."""
    if not isinstance(item, dict) or not is_biotest_kind(item.get("kind")):
        return ""
    no = norm_protocol_no(item.get("protocol_no"))
    if is_lab_mask_no(no) or _bio_evidence(item):
        return ""
    for k in _ACT_DOC_FIELDS:
        mm = _ACT_DOC_RX.search(_no_yo(item.get(k)))
        if mm:
            title = re.sub(r"^\W+", "", str(item.get(k) or "")[mm.start():mm.end()])   # «ё» как в записи
            return (f"не протокол биотестирования: в записи «{title}» (№ {no or '—'}) — это акт "
                    f"приёмки/отбора проб, не протокол")
    m = _BARE_SERIES_RX.match(no) or _ACT_LIKE_NO_RX.match(no)
    if not m:
        return ""
    series = m.group("series")
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    peers = sorted({norm_protocol_no(l.get("protocol_no")) for l in extra.get("lab_results") or []
                    if isinstance(l, dict) and l is not item and is_lab_mask_no(l.get("protocol_no"))
                    and protocol_series(l.get("protocol_no")) == series},
                   key=lambda x: (protocol_key(x)[1].zfill(5), x))
    if not peers:
        return ""
    if _ACT_LIKE_NO_RX.match(no) and not any(
            _act_no_text(l.get("sample_act")) == no for l in extra.get("lab_results") or []
            if isinstance(l, dict) and protocol_series(l.get("protocol_no")) == series):
        return ""                   # «NNNNN.NN-1-3» без акта с таким номером — не решаем
    shown = ", ".join(peers[:4]) + (f" и ещё {len(peers) - 4}" if len(peers) > 4 else "")
    return (f"не протокол биотестирования: № {no} — серия лаборатории без номера пробы -N-ТОтх, "
            f"протоколы этой серии ({shown}) уже есть — это акт приёмки/отбора проб")


_MEDIUM_KIND_RX = re.compile(r"(?i)акуст|шум|радиац|воздух|почв")


def ai_lab_other_kind_reason(item: dict) -> str:
    """Причина отказа ИИ-записи lab_results, вид которой — не состав и не
    биотест (контракт для analyzer, Х-284; состав и биотест проверяет
    ai_lab_junk_reason): пусто — решает analyzer.

      * вид пуст, нет ни строк состава, ни кода ФККО, ни номера, ни
        наименования — «пустая запись протокола … — не принята»;
      * объект (или поля _AI_MEDIUM_FIELDS) называют среду (_MEDIUM_OBJECT_RX /
        _AI_MEDIUM_RX: воздух, почва, вода, шум, территория, земельный
        участок), либо вид говорит о среде (акустика, шум, радиация, воздух,
        почва) — AI_MEDIUM_REASON. Объект, который начинается как отход
        («Смёт с территории…», «Отходы от уборки территории»), — не среда;
      * без кода ФККО и строк состава, номер — не серии лаборатории, а
        наименование — только адрес (_address_only) — «нет ни состава, ни
        отхода … — адрес, не отход» (Х-311)."""
    if not isinstance(item, dict):
        return ""
    kind = str(item.get("kind") or "").strip()
    if kind and (is_composition_kind(kind) or is_biotest_kind(kind)):
        return ""
    has_fkko = len(norm_fkko(item.get("fkko") or "")) == 11
    no = norm_protocol_no(item.get("protocol_no"))
    names = [str(item.get(k) or "").strip() for k in _AI_WASTE_NAME_KEYS]
    if not kind and not _real_subs(item) and not has_fkko and not no and not any(names):
        return "пустая запись протокола (нет вида, состава, кода ФККО, номера и объекта) — не принята"
    if has_fkko:
        return ""
    if wastewater_medium(item):
        return WASTEWATER_KIND          # КХА сточной воды — признак для приёма, не отказ
    obj = str(item.get("object") or "").strip()
    waste_head, medium, _like = _object_signs(obj)
    if medium:
        return (f"{AI_MEDIUM_REASON} — объект исследований «{obj[:60]}» "
                f"(воздух/почва/вода/физфакторы/территория)")
    if waste_head:
        return ""
    waste_name = " ".join(n for n in names if n)
    fields = _no_yo(" ".join(str(item.get(k) or "") for k in _AI_MEDIUM_FIELDS))
    mm = _AI_MEDIUM_RX.search(fields)
    if (mm and not (waste_name and _WASTE_ANY_RX.search(_no_yo(waste_name)))
            and not re.search(r"отход", fields, re.I)):
        return f"{AI_MEDIUM_REASON} — в записи «{mm.group(0)}» (воздух/шум/вибрация/ЭМИ)"
    km = _MEDIUM_KIND_RX.search(_no_yo(kind))
    if km and not (waste_name and _WASTE_ANY_RX.search(_no_yo(waste_name))):
        return f"{AI_MEDIUM_REASON} — вид протокола «{kind[:40]}»"
    # Х-311: без состава и кода, номер не серии лаборатории, а наименование —
    # только адрес площадки (протокол шума/воздуха из приложений тома ООС)
    if (not _real_subs(item) and not series_like_no(no)
            and any(names) and all(_address_only(n) for n in names if n)):
        return _no_waste_reason(no, names)
    return ""


def ai_lab_junk_reason(item: dict, empty_check: bool = True) -> tuple[str, str]:
    """(причина отказа, пометка о переквалификации) для ИИ-записи lab_results
    (этап 1, П8; СР-СОСТ D4, D15). Пусто/пусто — запись годная как есть.
    empty_check=False — без проверки пустой записи (ai_lab_empty_reason):
    analyzer делает её после реквизитов с листов чанка.

      * состав с единицами среды (мг/л, мг/дм³, мг/м³ у большинства строк) —
        КХА воды/воздуха, не морфология отхода — отказ;
      * протокол КХА сточной воды (wastewater_medium: сточная вода, выпуск)
        — не отказ, а признак WASTEWATER_KIND: приём кладёт запись в
        кандидаты декларации о составе сточных вод, состав отхода не берётся;
      * отход назван (ФККО или наименование), рядом со строками массовой доли
        — строки среды (мг/дм³ водной вытяжки, «доли ПДК»): запись годная,
        строки среды — в rows_other с пометкой в note (split_medium_rows, то
        же правило, что у табличной записи); все строки в единицах среды —
        отказ CONC_ONLY_REASON;
      * объект исследований — среда (атмосферный воздух, почва, шум,
        радиация) без признака отхода в имени — отказ (как junk_reason
        табличных записей);
      * ИИ-«биотест» с веществами: если это морфология (≥ 2 строк с
        единицами состава, нет тест-организмов и номера -ТОтх) — запись
        переквалифицируется в состав (kind «состав/КХА», пометка); иначе
        (вещества КХА вытяжки, «тяжёлые металлы», номер — шифр методики)
        — отказ;
      * биотест без номера -ТОтх и без тест-организмов — не биотест — отказ.
    Общий случай (протокол другой лаборатории с номером иного вида, но с
    тест-организмами) — не трогается."""
    from ecodoc.core.waste_refdata import canonical_component, foreign_units_reason
    kind = item.get("kind")
    subs = [s for s in (item.get("substances") or []) if isinstance(s, dict)]
    obj = str(item.get("object") or "").strip()
    no = norm_protocol_no(item.get("protocol_no"))
    organisms = item.get("test_organisms") or []
    if isinstance(organisms, str):
        organisms = [organisms] if organisms.strip() else []
    blob = " ".join(str(item.get(k) or "") for k in ("test_organisms", "medium", "method",
                                                      "result", "note", "object"))
    # ИИ часто кладёт тест-организмы в «вещества» («Daphnia magna Straus
    # (выживаемость) 100%») — это признак биотеста, а не состав
    blob += " " + " ".join(str(s.get("name") or "") for s in subs)
    has_org = bool(organisms) or bool(re.search(r"daphnia|chlorella|дафни|хлорелл|paramecium|"
                                                   r"парамец|scenedesmus|тест-организм", blob, re.I))
    bio_no = bool(no) and no.endswith("ТОтх") and is_lab_mask_no(no)
    fkko = norm_fkko(item.get("fkko") or "")
    waste_head, medium, _like = _object_signs(obj)
    if wastewater_medium(item):
        # протокол КХА сточной воды — не отказ «среда», а признак для приёма:
        # результаты декларации о составе сточных вод (состав отхода не берётся)
        return WASTEWATER_KIND, ""
    if is_composition_kind(kind):
        # «ровно половина строк в долях ПДК — не отказ» — только у записи
        # отхода: 11-значный код ФККО или наименование, начинающееся как отход
        waste_known = len(fkko) == 11 or any(
            _object_signs(str(item.get(k) or "").strip())[0] for k in _AI_WASTE_NAME_KEYS)
        if waste_known:
            # одно правило с табличной записью (_record): отход назван, строки
            # среды (мг/дм3 водной вытяжки, «доли ПДК») рядом со строками
            # массовой доли — протокол отхода; строки среды уходят из состава
            # в rows_other с пометкой в note. Все строки в единицах среды —
            # отказ CONC_ONLY_REASON, а не «протокол измерений среды»
            from ecodoc.core.waste_refdata import is_density_row
            mass, aside, rows_note = split_medium_rows(subs, True)
            if any(not is_density_row(s) for s in aside):
                if not mass:
                    return conc_only_reason(_conc_only_label(aside)), ""
                # волна ЗП-10 (М9-25): общий список строк на месте не меняется —
                # результат (substances, rows_other, note) пишется в ту запись,
                # что передана; у мелкой копии (analyzer: dict(item, kind=…))
                # исходная запись не теряет строк молча — поля переносит
                # вызывающий (принято + в стороне = пришло)
                item["substances"] = list(mass)
                item["rows_other"] = list(item.get("rows_other") or []) + [
                    {"name": s.get("name"), "value": _sub_value(s), "unit": s.get("unit") or ""}
                    for s in aside]
                item["note"] = "; ".join(x for x in (str(item.get("note") or ""), rows_note) if x)
                subs = mass
        why = foreign_units_reason(subs, waste_known=waste_known)
        if why:
            # концентрации воды/воздуха (г/м3 — П4-14), кратность ПДК почвы/воды
            # («раз», Х-300 б) — протокол среды
            return f"{AI_MEDIUM_REASON} — {why}", ""
        why = ai_lab_summary_reason(item)               # Х-300 (в)
        if why:
            return why, ""
        if medium and len(fkko) != 11:
            return (f"{AI_MEDIUM_REASON} — объект исследований «{obj[:60]}» "
                    f"(воздух/почва/вода/физфакторы)"), ""
        waste_name = " ".join(str(item.get(k) or "").strip() for k in _AI_WASTE_NAME_KEYS).strip()
        if len(fkko) != 11 and not waste_head:
            # ЗП3-4: «Протокол измерений концентраций загрязняющих веществ в
            # атмосферном воздухе № 012-б/34.22» из санэпидзаключения (ООС
            # объекта В, Приложение Г, лист 220) — в полях записи среда
            # или физфактор, а не отход
            fields = _no_yo(" ".join(str(item.get(k) or "") for k in _AI_MEDIUM_FIELDS))
            mm = _AI_MEDIUM_RX.search(fields)
            if (mm and not (waste_name and _WASTE_ANY_RX.search(_no_yo(waste_name)))
                    and not re.search(r"отход", fields, re.I)):
                return (f"{AI_MEDIUM_REASON} — в записи «{mm.group(0)}» "
                        f"(воздух/шум/вибрация/ЭМИ)"), ""
        if empty_check:
            why = ai_lab_empty_reason(item)
            if why:
                return why, ""
        return "", ""
    if not is_biotest_kind(kind):
        return "", ""
    if subs:
        comp_like = [s for s in subs if not foreign_units_reason([s])
                     and _parse_num(_sub_value(s)) is not None]
        # переквалификация в состав — только когда это и правда морфология:
        # нет результата биотеста (вывод/кратность/водная вытяжка), ≥ 2
        # строк с единицами состава (% / мг/кг) и словарными именами
        # компонентов; «Температура 20 °C / Выживаемость 100 % / pH 7,5»
        # протокола другой лаборатории — не состав (ревью C1 № 3)
        bio_result = _has_bio_result(item)
        known = [s for s in comp_like if _composition_unit(s)
                 and canonical_component(str(s.get("name") or ""))]
        if (len(comp_like) >= 2 and not has_org and not bio_no and not medium
                and not bio_result and len(known) >= 2 and 2 * len(known) >= len(comp_like)):
            item["kind"] = KIND
            item["note"] = "; ".join(x for x in (
                str(item.get("note") or ""),
                "ИИ назвал запись биотестом, но в ней состав (компоненты с содержанием) — "
                "принята как состав отхода") if x)
            return "", "переквалифицирована в состав"
        if not has_org and not bio_no:
            names = ", ".join(str(s.get("name") or "")[:25] for s in subs[:3])
            return (f"ИИ-«биотест» с перечнем веществ ({names}) без тест-организмов и номера "
                    f"протокола биотестирования (-ТОтх) — не протокол биотестирования и не "
                    f"состав отхода (имена не компоненты морфологии)"), ""
        if not has_org or not bio_no:
            # биотест с веществами: результат биотеста не в веществах — они
            # лишние (КХА вытяжки), запись остаётся биотестом без них
            item["substances"] = []
            item["note"] = "; ".join(x for x in (
                str(item.get("note") or ""),
                "перечень веществ из ИИ-записи биотеста убран (биотест — это результат по "
                "тест-организмам, не состав)") if x)
            return "", "вещества убраны"
    if not has_org and not bio_no:
        return ("не протокол биотестирования: нет ни номера -ТОтх, ни тест-организмов "
                "(акт приёмки проб, шапка или другой документ)"), ""
    return "", ""


def ai_date_for_record(rec: dict, ai_date) -> str:
    """Дата из ИИ-записи, которую можно дописать в табличную запись без
    даты: только нормализованная «ДД.ММ.ГГГГ» (не диапазон «31.07.2026 –
    03.08.2026», не «10 августа 2026 г.» как есть) и не дата акта приёмки
    проб / начала / окончания работ той же записи (ИИ берёт их за дату
    протокола — СР-СОСТ D14). У биотестов дата из ИИ не дописывается вовсе:
    на листах -ТОтх ИИ стабильно путал её с датами работ."""
    s = str(ai_date or "").strip()
    if not s or is_biotest_kind(rec.get("kind")):
        return ""
    # «10 августа 2026 г.» — хвост «г.» не часть даты
    s = re.sub(r"\s*(?:г\.?|года?)\s*$", "", s, flags=re.I).strip()
    d = s if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", s) else _norm_date(s)
    if not d:
        return ""
    if d in (rec.get("sample_act_date"), rec.get("work_start"), rec.get("work_end")):
        return ""
    return d


def canonize_customer(rec: dict, ctx) -> str:
    """Имя заказчика записи протокола — по карточке нашей организации.
    ИНН записи прочитан и наш — любое OCR-искажение со сходством ≥ 0,8
    (waste_refdata.canonical_customer): «ООО «АЛЬФАСТ POV»» → «ООО
    «АЛЬФАСТРОЙ»» (пакет серии M, лист 23). ИНН не прочитан — только та же
    основа или явное OCR-искажение (customer_match «same»/«ocr»: латиница,
    цифры, точка внутри, сходство ≥ 0,9); похожее чистое имя («Альфстрой»,
    «АЛЬФАСТРОЙ-СПб», «АЛЬФАСТЮЙ» без ИНН) НЕ переименовывается — может
    быть другая фирма (ревью C3 28.10): в rec["customer_doubt"] сомнение
    «заказчик похож на нашу организацию, ИНН не прочитан» (merge_into
    пишет его в note табличной записи, analyzer — в отчёт приёма). Сырое
    имя остаётся в customer_raw. Возвращает новое имя или пусто (как
    прочитано). Чужие заказчики (другой ИНН) выравниваются по большинству
    записей с тем же ИНН — canonize_customers_majority.

    ЗА-20 (К1; ревью ZA-P № 2, ИИ-путь): после выравнивания имени запись
    ранга 1 (customer_rank — заказчик не прочитан, без ИНН лишь похож, ИНН
    прочитан, а в карточке организации ИНН нет) получает в customer_doubt
    текст waste_refdata.customer_doubt — здесь, а не только в merge_into,
    потому что analyzer._lab_item_verdict снимает customer_doubt сразу
    после этого вызова и несёт его в note ИИ-записи и отчёт приёма; ранг
    0/2 и пустая карточка организации — сомнения нет."""
    from ecodoc.core.waste_refdata import customer_doubt
    if not isinstance(rec, dict):
        return ""
    rec.pop("customer_doubt", None)
    org = getattr(ctx, "organization", None)
    fixed = _canonize_customer_name(rec, org)
    if not rec.get("customer_doubt"):
        doubt = customer_doubt(rec, org)
        if doubt:
            rec["customer_doubt"] = doubt
    return fixed


def _canonize_customer_name(rec: dict, org) -> str:
    """Тело canonize_customer: само выравнивание имени заказчика по карточке
    организации (правила — в докстринге canonize_customer); сомнение
    «похож на нашу организацию» — в rec["customer_doubt"]."""
    from ecodoc.core.waste_refdata import canonical_customer, customer_doubt, customer_match
    cust = str(rec.get("customer") or "").strip()
    if not cust:
        return ""
    inn = re.sub(r"\D", "", str(rec.get("customer_inn") or ""))
    our_inn = re.sub(r"\D", "", str(getattr(org, "inn", "") or ""))
    if org is None or (inn and our_inn and inn != our_inn):
        return ""
    known = [k for k in (str(getattr(org, "short_name", "") or ""),
                         str(getattr(org, "name", "") or "")) if k]
    if inn and our_inn and inn == our_inn:
        fixed = canonical_customer(cust, known)
    else:
        how, fixed = customer_match(cust, known)
        if how == "similar":
            # текст сомнения — один на все потребители (waste_refdata.customer_doubt)
            rec["customer_doubt"] = customer_doubt(rec, org) or (
                f"заказчик «{cust}» похож на нашу организацию ({fixed}), "
                f"ИНН не прочитан — чей это протокол, проверьте")
            return ""
        if how not in ("same", "ocr"):
            return ""
    if not fixed or fixed == cust:
        return ""
    rec["customer_raw"] = cust
    rec["customer"] = fixed
    return fixed


def canonize_customers_majority(labs: list) -> int:
    """Заказчики записей с одним ИНН — в самом частом написании («ООО
    «Бетастрой»» 33 раза, «Бетасгрой» 4, «Бетакрой»/«Бе.тастрой»/
    «Бетажстрой»/«Бетаистрой» по разу — пакет серии N в кэше объекта А):
    запись с менее частым и похожим (canonical_customer, сходство ≥ 0,8)
    написанием переименовывается, сырое имя — в customer_raw. При равенстве
    частот — ничего (порядок приёма не влияет на итог). Возвращает число
    переименованных записей."""
    from collections import Counter
    from ecodoc.core.waste_refdata import _org_core_key, canonical_customer
    groups: dict[str, list[dict]] = {}
    for rec in labs or []:
        if not isinstance(rec, dict) or not str(rec.get("customer") or "").strip():
            continue
        inn = re.sub(r"\D", "", str(rec.get("customer_inn") or ""))
        if inn:
            groups.setdefault(inn, []).append(rec)
    changed = 0
    for inn, recs in groups.items():
        if len(recs) < 2:
            continue
        counts = Counter(_org_core_key(r.get("customer")) for r in recs)
        counts.pop("", None)
        if not counts:
            continue
        ranked = counts.most_common()
        if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
            continue                                        # равенство — не решаем
        top_key = ranked[0][0]
        top_name = next(str(r.get("customer")) for r in recs if _org_core_key(r.get("customer")) == top_key)
        for r in recs:
            cust = str(r.get("customer") or "").strip()
            if _org_core_key(cust) == top_key:
                continue
            fixed = canonical_customer(cust, [top_name])
            if fixed and fixed != cust:
                r["customer_raw"] = cust
                r["customer"] = fixed
                changed += 1
    return changed


def canonize_labs_majority(labs: list) -> int:
    """Имена лаборатории у записей с одним и тем же ПОЛНЫМ номером аттестата
    аккредитации (waste_refdata.attestation_complete: номер аттестата у
    лаборатории один) — в самом частом написании имени в кавычках: OCR одного
    пакета читает одно имя по-разному («ИЦ ООО «АЛЬФА»» и «ИЦ ООО «АЛЬФН»» —
    «И» прочитана латинской «H»). Переименовывается только похожее имя
    (сходство основы ≥ 0,8), в нём меняется лишь часть в кавычках, прочитанное
    — в lab_raw. Справочника имён нет: берётся написание из самих документов —
    прочитанное кириллицей главнее восстановленного из латиницы-двойника
    (lab_raw с латиницей, _fix_lab), затем более частое по всей базе. При
    равенстве — ничего (порядок приёма не влияет). Возвращает число
    переименованных записей."""
    import difflib
    from collections import Counter
    from ecodoc.core.waste_refdata import attestation_complete
    groups: dict[str, list[dict]] = {}
    for rec in labs or []:
        if not isinstance(rec, dict) or not str(rec.get("lab") or "").strip():
            continue
        att = norm_attestation(rec.get("lab_attestation") or "")
        if attestation_complete(att):
            groups.setdefault(att, []).append(rec)
    native, total = Counter(), Counter()
    for rec in labs or []:
        if isinstance(rec, dict) and str(rec.get("lab") or "").strip():
            k = _lab_key(rec.get("lab"))
            total[k] += 1
            if not re.search(r"[A-Za-z]", str(rec.get("lab_raw") or "")):
                native[k] += 1
    changed = 0
    quoted_rx = re.compile(r"«([^»]{2,120})»")      # имя до 120 знаков (_LAB_QUOTED)
    def alike(a: str, b: str) -> bool:
        return difflib.SequenceMatcher(None, a, b).ratio() >= 0.8

    for recs in groups.values():
        keys = {_lab_key(r.get("lab")) for r in recs} - {""}
        if len(keys) < 2:
            continue
        rank = {k: (native[k], total[k]) for k in keys}
        done: set[str] = set()
        for top_key in sorted(keys, key=lambda k: (rank[k], k), reverse=True):
            if top_key in done:
                continue
            similar = {k for k in keys if k != top_key and k not in done and alike(k, top_key)}
            done |= similar | {top_key}
            if not similar or any(rank[k] == rank[top_key] for k in similar):
                continue                                    # равенство — не решаем
            top = next((m.group(1) for r in recs if _lab_key(r.get("lab")) == top_key
                        for m in [quoted_rx.search(str(r.get("lab") or ""))] if m), "")
            if not top:
                continue
            for r in recs:
                lab = str(r.get("lab") or "")
                m = quoted_rx.search(lab)
                if _lab_key(lab) not in similar or not m:
                    continue
                r["lab_raw"] = lab if not r.get("lab_raw") else r["lab_raw"]
                r["lab"] = lab[:m.start(1)] + top + lab[m.end(1):]
                changed += 1
    return changed


def _cross_file_twin(labs: list, rec: dict) -> dict | None:
    """Табличная запись того же рода (состав/биотест) с тем же номером
    протокола по маске лаборатории (NNNNN.NN-N-Отх / -ТОтх) из ДРУГОГО файла;
    лаборатории, если обе названы, должны совпадать. Иначе None."""
    no = norm_protocol_no(rec.get("protocol_no"))
    if not is_lab_mask_no(no) or rec.get("no_from_act") or rec.get("ocr_no_unsure"):
        # номер цифрами с сомнением (CR-1: акт называет другой номер пробы) —
        # не «тот же протокол из другого файла»
        return None
    bio = is_biotest_kind(rec.get("kind"))
    me = src_file(rec.get("_src"))
    for old in labs:
        if not (isinstance(old, dict) and old.get("method") == METHOD) or (
                old.get("ocr_no_unsure") and is_lab_mask_no(old.get("protocol_no"))):
            continue
        if is_biotest_kind(old.get("kind")) != bio or src_file(old.get("_src")) == me:
            continue
        if not (rec_has_no(old, no) and rec_has_no(rec, old.get("protocol_no"))):
            continue
        la, lb = _lab_key(old.get("lab")), _lab_key(rec.get("lab"))
        if la and lb and la != lb:
            continue
        return old
    return None


def _lab_key(lab) -> str:
    """Ключ лаборатории — _name_key имени в кавычках («ИЦ ООО «Альфа»» ≡
    «Испытательный центр ООО "Альфа"»: форма записи и вид ИЦ/ИЛ ключ не
    меняют), без кавычек — _name_key всего имени. Без справочника известных
    имён: «Альфа-Лаб-Север» и «Альфа-Лаб» — разные лаборатории."""
    from ecodoc.core.waste_refdata import _name_key
    s = str(lab or "")
    quoted = re.findall(r"[«\"“]([^»\"”]{2,120})[»\"”]", s)
    if quoted and _name_key(quoted[-1]):
        return _name_key(quoted[-1])
    return _name_key(s)


def labs_differ(a, b) -> bool:
    """Обе лаборатории названы, и это разные лаборатории (ключ — основа имени
    в кавычках, _lab_key): «ИЦ ООО «Альфа»» ≠ «ИЛ ООО «Бета»»; пустое имя
    ничему не противоречит."""
    la, lb = _lab_key(a), _lab_key(b)
    return bool(la and lb and la != lb)


def find_in_file(ctx, src: str, fkko="", name: str = "",
                 protocol_no: str = "", kind: str = KIND) -> dict | None:
    """Табличная запись из этого документа про этот отход (по номеру
    протокола, иначе по ФККО/наименованию) — для analyzer: состав ИИ из
    того же файла не берём, таблица главнее. kind — «биотест»: ищется
    запись биотеста, иначе запись состава."""
    bio = is_biotest_kind(kind)
    pno = norm_protocol_no(protocol_no)
    if pno:
        # AI-2: тот же номер в том же написании — раньше OCR-правила «Ю» ≡ «10»
        # (иначе «55501.26-Ю-Отх» записи с сомнением отвечала запись -10, если
        # она стояла в списке раньше — итог зависел от порядка записей)
        for l in table_records(ctx, src, bio):
            lno = norm_protocol_no(l.get("protocol_no"))
            if lno and lno.lower() == pno.lower():
                return l
        # М5-7: прочитанный номер подходит к РАЗНЫМ протоколам файла — по
        # OCR-правилу («Ю» ≡ «10») к одному и как прочитанный номер
        # (protocol_no_raw) к другому: чей это протокол, не известно — ни
        # одной записи (иначе ИИ-состав уходил в первую по порядку)
        hits = {norm_protocol_no(l.get("protocol_no")).lower() for l in table_records(ctx, src, bio)
                if norm_protocol_no(l.get("protocol_no"))
                and (rec_has_no(l, pno) or norm_protocol_no(l.get("protocol_no_raw")).lower() == pno.lower())}
        if len(hits) > 1:
            return None
    for l in table_records(ctx, src, bio):
        lno = norm_protocol_no(l.get("protocol_no"))
        if pno and lno:
            if rec_has_no(l, pno):
                return l
            continue
        if match_waste(l, fkko, name):
            return l
    if pno and protocol_key(pno)[1]:
        # тот же протокол лаборатории разобран из другого файла (пакет .pdf и
        # его .docx, отдельный «Морф …»): таблица есть — ИИ-строки из этого
        # файла её не дублируют. Ключ (заявка, проба) ловит и номер без
        # суффикса «57701.26-8» (ИИ по «Морф, бум и картон.pdf» при таблице
        # 57701.26-8-Отх из пакета; К4). Номер записи не в написании
        # лаборатории («12345-1» — ключ совпал случайно, протокол другой
        # лаборатории; ревью C3 28.10) — нужна ещё та же серия («57701.26»)
        # либо тот же отход (ФККО/наименование). Лаборатории здесь не
        # известны (в сигнатуре нет lab): их сверяет вызывающий код
        # (analyzer._lab_item_verdict через labs_differ)
        my_series = protocol_series(pno)
        for l in table_records(ctx, "", bio):
            lno = norm_protocol_no(l.get("protocol_no"))
            if not (is_lab_mask_no(lno) and rec_has_no(l, pno)):
                continue
            if not is_lab_mask_no(pno) and not (
                    (my_series and my_series == protocol_series(lno))
                    or match_waste(l, fkko, name)):
                continue
            return l
    return None


def table_records(ctx, src: str = "", bio: bool = False) -> list[dict]:
    """Записи детерминированного разбора (method == "table") из файла src
    (пусто — из всех): состава либо биотестов."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    file = src_file(src)
    out = []
    for l in extra.get("lab_results") or []:
        if not (isinstance(l, dict) and l.get("method") == METHOD):
            continue
        if file and src_file(l.get("_src")) != file:
            continue
        if is_biotest_kind(l.get("kind")) != bio:
            continue
        out.append(l)
    return out


def full_protocol_no(ctx, src: str, protocol_no: str) -> str:
    """Номер протокола в написании лаборатории по записям разбора того же
    файла: ИИ-вариант «58801-5» → «58801.26-5-Отх» (тот же ключ); нет
    такой записи — номер как есть.

    Номер пробы с OCR-двойником цифры (ЗП3-3: «55501.26-Ю-Отх») — номер
    записи разбора цифрами («55501.26-10-Отх»); такой записи нет, но у прочих
    записей той же серии в файле номер пробы — цифры, — номер цифрами. Номер
    записи разбора с двойником (не исправленный при разборе) — тоже цифрами:
    цифровой номер ИИ того же ключа — свидетель. Точное совпадение номера
    записи (и записи с сомнением в номере) или её прочитанного номера
    (protocol_no_raw) — раньше OCR-подстановки: итог не зависит от порядка
    записей (AI-2)."""
    pno = norm_protocol_no(protocol_no)
    if not pno:
        return ""
    recs = table_records(ctx, src, False) + table_records(ctx, src, True)

    def _series_in_digits(no: str) -> bool:
        return any(is_lab_mask_no(l.get("protocol_no"))
                   and protocol_series(l.get("protocol_no")) == protocol_series(no)
                   for l in recs)

    # AI-2: точное совпадение номера (без учёта регистра) — раньше
    # OCR-подстановки, по всем записям (и с сомнением в номере): иначе номер
    # «55501.26-Ю-Отх» записи с сомнением (акт -11) отдавался «-10» записи,
    # стоящей в списке раньше, — итог зависел от порядка записей. Совпал
    # прочитанный номер записи (protocol_no_raw: номер исправлен или сомнение
    # снято повторным OCR, CR-1) — номер этой записи; у записи с сомнением
    # protocol_no_raw равен её номеру — подстановки цифр нет. Запись без
    # сомнения с не исправленным при разборе двойником («55501.26-Ю-Отх» в
    # базе до ЗП3-3) точным совпадением не отвечает: её номер — цифрами по
    # правилу ниже (ЗП3-3)
    for l in recs:
        lno = norm_protocol_no(l.get("protocol_no"))
        if (lno and lno.lower() == pno.lower()
                and (l.get("ocr_no_unsure") or not ocr_series_digits(lno)[0])):
            return lno
    by_raw = {norm_protocol_no(l.get("protocol_no")) for l in recs
              if norm_protocol_no(l.get("protocol_no"))
              and norm_protocol_no(l.get("protocol_no_raw")).lower() == pno.lower()}
    if len(by_raw) == 1:
        return by_raw.pop()
    if by_raw:
        return pno                  # тот же прочитанный номер у разных протоколов — догадки нет
    for l in recs:
        lno = norm_protocol_no(l.get("protocol_no"))
        if l.get("ocr_no_unsure"):
            # номер с сомнением (Х-239): ни догадки цифрами, ни чужого номера
            if lno and lno.lower() == pno.lower():
                return lno
            continue
        if lno and same_protocol_no(pno, lno):
            fixed = ocr_series_digits(lno)[0]
            if fixed and (not ocr_series_digits(pno)[0] or _series_in_digits(fixed)):
                return fixed
            return lno
    fixed = ocr_series_digits(pno)[0]
    if fixed and _series_in_digits(fixed):
        return fixed
    return pno


def has_table_for(ctx, src: str, fkko="", name: str = "", protocol_no: str = "") -> bool:
    return find_in_file(ctx, src, fkko, name, protocol_no) is not None


def same_composition(a: list, b: list) -> bool:
    """Два состава — одна и та же таблица: не меньше 80 % строк первого
    (по имени компонента и величине ± 0,05) есть во втором."""
    from ecodoc.core.waste_refdata import _name_key, canonical_component

    def key(s):
        name = str(s.get("name") or "")
        return _name_key(canonical_component(name) or name)

    def val(s):
        v = _parse_num(_sub_value(s))       # число из percent при пустом value (ИИ)
        return None if v is None else round(v, 2)

    ra = [(key(s), val(s)) for s in (a or []) if isinstance(s, dict) and s.get("name")]
    rb = [(key(s), val(s)) for s in (b or []) if isinstance(s, dict) and s.get("name")]
    if not ra or not rb:
        return False
    hits = 0
    for ka, va in ra:
        for kb, vb in rb:
            if ka and kb and (ka == kb or ka[:8] == kb[:8]) and va is not None \
                    and vb is not None and abs(va - vb) <= 0.05:
                hits += 1
                break
    return hits / len(ra) >= 0.8


def composition_page(pages: list[str], span, substances: list) -> tuple[int, str]:
    """Лист диапазона span (1-based (lo, hi)), на котором стоят компоненты
    состава (по совпадению слов наименований), и номер протокола в шапке
    этого листа (если на листе номера нет — с предыдущего листа документа).
    Нет такого листа — (0, "")."""
    from ecodoc.core.waste_refdata import _name_key
    if not pages or not substances:
        return 0, ""
    lo = max(1, int(span[0]) if span else 1)
    hi = min(len(pages), int(span[1]) if span else len(pages))
    names = []
    for s in substances:
        if not isinstance(s, dict):
            continue
        words = [w for w in _name_key(str(s.get("name") or "")).split() if len(w) >= 4]
        if words:
            names.append(words)
    if not names:
        return 0, ""
    best, best_hits = 0, 0
    for i in range(lo, hi + 1):
        pw = set(_name_key(norm_text(pages[i - 1])).split())
        hits = sum(1 for words in names
                   if sum(1 for w in words if w in pw) * 2 >= len(words))
        if hits > best_hits:
            best, best_hits = i, hits
    if not best:
        return 0, ""
    no, _date = _protocol_no(norm_text(pages[best - 1]))
    if not no and best >= 2:
        no, _date = _protocol_no(norm_text(pages[best - 2]))
    return best, no


def as_components(rec: dict) -> list[dict]:
    """Компоненты табличной записи в виде состава паспорта
    ({name, percent, unit}) — как их ждут waste_passports/waste_details."""
    out = []
    for s in rec.get("substances") or []:
        if isinstance(s, dict) and str(s.get("name") or "").strip():
            v = _sub_value(s)
            out.append({"name": str(s.get("name") or ""), "percent": "" if v is None else v,
                        "unit": str(s.get("unit") or "")})
    return out


def is_generic_object(name) -> bool:
    """Объект исследований — общее слово «Отходы» (OCR: «Отхолы», «Orxona»),
    а не наименование отхода: ИИ берёт его из поля «Объект исследований
    (измерений)» (пакет серии M, записи -7: object «Отхолы»)."""
    from ecodoc.core.waste_refdata import _name_key
    key = _name_key(name).replace(" ", "")
    return bool(key) and bool(re.fullmatch(r"отх[оа][дл]\w{0,3}", key))


# ──────────────────── повторный OCR листов (FineReader, К4/П15) ────────────────────
#
# Волна A, зона C3 (28.10.2026): пакет протоколов лаборатории Л серии M для
# организации Б (объект А) в кэше текстов (Tesseract; исходники утрачены — В-007) читался
# частями: ТБО 4 строки из 12, строймусор «85242 %», плёнка «окончание 6 %».
# FineReader по снимкам листов pages/ (100 dpi) строки таблицы читает лучше
# (лист 8: 6 строк из 8 против 2 у Tesseract), а шапку с номером протокола и
# кодом ФККО — хуже (лист 23: «№ M-8-Отх» не прочитан). Поэтому:
#   * реквизиты записи — из текста FineReader'а И прежнего текста того же
#     листа (Tesseract) и предыдущего листа;
#   * состав — лучшее одиночное чтение, а если ни одно не полное —
#     объединение чтений (union_composition: лист протокола + лист «Результат
#     расчёта…» + прежний разбор), принимаемое ТОЛЬКО при сумме 99,5–100,5 %
#     (ничего не дописывается);
#   * без FineReader / без снимков листов — всё как прежде, строки отчёта
#     приёма объясняют, почему лист не перечитан.
REOCR_MAX_PAGES = 12        # листов на документ за один приём (20–40 с лист)
REOCR_BUDGET_S = 600        # секунд FineReader'а на документ


def _reocr_target(r) -> bool:
    """Запись состава, листы которой стоит перечитать: неполная и не
    отбракованная либо отбракованная только за непрочитанную таблицу
    (header_only — шапка есть, строк нет)."""
    if not isinstance(r, dict) or is_biotest_kind(r.get("kind")):
        return False
    if r.get("rejected") and not r.get("header_only"):
        return False
    return bool(r.get("incomplete"))


def _missing_pct(r: dict) -> float:
    """Сколько процентов состава не прочитано: 100 − сумма; сумма вне 0–100,5
    либо строка с невозможной величиной (rows_bad: «Кирпич (бой)
    852352000» — сбой OCR, доля этой строки неизвестна) — как будто не
    прочитано ничего."""
    try:
        total = float(r.get("total_pct") or 0.0)
    except (TypeError, ValueError):
        total = 0.0
    if not 0.0 <= total <= 100.5 or r.get("rows_bad"):
        return 100.0
    return max(0.0, 100.0 - total)


def reocr_pages_ranked(recs: list, doc_pages: list) -> list[int]:
    """Листы документа, которые стоит перечитать FineReader'ом, в порядке
    приоритета (без обрезки): сначала листы неполных записей состава — по
    убыванию недостающих процентов (непрочитанная таблица и «85242 %» —
    100 %), при равенстве по номеру листа; затем соседние листы тех же
    протоколов в том же порядке (лист протокола / лист «Результат расчёта…»
    — с тем же номером или без номера, с зоной результатов); затем
    листы-кандидаты (зона результатов + признаки протокола), по которым
    записи нет вовсе, кроме листов протоколов, уже прочитанных полностью,
    — по возрастанию. Биотесты не перечитываются. Ревью C3 28.10:
    прежняя обрезка по номеру листа (want.sort()[:12]) никогда не доходила
    до протоколов в конце пакета (объект Б, 109 листов: 14 неполных
    записей на листах 3…66 → перечитывались только листы 2–18)."""
    texts = [norm_text(t or "") for t in (doc_pages or [])]
    n = len(texts)
    if not n:
        return []
    covered: dict[int, dict] = {}
    for r in recs or []:
        if not isinstance(r, dict):
            continue
        for p in (r.get("pages") or [r.get("page")]):
            if isinstance(p, int) and p not in covered:
                covered[p] = r
    complete_nos = [norm_protocol_no(r.get("protocol_no")) for r in recs or []
                    if isinstance(r, dict) and not r.get("rejected") and not r.get("incomplete")
                    and not is_biotest_kind(r.get("kind")) and norm_protocol_no(r.get("protocol_no"))]
    want: list[int] = []

    def _add(p: int) -> None:
        if 1 <= p <= n and p not in want:
            want.append(p)

    def _table_page(t: str) -> bool:
        return bool(_candidate(t) or _ZONE_START.search(t)
                    or re.search(r"результат\w*\s+расч[её]та\s+компонент", t, re.I))

    targets = [r for r in recs or [] if _reocr_target(r)
               and isinstance(r.get("page"), int) and 1 <= r["page"] <= n]
    targets.sort(key=lambda r: (-_missing_pct(r), r["page"]))
    for r in targets:                               # 1) листы самих записей
        _add(r["page"])
    for r in targets:                               # 2) соседние листы тех же протоколов
        p = r["page"]
        no = norm_protocol_no(r.get("protocol_no"))
        for q in (p - 1, p + 1):
            if not 1 <= q <= n or (covered.get(q) is not None and covered[q] is not r):
                continue
            t = texts[q - 1]
            if _BIO_SIGNS.search(t) or _BIO_START.search(t) or not _table_page(t):
                continue
            qno, _d = _protocol_no(t)
            if qno and no and not same_protocol_no(qno, no):
                continue
            _add(q)
    prev = ""
    for i, t in enumerate(texts, 1):                # 3) листы-кандидаты без записи
        if i not in covered and _table_page(t) and page_is_protocol(t, prev) \
                and not _BIO_SIGNS.search(t) and not _BIO_START.search(t):
            qno, _d = _protocol_no(t)
            if not qno:
                qno, _d = _protocol_no(prev)
            if not (qno and any(same_protocol_no(qno, c) for c in complete_nos)):
                _add(i)
        prev = t
    return want


def reocr_pages_wanted(recs: list, doc_pages: list, max_pages: int = REOCR_MAX_PAGES) -> list[int]:
    """Листы для повторного OCR: первые max_pages по приоритету
    (reocr_pages_ranked), по возрастанию номера листа."""
    return sorted(reocr_pages_ranked(recs, doc_pages)[:max_pages])


def _ocr_pdf_page(pdf_path) -> tuple[str, list[list[list[str]]]]:
    """Текст и таблицы (find_tables) первого листа распознанного PDF."""
    import fitz
    with fitz.open(pdf_path) as pdf:
        if not len(pdf):
            return "", []
        page = pdf[0]
        text = page.get_text("text") or ""
        try:
            tables = [t.extract() for t in page.find_tables().tables]
        except Exception:
            tables = []
    return text, tables


def _prev_sheet_other_protocol(own_text: str, prev_text: str, prev_page: int,
                               recs: list | None = None) -> bool:
    """Предыдущий лист — другой протокол, и реквизиты с него перечитанному
    листу брать нельзя: на своём листе прочитан номер протокола, а на
    предыдущем — номер другого протокола (same_protocol_no, с OCR-двойниками
    «Ю» ≡ «10»), либо у предыдущего листа уже есть своя запись разбора с
    другим номером. Номер своего листа не прочитан или тот же (второй лист
    того же протокола: шапка с актом — на первом) — предыдущий лист свой.

    Номер, который отличается от номера предыдущего листа только одной
    потерянной или лишней цифрой серии при том же хвосте (_series_digit_lost:
    «5501.26-5-Отх» FineReader'а при шапке «55501.26-5-Отх»), — тот же
    протокол: реквизиты берутся, а расхождение серии с актом приёмки проб
    помечает сомнением mark_series_act_clash. Замена цифры серии («55601.26»
    при «55501.26») — другой протокол."""
    own = _protocol_no(norm_text(own_text))[0]
    if not own:
        return False

    def other(no: str) -> bool:
        return not (same_protocol_no(own, no) or _series_digit_lost(own, no))
    prev = _protocol_no(norm_text(prev_text))[0]
    if prev and other(prev):
        return True
    for r in recs or []:
        if (isinstance(r, dict) and not r.get("rejected") and not r.get("header_only")
                and prev_page in _rec_pages(r)):
            rno = norm_protocol_no(r.get("protocol_no"))
            if rno and other(rno):
                return True
    return False


def _series_digit_lost(a, b) -> bool:
    """Номера a и b с одинаковым хвостом (после номера заявки), у которых номер
    заявки (^\\d{4,5}) отличается одной потерянной или лишней цифрой
    (_digit_lost): «5501.26-5-Отх» ↔ «55501.26-5-Отх» — сбой OCR в одном
    номере. Замена цифры («55601.26» ↔ «55501.26») и другой хвост — нет."""
    na, nb = norm_protocol_no(a), norm_protocol_no(b)
    ma, mb = re.match(r"^(\d{4,5})(\D.*)$", na), re.match(r"^(\d{4,5})(\D.*)$", nb)
    if not (ma and mb) or not _digit_lost(ma.group(1), mb.group(1)):
        return False
    return same_protocol_no(mb.group(1) + ma.group(2), nb)


def reocr_pages(doc_pages: list, page_nos, image_for, src_name: str, ocr_fn=None,
                budget_s: float = REOCR_BUDGET_S,
                recs: list | None = None) -> tuple[list[dict], dict[int, str]]:
    """Повторный OCR листов FineReader'ом → записи состава по этим листам (по
    одной на лист, без слияния — слияние делает apply_reocr).

    image_for(лист) → путь к картинке листа (снимок pages/ площадки или рендер
    исходного PDF) или None; ocr_fn(путь) → searchable PDF (по умолчанию
    ocr_finereader.ocr_file(путь, "pdf"); результат кэшируется там), None —
    не справился. Возвращает (записи с ocr="finereader", {лист: "ok" |
    причина, по которой лист не перечитан}).

    Реквизиты, которых нет на перечитанном листе (акт приёмки проб, шифр и
    место пробы, ФККО, даты работ), берутся с предыдущего листа, только если
    он того же протокола (_prev_sheet_other_protocol; recs — записи разбора
    документа, необязательно): с листа другого протокола — ничего."""
    import time
    if ocr_fn is None:
        from ecodoc.parsers import ocr_finereader as FR

        def ocr_fn(p):
            return FR.ocr_file(p, "pdf")
    texts = [norm_text(t or "") for t in (doc_pages or [])]
    status: dict[int, str] = {}
    out: list[dict] = []
    fr_text: dict[int, str] = {}
    t0 = time.time()
    for p in sorted({int(x) for x in (page_nos or []) if x}):
        if not 1 <= p <= len(texts):
            continue
        if time.time() - t0 > budget_s:
            status[p] = "не перечитан: исчерпано время FineReader'а на документ"
            continue
        try:
            img = image_for(p)
        except Exception as e:                      # noqa: BLE001 — снимок не рушит приём
            status[p] = f"снимок листа недоступен ({str(e)[:60]})"
            continue
        if not img or not Path(img).is_file():
            status[p] = "нет снимка листа"
            continue
        try:
            pdf = ocr_fn(Path(img))
        except Exception:                           # noqa: BLE001 — FineReader не рушит приём
            pdf = None
        if pdf is None:
            status[p] = "FineReader не справился (тайм-аут или пустой результат)"
            continue
        try:
            text, tables = _ocr_pdf_page(pdf)
        except Exception as e:                      # noqa: BLE001
            status[p] = f"распознанный PDF не читается ({str(e)[:60]})"
            continue
        if not text.strip() and not tables:
            status[p] = "FineReader вернул пустой лист"
            continue
        fr_text[p] = text
        cands: list[tuple] = []
        for cells in tables:
            subs, unit_default, hint, unnamed = parse_table(cells)
            if subs:
                cands.append((subs, unit_default, hint, unnamed))
        subs, unit_default, hint, unnamed = parse_rows(text.split("\n"))
        if subs:
            cands.append((subs, unit_default, hint, unnamed))
        if not cands:
            status[p] = "ok (таблицы состава на листе не прочитано)"
            continue
        best = max(cands, key=lambda c: _rank_subs(c[0], c[3]))
        ctx_text = text + "\n" + texts[p - 1]
        prev_text = texts[p - 2] if p >= 2 else ""
        if prev_text and _prev_sheet_other_protocol(ctx_text, prev_text, p - 1, recs):
            # предыдущий лист — другой протокол: его акт, шифр и место пробы,
            # ФККО и объект, даты работ этому листу не принадлежат (PROT6-3)
            prev_text = ""
        rec = _record(best[0], ctx_text, prev_text, src_name, p, best[1], best[2], best[3])
        rec["ocr"] = "finereader"
        if rec.get("sample_act") and not _sample_act(norm_text(ctx_text))[0]:
            rec[_ACT_NOT_OWN] = True        # акт — с предыдущего листа (F:prot-4)
        out.append(rec)
        status[p] = "ok"
    merged_pages = [(fr_text.get(i, "") + "\n" + t) for i, t in enumerate(texts, 1)]
    # номер пробы с OCR-двойником («55501.26-Ю-Отх») — цифрами по свидетелям
    # (акт приёмки проб, шапки соседних листов), как в from_pdf (Х-237)
    fix_ocr_series_numbers(out, merged_pages)
    _fill_from_pages(out, merged_pages)
    _object_from_act(out, merged_pages)
    _mark_junk(out)
    return out, status


def union_composition(readings: list) -> list[dict] | None:
    """Состав из нескольких чтений одного протокола (прежний разбор, FineReader
    по листу протокола и по листу «Результат расчёта…»): строки объединяются по
    словарному имени компонента; имя не из словаря берётся, только если
    прочитано одинаково не меньше чем в двух чтениях; величина — в процентах
    (мг/кг ÷ 10 000; > 100 % — сбой OCR, отбрасывается), самая частая, при
    равенстве — прочитанная как «%» и с десятичной частью. Результат
    принимается ТОЛЬКО при сумме 99,5–100,5 % — никаких «Прочих» не
    дописывается; иначе None."""
    from collections import Counter
    from ecodoc.core import waste_refdata as R
    per: dict[str, dict] = {}
    for subs in readings or []:
        seen: set[str] = set()
        for s in subs or []:
            if not isinstance(s, dict):
                continue
            raw = str(s.get("name") or "").strip()
            if not raw:
                continue
            canon = R.canonical_component(raw) or R.alias_component(raw)
            key = R._name_key(canon or raw)
            if not key or key in seen:
                continue
            v = R.parse_value(_sub_value(s))     # число из percent при пустом value
            if v is None:
                continue
            unit = _norm_unit(str(s.get("unit") or "")) or "%"
            v = v / R._DIV.get(unit, 1.0)
            if not 0 < v <= 100:
                continue
            seen.add(key)
            slot = per.setdefault(key, {"name": canon or raw, "dict": bool(canon),
                                        "vals": Counter(), "direct": Counter(), "n": 0})
            slot["vals"][round(v, 2)] += 1
            if unit == "%":
                slot["direct"][round(v, 2)] += 1
            slot["n"] += 1
    out: list[dict] = []
    for key, slot in per.items():
        if not slot["dict"] and slot["n"] < 2:
            continue
        v = max(slot["vals"], key=lambda x: (slot["vals"][x], slot["direct"][x], x != int(x)))
        out.append({"name": slot["name"], "value": v, "unit": "%"})
    if not out:
        return None
    total = round(sum(s["value"] for s in out), 2)
    if not 99.5 <= total <= 100.5:
        return None
    out.sort(key=lambda s: -s["value"])
    return out


def _pages_label(pages) -> str:
    pp = sorted({int(p) for p in (pages or []) if p})
    if not pp:
        return "—"
    if len(pp) >= 2 and pp == list(range(pp[0], pp[-1] + 1)):
        return f"{pp[0]}–{pp[-1]}"
    return ", ".join(str(p) for p in pp)


def _reocr_same(old: dict, new: dict) -> bool:
    """Запись повторного OCR — о том же протоколе: тот же номер (same_protocol),
    либо у одной из них номера нет, листы соседние (|Δ| ≤ 1) и отход тот же
    или не назван, либо у прежней записи сомнение в номере, а новая — чтение
    того же листа (CR-1; акт приёмки проб чтения может и расходиться с актом
    записи — тогда сомнение остаётся, _resolve_unsure_no)."""
    if same_protocol(old, new):
        return True
    if (old.get("ocr_no_unsure") and src_file(old.get("_src")) == src_file(new.get("_src"))
            and isinstance(new.get("page"), int) and new["page"] in _rec_pages(old)):
        # CR-1: запись с сомнением в номере («55501.26-Ю-Отх», акт -11) и
        # чтение FineReader'ом ТОГО ЖЕ листа — тот же протокол: чтение листа
        # не добавляется второй записью этого листа, даже если FineReader
        # прочитал акт иначе (F:prot-4: «Ю» с актом -11 и чтение № -11 с
        # актом -10 давали две записи листа с сомнением); снимет ли номер
        # сомнение — решает _resolve_unsure_no
        return True
    if norm_protocol_no(old.get("protocol_no")) and norm_protocol_no(new.get("protocol_no")):
        return False
    pa, pb = old.get("page"), new.get("page")
    if not (isinstance(pa, int) and isinstance(pb, int) and abs(pa - pb) <= 1):
        return False
    return (not new.get("object") or not old.get("object")
            or match_waste(old, new.get("fkko"), new.get("object") or ""))


_FR_OTHER_NO = "повторный OCR (FineReader) прочитал номер пробы"


def _resolve_unsure_no(old: dict, group: list) -> str:
    """CR-1 (Х-237 × Х-239): у записи сомнение в номере (ocr_no_unsure: «Ю» на
    листе, акт приёмки проб -11), её лист перечитан FineReader'ом. Номер
    чтения цифрами, совпадающий с актом приёмки проб записи («55501.26-11-Отх»
    при акте № 55501.26-11), снимает сомнение: protocol_no — этот номер,
    прочитанный прежде — в protocol_no_raw, пометка «номер не ясен» снимается,
    добавляется «номер пробы прочитан FineReader'ом … — совпадает с актом
    приёмки проб …». Другой номер пробы (-10 при акте -11) — сомнение остаётся,
    в note — что прочитал FineReader (номер записи не меняется: догадки нет).
    Номер чтения совпал с актом записи, но акт приёмки проб того же листа
    FineReader прочитал другим номером (F:prot-4) — сомнение тоже остаётся: два
    чтения акта расходятся; в note — что прочитал FineReader.
    Возвращает пометку о снятом сомнении или ""."""
    if not old.get("ocr_no_unsure"):
        return ""
    act = _act_key(old.get("sample_act"))
    if not act[1]:
        return ""
    act_text = _act_no_text(old.get("sample_act"))
    reads = [(n, norm_protocol_no(n.get("protocol_no"))) for n in group or [] if isinstance(n, dict)]

    def _act_agrees(n: dict) -> bool:
        kn = _act_key(_own_act(n))
        return not kn[1] or kn == act

    hit = next(((n, no) for n, no in reads if is_lab_mask_no(no) and protocol_key(no) == act
                and _act_agrees(n)), None)
    parts = [x.strip() for x in str(old.get("note") or "").split(";") if x.strip()]
    if hit is None:
        other = [protocol_key(no)[1] for _n, no in reads
                 if is_lab_mask_no(no) and protocol_key(no)[0] == act[0] and protocol_key(no) != act]
        acts = [(protocol_key(no)[1], _act_no_text(_own_act(n))) for n, no in reads
                if is_lab_mask_no(no) and protocol_key(no) == act and not _act_agrees(n)]
        if (other or acts) and not any(p.startswith(_FR_OTHER_NO) for p in parts):
            if other:
                parts.append(f"{_FR_OTHER_NO} как «{other[0]}» — с актом приёмки проб {act_text} "
                             f"не совпадает, номер не исправлен")
            else:
                parts.append(f"{_FR_OTHER_NO} как «{acts[0][0]}», а акт приёмки проб на том же листе — "
                             f"как {acts[0][1]} (прежнее чтение акта — {act_text}): чтения акта "
                             f"расходятся, номер не исправлен")
            old["note"] = "; ".join(parts)
        return ""
    n, no = hit
    old["protocol_no_raw"] = str(old.get("protocol_no_raw") or "") or norm_protocol_no(old.get("protocol_no"))
    old["protocol_no"] = no
    old.pop("ocr_no_unsure", None)
    old["note"] = "; ".join(p for p in parts if _NO_UNSURE_NOTE not in p and not p.startswith(_FR_OTHER_NO))
    _scrub_raw_no(old)
    page = n.get("page") if isinstance(n.get("page"), int) else 0
    mark = (f"номер пробы прочитан FineReader'ом{f' (лист {page})' if page else ''}: № {no} — "
            f"совпадает с актом приёмки проб {act_text}")
    old["note"] = "; ".join(x for x in (str(old.get("note") or ""), mark) if x)
    return mark


_REOCR_FILL = ("fkko", "object", "date", "lab", "lab_attestation", "method_doc", "customer",
               "customer_inn", "sample_act", "sample_act_date", "sample_id", "work_start",
               "work_end", "series", "analysis", "sample_place")


def _sure_same_sheet(recs: list, new: dict) -> dict | None:
    """F:prot-4: запись разбора того же файла и того же листа, что чтение
    повторного OCR new, с тем же номером (в том же написании) без сомнения в
    номере, у которой акт приёмки проб пуст или согласуется с номером, — номер
    чтения подтверждён двумя чтениями. Иначе None."""
    no = norm_protocol_no(new.get("protocol_no"))
    page = new.get("page")
    if not no or not isinstance(page, int):
        return None
    me = src_file(new.get("_src"))
    for old in recs or []:
        if not isinstance(old, dict) or old.get("ocr_no_unsure") or is_biotest_kind(old.get("kind")):
            continue
        if old.get("rejected") and not old.get("header_only"):
            continue
        if src_file(old.get("_src")) != me or page not in _rec_pages(old):
            continue
        if norm_protocol_no(old.get("protocol_no")).lower() != no.lower():
            continue
        if _act_clashes(no, old.get("sample_act")):
            continue
        return old
    return None


def _reading_act_mismatch(old: dict, group: list) -> str:
    """F:prot-4: номер записи без сомнения подтверждён чтением FineReader'а
    того же листа, а акт приёмки проб на листе FineReader прочитал с другим
    номером пробы — пометка в note записи (номер не меняется, сомнения в номере
    нет: номер прочитан одинаково дважды). Возвращает пометку или ""."""
    if old.get("ocr_no_unsure"):
        return ""
    no = norm_protocol_no(old.get("protocol_no"))
    for n in group or []:
        if not isinstance(n, dict) or norm_protocol_no(n.get("protocol_no")).lower() != no.lower():
            continue
        act = _own_act(n)
        if not _act_clashes(no, act):
            continue
        page = n.get("page") if isinstance(n.get("page"), int) else 0
        mark = (f"FineReader прочитал на листе{f' {page}' if page else ''} акт приёмки проб "
                f"{_act_no_text(act)}, а номер протокола — тот же № {no}: акт с номером не "
                f"совпадает — проверьте акт приёмки проб")
        parts = [x.strip() for x in str(old.get("note") or "").split(";") if x.strip()]
        if mark not in parts:
            old["note"] = "; ".join(parts + [mark])
        return mark
    return ""


def _merge_resolved_twins(recs: list, old: dict) -> list[str]:
    """F:prot-6: у записи old снято сомнение в номере (_resolve_unsure_no), и
    её номер теперь тот же, что у другой записи того же файла (same_protocol):
    записи сливаются правилом _dedupe — в recs остаётся лучшее чтение (_better),
    второе — в его readings. Изменяет recs на месте; возвращает строки отчёта."""
    if not any(x is old for x in recs):
        return []
    twins = [x for x in recs if isinstance(x, dict) and x is not old and _same_kind(x, old)
             and not (x.get("rejected") and not x.get("header_only")) and same_protocol(x, old)]
    if not twins:
        return []
    group = [x for x in recs if x is old or any(x is y for y in twins)]
    first = next(i for i, x in enumerate(recs) if any(x is y for y in group))
    merged = _dedupe(list(group))
    recs[:] = [x for x in recs if not any(x is y for y in group)]
    recs[first:first] = merged
    lines = []
    for drop in group:
        if any(drop is m for m in merged):
            continue
        keep = next((m for m in merged if same_protocol(m, drop)), merged[0])
        lines.append(f"  ↻ {src_file(keep.get('_src'))} — № {keep.get('protocol_no')}: лист "
                     f"{drop.get('page') or '?'} — то же чтение протокола, что лист {keep.get('page') or '?'}: "
                     f"в базе одна запись — более полное чтение (лист {keep.get('page') or '?'}), "
                     f"второе — среди чтений этой записи")
    return lines


def apply_reocr(recs: list, new_recs: list, status: dict | None = None,
                src_name: str = "") -> list[str]:
    """Слить записи повторного OCR (reocr_pages) с записями разбора того же
    документа. Неполная запись того же протокола: полное чтение FineReader'а →
    состав из него («состав дочитан FineReader'ом по листам N»); ни одно
    чтение не полное → объединение чтений (union_composition) при сумме 100 %
    («состав собран из нескольких чтений листов N … — сверьте с листом»);
    иначе — лучшее чтение, если оно полнее прежнего, или всё как было.
    Протокол, которого разбор не нашёл, — добавляется. Изменяет recs на
    месте; возвращает строки отчёта приёма (↻ …)."""
    lines: list[str] = []
    used: set[int] = set()
    # номер пробы с OCR-двойником у записей повторного OCR — цифрами по тому же
    # правилу, свидетели — записи разбора того же файла (номера серии цифрами,
    # акт приёмки проб, соседние листы); иначе протокол, которого разбор не
    # нашёл, добавлялся с номером «55501.26-Ю-Отх» (Х-237)
    # номер цифрами, у которого акт приёмки проб того же листа называет другой
    # номер пробы (-10 при акте -11), — сомнение: иначе чтение листа
    # добавлялось протоколом -10 и сливалось с настоящим -10 (CR-1). Кроме
    # чтения листа, у которого прежняя запись того же листа несёт тот же номер
    # без сомнения (и её акт пуст или с номером согласуется): номер подтверждён
    # двумя чтениями, ошибся FineReader в акте — состав дочитывается в неё,
    # расхождение акта — пометкой (F:prot-4)
    news = [n for n in new_recs or [] if isinstance(n, dict)]
    sure = [n for n in news if _sure_same_sheet(recs, n) is not None]
    fix_ocr_series_numbers(list(recs or []), only=[n for n in news if not any(n is s for s in sure)],
                           act_clash=True)
    if sure:
        fix_ocr_series_numbers(list(recs or []), only=sure)
    resolved: list[dict] = []
    for old in recs or []:
        if not _reocr_target(old):
            continue
        group = [n for n in new_recs or [] if id(n) not in used and _reocr_same(old, n)]
        if not group:
            continue
        used.update(id(n) for n in group)
        no_mark = _resolve_unsure_no(old, group)            # CR-1
        if no_mark:
            resolved.append(old)
            lines.append(f"  ↻ {old.get('_src')} — № {old.get('protocol_no')}: {no_mark}")
        act_mark = _reading_act_mismatch(old, group)        # F:prot-4
        if act_mark:
            lines.append(f"  ↻ {old.get('_src')} — № {old.get('protocol_no')}: {act_mark}")
        pages = [p for p in {int(n.get("page") or 0) for n in group} | {int(old.get("page") or 0)} if p]
        good = [n for n in group if not n.get("rejected")]
        best_new = max(good, key=_better) if good else None
        chosen, how = None, ""
        if best_new is not None and not best_new.get("incomplete"):
            chosen, how = best_new["substances"], "finereader"
        else:
            # прежний разбор: лучшее чтение записи и другие чтения того же
            # протокола с соседних листов (_dedupe → readings)
            union = union_composition([old.get("substances") or []]
                                      + [r.get("substances") or [] for r in old.get("readings") or []
                                         if isinstance(r, dict)]
                                      + [n.get("substances") or [] for n in group])
            if union:
                chosen, how = union, "finereader+tesseract"
            elif best_new is not None and _better(best_new) > _better(old):
                chosen, how = best_new["substances"], "finereader"
        label = f"{old.get('_src')} — № {old.get('protocol_no') or '—'}"
        if chosen is None or not chosen:
            lines.append(f"  ↻ {label}: FineReader по листам {_pages_label(pages)} состав не улучшил "
                         f"({len(old.get('substances') or [])} комп., "
                         f"{float(old.get('total_pct') or 0):.1f} %)")
            continue
        header_only = bool(old.get("header_only"))
        old["substances"] = list(chosen)
        old["total_pct"] = total_percent(chosen)
        # состав заменён другим чтением — невозможные строки прежнего чтения
        # ушли вместе с ним; у чтения FineReader'а могут быть свои (rows_bad)
        old.pop("rows_bad", None)
        old.pop("readings", None)
        if how == "finereader" and best_new is not None and best_new.get("rows_bad"):
            old["rows_bad"] = list(best_new["rows_bad"])
        old["incomplete"] = not is_complete(old["total_pct"]) or bool(old.get("rows_bad"))
        old["unit"] = "%" if how != "finereader" else (best_new.get("unit") or old.get("unit") or "%")
        if not old["incomplete"]:
            old.pop("rows_unnamed", None)
        old["ocr"] = how
        old["reocr_pages"] = sorted(pages)
        for k in _REOCR_FILL:
            if old.get(k):
                continue
            # акт чтения, который расходится с номером записи (F:prot-4), в
            # запись не переносится — он в пометке
            donors = [n for n in group if n.get(k) and not (
                k in ("sample_act", "sample_act_date")
                and (n.get(_ACT_NOT_OWN) or _act_clashes(old.get("protocol_no"), n.get("sample_act"))))]
            donor = next((n[k] for n in donors), None)
            if donor:
                old[k] = donor
        _fill_sample_place(old, {})
        if header_only:
            # таблицы прежде не было вовсе (запись была отбракована за это):
            # теперь она прочитана — отказ снимается, прочие правила junk_reason
            # проверяются заново
            old.pop("header_only", None)
            old.pop("rejected", None)
            old["note"] = "; ".join(x.strip() for x in str(old.get("note") or "").split(";")
                                    if x.strip() and not x.strip().startswith("не принято"))
            mark = f"таблица прочитана FineReader'ом по листам {_pages_label(pages)}"
        else:
            mark = (f"состав дочитан FineReader'ом по листам {_pages_label(pages)}" if how == "finereader"
                    else f"состав собран из нескольких чтений листов {_pages_label(pages)} "
                         f"(FineReader + прежний OCR) — сверьте с листом")
        _refresh_note(old)
        old["note"] = "; ".join(x for x in (str(old.get("note") or ""), mark) if x)
        if header_only:
            reason = junk_reason(old)
            if reason:
                old["rejected"] = reason
                old["incomplete"] = True
                old["note"] = f"не принято: {reason}"
                lines.append(f"  ↻ {label}: {mark}, но запись не принята: {reason}")
                continue
        lines.append(f"  ↻ {label}: {mark}: {len(chosen)} комп., {old['total_pct']:.1f} %")
    # сомнение снято — номер записи теперь тот же, что у другой записи файла
    # (лист протокола 31 № -11 и лист «Результат расчёта» 32, прочитанный «Ю»
    # с актом -11): одна запись на протокол по правилу _dedupe — остаётся
    # лучшее чтение, второе — в readings (F:prot-6; иначе merge_into заменял
    # полную запись неполной, взятой последней)
    for old in resolved:
        lines.extend(_merge_resolved_twins(recs, old))
    # протоколы, которых разбор не нашёл вовсе
    rest = [n for n in new_recs or [] if id(n) not in used and not n.get("rejected")]
    groups: list[list[dict]] = []
    for n in rest:
        g = next((g for g in groups if _reocr_same(g[0], n)), None)
        if g is None:
            groups.append([n])
        else:
            g.append(n)
    for g in groups:
        best = max(g, key=_better)
        pages = sorted({int(x.get("page") or 0) for x in g if x.get("page")})
        if best.get("incomplete") and len(g) > 1:
            union = union_composition([x.get("substances") or [] for x in g])
            if union:
                best["substances"] = union
                best["total_pct"] = total_percent(union)
                best["incomplete"] = False
                best["unit"] = "%"
                best.pop("rows_unnamed", None)
                best.pop("rows_bad", None)
                best["ocr"] = "finereader+tesseract"
        for k in _REOCR_FILL:
            if not best.get(k):
                donor = next((x[k] for x in g if x.get(k)), None)
                if donor:
                    best[k] = donor
        best["reocr_pages"] = pages
        _refresh_note(best)
        mark = f"таблица прочитана FineReader'ом по листам {_pages_label(pages)}"
        best["note"] = "; ".join(x for x in (str(best.get("note") or ""), mark) if x)
        recs.append(best)
        lines.append(f"  ↻ {best.get('_src')} — № {best.get('protocol_no') or '—'}: {mark}: "
                     f"{len(best.get('substances') or [])} комп., {float(best.get('total_pct') or 0):.1f} %"
                     + (f" — {best['note']}" if best.get("incomplete") else ""))
    for n in news:
        n.pop(_ACT_NOT_OWN, None)                   # служебная пометка reocr_pages — не в базу
    if status:
        by_reason: dict[str, list[int]] = {}
        for p, st in sorted(status.items()):
            if st == "ok" or st.startswith("ok "):
                continue
            by_reason.setdefault(st, []).append(p)
        for st, pp in by_reason.items():
            lines.append(f"  ↻ {src_name or '—'}: листы {_pages_label(pp)} — {st}")
    return lines


# ──────────────────────────── OCR строк ────────────────────────────

def _ocr_rows(pix) -> list[str]:
    from io import BytesIO

    from PIL import Image

    return _ocr_rows_image(Image.open(BytesIO(pix.tobytes("png"))))


def _tess_lang():
    from ecodoc.parsers.text_extract import _setup_tesseract
    return _setup_tesseract()


def _tess_cache_key(img, lang: str, config: str, mode: str) -> str:
    import hashlib

    h = hashlib.md5()
    h.update(img.tobytes())
    h.update(f"|{img.size}|{img.mode}|{lang}|{config}|{mode}".encode("utf-8"))
    return h.hexdigest()


def _tess(img, lang: str, config: str = "", mode: str = "string", timeout: int = 120):
    """pytesseract.image_to_string / image_to_data с необязательным дисковым
    кэшем (ECODOC_TESS_CACHE). Ошибка Tesseract → пусто, приём не рушится."""
    import json

    import pytesseract

    key = None
    if _TESS_CACHE_DIR:
        try:
            key = Path(_TESS_CACHE_DIR) / (_tess_cache_key(img, lang, config, mode) + ".json")
            if key.exists():
                return json.loads(key.read_text(encoding="utf-8"))
        except Exception:
            key = None
    try:
        if mode == "data":
            res = pytesseract.image_to_data(img, lang=lang, timeout=timeout, config=config,
                                            output_type=pytesseract.Output.DICT)
        else:
            res = pytesseract.image_to_string(img, lang=lang, timeout=timeout, config=config)
    except Exception:
        res = {} if mode == "data" else ""
    if key is not None:
        try:
            key.parent.mkdir(parents=True, exist_ok=True)
            key.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    return res


def _ocr_rows_image(img) -> list[str]:
    """Слова с координатами → физические строки (по вертикали), слова в
    строке — слева направо. Строки таблицы остаются строками, даже если
    Tesseract разнёс колонки по разным блокам."""
    lang = _tess_lang()
    if lang is None:
        return []
    # снимок листа низкого разрешения (~100 dpi, как в pages/) Tesseract
    # читает плохо — растянуть до ширины ~300 dpi A4
    try:
        if img.width and img.width < OCR_MIN_WIDTH:
            from PIL import Image

            k = OCR_MIN_WIDTH / float(img.width)
            img = img.resize((int(img.width * k), int(img.height * k)), Image.LANCZOS)
    except Exception:
        pass
    data = _tess(img, lang, mode="data", timeout=300)
    if not data:
        return []
    return _rows_from_data(data)


def _rows_from_data(data: dict) -> list[str]:
    """Словарь pytesseract.image_to_data → физические строки листа."""
    # 1) слова → строки Tesseract (внутри блока он сам учитывает наклон)
    segs: dict[tuple, list] = {}
    for j in range(len(data.get("text") or [])):
        t = (data["text"][j] or "").strip()
        try:
            conf = float(data["conf"][j])
        except (TypeError, ValueError):
            conf = -1
        if not t or conf < 0:
            continue
        key = (data["block_num"][j], data["par_num"][j], data["line_num"][j])
        x0, y0 = int(data["left"][j]), int(data["top"][j])
        x1, y1 = x0 + int(data["width"][j]), y0 + int(data["height"][j])
        seg = segs.setdefault(key, [x0, y0, x1, y1, []])
        seg[0], seg[1] = min(seg[0], x0), min(seg[1], y0)
        seg[2], seg[3] = max(seg[2], x1), max(seg[3], y1)
        seg[4].append((x0, t))
    if not segs:
        return []
    items = sorted(segs.values(), key=lambda s: ((s[1] + s[3]) / 2.0, s[0]))
    # 2) отрезки разных колонок на одной физической строке: вертикальные
    #    интервалы перекрываются ≥ 50 % меньшей высоты, по горизонтали не
    #    пересекаются — это одна строка таблицы
    rows: list[list] = []          # [y0, y1, [(x0, x1, words)]]
    for x0, y0, x1, y1, words in items:
        h = max(1, y1 - y0)
        target = None
        for row in rows:
            ov = min(row[1], y1) - max(row[0], y0)
            if ov < 0.5 * min(h, max(1, row[1] - row[0])):
                continue
            if any(min(sx1, x1) - max(sx0, x0) > 0.2 * min(x1 - x0, sx1 - sx0)
                   for sx0, sx1, _ in row[2]):
                continue
            target = row
            break
        if target is None:
            rows.append([y0, y1, [(x0, x1, words)]])
        else:
            target[0], target[1] = min(target[0], y0), max(target[1], y1)
            target[2].append((x0, x1, words))
    rows.sort(key=lambda r: (r[0] + r[1]) / 2.0)
    out = []
    for _y0, _y1, segments in rows:
        segments.sort()
        out.append(" ".join(" ".join(t for _, t in sorted(ws)) for _, _, ws in segments))
    return out


# ──────────────────────────── сетка таблицы на скане ────────────────────────────
#
# проверка объектов 19.09.2026: из 12 протоколов лаборатории Л целиком прочитан один. OCR
# всего листа ломается о линии таблицы («[ 69 | 69000», «онн 9650»): цифры
# склеиваются, запятые и наименования теряются. Поэтому таблица ищется по
# линиям сетки (только Pillow, без numpy/OpenCV): горизонтальные линии — по
# профилю темноты строк в вертикальных полосах листа (полосы терпят небольшой
# наклон скана), вертикальные — по профилю столбцов внутри каждой строки
# таблицы (так объединённые ячейки шапки не мешают). Линии закрашиваются,
# таблица распознаётся одним вызовом Tesseract (psm 6), слова раскладываются
# по ячейкам по координатам; числовые ячейки, где цифр не нашлось,
# перечитываются поодиночке (psm 7, увеличение ×2).

_GRID_STRIPS = 10          # вертикальных полос для поиска горизонтальных линий
_GRID_DARK = 150           # порог «тёмного» пикселя (0–255)
_GRID_HLINE = 0.60         # доля тёмного в полосе, чтобы строка пикселей была линией
_GRID_VLINE = 0.75         # доля тёмного по высоте строки таблицы — вертикальная линия
_GRID_MAX_THICK = 14       # px; толще — не линия, а заливка/печать
_GRID_ROW_MIN = 18         # px; ниже — не строка таблицы


def _runs(flags: list[bool], max_gap: int = 1) -> list[tuple[int, int]]:
    """Индексы True → отрезки [a, b] (разрыв ≤ max_gap не рвёт отрезок)."""
    out: list[list[int]] = []
    for i, f in enumerate(flags):
        if not f:
            continue
        if out and i - out[-1][1] <= max_gap + 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return [(a, b) for a, b in out]


def _h_lines(mask) -> list[dict]:
    """Горизонтальные линии листа: [{y, x0, x1, ys: {полоса: y}}]."""
    from PIL import Image

    w, h = mask.size
    n = _GRID_STRIPS
    sw = w / float(n)
    cands: list[list[tuple[int, int, int]]] = []       # по полосам: (y, y0, y1)
    for k in range(n):
        x0, x1 = int(k * sw), int((k + 1) * sw)
        prof = list(mask.crop((x0, 0, x1, h)).resize((1, h), Image.BOX).getdata())
        runs = _runs([v >= 255 * _GRID_HLINE for v in prof], max_gap=1)
        cands.append([((a + b) // 2, a, b) for a, b in runs if b - a + 1 <= _GRID_MAX_THICK])
    chains: list[dict] = []
    for k in range(n):
        for y, a, b in cands[k]:
            best = None
            for ch in chains:
                last_k = max(ch["ys"])
                if last_k in (k - 1, k - 2) and abs(ch["ys"][last_k] - y) <= 7:
                    if best is None or abs(ch["ys"][last_k] - y) < abs(best["ys"][max(best["ys"])] - y):
                        best = ch
            if best is None:
                chains.append({"ys": {k: y}})
            else:
                best["ys"][k] = y
    out = []
    for ch in chains:
        ks = sorted(ch["ys"])
        if len(ks) < 3:
            continue
        ys = [ch["ys"][k] for k in ks]
        out.append({"y": sorted(ys)[len(ys) // 2], "x0": int(ks[0] * sw),
                    "x1": int((ks[-1] + 1) * sw), "ys": ch["ys"]})
    out.sort(key=lambda l: l["y"])
    return out


def _group_tables(lines: list[dict], max_gap: int = 420) -> list[list[dict]]:
    """Линии → таблицы: соседние по вертикали (≤ max_gap px), перекрываются
    по горизонтали; в таблице не меньше трёх линий."""
    groups: list[list[dict]] = []
    for ln in lines:
        g = groups[-1] if groups else None
        if g is not None:
            prev = g[-1]
            overlap = min(prev["x1"], ln["x1"]) - max(prev["x0"], ln["x0"])
            if ln["y"] - prev["y"] <= max_gap and overlap > 0.5 * min(
                    prev["x1"] - prev["x0"], ln["x1"] - ln["x0"]):
                g.append(ln)
                continue
        groups.append([ln])
    return [g for g in groups if len(g) >= 3]


def _v_lines_in_row(mask, x0: int, x1: int, y0: int, y1: int) -> list[int]:
    """x-координаты вертикальных линий внутри строки таблицы (y0–y1): тёмный
    столбец почти по всей высоте строки (глифы «1», «|» короче — у них есть
    отступ от горизонтальных линий)."""
    from PIL import Image

    ww, hh = x1 - x0, y1 - y0
    if ww <= 0 or hh <= 4:
        return []
    prof = list(mask.crop((x0, y0, x1, y1)).resize((ww, 1), Image.BOX).getdata())
    runs = _runs([v >= 255 * _GRID_VLINE for v in prof], max_gap=1)
    return [x0 + (a + b) // 2 for a, b in runs if b - a + 1 <= _GRID_MAX_THICK]


def _line_y(ln: dict, x: int, width: int) -> int:
    """y линии в точке x (линия хранит y по полосам — терпит наклон)."""
    k = min(_GRID_STRIPS - 1, max(0, int(x * _GRID_STRIPS / float(max(1, width)))))
    ys = ln["ys"]
    if k in ys:
        return ys[k]
    near = min(ys, key=lambda kk: abs(kk - k))
    return ys[near]


_NUM_CONFIG = "--psm 7 -c tessedit_char_whitelist=0123456789,.<>±+-"
_CELL_INSET_X = 5          # px от линии сетки внутрь ячейки
_CELL_INSET_Y = 2


def _trim_dark_borders(img):
    """Обрезать остатки линий сетки по краям ячейки: крайние столбцы/строки
    пикселей, тёмные более чем наполовину (не глубже 12 px)."""
    from PIL import ImageOps

    g = img if img.mode == "L" else img.convert("L")
    w, h = g.size
    if w < 8 or h < 6:
        return g
    px = g.load()

    def col_dark(x):
        return sum(1 for y in range(h) if px[x, y] < _GRID_DARK) / float(h)

    def row_dark(y):
        return sum(1 for x in range(w) if px[x, y] < _GRID_DARK) / float(w)

    l, r, t, b = 0, w, 0, h
    while l < min(12, w - 8) and col_dark(l) >= 0.4:
        l += 1
    while r > max(w - 12, l + 8) and col_dark(r - 1) >= 0.4:
        r -= 1
    while t < min(12, h - 6) and row_dark(t) >= 0.4:
        t += 1
    while b > max(h - 12, t + 6) and row_dark(b - 1) >= 0.4:
        b -= 1
    g = g.crop((l, t, r, b))
    return ImageOps.expand(g, border=10, fill=255)


def _cell_blank(img) -> bool:
    g = img if img.mode == "L" else img.convert("L")
    hist = g.histogram()
    dark = sum(hist[:_GRID_DARK])
    total = max(1, g.width * g.height)
    return dark / float(total) < 0.002


def _cell_text(img, lang: str, numeric: bool = False) -> str:
    """Текст одной ячейки: psm 7 (одна строка), увеличение ×2 для мелкого
    шрифта; числовые ячейки — с белым списком цифр (второе чтение)."""
    from PIL import Image

    cell = _trim_dark_borders(img)
    if _cell_blank(cell):
        return ""
    if cell.height < 70:
        cell = cell.resize((cell.width * 2, cell.height * 2), Image.LANCZOS)
    text = str(_tess(cell, lang, "--psm 7", timeout=60) or "").strip()
    text = re.sub(r"\s+", " ", text)
    if numeric:
        num = str(_tess(cell, lang, _NUM_CONFIG, timeout=60) or "").strip()
        num = re.sub(r"\s+", " ", num)
        if _parse_num(num) is not None:
            # чтение с белым списком главнее, если оно число и не короче
            if _parse_num(text) is None or len(_digits(num)) >= len(_digits(text)):
                return num
    return text


def grid_tables(img) -> list[list[list[str]]]:
    """Скан листа (PIL.Image) → таблицы: список строк, строка — список ячеек
    (текст). Таблица ищется по линиям сетки (горизонтальные — по профилю
    темноты в вертикальных полосах, вертикальные — внутри каждой строки), и
    КАЖДАЯ ячейка распознаётся отдельно (psm 7; числовые колонки — второй
    раз с белым списком цифр). Колонки у всех строк общие: объединённая
    ячейка шапки повторяется в каждой колонке, которую накрывает; единицы
    из неё («% мг/кг») раздаются колонкам по порядку."""
    lang = _tess_lang()
    if lang is None:
        return []
    from PIL import Image

    if img.width and img.width < OCR_MIN_WIDTH:
        k = OCR_MIN_WIDTH / float(img.width)
        img = img.resize((int(img.width * k), int(img.height * k)), Image.LANCZOS)
    gray = img.convert("L")
    mask = gray.point(lambda v: 255 if v < _GRID_DARK else 0)
    w, h = gray.size
    out: list[list[list[str]]] = []
    for group in _group_tables(_h_lines(mask)):
        tx0 = max(0, min(l["x0"] for l in group) - 4)
        tx1 = min(w, max(l["x1"] for l in group) + 4)
        rows = []                                  # (y0, y1, [x линий])
        for top, bot in zip(group, group[1:]):
            y0 = max(_line_y(top, tx0, w), _line_y(top, tx1 - 1, w)) + 2
            y1 = min(_line_y(bot, tx0, w), _line_y(bot, tx1 - 1, w)) - 2
            if y1 - y0 < _GRID_ROW_MIN:
                continue
            rows.append((y0, y1, _v_lines_in_row(mask, tx0, tx1, y0, y1)))
        if len(rows) < 2:
            continue
        # общие колонки: x линий по всем строкам, сведённые в кластеры ±10 px;
        # колонка должна быть хотя бы в половине строк (одинаковый текст в
        # соседних строках даёт ложные «линии» из глифов «1» и «|»)
        xs = sorted(x for _, _, vl in rows for x in vl)
        cols: list[list[int]] = []
        for x in xs:
            if cols and x - cols[-1][-1] <= 10:
                cols[-1].append(x)
            else:
                cols.append([x])
        need = max(2, (len(rows) + 1) // 2)
        bounds = [sum(c) // len(c) for c in cols if len(c) >= need]
        if len(bounds) < 3:
            continue                               # меньше двух колонок — не таблица
        left, right = bounds[0], bounds[-1]
        ncols = len(bounds) - 1
        table: list[list[str]] = []
        spans: list[list[tuple]] = []              # по строкам: (a, b, span, text)
        for y0, y1, vl in rows:
            own = sorted({min(bounds, key=lambda bb: abs(bb - x)) for x in vl
                          if min(abs(bb - x) for bb in bounds) <= 10} | {left, right})
            cells = [""] * ncols
            row_spans = []
            for a, b in zip(own, own[1:]):
                span = [i for i in range(ncols) if bounds[i] >= a - 10 and bounds[i + 1] <= b + 10]
                if not span:
                    continue
                box = (a + _CELL_INSET_X, y0 + _CELL_INSET_Y, b - _CELL_INSET_X, y1 - _CELL_INSET_Y)
                if box[2] - box[0] < 12 or box[3] - box[1] < 8:
                    continue
                text = _cell_text(gray.crop(box), lang)
                row_spans.append((box, span, text))
                if len(span) > 1:
                    units = [m.group(0) for m in _UNIT_RX.finditer(text)]
                    if len(units) == len(span):
                        base = _UNIT_RX.sub(" ", text)
                        for i, u in zip(span, units):
                            cells[i] = re.sub(r"\s+", " ", f"{base} {u}").strip()
                        continue
                for i in span:
                    cells[i] = text
            table.append(cells)
            spans.append(row_spans)
        # числовые колонки: перечитать ячейки с белым списком цифр
        _reread_numeric(gray, table, spans, ncols, lang)
        out.append(table)
    return out


def _reread_numeric(gray, table: list[list[str]], spans: list, ncols: int,
                    lang: str) -> None:
    """Колонки, где хотя бы в трети строк — числа: каждую одиночную (не
    объединённую) ячейку перечитать как число (белый список цифр)."""
    for j in range(ncols):
        vals = [table[i][j] for i in range(len(table)) if table[i][j]]
        numeric = sum(1 for v in vals if _parse_num(v) is not None and re.search(r"\d", v))
        if not vals or numeric * 3 < len(vals) or numeric < 2:
            continue
        for i, row_spans in enumerate(spans):
            for box, span, text in row_spans:
                if span != [j]:
                    continue
                if not re.search(r"\d", text) and re.search(r"[а-яА-Я]{4,}", text):
                    continue                       # текстовая ячейка в числовой колонке
                num = _cell_text(gray.crop(box), lang, numeric=True)
                if _parse_num(num) is not None:
                    table[i][j] = num
