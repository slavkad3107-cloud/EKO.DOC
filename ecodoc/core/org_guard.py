"""Страж реквизитов организации перед выпуском чистовиков (волна B, зона O;
К1 ревизии 28.10.2026, волна 2).

Проверка на объекте А: в чистовики всех документов (программа ПЭК, отчёт
ПЭК, инвентаризация выбросов, НДВ) уходили КПП и e-mail подрядчика
(организация П) из первой редакции договора № N, а на следующем снимке базы —
ещё и ОГРН той же организации П при пустых директоре/адресе и заглушке
«[Ф.И.О.]» на титуле, хотя выписка из реестра НВОС называет другой ОГРН
заявителя, а карточка реквизитов заказчика — другой КПП. Корень — приём
(parsers/extractor), но генераторы не предупреждали и не уходили в
ЧЕРНОВИК_. Здесь — общая для всех генераторов проверка карточки организации
только по данным базы (ничего не выдумывается):

  «пусто»      — нет ИНН / ОГРН / наименования / юридического адреса / ФИО
                 руководителя (у ЮЛ — и КПП) или вместо значения заглушка
                 («[Ф.И.О.]», «не указано» — sanitize_records.placeholder_problem);
  «расходится» — ОГРН / ИНН / наименование не совпадают с заявителем по
                 выписке НВОС (extra.nvos_extracts[…].organization_* или текст
                 выписки, если старая база их не хранит); КПП / ОГРН не
                 совпадают с карточкой реквизитов (документ вида «requisites»);
                 поля противоречат друг другу (12-значный ИНН при ООО, КПП у
                 ИП, ОГРН не той длины); регион КПП ≠ региону ИНН или адреса;
  «сомнение»   — контрольная сумма ИНН / ОГРН не сходится (core/validators),
                 регион ИНН ≠ региону адреса у ИП (без КПП сравнить не с чем);
  «чужое»      — значение взято (provenance) из документа, где оно стоит
                 рядом с чужим ИНН (sanitize_records.stale_requisite_reason —
                 то же правило «рядом со своим ИНН», что в приёме), либо из
                 документа другого лица (выписка другого лица, договор без
                 нашей стороны — extra.nvos_extracts_foreign / waste_contracts).

Что НЕ проверяется, потому что правило не держится на реальных данных:
«первые четыре цифры КПП = первые четыре цифры ИНН» — у реальных организаций
код инспекции в ИНН и в их же верном КПП бывает разным (код инспекции в КПП
меняется со сменой адреса, в ИНН — нет). Сравниваются только регионы (две
цифры).

Чистовик блокируют (is_ready_for_clean → False) только «чужое» и расхождение
ОГРН / ИНН / наименования с выпиской или КПП / ОГРН с карточкой реквизитов.
Пустые поля — пробелы (gaps) генераторов, не черновик: прочерк вместо
«[Ф.И.О.]» при draft=False — решение генератора (К1). Наименование при
совпавшем ИНН заявителя — только «сомнение» (переименование, иное написание;
у ИП карточка хранит «ИП Фамилия И.О.», выписка — полное имя: сверяются
фамилия и инициалы, sanitize_records.same_person_name). У ИП без
director_name ФИО подписанта берётся из наименования (Organization.head_fio)
— пробела «руководитель» нет.

Тексты документов нужны для «чужое», карточки реквизитов и старых баз, где
выписка хранится без organization_*: необязательный аргумент texts —
словарь {имя файла: текст}, функция имя → текст, папка площадки (кэш
текстов: sources.json + texts/<sha1>.json.gz) или TextSource. texts=None
(как зовут генераторы из GUI — один ctx из workspace.load_context) — площадка
находится по самой базе: extra.site_dir → extra.site_name + ИНН в рабочем
пространстве (workspace.site_dir_of, общая с waste_inventory) → её кэш
текстов; снимок базы вне пространства — проверяется всё, что есть в самой
базе (выписка с organization_*, документы другого лица, пустые поля, форма
и регионы). texts={} — нарочно без текстов.

Должность подписанта с учётом происхождения — head_title_for(ctx):
Organization.head_title считает умолчание датакласса «не заданным», а
должность, записанная по документу (provenance['director_position'] —
карточка, ИИ, пользователь), печатается как записана и у ГУП/учреждений.
Выписка ЕГРЮЛ в карточку должность не переносит (parsers/extractor._set
заполняет только пустое поле, а director_position умолчанием не пусто) —
её запись лежит в extra['egrul'] (приём при совпавшем ИНН), и при умолчании в
карточке должность берётся оттуда (egrul_position): первоисточник не теряется.

Волна ЗБ, зона B6 (13.11.2026):

  * ЗБ-55 — сбой самого стража (повреждённый кэш текстов, ошибка в коде) не
    превращается в «проблем нет»: checked_problems / checked_reasons /
    checked_gaps не бросают исключений, а возвращают одну блокирующую запись
    failure_record (field = GUARD_FIELD, check = 'error') — документ только
    ЧЕРНОВИК_, причина в gaps(); реквизиты при этом печатаются как в карточке
    (чужими они не признаны, а черновик — не выпуск). Раньше так делал один
    том НДВ, программа ПЭК и инвентаризация выпускали чистовик, отчёт ПЭК
    падал. Настоящее повреждение кэша найденной площадки страж ловит сам
    (чтение текстов исключений наружу не бросает): реестр sources.json есть,
    но не читается, либо документ числится в реестре, файл его текста есть, а
    текст не достаётся и сверки по нему в базе нет — та же блокирующая запись
    (cache_failure_record) в списке requisites_problems, остальные проверки
    при этом выполняются. Текста в кэше просто нет (реестр ведётся с v0.46.0,
    кэш текстов — с v0.63.0) — не повреждение, а «не сверено» (ЗБ-56).
  * ЗБ-56 — «не сверено» вместо молчания. КПП / ОГРН / e-mail / телефон /
    ОКПО, у которых в provenance назван документ-источник, а текста этого
    документа нет (площадка не найдена — снимок базы вне рабочего
    пространства, кэш текстов утрачен), и ОГРН при выписке НВОС без реквизитов
    заявителя в базе и без текста — запись «сомнение» с check = 'unverified':
    «не сверен с документами площадки (тексты не найдены): …». По умолчанию
    это пробел в gaps() (чистовик не блокируется: правильная база вне
    пространства иначе вся уходила бы в черновики); переключатель
    unverified_mode — extra['org_guard']['unverified'] = 'draft', переменная
    окружения ECODOC_ORG_UNVERIFIED=draft или ui.json {"org_guard":
    {"unverified": "draft"}} — делает такие записи блокирующими (ЧЕРНОВИК_).
    Корень — сверка хранится в самой базе: приём после разбора зовёт
    remember_evidence(ctx, папка площадки), и в extra['org_evidence'] ложатся
    ИНН документов-источников, вердикт «рядом со своим ИНН / с чужим» по
    каждому полю и значения карточек реквизитов; без текстов страж сверяет
    по этим сведениям (значение и источник поля должны совпадать с
    записанными — иначе снова «не сверено»). Карточка реквизитов из сведений
    в силе, пока документ числится на площадке: удалённый из приёма документ
    (intake.forget → forget_evidence) и документ, которого нет в читаемом
    реестре площадки, чистовик не блокируют (_stored_cards).
  * ЗБ-59 — signer_line / head_title_gap: строка должности в грифе и подписи
    и пробел «должность не определена» для генераторов, которые читали
    director_position напрямую (ПЛАРН, ООС, кадастр СПб, 2-ТП отходы,
    справка об отходах III, 4-ОС): у ИП — «Индивидуальный предприниматель».
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Callable

from ecodoc.core.models import DEFAULT_DIRECTOR_POSITION, IP_TITLE, ReportContext

FOREIGN, MISMATCH, EMPTY, DOUBT = "чужое", "расходится", "пусто", "сомнение"
SEVERITIES = (FOREIGN, MISMATCH, EMPTY, DOUBT)
# запись не о реквизите, а о самой проверке (сбой стража): поля карточки с
# таким именем нет — прочерков она не даёт, только причину черновика
GUARD_FIELD = "*"
GUARD_LABEL = "страж реквизитов"
# ЗБ-56: сведения сверки, записанные приёмом в базу, и режим «не сверено»
EVIDENCE_KEY = "org_evidence"
UNVERIFIED_GAP, UNVERIFIED_DRAFT = "gap", "draft"
UNVERIFIED_ENV = "ECODOC_ORG_UNVERIFIED"
_DRAFT_WORDS = ("draft", "черновик", "block", "blocking", "strict")
_GAP_WORDS = ("gap", "пробел", "doubt", "сомнение", "warn")
LABELS = {"name": "наименование", "short_name": "краткое наименование", "inn": "ИНН",
          "kpp": "КПП", "ogrn": "ОГРН", "okpo": "ОКПО", "okved": "ОКВЭД",
          "address": "юридический адрес", "director_name": "руководитель (ФИО)",
          "email": "e-mail", "phone": "телефон"}
# обязательные реквизиты чистовика (К1); КПП — только у ЮЛ
REQUIRED_FIELDS = ("name", "inn", "ogrn", "address", "director_name")
# заглушки ловятся там, где их умеет узнавать placeholder_problem
_PLACEHOLDER_FIELDS = ("address", "director_name", "inn", "kpp", "ogrn", "okpo", "phone", "email")
_PROVENANCE_FIELDS = ("name", "short_name", "inn", "kpp", "ogrn", "okpo", "okved",
                      "address", "director_name", "phone", "email")
_SHEETS_RX = re.compile(r"\s*\((?:лист|листы|фрагмент|фрагменты)\b[^)]*\)\s*$", re.I)


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _label(field: str, org) -> str:
    if field == "ogrn" and getattr(org, "is_individual", False):
        return "ОГРНИП"
    return LABELS.get(field, field)


def provenance_src(ctx: ReportContext, attr: str) -> str:
    """Имя файла-источника поля карточки по provenance: строка («Договор №
    N объект А.doc», приём регэкспом) или {'src': 'файл (листы 1–4)', …}
    (ИИ); хвост «(листы …)» отрезается. Пусто — источник не записан."""
    prov = ctx.provenance if isinstance(getattr(ctx, "provenance", None), dict) else {}
    v = prov.get(attr)
    if isinstance(v, dict):
        v = v.get("src") or ""
    return _SHEETS_RX.sub("", str(v or "")).strip()


def _doc_kind(name: str) -> str:
    """Машинный класс документа по имени (intake/classify): «requisites» —
    карточка реквизитов, «nvos_cert» — выписка НВОС, «contract» — договор…"""
    base = _SHEETS_RX.sub("", str(name or "")).strip()
    if not base:
        return ""
    try:
        from ecodoc.intake import classify
        return str(getattr(classify.classify_name(base), "kind", "") or "")
    except Exception:
        return ""


def _why(exc: BaseException) -> str:
    """«BadGzipFile: Not a gzipped file (b'{ ')» — коротко, в одну строку."""
    what = re.sub(r"\s+", " ", str(exc)).strip()[:160]
    return f"{type(exc).__name__}: {what}" if what else type(exc).__name__


def _read_registry(site: Path) -> tuple[dict, str]:
    """Реестр документов площадки (sources.json): ({sha1: паспорт}, почему не
    читается). Файла нет — пустой реестр без ошибки (площадка без приёма).
    intake.sources.load на нечитаемом файле молча отдаёт пустой реестр —
    стражу «документов нет» и «реестр повреждён» надо различать (ЗБ-55)."""
    try:
        from ecodoc.intake import sources
        p = sources.path_for(site)
        if not p.exists():
            return {}, ""
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as e:
        return {}, _why(e)
    docs = data.get("docs", {}) if isinstance(data, dict) else None
    if not isinstance(docs, dict):
        return {}, "неверный формат файла"
    return docs, ""


def _cached_text(site: Path, sha: str) -> tuple[str, str]:
    """Текст документа из кэша площадки (texts/<sha1>.json.gz): (текст, почему
    не читается). Файла текста нет — ('', ''): это не повреждение (реестр
    sources.json ведётся с v0.46.0, кэш текстов — с v0.63.0; пустой текст в
    кэш не пишется). Файл есть, а текста из него не достать (не gzip, не JSON,
    листов нет) — повреждение: intake.textcache.load его глотает и отдаёт None."""
    try:
        from ecodoc.intake import textcache
        if not textcache.has(site, sha):
            return "", ""
        doc = textcache.load(site, sha)
        text = str(getattr(doc, "text", "") or "") if doc is not None else ""
        if text.strip():
            return text, ""
        import gzip
        with gzip.open(textcache.path_for(site, sha), "rt", encoding="utf-8") as f:
            json.load(f)
    except Exception as e:
        return "", _why(e)
    return "", "в файле нет текста"


def _text_file(site: Path, sha: str) -> str:
    """«texts/<sha1>.json.gz» — имя файла текста в кэше площадки (для причины)."""
    try:
        from ecodoc.intake import textcache
        p = textcache.path_for(site, sha)
        return f"{p.parent.name}/{p.name}"
    except Exception:
        return str(sha)


class TextSource:
    """Тексты документов площадки по имени файла.

    Источник: словарь {имя: текст}, функция имя → текст, папка площадки
    (реестр sources.json: имя → sha1, кэш texts/<sha1>.json.gz через
    intake.textcache) или другой TextSource. Имя файла сравнивается точно,
    затем без регистра и по одному только имени без папки.

    Повреждение кэша площадки не молчит (ЗБ-55): registry_error — реестр
    sources.json есть, но не читается; damage(имя) — документ числится в
    реестре, файл его текста есть, а текст из него не достаётся."""

    def __init__(self, texts=None):
        self._dict: dict[str, str] = {}
        self._fn: Callable[[str], str] | None = None
        self._site: Path | None = None
        self._cache: dict[str, str] = {}
        self._site_names: dict[str, str] | None = None   # имя → sha1
        self._registry_error = ""                        # почему sources.json не читается
        self._damaged: dict[str, str] = {}               # имя → почему текст не читается
        if texts is None:
            return
        if isinstance(texts, TextSource):
            self._dict, self._fn, self._site = dict(texts._dict), texts._fn, texts._site
        elif isinstance(texts, dict):
            self._dict = {str(k): str(v or "") for k, v in texts.items()}
        elif isinstance(texts, (str, Path)):
            self._site = Path(texts)
        elif callable(texts):
            self._fn = texts
        else:
            raise TypeError("texts: словарь, функция, папка площадки или TextSource")

    @property
    def available(self) -> bool:
        return bool(self._dict) or self._fn is not None or self._site is not None

    def _site_docs(self) -> dict[str, str]:
        if self._site_names is None:
            self._site_names = {}
            if self._site is not None:
                docs, self._registry_error = _read_registry(self._site)
                for sha, rec in docs.items():
                    if isinstance(rec, dict) and rec.get("file"):
                        self._site_names[str(rec["file"])] = str(sha)
        return self._site_names

    @property
    def registry_error(self) -> str:
        """Почему реестр документов площадки (sources.json) не читается; «» —
        читается, файла нет либо источник — не папка площадки."""
        self._site_docs()
        return self._registry_error

    def knows(self, name: str) -> bool:
        """Может ли документ числиться на площадке: в читаемом реестре
        sources.json — только когда он там записан (исключённого пользователем
        или удалённого документа в реестре нет); реестра нет или он не
        читается, источник — словарь / функция — судить не по чему, True."""
        if self._site is None:
            return True
        docs = self._site_docs()
        if self._registry_error or not self._has_registry():
            return True
        return bool(self._match(name, list(docs)))

    def _has_registry(self) -> bool:
        try:
            from ecodoc.intake import sources
            return self._site is not None and sources.path_for(self._site).exists()
        except Exception:
            return False

    def damage(self, name: str) -> str:
        """Почему текст документа, числящегося в реестре площадки, не читается
        (файл текста в кэше есть, а текста из него не достать); «» — текст
        читается, файла текста нет вовсе либо документа нет в реестре."""
        base = _SHEETS_RX.sub("", str(name or "")).strip()
        if not base or self._site is None:
            return ""
        self.text(base)
        return self._damaged.get(base, "")

    def names(self) -> list[str]:
        """Имена всех известных документов (у функции-источника их нет)."""
        out = list(self._dict)
        out += [n for n in self._site_docs() if n not in self._dict]
        return out

    @staticmethod
    def _match(name: str, known: list[str]) -> str:
        base = _SHEETS_RX.sub("", str(name or "")).strip()
        if not base:
            return ""
        if base in known:
            return base
        low = base.lower()
        for k in known:
            if k.lower() == low:
                return k
        tail = Path(base).name.lower()
        for k in known:
            if Path(k).name.lower() == tail:
                return k
        return ""

    def text(self, name: str) -> str:
        """Текст документа по имени файла; пусто — документа нет."""
        base = _SHEETS_RX.sub("", str(name or "")).strip()
        if not base:
            return ""
        if base in self._cache:
            return self._cache[base]
        text = ""
        key = self._match(base, list(self._dict))
        if key:
            text = self._dict.get(key, "")
        if not text and self._site is not None:
            docs = self._site_docs()
            key = self._match(base, list(docs))
            if key:
                text, bad = _cached_text(self._site, docs[key])
                if bad:
                    self._damaged[base] = f"{_text_file(self._site, docs[key])} — {bad}"
        if not text and self._fn is not None:
            try:
                text = str(self._fn(base) or "")
            except Exception:
                text = ""
        self._cache[base] = text
        return text


def site_texts(site_dir) -> TextSource:
    """Тексты документов площадки из её кэша (папка с sources.json и texts/)."""
    return TextSource(Path(site_dir))


def _auto_texts(ctx: ReportContext) -> TextSource:
    """Тексты площадки, найденной по самой базе (workspace.site_dir_of:
    extra.site_dir → extra.site_name + ИНН в рабочем пространстве); нет
    площадки или её реестра sources.json — пустой источник."""
    try:
        from ecodoc.core import workspace
        d = workspace.site_dir_of(ctx)
    except Exception:
        d = None
    if d is not None and (Path(d) / "sources.json").is_file():
        return TextSource(Path(d))
    return TextSource(None)


def text_source(ctx: ReportContext, texts=None) -> TextSource:
    """Источник текстов для проверки: texts как передан (словарь, функция,
    папка площадки, TextSource; {} — нарочно без текстов), None — площадка
    по самой базе (_auto_texts)."""
    if isinstance(texts, TextSource):
        return texts
    if texts is None:
        return _auto_texts(ctx)
    return TextSource(texts)


def _parse_extract_text(name: str, text: str) -> dict:
    """Реквизиты заявителя из текста выписки НВОС (parsers/nvos_extract.extract):
    {name, short_name, address, ogrn, inn}; пусто — это не выписка."""
    if not str(text or "").strip():
        return {}
    try:
        from ecodoc.parsers import nvos_extract
        from ecodoc.parsers.text_extract import ExtractedDoc
        doc = ExtractedDoc(Path(name or "выписка.pdf"), text, [text], "cache")
        rec = nvos_extract.extract(doc)
    except Exception:
        return {}
    return dict((rec or {}).get("organization") or {})


def extract_requisites(ctx: ReportContext, texts=None) -> list[dict]:
    """Реквизиты заявителя по выпискам НВОС базы: [{number, date, src, codes,
    inn, ogrn, name, short_name, address, source}]. Берутся из
    extra.nvos_extracts[код].organization_* (приём с волны B их хранит),
    у старой базы без них — из текста выписки по имени src (texts);
    source — «база» / «текст выписки» / «» (реквизитов заявителя нет)."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    src = text_source(ctx, texts)
    by_code = extra.get("nvos_extracts") if isinstance(extra.get("nvos_extracts"), dict) else {}
    items: list[tuple[str, dict]] = [(str(c), r) for c, r in by_code.items() if isinstance(r, dict)]
    lead = extra.get("nvos_extract")
    if isinstance(lead, dict):
        items.append(("", lead))
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for code, rec in items:
        key = (str(rec.get("number") or ""), str(rec.get("src") or ""))
        if key in seen:
            continue
        seen.add(key)
        codes = [c for c in (rec.get("codes") or []) if c] if isinstance(rec.get("codes"), list) else []
        if code and code not in codes:
            codes.insert(0, code)
        item = {"number": str(rec.get("number") or ""), "date": str(rec.get("date") or ""),
                "src": str(rec.get("src") or ""), "codes": codes,
                "inn": _digits(rec.get("organization_inn")),
                "ogrn": _digits(rec.get("organization_ogrn")),
                "name": str(rec.get("organization_name") or "").strip(),
                "short_name": str(rec.get("organization_short_name") or "").strip(),
                "address": str(rec.get("organization_address") or "").strip(),
                "source": ""}
        if item["inn"] or item["ogrn"] or item["name"]:
            item["source"] = "база"
        elif item["src"] and src.available:
            org = _parse_extract_text(item["src"], src.text(item["src"]))
            if org:
                item.update(inn=_digits(org.get("inn")), ogrn=_digits(org.get("ogrn")),
                            name=str(org.get("name") or "").strip(),
                            short_name=str(org.get("short_name") or "").strip(),
                            address=item["address"] or str(org.get("address") or "").strip())
                if item["inn"] or item["ogrn"] or item["name"]:
                    item["source"] = "текст выписки"
        out.append(item)
    return out


def _address_region(address: str) -> tuple[str, str]:
    """(код субъекта РФ по юридическому адресу — «78», «47»…, название);
    пусто — регион в адресе не назван или назван неоднозначно. Детерминированно,
    классификатором ОКТМО (parsers/oktmo._region_of), без сети."""
    a = re.sub(r"\s+", " ", str(address or "")).strip()
    if not a:
        return "", ""
    try:
        from ecodoc.parsers import oktmo
        parts = oktmo._split_address(a)
        found = oktmo._region_of(", ".join(parts)) if parts else []
        if len(found) != 1:
            return "", ""
        return (str(oktmo.subject_of_prefix(found[0]) or ""),
                str(oktmo.REGION_NAME_BY_PREFIX.get(found[0], "") or ""))
    except Exception:
        return "", ""


def _region_name(code: str) -> str:
    try:
        from ecodoc.parsers import oktmo
        return str(oktmo.REGION_NAME_BY_SUBJECT.get(code, "") or "")
    except Exception:
        return ""


def _fmt_region(code: str) -> str:
    name = _region_name(code)
    return f"{code} ({name})" if name else code


def _foreign_documents(extra: dict) -> dict[str, str]:
    """Документы другого лица по базе: имя файла → почему он чужой."""
    out: dict[str, str] = {}
    for f in extra.get("nvos_extracts_foreign") or []:
        if isinstance(f, dict) and f.get("src"):
            out[str(f["src"])] = ("выписка из реестра НВОС другого лица"
                                  + (f" ({f.get('organization')})" if f.get("organization") else "")
                                  + (f", ИНН {f.get('inn')}" if f.get("inn") else ""))
    for c in extra.get("waste_contracts") or []:
        if isinstance(c, dict) and c.get("src") and c.get("foreign_customer"):
            out[str(c["src"])] = f"договор без нашей стороны — {c['foreign_customer']}"
    return out


def _strip_stale(stale: str) -> str:
    """«КПП 780001001 убран из карточки: в документе-источнике (…) стоит рядом
    с чужим ИНН …» → «в документе-источнике (…) стоит рядом с чужим ИНН …»."""
    head, sep, tail = str(stale or "").partition("убран из карточки: ")
    return tail if sep else str(stale or "")


# ── ЗБ-56: «не сверено» и сведения сверки в самой базе ───────────────────────

def _mode_word(value) -> str:
    v = str(value or "").strip().lower()
    if v in _DRAFT_WORDS:
        return UNVERIFIED_DRAFT
    if v in _GAP_WORDS:
        return UNVERIFIED_GAP
    return ""


def unverified_mode(ctx: ReportContext | None = None) -> str:
    """Что делать с реквизитом, который не удалось сверить с документом-
    источником (текста документа нет): UNVERIFIED_GAP — запись «сомнение» и
    пробел в gaps(), чистовик не блокируется (умолчание); UNVERIFIED_DRAFT —
    запись блокирует чистовик (ЧЕРНОВИК_). Переключатель, по убыванию
    приоритета: база — extra['org_guard']['unverified']; переменная окружения
    ECODOC_ORG_UNVERIFIED; настройки машины ui.json — {"org_guard":
    {"unverified": …}}. Значения: «draft» / «черновик» либо «gap» / «пробел»;
    нераспознанное значение пропускается."""
    extra = getattr(ctx, "extra", None) if ctx is not None else None
    cfg = extra.get("org_guard") if isinstance(extra, dict) else None
    if isinstance(cfg, dict):
        mode = _mode_word(cfg.get("unverified"))
        if mode:
            return mode
    mode = _mode_word(os.environ.get(UNVERIFIED_ENV))
    if mode:
        return mode
    try:
        from ecodoc.ai.config import config_dir
        ui = config_dir() / "ui.json"
        if ui.is_file():
            data = json.loads(ui.read_text(encoding="utf-8-sig"))
            cfg = data.get("org_guard") if isinstance(data, dict) else None
            if isinstance(cfg, dict):
                mode = _mode_word(cfg.get("unverified"))
                if mode:
                    return mode
    except Exception:
        pass
    return UNVERIFIED_GAP


def _checked_attrs() -> tuple[str, ...]:
    """Поля, которые сверяются с текстом документа-источника («рядом со своим
    ИНН»): КПП, ОГРН, e-mail, телефон (sanitize_records.REQUISITE_ATTRS) и ОКПО."""
    from ecodoc.core.sanitize_records import REQUISITE_ATTRS
    return tuple(REQUISITE_ATTRS) + ("okpo",)


def _same_value(attr: str, a, b) -> bool:
    """Одно и то же НЕПУСТОЕ значение реквизита (номера — по цифрам, телефон —
    по последним 10 цифрам, e-mail — без регистра, текст — без регистра, ё/е,
    кавычек и точки в конце). Сравнение — одно с правилом «документ подтвердил
    выбор пользователя» (org_value_norm; волна ЗП-5, зона RQ, SEAM-1: текст
    раньше сравнивался только без регистра — «ООО «Ромашка»» и «ООО
    "Ромашка"» в сведениях сверки «расходились»)."""
    na = org_value_norm(attr, a)
    return bool(na) and na == org_value_norm(attr, b)


# ── одно правило «документ подтвердил выбор пользователя» (волна ЗП-5, зона RQ:
# OBJ-4, SEAM-1, Х-226; Х-249 / Х-277 волны ЗП-4) ─────────────────────────────
# Было: правило реализовано двумя копиями (core/workspace._confirm_user_provenance
# и parsers/extractor._confirm_user_provenance), и они по-разному сравнивали
# значения: workspace — по org_guard._same_value или совпадению без учёта
# регистра, и «ООО «Ромашка»» против «ООО "Ромашка"», «Озёрная» против
# «Озерная», адрес с точкой в конце давали «не то значение» — вызывающий
# заменял запись выбора пользователя строкой файла; extractor их уравнивал.
# Пустое "value" workspace заполнял, extractor оставлял "" (тогда
# intake/crosscheck._user_org_choice не считал запись выбором пользователя).
# Стало: одна функция сравнения (same_org_value) и одна функция правила
# (confirm_user_provenance), обе копии — обёртки; лист — параметром (приём
# документа — лист значения, сведения сверки — 0: лист там не записан).
USER_PROV_BY = ("user", "user-accepted")
USER_PROV_PREFIXES = ("введено пользователем", "введено вручную")
_DIGIT_ATTRS = ("inn", "kpp", "ogrn", "okpo")
_QUOTES_RX = re.compile(r"[«»\"“”„'`]")


def org_value_norm(attr: str, value) -> str:
    """Значение поля карточки организации для сравнения: ИНН / КПП / ОГРН /
    ОКПО — цифры; телефон — последние 10 цифр; e-mail, ОКТМО — без регистра;
    текст (наименование, адрес, ФИО, должность, ОКВЭД) — без регистра, ё/е,
    кавычек, лишних пробелов и знаков в конце («ООО «Ромашка»» ≡ «ООО
    "Ромашка"», «ул. Озёрная, д. 2» ≡ «ул. Озерная, д. 2.»)."""
    v = str(value or "").strip()
    if attr in _DIGIT_ATTRS:
        return _digits(v)
    if attr == "phone":
        d = _digits(v)
        return d[-10:] if len(d) >= 10 else d
    if attr in ("email", "oktmo"):
        return v.lower()
    s = _QUOTES_RX.sub("", v.lower().replace("ё", "е"))
    return re.sub(r"\s+", " ", s).strip(" .,;")


def same_org_value(attr: str, a, b) -> bool:
    """То же значение поля карточки организации (org_value_norm); два пустых —
    тоже «то же» (как parsers/extractor._same_value, который сюда сводится)."""
    return org_value_norm(attr, a) == org_value_norm(attr, b)


def is_user_entered_src(src) -> bool:
    """Источник-строка — ввод пользователя: «введено пользователем (…), дата»
    (core/workspace.record_org_evidence) или «введено вручную» (старые базы,
    intake/crosscheck.manual)."""
    return str(src or "").strip().lower().replace("ё", "е").startswith(USER_PROV_PREFIXES)


def confirm_user_provenance(ctx: ReportContext, attr: str, doc_name: str, value: str,
                            page: int | None = None) -> bool:
    """Документ doc_name подтвердил значение value поля карточки организации,
    которое пользователь ввёл или выбрал (Х-249 сведения сверки, Х-277 приём
    карточки, Х-226 extractor._set): источником поля становится документ, а
    запись остаётся пользовательской — {**прежняя запись, "src": документ,
    "confirmed_by": документ}; by «user» / «user-accepted» и value сохраняются
    (значение сверено документом И остаётся выбором пользователя: следующий
    документ с другим значением — кандидат и сомнение, а не замена).

    - Прежний источник «введено пользователем …» / «введено вручную» (запись
      или старая провенанс-строка) → "entered" (by «user» у строки).
    - П4-10 (а): прежний src — файл, из которого значение выбрано, — не
      теряется: "picked_from" (если прежний src не был уже подтверждающим
      документом — тогда файл выбора записан раньше или неизвестен).
    - Цитата прежнего источника к документу не относится — снимается; "page"
      (если был) — page: лист значения в подтверждающем документе (приём) или 0
      (сведения сверки — лист не записан); page=None — 0.
    - Пустое "value" заполняется: crosscheck._user_org_choice по нему узнаёт
      запись выбора нынешнего значения.
    - OBJ-5: источник записи — этот же документ (пользователь выбрал значение
      из него, повторный приём того же файла) — документ сам себя не
      подтверждает: запись не меняется (цитата и лист остаются, confirmed_by не
      ставится), → True. То же — документ совпал с файлом выбора
      "picked_from" (значение уже подтверждено другим документом, снова принят
      файл, из которого его выбрали): запись не меняется, подтверждение
      независимым документом остаётся (волна ЗП-6, OBJUI-3).
    - Запись пользователя с "value" ДРУГОГО значения (поле с тех пор изменили)
      — устарела: → False.
    → True — запись пользовательская (переписана или оставлена как есть);
    False — провенанс не пользовательский (документ, ИИ, пусто) или устарел:
    вызывающий поступает, как раньше (пишет строку файла / не трогает)."""
    if not isinstance(getattr(ctx, "provenance", None), dict):
        ctx.provenance = {}
    prov = ctx.provenance
    doc = str(doc_name or "").strip()
    if not doc:
        return False
    value = str(value or "")
    p = prov.get(attr)
    if (isinstance(p, dict) and str(p.get("value") or "").strip()
            and not same_org_value(attr, p.get("value"), value)):
        return False                 # запись — о прежнем значении поля: не выбор нынешнего
    old = (str(p.get("src") or "") if isinstance(p, dict) else str(p or "")).strip()
    by = str(p.get("by") or "").strip().lower() if isinstance(p, dict) else ""
    if by in USER_PROV_BY:
        picked = str(p.get("picked_from") or "").strip()
        if any(x and TextSource._match(x, [doc]) for x in (old, picked)):
            # OBJ-5: выбор из этого же документа — документ сам себя не подтверждает;
            # так же файл выбора (picked_from) после подтверждения другим
            # документом: повторный приём файла выбора запись не меняет
            # (подтверждение независимым документом остаётся)
            if not str(p.get("value") or "").strip():
                prov[attr] = {**p, "value": value}
            return True
        rec = {**p, "src": doc, "confirmed_by": doc}
        if is_user_entered_src(old):
            if not rec.get("entered"):
                rec["entered"] = old         # «введено пользователем (вкладка …), дата» — не теряется
        elif (old and not str(rec.get("picked_from") or "").strip()
              and not TextSource._match(old, [str(p.get("confirmed_by") or "")])):
            rec["picked_from"] = old         # П4-10 (а): файл выбора — не теряется
        rec.pop("quote", None)
        if "page" in rec:
            rec["page"] = int(page or 0)
        if not str(rec.get("value") or "").strip():
            rec["value"] = value
        prov[attr] = rec
        return True
    if is_user_entered_src(old):
        prov[attr] = {"src": doc, "by": "user", "entered": old, "value": value, "confirmed_by": doc}
        return True
    return False


def _source_verdict(org, attr: str, text: str, psrc: str) -> str:
    """Почему значение поля в документе-источнике — чужое («рядом с чужим ИНН»,
    sanitize_records.stale_requisite_reason / stale_okpo_reason); «» — своё,
    документ одной организации или значения в документе нет."""
    from ecodoc.core.sanitize_records import stale_okpo_reason, stale_requisite_reason
    stale = (stale_okpo_reason(org, text, psrc) if attr == "okpo"
             else stale_requisite_reason(org, text, attr, psrc))
    return _strip_stale(stale) if stale else ""


def _card_facts(src: TextSource) -> list[dict]:
    """Карточки реквизитов площадки (документы вида «requisites») по текстам:
    [{src, inn: […], kpp: […], ogrn: […]}] — все значения каждого реквизита в
    карточке; карточка без текста пропускается."""
    from ecodoc.core.sanitize_records import requisite_values
    out: list[dict] = []
    if not src.available:
        return out
    for name in src.names():
        if _doc_kind(name) != "requisites":
            continue
        text = src.text(name)
        if not text:
            continue
        out.append({"src": name, "inn": requisite_values(text, "inn"),
                    "kpp": requisite_values(text, "kpp"),
                    "ogrn": requisite_values(text, "ogrn")})
    return out


def stored_evidence(ctx: ReportContext) -> dict:
    """Сведения сверки, записанные приёмом в базу (extra['org_evidence'],
    remember_evidence): {version, inn, fields: {поле: {value, src, inns,
    foreign}}, cards: [{src, inn, kpp, ogrn}]}. Пусто — сведений нет либо они
    сняты при другом ИНН организации (карточку с тех пор сменили — сверка к
    ней не относится)."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    ev = extra.get(EVIDENCE_KEY)
    if not isinstance(ev, dict):
        return {}
    if _digits(ev.get("inn")) != _digits(getattr(ctx.organization, "inn", "")):
        return {}
    fields = ev.get("fields") if isinstance(ev.get("fields"), dict) else {}
    cards = ev.get("cards") if isinstance(ev.get("cards"), list) else []
    return {"version": ev.get("version", 1), "inn": _digits(ev.get("inn")),
            "fields": {str(k): v for k, v in fields.items() if isinstance(v, dict)},
            "cards": [c for c in cards if isinstance(c, dict) and c.get("src")]}


def _stored_field(evidence: dict, attr: str, value: str, psrc: str) -> dict | None:
    """Запись сверки поля, если она снята с того же значения и того же
    документа-источника; None — сверки нет или поле с тех пор изменилось."""
    rec = (evidence.get("fields") or {}).get(attr)
    if not isinstance(rec, dict):
        return None
    if not _same_value(attr, rec.get("value"), value):
        return None
    if not TextSource._match(psrc, [str(rec.get("src") or "")]):
        return None
    return rec


def collect_evidence(ctx: ReportContext, texts=None) -> dict:
    """Сведения сверки реквизитов по текстам документов — то, что страж без
    текстов узнать не может (ЗБ-56): по каждому сверяемому полю (КПП, ОГРН,
    e-mail, телефон, ОКПО) с документом-источником в provenance — значение,
    документ, все ИНН этого документа и вердикт «foreign» (почему значение
    чужое; «» — своё); значения ИНН / КПП / ОГРН карточек реквизитов. Поле,
    текст источника которого сейчас не читается, переносится из прежних
    сведений базы, если значение и источник те же. Ничего не пишет."""
    from ecodoc.core.sanitize_records import requisite_values
    org = ctx.organization
    src = text_source(ctx, texts)
    old = stored_evidence(ctx)
    out: dict = {"version": 1, "inn": _digits(org.inn), "fields": {}, "cards": []}
    for attr in _checked_attrs():
        val = str(getattr(org, attr, "") or "").strip()
        psrc = provenance_src(ctx, attr)
        if not val or not psrc:
            continue
        text = src.text(psrc) if src.available else ""
        if text:
            out["fields"][attr] = {"value": val, "src": psrc,
                                   "inns": requisite_values(text, "inn"),
                                   "foreign": _source_verdict(org, attr, text, psrc)}
            continue
        kept = _stored_field(old, attr, val, psrc)
        if kept is not None:
            out["fields"][attr] = dict(kept)
    cards = _card_facts(src)
    # карточка, текста которой сейчас нет, — из прежних сведений, пока документ
    # числится на площадке (_stored_cards)
    cards += [dict(c) for c in _stored_cards(old, src, [c["src"] for c in cards])]
    out["cards"] = cards
    # Х-103 (волна ЗП-2, зона EX, точечная правка): ручная правка, расходящаяся
    # с документом (workspace.record_org_evidence — fields[поле].user_conflict
    # или user_conflicts[поле]; provenance остаётся документом), переносится,
    # пока значение поля то же: без пометки любой следующий приём стирал её, и
    # приём карточки реквизитов после этого молча заменял введённое
    # пользователем (parsers/extractor._user_conflict_src). Пометка остаётся
    # при записи документа, если источник поля тот же, иначе — в user_conflicts
    prev = ctx.extra.get(EVIDENCE_KEY) if isinstance(getattr(ctx, "extra", None), dict) else None
    if isinstance(prev, dict):
        prev_fields = prev.get("fields") if isinstance(prev.get("fields"), dict) else {}
        prev_loose = prev.get("user_conflicts") if isinstance(prev.get("user_conflicts"), dict) else {}
        loose: dict = {}
        for attr in _PROVENANCE_FIELDS:
            val = str(getattr(org, attr, "") or "").strip()
            rec = prev_fields.get(attr) if isinstance(prev_fields.get(attr), dict) else {}
            for mark, rec_src in ((rec.get("user_conflict"), str(rec.get("src") or "")),
                                  (prev_loose.get(attr), "")):
                if not (val and isinstance(mark, dict) and _same_value(attr, mark.get("value"), val)):
                    continue
                new = out["fields"].get(attr)
                if (rec_src and isinstance(new, dict)
                        and TextSource._match(str(new.get("src") or ""), [rec_src])):
                    new["user_conflict"] = dict(mark)
                else:
                    loose[attr] = dict(mark)
                break
        if loose:
            out["user_conflicts"] = loose
    return out


def _stored_cards(evidence: dict, src: TextSource, live: list[str]) -> list[dict]:
    """Карточки реквизитов из сведений сверки базы, которые сейчас в силе:
    текста карточки нет (среди прочитанных live её нет), а документ по-прежнему
    числится на площадке — TextSource.knows: площадка не найдена вовсе (снимок
    базы вне пространства) либо документ записан в её реестре, а текст не
    читается. Реестр площадки читается и документа в нём нет — документ
    исключён пользователем («чтобы данные из него не грузились») или удалён:
    его карточка к базе больше не относится и чистовик не блокирует."""
    out = []
    for c in evidence.get("cards") or []:
        name = str(c.get("src") or "")
        if TextSource._match(name, live):
            continue
        if not src.knows(name):
            continue
        out.append(c)
    return out


def forget_evidence(ctx: ReportContext, file: str) -> int:
    """Убрать из сведений сверки базы (extra['org_evidence']) всё, что снято с
    документа file: его карточку реквизитов и вердикты полей с этим
    документом-источником. Зовёт приём при удалении документа (intake.forget):
    исключённый документ не должен продолжать блокировать чистовик записью
    «по сверке при приёме». Возвращает число убранных записей; без единого
    сведения ключ из базы убирается."""
    extra = getattr(ctx, "extra", None)
    ev = extra.get(EVIDENCE_KEY) if isinstance(extra, dict) else None
    if not isinstance(ev, dict):
        return 0

    def same(name) -> bool:
        return bool(TextSource._match(str(name or ""), [str(file or "")]))

    gone = 0
    cards = ev.get("cards")
    if isinstance(cards, list):
        kept = [c for c in cards if not (isinstance(c, dict) and same(c.get("src")))]
        gone += len(cards) - len(kept)
        ev["cards"] = kept
    fields = ev.get("fields")
    if isinstance(fields, dict):
        for attr in [k for k, v in fields.items() if isinstance(v, dict) and same(v.get("src"))]:
            del fields[attr]
            gone += 1
    if not ev.get("cards") and not ev.get("fields"):
        extra.pop(EVIDENCE_KEY, None)
    return gone


def remember_evidence(ctx: ReportContext, texts=None) -> dict:
    """Записать сведения сверки в базу (extra['org_evidence']) — зовёт приём
    после разбора партии, пока тексты документов под рукой (texts — папка
    площадки с кэшем текстов). С ними страж сверяет реквизиты и там, где
    текстов нет: снимок базы вне рабочего пространства, утраченный кэш.
    Возвращает записанное; без единого сведения ключ из базы убирается."""
    ev = collect_evidence(ctx, texts)
    if not isinstance(getattr(ctx, "extra", None), dict):
        ctx.extra = {}
    if ev["fields"] or ev["cards"] or ev.get("user_conflicts"):     # Х-103: и ручная правка
        ctx.extra[EVIDENCE_KEY] = ev
    else:
        ctx.extra.pop(EVIDENCE_KEY, None)
    return ev


def requisites_problems(ctx: ReportContext, texts=None) -> list[dict]:
    """Проблемы карточки организации для чистовика: список записей
    {field, label, value, severity («чужое» / «расходится» / «пусто» /
    «сомнение»), reason, src (документ, по которому вынесено), blocking
    (мешает чистовику), check (какая проверка: empty / placeholder / length /
    checksum / opf / region / extract / card / near_inn / foreign_doc /
    unverified / error)}. Порядок: чужое → расходится → пусто → сомнение.
    Пусто — нет проблем.

    check = 'unverified' (ЗБ-56) — поле не удалось сверить: в provenance
    назван документ-источник, а его текста нет, и сведений сверки в базе
    (stored_evidence) о нём тоже нет; у ОГРН — ещё и выписка НВОС без
    реквизитов заявителя в базе и без текста. Блокирует чистовик только в
    режиме unverified_mode(ctx) == 'draft'.

    check = 'error' (ЗБ-55, cache_failure_record) — кэш найденной площадки
    повреждён: реестр sources.json есть, но не читается, либо документ
    числится в реестре, файл его текста есть, а текст из него не достаётся и
    сверки по этому документу в базе нет. Запись не о реквизите (field =
    GUARD_FIELD), блокирует чистовик при любом режиме «не сверено»: площадка
    найдена, и довод умолчания ЗБ-56 (правильная база вне пространства) сюда
    не относится. Текста документа в кэше просто нет (приём до кэша текстов,
    документа нет в реестре) — это 'unverified', не повреждение."""
    org = ctx.organization
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    src = text_source(ctx, texts)
    from ecodoc.core import validators
    from ecodoc.core.sanitize_records import (normalize_org_name, org_opf_abbr,
                                              placeholder_problem, same_org_name,
                                              same_person_name)
    out: list[dict] = []
    evidence = stored_evidence(ctx)
    # ЗБ-56: с чем поле не удалось сверить — поле → [описания документов]
    unverified: dict[str, list[str]] = {}
    unverified_src: dict[str, str] = {}
    # ЗБ-55: повреждённые тексты, без которых сверку не сделать (и заменить их
    # нечем) — документ → поля, которые по нему сверяются
    damaged: dict[str, list[str]] = {}
    unverified_bad: set[str] = set()    # поля, не сверенные из-за повреждённого текста

    def add(field: str, severity: str, reason: str, *, value=None, blocking: bool = False,
            src_name: str = "", check: str = "") -> None:
        out.append({"field": field, "label": _label(field, org),
                    "value": str(value if value is not None else getattr(org, field, "") or "").strip(),
                    "severity": severity, "reason": reason, "src": src_name,
                    "blocking": bool(blocking), "check": check})

    def note_damage(doc: str, *fields: str) -> bool:
        """Текст документа doc понадобился, а из кэша площадки не читается
        (TextSource.damage) — запомнить документ и заполненные поля карточки,
        которые по нему сверяются. False — текст не повреждён."""
        if not src.available or not src.damage(doc):
            return False
        seen = damaged.setdefault(_SHEETS_RX.sub("", str(doc or "")).strip(), [])
        seen += [f for f in fields if f not in seen and str(getattr(org, f, "") or "").strip()]
        return True

    ip = bool(getattr(org, "is_individual", False))
    inn, kpp, ogrn = _digits(org.inn), _digits(org.kpp), _digits(org.ogrn)
    ids = [org.inn, org.ogrn, org.kpp, org.okpo]
    opf = str(getattr(org, "legal_form", "") or "")

    # ── выписка(и) НВОС: ОГРН / ИНН / наименование заявителя ────────────────
    hints: dict[str, str] = {}          # поле → откуда взять пустое значение
    for ex in extract_requisites(ctx, src):
        if not ex["source"]:
            # ЗБ-56: старая база хранит выписку без реквизитов заявителя, а текста
            # выписки нет — ОГРН (или ИНН) с ней не сверить
            if ex["src"] and not (src.available and src.text(ex["src"])):
                field = "ogrn" if ogrn else ("inn" if inn else "")
                if field:
                    unverified.setdefault(field, []).append(
                        f"выписка НВОС № {ex['number'] or '—'}"
                        + (f" от {ex['date']}" if ex["date"] else "")
                        + f" — {ex['src']} (реквизитов заявителя в базе нет)")
                    unverified_src.setdefault(field, ex["src"])
                if note_damage(ex["src"], "inn", "ogrn", "name") and field:
                    unverified_bad.add(field)
            continue
        who = (f"выписке НВОС № {ex['number'] or '—'}" + (f" от {ex['date']}" if ex["date"] else "")
               + (f" ({ex['src']})" if ex["src"] else ""))
        if ex["inn"] and inn and ex["inn"] != inn:
            add("inn", MISMATCH, f"не совпадает с ИНН заявителя по {who}: там {ex['inn']}",
                blocking=True, src_name=ex["src"], check="extract")
            continue                     # заявитель другой — остальное не сравнивается
        if ex["ogrn"] and ogrn and ex["ogrn"] != ogrn:
            add("ogrn", MISMATCH, f"не совпадает с {_label('ogrn', org)} заявителя по {who}: "
                f"там {ex['ogrn']}", blocking=True, src_name=ex["src"], check="extract")
        elif ex["ogrn"] and not ogrn:
            hints["ogrn"] = f"по {who} — {ex['ogrn']}"
        if ex["inn"] and not inn:
            hints["inn"] = f"по {who} — {ex['inn']}"
        if ex["name"]:
            cur_names = [n for n in (org.name, org.short_name) if str(n or "").strip()]
            # у ИП карточка хранит «ИП Фамилия И.О.» (short_name_with_opf), выписка —
            # полное имя: сверяются фамилия и инициалы
            person = ip or org_opf_abbr(ex["name"]) == "ИП"
            same = any(same_org_name(n, ex["name"]) or same_org_name(n, ex["short_name"])
                       or (person and (same_person_name(n, ex["name"])
                                       or same_person_name(n, ex["short_name"])))
                       for n in cur_names)
            shown = normalize_org_name(ex["name"])
            if cur_names and not same and ex["inn"] and inn and ex["inn"] == inn:
                # заявитель тот же (ИНН совпал) — иное написание, переименование: не черновик
                add("name", DOUBT, f"ИНН совпадает с заявителем по {who}, а наименование записано "
                    f"иначе: там «{shown}» — проверьте написание (ОПФ, переименование, опечатка)",
                    src_name=ex["src"], check="extract")
            elif cur_names and not same:
                add("name", MISMATCH, f"не совпадает с наименованием заявителя по {who}: там "
                    f"«{shown}»", blocking=True, src_name=ex["src"], check="extract")
            elif not cur_names:
                hints["name"] = f"по {who} — «{shown}»"

    # ── карточка реквизитов организации (документ вида «requisites») ─────────
    # по тексту карточки; карточка, текста которой сейчас нет, — по значениям,
    # записанным приёмом в базу (stored_evidence, ЗБ-56), пока документ числится
    # на площадке (_stored_cards: исключённый документ чистовик не блокирует)
    cards = _card_facts(src)
    cards += [{**c, "_stored": True}
              for c in _stored_cards(evidence, src, [c["src"] for c in cards])]
    if src.available:
        # карточка числится на площадке, текст её повреждён, значений в базе нет
        have = [str(c.get("src") or "") for c in cards]
        for name in src.names():
            if _doc_kind(name) == "requisites" and not TextSource._match(name, have):
                note_damage(name, *(("ogrn",) if ip else ("kpp", "ogrn")))
    for card in cards:
        name = str(card.get("src") or "")
        where = name + (", по сверке при приёме" if card.get("_stored") else "")
        card_inn = [_digits(v) for v in card.get("inn") or [] if _digits(v)]
        if inn and card_inn and inn not in card_inn:
            continue                     # карточка другой организации
        if not inn and len(card_inn) != 1:
            continue
        for attr in ("kpp", "ogrn"):
            if ip and attr == "kpp":
                continue
            vals = [_digits(v) for v in card.get(attr) or [] if _digits(v)]
            cur = _digits(getattr(org, attr, ""))
            if cur and vals and cur not in vals:
                add(attr, MISMATCH, f"не совпадает с карточкой реквизитов ({where}): там "
                    f"{', '.join(vals)}", blocking=True, src_name=name, check="card")
            elif not cur and len(vals) == 1:
                hints.setdefault(attr, f"по карточке реквизитов ({where}) — {vals[0]}")

    # ── чужое: документ-источник поля — другого лица / значение у чужого ИНН ──
    foreign_docs = _foreign_documents(extra)
    checked_attrs = _checked_attrs()
    for attr in _PROVENANCE_FIELDS:
        val = str(getattr(org, attr, "") or "").strip()
        if not val:
            continue
        psrc = provenance_src(ctx, attr)
        if not psrc:
            continue
        if psrc.lower().replace("ё", "е").startswith(("введено пользователем", "введено вручную")):
            # Х-211 (волна ЗП-3, зона CC, точечная правка; ревью № 2): источник —
            # ввод пользователя, а не документ («введено вручную» — crosscheck.
            # manual в «Найденных данных», «введено пользователем …» — вкладка
            # ОРГАНИЗАЦИЯ, extractor._pin_user_provenance). Ввод, расходящийся с
            # документом (workspace.record_org_evidence: провенанс не меняет,
            # пометка user_conflict), сверять не с чем: ни «чужое», ни «не сверено
            # … текста документа нет в кэше площадки: документ-источник — введено
            # вручную» (неверно; в режиме draft блокировало чистовик);
            # расхождение с карточкой реквизитов и выпиской НВОС выдают проверки
            # card / extract выше. Пропуск — только пока запись пользователя о
            # НЫНЕШНЕМ значении (provenance "value" — crosscheck.decide/manual,
            # пометка user_conflict / user_conflicts сведений сверки); значение
            # с тех пор сменили без записи — как прежде, «не сверено»
            p_rec = ctx.provenance.get(attr) if isinstance(getattr(ctx, "provenance", None), dict) else None
            ev_raw = extra.get(EVIDENCE_KEY) if isinstance(extra.get(EVIDENCE_KEY), dict) else {}
            f_rec = (evidence.get("fields") or {}).get(attr) or {}
            loose = ev_raw.get("user_conflicts") if evidence and isinstance(
                ev_raw.get("user_conflicts"), dict) else {}
            marks = [p_rec, f_rec.get("user_conflict"), loose.get(attr)]
            if any(isinstance(m, dict) and "value" in m and _same_value(attr, m.get("value"), val)
                   for m in marks):
                continue
        key = TextSource._match(psrc, list(foreign_docs))
        if key:
            add(attr, FOREIGN, f"взято из документа другого лица ({key}): {foreign_docs[key]}",
                blocking=True, src_name=key, check="foreign_doc")
            continue
        if attr not in checked_attrs:
            continue
        text = src.text(psrc) if src.available else ""
        if text:
            stale = _source_verdict(org, attr, text, psrc)
            if stale:
                add(attr, FOREIGN, stale, blocking=True, src_name=psrc, check="near_inn")
            continue
        # текста документа-источника нет (ЗБ-56): сверка, записанная приёмом в
        # базу, — по ней; нет и её — поле не сверено
        known = _stored_field(evidence, attr, val, psrc)
        if known is not None:
            stale = str(known.get("foreign") or "").strip()
            if stale:
                add(attr, FOREIGN, f"{stale} (по сверке при приёме; текста документа сейчас нет)",
                    blocking=True, src_name=psrc, check="near_inn")
            continue
        unverified.setdefault(attr, []).insert(0, f"документ-источник — {psrc}")
        unverified_src[attr] = psrc
        if note_damage(psrc, attr):
            unverified_bad.add(attr)

    # ── повреждён кэш площадки (ЗБ-55): проверка не выполнена — не «проблем нет» ──
    # реестр sources.json не читается — какие документы у площадки, неизвестно;
    # текст документа не читается, а сверки по нему в базе нет
    registry_error = src.registry_error if src.available else ""
    broken: list[str] = []
    if registry_error:
        broken.append(f"реестр документов площадки sources.json не читается ({registry_error})")
    for name, fields in damaged.items():
        what = ", ".join(_label(f, org) for f in fields)
        broken.append(f"текст документа «{name}» в кэше площадки не читается ({src.damage(name)})"
                      + (f", по нему сверяется {what}" if what else ""))
    if broken:
        out.append(cache_failure_record(
            broken, [] if registry_error else sorted({f for fs in damaged.values() for f in fs})))

    # ── не сверено (ЗБ-56): одна запись на поле ──────────────────────────────
    if unverified:
        block = unverified_mode(ctx) == UNVERIFIED_DRAFT
        for attr in ("inn",) + checked_attrs:
            docs = unverified.get(attr)
            if not docs:
                continue
            no_texts = ("тексты не найдены" if not src.available
                        else "реестр документов площадки не читается" if registry_error
                        else "текст документа в кэше площадки не читается" if attr in unverified_bad
                        else "текста документа нет в кэше площадки")
            add(attr, DOUBT, f"не сверен с документами площадки ({no_texts}): " + "; ".join(docs),
                blocking=block, src_name=unverified_src.get(attr, ""), check="unverified")

    # ── пустые поля и заглушки ────────────────────────────────────────────────
    required = REQUIRED_FIELDS + (() if ip else ("kpp",))
    # у ИП подписант — он сам: ФИО из наименования (Organization.head_fio),
    # director_name обязателен, только когда и оттуда взять нечего
    ip_fio = str(getattr(org, "head_fio", "") or "").strip() if ip else ""
    for attr in required:
        val = str(getattr(org, attr, "") or "").strip()
        if not val:
            if attr == "director_name" and ip_fio:
                continue                 # ФИО взято из наименования (head_fio) — пробела нет
            hint = hints.get(attr)
            reason = "не заполнено" + (f" (есть {hint})" if hint else "")
            if attr == "director_name" and ip and not hint:
                reason += " (у ИП ФИО подписанта берётся из наименования — в нём имени тоже нет)"
            add(attr, EMPTY, reason, check="empty")
            continue
        if attr in _PLACEHOLDER_FIELDS:
            prob = placeholder_problem(attr, val, ids)
            if prob:
                add(attr, EMPTY, f"заглушка вместо значения: {prob}", check="placeholder")
    for attr in ("phone", "email", "okpo"):
        val = str(getattr(org, attr, "") or "").strip()
        if val:
            prob = placeholder_problem(attr, val, ids)
            if prob:
                add(attr, EMPTY, f"заглушка вместо значения: {prob}", check="placeholder")

    # ── форма реквизитов и согласованность полей ─────────────────────────────
    if inn:
        if len(inn) not in (10, 12):
            add("inn", MISMATCH, f"ИНН из {len(inn)} знаков — должно быть 10 (юридическое лицо) "
                "или 12 (ИП)", check="length")
        elif not validators.inn_valid(inn):
            add("inn", DOUBT, "контрольная сумма ИНН не сходится — опечатка или ошибка "
                "распознавания, сверьте с ЕГРЮЛ/карточкой", check="checksum")
        if len(inn) == 12 and opf and opf != "ИП":
            add("inn", MISMATCH, f"ИНН из 12 знаков (ИП), а наименование с ОПФ «{opf}»", check="opf")
        if len(inn) == 10 and opf == "ИП":
            add("inn", MISMATCH, "ИНН из 10 знаков (юридическое лицо), а в наименовании ИП — "
                "у ИП ИНН из 12 знаков", check="opf")
    if ogrn:
        if len(ogrn) not in (13, 15):
            add("ogrn", MISMATCH, f"{_label('ogrn', org)} из {len(ogrn)} знаков — должно быть 13 "
                "(ОГРН) или 15 (ОГРНИП)", check="length")
        elif ip and len(ogrn) == 13:
            add("ogrn", MISMATCH, "у ИП — ОГРНИП из 15 знаков, а записан ОГРН юридического лица "
                "(13 знаков)", check="opf")
        elif not ip and len(ogrn) == 15:
            add("ogrn", MISMATCH, "ОГРНИП из 15 знаков (ИП) у юридического лица", check="opf")
        elif not validators.ogrn_valid(ogrn):
            add("ogrn", DOUBT, f"контрольная цифра {_label('ogrn', org)} не сходится — опечатка "
                "или ошибка распознавания, сверьте с ЕГРЮЛ/выпиской", check="checksum")
    if kpp:
        if ip:
            add("kpp", MISMATCH, "у ИП КПП не бывает — реквизит юридического лица (контрагента?)",
                check="opf")
        elif len(kpp) != 9:
            add("kpp", MISMATCH, f"КПП из {len(kpp)} знаков — должно быть 9", check="length")

    # ── регионы: две цифры ИНН / КПП / субъект юридического адреса ──────────
    # «99…» — межрегиональные инспекции (крупнейшие налогоплательщики, ИНН
    # иностранных организаций): региона не несут, не сравниваются
    inn_region = inn[:2] if len(inn) in (10, 12) and not inn.startswith("99") else ""
    kpp_99 = len(kpp) == 9 and kpp.startswith("99")
    kpp_region = kpp[:2] if len(kpp) == 9 and not ip and not kpp_99 else ""
    addr_region, addr_name = _address_region(org.address)
    if inn_region and kpp_region and inn_region != kpp_region:
        add("kpp", MISMATCH, f"регион КПП {_fmt_region(kpp_region)} ≠ регион ИНН "
            f"{_fmt_region(inn_region)} — проверьте: ИНН хранит регион постановки на учёт, КПП — "
            "текущий налоговый орган; расхождение бывает только после переезда организации",
            check="region")
    if addr_region and kpp_region and kpp_region != addr_region:
        add("kpp", MISMATCH, f"регион КПП {_fmt_region(kpp_region)} ≠ регион юридического адреса "
            f"{addr_region} ({addr_name})", check="region")
    elif addr_region and not kpp_region and not kpp_99 and inn_region and inn_region != addr_region:
        # без КПП (ИП, пустое поле) сравнить с адресом можно только ИНН; у крупнейшего
        # налогоплательщика (КПП 99…) ИНН ≠ адресу — обычный переезд, не повод
        add("inn", DOUBT, f"регион ИНН {_fmt_region(inn_region)} ≠ регион юридического адреса "
            f"{addr_region} ({addr_name}) — проверьте адрес и ИНН", check="region")

    order = {s: i for i, s in enumerate(SEVERITIES)}
    out.sort(key=lambda r: order.get(r["severity"], len(order)))
    return out


def is_ready_for_clean(ctx: ReportContext, texts=None) -> tuple[bool, list[str]]:
    """Можно ли выпускать чистовик по реквизитам организации: (ok, причины).
    False — есть «чужое» или расхождение с выпиской НВОС / карточкой
    реквизитов (записи с blocking=True); пустые поля чистовик не блокируют —
    это пробелы генераторов (прочерк + gap)."""
    reasons = blocking_reasons(requisites_problems(ctx, texts))
    return (not reasons, reasons)


def blocking_reasons(problems: list[dict]) -> list[str]:
    """Причины черновика из записей стража (формулировка is_ready_for_clean):
    «КПП 780001001: в документе-источнике (…) стоит рядом с чужим ИНН …»;
    запись о сбое стража — «страж реквизитов: проверка не выполнена (…)»."""
    return [(" ".join(x for x in (str(p.get("label") or ""), str(p.get("value") or "")) if x)
             + f": {p.get('reason') or ''}").replace("  ", " ")
            for p in problems if p.get("blocking")]


def gap_lines(problems: list[dict]) -> list[str]:
    """Строки для gaps() из записей стража (формулировка requisite_gaps)."""
    out = []
    for p in problems:
        head = (f"{p.get('label') or ''} {p.get('value') or ''}".strip()
                if p.get("severity") != EMPTY else str(p.get("label") or ""))
        out.append(f"реквизиты организации: {head} — {p.get('severity')}: {p.get('reason')}")
    return out


def requisite_gaps(ctx: ReportContext, texts=None) -> list[str]:
    """Строки для gaps() генераторов: «реквизиты организации: КПП 780001001 —
    чужое: …». Порядок — как у requisites_problems."""
    return gap_lines(requisites_problems(ctx, texts))


def is_reminder(p: dict) -> bool:
    """Запись стража — только напоминание, не пробел: поле не удалось сверить
    (check = 'unverified') и чистовик она не блокирует (режим по умолчанию
    unverified_mode == 'gap', В-043: «чистовик с напоминанием «не сверено»»).
    В режиме 'draft' такая запись блокирующая — это уже пробел и черновик.
    Не запись (None, строка, список) — не напоминание: False, без исключения.
    Одно правило для всех генераторов: заявка НВОС, план НМУ, письмо ТУ и
    прочие берут его отсюда, а не своей копией."""
    return isinstance(p, dict) and p.get("check") == "unverified" and not p.get("blocking")


def reminder_lines(problems: list[dict]) -> list[str]:
    """Строки напоминаний «не сверено» (формулировка gap_lines) — записи
    check == 'unverified' с blocking False (is_reminder). Генераторы отдают
    их отдельным каналом notes (docx_base.devdoc(notes=…) → ответ 'notes'),
    а не в gaps: пробел делал бы документ ЧЕРНОВИК_ только из-за
    напоминания (В-043)."""
    return gap_lines([p for p in problems if is_reminder(p)])


# ── ЗБ-55: сбой стража — не «проблем нет» ────────────────────────────────────

def failure_record(exc: BaseException) -> dict:
    """Запись о сбое самого стража: не реквизит (field = GUARD_FIELD —
    прочерков не даёт), а блокирующая причина черновика: «страж реквизитов:
    проверка не выполнена (OSError: …)». Реквизиты при этом печатаются как в
    карточке: чужими они не признаны, а черновик — не выпуск."""
    what = re.sub(r"\s+", " ", str(exc)).strip()[:200]
    return {"field": GUARD_FIELD, "label": GUARD_LABEL, "value": "", "severity": DOUBT,
            "reason": f"проверка не выполнена ({type(exc).__name__}: {what})",
            "src": "", "blocking": True, "check": "error"}


def cache_failure_record(details: list[str], fields: list[str] | None = None) -> dict:
    """Запись о повреждённом кэше найденной площадки — тот же сбой стража
    (field = GUARD_FIELD, check = 'error', блокирует чистовик), что и
    failure_record, только пойманный самим стражем: «проверка не выполнена
    (кэш площадки повреждён: …)». details — что именно не читается; fields —
    поля карточки, которые из-за этого не сверены (пусто — любые: не читается
    сам реестр документов) — для генераторов, печатающих часть реквизитов."""
    what = "; ".join(re.sub(r"\s+", " ", str(d)).strip() for d in details if str(d).strip())
    return {"field": GUARD_FIELD, "label": GUARD_LABEL, "value": "", "severity": DOUBT,
            "reason": f"проверка не выполнена (кэш площадки повреждён: {what}; восстановите файл "
                      "либо удалите его и загрузите документы заново)",
            "src": "", "blocking": True, "check": "error", "fields": list(fields or [])}


def guard_failure(problems: list[dict]) -> str:
    """Почему страж не отработал (запись check = 'error'); «» — отработал."""
    return next((str(p.get("reason") or "") for p in problems or []
                 if p.get("check") == "error"), "")


def checked_problems(ctx: ReportContext, texts=None) -> list[dict]:
    """requisites_problems, которая не бросает исключений: сбой стража
    (повреждённый кэш текстов площадки, ошибка в коде) — одна блокирующая
    запись failure_record, а не пустой список: «проблем нет» при несделанной
    проверке выпускало чистовик с непроверенными реквизитами (ЗБ-55)."""
    try:
        return list(requisites_problems(ctx, texts))
    except Exception as e:
        return [failure_record(e)]


def checked_reasons(ctx: ReportContext, texts=None) -> list[str]:
    """Причины черновика (is_ready_for_clean) без исключений: сбой стража —
    причина «страж реквизитов: проверка не выполнена (…)»."""
    try:
        return list(is_ready_for_clean(ctx, texts)[1])
    except Exception as e:
        return blocking_reasons([failure_record(e)])


def checked_channels(ctx: ReportContext, texts=None, problems=None) -> tuple[list[str], list[str]]:
    """Записи стража реквизитов по двум каналам генератора — ОДНОЙ выборкой:
    (gaps, notes). gaps — строки пробелов (gap_lines) всех записей, кроме
    напоминаний «не сверено» (is_reminder), notes — сами напоминания
    (reminder_lines; В-043: черновиком документ они не делают). Выборка —
    checked_problems (без исключений: сбой стража — блокирующая запись
    failure_record, её строка — в gaps), один вызов requisites_problems на
    оба канала: при двух вызовах сбой второго терял запись первого в обоих
    каналах (принято + отклонено ≠ пришло). problems — уже полученные записи
    стража (тогда страж не зовётся). Повторы одной строки снимаются в обоих
    каналах одинаково, порядок — как у записей."""
    probs = checked_problems(ctx, texts) if problems is None else list(problems or [])
    gaps = list(dict.fromkeys(gap_lines([p for p in probs if not is_reminder(p)])))
    notes = list(dict.fromkeys(reminder_lines(probs)))
    return gaps, notes


def checked_gaps(ctx: ReportContext, texts=None, reminders: bool = True,
                 problems=None) -> list[str]:
    """Строки gaps() (requisite_gaps) без исключений: сбой стража — строка
    «реквизиты организации: страж реквизитов — сомнение: проверка не
    выполнена (…)».

    reminders=False — без напоминаний «не сверено» (is_reminder: запись
    check = 'unverified', не блокирующая чистовик): их генератор отдаёт
    отдельным каналом notes (checked_notes), а не пробелом «чего не хватает»
    (В-043; одно правило с заявкой НВОС, планом НМУ и письмом ТУ). В режиме
    unverified_mode == 'draft' такая запись блокирующая — она не напоминание и
    остаётся строкой gaps. reminders=True (умолчание) — как прежде, все записи
    стража. Генератору, которому нужны оба канала, — checked_channels (одна
    выборка); problems — уже полученные записи стража. Повторы одной строки
    снимаются (как в checked_notes)."""
    probs = checked_problems(ctx, texts) if problems is None else list(problems or [])
    if reminders:
        return list(dict.fromkeys(gap_lines(probs)))
    return checked_channels(ctx, texts, probs)[0]


def checked_notes(ctx: ReportContext, texts=None, problems=None) -> list[str]:
    """Напоминания «не сверено» для канала notes генератора (reminder_lines по
    записям стража; формулировка — как у строки gaps): реквизит, у которого
    в provenance назван документ-источник, а текста документа нет, и чистовик
    он не блокирует (режим «не сверено» по умолчанию). Пара к
    checked_gaps(ctx, texts, reminders=False): вместе они дают все записи
    стража, каждая — в одном канале; обе сразу одной выборкой —
    checked_channels (problems — уже полученные записи). Без исключений: сбой
    стража — не напоминание, его причина — строка checked_gaps; здесь тогда
    пусто. Повторы одной строки убираются."""
    return checked_channels(ctx, texts, problems)[1]


def egrul_position(ctx: ReportContext) -> str:
    """Должность руководителя по выписке ЕГРЮЛ, принятой в базу: extra['egrul']
    — запись parsers/egrul.parse_extract, которую parsers/extractor кладёт при
    совпавшем ИНН ({inn, director_name, director_position, …, _src}). Пусто —
    выписки нет, должности в ней нет или ИНН выписки не наш. В карточку приём
    её не переносит: extractor._set заполняет только пустое поле, а
    director_position умолчанием не пусто — потому первоисточник читается
    здесь, а не из provenance."""
    extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
    rec = extra.get("egrul")
    if not isinstance(rec, dict):
        return ""
    inn = _digits(getattr(ctx.organization, "inn", ""))
    ex_inn = _digits(rec.get("inn"))
    if inn and ex_inn and inn != ex_inn:
        return ""
    return re.sub(r"\s+", " ", str(rec.get("director_position") or "")).strip()


def position_is_explicit(ctx: ReportContext) -> bool:
    """Должность руководителя записана по данным, а не умолчанием датакласса:
    в ctx.provenance['director_position'] есть источник (строка — имя файла,
    приём регэкспом: карточка; {'src', 'quote', 'by'} — ИИ или пользователь)
    либо та же должность стоит в выписке ЕГРЮЛ базы (egrul_position)."""
    prov = ctx.provenance if isinstance(getattr(ctx, "provenance", None), dict) else {}
    v = prov.get("director_position")
    if isinstance(v, dict):
        if v.get("src") or v.get("by") or v.get("quote"):
            return True
    elif str(v or "").strip():
        return True
    pos = re.sub(r"\s+", " ", str(getattr(ctx.organization, "director_position", "") or "")).strip()
    eg = egrul_position(ctx)
    return bool(pos and eg and pos.lower() == eg.lower())


def head_title_for(ctx: ReportContext) -> str:
    """Должность подписанта по данным базы — для генераторов с ctx.

    У ИП — «Индивидуальный предприниматель», что бы ни записал документ (В4).
    director_position, отличная от умолчания датакласса, — как задана
    (Organization.head_title). Умолчание «Генеральный директор» — данные,
    когда оно записано по документу (position_is_explicit: карточка, ИИ,
    пользователь) или стоит в выписке ЕГРЮЛ базы, — тогда печатается и у
    ГУП / учреждения / при неузнанной ОПФ: это первоисточник, не умолчание.
    При умолчании в карточке и иной должности в выписке ЕГРЮЛ — должность по
    выписке (приём её в карточку не переносит, см. egrul_position). Иначе —
    Organization.head_title (должность по ОПФ наименования). Пусто —
    должность по данным неизвестна: генератор ставит пробел (gap), а не
    «Генеральный директор»."""
    org = ctx.organization
    if getattr(org, "is_individual", False):
        return IP_TITLE
    pos = re.sub(r"\s+", " ", str(getattr(org, "director_position", "") or "")).strip()
    if not pos or pos.lower() == DEFAULT_DIRECTOR_POSITION.lower():
        if pos and position_is_explicit(ctx):
            return pos
        eg = egrul_position(ctx)
        if eg:
            return eg
    return str(getattr(org, "head_title", "") or "")


def signer_line(ctx: ReportContext, default: str = "Руководитель", full_name: bool = False) -> str:
    """Строка должности в грифе утверждения («УТВЕРЖДАЮ / Должность
    Организация / ______ Ф.И.О.») — для генераторов, которые читали
    director_position напрямую (ЗБ-59: у ИП выходило «Генеральный директор ИП
    Петров П.П.»). У ИП — «Индивидуальный предприниматель» без наименования
    (имя стоит строкой подписи — без дубля «ИП ИП Петров»); у юридического
    лица — «Должность Наименование» (краткое, иначе полное; full_name=True —
    наоборот), должность — head_title_for; по данным не известна — default
    («Руководитель»), пробел — head_title_gap."""
    org = ctx.organization
    title = head_title_for(ctx)
    if getattr(org, "is_individual", False):
        return title or IP_TITLE
    names = (org.name, org.short_name) if full_name else (org.short_name, org.name)
    name = next((re.sub(r"\s+", " ", str(n)).strip() for n in names if str(n or "").strip()), "")
    return " ".join(x for x in (title or default, name) if x)


def head_title_gap(ctx: ReportContext) -> str:
    """Пробел для gaps() / validate(): должность подписанта по данным не
    определена — head_title_for пуст у юридического лица с наименованием (ГУП,
    учреждение, ОПФ не распознана; в карточке — умолчание формы). «» —
    должность известна, это ИП либо наименования нет (о нём свой пробел)."""
    org = ctx.organization
    if getattr(org, "is_individual", False):
        return ""
    if not (str(org.name or "").strip() or str(org.short_name or "").strip()):
        return ""
    if head_title_for(ctx):
        return ""
    return ("должность руководителя по данным не определена (ОПФ в наименовании — не "
            "хозяйственное общество либо не распознана, в карточке — умолчание формы): "
            "«Генеральный директор» в документ не печатается; укажите должность в карточке "
            "организации или загрузите выписку ЕГРЮЛ")


__all__ = ["DOUBT", "EMPTY", "EVIDENCE_KEY", "FOREIGN", "GUARD_FIELD", "MISMATCH",
           "REQUIRED_FIELDS", "SEVERITIES", "TextSource", "UNVERIFIED_DRAFT", "UNVERIFIED_ENV",
           "UNVERIFIED_GAP", "blocking_reasons", "cache_failure_record", "checked_channels",
           "checked_gaps",
           "checked_notes", "checked_problems", "checked_reasons", "collect_evidence", "egrul_position",
           "extract_requisites", "failure_record", "forget_evidence", "gap_lines",
           "guard_failure", "head_title_for", "head_title_gap",
           "is_ready_for_clean", "is_reminder", "position_is_explicit", "provenance_src",
           "remember_evidence", "reminder_lines", "requisite_gaps", "requisites_problems",
           "signer_line", "site_texts",
           "stored_evidence", "text_source", "unverified_mode"]
